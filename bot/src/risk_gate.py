"""
Risk gate — decides whether a TradeSignal is safe to execute.

Checks performed (in order):
  1. Confidence threshold
  2. Action must be executable (not WATCH / HOLD / UNKNOWN)
  3. Asset type must be stock or option
  4. Options must have complete details (expiry, strike, call/put)
"""
from __future__ import annotations

import logging

from .models import AssetType, TradeAction, TradeSignal

logger = logging.getLogger(__name__)

_EXECUTABLE_ACTIONS = {
    TradeAction.BUY,
    TradeAction.SELL,
    TradeAction.BUY_TO_OPEN,
    TradeAction.SELL_TO_CLOSE,
    TradeAction.BUY_TO_CLOSE,
    TradeAction.SELL_TO_OPEN,
}


class RiskGate:
    def __init__(
        self,
        min_confidence: float = 0.7,
        max_usd_per_trade: float = 1000.0,
    ) -> None:
        self.min_confidence = min_confidence
        self.max_usd_per_trade = max_usd_per_trade

    def check(self, signal: TradeSignal) -> tuple[bool, str]:
        """
        Returns (allowed, reason).
        If allowed is False, reason explains why the signal was rejected.
        """
        if signal.confidence < self.min_confidence:
            return False, (
                f"confidence {signal.confidence:.2f} below threshold {self.min_confidence}"
            )

        if signal.action not in _EXECUTABLE_ACTIONS:
            return False, f"action '{signal.action.value}' is not executable"

        if signal.asset_type not in (AssetType.STOCK, AssetType.OPTION):
            return False, f"unsupported asset type '{signal.asset_type.value}'"

        if signal.asset_type == AssetType.OPTION:
            od = signal.option_details
            if not od:
                return False, "option signal missing option_details"
            if od.option_type is None:
                return False, "option signal missing call/put type"
            if od.strike is None:
                return False, "option signal missing strike price"
            if not od.expiry:
                return False, "option signal missing expiry date"

        return True, "ok"
