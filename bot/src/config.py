"""
Configuration loader — reads from .env and validates required fields.
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# Always load bot/.env regardless of the working directory
load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _parse_id_list(value: str) -> set[int]:
    """Parse a comma-separated string of integer IDs into a set."""
    if not value or not value.strip():
        return set()
    return {int(v.strip()) for v in value.split(",") if v.strip()}


class Config:
    DISCORD_TOKEN: str = os.getenv("DISCORD_TOKEN", "")
    GOOGLE_API_KEY: str = os.getenv("GOOGLE_API_KEY", "")
    GOOGLE_MODEL: str = os.getenv("GOOGLE_MODEL", "gemini-2.0-flash")

    # Which users to track (empty set = track nobody — bot will warn)
    TRACKED_USER_IDS: set[int] = _parse_id_list(os.getenv("TRACKED_USER_IDS", ""))

    # Which channels/guilds to monitor (empty = all accessible)
    MONITORED_CHANNEL_IDS: set[int] = _parse_id_list(os.getenv("MONITORED_CHANNEL_IDS", ""))
    MONITORED_GUILD_IDS: set[int] = _parse_id_list(os.getenv("MONITORED_GUILD_IDS", ""))

    DB_PATH: str = os.getenv("DB_PATH", "trades.db")
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()
    SIGNAL_WEBHOOK_URL: str = os.getenv("SIGNAL_WEBHOOK_URL", "")

    # Longbridge broker credentials
    LONGPORT_APP_KEY: str = os.getenv("LONGPORT_APP_KEY", "")
    LONGPORT_APP_SECRET: str = os.getenv("LONGPORT_APP_SECRET", "")
    LONGPORT_ACCESS_TOKEN: str = os.getenv("LONGPORT_ACCESS_TOKEN", "")

    # Risk controls
    MIN_CONFIDENCE: float = float(os.getenv("MIN_CONFIDENCE", "0.7"))
    MAX_USD_PER_TRADE: float = float(os.getenv("MAX_USD_PER_TRADE", "1000.0"))


config = Config()
