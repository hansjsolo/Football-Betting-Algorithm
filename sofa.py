"""SofaScore stats for games Flashscore has no stats for. Runs on Hans's PC inside bf_feeder.py
(SofaScore refuses GitHub's servers). Returns stats in the scanner's own format:
{"Match": {"Total shots": (h, a), "Shots on target": ..., "Expected goals (xG)": ..., "Ball possession": ...},
 "2nd Half": {...}}
"""
import difflib
import re
import time

import requests

API = "https://www.sofascore.com/api/v1"
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/131.0 Safari/537.36",
     "Accept": "application/json", "Referer": "https://www.sofascore.com/", "Origin": "https://www.sofascore.com"}
KEYS = {"totalShotsOnGoal": "Total shots", "shotsOnGoal": "Shots on target",
        "expectedGoals": "Expected goals (xG)", "ballPossession": "Ball possession"}
PERIODS = {"ALL": "Match", "2ND": "2nd Half"}
_S = {"events": None, "t": 0, "status": None}


def _norm(s):
    s = re.sub(r"\(.*?\)", "", s.lower())
    s = re.sub(r"\b(fc|fk|sc|cf|ac|cd|sk|club|u23|u21|u20|u19)\b", " ", s)
    return re.sub(r"[^a-z0-9 ]", "", s).strip()


try:  # looks like real Chrome at the TLS level; plain requests gets 403 from SofaScore
    from curl_cffi import requests as _cr
except Exception:  # noqa: BLE001
    _cr = None


def _get(path):
    if _cr:
        r = _cr.get(API + path, impersonate="chrome", timeout=15)
    else:
        r = requests.get(API + path, headers=H, timeout=15)
    _S["status"] = r.status_code
    return r.json() if r.status_code == 200 else None


def _events():
    if _S["events"] is None or time.time() - _S["t"] > 60:
        j = _get("/sport/football/events/live") or {}
        _S["events"] = [(e["id"], e["homeTeam"]["name"], e["awayTeam"]["name"]) for e in j.get("events", [])]
        _S["t"] = time.time()
    return _S["events"]


def find(home, away):
    h, a = _norm(home), _norm(away)
    best, score = None, 0.0
    for eid, eh, ea in _events():
        s = (difflib.SequenceMatcher(None, h, _norm(eh)).ratio() + difflib.SequenceMatcher(None, a, _norm(ea)).ratio()) / 2
        if s > score:
            best, score = eid, s
    return (best if score >= 0.7 else None), round(score, 2)


def stats(home, away):
    """(stats_dict or None, debug)."""
    try:
        eid, sc = find(home, away)
        if not eid:
            return None, {"sofa_status": _S["status"], "match_score": sc}
        j = _get(f"/event/{eid}/statistics")
        if not j:
            return None, {"sofa_status": _S["status"], "event": eid}
        out = {}
        for p in j.get("statistics", []):
            name = PERIODS.get(p.get("period"))
            if not name:
                continue
            o = {}
            for g in p.get("groups", []):
                for it in g.get("statisticsItems", []):
                    k = KEYS.get(it.get("key"))
                    if k and k not in o and it.get("homeValue") is not None:
                        o[k] = (float(it["homeValue"]), float(it.get("awayValue") or 0))
            if o:
                out[name] = o
        return (out if "Total shots" in out.get("Match", {}) else None), {"sofa_status": 200, "event": eid, "match_score": sc}
    except Exception as ex:  # noqa: BLE001
        return None, {"sofa_error": str(ex)[:120]}
