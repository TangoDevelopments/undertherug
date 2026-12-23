"""The runner board's 80+ log as a CSV, plus a short 2x+ vs under-2x comparison (owner, 2026-12-11: "filter out the
< 2x coins from the profitable ones"). Offline: reads runners.sqlite only, no API calls.

    python3 scripts/runner_strong_export.py /opt/undertherug/runners.sqlite out.csv
    python3 scripts/runner_strong_export.py --listings /opt/undertherug/runners.sqlite listings.csv

One row per 80+ token: score at the flag and its peak, minutes at 80+, market cap at the flag and peak, the best
move within 24 h, whether it reached 2x (blank while its 24 h are still running and it hasn't), the KOLs in, and
each score part and flag at the flag. The summary compares averages between the two groups. With few tokens it is
a description, not proof.

RugCheck shadow log (2026-12-12): each row also carries the RugCheck report saved at call time (`rc_*` columns:
score, normalised score, risk names, insiders, top-10 holder %, creator's other tokens, launchpad, LP locked %, the
read's delay after the call, or why there is none), and the summary compares runner / 2x+ / under 2x / lost against
them. --listings does the same for every listed token (runner / not runner / lost).

Red-flag holders (2026-12-14): `rf_*` columns from the shadow log saved at call time (traders early in, the share of
supply their wallets held, flagged ones marked): the group (flagged in / other KOLs only / no KOL), how many flagged
and other traders, their supply shares. Rows from before the shadow log are rebuilt from the board's trades and
holder checks (rf_source "rebuilt", shares unknown). The summary compares outcomes per group and per flagged supply
share, then each trader's exit record (outcomes of the listed tokens they were early in, and how fast they sold).
The flagged list: the marks saved at call time plus --flags FILE (default: red_flags.local.txt beside the database).
It is private: never commit it or the output.

Bundle % (2026-12-15): `bn_*` columns from the bundle shadow log saved at call time: wallets that bought in the
launch block (bn_n1) and the 3-slot launch window (bn_n3), the share of supply they still held (bn_held1_pct,
bn_held3_pct) and bought (bn_bought1_pct, bn_bought3_pct). The summary compares outcomes per held-share bucket
(the owner's line: 10%).

    python3 scripts/runner_strong_export.py [--listings] [--flags FILE] runners.sqlite [out.csv]
"""
from __future__ import annotations

import csv
import json
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from undertherug import runners as rn  # noqa: E402 - the board's own rules for "early in" and the exit record

TWO_X, WINDOW_S = 2.0, 24 * 3600
PARTS = ["volume", "spike", "hidden", "public", "buyers", "mcap_band", "penalties"]
RC_NUMS = ["rc_score_norm", "rc_score", "rc_insiders", "rc_top10_pct", "rc_creator_tokens", "rc_lp_locked_pct", "rc_risks_n"]


def _rugcheck(db, moment: str) -> dict:
    """(mint, ref) -> the RugCheck row saved at that call moment."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='rugcheck'").fetchone():
        return {}
    return {(r["mint"], r["ref"]): dict(r) for r in db.execute("SELECT * FROM rugcheck WHERE moment=?", (moment,))}


def rc_columns(rc: dict | None) -> dict:
    if rc is None or rc.get("fetched_ts") is None:
        why = None if rc is None else (rc.get("error") or "pending")
        return {"rc_score_norm": None, "rc_score": None, "rc_risks": None, "rc_risks_n": None, "rc_insiders": None,
                "rc_top10_pct": None, "rc_creator_tokens": None, "rc_launchpad": None, "rc_lp_locked_pct": None,
                "rc_rugged": None, "rc_delay_s": None, "rc_missing": why or "not logged"}
    risks = json.loads(rc.get("risks") or "[]")
    return {"rc_score_norm": rc["score_norm"], "rc_score": rc["score"],
            "rc_risks": "; ".join(f"{k.get('name')} ({k.get('level')})" for k in risks), "rc_risks_n": len(risks),
            "rc_insiders": rc["insiders"], "rc_top10_pct": rc["top10_pct"], "rc_creator_tokens": rc["creator_tokens"],
            "rc_launchpad": rc["launchpad"], "rc_lp_locked_pct": rc["lp_locked_pct"], "rc_rugged": rc["rugged"],
            "rc_delay_s": rc["fetched_ts"] - rc["call_ts"], "rc_missing": None}


def default_flags(db_path: str) -> set[str]:
    return rn.load_red_flags(Path(db_path).with_name(rn.RED_FLAGS_FILE))


def _redflag(db, moment: str) -> dict:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='redflag'").fetchone():
        return {}
    return {(r["mint"], r["ref"]): dict(r) for r in db.execute("SELECT * FROM redflag WHERE moment=?", (moment,))}


def _rebuild(db, mint: str, call_ts: int, flags) -> list[dict]:
    """Who was early at a call moment from before the shadow log: trades and holder-check rows (shares unknown:
    today's amounts are not the amounts at the call)."""
    trades = [dict(t) for t in db.execute("SELECT * FROM kol_trade WHERE mint=? AND ts>=? AND ts<=?",
                                          (mint, call_ts - rn.KOL_LOOKBACK_S, call_ts))]
    hold = [dict(h) for h in db.execute("SELECT * FROM holding WHERE mint=?", (mint,))] if db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='holding'").fetchone() else []
    return rn.early_traders(trades, hold, call_ts, None, None, flags)


def rf_columns(db, saved: dict | None, mint: str, call_ts: int, flags) -> dict:
    if saved is not None:
        early, src = json.loads(saved["traders"] or "[]"), "call time"
        for e in early:
            e["flagged"] = bool(e.get("flagged")) or rn.is_flagged(e["trader"], e.get("name"), flags)
    else:
        early, src = _rebuild(db, mint, call_ts, flags), "rebuilt"
    s = rn.red_flag_summary(early)
    group = "flagged in" if s["flagged_n"] else ("other KOLs only" if s["other_n"] else "no KOL")
    return {"rf_group": group, "rf_source": src, "rf_flagged_n": s["flagged_n"], "rf_flagged": "; ".join(s["flagged"]),
            "rf_flagged_share": s["flagged_share"], "rf_other_n": s["other_n"], "rf_other_share": s["other_share"]}


def outcome(runner, lost, peak_x, two_x=None) -> str:
    if runner == 1:
        return "runner"
    if lost:
        return "lost"
    if two_x == 1 or (two_x is None and runner == 0 and peak_x and peak_x >= TWO_X):
        return "2x+"
    if two_x == 0 or runner == 0:
        return "under 2x"
    return "open"


def rows(db_path: str, now: int | None = None, flags=None) -> list[dict]:
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    now = now or int(time.time())
    has_samples = bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='strong_sample'").fetchone())
    rcs, rfs, bns = _rugcheck(db, "strong"), _redflag(db, "strong"), _bundle(db, "strong")
    flags = default_flags(db_path) if flags is None else set(flags)
    out = []
    for st in db.execute("SELECT * FROM strong ORDER BY first_ts"):
        st = dict(st)
        mult = (st["peak_price"] / st["first_price"]) if st["first_price"] and st["peak_price"] else None
        two = 1 if mult and mult >= TWO_X else (0 if now - st["first_ts"] > WINDOW_S or st["runner"] is not None else None)
        parts = json.loads(st.get("parts") or "{}")
        flags = json.loads(st.get("flags") or "[]")
        n_samples = (db.execute("SELECT COUNT(*) FROM strong_sample WHERE strong_id=?", (st["id"],)).fetchone()[0]
                     if has_samples else 0)
        r = {"symbol": st["symbol"], "mint": st["mint"],
             "flagged_utc": time.strftime("%Y-%m-%d %H:%M", time.gmtime(st["first_ts"])),
             "score_at_flag": st["first_score"], "peak_score": st.get("peak_score") or st["first_score"],
             "mins_at_80": round((st.get("secs_80") or 0) / 60, 1), "fdv_at_flag": st["first_fdv"], "peak_fdv": st["peak_fdv"],
             "peak_x": round(mult, 2) if mult else None, "two_x": two, "runner": st["runner"], "lost": 1 if st.get("lost_ts") else 0,
             "kols": len(json.loads(st["kols"] or "[]")), "samples": n_samples}
        r.update({f"part_{k}": parts.get(k) for k in PARTS})
        r["flags"] = " ".join(flags)
        r.update(rc_columns(rcs.get((st["mint"], st["id"]))))
        r["outcome"] = outcome(st["runner"], r["lost"], r["peak_x"], two)
        r.update(rf_columns(db, rfs.get((st["mint"], st["id"])), st["mint"], st["first_ts"], flags))
        r.update(bn_columns(bns.get((st["mint"], st["id"]))))
        out.append(r)
    return out


def listing_rows(db_path: str, flags=None) -> list[dict]:
    """Every listed token (score LIST_SCORE+) with its outcome, the RugCheck report and the red-flag holders at
    listing time."""
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    rcs, rfs, bns = _rugcheck(db, "listing"), _redflag(db, "listing"), _bundle(db, "listing")
    flags = default_flags(db_path) if flags is None else set(flags)
    out = []
    for li in db.execute("SELECT * FROM listing ORDER BY first_ts"):
        li = dict(li)
        mult = (li["peak_price"] / li["first_price"]) if li["first_price"] and li["peak_price"] else None
        r = {"symbol": li["symbol"], "mint": li["mint"], "listed_utc": time.strftime("%Y-%m-%d %H:%M", time.gmtime(li["first_ts"])),
             "list": li["list"], "score_at_listing": li["first_score"], "fdv_at_listing": li["first_fdv"],
             "peak_fdv": li["peak_fdv"], "peak_x": round(mult, 2) if mult else None, "runner": li["runner"],
             "lost": 1 if li.get("lost_ts") else 0, "kols": len(json.loads(li["kols"] or "[]"))}
        r.update(rc_columns(rcs.get((li["mint"], li["first_ts"]))))
        r["outcome"] = outcome(li["runner"], r["lost"], r["peak_x"])
        r.update(rf_columns(db, rfs.get((li["mint"], li["first_ts"])), li["mint"], li["first_ts"], flags))
        r.update(bn_columns(bns.get((li["mint"], li["first_ts"]))))
        out.append(r)
    return out


def _bundle(db, moment: str) -> dict:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='bundle'").fetchone():
        return {}
    return {(r["mint"], r["ref"]): dict(r) for r in db.execute("SELECT * FROM bundle WHERE moment=?", (moment,))}


def bn_columns(b: dict | None) -> dict:
    keys = ["n1", "n3", "held1_pct", "held3_pct", "bought1_pct", "bought3_pct", "unknown_n", "cut"]
    if not b or b.get("fetched_ts") is None:
        return {**{f"bn_{k}": None for k in keys}, "bn_missing": (b or {}).get("error") or "not logged"}
    return {**{f"bn_{k}": b[k] for k in keys}, "bn_missing": None if b["launch_slot"] is not None else "no launch buy"}


def bundle_bucket(r: dict) -> str:
    v = r.get("bn_held1_pct")
    if v is None:
        return "not logged"
    return "0% (sold out)" if v == 0 else "under 5%" if v < 5 else f"5-{rn.BUNDLE_MAX_PCT:g}%" if v <= rn.BUNDLE_MAX_PCT \
        else f"over {rn.BUNDLE_MAX_PCT:g}%"


def bundle_summary(rs: list[dict]) -> str:
    """Outcomes per share of supply the launch block still held at call time. Few rows: a description, not proof."""
    order = ["not logged", "0% (sold out)", "under 5%", f"5-{rn.BUNDLE_MAX_PCT:g}%", f"over {rn.BUNDLE_MAX_PCT:g}%"]
    lines = ["Launch bundle still holding at call time (launch block, % of supply):"]
    lines += [_outcome_line(b, g) for b in order if (g := [r for r in rs if bundle_bucket(r) == b])]
    return "\n".join(lines)


def _avg_lines(groups: dict[str, list[dict]], keys: list[str]) -> list[str]:
    lines = []
    for k in keys:
        cells = []
        for name, g in groups.items():
            vals = [r[k] for r in g if isinstance(r.get(k), (int, float))]
            cells.append(f"{name} {sum(vals) / len(vals):,.1f} (n={len(vals)})" if vals else f"{name} -")
        lines.append(f"  {k:<18} " + " | ".join(cells))
    return lines


def rugcheck_summary(groups: dict[str, list[dict]]) -> str:
    """RugCheck at call time against outcomes: averages, and how often each risk name shows per group."""
    logged = sum(1 for g in groups.values() for r in g if r.get("rc_missing") is None)
    if not logged:
        return "RugCheck at call time: no reports logged yet"
    lines = [f"RugCheck at call time ({logged} reports in these groups):"] + _avg_lines(groups, RC_NUMS)
    names = Counter()
    per: dict[str, Counter] = {}
    for name, g in groups.items():
        c = Counter()
        for r in g:
            if r.get("rc_missing") is None:
                c.update({x.split(" (")[0] for x in (r["rc_risks"] or "").split("; ") if x})
        per[name] = c
        names.update(c)
    if names:
        lines.append("  risk names (share of each group's logged reports):")
        for risk, _ in names.most_common(15):
            cells = []
            for name, g in groups.items():
                n = sum(1 for r in g if r.get("rc_missing") is None)
                cells.append(f"{name} {100 * per[name][risk] / n:.0f}%" if n else f"{name} -")
            lines.append(f"    {risk[:40]:<40} " + " | ".join(cells))
    return "\n".join(lines)


OUTCOMES = ["runner", "2x+", "under 2x", "lost", "open"]
RF_GROUPS = ["flagged in", "other KOLs only", "no KOL"]


def _outcome_line(label: str, g: list[dict]) -> str:
    c = Counter(r["outcome"] for r in g)
    done = len(g) - c["open"]
    pct = (lambda k: f" ({100 * c[k] / done:.0f}%)" if done else "")
    return (f"  {label:<26} n={len(g):<4} " + "  ".join(f"{k} {c[k]}{pct(k) if k != 'open' else ''}" for k in OUTCOMES))


def share_bucket(r: dict) -> str:
    if not r["rf_flagged_n"]:
        return "no flagged trader in"
    v = r["rf_flagged_share"]
    if v is None:
        return "in, share unknown"
    return "in, 0% (bought, not held)" if v == 0 else "in, under 1%" if v < 1 else "in, 1-5%" if v < 5 else "in, 5%+"


def red_flag_summary(rs: list[dict]) -> str:
    """Outcomes per group (flagged in / other KOLs only / no KOL) and per flagged supply share. Few rows: a
    description, not proof."""
    if not rs:
        return "Red-flag holders at call time: no rows"
    saved = sum(1 for r in rs if r["rf_source"] == "call time")
    lines = [f"Red-flag holders at call time ({saved} saved at the call, {len(rs) - saved} rebuilt from trades):"]
    lines += [_outcome_line(g, [r for r in rs if r["rf_group"] == g]) for g in RF_GROUPS]
    lines.append("  supply share held by flagged traders (saved rows only have shares):")
    order = ["no flagged trader in", "in, share unknown", "in, 0% (bought, not held)", "in, under 1%", "in, 1-5%", "in, 5%+"]
    lines += [_outcome_line(b, g) for b in order if (g := [r for r in rs if share_bucket(r) == b])]
    return "\n".join(lines)


def exit_rows(db_path: str, flags=None) -> list[dict]:
    """Per trader: the exit record (runners.exit_record) over the decided listings, flagged traders first."""
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    flags = default_flags(db_path) if flags is None else set(flags)
    for r in _redflag(db, "listing").values():   # traders marked at call time stay flagged
        flags |= {rn.flag_key(e["trader"]) for e in json.loads(r["traders"] or "[]") if e.get("flagged")}
    lis = [dict(x) for x in db.execute("SELECT * FROM listing WHERE runner IS NOT NULL")]
    trades: dict[str, list] = {}
    for t in db.execute("SELECT * FROM kol_trade"):
        trades.setdefault(t["mint"], []).append(dict(t))
    hold: dict[str, list] = {}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='holding'").fetchone():
        for h in db.execute("SELECT * FROM holding"):
            hold.setdefault(h["mint"], []).append(dict(h))
    rec = rn.exit_record(lis, trades, hold, flags)
    return sorted(rec.values(), key=lambda e: (not e["flagged"], -e["tokens"], e["trader"]))


def exit_summary(ex: list[dict], top: int = 20) -> str:
    if not ex:
        return "Exit record: no decided listings with board traders early in"
    lines = ["Exit record (decided listings each trader was early in; sells seen on hot / holder-checked tokens only):",
             f"  {'trader':<22} {'flag':<4} {'tokens':>6} {'runner':>6} {'2x+':>4} {'<2x':>4} {'lost':>4} {'sold':>4} "
             f"{'<1h':>4} {'median hold':>12}"]
    shown = [e for e in ex if e["flagged"]] + [e for e in ex if not e["flagged"]][:top]
    for e in shown:
        hold = f"{e['median_hold_min']:,.0f} min" if e["median_hold_min"] is not None else "-"
        lines.append(f"  {(e['name'] or e['trader'])[:22]:<22} {'yes' if e['flagged'] else '':<4} {e['tokens']:>6} "
                     f"{e['runners']:>6} {e['two_x']:>4} {e['under_2x']:>4} {e['lost']:>4} {e['sold']:>4} "
                     f"{e['quick_exits']:>4} {hold:>12}")
    for name, g in (("flagged", [e for e in ex if e["flagged"]]), ("others", [e for e in ex if not e["flagged"]])):
        n = sum(e["tokens"] for e in g)
        if n:
            lines.append(f"  {name} in total: {n} tokens, {100 * sum(e['runners'] for e in g) / n:.0f}% runners, "
                         f"{100 * sum(e['lost'] for e in g) / n:.0f}% lost, {100 * sum(e['quick_exits'] for e in g) / n:.0f}% "
                         f"sold within 1 h")
    return "\n".join(lines)


def summary(rs: list[dict]) -> str:
    groups = {"2x+": [r for r in rs if r["two_x"] == 1], "under 2x": [r for r in rs if r["two_x"] == 0]}
    pending = sum(1 for r in rs if r["two_x"] is None)
    lines = [f"{len(rs)} tokens: {len(groups['2x+'])} reached 2x, {len(groups['under 2x'])} didn't, {pending} still open"]
    keys = ["score_at_flag", "peak_score", "mins_at_80", "fdv_at_flag", "kols"] + [f"part_{k}" for k in PARTS]
    for k in keys:
        cells = []
        for name, g in groups.items():
            vals = [r[k] for r in g if isinstance(r[k], (int, float))]
            cells.append(f"{name} {sum(vals) / len(vals):,.1f}" if vals else f"{name} -")
        lines.append(f"  {k:<16} " + " | ".join(cells))
    rc_groups = {"runner": [r for r in rs if r["runner"] == 1], **groups, "lost": [r for r in rs if r["lost"]]}
    lines.append(rugcheck_summary(rc_groups))
    lines.append(red_flag_summary(rs))
    lines.append(bundle_summary(rs))
    return "\n".join(lines)


def listing_summary(rs: list[dict], exits: list[dict] | None = None) -> str:
    groups = {"runner": [r for r in rs if r["runner"] == 1],
              "not runner": [r for r in rs if r["runner"] == 0 and not r["lost"]], "lost": [r for r in rs if r["lost"]]}
    open_ = sum(1 for r in rs if r["runner"] is None)
    head = (f"{len(rs)} listed tokens: {len(groups['runner'])} runners, {len(groups['not runner'])} not, "
            f"{len(groups['lost'])} lost (under half the call), {open_} still open")
    out = head + "\n" + rugcheck_summary(groups) + "\n" + red_flag_summary(rs) + "\n" + bundle_summary(rs)
    return out + ("\n" + exit_summary(exits) if exits is not None else "")


def _write(path: str, rs: list[dict]) -> None:
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rs[0]) if rs else ["symbol"])
        w.writeheader()
        w.writerows(rs)


def main(argv: list[str]) -> int:
    args, flags_file = [], None
    it = iter(argv[1:])
    for a in it:
        if a == "--flags":
            flags_file = next(it, None)
        elif a != "--listings":
            args.append(a)
    listings = "--listings" in argv[1:]
    if not args:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    flags = rn.load_red_flags(flags_file) if flags_file else None
    rs = listing_rows(args[0], flags) if listings else rows(args[0], flags=flags)
    ex = exit_rows(args[0], flags) if listings else None
    if len(args) > 1:
        _write(args[1], rs)
        if ex is not None:   # the exit record beside it: out.csv -> out.exits.csv
            _write(str(Path(args[1]).with_suffix(".exits.csv")), ex)
    print(listing_summary(rs, ex) if listings else summary(rs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
