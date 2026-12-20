"""In-play football scanner (v3.8 rules), run every few minutes by GitHub Actions.

Each run:
  1. reads Flashscore's live feed and, for every live match 20-70', its stats and odds;
  2. scores dominant pre-match favourites into tiers A/B/C (same rules as the browser panel);
  3. logs tier A/B "PRICE NOW" entries to data/tracker_log.csv and settles them at full time;
  4. sends Telegram alerts: new tier A/B PRICE NOW (watch / >=1.70 BET / check price),
     and a second alert when a watched 0-0 match reaches the 1.70 floor.

Secrets (repo Settings -> Secrets and variables -> Actions):
  TELEGRAM_TOKEN    bot token from @BotFather (required for alerts)
  TELEGRAM_CHAT_ID  optional; if missing, the chat of the latest message sent to the bot is used
"""
import csv
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import learn

FEED = "https://local-global.flashscore.ninja/2/x/feed/"
ODDS = ("https://global.ds.lsapp.eu/odds/pq_graphql?_hash=oce&eventId={}&projectId=2"
        "&geoIpCode=GB&geoIpSubdivisionCode=GBENG")
HEADERS = {
    "x-fsign": "SW9D1eZo",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Referer": "https://www.flashscore.com/",
    "Origin": "https://www.flashscore.com",
}
FLOOR = 1.70
NOT_ON_BETFAIR = ["IRAQ", "LEBANON", "RWANDA", "SAN MARINO", "U23", "I.LEAGUE CUP"]
DATA = Path(__file__).parent / "data"
LOG = DATA / "tracker_log.csv"
BF = {}
SOFA = {}  # SofaScore stats from the PC feeder for games Flashscore has none for (5 Dec)
MYBETS = DATA / "my_bets.csv"  # Hans's real Betfair bets, logged from his screenshots
STATE = DATA / "state.json"
FIELDS = ["key", "id", "logged_utc", "tier", "score", "state", "entry", "league", "match", "minute",
          "score_at_log", "fav_side", "fav", "lead", "prematch", "live_price", "shots", "sot", "xg",
          "poss", "not_on_betfair", "shadow_score", "shadow_tier", "sot_gate", "n_teams", "fav_rank", "opp_rank", "fav_ppg", "opp_ppg", "fav_gd_pg",
          "opp_gd_pg", "fav_form5", "opp_form5", "fav_form_pts", "opp_form_pts", "final", "rest_margin", "fav_scored_again", "result", "settled_utc",
          "xg_after", "shots_after", "fav_goal_mins", "opp_goal_mins", "why_tag", "why", "stats_src", "bf_back", "bf_lay", "ah_rest05", "ah_rest1"]

_ODDS_DEBUG = False
S = requests.Session()
S.headers.update(HEADERS)


# ---------- Flashscore data ----------
def parse_feed(text):
    out, league, zee, zc = [], "", None, None
    for seg in text.split("¬~"):
        o = {}
        for p in seg.split("¬"):
            if "÷" in p:
                k, v = p.split("÷", 1)
                o[k.lstrip("~")] = v
        if "ZA" in o:
            league, zee, zc = o["ZA"], o.get("ZEE"), o.get("ZC")
        if "AA" in o:
            num = lambda k: int(o.get(k) or 0)
            out.append(dict(id=o["AA"], league=league, zee=zee, zc=zc, home=o.get("AE", ""), away=o.get("AF", ""),
                            hid=o.get("JA"), aid=o.get("JB"), ab=o.get("AB"), ac=o.get("AC"),
                            ao=num("AO"), ad=num("AD"), hg=num("AG"), ag=num("AH"),
                            hr=num("AJ"), ar=num("AK")))
    return out


def feed(day):
    r = S.get(f"{FEED}f_1_{day}_0_en_1", timeout=20)
    r.raise_for_status()
    return parse_feed(r.text)


def minute_of(m):
    """Flashscore status codes: 12 = 1st half, 38 = half time, 13 = 2nd half (others ignored)."""
    now = time.time()
    if m["ac"] == "38":
        return "HT"
    if m["ac"] == "12":
        return min(45, int((now - (m["ao"] or m["ad"])) // 60) + 1)
    if m["ac"] == "13" and m["ao"]:
        return min(90, 45 + int((now - m["ao"]) // 60) + 1)
    return None


def stats(mid):
    t = S.get(f"{FEED}df_st_1_{mid}", timeout=20).text
    sec = {}
    for part in t.split("SE÷")[1:]:
        name = part.split("¬")[0]
        o = {}
        for s in part.split("¬~"):
            d = {}
            for p in s.split("¬"):
                if "÷" in p:
                    k, v = p.split("÷", 1)
                    d[k] = v
            if "SG" in d and d["SG"] not in o:
                try:
                    o[d["SG"]] = (float(d.get("SH", "0").rstrip("%").split()[0] or 0),
                                  float(d.get("SI", "0").rstrip("%").split()[0] or 0))
                except ValueError:
                    pass
        sec[name] = o
    return sec


def odds(m):
    global _ODDS_DEBUG
    j = S.get(ODDS.format(m["id"]), timeout=20).json()
    ev = ((j.get("data") or {}).get("findOddsByEventId") or {}).get("odds") or []
    e = [x for x in ev if x.get("bettingType") == "HOME_DRAW_AWAY" and x.get("bettingScope") == "FULL_TIME"]
    if not e:
        return None
    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def med(xs):
        xs = sorted(x for x in xs if x)
        return xs[len(xs) // 2] if xs else None
    opening = {"h": [], "a": []}
    current = {"h": [], "a": []}
    b365 = {}
    for book in e:
        for y in book.get("odds") or []:
            side = "h" if y.get("eventParticipantId") == m["hid"] else "a" if y.get("eventParticipantId") == m["aid"] else None
            if not side:
                continue
            o, v = num(y.get("opening")), num(y.get("value"))
            opening[side].append(o or v)
            current[side].append(v)
            if book.get("bookmakerId") == 16 and v:
                b365[side] = v
    if not opening["h"] or not opening["a"]:
        if not _ODDS_DEBUG:
            _ODDS_DEBUG = True
            print("   odds debug:", m["hid"], m["aid"], json.dumps(e[0])[:400])
        return None
    return dict(ho=med(opening["h"]), ao=med(opening["a"]),
                hl=b365.get("h") or med(current["h"]), al=b365.get("a") or med(current["a"]))


_STAND = {}


def standings(zee, zc):
    """League table for a tournament stage: {team_id: {rank, played, pts, gf, ga, form}} (cached per run)."""
    key = (zee, zc)
    if key in _STAND:
        return _STAND[key]
    table, cur = {}, None
    try:
        t = S.get(f"{FEED}to_{zee}_{zc}_1", timeout=20).text
        if "TZS÷Overall" in t:
            t = t.split("TZS÷Overall", 1)[1].split("TZS÷", 1)[0]  # overall table only
        for seg in t.split("¬~"):
            d = {}
            for p in seg.split("¬"):
                if "÷" in p:
                    k, v = p.split("÷", 1)
                    d[k] = v
            if "TR" in d and "TI" in d:
                gf, ga = (d.get("TG", "0:0").split(":") + ["0"])[:2]
                cur = table.setdefault(d["TI"], dict(rank=int(d["TR"] or 0), played=int(d.get("TM") or 0),
                                                     pts=int(d.get("TP") or 0), gf=int(gf or 0), ga=int(ga or 0), form=[]))
            elif cur is not None and d.get("LMU") in ("w", "d", "l") and len(cur["form"]) < 5:
                cur["form"].append(d["LMU"])
    except Exception as ex:  # noqa: BLE001
        print("standings failed", zee, zc, ex)
    _STAND[key] = table
    return table


def table_ctx(m, fi):
    if not m.get("zee") or not m.get("zc"):
        return {}
    tb = standings(m["zee"], m["zc"])
    f, o = tb.get(m["aid"] if fi else m["hid"]), tb.get(m["hid"] if fi else m["aid"])
    if not f or not o or not f["played"] or not o["played"]:
        return {}
    pts5 = lambda t: sum({"w": 3, "d": 1}.get(x, 0) for x in t["form"])
    return dict(n_teams=len(tb), fav_rank=f["rank"], opp_rank=o["rank"],
                fav_ppg=round(f["pts"] / f["played"], 2), opp_ppg=round(o["pts"] / o["played"], 2),
                fav_gd_pg=round((f["gf"] - f["ga"]) / f["played"], 2), opp_gd_pg=round((o["gf"] - o["ga"]) / o["played"], 2),
                fav_form5="".join(f["form"]).upper(), opp_form5="".join(o["form"]).upper(),
                fav_form_pts=pts5(f), opp_form_pts=pts5(o))


# ---------- rules (v3.8) ----------
def evaluate(m, mn, od, S_):
    if not od["ho"] or not od["ao"]:
        return {"reject": "no 1X2 odds"}
    fi = 0 if od["ho"] <= od["ao"] else 1
    pre = od["ao"] if fi else od["ho"]
    M = S_.get("Match", {})
    dmode = pre > 2.0  # test (2 Dec): no clear pre-match favourite -> follow the side dominating in-play
    if dmode:
        sot_ = M.get("Shots on target")
        if not sot_ or sot_[0] == sot_[1]:
            return {"reject": f"no clear favourite (best pre-match {pre})"}
        fi = 0 if sot_[0] > sot_[1] else 1
        pre = od["ao"] if fi else od["ho"]
    elif M.get("Shots on target") and M.get("Total shots"):
        # test (4 Dec): an UNDERDOG dominating a clear favourite also goes to tier D (market anchored to pre-match)
        ui = 1 - fi
        st_, sh_, xg_ = M["Shots on target"], M["Total shots"], M.get("Expected goals (xG)")
        ug, og_ = (m["ag"], m["hg"]) if ui else (m["hg"], m["ag"])
        if (ug <= og_ and st_[ui] - st_[fi] >= 3 and sh_[ui] >= 3 * max(sh_[fi], 1) and sh_[ui] >= 6
                and (not xg_ or (xg_[ui] - xg_[fi] >= 0.75 and xg_[ui] >= 2 * max(xg_[fi], 0.01)))):
            fi, dmode = ui, True
            pre = od["ao"] if fi else od["ho"]

    def pr(k, s=M):
        if k not in s:
            return None
        a, b = s[k]
        return (b, a) if fi else (a, b)
    fs, os_ = pr("Total shots") or (0, 0)
    ft, ot = pr("Shots on target") or (0, 0)
    X, P = pr("Expected goals (xG)"), pr("Ball possession")
    fg, og = (m["ag"], m["hg"]) if fi else (m["hg"], m["ag"])
    lead = fg - og
    n = 45 if mn == "HT" else mn
    surge = False
    if n >= 48 and "2nd Half" in S_:
        s2 = pr("Total shots", S_["2nd Half"]) or (0, 0)
        t2 = pr("Shots on target", S_["2nd Half"]) or (0, 0)
        surge = s2[0] >= 3 * max(s2[1], 1) and s2[0] >= 6 and t2[0] - t2[1] >= 2
    chance = fs >= 3 * max(os_, 1) and fs >= 6 and ft > ot and (not X or X[0] - X[1] >= 0.5)
    poss = (not P or P[0] >= 56) and fs >= 1.8 * max(os_, 1) and fs >= 5 and ft >= ot
    if not (poss or chance or surge):
        return {"reject": f"not dominant: sh {fs:g}-{os_:g} sot {ft:g}-{ot:g} poss {P[0] if P else '?'} xG {X if X else '-'}"}
    if dmode and not (lead <= 0 and ft - ot >= 3 and fs >= 3 * max(os_, 1) and fs >= 6
                      and (not X or (X[0] - X[1] >= 0.75 and X[0] >= 2 * max(X[1], 0.01)))):
        return {"reject": f"no clear favourite (pre {pre}); in-play dominance not clear enough: sh {fs:g}-{os_:g} sot {ft:g}-{ot:g} xG {X if X else '-'}"}
    if lead <= 0:
        state = "level/behind"
    else:
        if X:
            bat = X[1] <= 0.25 and X[0] - X[1] >= 1.0 and fs >= 5 * max(os_, 1) and pre <= 1.40
            # overwhelming dominance: one half-chance from the underdog doesn't cancel it (4 Dec, Germany W 6-0 v Peru)
            bat = bat or (X[0] >= 2.0 and X[1] <= 0.40 and ot <= 1 and fs >= 10 * max(os_, 1) and pre <= 1.40)
        else:
            # 20 Dec (Hans): one or two long-range efforts on target shouldn't cancel it — opponent SoT <=2 as long as
            # the favourite has >=3x as many (was: opponent SoT must be 0)
            bat = ot <= 2 and ft >= 5 and ft >= 3 * max(ot, 1) and fs >= 5 * max(os_, 1)
        # Tier G (paper test, 19 Dec): ahead with a big xG lead but not a battering on shots (River Plate, Villarreal,
        # Man City) — in the 25-35', HT-54' or 55-65' windows
        xg_lead = bool(X) and X[0] - X[1] >= 1.0 and X[1] <= 0.40 and (25 <= n <= 35 or 45 <= n <= 65)  # loosened 20 Dec
        if not bat and not xg_lead:
            return {"reject": f"fav ahead {fg}-{og}, not battering"}
        state = "BATTERING" if bat else "XG LEAD"
    pre_pts = 2 if pre <= 1.5 else 1 if pre <= 2.0 else 0
    sc = pre_pts
    sc += 2 if ft - ot >= 3 else 1 if ft - ot >= 1 else 0
    if X:
        sc += 2 if (X[0] >= 3 * max(X[1], 0.01) and X[0] - X[1] >= 0.5) else 1 if X[0] >= 2 * max(X[1], 0.01) else 0
    sc += 1 if fs >= 3 * max(os_, 1) else 0
    sc += 1 if (m["hr"] if fi else m["ar"]) > 0 else 0
    sc += 1 if state == "level/behind" else 0
    # Tiers (6 Dec 18:40, Hans): A = score >=7 · B = score 5-6 (unchanged) · C = "B+": score 5-6 at 55'+ with the
    # favourite on >=10 shots and a SoT lead >=2 · D = LAY TEST (paper): score <=4, level, favourite <10 shots
    # (the lay result is also measured on level, <10-shot B picks in learn.py) · E = everything else, tracked only
    # (score <=4, and the retired "in-play dominance without a clear favourite" test).
    bplus = state == "level/behind" and n >= 55 and fs >= 10 and ft - ot >= 2
    lay = state == "level/behind" and lead == 0 and fs < 10
    # Tier D (lay test) retired 19 Dec after 20/65 lay wins: those games are now plain E (control)
    tier = "E" if dmode else "A" if sc >= 7 else ("C" if bplus else "B") if sc >= 5 else "E"
    # Tier F (paper test, 19 Dec): a battering already at 25-35' (historic: fav won the rest 76%, 1-goal leads 79%)
    if state == "BATTERING" and mn != "HT" and 25 <= n <= 35:
        tier = "F"
    if state == "XG LEAD":
        tier = "G"
    fav = m["away"] if fi else m["home"]
    ht = mn == "HT"
    if tier in ("F", "G"):
        bet = (f"📊 Tier {tier} PAPER TEST — {fav} rest −0.5 (AH −{lead + 0.5}) · "
               + ("early battering 25-35′" if tier == "F" else "ahead on a big xG lead") + " · no bet")
        tag = "PRICE NOW"
    elif state == "BATTERING":
        bet = (f"{fav} Betfair AH −{lead + 0.5} (or quarter −{lead + 0.5} & −{lead + 1.0}) at ≥{FLOOR:.2f} · £100 flat · "
               "AH only: no line, no bet")
        tag = "PRICE NOW" if ht or 46 <= n <= 50 else ("price at HT" if n <= 45 else "HT window passed")
    else:
        bet = (f"📉 LAY TEST (paper, no bet) — lay {fav} to win · only {fs:g} shots, the market overrates this"
               if tier == "D" else
               "📊 Tracking only (control group, no bet)" if tier == "E" else
               f"📊 Tier B: tracking only — {fav} −0.5 is a bet only if it becomes tier C (B+)" if tier == "B" else
               f"{fav} −0.5 (≥{FLOOR:.2f})" + (" or −1 (≥1.85)" if tier in ("A", "C") else "") + " · £100 flat stake" + (" · tier C = B+ (55′+, ≥10 shots, SoT lead ≥2)" if tier == "C" else ""))
        if n > 65:
            tag = "window passed"
        elif n >= 55:
            tag = "PRICE NOW"
        elif ht or n >= 46:
            tag = "PRICE NOW" if tier == "A" else "window 55′"
        elif 25 <= n <= 35:
            tag = "PRICE NOW"
        elif n < 25:
            tag = "window 25′"
        else:
            tag = "price at HT" if tier == "A" else "window 55′"
    live = od["al"] if fi else od["hl"]
    shadow = sc - pre_pts  # dominance only, no pre-match points (test, 2 Dec)
    shadow_tier = "A" if shadow >= 5 else "B" if shadow >= 3 else "C"
    sot_gate = int(ft - ot >= 2)
    return dict(tier=tier, sc=sc, shadow=shadow, shadow_tier=shadow_tier, sot_gate=sot_gate,
                state=state, tag=tag, bet=bet, fi=fi, fav=fav, pre=pre, lead=lead,
                live=live, sh=f"{fs:g}-{os_:g}", sot=f"{ft:g}-{ot:g}",
                xg=f"{X[0]:g}-{X[1]:g}" if X else "", poss=f"{P[0]:g}" if P else "",
                level00=(state == "level/behind" and lead == 0),
                nobf=any(c in m["league"].upper() for c in NOT_ON_BETFAIR))


# ---------- storage ----------
def load_log():
    if not LOG.exists():
        return []
    with LOG.open(newline="") as f:
        rows = [r for r in csv.DictReader(f) if r.get("key") and not r["key"].startswith(("<<<<", "====", ">>>>"))]
    seen, out = set(), []  # one pick per match per score: a re-log at the same score is the same bet (2 Dec)
    for r in rows:
        k = (r["id"], r.get("score_at_log", ""), r.get("tier", ""))
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def save_log(rows):
    DATA.mkdir(exist_ok=True)
    with LOG.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def load_state():
    if STATE.exists():
        try:
            return json.loads(STATE.read_text())
        except ValueError as ex:  # e.g. a bad merge; start fresh rather than stop scanning
            print("state.json unreadable, resetting:", ex)
    return {"alerts": {}}


def save_state(st):
    DATA.mkdir(exist_ok=True)
    st = {k: v for k, v in st.items() if not k.startswith("_") and k != "chat_id"}
    # keep only the last 3 days of alert state
    cutoff = time.time() - 3 * 86400
    st["alerts"] = {k: v for k, v in st["alerts"].items() if v.get("ts", time.time()) > cutoff}
    STATE.write_text(json.dumps(st, indent=1, ensure_ascii=False))


VBET = DATA / "virtual_bets.csv"
VB_FIELDS = ["ts", "id", "match", "league", "tier", "shadow_tier", "sot_gate", "minute", "score", "fav_side", "price",
             "not_on_betfair", "final", "rest_margin", "result", "pl_units"]


def _read(path):
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def _write(path, fields, rows):
    DATA.mkdir(exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def save_virtual(new):
    """Hans's actual method: back the favourite the first time the price is >= 1.70 inside a window. One per match."""
    rows = _read(VBET)
    have = {r["id"] for r in rows}
    added = [v for v in new if v["id"] not in have and not have.add(v["id"])]
    if added:
        _write(VBET, VB_FIELDS, rows + added)


def settle_virtual():
    rows = _read(VBET)
    if not any(not r.get("result") for r in rows):
        return
    allm = {m["id"]: m for m in feed(0) + feed(-1)}
    changed = False
    for r in rows:
        m = allm.get(r["id"])
        if r.get("result") or not m or m["ab"] != "3":
            continue
        fi = r["fav_side"] == "away"
        a, b = (int(x) for x in r["score"].split("-"))
        fF, oF = (m["ag"], m["hg"]) if fi else (m["hg"], m["ag"])
        rm = (fF - (b if fi else a)) - (oF - (a if fi else b))
        win = rm >= 1
        r.update(final=f"{m['hg']}-{m['ag']}", rest_margin=rm, result="WIN" if win else "LOSS",
                 pl_units=round(float(r["price"]) - 1, 2) if win else -1)
        changed = True
    if changed:
        _write(VBET, VB_FIELDS, rows)


SNAP = DATA / "snapshots.csv"
SNAP_FIELDS = ["ts", "id", "match", "league", "tier", "score_pts", "state", "minute", "score", "fav_side", "prematch",
               "live_price", "shots", "sot", "xg", "poss", "final", "rest_margin", "fav_won_rest"]


def save_snaps(snaps):
    """Every qualifying match, every scan: price + stats now. Settled later -> lets us model P(win) by minute/price."""
    if not snaps:
        return
    DATA.mkdir(exist_ok=True)
    new = not SNAP.exists()
    with SNAP.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SNAP_FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerows(snaps)


def settle_snaps():
    if not SNAP.exists():
        return
    with SNAP.open(newline="") as f:
        rows = list(csv.DictReader(f))
    open_ids = {r["id"] for r in rows if not r.get("final")}
    if not open_ids:
        return
    allm = {m["id"]: m for m in feed(0) + feed(-1)}
    changed = False
    for r in rows:
        m = allm.get(r["id"])
        if r.get("final") or not m or m["ab"] != "3":
            continue
        fi = r["fav_side"] == "away"
        a, b = (int(x) for x in r["score"].split("-"))
        fF, oF = (m["ag"], m["hg"]) if fi else (m["hg"], m["ag"])
        fL, oL = (b, a) if fi else (a, b)
        rm = (fF - fL) - (oF - oL)
        r.update(final=f"{m['hg']}-{m['ag']}", rest_margin=rm, fav_won_rest=int(rm >= 1))
        changed = True
    if changed:
        with SNAP.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=SNAP_FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)


# ---------- Telegram ----------
def tg_chat(st, token):
    cid = os.environ.get("TELEGRAM_CHAT_ID") or st.get("_chat_id")
    if cid:
        return cid
    try:
        r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=15).json()
        if not r.get("ok"):
            print("Telegram rejected the token:", r.get("description"))
        else:
            print(f"Telegram token OK · {len(r.get('result', []))} recent messages to the bot")
        for u in reversed(r.get("result", [])):
            msg = u.get("message") or u.get("channel_post") or {}
            if msg.get("chat", {}).get("id"):
                st["_chat_id"] = msg["chat"]["id"]  # in memory only, never saved (public repo)
                return st["_chat_id"]
    except Exception as e:  # noqa: BLE001
        print("telegram getUpdates failed:", e)
    return None


def tg_send(st, text):
    token = os.environ.get("TELEGRAM_TOKEN")
    if not token:
        print("[no TELEGRAM_TOKEN] " + text.replace("\n", " | "))
        return
    cid = tg_chat(st, token)
    if not cid:
        print("No Telegram chat yet: send any message to your bot first.")
        return
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      json={"chat_id": cid, "text": text, "disable_web_page_preview": True},
                      timeout=15)
    except Exception as e:  # noqa: BLE001
        print("telegram send failed:", e)


# ---------- main ----------
def settle(log):
    open_rows = [r for r in log if not r.get("result")]
    if not open_rows:
        return 0
    allm = {m["id"]: m for m in feed(0) + feed(-1)}
    k = 0
    for r in open_rows:
        m = allm.get(r["id"])
        if not m or m["ab"] != "3":
            continue
        fi = int(r["fav_side"] == "away")
        a, b = (int(x) for x in r["score_at_log"].split("-"))
        fF, oF = (m["ag"], m["hg"]) if fi else (m["hg"], m["ag"])
        fL, oL = (b, a) if fi else (a, b)
        rm = (fF - fL) - (oF - oL)
        r["final"] = f"{m['hg']}-{m['ag']}"
        r["rest_margin"] = rm
        r["fav_scored_again"] = int(fF > fL)
        if r["state"] == "BATTERING":
            r["result"] = ("WIN" if fF > fL else "LOSS") + " (next goal)" + (" · rest −0.5 WIN" if rm >= 1 else " · rest −0.5 LOSS")
        else:
            r["result"] = "WIN" if rm >= 1 else "LOSS"
        r["settled_utc"] = datetime.now(timezone.utc).isoformat(timespec="minutes")
        try:
            tl = learn.parse_timeline(S.get(f"{FEED}df_sui_1_{r['id']}", timeout=20).text)
            learn.review(r, stats(r["id"]), tl)
        except Exception as ex:  # noqa: BLE001
            print("review failed", r["match"], ex)
        k += 1
    return k


def phase(mn):
    n = 45 if mn == "HT" else mn
    return "1" if (mn != "HT" and n <= 45) else ("H" if n < 55 else "2")


def load_bf():
    """Betfair prices from the PC feeder, only if published in the last 5 minutes."""
    try:
        j = json.loads((DATA / "bf_live.json").read_text())
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(j["ts"])).total_seconds()
        return (j.get("prices", {}), j.get("sofa", {})) if age < 300 else ({}, {})
    except Exception:  # noqa: BLE001
        return {}, {}


def main():
    global BF, SOFA
    BF, SOFA = load_bf()
    st = load_state()
    log = load_log()
    keys = {r["key"] for r in log}
    live = [m for m in feed(0) if m["ab"] == "2"]
    print(f"{datetime.now(timezone.utc):%H:%M} UTC · {len(live)} live")
    seen = checked = got_odds = got_stats = 0
    pending = []
    snaps = []
    virtual = []
    board = []  # every game checked this scan, for the Flashscore panel (data/live.json)
    for m in live:
        mn = minute_of(m)
        if mn is None:
            continue
        n = 45 if mn == "HT" else mn
        if not 20 <= n <= 70:
            continue
        checked += 1
        try:
            od = odds(m)
            if not od:
                board.append(dict(id=m["id"], match=f"{m['home']} v {m['away']}", league=m["league"], minute=mn,
                                  score=f"{m['hg']}-{m['ag']}", reason="no odds feed"))
                continue
            got_odds += 1
            st_ = stats(m["id"])
            src = "Flashscore"
            if not st_.get("Match") and SOFA.get(m["id"], {}).get("Match"):
                st_ = {k: {kk: tuple(vv) for kk, vv in v.items()} for k, v in SOFA[m["id"]].items()}
                src = "SofaScore"
            got_stats += bool(st_.get("Match"))
            e = evaluate(m, mn, od, st_) if st_.get("Match") else {"reject": "no stats feed for this match"}
            if e and "reject" not in e:
                e["src"] = src
        except Exception as ex:  # noqa: BLE001
            print("skip", m["home"], m["away"], ex)
            continue
        if not e or "reject" in e:
            board.append(dict(id=m["id"], match=f"{m['home']} v {m['away']}", league=m["league"], minute=mn,
                              score=f"{m['hg']}-{m['ag']}", reason=e["reject"] if e else "no stats"))
            print(f"   · {mn} {m['home']} {m['hg']}-{m['ag']} {m['away']}: {e['reject'] if e else 'no stats'}")
            continue
        seen += 1
        e["bf"] = e["bf_lay"] = None
        e["ah05"] = e["ah1"] = None
        bo = BF.get(m["id"]) if e["tier"] in "ABCD" else None
        if bo:  # Betfair Asian handicap for the rest-of-match -0.5 / -1 (full-match line -(lead+0.5) / -(lead+1))
            ahl = bo.get("fav_ah") or {}
            e["ah05"] = ahl.get(f"{-(e['lead'] + 0.5) + 0.0:+.2f}")
            e["ah1"] = ahl.get(f"{-(e['lead'] + 1) + 0.0:+.2f}")
        if bo and e["state"] == "BATTERING":
            bo = None  # match-odds price isn't the bet for a battering; the AH line above is
        if bo:  # Betfair prices published by the feeder on Hans's PC (data/bf_live.json), when it's running
            e["bf"] = bo.get("away" if e["fi"] else "home")
            e["bf_lay"] = bo.get("away_lay" if e["fi"] else "home_lay")
            if e["bf"]:
                with open(DATA / "bf_prices.csv", "a", newline="") as f:
                    w = csv.writer(f)
                    if f.tell() == 0:
                        w.writerow(["ts", "id", "match", "minute", "score", "tier", "fav", "pre", "b365_live", "bf_back", "bf_matched"])
                    w.writerow([datetime.now(timezone.utc).isoformat(timespec="minutes"), m["id"], f"{m['home']} v {m['away']}",
                                mn, f"{m['hg']}-{m['ag']}", e["tier"], e["fav"], e["pre"], e["live"], e["bf"], bo.get("matched")])
        board.append(dict(id=m["id"], match=f"{m['home']} v {m['away']}", league=m["league"], minute=mn, bf=e["bf"],
                          score=f"{m['hg']}-{m['ag']}", tier=e["tier"], sc=e["sc"], state=e["state"], tag=e["tag"],
                          bet=e["bet"], fav=e["fav"], pre=e["pre"], live=e["live"], sh=e["sh"], sot=e["sot"], xg=e["xg"],
                          nobf=int(e["nobf"]), sot_gate=e["sot_gate"], shadow_tier=e["shadow_tier"], src=e.get("src", "Flashscore")))
        snaps.append(dict(ts=datetime.now(timezone.utc).isoformat(timespec="minutes"), id=m["id"], match=f"{m['home']} v {m['away']}",
                          league=m["league"], tier=e["tier"], score_pts=e["sc"], state=e["state"], minute=mn,
                          score=f"{m['hg']}-{m['ag']}", fav_side="away" if e["fi"] else "home", prematch=e["pre"],
                          live_price=e["live"], shots=e["sh"], sot=e["sot"], xg=e["xg"], poss=e["poss"]))
        mins = "HT" if mn == "HT" else f"{mn}′"
        line = (f"[{e['tier']}] {e['tag']} · {mins} {m['home']} {m['hg']}-{m['ag']} {m['away']} · "
                f"{e['state']} · score {e['sc']} · sh {e['sh']} sot {e['sot']} xG {e['xg']} · live {e['live']}")
        print(line)
        e["px"] = e["bf"] or e["live"]  # Betfair price when we have it, else bet365's
        if e["tag"] == "PRICE NOW" and e["state"] == "level/behind" and (e["px"] or 0) >= FLOOR:
            virtual.append(dict(ts=datetime.now(timezone.utc).isoformat(timespec="minutes"), id=m["id"],
                                match=f"{m['home']} v {m['away']}", league=m["league"], tier=e["tier"],
                                shadow_tier=e["shadow_tier"], sot_gate=e["sot_gate"], minute=mn,
                                score=f"{m['hg']}-{m['ag']}", fav_side="away" if e["fi"] else "home",
                                price=e["px"], not_on_betfair=int(e["nobf"])))
        hu = {"window 25′": (20, 24, "25′"), "window 55′": (50, 54, "55′"), "price at HT": (40, 44, "HT")}.get(e["tag"])
        if hu and mn != "HT" and hu[0] <= n <= hu[1] and e["tier"] == "A":  # heads-ups: tier A only (6 Dec, Hans: too much noise)
            hk = f"{m['id']}hu{hu[2]}"
            if hk not in st["alerts"]:
                pending.append((hk, m["id"], m["hg"], m["ag"],
                                f"👀 HEADS-UP · TIER {e['tier']} · {mn}′ · {m['home']} {m['hg']}–{m['ag']} {m['away']}\n"
                                f"Window opens at {hu[2]} — get the market up\n▶ {e['bet']}\n"
                                f"{e['state']} · score {e['sc']} · pre {e['pre']} · live {e['live']}{' · Betfair ' + str(e['bf']) if e['bf'] else ''} · shots {e['sh']} · SoT {e['sot']}"
                                f"{' · xG ' + e['xg'] if e['xg'] else ''}\n"
                                + ("⚠ Probably NOT on Betfair (league list) — check before relying on it\n" if e["nobf"] else "")
                                + f"{m['league']}",
                                {"hu": 1, "tier": e["tier"], "ts": time.time(), "sc": f"{m['hg']}-{m['ag']}",
                                 "m": f"{m['home']} v {m['away']}"}, None))
        if e["tag"] != "PRICE NOW":
            continue
        ctx = table_ctx(m, e["fi"])
        # one entry/alert per match per score; a goal = a new situation. A tier UPGRADE at the same score
        # (e.g. C at 25' -> B at 60') is also new (3 Dec, Omonia v Pafos was hidden by the dedupe).
        rank = {"A": 0, "C": 1, "B": 2, "D": 3, "E": 4, "F": 5, "G": 6}
        same = [r for r in log if r["id"] == m["id"] and r.get("score_at_log") == f"{m['hg']}-{m['ag']}"]
        best = min((rank.get(r.get("tier"), 9) for r in same), default=9)
        upgrade = rank.get(e["tier"], 9) < best
        if not same:
            key = f"{m['id']}@{m['hg']}-{m['ag']}"
        elif upgrade:
            key = f"{m['id']}@{m['hg']}-{m['ag']}:{e['tier']}"
        else:  # same score, no better tier: reuse the existing entry's key so the alert isn't repeated
            key = min(same, key=lambda r: rank.get(r.get("tier"), 9))["key"]
        if key not in keys and upgrade:
            keys.add(key)
            log.append(dict(key=key, id=m["id"], stats_src=e.get("src", "Flashscore"), logged_utc=datetime.now(timezone.utc).isoformat(timespec="minutes"),
                            tier=e["tier"], score=e["sc"], state=e["state"],
                            entry={"1": "1H", "H": "HT/46-54", "2": "55-65"}[phase(mn)],
                            league=m["league"], match=f"{m['home']} v {m['away']}", minute=mn,
                            score_at_log=f"{m['hg']}-{m['ag']}", fav_side="away" if e["fi"] else "home",
                            fav=e["fav"], lead=e["lead"], prematch=e["pre"], live_price=e["live"],
                            shots=e["sh"], sot=e["sot"], xg=e["xg"], poss=e["poss"],
                            not_on_betfair=int(e["nobf"]), shadow_score=e["shadow"], shadow_tier=e["shadow_tier"],
                            sot_gate=e["sot_gate"], bf_back=e["bf"] or "", bf_lay=e["bf_lay"] or "", ah_rest05=e["ah05"] or "",
                            ah_rest1=e["ah1"] or "", **ctx))
        if not (e["tier"] in ("A", "C") or (e["tier"] == "B" and e["state"] == "BATTERING")):  # Telegram: A, C (B+), B HT batterings
            continue
        a = st["alerts"].get(key)
        bar = FLOOR
        ok = (((e["px"] or 0) >= bar or (e["tier"] in ("A", "C") and (e["ah1"] or 0) >= 1.85))  # -1 at 1.85+ also OK (14 Dec)
              if e["level00"] else ((e["ah05"] or 0) >= bar if e["state"] == "BATTERING" and e["ah05"] else None))
        status = (f"🚫 No realistic price — to-win {e['px']}, skip" if (e["state"] != "BATTERING" and e["px"] and e["px"] < 1.35 and not ok) else
                  (f"✅ ≥{bar:.2f} — BET NOW" if ok else f"👀 WATCH — {'Betfair' if e['bf'] else 'bet365'} {e['px']}, wait for {bar:.2f}") if e["level00"]
                  else ("✅ AH line ≥1.70 — BET NOW" if ok else "🔎 CHECK PRICE on Betfair"))
        head = f"{'🟢' if e['tier'] == 'A' else '🟡' if e['tier'] in ('B', 'C') else '🔵' if e['tier'] == 'D' else '⚪'} TIER {e['tier']} · {mins} · {m['home']} {m['hg']}–{m['ag']} {m['away']}"
        test = f"Test: shadow tier {e['shadow_tier']} · SoT lead ≥2: {'yes' if e['sot_gate'] else 'NO'}\n"
        body = (f"{head}\n▶ {e['bet']}\n{status}\n{test}"
                f"Price: {'Betfair ' + str(e['bf']) if e['bf'] else 'bet365 ' + str(e['live']) + ' (no Betfair price)'}\n"
                + (f"Betfair AH: −0.5 rest {e['ah05'] or '–'} · −1 rest {e['ah1'] or '–'}\n" if (e["ah05"] or e["ah1"]) else "")
                + f"{e['state']} · score {e['sc']} · pre {e['pre']} · shots {e['sh']} · SoT {e['sot']}"
                f"{' · xG ' + e['xg'] if e['xg'] else ''}{' · ' + e['poss'] + '% poss' if e['poss'] else ''}\n"
                + (f"Table: {e['fav']} {ctx['fav_rank']}/{ctx['n_teams']} ({ctx['fav_ppg']} ppg, form {ctx['fav_form5'] or '-'}) v "
                   f"{ctx['opp_rank']}/{ctx['n_teams']} ({ctx['opp_ppg']} ppg, form {ctx['opp_form5'] or '-'})\n" if ctx else "")
                + (f"📊 Stats from SofaScore (Flashscore has none)\n" if e.get("src") == "SofaScore" else "")
                + ("⚠ Thin data (no xG): check bet365's stats before deciding\n" if not e["xg"] else "")
                + ("⚠ Probably NOT on Betfair (league list) — check before relying on it\n" if e["nobf"] else "")
                + f"{m['league']}")
        if a is None:
            pending.append((key, m["id"], m["hg"], m["ag"], body, {"ok": ok, "tier": e["tier"], "ts": time.time(), "main": 1,
                                                                     "sc": f"{m['hg']}-{m['ag']}",
                                                                     "m": f"{m['home']} v {m['away']}"}, None))
        elif ok and not a.get("ok"):
            pending.append((key, m["id"], m["hg"], m["ag"], f"✅ {bar:.2f} REACHED\n" + body, None, True))
    cur = {m["id"]: f"{m['hg']}-{m['ag']}" for m in live}
    for k, a in list(st["alerts"].items()):  # a goal after a heads-up: say so, so it isn't acted on (3 Dec, Al Taawon)
        if isinstance(a, dict):  # no goal messages at all (6 Dec, Hans): Telegram = tier A / B+ alerts only
            a["void"] = 1
            continue
        if isinstance(a, dict) and a.get("hu") and a.get("sc") and not a.get("void"):
            mid = k.rsplit("hu", 1)[0]
            if mid in cur and cur[mid] != a["sc"]:
                tg_send(st, f"⚽ GOAL — {a.get('m', '')} now {cur[mid]}. Heads-up ({a['sc']}) is OFF.\n"
                            "A team that's ahead is only a bet as an HT battering; otherwise wait for a new alert.")
                a["void"] = 1
        elif (isinstance(a, dict) and a.get("main") and a.get("sc") and not a.get("void")
              and time.time() - a.get("ts", 0) < 1800):  # goal soon after a bet alert (4 Dec, Sporting 55')
            mid = k.split("@")[0]
            if mid in cur and cur[mid] != a["sc"]:
                tg_send(st, f"⚽ GOAL — {a.get('m', '')} now {cur[mid]}. The {a['sc']} alert is OFF: don't place it, "
                            "cancel any unmatched order. A new alert follows only if it still qualifies.")
                a["void"] = 1
    if pending:  # guard: re-check the score 30s later so an alert never goes out on a goal that just happened
        time.sleep(30)
        now_scores = {x["id"]: (x["hg"], x["ag"]) for x in feed(0)}
        for key, mid, hg, ag, body, new_state, set_ok in pending:
            nh, na = now_scores.get(mid, (hg, ag))
            if (nh, na) != (hg, ag):  # 20 Dec (Hans): send anyway, flagged, instead of dropping it
                body = (f"⚽ SCORE CHANGED to {nh}–{na} since this pick ({hg}–{ag}) — the bet below was for {hg}–{ag}; "
                        "re-check the line before placing\n" + body)
            tg_send(st, body)
            if new_state is not None:
                st["alerts"][key] = new_state
            if set_ok:
                st["alerts"][key]["ok"] = True
    (DATA / "live.json").write_text(json.dumps(dict(ts=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                                     live=len(live), board=board), ensure_ascii=False))
    save_virtual(virtual)
    save_snaps(snaps)
    settle_snaps()
    settle_virtual()
    before = {r["key"] for r in log if r.get("result")}
    settled = settle(log)
    if settled:
        (DATA / "lessons.md").write_text("## Summary\n" + learn.tier_summary(log, VBET, MYBETS) + "\n\n" + learn.virtual_report(VBET) + learn.report(log))
        for r in log:
            if r.get("result") and r["key"] not in before and r["key"] in st["alerts"] and r.get("tier") in ("A", "B"):
                tg_send(st, f"{'✅ WON' if r['result'].startswith('WIN') else '❌ LOST'} [{r['tier']}] {r['match']} {r['final']}\n{r.get('why', '')}")
    now = datetime.now(timezone.utc)
    if now.hour == 8 and st.get("digest_day") != now.date().isoformat():
        st["digest_day"] = now.date().isoformat()
        since = (now - timedelta(days=1)).isoformat(timespec="minutes")
        lines = learn.recent_lines([r for r in log if r.get("tier") in ("A", "B")], since)
        (DATA / "lessons.md").write_text("## Summary\n" + learn.tier_summary(log, VBET, MYBETS) + "\n\n" + learn.virtual_report(VBET) + learn.report(log))
        top = [l for l in learn.report(log).splitlines() if l.startswith(("✅ **", "❌ **", "Most common loss"))]
        tg_send(st, "☀️ Overnight results\n" + ("\n".join(lines[-25:]) or "No settled picks.") +
                "\n\n" + learn.tier_summary(log, VBET, MYBETS) +
                ("\n\nLessons:\n" + "\n".join(top[:5]) if top else ""))
    save_log(log)
    save_state(st)
    print(f"{checked} in 20-70′ · odds {got_odds} · stats {got_stats} · {seen} qualifying · {settled} settled · tracker {len(log)} rows")


def loop(minutes, every=120):
    """Run main() every `every` seconds for `minutes`, committing data after each scan."""
    import signal
    import subprocess

    def _stuck(*_):
        raise TimeoutError("scan took over 4 min, abandoned")

    signal.signal(signal.SIGALRM, _stuck)
    end = time.time() + minutes * 60
    while True:
        t0 = time.time()
        signal.alarm(240)  # watchdog: a hung request can't freeze the whole loop (2 Dec: silent 22:10-23:10)
        try:
            main()
        except Exception as ex:  # noqa: BLE001
            print("scan failed:", ex)
        finally:
            signal.alarm(0)
        try:
            subprocess.run("git add data && (git diff --cached --quiet || git commit -qm 'tracker update'); "
                           "git pull -q --rebase -X theirs || git rebase --abort; git push -q || true",
                           shell=True, timeout=90)
        except subprocess.TimeoutExpired:
            print("git sync timed out")
        if time.time() + every > end:
            break
        time.sleep(max(5, every - (time.time() - t0)))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "test-telegram":
        st = load_state()
        if os.environ.get("TELEGRAM_TOKEN"):
            tg_chat(st, os.environ["TELEGRAM_TOKEN"])
        tg_send(st, "✅ Football scanner connected. You'll get tier A/B alerts here.\n"
                    f"Your chat ID is {st.get('_chat_id') or os.environ.get('TELEGRAM_CHAT_ID')}: save it as the repo secret "
                    "TELEGRAM_CHAT_ID so alerts keep working.")
        save_state(st)
    elif len(sys.argv) > 2 and sys.argv[1] == "loop":
        loop(int(sys.argv[2]))
    else:
        main()
