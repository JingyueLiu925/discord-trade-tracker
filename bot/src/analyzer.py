"""
Gemini-powered trade signal analyzer.

Uses the current `google-genai` SDK (google.genai).
Install: pip install google-genai
"""
from __future__ import annotations

import json
import logging
import re

import aiohttp
from google import genai
from google.genai import types

from .config import config
from .models import AnalysisResult, OptionDetails, OptionType, TradeAction, TradeSignal, AssetType

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------
_SYSTEM_PROMPT = """You are a financial trade signal extractor specialized in stock and options markets.

Your job is to analyze Discord messages from traders and extract structured trade signals.
A "trade signal" is any message where the author is indicating they are buying, selling,
watching, or planning to trade a financial instrument.

## Output format
Always respond with a single valid JSON object matching this schema:

{
  "is_trade_signal": boolean,
  "summary": string,
  "signals": [
    {
      "symbol": string,
      "asset_type": "stock"|"option"|"crypto"|"futures"|"unknown",
      "action": "buy"|"sell"|"buy_to_open"|"sell_to_close"|"buy_to_close"|"sell_to_open"|"hold"|"watch"|"unknown",
      "entry_price": number|null,
      "target_price": number|null,
      "stop_loss": number|null,
      "quantity": number|null,
      "option_details": {
        "option_type": "call"|"put"|null,
        "strike": number|null,
        "expiry": string|null,
        "contracts": number|null
      } | null,
      "confidence": number,
      "reasoning": string,
      "raw_snippet": string
    }
  ]
}

## Rules
- If the message is general chat, news commentary, or a meme with no trade intent, return is_trade_signal=false and an empty signals array.
- Extract ALL instruments mentioned, even if briefly.
- Infer asset_type from context clues: strike prices, "calls"/"puts", expiry dates → option; "$" + plain ticker → stock.
- For options: "buy"/"bought" map to "buy_to_open"; "sold"/"closed" map to "sell_to_close" unless context says otherwise.
- Normalize ticker symbols to uppercase.
- Do NOT invent prices or details not present in the message. Use null for unknown fields.
- confidence should reflect how certain you are the message is a real trade signal (not hypothetical, not a joke).
- Do NOT wrap the JSON in markdown code fences. Return raw JSON only.
"""


class TradeAnalyzer:
    def __init__(self) -> None:
        self._client: genai.Client | None = None
        self._model_name: str = ""

        if not config.GOOGLE_API_KEY:
            logger.error("GOOGLE_API_KEY not set — analyzer disabled")
            return

        self._client = genai.Client(api_key=config.GOOGLE_API_KEY)

        requested = config.GOOGLE_MODEL.removeprefix("models/")
        try:
            available = [
                m.name.removeprefix("models/")
                for m in self._client.models.list()
                if m.supported_actions and "generateContent" in m.supported_actions
            ]
            self._model_name = next(
                (m for m in available if m == requested or m.endswith(requested)),
                available[0] if available else "gemini-2.0-flash",
            )
        except Exception as exc:
            logger.warning("Could not list models (%s), using %s", exc, requested)
            self._model_name = requested or "gemini-2.0-flash"

        logger.info("Gemini model: %s", self._model_name)

    async def analyze(
        self,
        message_id: int,
        text: str,
        image_urls: list[str],
    ) -> AnalysisResult:
        if not self._client:
            return AnalysisResult(raw_message_id=message_id)

        parts: list = []
        if text:
            parts.append(text)

        for url in image_urls:
            part = await _fetch_image_part(url)
            if part:
                parts.append(part)

        if not parts:
            return AnalysisResult(raw_message_id=message_id)

        try:
            response = await self._client.aio.models.generate_content(
                model=self._model_name,
                contents=parts,
                config=types.GenerateContentConfig(
                    system_instruction=_SYSTEM_PROMPT,
                    response_mime_type="application/json",
                ),
            )
            raw_text = response.text.strip()
            raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text)
            raw_text = re.sub(r"\s*```$", "", raw_text).strip()

            logger.debug("Gemini output for msg %s: %s", message_id, raw_text)

            try:
                raw = json.loads(raw_text)
            except json.JSONDecodeError:
                logger.warning("Gemini response not valid JSON for msg %s: %s", message_id, raw_text)
                return AnalysisResult(raw_message_id=message_id)

            return _parse_result(message_id, raw)

        except Exception as exc:
            logger.error("Gemini API error for message %s: %s", message_id, exc)
            return AnalysisResult(raw_message_id=message_id)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _fetch_image_part(url: str) -> "types.Part | None":
    """Download an image and return a genai Part."""
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    return None
                content_type = resp.headers.get("Content-Type", "").split(";")[0].strip()
                if not content_type.startswith("image/"):
                    return None
                data = await resp.read()
                return types.Part.from_bytes(data=data, mime_type=content_type)
    except Exception as exc:
        logger.warning("Failed to fetch image %s: %s", url, exc)
        return None


def _parse_result(message_id: int, raw: dict) -> AnalysisResult:
    signals: list[TradeSignal] = []

    for s in raw.get("signals", []):
        opt_raw = s.get("option_details")
        option_details = None
        if opt_raw:
            option_details = OptionDetails(
                option_type=_safe_enum(OptionType, opt_raw.get("option_type")),
                strike=opt_raw.get("strike"),
                expiry=opt_raw.get("expiry"),
                contracts=opt_raw.get("contracts"),
            )

        signals.append(
            TradeSignal(
                symbol=(s.get("symbol") or "").upper(),
                asset_type=_safe_enum(AssetType, s.get("asset_type"), AssetType.UNKNOWN),
                action=_safe_enum(TradeAction, s.get("action"), TradeAction.UNKNOWN),
                entry_price=s.get("entry_price"),
                target_price=s.get("target_price"),
                stop_loss=s.get("stop_loss"),
                quantity=s.get("quantity"),
                option_details=option_details,
                confidence=float(s.get("confidence", 0.0)),
                reasoning=s.get("reasoning", ""),
                raw_snippet=s.get("raw_snippet", ""),
            )
        )

    return AnalysisResult(
        is_trade_signal=bool(raw.get("is_trade_signal", False)),
        signals=signals,
        summary=raw.get("summary", ""),
        raw_message_id=message_id,
    )


def _safe_enum(enum_cls, value, default=None):
    try:
        return enum_cls(value) if value is not None else default
    except ValueError:
        return default
