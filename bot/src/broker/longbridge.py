"""
Longbridge (LongPort) broker adapter.

Credentials are read from environment variables:
  LONGPORT_APP_KEY
  LONGPORT_APP_SECRET
  LONGPORT_ACCESS_TOKEN

Set DRY_RUN=true to log orders without sending them to the broker.
Quotes are still fetched from the real API so sizing calculations are accurate.

Install: pip install longport
"""
from __future__ import annotations

import asyncio
import logging
import os
from decimal import Decimal

from longport.openapi import (
    Config,
    OrderSide,
    OrderType,
    QuoteContext,
    TimeInForceType,
    TradeContext,
)

from .base import BrokerAdapter, OrderRequest, OrderResult

logger = logging.getLogger(__name__)


def _make_config() -> Config:
    return Config(
        app_key=os.environ["LONGPORT_APP_KEY"],
        app_secret=os.environ["LONGPORT_APP_SECRET"],
        access_token=os.environ["LONGPORT_ACCESS_TOKEN"],
    )


def build_adapter() -> BrokerAdapter:
    """
    Factory — returns a DryRunAdapter wrapping LongbridgeAdapter when
    DRY_RUN=true, otherwise returns a plain LongbridgeAdapter.
    """
    adapter: BrokerAdapter = LongbridgeAdapter()
    if os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes"):
        from .dryrun import DryRunAdapter
        logger.info("DRY_RUN mode — orders will be logged but NOT submitted")
        return DryRunAdapter(adapter)
    return adapter


class LongbridgeAdapter(BrokerAdapter):
    """
    Thin async wrapper around the synchronous longport SDK.
    Each call creates a fresh context; connection pooling is handled by the SDK.
    """

    async def get_quote(self, symbol: str) -> Decimal:
        def _fetch() -> Decimal:
            ctx = QuoteContext(_make_config())
            quotes = ctx.quote([symbol])
            if not quotes:
                raise RuntimeError(f"No quote returned for {symbol}")
            price = quotes[0].last_done
            if price is None or price <= 0:
                raise RuntimeError(f"Invalid price {price} for {symbol}")
            return Decimal(str(price))

        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, _fetch)

    async def submit_order(self, req: OrderRequest) -> OrderResult:
        def _submit() -> OrderResult:
            ctx = TradeContext(_make_config())
            side = OrderSide.Buy if req.side == "buy" else OrderSide.Sell
            resp = ctx.submit_order(
                symbol=req.symbol,
                order_type=OrderType.LO,
                side=side,
                submitted_quantity=req.quantity,
                time_in_force=TimeInForceType.Day,
                submitted_price=req.limit_price,
                remark=req.note[:64] if req.note else "",
            )
            return OrderResult(
                order_id=resp.order_id,
                status="submitted",
                symbol=req.symbol,
                side=req.side,
                quantity=req.quantity,
                limit_price=req.limit_price,
            )

        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, _submit)
