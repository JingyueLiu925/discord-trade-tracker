"""
Discord bot — monitors specified users and triggers the AI analyzer
on every new message they post.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

import aiohttp
import discord
from discord.ext import commands

from .analyzer import TradeAnalyzer
from .broker.longbridge import build_adapter
from .config import config
from .executor import TradeExecutor
from .models import AnalysisResult, RawMessage
from .risk_gate import RiskGate
from .storage import Storage

logger = logging.getLogger(__name__)


class TradeTrackerBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True   # required to read message text
        intents.members = True           # required to resolve usernames

        super().__init__(
            command_prefix="!trade ",
            intents=intents,
            help_command=None,
        )

        self.storage = Storage(config.DB_PATH)
        self.analyzer = TradeAnalyzer()

        if config.LONGPORT_APP_KEY:
            risk_gate = RiskGate(
                min_confidence=config.MIN_CONFIDENCE,
                max_usd_per_trade=config.MAX_USD_PER_TRADE,
            )
            self.executor: TradeExecutor | None = TradeExecutor(
                build_adapter(), risk_gate
            )
            logger.info(
                "Trade execution enabled — conf≥%.2f  max_per_trade=$%.0f",
                config.MIN_CONFIDENCE,
                config.MAX_USD_PER_TRADE,
            )
        else:
            self.executor = None
            logger.info("LONGPORT_APP_KEY not set — running in signal-monitor-only mode")

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def setup_hook(self) -> None:
        await self.storage.connect()
        await self.add_cog(AdminCog(self))
        logger.info(
            "Bot ready. Tracking %d user(s): %s",
            len(config.TRACKED_USER_IDS),
            config.TRACKED_USER_IDS or "(none — set TRACKED_USER_IDS)",
        )

    async def close(self) -> None:
        await self.storage.close()
        await super().close()

    async def _validate_monitor_permissions(self) -> None:
        if config.MONITORED_GUILD_IDS:
            configured_guilds = sorted(config.MONITORED_GUILD_IDS)
            accessible_guilds = sorted(g.id for g in self.guilds)
            logger.info(
                "Monitoring guilds: configured=%s accessible=%s",
                configured_guilds,
                accessible_guilds,
            )
            for guild_id in configured_guilds:
                guild = self.get_guild(guild_id)
                if guild is None:
                    logger.warning(
                        "Monitored guild %s is not accessible. Bot may not be a member or may not have guild access.",
                        guild_id,
                    )
                else:
                    logger.info("Monitored guild %s accessible as %s", guild_id, guild.name)
        else:
            logger.info("No monitored guild IDs configured; bot will accept messages from all guilds.")

        if config.MONITORED_CHANNEL_IDS:
            configured_channels = sorted(config.MONITORED_CHANNEL_IDS)
            for channel_id in configured_channels:
                channel = self.get_channel(channel_id)
                if channel is None:
                    try:
                        channel = await self.fetch_channel(channel_id)
                    except discord.NotFound:
                        logger.warning(
                            "Monitored channel %s not found. Channel ID may be invalid or bot lacks permission.",
                            channel_id,
                        )
                        continue
                    except discord.Forbidden:
                        logger.warning(
                            "Monitored channel %s is forbidden. Bot cannot access it; check channel permissions.",
                            channel_id,
                        )
                        continue
                    except discord.HTTPException as exc:
                        logger.warning(
                            "Failed to fetch monitored channel %s: %s",
                            channel_id,
                            exc,
                        )
                        continue
                    else:
                        logger.info(
                            "Monitored channel %s fetched successfully; it may not have been cached yet.",
                            channel_id,
                        )

                if isinstance(channel, discord.abc.GuildChannel):
                    guild = channel.guild
                    member = guild.me or guild.get_member(self.user.id)
                    if member is None:
                        logger.warning(
                            "Bot guild member object not found for channel %s (%s). It may not be fully cached yet.",
                            channel_id,
                            channel,
                        )
                        continue

                    perms = channel.permissions_for(member)
                    if not perms.view_channel:
                        logger.warning(
                            "Bot cannot view monitored channel %s (%s). Grant View Channel permission.",
                            channel_id,
                            channel,
                        )
                    if not perms.read_message_history:
                        logger.warning(
                            "Bot cannot read message history in monitored channel %s (%s). Grant Read Message History permission.",
                            channel_id,
                            channel,
                        )
                    if perms.view_channel and perms.read_message_history:
                        logger.info(
                            "Bot has access to monitored channel %s (%s).",
                            channel_id,
                            channel,
                        )
                else:
                    logger.warning(
                        "Monitored channel %s is not a guild channel.",
                        channel_id,
                    )
        else:
            logger.info("No monitored channel IDs configured; bot will accept messages from all channels.")

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    async def on_ready(self) -> None:
        logger.info("Logged in as %s (id=%s)", self.user, self.user.id)
        if not config.TRACKED_USER_IDS:
            logger.warning(
                "TRACKED_USER_IDS is empty — bot will not track anyone. "
                "Add user IDs to .env and restart."
            )
        await self._validate_monitor_permissions()

    async def on_message(self, message: discord.Message) -> None:
        # Ignore own messages and bots
        if message.author.bot:
            return

        # Ignore authors we're not tracking
        if message.author.id not in config.TRACKED_USER_IDS:
            return

        # Filter by guild if configured
        if config.MONITORED_GUILD_IDS and (
            not message.guild or message.guild.id not in config.MONITORED_GUILD_IDS
        ):
            logger.debug(
                "Ignoring message %s from guild %s because guild is not monitored.",
                message.id,
                message.guild.id if message.guild else None,
            )
            return

        # Filter by channel if configured
        if config.MONITORED_CHANNEL_IDS and message.channel.id not in config.MONITORED_CHANNEL_IDS:
            logger.debug(
                "Ignoring message %s from channel %s because channel is not monitored.",
                message.id,
                message.channel.id,
            )
            return

        await self._handle_tracked_message(message)

        # Still process commands
        await self.process_commands(message)

    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        """Re-analyze edited messages from tracked users."""
        if after.author.bot or after.author.id not in config.TRACKED_USER_IDS:
            return
        if before.content == after.content and before.attachments == after.attachments:
            return   # nothing changed that matters
        logger.info("Tracked user edited message %s — re-analyzing", after.id)
        await self._handle_tracked_message(after)

    # ------------------------------------------------------------------
    # Core pipeline
    # ------------------------------------------------------------------

    async def _handle_tracked_message(self, message: discord.Message) -> None:
        image_urls = _extract_image_urls(message)

        raw = RawMessage(
            message_id=message.id,
            guild_id=message.guild.id if message.guild else None,
            channel_id=message.channel.id,
            author_id=message.author.id,
            author_name=str(message.author),
            content=message.content or "",
            image_urls=image_urls,
            created_at=message.created_at.replace(tzinfo=timezone.utc)
            if message.created_at.tzinfo is None
            else message.created_at,
        )

        logger.info(
            "[%s] Message from %s (id=%s): %r  images=%d",
            _channel_label(message),
            message.author,
            message.id,
            (message.content or "")[:120],
            len(image_urls),
        )

        await self.storage.save_raw_message(raw)

        result = await self.analyzer.analyze(
            message_id=message.id,
            text=message.content or "",
            image_urls=image_urls,
        )

        await self.storage.save_analysis(author_id=message.author.id, result=result)

        if result.is_trade_signal:
            _log_signals(message, result)
            await self._forward_signal(message, result)
            if self.executor:
                for signal in result.signals:
                    await self.executor.execute(signal)
        else:
            logger.debug("Message %s: no trade signal detected.", message.id)

    # ------------------------------------------------------------------
    # Optional downstream webhook
    # ------------------------------------------------------------------

    async def _forward_signal(self, message: discord.Message, result: AnalysisResult) -> None:
        if not config.SIGNAL_WEBHOOK_URL:
            return
        payload = {
            "message_id": message.id,
            "author": str(message.author),
            "channel": _channel_label(message),
            "summary": result.summary,
            "signals": [s.model_dump() for s in result.signals],
            "analyzed_at": result.analyzed_at.isoformat(),
        }
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    config.SIGNAL_WEBHOOK_URL,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as resp:
                    if resp.status not in (200, 201, 202, 204):
                        logger.warning("Webhook returned %s", resp.status)
        except Exception as exc:
            logger.error("Webhook delivery failed: %s", exc)


# ---------------------------------------------------------------------------
# Admin commands cog
# ---------------------------------------------------------------------------

class AdminCog(commands.Cog):
    """Simple admin commands (only usable by server admins)."""

    def __init__(self, bot: TradeTrackerBot) -> None:
        self.bot = bot

    def _is_admin(self, ctx: commands.Context) -> bool:
        if ctx.guild is None:
            return False
        return ctx.author.guild_permissions.administrator

    @commands.command(name="recent")
    async def recent_signals(self, ctx: commands.Context, limit: int = 5) -> None:
        """Show the most recent trade signals (admin only)."""
        if not self._is_admin(ctx):
            return
        rows = await self.bot.storage.get_recent_signals(limit=min(limit, 20))
        if not rows:
            await ctx.send("No trade signals recorded yet.")
            return
        lines = ["**Recent trade signals:**"]
        for row in rows:
            sigs = json.loads(row["signals_json"])
            symbols = ", ".join(s["symbol"] for s in sigs) or "?"
            lines.append(
                f"• `{row['author_name']}` — {row['summary'] or symbols}  "
                f"_(analyzed {row['analyzed_at'][:16]})_"
            )
        await ctx.send("\n".join(lines))

    @commands.command(name="tracking")
    async def show_tracking(self, ctx: commands.Context) -> None:
        """Show which users are currently being tracked."""
        if not self._is_admin(ctx):
            return
        if not config.TRACKED_USER_IDS:
            await ctx.send("Not tracking anyone. Set TRACKED_USER_IDS in .env.")
            return
        names = []
        for uid in config.TRACKED_USER_IDS:
            user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            names.append(f"`{user}` (id={uid})" if user else f"id={uid}")
        await ctx.send("**Tracking:** " + ", ".join(names))


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------

def _extract_image_urls(message: discord.Message) -> list[str]:
    urls: list[str] = []
    for att in message.attachments:
        if att.content_type and att.content_type.startswith("image/"):
            urls.append(att.url)
    for embed in message.embeds:
        if embed.image and embed.image.url:
            urls.append(embed.image.url)
        if embed.thumbnail and embed.thumbnail.url:
            urls.append(embed.thumbnail.url)
    return urls


def _channel_label(message: discord.Message) -> str:
    guild = message.guild.name if message.guild else "DM"
    return f"{guild}/#{message.channel}"


def _log_signals(message: discord.Message, result: AnalysisResult) -> None:
    logger.info(
        "TRADE SIGNAL from %s | %s",
        message.author,
        result.summary or "(no summary)",
    )
    for sig in result.signals:
        parts = [f"  {sig.action.value.upper()} {sig.symbol} ({sig.asset_type.value})"]
        if sig.entry_price:
            parts.append(f"@ ${sig.entry_price}")
        if sig.option_details:
            od = sig.option_details
            parts.append(
                f"| {od.option_type.value if od.option_type else '?'} "
                f"strike={od.strike} exp={od.expiry}"
            )
        parts.append(f"[conf={sig.confidence:.2f}]")
        logger.info(" ".join(parts))
