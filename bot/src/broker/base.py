"""
Abstract broker interface.
All broker adapters must implement BrokerAdapter.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal


@dataclass
class OrderRequest:
    symbol: str          # broker-format symbol, e.g. "AAPL.US" or "AAPL240119C00150000.US"
    side: str            # "buy" | "sell"
    quantity: int        # shares for stocks, contracts for options
    limit_price: Decimal
    note: str = field(default="")


@dataclass
class OrderResult:
    order_id: str
    status: str
    symbol: str
    side: str
    quantity: int
    limit_price: Decimal


class BrokerAdapter(ABC):

    @abstractmethod
    async def get_quote(self, symbol: str) -> Decimal:
        """Return the latest price for *symbol* (last done or mid price)."""

    @abstractmethod
    async def submit_order(self, req: OrderRequest) -> OrderResult:
        """Submit a day limit order and return the result."""
