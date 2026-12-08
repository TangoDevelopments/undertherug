"""SQLite persistence: wallets, evidence edges, cached lookups."""
from __future__ import annotations

import json
import sqlite3
import time
from importlib import resources
from pathlib import Path

from .funding import FundingGraph


def connect(path: str | Path = "undertherug.sqlite") -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(resources.files("undertherug").joinpath("schema.sql").read_text())
    return conn


def save_funding_graph(conn: sqlite3.Connection, g: FundingGraph) -> int:
    now = int(time.time())
    with conn:
        for n in g.nodes.values():
            conn.execute(
                """INSERT INTO wallets(address, first_seen, label, is_hub, hub_reason, updated_at)
                   VALUES (?,?,?,?,?,?)
                   ON CONFLICT(address) DO UPDATE SET
                     first_seen = CASE WHEN excluded.first_seen IS NULL THEN wallets.first_seen
                                       WHEN wallets.first_seen IS NULL THEN excluded.first_seen
                                       ELSE MIN(wallets.first_seen, excluded.first_seen) END,
                     label = COALESCE(excluded.label, wallets.label),
                     is_hub = MAX(wallets.is_hub, excluded.is_hub),
                     hub_reason = COALESCE(excluded.hub_reason, wallets.hub_reason),
                     updated_at = excluded.updated_at""",
                (n.address, n.first_seen_ts, n.label, int(n.is_hub), n.hub_reason, now),
            )
        for e in g.edges:
            meta = json.dumps({
                "child_fresh": e.child_fresh,
                "child_funding_rank": e.child_funding_rank,
                "minutes_to_first_trade": e.minutes_to_first_trade,
                "hub_side": e.hub_side,
            })
            for t in e.transfers:
                conn.execute(
                    """INSERT INTO edges(src, dst, type, amount, mint, ts, slot, signature, meta_json)
                       VALUES (?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(signature, src, dst, type, mint) DO UPDATE SET meta_json = excluded.meta_json""",
                    (e.src, e.dst, "funding", t.sol, "", t.ts, t.slot, t.signature, meta),
                )
        cur = conn.execute(
            "INSERT INTO lookups(address, kind, params_json, result_json, created_at) VALUES (?,?,?,?,?)",
            (g.target, "funding_tree", json.dumps(g.params, sort_keys=True), json.dumps(g.to_dict()), now),
        )
    return int(cur.lastrowid)


def cached_lookup(conn: sqlite3.Connection, address: str, *, max_age_s: int, kind: str = "funding_tree") -> dict | None:
    row = conn.execute(
        "SELECT result_json, created_at FROM lookups WHERE address=? AND kind=? ORDER BY created_at DESC, id DESC LIMIT 1",
        (address, kind),
    ).fetchone()
    if row and time.time() - row["created_at"] <= max_age_s:
        return json.loads(row["result_json"])
    return None


def save_link_report(conn: sqlite3.Connection, r) -> int:
    """Persist funding graph + direct-transfer and sweep edges (one row per transfer), and the report."""
    save_funding_graph(conn, r.funding)
    now = int(time.time())
    rows = []
    for d in r.direct_links:
        meta = json.dumps({"bidirectional": d.bidirectional, "repeated": d.repeated})
        for t in d.transfers:
            typ = "transfer" if t.asset == "SOL" else "token_transfer"
            rows.append((t.src, t.dst, typ, t.amount, "" if t.asset == "SOL" else t.asset, t.ts, t.slot, t.signature, meta))
    for s in r.shared_sweeps:
        meta = json.dumps({"forwards_to_hub": s.forwards_to_hub, "includes_target": s.includes_target,
                           "n_members": len(s.members)})
        for m in s.members:
            for t in m.transfers:
                rows.append((t.src, t.dst, "shared_sweep", t.amount, "" if t.asset == "SOL" else t.asset,
                             t.ts, t.slot, t.signature, meta))
    with conn:
        conn.executemany(
            """INSERT INTO edges(src, dst, type, amount, mint, ts, slot, signature, meta_json)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(signature, src, dst, type, mint) DO UPDATE SET meta_json = excluded.meta_json""",
            rows,
        )
        cur = conn.execute(
            "INSERT INTO lookups(address, kind, params_json, result_json, created_at) VALUES (?,?,?,?,?)",
            (r.target, "links", json.dumps(r.funding.params, sort_keys=True), json.dumps(r.to_dict()), now),
        )
    return int(cur.lastrowid)
