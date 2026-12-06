"""Betfair Exchange prices for the scanner (read-only: never places bets).

Credentials come only from GitHub Actions secrets, set by Hans:
  BF_APP_KEY   delayed (free) application key
  BF_USERNAME  Betfair username
  BF_PASSWORD  Betfair password
  BF_CERT      contents of client-2048.crt (the certificate uploaded to Betfair)
  BF_KEY       contents of client-2048.key
If any is missing, every function returns None and the scanner carries on without Betfair prices.
"""
import difflib
import os
import re
import tempfile
import time

import requests

API = "https://api.betfair.com/exchange/betting/rest/v1.0/"
_S = {"token": None, "t": 0, "events": None, "events_t": 0}


def enabled():
    return all(os.environ.get(k) for k in ("BF_APP_KEY", "BF_USERNAME", "BF_PASSWORD", "BF_CERT", "BF_KEY"))


def _login():
    if _S["token"] and time.time() - _S["t"] < 3 * 3600:
        return _S["token"]
    d = tempfile.mkdtemp()
    crt, key = os.path.join(d, "c.crt"), os.path.join(d, "c.key")
    open(crt, "w").write(os.environ["BF_CERT"])
    open(key, "w").write(os.environ["BF_KEY"])
    try:
        r = requests.post("https://identitysso-cert.betfair.com/api/certlogin", cert=(crt, key), timeout=15,
                          headers={"X-Application": os.environ["BF_APP_KEY"],
                                   "Content-Type": "application/x-www-form-urlencoded"},
                          data={"username": os.environ["BF_USERNAME"], "password": os.environ["BF_PASSWORD"]})
        j = r.json()
    finally:
        for f in (crt, key):
            try:
                os.remove(f)
            except OSError:
                pass
    if j.get("loginStatus") != "SUCCESS":
        print("betfair login failed:", j.get("loginStatus"))
        return None
    _S.update(token=j["sessionToken"], t=time.time())
    return _S["token"]


def _call(op, body):
    tok = _login()
    if not tok:
        return None
    r = requests.post(API + op + "/", json=body, timeout=15,
                      headers={"X-Application": os.environ["BF_APP_KEY"], "X-Authentication": tok,
                               "Content-Type": "application/json"})
    if r.status_code != 200:
        print("betfair", op, r.status_code, r.text[:160])
        return None
    return r.json()


def _norm(s):
    s = re.sub(r"\b(fc|cf|sc|ac|afc|cd|sd|ud|club|de|the|u\d\d|w|women|reserves|ii|b)\b", " ", s.lower())
    return re.sub(r"[^a-z ]", "", s).strip()


def _events():
    if _S["events"] is not None and time.time() - _S["events_t"] < 90:
        return _S["events"]
    ev = _call("listEvents", {"filter": {"eventTypeIds": ["1"], "inPlayOnly": True}}) or []
    _S.update(events=[(e["event"]["id"], e["event"]["name"]) for e in ev], events_t=time.time())
    return _S["events"]


def _find(home, away):
    best, score = None, 0.0
    h, a = _norm(home), _norm(away)
    for eid, name in _events():
        parts = re.split(r"\s+v\s+|\s+vs\s+", name, maxsplit=1)
        if len(parts) != 2:
            continue
        s = (difflib.SequenceMatcher(None, h, _norm(parts[0])).ratio()
             + difflib.SequenceMatcher(None, a, _norm(parts[1])).ratio()) / 2
        if s > score:
            best, score = eid, s
    _S["last_find"] = (best and dict(_events()).get(best), round(score, 2))
    return best if score >= 0.6 else None


def match_odds(home, away):
    """{'home': back, 'away': back, 'draw': back, 'matched': £} best available back prices, or None."""
    if not enabled():
        return None
    try:
        eid = _find(home, away)
        if not eid:
            return None
        cat = _call("listMarketCatalogue", {"filter": {"eventIds": [eid], "marketTypeCodes": ["MATCH_ODDS"]},
                                            "marketProjection": ["RUNNER_DESCRIPTION"], "maxResults": 1})
        if not cat:
            return None
        mk = cat[0]
        sel = {r["selectionId"]: r.get("sortPriority") for r in mk["runners"]}
        book = _call("listMarketBook", {"marketIds": [mk["marketId"]], "priceProjection": {"priceData": ["EX_BEST_OFFERS"]}})
        if not book:
            return None
        out = {"matched": round(book[0].get("totalMatched") or 0)}
        for r in book[0]["runners"]:
            back = (r.get("ex", {}).get("availableToBack") or [{}])[0].get("price")
            lay = (r.get("ex", {}).get("availableToLay") or [{}])[0].get("price")
            side = {1: "home", 2: "away", 3: "draw"}.get(sel.get(r["selectionId"]), "x")
            out[side], out[side + "_lay"] = back, lay
        try:  # Asian handicap lines (6 Dec): {"-1.00": back, ...} per team, full-match handicap
            ah = _call("listMarketCatalogue", {"filter": {"eventIds": [eid], "marketTypeCodes": ["ASIAN_HANDICAP"]},
                                               "marketProjection": ["RUNNER_DESCRIPTION"], "maxResults": 1})
            if ah:
                ab = _call("listMarketBook", {"marketIds": [ah[0]["marketId"]], "priceProjection": {"priceData": ["EX_BEST_OFFERS"]}})
                for r in (ab or [{}])[0].get("runners", []):
                    side = {1: "home", 2: "away"}.get(sel.get(r["selectionId"]))
                    back = (r.get("ex", {}).get("availableToBack") or [{}])[0].get("price")
                    if side and r.get("handicap") is not None and back:
                        out.setdefault("ah_" + side, {})[f"{float(r['handicap']) + 0.0:+.2f}"] = back
            _S["ah_market"] = bool(ah)
        except Exception as ex:  # noqa: BLE001
            print("betfair AH error:", ex)
        return out
    except Exception as ex:  # noqa: BLE001 - prices are optional, never break a scan
        print("betfair error:", ex)
        return None
