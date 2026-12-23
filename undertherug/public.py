"""Public reports. Since 2026-12-03 every saved report opens at /w/<address> for everyone (signed in or not), with
its own share card (sharecard.py). The daily "Today's three" (frozen copies at /r/<kol>, /reports) is retired: its
table stays only so old /r/<kol> links redirect to /w/<address>. One KOL a day is still picked at random for the
admin's X post (app.xpick).

Privacy, by construction:
- Any wallet named in the owner's private files is never shown signed out, never carded and never picked
  (`exclusions`): the validation files, the owner's own saved lookups (out_fomo4.json, out5.json) and an optional
  `public_exclude.local.txt` / UTR_PUBLIC_EXCLUDE.
- A public page keeps only what the results page needs (`public_view`): no tester data, no private wallet
  names, no lookup internals (API calls, timings, cache), no names from wallet-identity services.
Stdlib only.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import zlib
from datetime import datetime, timezone
from pathlib import Path

B58 = re.compile(r"\b[1-9A-HJ-NP-Za-km-z]{32,44}\b")

# fields of the results page data a public copy keeps (everything else is dropped)
KEEP = ("target", "name", "profile", "ranked", "band_text", "families", "family_title", "activity_labels",
        "dead_labels", "service_accounts", "service_like", "known_services")
KEEP_SUMMARY = ("n_candidates", "bands", "side_bands", "activity_counts", "co_trading", "activity", "filtered_links",
                "truncated", "cached_result")


def day_of(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def slug(name: str | None) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s[:40] or "report"


def exclusions(root: str | Path = ".") -> set[str]:
    """Every wallet address in the owner's private files: never published. Missing files are skipped."""
    root = Path(root)
    out: set[str] = set()
    extra = os.environ.get("UTR_PUBLIC_EXCLUDE")
    files = [root / "validation" / "known_links.local.toml", root / "validation" / "labels.local.json",
             root / "public_exclude.local.txt"] + ([Path(extra)] if extra else [])
    for f in files:
        try:
            out |= set(B58.findall(f.read_text(errors="replace")))
        except OSError:
            pass
    for name in ("out_fomo4.json", "out5.json"):  # the owner's own lookups: their target, and every wallet in them
        try:
            out |= set(B58.findall((root / name).read_text(errors="replace")))
        except OSError:
            pass
    return out


def noindex(root: str | Path = ".") -> set[str]:
    """Wallets whose public report stays open and trackable but is kept out of search (G2): left out of the sitemap
    and served with <meta name="robots" content="noindex">. From `noindex.local.txt` (+ UTR_NOINDEX), one per line."""
    root = Path(root)
    out: set[str] = set()
    extra = os.environ.get("UTR_NOINDEX")
    for f in [root / "noindex.local.txt"] + ([Path(extra)] if extra else []):
        try:
            out |= set(B58.findall(f.read_text(errors="replace")))
        except OSError:
            pass
    return out


def public_view(data: dict) -> dict:
    """The results page data, cut down to what a signed-out visitor sees (/w/<address>, share cards, X drafts)."""
    out = {k: data.get(k) for k in KEEP if k in data}
    out["labels"] = {data["target"]: data["name"]} if data.get("name") else {}
    out["summary"] = {k: (data.get("summary") or {}).get(k) for k in KEEP_SUMMARY}
    out["ranked"] = [dict(s) for s in out.get("ranked") or []]
    for s in out["ranked"]:
        k = s.get("other_kol")
        if k and not k.get("name"):  # known only from a wallet-identity service: kept apart, never named
            s["other_kol"] = {"name": None, "handle": None}
    return out


class PublicStore:
    """The retired Today's three (public_report table). Read only for old /r/ links; `add`/`publish` stay for tests."""
    COLS = ("id", "address", "name", "day", "status", "picked", "published")

    def __init__(self, path: str | Path):
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            # status: draft (picked, waiting for approval) | live (published) | dropped (swapped out or unpublished)
            self._db.execute("CREATE TABLE IF NOT EXISTS public_report (id INTEGER PRIMARY KEY, address TEXT NOT NULL, "
                             "name TEXT, day TEXT NOT NULL, status TEXT NOT NULL, picked INTEGER NOT NULL, "
                             "published INTEGER, data BLOB)")
            if "card" not in {r[1] for r in self._db.execute("PRAGMA table_info(public_report)")}:
                self._db.execute("ALTER TABLE public_report ADD COLUMN card BLOB")  # the share card (PNG, 1200x630)

    def _rows(self, where: str = "1", args: tuple = ()) -> list[dict]:
        with self._lock:
            rows = self._db.execute(f"SELECT {', '.join(self.COLS)} FROM public_report WHERE {where} "
                                    "ORDER BY day DESC, COALESCE(published, picked) DESC, id DESC", args).fetchall()
        return [dict(zip(self.COLS, r)) for r in rows]

    def live(self, limit: int = 500) -> list[dict]:
        return self._rows("status='live'")[:limit]

    def get(self, rid: int) -> dict | None:
        r = self._rows("id=?", (rid,))
        return r[0] if r else None

    def add(self, address: str, name: str | None, day: str, now: float) -> int:
        with self._lock, self._db:
            return self._db.execute("INSERT INTO public_report (address, name, day, status, picked) VALUES (?,?,?,'draft',?)",
                                    (address, name, day, int(now))).lastrowid

    def publish(self, rid: int, name: str | None, data: dict, now: float) -> None:
        blob = zlib.compress(json.dumps(data, separators=(",", ":")).encode(), 6)
        with self._lock, self._db:
            self._db.execute("UPDATE public_report SET status='live', name=?, published=?, data=? WHERE id=?",
                             (name, int(now), blob, rid))
