# Discord Trade Tracker

A Discord bot that monitors specified users' messages, uses Gemini AI to extract structured trade signals, and automatically executes orders via the Longbridge (LongPort) broker API.

## Features

- **Real-time monitoring** — tracks messages and images from specified Discord users via the official Bot API
- **AI signal extraction** — Gemini parses free-form text and screenshots into structured trade signals (symbol, action, strike, expiry, confidence)
- **Risk gate** — filters signals below a confidence threshold and caps position size per trade
- **Longbridge execution** — submits day limit orders for US stocks and options
- **Dry-run mode** — logs orders without submitting them, for safe testing
- **SQLite audit log** — persists every raw message and analysis result locally

## Architecture

```
Discord message
    └─▶ bot.py (discord.py)
            └─▶ analyzer.py (Gemini)
                    └─▶ risk_gate.py
                            └─▶ executor.py
                                    └─▶ LongbridgeAdapter  ──▶ Longbridge API
                                        (or DryRunAdapter)
                    └─▶ storage.py (SQLite)
```

## Requirements

- Python 3.10+
- A Discord Bot token with `message_content` and `members` intents enabled
- A Google AI API key (Gemini)
- A Longbridge OpenAPI account (paper or live)

## Setup

**1. Install dependencies**

```bash
pip install -r requirements.txt
```

**2. Configure environment**

```bash
cp .env.example .env
```

Edit `.env` and fill in the required values:

```env
DISCORD_TOKEN=your_discord_bot_token
GOOGLE_API_KEY=your_google_api_key
TRACKED_USER_IDS=123456789,987654321

LONGPORT_APP_KEY=your_longbridge_app_key
LONGPORT_APP_SECRET=your_longbridge_app_secret
LONGPORT_ACCESS_TOKEN=your_longbridge_access_token

DRY_RUN=true          # set to false for live trading
MIN_CONFIDENCE=0.7
MAX_USD_PER_TRADE=1000
```

**3. Enable Discord bot intents**

In the [Discord Developer Portal](https://discord.com/developers/applications), under your bot's settings, enable:
- `Message Content Intent`
- `Server Members Intent`

**4. Run**

```bash
python main.py
```

## Configuration reference

| Variable | Required | Default | Description |
|---|---|---|---|
| `DISCORD_TOKEN` | ✓ | — | Discord bot token |
| `GOOGLE_API_KEY` | ✓ | — | Google AI (Gemini) API key |
| `GOOGLE_MODEL` | | `gemini-2.0-flash` | Gemini model name |
| `TRACKED_USER_IDS` | ✓ | — | Comma-separated Discord user IDs to monitor |
| `MONITORED_CHANNEL_IDS` | | _(all)_ | Restrict monitoring to specific channels |
| `MONITORED_GUILD_IDS` | | _(all)_ | Restrict monitoring to specific servers |
| `LONGPORT_APP_KEY` | | — | Longbridge app key (omit to disable execution) |
| `LONGPORT_APP_SECRET` | | — | Longbridge app secret |
| `LONGPORT_ACCESS_TOKEN` | | — | Longbridge access token |
| `DRY_RUN` | | `false` | Log orders without submitting (`true`/`false`) |
| `MIN_CONFIDENCE` | | `0.7` | Minimum AI confidence score (0–1) to execute |
| `MAX_USD_PER_TRADE` | | `1000` | Maximum USD value per single order |
| `DB_PATH` | | `trades.db` | SQLite database file path |
| `LOG_LEVEL` | | `INFO` | Logging level |

## Admin commands

Once the bot is in your server, use these commands (server admin only):

| Command | Description |
|---|---|
| `!trade recent [n]` | Show the last *n* trade signals (default 5, max 20) |
| `!trade tracking` | List which users are currently being monitored |

## Dry-run mode

Set `DRY_RUN=true` to test the full pipeline without submitting real orders. Orders are logged with a `DRYRUN-` prefix order ID. Market quotes are still fetched from the real API so position sizing is accurate.

```
[DRY RUN] BUY AAPL240620C00200000.US x4 @ $2.41  est_cost=$964.00  → fake_order_id=DRYRUN-A3F2C1B8
```

## Disclaimer

This project is for educational purposes. Automated trading carries significant financial risk. Always verify signals manually before enabling live trading.
