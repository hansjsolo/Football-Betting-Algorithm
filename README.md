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

## Self-learning
When a pick settles, `learn.py` pulls the final stats and goal/red-card timeline and records what
happened after the pick (xG and shots after, who scored when) plus a reason tag:
`dominance_converted`, `late_winner`, `won_against_run`, `finishing`, `sucker_punch`,
`dominance_faded`, `blunt`, `conceded_equaliser`, `fav_red`, `opp_red`.
`data/lessons.md` is rebuilt after every settlement: hit rate vs break-even by tier, window,
price band, pre-match price, xG lead, SoT lead and league access, with patterns flagged once a
group has 8+ picks. These are hypotheses for review; the rules are never changed automatically.
A Telegram digest of overnight results and current lessons is sent at 08:00 UK.
