"""
DryRunAdapter — wraps any real BrokerAdapter and intercepts submit_order.

Orders are logged but never sent to the broker.
Market quotes still use the real adapter so price/quantity calculations
remain accurate.

Usage (in .env):
    DRY_RUN=true
"""
from __future__ import annotations

import logging
import uuid
from decimal import Decimal

from .base import BrokerAdapter, OrderRequest, OrderResult

logger = logging.getLogger(__name__)


class DryRunAdapter(BrokerAdapter):
    """
    Delegates get_quote() to the real adapter.
    Intercepts submit_order() — logs the order and returns a fake order ID.
    """

    def __init__(self, real: BrokerAdapter) -> None:
        self._real = real

    async def get_quote(self, symbol: str) -> Decimal:
        return await self._real.get_quote(symbol)

    async def submit_order(self, req: OrderRequest) -> OrderResult:
        fake_id = f"DRYRUN-{uuid.uuid4().hex[:8].upper()}"
        cost = req.limit_price * req.quantity
        if req.side == "buy":
            # options cost = premium * 100 * contracts
            pass  # cost is already limit_price * quantity (contracts for options)

        logger.info(
            "[DRY RUN] %s %s x%d @ $%s  est_cost=$%.2f  note=%r  → fake_order_id=%s",
            req.side.upper(),
            req.symbol,
            req.quantity,
            req.limit_price,
            float(cost),
            req.note,
            fake_id,
        )
        return OrderResult(
            order_id=fake_id,
            status="dry_run",
            symbol=req.symbol,
            side=req.side,
            quantity=req.quantity,
            limit_price=req.limit_price,
        )
