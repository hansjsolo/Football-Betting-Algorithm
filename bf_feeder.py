"""Betfair price feeder — runs on Hans's PC (UK) as a GitHub self-hosted runner job.

Betfair refuses logins from GitHub's US servers, so the cloud scanner can't read Betfair itself.
This loop runs where Betfair allows it, reads the cloud scanner's live board, looks up the Betfair
Exchange back prices for every A/B/D pick, and publishes data/bf_live.json. The cloud scanner uses
those prices when the file is under 5 minutes old, and bet365's otherwise. Read-only: never bets.

Usage: python bf_feeder.py [minutes]
"""
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

import betfair
import sofa

RAW = "https://raw.githubusercontent.com/hansjsolo/Football-Betting-Algorithm/main/data/live.json"
OUT = Path(__file__).parent / "data" / "bf_live.json"


def git(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=90)


def once():
    board = requests.get(RAW, params={"t": int(time.time())}, timeout=20).json().get("board", [])
    prices, debug, sofa_stats = {}, {"inplay_events": len(betfair._events())}, {}
    for g in board:
        if g.get("reason") == "no stats feed for this match":  # Flashscore has nothing: try SofaScore
            h, _, a = g["match"].partition(" v ")
            st, dbg = sofa.stats(h, a)
            if st:
                sofa_stats[g["id"]] = st
            debug["sofa:" + g["match"]] = dbg
        if g.get("tier") not in ("A", "B", "C", "D"):
            continue
        home, _, away = g["match"].partition(" v ")
        bo = betfair.match_odds(home, away)
        debug[g["match"]] = {"closest": betfair._S.get("last_find"), "priced": bool(bo), "ah_market": betfair._S.get("ah_market")}
        if bo:
            fav_home = g.get("fav", "") == home
            prices[g["id"]] = dict(match=g["match"], fav=g.get("fav"), fav_back=bo.get("home" if fav_home else "away"),
                                   home=bo.get("home"), away=bo.get("away"), draw=bo.get("draw"), matched=bo.get("matched"),
                                   home_lay=bo.get("home_lay"), away_lay=bo.get("away_lay"),
                                   fav_ah=bo.get("ah_home" if fav_home else "ah_away") or {})
    OUT.write_text(json.dumps(dict(ts=datetime.now(timezone.utc).isoformat(timespec="seconds"), prices=prices, sofa=sofa_stats, debug=debug), indent=1))
    return len(board), prices


def main(minutes):
    if not betfair.enabled():
        sys.exit("Betfair secrets missing: BF_APP_KEY, BF_USERNAME, BF_PASSWORD, BF_CERT, BF_KEY")
    if not betfair._login():
        sys.exit("Betfair login failed (see message above)")
    end = time.time() + minutes * 60
    while time.time() < end:
        t0 = time.time()
        try:
            n, prices = once()
            print(f"{datetime.now():%H:%M} board {n} · Betfair prices for {len(prices)}: "
                  + ", ".join(f"{p['fav']} {p['fav_back']}" for p in prices.values()), flush=True)
            git("git add data/bf_live.json")
            git('git diff --cached --quiet || git commit -qm "betfair prices"')
            git("git pull -q --rebase -X theirs || git rebase --abort")
            git("git push -q")
        except Exception as ex:  # noqa: BLE001
            print("feeder error:", ex)
        time.sleep(max(10, 60 - (time.time() - t0)))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 340)
