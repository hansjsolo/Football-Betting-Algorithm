"""Post-match review and self-learning report.

review(row, match, fetch): called when a tracked pick settles. Pulls the final stats and the
goal/red-card timeline, works out what happened AFTER the pick was logged, and writes a
plain-English hypothesis for why it won or lost (columns why_tag / why).

report(rows): builds data/lessons.md from all settled picks: hit rate vs break-even by tier,
entry window, price band, pre-match price, xG lead, SoT lead, league type, plus the
most common win/loss reasons. Patterns are only called out with enough picks behind them,
and they are proposals for Hans to approve, never rule changes applied automatically.
"""
from collections import Counter, defaultdict

COMM = 0.0  # Hans: no commission adjustment in break-even
MIN_N = 8  # minimum picks before a pattern is reported as a lesson


def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def _pair(s):
    try:
        a, b = s.split("-")
        return float(a), float(b)
    except (AttributeError, ValueError):
        return None


def parse_timeline(text):
    """Return list of (team 1/2, minute int, kind) for goals and red cards."""
    out = []
    for seg in text.split("~III÷")[1:]:
        d = defaultdict(list)
        for p in seg.split("¬"):
            if "÷" in p:
                k, v = p.split("÷", 1)
                d[k].append(v)
        team = int((d.get("IA") or ["0"])[0] or 0)
        mtxt = (d.get("IB") or ["0"])[0]
        try:
            minute = int(mtxt.split("+")[0].strip("'"))
        except ValueError:
            minute = 0
        kinds = d.get("IK", [])
        if any(k in ("Goal", "Penalty", "Own goal") for k in kinds):
            out.append((team, minute, "goal"))
        if any("Red Card" in k for k in kinds):
            out.append((team, minute, "red"))
    return out


def review(row, final_stats, timeline):
    """Fill in post-match features and a hypothesis for one settled pick."""
    fav_team = 2 if row["fav_side"] == "away" else 1
    log_min = 45 if str(row["minute"]) == "HT" else int(_f(row["minute"]))
    M = final_stats.get("Match", {})

    def fav_opp(k):
        if k not in M:
            return None
        a, b = M[k]
        return (b, a) if fav_team == 2 else (a, b)

    x_end, sh_end, sot_end = fav_opp("Expected goals (xG)"), fav_opp("Total shots"), fav_opp("Shots on target")
    x_log, sh_log, sot_log = _pair(row["xg"]), _pair(row["shots"]), _pair(row["sot"])
    after = {}
    if x_end and x_log:
        after["xg"] = (round(x_end[0] - x_log[0], 2), round(x_end[1] - x_log[1], 2))
    if sh_end and sh_log:
        after["sh"] = (sh_end[0] - sh_log[0], sh_end[1] - sh_log[1])
    if sot_end and sot_log:
        after["sot"] = (sot_end[0] - sot_log[0], sot_end[1] - sot_log[1])
    later = [(t, m, k) for t, m, k in timeline if m > log_min or (m == log_min and k == "red")]
    fav_goals = [m for t, m, k in later if k == "goal" and t == fav_team]
    opp_goals = [m for t, m, k in later if k == "goal" and t != fav_team]
    fav_red = any(k == "red" and t == fav_team for t, m, k in later)
    opp_red = any(k == "red" and t != fav_team for t, m, k in later)

    won = row["result"].startswith("WIN")
    xa = after.get("xg")
    sha = after.get("sh")
    kept_dom = None
    if sha and sum(sha) > 0:
        kept_dom = sha[0] / sum(sha) >= 0.6
    if xa:
        kept_dom = xa[0] >= 2 * max(xa[1], 0.05) if kept_dom is None else (kept_dom and xa[0] > xa[1])

    if won:
        if fav_goals and min(fav_goals) >= 80:
            tag, why = "late_winner", f"Won late (first goal after the pick at {min(fav_goals)}′): dominance held but it went close."
        elif kept_dom is False:
            tag, why = "won_against_run", "Won although the favourite stopped dominating after the pick: partly lucky."
        elif opp_red:
            tag, why = "opp_red", "Opponent red card after the pick helped."
        else:
            tag, why = "dominance_converted", "Dominance continued and turned into goals — the setup working as intended."
    else:
        if fav_red:
            tag, why = "fav_red", "Favourite had a man sent off after the pick."
        elif opp_goals and xa is not None and xa[1] < 0.3:
            tag, why = "sucker_punch", f"Opponent scored ({', '.join(str(m) + '′' for m in opp_goals)}) from very little (xG {xa[1]} after the pick)."
        elif not fav_goals and xa is not None and xa[0] >= 0.8:
            tag, why = "finishing", f"Favourite kept creating (xG {xa[0]} after the pick) but didn't score: finishing/goalkeeper variance."
        elif kept_dom is False:
            tag, why = "dominance_faded", "Favourite's pressure faded after the pick (shot/xG share dropped)."
        elif not fav_goals:
            tag, why = "blunt", "Favourite stayed on top but created little more (low xG after the pick): sterile dominance."
        else:
            tag, why = "conceded_equaliser", "Favourite scored but conceded too, so the margin needed wasn't reached."
    row.update(
        xg_after=f"{xa[0]}-{xa[1]}" if xa else "",
        shots_after=f"{sha[0]:g}-{sha[1]:g}" if sha else "",
        fav_goal_mins=" ".join(map(str, fav_goals)),
        opp_goal_mins=" ".join(map(str, opp_goals)),
        why_tag=tag, why=why,
    )
    return row


# ---------- report ----------
def _be(odds):
    return 1 / (1 + (odds - 1) * (1 - COMM))


def _bucket(row):
    pre = _f(row.get("prematch"), 9)
    live = _f(row.get("live_price"), 0)
    x = _pair(row.get("xg") or "")
    sot = _pair(row.get("sot") or "")
    yield "Tier", row["tier"]
    yield "State", row["state"]
    yield "Entry window", row.get("entry", "")
    yield "Live price", "<1.50" if live < 1.5 else "1.50-1.69" if live < 1.7 else "1.70-1.99" if live < 2 else "2.00+"
    yield "Pre-match price", "≤1.40" if pre <= 1.4 else "1.41-1.70" if pre <= 1.7 else "1.71-2.00"
    if x:
        d = x[0] - x[1]
        yield "xG lead at pick", "<0.5" if d < 0.5 else "0.5-0.99" if d < 1 else "1.0+"
    if sot:
        d = sot[0] - sot[1]
        yield "SoT lead at pick", "0-1" if d <= 1 else "2-3" if d <= 3 else "4+"
    if row.get("shadow_tier"):
        yield "Shadow tier (no pre-match points)", row["shadow_tier"]
    if row.get("sot_gate") not in (None, ""):
        yield "SoT lead ≥2 at pick", "yes" if str(row["sot_gate"]) == "1" else "no"
    yield "Flashscore data", "full (xG)" if row.get("xg") else "thin (no xG)"
    yield "On Betfair", "no" if str(row.get("not_on_betfair")) in ("1", "True") else "yes"
    if row.get("fav_ppg") and row.get("opp_ppg"):
        gap = _f(row["fav_ppg"]) - _f(row["opp_ppg"])
        yield "Table gap (pts/game)", "<0.3" if gap < 0.3 else "0.3-0.79" if gap < 0.8 else "0.8+"
        rk = int(_f(row.get("fav_rank"), 99))
        yield "Favourite's league position", "top 3" if rk <= 3 else "4-8" if rk <= 8 else "9+"
        op = int(_f(row.get("opp_form_pts"), -1))
        if op >= 0:
            yield "Opponent form (last 5, pts)", "0-4" if op <= 4 else "5-9" if op <= 9 else "10+"


def virtual_report(path):
    import csv as _csv
    try:
        rows = [r for r in _csv.DictReader(open(path)) if r.get("result")]
    except FileNotFoundError:
        return ""
    if not rows:
        return ""
    out = ["## Virtual bets — first price ≥1.70 in a window (Hans's method)", "",
           "| Group | Bets | Won | P/L (units) |", "|---|---|---|---|"]
    def line(lab, g):
        if g:
            w = sum(r["result"] == "WIN" for r in g)
            out.append(f"| {lab} | {len(g)} | {w} ({w/len(g):.0%}) | {sum(float(r['pl_units']) for r in g):+.2f} |")
    line("All", rows)
    for t in "ABCDE":
        line(f"Tier {t}", [r for r in rows if r["tier"] == t])
    for t in "ABC":
        line(f"Shadow tier {t}", [r for r in rows if r.get("shadow_tier") == t])
    line("SoT lead ≥2", [r for r in rows if r.get("sot_gate") == "1"])
    line("SoT lead <2", [r for r in rows if r.get("sot_gate") == "0"])
    line("On Betfair", [r for r in rows if r.get("not_on_betfair") != "1"])
    return "\n".join(out) + "\n\n"


def report(rows):
    s = [r for r in rows if r.get("result") and r["state"] == "level/behind"]
    bat = [r for r in rows if r.get("result") and r["state"] == "BATTERING"]
    lines = ["# Scanner lessons (auto-generated)", "",
             f"Settled level/behind picks: **{len(s)}** · battering picks: **{len(bat)}**.",
             f"Break-even uses each pick's live price (1 / odds). "
             f"Patterns need at least {MIN_N} picks before they count; treat them as hypotheses to approve, not rules.", ""]

    def row_stats(group):
        n = len(group)
        w = sum(r["result"].startswith("WIN") for r in group)
        prices = [_f(r.get("live_price")) for r in group if _f(r.get("live_price")) > 1]
        be = sum(_be(p) for p in prices) / len(prices) if prices else None
        roi = sum(((_f(r["live_price"]) - 1) * (1 - COMM) if r["result"].startswith("WIN") else -1)
                  for r in group if _f(r.get("live_price")) > 1) / max(len(prices), 1)
        return n, w, be, roi

    if s:
        n, w, be, roi = row_stats(s)
        lines += ["## Overall", "", f"{w}/{n} = **{w/n:.0%}** · break-even {be:.0%} · ROI at logged price {roi:+.0%}", ""]
        lines += ["## By factor", "", "| Factor | Group | Picks | Hit | Break-even | ROI |", "|---|---|---|---|---|---|"]
        groups = defaultdict(list)
        for r in s:
            for k, v in _bucket(r):
                groups[(k, v)].append(r)
        lessons = []
        for (k, v), g in sorted(groups.items()):
            n, w, be, roi = row_stats(g)
            lines.append(f"| {k} | {v} | {n} | {w/n:.0%} | {be:.0%} | {roi:+.0%} |" if be else f"| {k} | {v} | {n} | {w/n:.0%} | – | – |")
            if n >= MIN_N and be:
                if w / n >= be + 0.08:
                    lessons.append(f"✅ **{k} = {v}** is beating break-even ({w}/{n} = {w/n:.0%} vs {be:.0%}). Hypothesis: keep or lean into it.")
                elif w / n <= be - 0.08:
                    lessons.append(f"❌ **{k} = {v}** is losing ({w}/{n} = {w/n:.0%} vs {be:.0%} needed). Hypothesis: tighten or exclude.")
        lo = [r for r in s if 1 < _f(r.get("live_price")) < 1.7]
        hi = [r for r in s if _f(r.get("live_price")) >= 1.7]
        if lo and hi:
            a, b = row_stats(lo), row_stats(hi)
            lines += ["", "## 1.70 floor check", "",
                      f"Below 1.70 (skipped by the floor): {a[1]}/{a[0]} = {a[1]/a[0]:.0%} vs break-even {a[2]:.0%} · ROI {a[3]:+.0%}",
                      f"1.70 and above (bettable): {b[1]}/{b[0]} = {b[1]/b[0]:.0%} vs break-even {b[2]:.0%} · ROI {b[3]:+.0%}"]
            if a[0] >= 15 and b[0] >= 15:
                lines.append("➡ Enough data to decide: " + ("the floor is filtering out profitable picks — consider dropping it."
                             if a[3] > b[3] + 0.05 else "the floor is doing its job." if b[3] > a[3] + 0.05 else "no clear difference yet."))
        lines += ["", "## Emerging lessons", ""] + (lessons or ["Not enough picks per group yet."]) + [""]
    if bat:
        ng = sum(r["result"].startswith("WIN") for r in bat)
        rest = sum("rest −0.5 WIN" in r["result"] for r in bat)
        lines += ["## Battering at HT", "", f"Next goal / 2H over 0.5: {ng}/{len(bat)} · rest-of-match −0.5: {rest}/{len(bat)}", ""]
    tags = Counter((r["result"].split()[0], r.get("why_tag", "")) for r in rows if r.get("why_tag"))
    if tags:
        lines += ["## Why picks won or lost", "", "| Result | Reason | Count |", "|---|---|---|"]
        lines += [f"| {res} | {tag} | {c} |" for (res, tag), c in tags.most_common()]
        losses = Counter(t for (res, t), c in tags.items() for _ in range(c) if res == "LOSS")
        if losses:
            top, c = losses.most_common(1)[0]
            hint = {
                "finishing": "losses are mostly variance (chances created, not scored) — the signal may be fine; judge over a bigger sample.",
                "sucker_punch": "opponents scoring from nothing — consider requiring a larger SoT lead or avoiding teams with fast counters.",
                "dominance_faded": "pressure fades after the pick — consider requiring 2H surge confirmation or a later entry.",
                "blunt": "favourites dominate without creating — weight xG lead more than possession/shots.",
                "fav_red": "red cards — unpredictable, ignore.",
                "conceded_equaliser": "favourites scoring and conceding — open games; consider opponent's chance quality.",
            }.get(top, "")
            lines += ["", f"Most common loss reason: **{top}** ({c}). {hint}", ""]
    return "\n".join(lines) + "\n"


def recent_lines(rows, since_iso):
    out = []
    for r in rows:
        if r.get("result") and r.get("settled_utc", "") >= since_iso:
            out.append(f"{'✅' if r['result'].startswith('WIN') else '❌'} [{r['tier']}] {r['match']} {r.get('final','')} — {r.get('why','')}")
    return out


def tier_summary(log, vpath, mpath):
    """Three separate questions per tier (2 Dec, Hans): does the pick win? could you get on at ≥1.70?
    what did your real bets make? Logged-price units are deliberately not shown: nobody bets at 1.2."""
    import csv as _csv

    def rd(p):
        try:
            return list(_csv.DictReader(open(p)))
        except FileNotFoundError:
            return []

    def outcome(r):
        x = r.get("result", "")
        x = x.split("·")[-1] if "rest" in x else x
        return "W" if "WIN" in x else "L" if "LOSS" in x else "V" if x else ""
    v = [r for r in rd(vpath) if r.get("result")]
    mine = [r for r in rd(mpath) if r.get("on_rule") == "1"]
    off = [r for r in rd(mpath) if r.get("on_rule") == "0"]
    out = ["Tier | Picks win rate (all; priceable = to-win ≥1.35) | Price reached ≥1.70 → P/L | Your on-rule bets"]
    for t in "ABCDE":
        p = [r for r in log if r.get("tier") == t and outcome(r) in "WL" and outcome(r)]
        if not p and t in "DE":
            continue
        w = sum(outcome(r) == "W" for r in p)
        pb = [r for r in p if r.get("state") != "BATTERING" and float(r.get("live_price") or 0) >= 1.35]
        wb = sum(outcome(r) == "W" for r in pb)  # picks with a realistic price (to-win >= 1.35 at entry)
        vt = [r for r in v if r["tier"] == t]
        vw = sum(r["result"] == "WIN" for r in vt)
        mt = [r for r in mine if r["tier"] == t]
        mw = sum(float(r["pl"]) > 0 for r in mt)
        ml = sum(float(r["pl"]) < 0 for r in mt)
        out.append(f"{t} | {w}/{len(p)} ({w / max(len(p), 1):.0%}); priceable {wb}/{len(pb)} ({wb / max(len(pb), 1):.0%}) | {len(vt)} reached, {vw}–{len(vt) - vw}, "
                   f"{sum(float(r['pl_units']) for r in vt):+.1f}u | {mw}–{ml}, £{sum(float(r['pl']) for r in mt):+,.0f}")
    # New definitions from 6 Dec 16:30 UTC: B = B+ (back), D = LAY TEST (paper). Units at Betfair price, else bet365.
    cut = "2026-12-06T16:30"
    # From 6 Dec 18:40: tier C = B+. Lay test = tier D plus level B picks with the favourite under 10 shots.
    def _fs(r):
        try:
            return float(r.get("shots", "").split("-")[0])
        except ValueError:
            return 99
    nb = [r for r in log if r.get("tier") == "C" and r.get("logged_utc", "") >= "2026-12-06T18:40"
          and r.get("state") != "BATTERING" and outcome(r) in "WL" and outcome(r)]
    nd = [r for r in log if r.get("logged_utc", "") >= cut and outcome(r) in "WL" and outcome(r) and r.get("state") != "BATTERING"
          and (r.get("tier") == "D" or (r.get("tier") == "B" and str(r.get("lead")) == "0" and _fs(r) < 10))]
    if nb or nd:
        def px(r, k):
            return float(r.get(k) or 0) or float(r.get("live_price") or 0)
        ub = sum((px(r, "bf_back") - 1) * 0.98 if outcome(r) == "W" else -1 for r in nb)
        ud = sum(0.98 if outcome(r) == "L" else -(px(r, "bf_lay") - 1) for r in nd)
        out.append(f"Since 6 Dec: C (B+) back {sum(outcome(r) == 'W' for r in nb)}/{len(nb)} → {ub:+.1f}u · "
                   f"D lay test: fav failed {sum(outcome(r) == 'L' for r in nd)}/{len(nd)} → lay {ud:+.1f}u (paper)")
    if off:
        out.append(f"Off-rule bets: {sum(float(r['pl']) > 0 for r in off)}–{sum(float(r['pl']) < 0 for r in off)}, "
                   f"£{sum(float(r['pl']) for r in off):+,.0f}")
    return "\n".join(out)
