"""`utr refresh`: run lookups for a list of wallets (e.g. KOLs) and save each report.

One data source, one rate limit and one history cache are shared by every target, and targets run one at a
time, so the Helius request rate (`helius.max_rps`) holds across the whole run. A report still fresh in the
cache (`collect.result_max_age_hours`) is reused with no API calls unless `refresh=True`. One failing wallet
is recorded and the run goes on. `index.json` in the output folder is rewritten after every wallet, so an
interrupted run keeps what it finished; `utr view --dir FOLDER` browses the saved reports.
"""
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .addresses import is_valid_address
from .links import build_link_report
from .score import BAND_TEXT, score_report


@dataclass
class Entry:
    address: str
    name: str | None = None
    line: int = 0


def parse_list(text: str) -> tuple[list[Entry], list[str]]:
    """One wallet per line: an address and, optionally, a name before or after it. `#` starts a comment.
    Returns (entries, problems); duplicates keep the first line."""
    entries, problems, seen = [], [], set()
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        toks = line.replace(",", " ").split()
        addrs = [t for t in toks if is_valid_address(t)]
        if len(addrs) != 1:
            problems.append(f"line {n}: expected one Solana address, found {len(addrs)}: {line!r}")
            continue
        a = addrs[0]
        if a in seen:
            problems.append(f"line {n}: duplicate of an earlier line, skipped")
            continue
        seen.add(a)
        name = " ".join(t for t in toks if t != a) or None
        entries.append(Entry(a, name, n))
    return entries, problems


def load_list(path: str | Path) -> tuple[list[Entry], list[str]]:
    return parse_list(Path(path).read_text())


def config_key(cfg) -> str:
    from .cli import _config_key
    return _config_key(cfg)


def lookup(address: str, cfg, hubs, *, source, cache=None, solscan=None, now_ts: int | None = None,
           refresh: bool = False, progress=None) -> tuple[dict, bool]:
    """One lookup, as `utr links` does it. Returns (report dict, reused_from_cache)."""
    now = int(now_ts if now_ts is not None else time.time())
    key = config_key(cfg) if cache is not None else None
    if cache is not None and not refresh:
        saved = cache.result(address, key, max_age_s=cfg.collect.result_max_age_hours * 3600, now=now)
        if saved is not None:
            from .identity import ensure_identities
            return ensure_identities(saved, source, cache=cache, now=now), True
    rep = build_link_report(source, address, cfg, hubs, now_ts=now_ts, solscan=solscan, cache=cache,
                            progress=progress).to_dict()
    if cache is not None:
        cache.save_result(address, key, rep, now=now)
    return rep, False


def _write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, path)


def refresh_list(entries: list[Entry], cfg, hubs, out_dir: str | Path, *, source, cache=None, solscan=None,
                 now_ts: int | None = None, refresh: bool = False, max_calls: int | None = None,
                 list_name: str | None = None, log=None) -> dict:
    """Look up every entry in order; save `<address>.json` per wallet and `index.json`. Returns the index."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    log = log or (lambda s: print(s, file=sys.stderr))
    index = {"list": list_name, "started_at": int(time.time()), "finished_at": None,
             "max_calls": max_calls, "wallets": [], "totals": {}}
    used = 0
    for i, e in enumerate(entries, 1):
        row = {"address": e.address, "name": e.name, "status": None, "file": None, "api_calls": 0,
               "seconds": None, "bands": None, "top_score": None, "busy": None, "error": None, "cache_age_hours": None}
        tag = f"[{i}/{len(entries)}] {e.name + ' ' if e.name else ''}{e.address}"
        if max_calls is not None and used >= max_calls:
            row["status"] = "skipped"
            row["error"] = f"run budget of {max_calls} API calls used up"
            index["wallets"].append(row)
            log(f"{tag}: skipped (budget used up)")
            continue
        t0 = time.monotonic()
        try:
            rep, cached = lookup(e.address, cfg, hubs, source=source, cache=cache, solscan=solscan,
                                 now_ts=now_ts, refresh=refresh)
            ranked = score_report(rep, cfg.scoring)
            calls = 0 if cached else int(rep.get("api_calls") or 0)
            used += calls
            fname = f"{e.address}.json"
            _write_json(out / fname, rep)
            row.update(status="cached" if cached else "ok", file=fname, api_calls=calls,
                       bands={b: sum(1 for s in ranked if s["band"] == b) for b in BAND_TEXT},
                       top_score=ranked[0]["score"] if ranked else None, busy=rep.get("busy"),
                       cache_age_hours=(rep.get("cached_result") or {}).get("age_hours"))
        except KeyboardInterrupt:
            row.update(status="error", error="interrupted")
            index["wallets"].append(row)
            _finish(index, out)
            raise
        except Exception as ex:  # noqa: BLE001 - one wallet must not stop the run
            row.update(status="error", error=f"{type(ex).__name__}: {ex}")
        row["seconds"] = round(time.monotonic() - t0, 1)
        index["wallets"].append(row)
        _finish(index, out, final=False)
        log(f"{tag}: {summary_line(row)}")
    return _finish(index, out)


def _finish(index: dict, out: Path, final: bool = True) -> dict:
    ws = index["wallets"]
    index["totals"] = {
        "wallets": len(ws),
        **{s: sum(1 for w in ws if w["status"] == s) for s in ("ok", "cached", "error", "skipped")},
        "api_calls": sum(w["api_calls"] for w in ws),
        "seconds": round(sum(w["seconds"] or 0 for w in ws), 1),
    }
    if final:
        index["finished_at"] = int(time.time())
    _write_json(out / "index.json", index)
    return index


def summary_line(w: dict) -> str:
    if w["status"] in ("error", "skipped"):
        return f"{w['status']}: {w['error']}"
    b = w["bands"]
    how = f"cached, {w['cache_age_hours']} h old" if w["status"] == "cached" else f"{w['api_calls']} calls"
    return (f"{b['likely']} likely, {b['possible']} possible, {b['weak']} weak "
            f"({how}, {w['seconds']} s{', busy' if w['busy'] else ''})")


def totals_line(index: dict) -> str:
    t = index["totals"]
    return (f"{t['wallets']} wallets: {t['ok']} looked up, {t['cached']} cached, {t['error']} errors, "
               f"{t['skipped']} skipped; {t['api_calls']} API calls, {t['seconds']} s")


def add_to_list(out_dir: str | Path, address: str, name: str | None, rep: dict, sc=None) -> dict:
    """Add (or refresh) one wallet in a `utr refresh` folder: its report file, its row in index.json, and a
    line in kols.txt so the next `utr refresh` keeps it. Used by the beta app when a CabalSpy KOL is looked up."""
    from .config import ScoringConfig
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    ix_path = out / "index.json"
    try:
        index = json.loads(ix_path.read_text())
    except (OSError, ValueError):
        index = {"list": "kols.txt", "started_at": int(time.time()), "finished_at": None, "max_calls": None,
                 "wallets": [], "totals": {}}
    ranked = score_report(rep, sc or ScoringConfig())
    fname = f"{address}.json"
    _write_json(out / fname, {k: v for k, v in rep.items() if k != "cached_result"})
    row = next((w for w in index["wallets"] if w["address"] == address), None)
    if row is None:
        row = {"address": address, "name": name, "api_calls": 0, "seconds": None, "error": None, "cache_age_hours": None}
        index["wallets"].append(row)
    row.update(name=row.get("name") or name, status="ok", file=fname, busy=rep.get("busy"),
               bands={b: sum(1 for s in ranked if s["band"] == b) for b in BAND_TEXT},
               top_score=ranked[0]["score"] if ranked else None)
    kols = out / "kols.txt"
    try:
        have = {e.address for e in parse_list(kols.read_text())[0]} if kols.exists() else set()
        if address not in have:
            with open(kols, "a") as fh:
                fh.write(f"{name or ''} {address}".strip() + "\n")
    except OSError:
        pass
    return _finish(index, out)
