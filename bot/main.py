"""
Entry point — can be run from anywhere:
    python bot/main.py          # from project root
    python main.py              # from inside bot/
"""
import asyncio
import logging
import sys
from pathlib import Path

# Ensure src/ is importable regardless of working directory
sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.config import config
from src.bot import TradeTrackerBot


def _setup_logging() -> None:
    level = getattr(logging, config.LOG_LEVEL, logging.INFO)
    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    logging.basicConfig(level=level, format=fmt, stream=sys.stdout)
    # Quiet noisy third-party loggers
    logging.getLogger("discord").setLevel(logging.WARNING)
    logging.getLogger("aiohttp").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


async def main() -> None:
    _setup_logging()
    if not config.DISCORD_TOKEN:
        raise RuntimeError("DISCORD_TOKEN is not set — add it to .env")
    bot = TradeTrackerBot()
    async with bot:
        await bot.start(config.DISCORD_TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
