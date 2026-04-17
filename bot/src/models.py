"""
Pydantic models for trade signals and raw Discord messages.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class AssetType(str, Enum):
    STOCK = "stock"
    OPTION = "option"
    CRYPTO = "crypto"
    FUTURES = "futures"
    UNKNOWN = "unknown"


class TradeAction(str, Enum):
    BUY = "buy"
    SELL = "sell"
    BUY_TO_OPEN = "buy_to_open"
    SELL_TO_CLOSE = "sell_to_close"
    BUY_TO_CLOSE = "buy_to_close"
    SELL_TO_OPEN = "sell_to_open"
    HOLD = "hold"
    WATCH = "watch"
    UNKNOWN = "unknown"


class OptionType(str, Enum):
    CALL = "call"
    PUT = "put"


class OptionDetails(BaseModel):
    """Extra fields populated when asset_type == OPTION."""
    option_type: Optional[OptionType] = None
    strike: Optional[float] = None
    expiry: Optional[str] = None        # e.g. "2025-06-20" or "Jun 20" as-is from message
    contracts: Optional[int] = None


class TradeSignal(BaseModel):
    """
    Structured trade signal extracted by the AI from a single Discord message.
    A message may contain multiple signals (e.g. "buying AAPL calls and TSLA puts").
    """
    # Core fields
    symbol: str = Field(description="Ticker symbol, e.g. AAPL, SPY, BTC")
    asset_type: AssetType = AssetType.UNKNOWN
    action: TradeAction = TradeAction.UNKNOWN

    # Price / sizing (all optional — not always present in messages)
    entry_price: Optional[float] = None
    target_price: Optional[float] = None
    stop_loss: Optional[float] = None
    quantity: Optional[float] = None        # shares or contracts

    # Options-specific
    option_details: Optional[OptionDetails] = None

    # Confidence & reasoning
    confidence: float = Field(default=0.0, ge=0.0, le=1.0,
                              description="AI confidence 0–1 that this is a real trade signal")
    reasoning: str = Field(default="", description="Brief AI explanation of its interpretation")

    # Raw context preserved for audit
    raw_snippet: str = Field(default="", description="Relevant excerpt from the original message")


class AnalysisResult(BaseModel):
    """Full result returned by the AI analyzer for one Discord message."""
    is_trade_signal: bool = False
    signals: list[TradeSignal] = Field(default_factory=list)
    summary: str = Field(default="", description="Human-readable one-line summary")
    raw_message_id: int = 0
    analyzed_at: datetime = Field(default_factory=datetime.utcnow)


class RawMessage(BaseModel):
    """Captured Discord message before analysis."""
    message_id: int
    guild_id: Optional[int]
    channel_id: int
    author_id: int
    author_name: str
    content: str
    image_urls: list[str] = Field(default_factory=list)
    created_at: datetime
    captured_at: datetime = Field(default_factory=datetime.utcnow)
