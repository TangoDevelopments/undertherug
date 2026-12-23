"""Local cache of fetched data (SQLite, stdlib), shared by every lookup.

What it stores:
  tx         every normalized transaction fetched, by signature
  wallet     a wallet's fetched history: which txs, whether complete, why fetching stopped, when, busy flag
  scan       a busy target's scan results (recent / year / deep): kept txs, when it ran, window it covered
  result     finished link reports, so a repeat lookup within `result_max_age_hours` is instant
A later lookup reuses a history fetched within `cache_max_age_hours` as is (no API calls); an older one is
topped up: pages from the newest tx until one already cached, so only new activity is fetched. A wallet
that stopped at the degree cap is a hub and is reused for `hub_max_age_days` without a top-up.
The cache holds only public on-chain data already fetched from the APIs; it stays on this machine.
"""
from __future__ import annotations

import json
import sqlite3
import zlib
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .models import History, NativeTransfer, TokenTransfer, Tx

SCHEMA = """
CREATE TABLE IF NOT EXISTS tx (sig TEXT PRIMARY KEY, ts INTEGER NOT NULL, slot INTEGER NOT NULL, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS price (symbol TEXT PRIMARY KEY, usd REAL NOT NULL, fetched_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS identity (address TEXT PRIMARY KEY, data TEXT NOT NULL, fetched_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS result (address TEXT NOT NULL, config TEXT NOT NULL, created_at INTEGER NOT NULL,
    report BLOB NOT NULL, PRIMARY KEY (address, config));
CREATE TABLE IF NOT EXISTS wallet (
    address TEXT PRIMARY KEY, complete INTEGER NOT NULL, stop_reason TEXT NOT NULL,
    fetched_at INTEGER NOT NULL, busy TEXT);
CREATE TABLE IF NOT EXISTS wallet_tx (address TEXT NOT NULL, sig TEXT NOT NULL, PRIMARY KEY (address, sig));
CREATE TABLE IF NOT EXISTS scan (
    address TEXT NOT NULL, kind TEXT NOT NULL, ran_at INTEGER NOT NULL, covered_from INTEGER NOT NULL,
    PRIMARY KEY (address, kind));
CREATE TABLE IF NOT EXISTS scan_tx (address TEXT NOT NULL, kind TEXT NOT NULL, sig TEXT NOT NULL,
    PRIMARY KEY (address, kind, sig));
"""


def tx_to_json(t: Tx) -> str:
    return json.dumps({
        "s": t.signature, "sl": t.slot, "ts": t.ts, "fp": t.fee_payer, "ty": t.type, "so": t.source,
        "f": t.failed, "p": sorted(t.programs), "ta": sorted(t.token_accounts),
        "n": [[n.src, n.dst, n.lamports] for n in t.native],
        "k": [[k.src, k.dst, k.mint, k.amount, k.src_token_account, k.dst_token_account] for k in t.tokens],
    }, separators=(",", ":"))


def _pack(t: Tx) -> bytes:
    return zlib.compress(tx_to_json(t).encode(), 6)


def _unpack(b) -> Tx:
    return tx_from_json(zlib.decompress(b).decode() if isinstance(b, (bytes, memoryview)) else b)


def tx_from_json(s: str) -> Tx:
    d = json.loads(s)
    return Tx(signature=d["s"], slot=d["sl"], ts=d["ts"], fee_payer=d["fp"], type=d["ty"], source=d["so"],
              failed=d["f"], programs=frozenset(d["p"]), token_accounts=frozenset(d["ta"]),
              native=tuple(NativeTransfer(*n) for n in d["n"]), tokens=tuple(TokenTransfer(*k) for k in d["k"]))


@dataclass
class WalletMeta:
    complete: bool
    stop_reason: str
    fetched_at: int
    busy: str | None


@dataclass
class ScanMeta:
    ran_at: int
    covered_from: int


class Cache:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.executescript(SCHEMA)
        self._lock = threading.Lock()  # lookups write from several fetch threads

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # --- wallets

    def meta(self, address: str) -> WalletMeta | None:
        with self._lock:
            r = self._db.execute("SELECT complete, stop_reason, fetched_at, busy FROM wallet WHERE address=?",
                                 (address,)).fetchone()
        return WalletMeta(bool(r[0]), r[1], r[2], r[3]) if r else None

    def history(self, address: str) -> History | None:
        m = self.meta(address)
        if m is None:
            return None
        with self._lock:
            rows = self._db.execute(
                "SELECT t.data FROM wallet_tx w JOIN tx t ON t.sig = w.sig WHERE w.address=? "
                "ORDER BY t.ts DESC, t.slot DESC, t.sig DESC", (address,)).fetchall()
        return History(address, [_unpack(r[0]) for r in rows], complete=m.complete, stop_reason=m.stop_reason)

    def save_history(self, h: History, *, fetched_at: int | None = None, busy: str | None = None) -> None:
        now = int(time.time()) if fetched_at is None else fetched_at
        with self._lock, self._db:
            self._put_txs(h.txs)
            self._db.execute("DELETE FROM wallet_tx WHERE address=?", (h.address,))
            self._db.executemany("INSERT OR IGNORE INTO wallet_tx (address, sig) VALUES (?, ?)",
                                 [(h.address, t.signature) for t in h.txs])
            self._db.execute(
                "INSERT INTO wallet (address, complete, stop_reason, fetched_at, busy) VALUES (?,?,?,?,?) "
                "ON CONFLICT(address) DO UPDATE SET complete=excluded.complete, stop_reason=excluded.stop_reason, "
                "fetched_at=excluded.fetched_at, busy=COALESCE(excluded.busy, wallet.busy)",
                (h.address, int(h.complete), h.stop_reason, now, busy))

    # --- scans of busy targets

    def scan_meta(self, address: str, kind: str) -> ScanMeta | None:
        with self._lock:
            r = self._db.execute("SELECT ran_at, covered_from FROM scan WHERE address=? AND kind=?",
                                 (address, kind)).fetchone()
        return ScanMeta(r[0], r[1]) if r else None

    def scan_txs(self, address: str, kind: str, since_ts: int) -> list[Tx]:
        with self._lock:
            rows = self._db.execute(
                "SELECT t.data FROM scan_tx s JOIN tx t ON t.sig = s.sig WHERE s.address=? AND s.kind=? AND t.ts>=? "
                "ORDER BY t.ts DESC", (address, kind, since_ts)).fetchall()
        return [_unpack(r[0]) for r in rows]

    def save_scan(self, address: str, kind: str, txs: list[Tx], *, ran_at: int, covered_from: int) -> None:
        with self._lock, self._db:
            self._put_txs(txs)
            self._db.executemany("INSERT OR IGNORE INTO scan_tx (address, kind, sig) VALUES (?, ?, ?)",
                                 [(address, kind, t.signature) for t in txs])
            self._db.execute(
                "INSERT INTO scan (address, kind, ran_at, covered_from) VALUES (?,?,?,?) "
                "ON CONFLICT(address, kind) DO UPDATE SET ran_at=excluded.ran_at, "
                "covered_from=MIN(scan.covered_from, excluded.covered_from)", (address, kind, ran_at, covered_from))

    # --- internals / info

    def _put_txs(self, txs: list[Tx]) -> None:
        self._db.executemany("INSERT OR IGNORE INTO tx (sig, ts, slot, data) VALUES (?, ?, ?, ?)",
                             [(t.signature, t.ts, t.slot, _pack(t)) for t in txs])

    # --- prices

    def price(self, symbol: str) -> tuple[float, float] | None:
        with self._lock:
            r = self._db.execute("SELECT usd, fetched_at FROM price WHERE symbol=?", (symbol,)).fetchone()
        return (r[0], r[1]) if r else None

    def save_price(self, symbol: str, usd: float, fetched_at: float) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO price (symbol, usd, fetched_at) VALUES (?,?,?)",
                             (symbol, usd, fetched_at))

    # --- wallet identities (Helius; see identity.py)

    def identity(self, address: str, *, max_age_s: float, now: int) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT data, fetched_at FROM identity WHERE address=?", (address,)).fetchone()
        return json.loads(r[0]) if r and now - r[1] <= max_age_s else None

    def save_identity(self, address: str, ident: dict, *, now: int) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO identity (address, data, fetched_at) VALUES (?,?,?)",
                             (address, json.dumps(ident, separators=(",", ":")), now))

    # --- finished results

    def result(self, address: str, config_key: str, *, max_age_s: float, now: int) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT created_at, report FROM result WHERE address=? AND config=?",
                                 (address, config_key)).fetchone()
        if r is None or now - r[0] > max_age_s:
            return None
        rep = json.loads(zlib.decompress(r[1]).decode())
        rep["cached_result"] = {"created_at": r[0], "age_hours": round((now - r[0]) / 3600, 2)}
        return rep

    def result_time(self, address: str, config_key: str) -> int | None:
        """When the saved result was made (no decompressing): a cheap version stamp for memoized summaries."""
        with self._lock:
            r = self._db.execute("SELECT created_at FROM result WHERE address=? AND config=?",
                                 (address, config_key)).fetchone()
        return r[0] if r else None

    def result_addresses(self, config_key: str) -> list[str]:
        """Every wallet with a saved result for these settings (share-card backfill)."""
        with self._lock:
            return [a for (a,) in self._db.execute("SELECT address FROM result WHERE config=? ORDER BY created_at DESC",
                                                   (config_key,))]

    def save_result(self, address: str, config_key: str, report: dict, *, now: int) -> None:
        blob = zlib.compress(json.dumps(report, separators=(",", ":")).encode(), 6)
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO result (address, config, created_at, report) VALUES (?,?,?,?)",
                             (address, config_key, now, blob))

    def stats(self) -> dict:
        with self._lock:
            q = lambda sql: self._db.execute(sql).fetchone()[0]
            # tx rows are only ever added (INSERT OR IGNORE, never deleted), so the largest rowid IS the row count,
            # read from one b-tree page. COUNT(*) walked the whole table: 4M rows / 5 GB took 58 s cold on the
            # server, under this lock, on the landing page (every 10 min) and at the end of every lookup.
            return {"txs": q("SELECT COALESCE(MAX(rowid), 0) FROM tx"), "wallets": q("SELECT COUNT(*) FROM wallet"),
                    "hubs": q("SELECT COUNT(*) FROM wallet WHERE stop_reason='degree_cap'"),
                    "scans": q("SELECT COUNT(*) FROM scan"), "results": q("SELECT COUNT(*) FROM result")}
