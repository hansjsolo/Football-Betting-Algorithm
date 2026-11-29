# Football in-play scanner

Runs `scanner.py` on GitHub Actions on a schedule (see `.github/workflows/scan.yml`).
Rules are v3.8 of the in-play Asian Handicap strategy: dominant pre-match favourites,
tiers A/B/C, windows 25–35′ / HT–65′ (tier A) / 55–65′, 1.70 minimum odds, battering at HT.

- `data/tracker_log.csv`: every tier A/B "PRICE NOW" entry, settled at full time.
- `data/state.json`: which Telegram alerts have already been sent.
- `data/seed_29nov_browser_tracker.csv`: day-1 results from the browser panel.

## Setup
1. Create a Telegram bot with @BotFather and send it any message.
2. Repo Settings → Secrets and variables → Actions → New repository secret:
   `TELEGRAM_TOKEN` = the bot token.
3. Actions tab → "scan" → Run workflow → mode `test-telegram` to check alerts arrive.
