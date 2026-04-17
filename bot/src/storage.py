"""
Async SQLite storage for raw messages and extracted trade signals.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime

import aiosqlite

from .models import AnalysisResult, RawMessage, TradeSignal

logger = logging.getLogger(__name__)

_CREATE_RAW = """
CREATE TABLE IF NOT EXISTS raw_messages (
    message_id   INTEGER PRIMARY KEY,
    guild_id     INTEGER,
    channel_id   INTEGER NOT NULL,
    author_id    INTEGER NOT NULL,
    author_name  TEXT NOT NULL,
    content      TEXT NOT NULL,
    image_urls   TEXT NOT NULL DEFAULT '[]',
    created_at   TEXT NOT NULL,
    captured_at  TEXT NOT NULL
);
"""

_CREATE_SIGNALS = """
CREATE TABLE IF NOT EXISTS trade_signals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id      INTEGER NOT NULL,
    author_id       INTEGER NOT NULL,
    analyzed_at     TEXT NOT NULL,
    is_trade_signal INTEGER NOT NULL,
    summary         TEXT NOT NULL,
    signals_json    TEXT NOT NULL,
    FOREIGN KEY (message_id) REFERENCES raw_messages(message_id)
);
"""


class Storage:
    def __init__(self, db_path: str) -> None:
        self._path = db_path
        self._db: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self._db = await aiosqlite.connect(self._path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute(_CREATE_RAW)
        await self._db.execute(_CREATE_SIGNALS)
        await self._db.commit()
        logger.info("Storage connected: %s", self._path)

    async def close(self) -> None:
        if self._db:
            await self._db.close()

    # ------------------------------------------------------------------
    # Raw messages
    # ------------------------------------------------------------------

    async def save_raw_message(self, msg: RawMessage) -> None:
        await self._db.execute(
            """
            INSERT OR IGNORE INTO raw_messages
                (message_id, guild_id, channel_id, author_id, author_name,
                 content, image_urls, created_at, captured_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                msg.message_id,
                msg.guild_id,
                msg.channel_id,
                msg.author_id,
                msg.author_name,
                msg.content,
                json.dumps(msg.image_urls),
                msg.created_at.isoformat(),
                msg.captured_at.isoformat(),
            ),
        )
        await self._db.commit()

    # ------------------------------------------------------------------
    # Analysis results
    # ------------------------------------------------------------------

    async def save_analysis(self, author_id: int, result: AnalysisResult) -> None:
        await self._db.execute(
            """
            INSERT INTO trade_signals
                (message_id, author_id, analyzed_at, is_trade_signal, summary, signals_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                result.raw_message_id,
                author_id,
                result.analyzed_at.isoformat(),
                int(result.is_trade_signal),
                result.summary,
                json.dumps([s.model_dump() for s in result.signals], default=str),
            ),
        )
        await self._db.commit()

    async def get_signals_for_user(self, author_id: int, limit: int = 50) -> list[dict]:
        async with self._db.execute(
            """
            SELECT ts.*, rm.author_name, rm.content
            FROM trade_signals ts
            JOIN raw_messages rm ON ts.message_id = rm.message_id
            WHERE ts.author_id = ? AND ts.is_trade_signal = 1
            ORDER BY ts.analyzed_at DESC
            LIMIT ?
            """,
            (author_id, limit),
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def get_recent_signals(self, limit: int = 20) -> list[dict]:
        async with self._db.execute(
            """
            SELECT ts.*, rm.author_name
            FROM trade_signals ts
            JOIN raw_messages rm ON ts.message_id = rm.message_id
            WHERE ts.is_trade_signal = 1
            ORDER BY ts.analyzed_at DESC
            LIMIT ?
            """,
            (limit,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(r) for r in rows]
