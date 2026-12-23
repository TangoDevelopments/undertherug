"""Offline source backed by a JSON file of raw Helius-format transactions.

File format: {"labels": {address: name}, "transactions": [<helius tx>, ...]}
Each tx is indexed under every wallet it touches, so one global list gives consistent per-wallet histories.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from ..models import Tx
from .helius_normalize import normalize_helius_tx


class FixtureSource:
    name = "fixture"
    transfer_scan = 300  # txs scanned per get_transfers call (Helius scans a window per call too)

    def __init__(self, raw_txs: list[dict], labels: dict[str, str] | None = None, *, txs: list[Tx] | None = None,
                 identities: dict[str, dict] | None = None):
        self.labels = labels or {}
        self.known = identities or {}  # address -> Helius-style identity (see identities())
        self.calls = 0
        self._lock = threading.Lock()
        self._by_addr: dict[str, list[Tx]] = {}
        self._by_sig: dict[str, Tx] = {}
        txs = sorted(txs if txs is not None else (normalize_helius_tx(r) for r in raw_txs),
                     key=lambda t: (t.ts, t.slot, t.signature), reverse=True)
        self.latest_ts = txs[0].ts if txs else 0
        for tx in txs:
            self._by_sig[tx.signature] = tx
            for addr in _touched(tx):
                self._by_addr.setdefault(addr, []).append(tx)

    @classmethod
    def from_file(cls, path: str | Path) -> "FixtureSource":
        data = json.loads(Path(path).read_text())
        return cls(data["transactions"], data.get("labels"), identities=data.get("identities"))

    def identities(self, addresses: list[str]) -> dict[str, dict]:
        """Like HeliusSource.identities: one call, the planted identities among `addresses`."""
        with self._lock:
            self.calls += 1
        return {a: {"address": a, **self.known[a]} for a in addresses if a in self.known}

    def get_transactions(self, address: str, *, before: str | None = None, limit: int = 100) -> list[Tx]:
        with self._lock:
            self.calls += 1
        txs = self._by_addr.get(address, [])
        start = 0
        if before is not None:
            idx = next((i for i, t in enumerate(txs) if t.signature == before), None)
            start = len(txs) if idx is None else idx + 1
        return txs[start : start + limit]

    def get_transfers(self, address: str, *, before: str | None = None, limit: int = 100) -> tuple[list[Tx], str | None]:
        """Mimics Helius `type=TRANSFER`: each call scans up to `scan` txs and returns the transfers
        among them (so pages can be short or empty while history continues)."""
        with self._lock:
            self.calls += 1
        txs = self._by_addr.get(address, [])
        start = 0
        if before is not None:
            idx = next((i for i, t in enumerate(txs) if t.signature == before), None)
            start = len(txs) if idx is None else idx + 1
        out, i = [], start
        while i < len(txs) and i < start + self.transfer_scan and len(out) < limit:
            if txs[i].type == "TRANSFER":
                out.append(txs[i])
            i += 1
        cursor = txs[i - 1].signature if i < len(txs) and i > start else None
        return out, cursor


    def get_by_signatures(self, signatures: list[str]) -> list[Tx]:
        if len(signatures) > 100:
            raise ValueError("at most 100 signatures per call")
        with self._lock:
            self.calls += 1
        return [self._by_sig[s] for s in signatures if s in self._by_sig]

    def big_transfers(self, address: str, *, since_ts: int, mins: dict[str, float]) -> tuple[list[dict], int, bool]:
        """Fixture stand-in for Solscan account/transfer with amount filters: every leg touching `address`
        whose asset meets its minimum, swap legs INCLUDED (Solscan can't tell them apart either).
        Returns (rows, calls); one simulated call per 100 rows per asset."""
        rows, calls = [], 0
        for asset, lo in mins.items():
            n = 0
            for tx in self._by_addr.get(address, []):
                if tx.ts < since_ts:
                    continue
                legs = ([(t.src, t.dst, t.lamports / 1e9) for t in tx.native] if asset == "SOL" else
                        [(t.src, t.dst, t.amount) for t in tx.tokens if t.mint == asset])
                for a, b, amt in legs:
                    if address in (a, b) and a != b and amt >= lo:
                        rows.append({"trans_id": tx.signature, "block_time": tx.ts, "from_address": a, "to_address": b,
                                     "flow": "out" if a == address else "in"})
                        n += 1
            calls += n // 100 + 1
        return rows, calls, False


    def all_transfers(self, address: str, *, since_ts: int, max_calls: int) -> tuple[list[dict], int, bool]:
        """Fixture stand-in for Solscan account/transfer with no token filter: every non-zero leg touching
        `address` (trade legs and spam included), with token and raw amount like Solscan rows."""
        rows = []
        for tx in self._by_addr.get(address, []):
            if tx.ts < since_ts:
                continue
            legs = [(t.src, t.dst, "So11111111111111111111111111111111111111111", t.lamports, 9) for t in tx.native] + \
                   [(t.src, t.dst, t.mint, int(round(t.amount * 10**6)), 6) for t in tx.tokens]
            for a, b, tok, raw, dec in legs:
                if address in (a, b) and a != b and raw > 0:
                    rows.append({"trans_id": tx.signature, "block_time": tx.ts, "from_address": a, "to_address": b,
                                 "flow": "out" if a == address else "in", "token_address": tok,
                                 "amount": raw, "token_decimals": dec})
        calls = len(rows) // 100 + 1
        return (rows, calls, False) if calls <= max_calls else (rows[: max_calls * 100], max_calls, True)


    def sol_balances(self, addresses: list[str]) -> dict[str, int]:
        """Fixture balances = net flow over the fixture (in - out, never below 0)."""
        out = {}
        for a in addresses:
            net = 0
            for tx in self._by_addr.get(a, []):
                if tx.failed:
                    continue
                for n in tx.native:
                    net += n.lamports if n.dst == a else -n.lamports if n.src == a else 0
            out[a] = max(net, 0)
        return out

    def token_balance(self, owner: str, mint: str) -> float:
        net = 0.0
        for tx in self._by_addr.get(owner, []):
            if tx.failed:
                continue
            for t in tx.tokens:
                if t.mint == mint:
                    net += t.amount if t.dst == owner else -t.amount if t.src == owner else 0
        return max(net, 0.0)


def _touched(tx: Tx) -> set[str]:
    out = {tx.fee_payer}
    for n in tx.native:
        out |= {n.src, n.dst}
    for t in tx.tokens:
        out |= {t.src, t.dst}
    out.discard("")
    return out
