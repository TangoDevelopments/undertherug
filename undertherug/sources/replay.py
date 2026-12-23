"""Offline replay of live lookups from the history cache (`.utr_cache.sqlite`): no API calls.

Every transaction any earlier lookup fetched is indexed under every wallet it touches, like `FixtureSource`,
and each page served counts as one call. Used to compare budgets and settings on real targets (Cooker,
West) without spending Helius credits. Pass the result as both `source` and `solscan`, and no cache.

Limits (check against the live report before trusting a comparison):
- a wallet's history ends where the cache ends, so a history that was cut short live can look complete here
  (funding freshness may read True where live said unknown);
- wallets never fetched live only show the txs other wallets' histories share with them;
- balances (activity labels) are net flows over cached txs, not real balances.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from ..cache import _unpack
from .fixture import FixtureSource


class ReplaySource(FixtureSource):
    name = "replay"

    @classmethod
    def from_cache(cls, path: str | Path) -> "ReplaySource":
        db = sqlite3.connect(f"file:{Path(path)}?mode=ro", uri=True)  # read only: never touches the cache
        try:
            txs = [_unpack(r[0]) for r in db.execute("SELECT data FROM tx")]
            try:  # wallet identities seen live (older caches have no such table)
                known = {r[0]: json.loads(r[1]) for r in db.execute("SELECT address, data FROM identity")}
            except sqlite3.OperationalError:
                known = {}
        finally:
            db.close()
        return cls([], txs=txs, identities=known)

    @property
    def solscan_calls(self) -> int:
        return 0
