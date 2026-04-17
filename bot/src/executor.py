"""
Trade executor — converts a TradeSignal into a broker order.

Responsibilities:
  - Parse option expiry strings into concrete dates
  - Build Longbridge-format symbols (OCC format for options)
  - Determine limit price (entry_price from signal, or ±0.5% around last quote)
  - Cap position size at MAX_USD_PER_TRADE
  - Submit via BrokerAdapter
"""
from __future__ import annotations

import logging
import re
from datetime import date
from decimal import ROUND_DOWN, Decimal
from typing import Optional

from .broker.base import BrokerAdapter, OrderRequest, OrderResult
from .models import AssetType, TradeAction, TradeSignal
from .risk_gate import RiskGate

logger = logging.getLogger(__name__)

_BUY_ACTIONS = {
    TradeAction.BUY,
    TradeAction.BUY_TO_OPEN,
    TradeAction.BUY_TO_CLOSE,
}


# ---------------------------------------------------------------------------
# Symbol builders
# ---------------------------------------------------------------------------

def _stock_symbol(ticker: str) -> str:
    return f"{ticker.upper()}.US"


def _option_symbol(signal: TradeSignal) -> Optional[str]:
    """
    Build an OCC-format option symbol for Longbridge.

    Format: {TICKER}{YYMMDD}{C|P}{strike*1000 zero-padded to 8 digits}.US
    Example: AAPL 2024-01-19 $150 Call → AAPL240119C00150000.US
    """
    od = signal.option_details
    expiry = _parse_expiry(od.expiry)
    if expiry is None:
        logger.warning("Cannot parse expiry string: %r", od.expiry)
        return None

    cp = "C" if od.option_type.value == "call" else "P"
    strike_padded = f"{int(od.strike * 1000):08d}"
    date_str = expiry.strftime("%y%m%d")

    return f"{signal.symbol.upper()}{date_str}{cp}{strike_padded}.US"


# ---------------------------------------------------------------------------
# Expiry parser
# ---------------------------------------------------------------------------

def _parse_expiry(raw: str) -> Optional[date]:
    """
    Parse a variety of expiry string formats to a concrete date.

    Handled formats (examples):
      "0dte"          → today
      "Jan 20"        → Jan 20 of current or next year
      "Jan 20, 2025"  → 2025-01-20
      "2025-01-20"    → 2025-01-20
      "1/20"          → Jan 20 of current or next year
    """
    raw = raw.strip()

    if raw.lower() == "0dte":
        return date.today()

    try:
        from dateutil import parser as dp

        # Parse without a year defaults to today's year via the default param
        default_dt = date.today().replace(day=1)
        import datetime
        dt = dp.parse(raw, default=datetime.datetime.combine(default_dt, datetime.time()))
        result = dt.date()

        # If the result is in the past and no explicit 4-digit year was in the string,
        # bump to next year (e.g. "Jan 20" typed in February means next January).
        has_explicit_year = bool(re.search(r"\b\d{4}\b", raw))
        if result < date.today() and not has_explicit_year:
            result = result.replace(year=result.year + 1)

        return result

    except Exception as exc:
        logger.debug("dateutil failed to parse %r: %s", raw, exc)
        return None


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------

class TradeExecutor:
    def __init__(self, broker: BrokerAdapter, risk_gate: RiskGate) -> None:
        self.broker = broker
        self.risk_gate = risk_gate

    async def execute(self, signal: TradeSignal) -> Optional[OrderResult]:
        allowed, reason = self.risk_gate.check(signal)
        if not allowed:
            logger.info(
                "Signal rejected [%s %s]: %s",
                signal.action.value, signal.symbol, reason,
            )
            return None

        is_buy = signal.action in _BUY_ACTIONS

        # Build broker-format symbol
        if signal.asset_type == AssetType.OPTION:
            broker_symbol = _option_symbol(signal)
            if broker_symbol is None:
                return None
        else:
            broker_symbol = _stock_symbol(signal.symbol)

        # Fetch current price for position sizing and fallback limit price
        try:
            current_price = await self.broker.get_quote(broker_symbol)
        except Exception as exc:
            logger.error("Quote fetch failed for %s: %s", broker_symbol, exc)
            return None

        if current_price <= 0:
            logger.warning("Zero/negative quote for %s, skipping", broker_symbol)
            return None

        # Determine limit price
        if signal.entry_price:
            limit_price = Decimal(str(signal.entry_price)).quantize(Decimal("0.01"))
        elif is_buy:
            # Slightly above market to improve fill probability
            limit_price = (current_price * Decimal("1.005")).quantize(Decimal("0.01"))
        else:
            limit_price = (current_price * Decimal("0.995")).quantize(Decimal("0.01"))

        # Calculate max quantity within USD cap
        max_usd = Decimal(str(self.risk_gate.max_usd_per_trade))

        if signal.asset_type == AssetType.OPTION:
            # 1 contract controls 100 shares; cost = premium * 100
            cost_per_contract = current_price * 100
            quantity = int((max_usd / cost_per_contract).to_integral_value(rounding=ROUND_DOWN))
        else:
            quantity = int((max_usd / limit_price).to_integral_value(rounding=ROUND_DOWN))

        if quantity < 1:
            logger.warning(
                "Computed quantity < 1 for %s (price=%s, cap=$%s) — skipping",
                broker_symbol, limit_price, self.risk_gate.max_usd_per_trade,
            )
            return None

        # Respect signal's own quantity if it's smaller
        if signal.quantity and 0 < int(signal.quantity) < quantity:
            quantity = int(signal.quantity)

        req = OrderRequest(
            symbol=broker_symbol,
            side="buy" if is_buy else "sell",
            quantity=quantity,
            limit_price=limit_price,
            note=f"conf={signal.confidence:.2f} | {signal.raw_snippet[:40]}",
        )

        logger.info(
            "Order → %s %s x%d @ $%s  (conf=%.2f)",
            req.side.upper(), req.symbol, req.quantity, req.limit_price, signal.confidence,
        )

        try:
            result = await self.broker.submit_order(req)
            logger.info(
                "Order submitted ✓  id=%s  status=%s",
                result.order_id, result.status,
            )
            return result
        except Exception as exc:
            logger.error("Order submission failed for %s: %s", broker_symbol, exc)
            return None
