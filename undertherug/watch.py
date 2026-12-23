"""Saved clusters and alerts (beta app): watch a trader and their strong side wallets, alert when they load up.

- A **cluster** is a trader plus the wallets strongly linked on-chain to them, saved from a results page (members
  are taken from the scored report on the server, never from the browser). Testers may keep 5; admins any number.
- Trades arrive from one **Helius webhook** (enhanced transactions) watching the union of every cluster's wallets.
  Helius needs a 2xx within 1 second, so deliveries are queued and processed on a background thread; it may send an
  event twice, so signatures are de-duplicated. The watched-address list is synced to Helius at most once a minute
  (each edit costs 100 Helius credits; every delivered event costs 1).
- A **buy** is a token received by a watched wallet in its own swap, a **sell** a token it sent away
  (`cotrade.trade_legs`: SOL, wSOL and stablecoins are the money side). Sell alerts are opt-in per cluster.
  An **alert** fires when `min_wallets` (default 2) different wallets of one cluster buy (or sell) the
  same token within `window_min` (default 15) minutes. One alert per cluster and token per 6 hours; later buyers
  join it, and Telegram hears about each new wallet.
- Alerts are shown on /alerts and sent by a **Telegram bot** to users who linked it (one-time /start code).
- **Auto-add** (a per-cluster checkbox): when the trader sends >= 0.1 SOL to a brand-new wallet (its history is just
  that funding: one Helius lookup to check), the wallet joins the cluster at once and the user gets a notice.
  Known hubs / services, CabalSpy KOL wallets and existing members are skipped; at most 20 checks per cluster an hour.

Wording rule: alerts say "strongly linked on-chain", never "same person". Wallet identities are never named.
Stdlib only (sqlite3, urllib, threading).
"""
from __future__ import annotations

import hashlib
import json
import queue
import secrets
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .addresses import is_valid_address

DEFAULT_MIN_WALLETS = 2
DEFAULT_WINDOW_MIN = 15
MAX_CLUSTERS = 5           # default when no plan limit is passed (app passes the user's plan; admins: no limit)
MAX_MEMBERS = 500          # per cluster
MAX_KOLS = 10              # traders per cluster
EPISODE_S = 6 * 3600       # one alert per cluster + token per this long; later buyers join it
SYNC_EVERY_S = 60          # at most one Helius webhook edit per minute
AUTO_MIN_SOL = 0.1         # auto-add: smallest funding that counts (rent and dust are below this)
AUTO_CHECKS_PER_HOUR = 20  # auto-add: freshness lookups per cluster per hour (each is one Helius call)
FRESH_MAX_TXS = 3          # auto-add: a "new" wallet has at most this many transactions...
FRESH_MAX_AGE_S = 600      # ...none older than 10 minutes before the funding
KEEP_BUYS_S = 24 * 3600
MAX_MIN_MCAP = 1e9        # a cluster's minimum market cap (USD) goes up to this; 0 = off
DEFAULT_MIN_SOL = 0.1      # buys smaller than this (in SOL, stablecoins converted) don't count
# Token filter ("memecoins only", per cluster, on by default). Nothing on-chain says "memecoin", so:
# 1. launchpads give their tokens a vanity address ending; these were checked against 9,388 tokens traded in the
#    saved lookups (2026-12-01: pump 60%, bonk 4%, moon 3%, BAGS 3%, STNK; PLEX is Metaplex assets, not on the list)
LAUNCHPADS = {"pump": "pump.fun", "bonk": "bonk.fun", "BAGS": "Bags", "STNK": "Raydium LaunchLab", "moon": "moon"}
# 2. anything else counts when it's new or small (Solscan token details; unknown to Solscan = brand new = counts)
NEW_TOKEN_DAYS = 30
SMALL_MCAP_USD = 20_000_000
TOKEN_TTL_S = 6 * 3600     # token details are re-fetched after this (market cap moves)
LINK_CODE_TTL_S = 3600
ALERTS_PER_PAGE = 20
KEEP_ALERT_DAYS = 14          # alerts older than this are deleted...
KEEP_ALERTS_PER_CLUSTER = 200  # ...and each cluster keeps only its newest this many
# Overload guard (2026-12-10: ~1,000 then ~80 busy KOL wallets on this webhook = ~30 events/s, the e2-small's CPU went
# to the ingest and pages timed out). Module constants, never config fields (config fields feed the report cache key).
HOOK_QUEUE_MAX = 1000          # deliveries waiting for the ingest thread; past this /hooks/helius drops and counts
FLOOD_EVENTS_PER_HOUR = 300    # a watched wallet in more events than this in one UTC clock hour is muted...
#                                ...(taken off the webhook) for the rest of the UTC day. Normal: ~2,000 a day for all
#                                121 cluster wallets together (~1 an hour each); a busy KOL main wallet: ~1,400 an hour.
PRUNE_EVERY_S = 60             # old buys/trades/signatures are deleted at most this often (was: every delivery)
EXTRA_WATCH_EVERY_S = 30       # the runner board's extra wallet list is re-read at most this often by the ingest

SCHEMA = """
CREATE TABLE IF NOT EXISTS cluster (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, target TEXT NOT NULL, name TEXT,
  min_wallets INTEGER NOT NULL, window_min INTEGER NOT NULL, created INTEGER NOT NULL, auto_add INTEGER NOT NULL DEFAULT 0,
  min_sol REAL NOT NULL DEFAULT 0.1, meme_only INTEGER NOT NULL DEFAULT 1, sells INTEGER NOT NULL DEFAULT 0,
  sound INTEGER NOT NULL DEFAULT 1, min_mcap REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS member (cluster_id INTEGER NOT NULL, address TEXT NOT NULL, role TEXT NOT NULL,
  via TEXT, label TEXT, PRIMARY KEY (cluster_id, address));
CREATE INDEX IF NOT EXISTS member_addr ON member (address);
CREATE TABLE IF NOT EXISTS seen (sig TEXT PRIMARY KEY, ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS buy (sig TEXT NOT NULL, wallet TEXT NOT NULL, mint TEXT NOT NULL, sol REAL NOT NULL,
  ts INTEGER NOT NULL, PRIMARY KEY (sig, wallet, mint));
CREATE INDEX IF NOT EXISTS buy_mint ON buy (mint, ts);
CREATE TABLE IF NOT EXISTS trade (sig TEXT NOT NULL, wallet TEXT NOT NULL, mint TEXT NOT NULL, side TEXT NOT NULL,
  sol REAL NOT NULL, ts INTEGER NOT NULL, tokens REAL, PRIMARY KEY (sig, wallet, mint, side));
CREATE INDEX IF NOT EXISTS trade_mint ON trade (mint, side, ts);
CREATE TABLE IF NOT EXISTS alert (id INTEGER PRIMARY KEY, cluster_id INTEGER NOT NULL, mint TEXT NOT NULL,
  wallets TEXT NOT NULL, sigs TEXT NOT NULL, sol REAL NOT NULL, first_ts INTEGER NOT NULL, last_ts INTEGER NOT NULL,
  created INTEGER NOT NULL, kind TEXT NOT NULL DEFAULT 'buy', updated INTEGER, mcaps TEXT);
CREATE INDEX IF NOT EXISTS alert_cluster ON alert (cluster_id, mint, last_ts);
CREATE TABLE IF NOT EXISTS telegram (owner TEXT PRIMARY KEY, chat_id INTEGER NOT NULL, linked INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS link_code (code TEXT PRIMARY KEY, owner TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS excluded (cluster_id INTEGER NOT NULL, address TEXT NOT NULL, role TEXT NOT NULL, via TEXT,
  created INTEGER NOT NULL, PRIMARY KEY (cluster_id, address));
CREATE TABLE IF NOT EXISTS token (mint TEXT PRIMARY KEY, data TEXT NOT NULL, fetched INTEGER NOT NULL);
"""


class LimitError(ValueError):
    pass


def clean_cluster_name(name) -> str | None:
    """A user's cluster name: printable, trimmed, at most 40 characters (shown as text, never as markup)."""
    if not isinstance(name, str):
        return None
    import re
    name = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", "", name).strip()
    return name[:40] or None


def short(a: str) -> str:
    return a[:4] + "…" + a[-4:] if a and len(a) > 12 else a


class WatchStore:
    """Clusters, buys, alerts and Telegram links in one SQLite file (thread-safe)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock, self._db:
            self._db.executescript(SCHEMA)
            self._migrate()

    def _migrate(self) -> None:
        """Databases from earlier versions: add columns, drop the one-trader-per-cluster rule, label old members."""
        cols = lambda t: {r[1] for r in self._db.execute(f"PRAGMA table_info({t})")}
        for table, col, ddl in (("cluster", "auto_add", "INTEGER NOT NULL DEFAULT 0"),
                                ("alert", "kind", "TEXT NOT NULL DEFAULT 'buy'"),
                                ("member", "via", "TEXT"), ("member", "label", "TEXT"),
                                ("cluster", "min_sol", "REAL NOT NULL DEFAULT 0.1"),
                                ("cluster", "meme_only", "INTEGER NOT NULL DEFAULT 1"),
                                ("cluster", "sells", "INTEGER NOT NULL DEFAULT 0"),
                                ("cluster", "sound", "INTEGER NOT NULL DEFAULT 1"),
                                ("cluster", "min_mcap", "REAL NOT NULL DEFAULT 0"),   # USD; 0 = off
                                ("alert", "updated", "INTEGER"),
                                ("trade", "tokens", "REAL"),    # token amount (NULL on rows stored before it existed)
                                ("alert", "mcaps", "TEXT")):    # wallet -> {sol, mcap}: market cap each one traded at
            if col not in cols(table):
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
        sql = self._db.execute("SELECT sql FROM sqlite_master WHERE name='cluster'").fetchone()[0]
        if "UNIQUE" in sql:  # one cluster per (owner, trader) before multi-KOL clusters: rebuild without it
            self._db.executescript("""
                CREATE TABLE cluster_new (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, target TEXT NOT NULL, name TEXT,
                  min_wallets INTEGER NOT NULL, window_min INTEGER NOT NULL, created INTEGER NOT NULL,
                  auto_add INTEGER NOT NULL DEFAULT 0, min_sol REAL NOT NULL DEFAULT 0.1,
                  meme_only INTEGER NOT NULL DEFAULT 1, sells INTEGER NOT NULL DEFAULT 0,
                  sound INTEGER NOT NULL DEFAULT 1);
                INSERT INTO cluster_new (id, owner, target, name, min_wallets, window_min, created, auto_add)
                  SELECT id, owner, target, name, min_wallets, window_min, created, auto_add FROM cluster;
                DROP TABLE cluster;
                ALTER TABLE cluster_new RENAME TO cluster;""")
        # members saved before: they came from the cluster's one trader, whose name was the cluster's name
        self._db.execute("UPDATE member SET via=(SELECT target FROM cluster c WHERE c.id=member.cluster_id) WHERE via IS NULL")
        self._db.execute("UPDATE member SET label=(SELECT name FROM cluster c WHERE c.id=member.cluster_id) "
                         "WHERE role='target' AND label IS NULL")

    # --- clusters (one or more traders, each with the side wallets their report links strongly to them)

    def create_cluster(self, owner: str, *, admin: bool = False, limit: int | None = MAX_CLUSTERS,
                       now: int | None = None, auto_add: bool = False,
                       first: str, name: str | None = None, min_wallets: int = DEFAULT_MIN_WALLETS,
                       window_min: int = DEFAULT_WINDOW_MIN, min_sol: float = DEFAULT_MIN_SOL, meme_only: bool = True,
                       sells: bool = False, sound: bool = True, min_mcap: float = 0) -> int:
        """A new, empty cluster (add wallets with add_kol). `name` is the user's own; None = named after its KOLs."""
        now = int(now if now is not None else time.time())
        if not (1 <= int(min_wallets) <= 10 and 1 <= int(window_min) <= 240 and 0 <= float(min_sol) <= 1000):
            raise ValueError("min_wallets 1-10, window 1-240 minutes, minimum buy 0-1000 SOL")
        if not 0 <= float(min_mcap) <= MAX_MIN_MCAP:
            raise ValueError("minimum market cap $0-$1B")
        with self._lock, self._db:
            n = self._db.execute("SELECT COUNT(*) FROM cluster WHERE owner=?", (owner,)).fetchone()[0]
            if not admin and limit is not None and n >= limit:  # limit: the user's plan (plans.py)
                raise LimitError(f"Your plan watches up to {limit} clusters. Remove one first.")
            return self._db.execute(
                "INSERT INTO cluster (owner, target, name, min_wallets, window_min, created, auto_add, min_sol, meme_only, "
                "sells, sound, min_mcap) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (owner, first, clean_cluster_name(name), int(min_wallets), int(window_min), now, int(bool(auto_add)),
                 float(min_sol), int(bool(meme_only)), int(bool(sells)), int(bool(sound)), float(min_mcap))).lastrowid

    def rename(self, owner: str, cid: int, name: str | None) -> bool:
        """Set the cluster's own name (empty: named after its KOLs again)."""
        with self._lock, self._db:
            return self._db.execute("UPDATE cluster SET name=? WHERE id=? AND owner=?",
                                    (clean_cluster_name(name), cid, owner)).rowcount == 1

    def relabel(self, owner: str, address: str, label: str | None) -> int:
        """A tester renamed a wallet of theirs (not a listed KOL): its label in their own clusters follows."""
        with self._lock, self._db:
            return self._db.execute("UPDATE member SET label=? WHERE address=? AND role='target' AND cluster_id IN "
                                    "(SELECT id FROM cluster WHERE owner=?)", (label, address, owner)).rowcount

    def add_kol(self, cid: int, target: str, label: str | None, side: list[str]) -> int:
        """Put a trader and their strong side wallets in a cluster (refreshing them if already there; wallets
        auto-added since are kept). Returns the cluster's member count."""
        if not is_valid_address(target):
            raise ValueError("not a wallet address")
        with self._lock, self._db:
            kols = {r[0] for r in self._db.execute("SELECT address FROM member WHERE cluster_id=? AND role='target'", (cid,))}
            if target not in kols and len(kols) >= MAX_KOLS:
                raise LimitError(f"A cluster holds up to {MAX_KOLS} traders.")
            self._db.execute("DELETE FROM member WHERE cluster_id=? AND via=? AND role IN ('target', 'strong')", (cid, target))
            self._db.execute("DELETE FROM member WHERE cluster_id=? AND address=?", (cid, target))
            self._db.execute("INSERT INTO member (cluster_id, address, role, via, label) VALUES (?,?,?,?,?)",
                             (cid, target, "target", target, (label or "")[:60] or None))
            room = MAX_MEMBERS - self._db.execute("SELECT COUNT(*) FROM member WHERE cluster_id=?", (cid,)).fetchone()[0]
            out = {r[0] for r in self._db.execute("SELECT address FROM excluded WHERE cluster_id=?", (cid,))}
            rows = [(cid, a, "strong", target) for a in dict.fromkeys(side)
                    if is_valid_address(a) and a != target and a not in out][:max(room, 0)]
            self._db.executemany("INSERT OR IGNORE INTO member (cluster_id, address, role, via) VALUES (?,?,?,?)", rows)
            return self._db.execute("SELECT COUNT(*) FROM member WHERE cluster_id=?", (cid,)).fetchone()[0]

    def remove_kol(self, owner: str, cid: int, target: str) -> bool:
        """Take a trader and everything that came with them out of a cluster; an empty cluster is deleted."""
        if self.owned(owner, cid) is None:
            return False
        with self._lock, self._db:
            self._db.execute("DELETE FROM member WHERE cluster_id=? AND (via=? OR address=?)", (cid, target, target))
            self._db.execute("DELETE FROM excluded WHERE cluster_id=? AND via=?", (cid, target))
            left = self._db.execute("SELECT address FROM member WHERE cluster_id=? AND role='target' ORDER BY rowid",
                                    (cid,)).fetchone()
            if left is not None:
                self._db.execute("UPDATE cluster SET target=? WHERE id=?", (left[0], cid))
        if left is None:
            self.delete_cluster(owner, cid)
        return True

    def save_cluster(self, owner: str, target: str, name: str | None, members: list[tuple[str, str]], *,
                     admin: bool = False, limit: int | None = MAX_CLUSTERS, now: int | None = None, auto_add: bool | None = None,
                     into: int | None = None) -> int:
        """A trader + side wallets: into the given cluster, else the owner's cluster that already holds this trader,
        else a new one. Returns the cluster id."""
        if not is_valid_address(target):
            raise ValueError("not a wallet address")
        if into is not None:
            if self.owned(owner, into) is None:
                raise ValueError("no such cluster")
            cid = into
        else:
            c = self.cluster_of(owner, target)
            cid = c["id"] if c else self.create_cluster(owner, admin=admin, limit=limit, now=now, auto_add=bool(auto_add), first=target)
        self.add_kol(cid, target, name, [a for a, r in members if r != "target"])
        if auto_add is not None:
            with self._lock, self._db:
                self._db.execute("UPDATE cluster SET auto_add=? WHERE id=?", (int(bool(auto_add)), cid))
        return cid

    def owned(self, owner: str, cid: int) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM cluster WHERE id=? AND owner=?", (cid, owner)).fetchone()
        return dict(r) if r else None

    def delete_cluster(self, owner: str, cid: int) -> bool:
        with self._lock, self._db:
            row = self._db.execute("SELECT id FROM cluster WHERE id=? AND owner=?", (cid, owner)).fetchone()
            if row is None:
                return False
            self._db.execute("DELETE FROM member WHERE cluster_id=?", (cid,))
            self._db.execute("DELETE FROM excluded WHERE cluster_id=?", (cid,))
            self._db.execute("DELETE FROM alert WHERE cluster_id=?", (cid,))
            self._db.execute("DELETE FROM cluster WHERE id=?", (cid,))
        return True

    def delete_owner(self, owner: str) -> int:
        """Everything of one account: its clusters (with their wallets, rule-outs, alerts), Telegram link and link
        codes. Returns how many clusters went."""
        with self._lock:
            ids = [r[0] for r in self._db.execute("SELECT id FROM cluster WHERE owner=?", (owner,))]
        for cid in ids:
            self.delete_cluster(owner, cid)
        with self._lock, self._db:
            self._db.execute("DELETE FROM telegram WHERE owner=?", (owner,))
            self._db.execute("DELETE FROM link_code WHERE owner=?", (owner,))
        return len(ids)

    def set_rule(self, owner: str, cid: int, min_wallets: int, window_min: int, auto_add: bool | None = None,
                 min_sol: float | None = None, meme_only: bool | None = None, sells: bool | None = None,
                 sound: bool | None = None, min_mcap: float | None = None) -> bool:
        if not (1 <= int(min_wallets) <= 10 and 1 <= int(window_min) <= 240):
            raise ValueError("min_wallets 1-10, window 1-240 minutes")
        if min_sol is not None and not (0 <= float(min_sol) <= 1000):
            raise ValueError("minimum buy 0-1000 SOL")
        if min_mcap is not None and not (0 <= float(min_mcap) <= MAX_MIN_MCAP):
            raise ValueError("minimum market cap $0-$1B")
        with self._lock, self._db:
            cur = self._db.execute("UPDATE cluster SET min_wallets=?, window_min=? WHERE id=? AND owner=?",
                                   (int(min_wallets), int(window_min), cid, owner))
            if cur.rowcount == 1:
                for col, v in (("auto_add", None if auto_add is None else int(bool(auto_add))),
                               ("min_sol", None if min_sol is None else float(min_sol)),
                               ("meme_only", None if meme_only is None else int(bool(meme_only))),
                               ("sells", None if sells is None else int(bool(sells))),
                               ("sound", None if sound is None else int(bool(sound))),
                               ("min_mcap", None if min_mcap is None else float(min_mcap))):
                    if v is not None:
                        self._db.execute(f"UPDATE cluster SET {col}=? WHERE id=?", (v, cid))
        return cur.rowcount == 1

    # --- token details (Solscan), cached

    def token(self, mint: str, now: int) -> tuple[dict | None, bool]:
        """(details, fresh): cached token details and whether they're younger than TOKEN_TTL_S."""
        with self._lock:
            r = self._db.execute("SELECT data, fetched FROM token WHERE mint=?", (mint,)).fetchone()
        return (json.loads(r[0]), now - r[1] <= TOKEN_TTL_S) if r else (None, False)

    def save_token(self, mint: str, data: dict, now: int) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO token (mint, data, fetched) VALUES (?,?,?)",
                             (mint, json.dumps(data, separators=(",", ":")), now))

    def set_token_fields(self, mint: str, fields: dict) -> None:
        """Add fields (the total supply) to a token's cached details without changing when they were fetched, so
        the market cap / age refresh still happens on time. A token not cached yet is stored as stale."""
        with self._lock, self._db:
            r = self._db.execute("SELECT data, fetched FROM token WHERE mint=?", (mint,)).fetchone()
            data, fetched = (json.loads(r[0]), r[1]) if r else ({}, 0)
            self._db.execute("INSERT OR REPLACE INTO token (mint, data, fetched) VALUES (?,?,?)",
                             (mint, json.dumps({**data, **fields}, separators=(",", ":")), fetched))

    def add_member(self, cid: int, address: str, role: str = "auto", via: str | None = None) -> bool:
        """True if the wallet was new to the cluster."""
        with self._lock, self._db:
            n = self._db.execute("SELECT COUNT(*) FROM member WHERE cluster_id=?", (cid,)).fetchone()[0]
            if n >= MAX_MEMBERS or not is_valid_address(address):
                return False
            if self._db.execute("SELECT 1 FROM excluded WHERE cluster_id=? AND address=?", (cid, address)).fetchone():
                return False  # the owner ruled this wallet out
            return self._db.execute("INSERT OR IGNORE INTO member (cluster_id, address, role, via) VALUES (?,?,?,?)",
                                    (cid, address, role, via)).rowcount == 1

    def watched_targets(self) -> set[str]:
        """Every main wallet of any cluster (KOL or not): what the nightly refresh keeps fresh."""
        with self._lock:
            return {a for (a,) in self._db.execute("SELECT DISTINCT address FROM member WHERE role='target'")}

    def clusters_watching(self, target: str) -> list[dict]:
        """Every cluster that has this wallet as a main wallet (all owners)."""
        with self._lock:
            rows = self._db.execute("SELECT c.* FROM cluster c JOIN member m ON m.cluster_id=c.id "
                                    "WHERE m.address=? AND m.role='target'", (target,)).fetchall()
        return [self._named(dict(r)) for r in rows]

    def auto_sources(self) -> set[str]:
        """Main wallets of clusters with auto-add on (their SOL sends can add a new side wallet)."""
        with self._lock:
            return {a for (a,) in self._db.execute("SELECT DISTINCT m.address FROM member m JOIN cluster c ON "
                                                   "c.id=m.cluster_id WHERE m.role='target' AND c.auto_add=1")}

    def auto_clusters_of(self, target: str) -> list[dict]:
        """Clusters with auto-add on that hold this trader."""
        with self._lock:
            rows = self._db.execute("SELECT c.* FROM cluster c JOIN member m ON m.cluster_id=c.id "
                                    "WHERE m.address=? AND m.role='target' AND c.auto_add=1", (target,)).fetchall()
        return [self._named(dict(r)) for r in rows]

    def add_notice(self, cid: int, wallet: str, by: str, sol: float, sig: str, ts: int, now: int) -> dict:
        """A "new wallet funded" entry in the alerts list (kind 'new_wallet'; mint holds the new wallet)."""
        with self._lock, self._db:
            aid = self._db.execute(
                "INSERT INTO alert (cluster_id, mint, wallets, sigs, sol, first_ts, last_ts, created, kind) VALUES (?,?,?,?,?,?,?,?,?)",
                (cid, wallet, json.dumps([by]), json.dumps([sig]), round(sol, 4), ts, ts, now, "new_wallet")).lastrowid
            return self._alert(self._db.execute("SELECT * FROM alert WHERE id=?", (aid,)).fetchone())

    def kols(self, cid: int) -> list[dict]:
        """The cluster's traders, in the order they were added: [{address, label}]."""
        with self._lock:
            rows = self._db.execute("SELECT address, label FROM member WHERE cluster_id=? AND role='target' ORDER BY rowid",
                                    (cid,)).fetchall()
        return [{"address": r[0], "label": r[1]} for r in rows]

    def _named(self, c: dict) -> dict:
        """Add `kols` and a display `name`: the traders' names joined ("West + Cooker"), unless one was set."""
        c["kols"] = self.kols(c["id"])
        c["own_name"] = c.get("name")  # the user's own name, if they gave one
        names = [k["label"] or short(k["address"]) for k in c["kols"]]
        c["name"] = c.get("name") or (" + ".join(names[:3]) + (f" +{len(names) - 3}" if len(names) > 3 else "") if names
                                      else short(c["target"]))
        return c

    def clusters_for(self, owner: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT c.*, (SELECT COUNT(*) FROM member m WHERE m.cluster_id=c.id) AS n_members, "
                "(SELECT COUNT(*) FROM member m WHERE m.cluster_id=c.id AND m.role='auto') AS n_auto, "
                "(SELECT COUNT(*) FROM excluded x WHERE x.cluster_id=c.id) AS n_excluded "
                "FROM cluster c WHERE owner=? ORDER BY created DESC, id DESC", (owner,)).fetchall()
        return [self._named(dict(r)) for r in rows]

    def cluster_of(self, owner: str, target: str) -> dict | None:
        """The owner's cluster that holds this trader (the first, if several do)."""
        with self._lock:
            r = self._db.execute("SELECT c.* FROM cluster c JOIN member m ON m.cluster_id=c.id WHERE c.owner=? "
                                 "AND m.address=? AND m.role='target' ORDER BY c.id", (owner, target)).fetchone()
        return self._named(dict(r)) if r else None

    def count_for(self, owner: str) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM cluster WHERE owner=?", (owner,)).fetchone()[0]

    def member_rows(self, owner: str, cid: int) -> dict | None:
        """The cluster's wallets for its owner: {"members": [...], "excluded": [...]}, each with role and via."""
        if self.owned(owner, cid) is None:
            return None
        with self._lock:
            mem = [dict(r) for r in self._db.execute(
                "SELECT address, role, via, label FROM member WHERE cluster_id=? ORDER BY "
                "CASE role WHEN 'target' THEN 0 WHEN 'strong' THEN 1 ELSE 2 END, rowid", (cid,))]
            out = [dict(r) for r in self._db.execute(
                "SELECT address, role, via, created FROM excluded WHERE cluster_id=? ORDER BY created DESC", (cid,))]
        return {"members": mem, "excluded": out}

    def exclude(self, owner: str, cid: int, address: str, now: int) -> bool:
        """Rule a wallet out of a cluster: it stops counting toward alerts, and refreshing the KOL or auto-add won't
        bring it back. A KOL itself is taken out with remove_kol instead."""
        if self.owned(owner, cid) is None:
            return False
        with self._lock, self._db:
            r = self._db.execute("SELECT role, via FROM member WHERE cluster_id=? AND address=?", (cid, address)).fetchone()
            if r is None or r["role"] == "target":
                return False
            self._db.execute("DELETE FROM member WHERE cluster_id=? AND address=?", (cid, address))
            self._db.execute("INSERT OR REPLACE INTO excluded (cluster_id, address, role, via, created) VALUES (?,?,?,?,?)",
                             (cid, address, r["role"], r["via"], int(now)))
        return True

    def restore(self, owner: str, cid: int, address: str) -> bool:
        """Undo a rule-out: the wallet is back in the cluster as it was."""
        if self.owned(owner, cid) is None:
            return False
        with self._lock, self._db:
            r = self._db.execute("SELECT role, via FROM excluded WHERE cluster_id=? AND address=?", (cid, address)).fetchone()
            if r is None:
                return False
            if self._db.execute("SELECT COUNT(*) FROM member WHERE cluster_id=?", (cid,)).fetchone()[0] >= MAX_MEMBERS:
                raise LimitError(f"A cluster watches up to {MAX_MEMBERS} wallets.")
            self._db.execute("DELETE FROM excluded WHERE cluster_id=? AND address=?", (cid, address))
            self._db.execute("INSERT OR IGNORE INTO member (cluster_id, address, role, via) VALUES (?,?,?,?)",
                             (cid, address, r["role"], r["via"]))
        return True

    def excluded(self, cid: int) -> set[str]:
        with self._lock:
            return {r[0] for r in self._db.execute("SELECT address FROM excluded WHERE cluster_id=?", (cid,))}

    def members(self, cid: int) -> set[str]:
        with self._lock:
            return {r[0] for r in self._db.execute("SELECT address FROM member WHERE cluster_id=?", (cid,))}

    def watched(self) -> list[str]:
        with self._lock:
            return sorted(r[0] for r in self._db.execute("SELECT DISTINCT address FROM member"))

    def clusters_with(self, address: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT c.* FROM cluster c JOIN member m ON m.cluster_id=c.id WHERE m.address=?",
                                    (address,)).fetchall()
        return [self._named(dict(r)) for r in rows]

    # --- trades

    def first_sight(self, sig: str, ts: int) -> bool:
        """True the first time a signature is seen (Helius may deliver an event twice)."""
        with self._lock, self._db:
            return self._db.execute("INSERT OR IGNORE INTO seen (sig, ts) VALUES (?,?)", (sig, ts)).rowcount == 1

    def add_trade(self, sig: str, wallet: str, mint: str, side: str, sol: float, ts: int,
                  tokens: float | None = None) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO trade (sig, wallet, mint, side, sol, ts, tokens) VALUES (?,?,?,?,?,?,?)",
                             (sig, wallet, mint, side, sol, ts, tokens))

    def trades(self, mint: str, side: str, wallets: set[str], since: int) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM trade WHERE mint=? AND side=? AND ts>=? ORDER BY ts",
                                    (mint, side, since)).fetchall()
        return [dict(r) for r in rows if r["wallet"] in wallets]

    def add_buy(self, sig: str, wallet: str, mint: str, sol: float, ts: int) -> None:
        self.add_trade(sig, wallet, mint, "buy", sol, ts)

    def buys(self, mint: str, wallets: set[str], since: int) -> list[dict]:
        return self.trades(mint, "buy", wallets, since)

    def prune(self, now: int) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM buy WHERE ts<?", (now - KEEP_BUYS_S,))
            self._db.execute("DELETE FROM trade WHERE ts<?", (now - KEEP_BUYS_S,))
            self._db.execute("DELETE FROM seen WHERE ts<?", (now - KEEP_BUYS_S,))
            self._db.execute("DELETE FROM link_code WHERE created<?", (now - LINK_CODE_TTL_S,))
            if now - getattr(self, "_alerts_pruned", 0) >= 600:  # alert history: every 10 minutes is plenty
                self._alerts_pruned = now
                self._db.execute("DELETE FROM alert WHERE last_ts<?", (now - KEEP_ALERT_DAYS * 86400,))
                self._db.execute(
                    "DELETE FROM alert WHERE id IN (SELECT id FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY cluster_id "
                    "ORDER BY last_ts DESC, id DESC) AS rn FROM alert) WHERE rn > ?)", (KEEP_ALERTS_PER_CLUSTER,))

    # --- alerts

    def upsert_alert(self, cid: int, mint: str, rows: list[dict], now: int, kind: str = "buy",
                     mcaps: dict | None = None) -> tuple[dict, int]:
        """The cluster's alert for this token (new, or the open episode updated). Returns (alert, new wallets).
        `mcaps`: wallet -> {sol, mcap}, the market cap each wallet traded at (merged into what the alert has)."""
        wallets = list(dict.fromkeys(r["wallet"] for r in rows))
        sigs = list(dict.fromkeys(r["sig"] for r in rows))
        sol = round(sum(r["sol"] for r in rows), 4)
        first, last = min(r["ts"] for r in rows), max(r["ts"] for r in rows)
        with self._lock, self._db:
            cur = self._db.execute("SELECT * FROM alert WHERE cluster_id=? AND mint=? AND kind=? AND last_ts>=? ORDER BY id DESC",
                                   (cid, mint, kind, last - EPISODE_S)).fetchone()
            if cur is None:
                aid = self._db.execute(
                    "INSERT INTO alert (cluster_id, mint, wallets, sigs, sol, first_ts, last_ts, created, kind, updated) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (cid, mint, json.dumps(wallets), json.dumps(sigs), sol, first, last, now, kind, now)).lastrowid
                if mcaps:
                    self._db.execute("UPDATE alert SET mcaps=? WHERE id=?", (json.dumps(mcaps), aid))
                added = len(wallets)
            else:
                old_w, old_s = json.loads(cur["wallets"]), json.loads(cur["sigs"])
                merged_w = list(dict.fromkeys(old_w + wallets))
                merged_s = list(dict.fromkeys(old_s + sigs))
                added = len(merged_w) - len(old_w)
                aid = cur["id"]
                if added or len(merged_s) != len(old_s):
                    self._db.execute("UPDATE alert SET wallets=?, sigs=?, sol=?, last_ts=?, updated=? WHERE id=?",
                                     (json.dumps(merged_w), json.dumps(merged_s), max(sol, cur["sol"]),
                                      max(last, cur["last_ts"]), now, aid))
                if mcaps:
                    old_m = json.loads(cur["mcaps"]) if cur["mcaps"] else {}
                    self._db.execute("UPDATE alert SET mcaps=? WHERE id=?", (json.dumps({**old_m, **mcaps}), aid))
            a = self._db.execute("SELECT * FROM alert WHERE id=?", (aid,)).fetchone()
        return self._alert(a), added if cur is not None else -1

    def _alert(self, r) -> dict:
        d = dict(r)
        d["wallets"], d["sigs"] = json.loads(d["wallets"]), json.loads(d["sigs"])
        m = json.loads(d["mcaps"]) if d.get("mcaps") else {}
        d["mcaps"] = {w: round(v["mcap"]) for w, v in m.items() if w in d["wallets"]}  # what pages and Telegram show
        d["entry_mcap"] = entry_mcap(m)
        return d

    def first_alerts(self) -> dict[str, int]:
        """Owner -> when their first (still kept) alert fired: the funnel's "got an alert"."""
        with self._lock:
            return dict(self._db.execute("SELECT c.owner, MIN(a.created) FROM alert a JOIN cluster c ON c.id = a.cluster_id "
                                         "GROUP BY c.owner").fetchall())

    def owner_counts(self, since: int) -> dict:
        """Per owner, for /admin: saved clusters, alerts created since `since`, Telegram linked."""
        out: dict[str, dict] = {}
        with self._lock:
            for o, n in self._db.execute("SELECT owner, COUNT(*) FROM cluster GROUP BY owner"):
                out.setdefault(o, {})["clusters"] = n
            for o, n in self._db.execute("SELECT c.owner, COUNT(*) FROM alert a JOIN cluster c ON c.id = a.cluster_id "
                                         "WHERE a.created >= ? GROUP BY c.owner", (since,)):
                out.setdefault(o, {})["alerts_24h"] = n
            for (o,) in self._db.execute("SELECT owner FROM telegram"):
                out.setdefault(o, {})["telegram"] = True
        return out

    def count_alerts(self, owner: str) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM alert a JOIN cluster c ON c.id=a.cluster_id WHERE c.owner=?",
                                    (owner,)).fetchone()[0]

    def alerts_for(self, owner: str, limit: int = ALERTS_PER_PAGE, offset: int = 0) -> list[dict]:
        """One page of the owner's alerts, newest first."""
        with self._lock:
            rows = self._db.execute(
                "SELECT a.*, c.name AS cluster_name, c.target AS target FROM alert a JOIN cluster c ON c.id=a.cluster_id "
                "WHERE c.owner=? ORDER BY a.last_ts DESC, a.id DESC LIMIT ? OFFSET ?", (owner, limit, max(offset, 0))).fetchall()
        out, named = [], {}
        for r in rows:
            a = self._alert(r)
            if a["cluster_id"] not in named:
                named[a["cluster_id"]] = self._named({"id": a["cluster_id"], "name": a["cluster_name"], "target": a["target"]})
            c = named[a["cluster_id"]]
            tok = self.token(a["mint"], 0)[0] if a.get("kind", "buy") in ("buy", "sell") else None
            out.append(dict(a, cluster_name=c["name"], kols=c["kols"], token=token_view(a["mint"], tok)))
        return out

    def owners_of(self, cid: int) -> list[str]:
        with self._lock:
            return [r[0] for r in self._db.execute("SELECT owner FROM cluster WHERE id=?", (cid,))]

    # --- Telegram

    def new_link_code(self, owner: str, now: int) -> str:
        code = secrets.token_urlsafe(12).replace("-", "x").replace("_", "y")
        with self._lock, self._db:
            self._db.execute("DELETE FROM link_code WHERE owner=?", (owner,))
            self._db.execute("INSERT INTO link_code (code, owner, created) VALUES (?,?,?)", (code, owner, now))
        return code

    def claim_link(self, code: str, chat_id: int, now: int) -> str | None:
        with self._lock, self._db:
            r = self._db.execute("SELECT owner, created FROM link_code WHERE code=?", (code,)).fetchone()
            if r is None or now - r["created"] > LINK_CODE_TTL_S:
                return None
            self._db.execute("DELETE FROM link_code WHERE code=?", (code,))
            self._db.execute("INSERT OR REPLACE INTO telegram (owner, chat_id, linked) VALUES (?,?,?)",
                             (r["owner"], int(chat_id), now))
        return r["owner"]

    def link_chat(self, owner: str, chat_id: int, now: int) -> None:
        """Connect alerts for `owner` to a chat directly (a waitlist signup who started the bot, now a tester)."""
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO telegram (owner, chat_id, linked) VALUES (?,?,?)", (owner, int(chat_id), now))

    def owner_of_chat(self, chat_id: int) -> str | None:
        with self._lock:
            r = self._db.execute("SELECT owner FROM telegram WHERE chat_id=?", (int(chat_id),)).fetchone()
        return r[0] if r else None

    def chat_for(self, owner: str) -> int | None:
        with self._lock:
            r = self._db.execute("SELECT chat_id FROM telegram WHERE owner=?", (owner,)).fetchone()
        return r[0] if r else None

    def unlink(self, owner: str = None, chat_id: int | None = None) -> None:
        with self._lock, self._db:
            if owner is not None:
                self._db.execute("DELETE FROM telegram WHERE owner=?", (owner,))
            if chat_id is not None:
                self._db.execute("DELETE FROM telegram WHERE chat_id=?", (int(chat_id),))

    # --- meta

    def get_meta(self, k: str) -> str | None:
        with self._lock:
            r = self._db.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return r[0] if r else None

    def set_meta(self, k: str, v: str) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?,?)", (k, v))


# --- outside services (both injectable for tests)

class Broadcast:
    """Wakes the open Alerts pages the moment an alert is stored. publish(owners) after each alert; a page's stream
    calls wait(last_seq, timeout) and gets (new seq, owners whose alerts changed since). Nothing is queued per page:
    a woken page re-reads its own alerts, so a slow or reconnecting page can't miss one or fall behind."""

    def __init__(self, keep: int = 512):
        import collections
        self._cond = threading.Condition()
        self.seq = 0
        self._events = collections.deque(maxlen=keep)

    def publish(self, owners) -> None:
        with self._cond:
            self.seq += 1
            self._events.append((self.seq, frozenset(owners)))
            self._cond.notify_all()

    def wait(self, after: int, timeout: float) -> tuple[int, set]:
        with self._cond:
            if self.seq <= after:
                self._cond.wait(timeout)
            owners = set()
            for seq, who in self._events:
                if seq > after:
                    owners |= who
            if self._events and self._events[0][0] > after + 1:  # fell further behind than we remember: refresh all
                owners.add("*")
            return self.seq, owners


class HeliusWebhooks:
    """Helius webhook management (POST/PUT /v0/webhooks). The API key travels in the query string, so errors
    never echo the URL."""

    def __init__(self, api_key: str, base_url: str = "https://api.helius.xyz", timeout: float = 20):
        self.key, self.base, self.timeout = api_key, base_url.rstrip("/"), timeout

    def _call(self, method: str, path: str, body: dict | None = None):
        url = f"{self.base}/v0/webhooks{path}?{urllib.parse.urlencode({'api-key': self.key})}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "undertherug/0.1"})
        from . import meter
        meter.add("helius", "webhook_api")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            try:  # Helius says what it objected to ("At least one transaction type is required"): keep that
                why = json.loads(e.read() or b"{}").get("message")
                why = "; ".join(why) if isinstance(why, list) else str(why or "")
            except Exception:  # noqa: BLE001
                why = ""
            err = RuntimeError(f"Helius webhooks HTTP {e.code} on {method}" + (f": {why[:200]}" if why else ""))
            err.status = e.code
            raise err from None
        except urllib.error.URLError as e:
            raise RuntimeError(f"Helius webhooks network error: {e.reason}") from None

    def put(self, webhook_id: str | None, url: str, addresses: list[str], auth: str) -> str:
        """Create the webhook (no id yet) or replace its address list. Returns the webhook id."""
        # "ANY": every transaction type (pump.fun buys aren't always typed SWAP). Helius rejects an empty list with
        # "At least one transaction type is required" (found live 2026-12-01; its docs say empty = all).
        body = {"webhookURL": url, "webhookType": "enhanced", "transactionTypes": ["ANY"], "accountAddresses": addresses,
                "authHeader": auth}
        if webhook_id:
            try:
                self._call("PUT", f"/{urllib.parse.quote(webhook_id)}", body)
                return webhook_id
            except RuntimeError as e:
                if getattr(e, "status", None) != 404:
                    raise
                # deleted on Helius's side (dashboard): make a new one
        out = self._call("POST", "", body) or {}
        if not out.get("webhookID"):
            raise RuntimeError("Helius did not return a webhook id")
        return out["webhookID"]


class Telegram:
    """Telegram Bot API (getMe, getUpdates long-poll, sendMessage). The token is part of the URL: never logged."""

    def __init__(self, token: str, timeout: float = 35):
        self.token, self.timeout = token, timeout
        self.username: str | None = None

    def _call(self, method: str, params: dict, files: dict | None = None) -> dict:
        if files:  # multipart: {field: (filename, bytes, content type)} plus the params as form fields
            import secrets as _s
            b = "utr" + _s.token_hex(12)
            parts = []
            for k, v in params.items():
                v = json.dumps(v) if isinstance(v, (dict, list)) else str(v).lower() if isinstance(v, bool) else str(v)
                parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
            for k, (fn, data, ctype) in files.items():
                parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\n'
                             f'Content-Type: {ctype}\r\n\r\n'.encode() + data + b"\r\n")
            body, ctype = b"".join(parts) + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"
        else:
            body, ctype = json.dumps(params).encode(), "application/json"
        req = urllib.request.Request(f"https://api.telegram.org/bot{self.token}/{method}", data=body,
                                     headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = json.loads(r.read())
        except urllib.error.HTTPError as e:  # keep Telegram's reason ("Conflict: terminated by other getUpdates...")
            try:
                why = str(json.loads(e.read()).get("description") or "")[:160]
            except Exception:  # noqa: BLE001
                why = ""
            raise RuntimeError(f"Telegram HTTP {e.code} on {method}" + (f": {why}" if why else "")) from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise RuntimeError(f"Telegram network error on {method}: {getattr(e, 'reason', e)}") from None
        if not body.get("ok"):
            raise RuntimeError(f"Telegram {method}: {str(body.get('description'))[:120]}")
        return body["result"]

    def me(self) -> str:
        self.username = self._call("getMe", {})["username"]
        return self.username

    def drop_webhook(self) -> str | None:
        """getUpdates is refused while the bot has a webhook set (e.g. left by another tool): remove it. Returns the
        URL that was set, if any (pending updates are kept)."""
        url = (self._call("getWebhookInfo", {}) or {}).get("url") or None
        if url:
            self._call("deleteWebhook", {"drop_pending_updates": False})
        return url

    def updates(self, offset: int, kinds: tuple = ("message",)) -> list[dict]:
        return self._call("getUpdates", {"offset": offset, "timeout": 25, "allowed_updates": list(kinds)})

    @staticmethod
    def _keyboard(buttons) -> dict:
        """(text, url) buttons in one row; a target starting "cb:" is a callback button (its data after "cb:")."""
        return {"inline_keyboard": [[{"text": t, "callback_data": u[3:]} if u.startswith("cb:") else {"text": t, "url": u}
                                     for t, u in buttons]]}

    def send(self, chat_id: int, text: str, buttons: list[tuple[str, str]] = (), html: bool = False) -> None:
        p = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
        if html:
            p["parse_mode"] = "HTML"
        if buttons:
            p["reply_markup"] = self._keyboard(buttons)
        self._call("sendMessage", p)

    def send_photo(self, chat_id: int, png: bytes, caption: str = "", buttons: list[tuple[str, str]] = (),
                   html: bool = True, filename: str = "image.png") -> None:
        """A photo with an HTML caption (Telegram allows 1,024 characters)."""
        p = {"chat_id": chat_id, "caption": caption[:1024]}
        if html:
            p["parse_mode"] = "HTML"
        if buttons:
            p["reply_markup"] = self._keyboard(buttons)
        self._call("sendPhoto", p, files={"photo": (filename, png, "image/png")})

    def edit(self, chat_id: int, message_id: int, text: str, buttons: list[tuple[str, str]] = (), html: bool = True) -> None:
        p = {"chat_id": chat_id, "message_id": message_id, "text": text, "disable_web_page_preview": True,
             "reply_markup": self._keyboard(buttons)}
        if html:
            p["parse_mode"] = "HTML"
        self._call("editMessageText", p)

    def answer_callback(self, callback_id: str, text: str | None = None) -> None:
        self._call("answerCallbackQuery", {"callback_query_id": callback_id, **({"text": text[:190]} if text else {})})


# --- the watcher

STABLES = {"EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",
           "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB"}


def sol_spent(tx, wallet: str, sol_usd: float | None = None) -> float:
    """What a buy cost, in SOL: native SOL + wSOL the wallet sent out, plus stablecoins converted at `sol_usd`
    (a rough $150 when no price is available: good enough for a threshold and an "about" figure)."""
    from .models import WSOL_MINT, sol
    out = sum(n.lamports for n in tx.native if n.src == wallet and n.dst != wallet)
    w = sum(t.amount for t in tx.tokens if t.mint == WSOL_MINT and t.src == wallet and t.dst != wallet)
    usd = sum(t.amount for t in tx.tokens if t.mint in STABLES and t.src == wallet and t.dst != wallet)
    if usd > 0:
        w += usd / (sol_usd or 150.0)
    return round(sol(out) + w, 4)


def net_sol(raw: dict, wallet: str, sol_usd: float | None = None) -> float | None:
    """The wallet's net SOL change in this transaction, from Helius's per-account balance changes: native SOL + wSOL
    + stablecoins (converted), with the network fee added back when it paid it. Positive = SOL came in (a sell),
    negative = went out (a buy). None when the delivery has no balance data (then transfers are summed instead).
    Found live: pump.fun credits sell proceeds by adjusting balances directly (no transfer: sells showed 0 SOL),
    and a swap that wraps / unwraps SOL shows the same SOL twice, as a native and a wSOL transfer (2x amounts)."""
    from .models import WSOL_MINT
    ad = raw.get("accountData")
    if not isinstance(ad, list):
        return None
    lamports, wsol, usd, seen = 0, 0.0, 0.0, False
    for a in ad:
        if not isinstance(a, dict):
            continue
        if a.get("account") == wallet and isinstance(a.get("nativeBalanceChange"), (int, float)):
            lamports += a["nativeBalanceChange"]
            seen = True
        for tb in a.get("tokenBalanceChanges") or []:
            if not isinstance(tb, dict) or tb.get("userAccount") != wallet:
                continue
            try:
                amt = int((tb.get("rawTokenAmount") or {}).get("tokenAmount")) / 10 ** int((tb.get("rawTokenAmount") or {}).get("decimals"))
            except (TypeError, ValueError):
                continue
            if tb.get("mint") == WSOL_MINT:
                wsol += amt
            elif tb.get("mint") in STABLES:
                usd += amt
    if not seen and not wsol and not usd:
        return None
    if raw.get("feePayer") == wallet and isinstance(raw.get("fee"), (int, float)):
        lamports += raw["fee"]  # the network fee isn't part of the trade
    return lamports / 1e9 + wsol + usd / (sol_usd or 150.0)


def trade_size(raw: dict, tx, wallet: str, side: str, sol_usd: float | None = None) -> float:
    """SOL a buy cost or a sell brought in: the net balance change when Helius gives one, else summed transfers."""
    net = net_sol(raw, wallet, sol_usd)
    if net is not None:
        return round(max(-net if side == "buy" else net, 0.0), 4)
    return (sol_spent if side == "buy" else sol_received)(tx, wallet, sol_usd)


def sol_received(tx, wallet: str, sol_usd: float | None = None) -> float:
    """What a sell brought in, in SOL: native SOL + wSOL received, plus stablecoins converted like sol_spent."""
    from .models import WSOL_MINT, sol
    got = sum(n.lamports for n in tx.native if n.dst == wallet and n.src != wallet)
    w = sum(t.amount for t in tx.tokens if t.mint == WSOL_MINT and t.dst == wallet and t.src != wallet)
    usd = sum(t.amount for t in tx.tokens if t.mint in STABLES and t.dst == wallet and t.src != wallet)
    if usd > 0:
        w += usd / (sol_usd or 150.0)
    return round(sol(got) + w, 4)


def token_amount(raw: dict, tx, wallet: str, mint: str, side: str) -> float | None:
    """How many of `mint` the wallet received (buy) or sent (sell): its net token balance change from Helius when
    the delivery has one, else the transfers summed. None when nothing moved the right way."""
    net, seen = 0.0, False
    for a in raw.get("accountData") or []:
        for tb in (a.get("tokenBalanceChanges") or []) if isinstance(a, dict) else []:
            if not isinstance(tb, dict) or tb.get("userAccount") != wallet or tb.get("mint") != mint:
                continue
            try:
                ra = tb.get("rawTokenAmount") or {}
                net += int(ra.get("tokenAmount")) / 10 ** int(ra.get("decimals"))
                seen = True
            except (TypeError, ValueError):
                continue
    if seen:
        amt = net if side == "buy" else -net
    else:
        amt = sum(t.amount for t in tx.tokens if t.mint == mint and t.src != t.dst
                  and (t.dst == wallet if side == "buy" else t.src == wallet))
    return amt if amt > 0 else None


LAUNCHPAD_SUPPLY = 1e9  # pump.fun-style launchpads mint every token with a fixed 1 billion supply


def trade_mcap(sol: float, tokens: float | None, sol_usd: float | None, supply: float | None) -> float | None:
    """The market cap a trade happened at: its price (SOL per token, from the trade's own amounts) x SOL in USD x
    total supply. None when any piece is missing: never guessed."""
    if not (tokens and tokens > 0 and sol and sol > 0 and sol_usd and sol_usd > 0 and supply and supply > 0):
        return None
    return sol / tokens * sol_usd * supply


def entry_mcap(m: dict) -> float | None:
    """SOL-weighted average of the wallets' market caps (wallet -> {sol, mcap}), or None."""
    w = [(v["sol"], v["mcap"]) for v in (m or {}).values() if isinstance(v, dict) and v.get("mcap") and v.get("sol")]
    tot = sum(s for s, _ in w)
    return round(sum(s * x for s, x in w) / tot) if tot > 0 else None


def mcap_ok(minimum: float, entry: float | None, cached: float | None) -> bool:
    """A cluster's minimum market cap (0 = off). Judged on the market cap the wallets traded at (their own amounts:
    no API call), else the cached Solscan figure; when neither is known (a brand-new token, no SOL price) the alert
    goes through rather than being dropped."""
    if not minimum:
        return True
    m = entry if entry else cached if isinstance(cached, (int, float)) and cached > 0 else None
    return m is None or m >= minimum


def launchpad(mint: str) -> str | None:
    """The launchpad a token's vanity address points to (pump.fun, bonk.fun, ...), else None."""
    return LAUNCHPADS.get(mint[-4:])


def is_memecoin(mint: str, info: dict | None, now: int) -> bool:
    """The alert filter: a launchpad token, or a new (< 30 days) or small (< $20M) one. Unknown details count:
    a token Solscan hasn't indexed yet is most likely brand new."""
    if launchpad(mint):
        return True
    if not info:
        return True
    created, mcap = info.get("created_time"), info.get("market_cap")
    if created is None and mcap is None:
        return True
    return (created is not None and now - created <= NEW_TOKEN_DAYS * 86400) or (mcap is not None and mcap < SMALL_MCAP_USD)


def token_view(mint: str, info: dict | None) -> dict:
    """What alerts show about a token: symbol, name, launchpad, market cap, creation time (any may be missing)."""
    info = info or {}
    return {"symbol": info.get("symbol"), "name": info.get("name"), "launchpad": launchpad(mint),
            "market_cap": info.get("market_cap"), "created_time": info.get("created_time")}


def quick_pass(raw: dict, active, auto=()) -> tuple[set, bool]:
    """The cheap first look at a raw enhanced transaction, before `normalize_helius_tx` / `trade_legs`:
    (watched wallets it touches, could it matter). It can matter only when
    - a watched wallet sends away a token other than SOL / wSOL / stablecoins (a possible sell: only the wallet can
      sign that), or
    - a watched wallet receives such a token AND paid something in the same transaction: fee payer, SOL / wSOL /
      stablecoins sent, or a negative balance change (a possible buy; `trade_size` needs SOL spent anyway). Token
      airdrops and dust sent to a watched wallet by someone else stop here, or
    - a wallet with auto-add on sends >= AUTO_MIN_SOL (a possible new side wallet).
    Failed transactions never matter. Touched = fee payer, transfer ends, and every account / token-account owner in
    accountData (Helius delivers a transaction for any watched account in it): what the flood guard counts."""
    from .cotrade import VALUE_MINTS
    touched, buyers, paid = set(), set(), set()
    worth = False
    fp = raw.get("feePayer")
    if fp in active:
        touched.add(fp)
        paid.add(fp)
    for t in raw.get("tokenTransfers") or ():
        s, d = t.get("fromUserAccount"), t.get("toUserAccount")
        sin, din = s in active, d in active
        if not (sin or din):
            continue
        if sin:
            touched.add(s)
        if din:
            touched.add(d)
        if s == d:
            continue
        if t.get("mint") in VALUE_MINTS:
            if sin:
                paid.add(s)
        elif sin:
            worth = True       # a token sent away by a watched wallet: maybe a sell
        else:
            buyers.add(d)      # a token received: a buy only if the wallet paid (checked below)
    for n in raw.get("nativeTransfers") or ():
        s, d = n.get("fromUserAccount"), n.get("toUserAccount")
        if s in active:
            touched.add(s)
            if s != d:
                paid.add(s)
                if s in auto and (n.get("amount") or 0) >= AUTO_MIN_SOL * 1_000_000_000:
                    worth = True
        if d in active:
            touched.add(d)
    for ad in raw.get("accountData") or ():
        a = ad.get("account")
        if a in active:
            touched.add(a)
            if (ad.get("nativeBalanceChange") or 0) < 0:
                paid.add(a)
        for tbc in ad.get("tokenBalanceChanges") or ():
            u = tbc.get("userAccount")
            if u in active:
                touched.add(u)
                if tbc.get("mint") in VALUE_MINTS and str((tbc.get("rawTokenAmount") or {}).get("tokenAmount", "")).startswith("-"):
                    paid.add(u)
    if buyers & paid:
        worth = True
    if raw.get("transactionError"):
        worth = False
    return touched, worth


def utc_day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts))


class Watcher:
    """Turns webhook deliveries into buys and alerts; keeps the Helius webhook's address list in sync; runs the
    Telegram bot. All network work happens on background threads."""

    def __init__(self, store: WatchStore, hubs, *, webhooks: HeliusWebhooks | None = None, public_url: str | None = None,
                 hook_secret: str | None = None, telegram: Telegram | None = None, site_url: str = "https://undertherug.io",
                 clock=time.time, history=None, is_listed=None, token_info=None, sol_price=None, log=None,
                 asset_name=None, token_supply=None):
        self.store, self.hubs, self.webhooks, self.telegram = store, hubs, webhooks, telegram
        # auto-add: history(address) -> its newest transactions (one Helius call); is_listed(address) -> True for a
        # known KOL wallet (someone else's public wallet, never auto-added)
        self.history, self.is_listed = history, is_listed or (lambda a: False)
        # token_info(mint) -> Solscan token details or None; sol_price() -> USD per SOL (for stablecoin-paid buys)
        self.token_info, self.sol_price = token_info, sol_price
        self.asset_name = asset_name  # mint -> on-chain {symbol, name} (Helius DAS): the name, even for brand-new tokens
        self.token_supply = token_supply  # mint -> total supply (Helius getTokenSupply): once per token, cached
        self.log = log or (lambda msg: print(f"alerts: {msg}", file=sys.stderr, flush=True))
        # deliveries since the last hourly summary (also shown to admins on the Alerts page)
        self.stats = {"received": 0, "buys": 0, "sells": 0, "alerts": 0, "last_delivery": None, "since": int(clock())}
        self._checks: dict[int, list[float]] = {}
        self.events = Broadcast()  # live pages (app.py /api/alerts/stream)
        import collections
        # recent delays: helius = block time -> delivery here, wait = time in our queue, work = processing a delivery
        self.timing = {k: collections.deque(maxlen=500) for k in ("helius", "wait", "work")}
        self.tg_q: queue.Queue = queue.Queue()
        self._tg_async = False  # set by start(): Telegram sends then go through their own thread
        self.sync_details = False  # tests: fetch token details inline instead of on a thread
        self.retry_wait = 3.0
        self.public_url, self.hook_secret, self.site_url, self.clock = public_url, hook_secret, site_url.rstrip("/"), clock
        self.on_waitlist = None  # (waitlist ref, chat id) -> reply: set by the beta app (/start wl_<ref>)
        self.on_signup = None    # (link id, chat id, Telegram user) -> reply or (reply, buttons): the beta app (/start su_<id>)
        self.q: queue.Queue = queue.Queue(maxsize=HOOK_QUEUE_MAX)
        self.dirty = threading.Event()
        self.dirty.set()
        self.status = {"webhook": None, "telegram": None}
        self._stop = threading.Event()
        # the runner board (runners.py): extra_watch() -> wallets watched on the webhook besides the clusters' (every
        # KOL with a report + its strong side wallets); on_trade(wallet, mint, side, sol, ts, sig) sees every trade
        self.extra_watch = None
        self.on_trade = None
        self.on_touch = None
        # overload guard: wallets muted for flooding (rest of the UTC day; kept in meta so restarts keep them), event
        # counts per wallet this UTC hour, and today's totals (skipped by the quick pass, processed, dropped)
        self.on_flood = None   # (dict) -> None: the beta app tells the admin bot
        self._guard_lock = threading.Lock()
        self._muted, self._muted_day = self._load_mutes()
        self._hour, self._counts = -1, {}
        self.guard = {"day": utc_day(clock()), "skipped": 0, "kept": 0, "dropped": 0, "muted": 0}
        self._active_key, self._active_sets, self._extra, self._extra_at = None, (set(), set()), set(), -1e9
        self._pruned = 0
        self._drop_logged = 0.0

    def watched(self) -> list[str]:
        """Every wallet the webhook watches: the clusters' members plus the runner board's wallets, minus wallets
        muted today for flooding."""
        self._roll_day()
        addrs = set(self.store.watched())
        if self.extra_watch is not None:
            try:
                addrs |= set(self.extra_watch() or ())
            except Exception:  # noqa: BLE001 - the board's list must never stop the alerts
                pass
        with self._guard_lock:
            muted = set(self._muted)
        return sorted(addrs - muted)

    # --- overload guard

    def _load_mutes(self) -> tuple[dict, str]:
        try:
            m = json.loads(self.store.get_meta("flood_mutes") or "{}")
            return dict(m.get("wallets") or {}), str(m.get("day") or "")
        except (ValueError, AttributeError):
            return {}, ""

    def _save_mutes(self) -> None:
        self.store.set_meta("flood_mutes", json.dumps({"day": self._muted_day, "wallets": self._muted}))

    def _roll_day(self) -> None:
        """A new UTC day: muted wallets go back on the webhook (next sync), today's counts start over."""
        today = utc_day(self.clock())
        if self.guard["day"] != today:
            self.guard = {"day": today, "skipped": 0, "kept": 0, "dropped": 0, "muted": 0}
        if self._muted_day == today or not (self._muted or self._muted_day):
            self._muted_day = today
            return
        with self._guard_lock:
            back = list(self._muted)
            self._muted, self._muted_day = {}, today
            self._save_mutes()
        if back:
            self.log(f"flood guard: new UTC day, {len(back)} muted wallet(s) back on the webhook: "
                     + ", ".join(short(a) for a in back[:10]))
            self._active_key = None
            self.dirty.set()

    def _active(self) -> tuple[set, set]:
        """(watched wallets not muted, those with auto-add on) for the quick pass: cached until the watch database
        changes (sqlite total_changes) or a mute; the runner board's list is re-read every EXTRA_WATCH_EVERY_S."""
        self._roll_day()
        mono = time.monotonic()
        if self.extra_watch is not None and mono - self._extra_at >= EXTRA_WATCH_EVERY_S:
            self._extra_at = mono
            try:
                self._extra = set(self.extra_watch() or ())
            except Exception:  # noqa: BLE001
                self._extra = set()
            self._active_key = None
        key = self.store._db.total_changes
        if key != self._active_key:
            members = set(self.store.watched()) | self._extra
            with self._guard_lock:
                muted = set(self._muted)
            self._active_sets = (members - muted, self.store.auto_sources() - muted)
            self._active_key = self.store._db.total_changes
        return self._active_sets

    def _count(self, touched: set) -> set:
        """Count one delivered event for each watched wallet it touches; returns wallets muted just now."""
        hour = int(self.clock()) // 3600
        if hour != self._hour:
            self._hour, self._counts = hour, {}
        out = set()
        for a in touched:
            n = self._counts.get(a, 0) + 1
            self._counts[a] = n
            if n > FLOOD_EVENTS_PER_HOUR and a not in self._muted:
                self._mute(a, n)
                out.add(a)
        return out

    def _mute(self, wallet: str, n: int) -> None:
        now = int(self.clock())
        clusters = self.store.clusters_with(wallet)
        with self._guard_lock:
            self._muted[wallet] = {"at": now, "events": n, "clusters": len(clusters)}
            self._muted_day = utc_day(now)
            self._save_mutes()
        self.guard["muted"] += 1
        self._active_key = None
        self.dirty.set()   # the next sync takes it off the Helius webhook
        names = sorted({c.get("name") or short(c["target"]) for c in clusters})
        self.log(f"flood guard: {wallet} was in {n} webhook events this hour (limit {FLOOD_EVENTS_PER_HOUR}); "
                 f"off the webhook until 00:00 UTC; {len(clusters)} cluster(s){': ' + ', '.join(names[:5]) if names else ''}")
        if self.on_flood is not None:
            try:
                self.on_flood({"wallet": wallet, "events": n, "limit": FLOOD_EVENTS_PER_HOUR, "clusters": names})
            except Exception:  # noqa: BLE001 - a message must never stop the ingest
                pass

    def guard_status(self) -> dict:
        """For /admin and the Alerts page's admin line."""
        self._roll_day()
        with self._guard_lock:
            muted = sorted(self._muted.items(), key=lambda kv: kv[1].get("at", 0))
        return {"limit": FLOOD_EVENTS_PER_HOUR, "day": self.guard["day"], "skipped": self.guard["skipped"],
                "kept": self.guard["kept"], "dropped": self.guard["dropped"],
                "muted": [dict(v, wallet=a) for a, v in muted]}

    # --- lifecycle

    def start(self) -> "Watcher":
        threading.Thread(target=self._ingest_loop, daemon=True, name="watch-ingest").start()
        if self.webhooks and self.public_url and self.hook_secret:
            threading.Thread(target=self._sync_loop, daemon=True, name="watch-sync").start()
        if self.telegram:
            threading.Thread(target=self._bot_loop, daemon=True, name="watch-bot").start()
            threading.Thread(target=self._send_loop, daemon=True, name="watch-telegram").start()
            self._tg_async = True
        return self

    def stop(self) -> None:
        self._stop.set()

    def changed(self) -> None:
        """A cluster was saved, edited or removed: the watched-address list needs a sync."""
        self.dirty.set()

    # --- webhook deliveries

    def accept(self, payload) -> bool:
        """Called from the HTTP handler: queue and return at once (Helius wants an answer within 1 s). Takes the raw
        body (bytes: parsed on the ingest thread, so the handler does no CPU work) or a parsed list. When the queue is
        full the delivery is dropped and counted, never waited on."""
        if not isinstance(payload, (bytes, bytearray, list)):
            return False
        try:
            self.q.put_nowait((time.monotonic(), payload))
        except queue.Full:
            from . import meter
            n = payload.count(b'"signature"') if isinstance(payload, (bytes, bytearray)) else len(payload)
            meter.add("helius", "webhook_event", n)  # billed all the same
            self.guard["dropped"] += n
            self.stats["dropped"] = self.stats.get("dropped", 0) + n
            now = time.monotonic()
            if now - self._drop_logged >= 60:   # say it once a minute, not per delivery
                self._drop_logged = now
                self.log(f"webhook queue full ({HOOK_QUEUE_MAX} deliveries waiting): dropping deliveries "
                         f"({self.guard['dropped']} events dropped today)")
            return False
        return True

    def _ingest_loop(self) -> None:
        while not self._stop.is_set():
            try:
                item = self.q.get(timeout=1)
            except queue.Empty:
                continue
            got_at, payload = item if isinstance(item, tuple) else (time.monotonic(), item)
            try:
                started = time.monotonic()
                if isinstance(payload, (bytes, bytearray)):
                    payload = json.loads(payload or b"[]")
                    if not isinstance(payload, list):
                        continue
                from . import meter
                meter.add("helius", "webhook_event", len(payload))  # Helius bills each delivered event
                fired = self.process(payload)
                self.timing["wait"].append(started - got_at)          # sat in the queue
                self.timing["work"].append(time.monotonic() - started)  # processing this delivery
                self.stats["received"] += len(payload)
                self.stats["alerts"] += len(fired)
                self.stats["last_delivery"] = int(self.clock())
            except Exception as e:  # noqa: BLE001 - one bad delivery must not stop the watcher
                self.log(f"a delivery failed to process: {type(e).__name__}: {str(e)[:200]}")
            self._summary()

    def _summary(self) -> None:
        """Once an hour, a line in the server log: what arrived and what fired."""
        now = int(self.clock())
        if now - self.stats["since"] < 3600:
            return
        st = self.stats
        d = self.delays()
        lag = (f"; Helius delay median {d['helius']['median']}s (max {d['helius']['max']}s), processing median "
               f"{int(d['work']['median'] * 1000)} ms" if "helius" in d and "work" in d else "")
        guard = (f"; quick pass skipped {st.get('skipped', 0)}" + (f", {st['dropped']} dropped (queue full)" if st.get("dropped") else "")
                 + (f", {len(self._muted)} wallet(s) muted for flooding today" if self._muted else ""))
        self.log(f"last hour: {st['received']} transactions received{guard}, {st['buys']} buys and {st['sells']} sells by "
                 f"watched wallets, {st['alerts']} alerts, Telegram {st.get('tg_sent', 0)} sent / "
                 f"{st.get('tg_failed', 0)} failed{lag}")
        self.stats = {"received": 0, "buys": 0, "sells": 0, "alerts": 0, "last_delivery": st["last_delivery"], "since": now}

    def process(self, payload: list) -> list[dict]:
        """Enhanced transactions -> buys by watched wallets -> alerts (and Telegram messages). Returns the alerts that
        were created or grew."""
        from .cotrade import trade_legs
        from .models import History
        from .sources.helius_normalize import normalize_helius_tx
        watched, auto = self._active()
        fired = []
        for raw in payload:
            if not isinstance(raw, dict) or not isinstance(raw.get("signature"), str):
                continue
            try:   # the quick pass: most deliveries stop here (no normalizing, no database write)
                seen_by, worth = quick_pass(raw, watched, auto)
            except Exception:  # noqa: BLE001 - malformed transaction: skip it
                continue
            if seen_by:
                muted = self._count(seen_by)
                if muted:
                    watched, auto = watched - muted, auto - muted
                    seen_by -= muted
                    worth = worth and bool(seen_by)
                if self.on_touch is not None and seen_by:
                    try:
                        self.on_touch(seen_by)   # the runner board counts its own wallets' events (its ceilings)
                    except Exception:  # noqa: BLE001
                        pass
            if not worth:
                self.guard["skipped"] += 1
                self.stats["skipped"] = self.stats.get("skipped", 0) + 1
                continue
            self.guard["kept"] += 1
            try:
                tx = normalize_helius_tx(raw)
            except Exception:  # noqa: BLE001 - malformed transaction: skip it
                continue
            if tx.failed or not self.store.first_sight(tx.signature, tx.ts):
                continue
            self.timing["helius"].append(max(time.time() - tx.ts, 0))  # block time -> here: Helius's delay
            touched = ({n.src for n in tx.native} | {n.dst for n in tx.native} | {t.src for t in tx.tokens}
                       | {t.dst for t in tx.tokens} | {tx.fee_payer}) & watched
            for wallet in touched:
                legs = trade_legs(History(wallet, [tx], False, "webhook"), wallet, self.hubs)
                both = {l.mint for l in legs if l.side == "buy"} & {l.mint for l in legs if l.side == "sell"}
                for leg in legs:
                    if leg.mint in both:
                        continue  # received and passed straight on: a hop in a swap route, not a buy or a sell
                    size = trade_size(raw, tx, wallet, leg.side, self._sol_usd())
                    if size <= 0:
                        continue  # no SOL moved the right way for this side: not this kind of trade
                    self.store.add_trade(tx.signature, wallet, leg.mint, leg.side, size, tx.ts,
                                         token_amount(raw, tx, wallet, leg.mint, leg.side))
                    self.stats["buys" if leg.side == "buy" else "sells"] += 1
                    if self.on_trade is not None:
                        try:
                            self.on_trade(wallet, leg.mint, leg.side, size, tx.ts, tx.signature)
                        except Exception:  # noqa: BLE001 - the board must never stop an alert
                            pass
                    for c in self.store.clusters_with(wallet):
                        if leg.side == "sell" and not c.get("sells"):
                            continue  # sell alerts are opt-in per cluster
                        a = self._evaluate(c, leg.mint, tx.ts, leg.side)
                        if a:
                            fired.append(a)
            fired += self._auto_add(tx)
        now = int(self.clock())
        if now - self._pruned >= PRUNE_EVERY_S:  # four DELETEs and a commit: once a minute, not per delivery
            self._pruned = now
            self.store.prune(now)
        return fired

    # --- auto-add: new wallets the trader funds

    def _auto_add(self, tx) -> list[dict]:
        from .models import sol
        out = []
        for n in tx.native:
            if n.src == n.dst or sol(n.lamports) < AUTO_MIN_SOL or n.dst in tx.token_accounts:
                continue
            clusters = [c for c in self.store.auto_clusters_of(n.src)
                        if n.dst not in self.store.members(c["id"]) and n.dst not in self.store.excluded(c["id"])]
            if not clusters or self.hubs.is_hub(n.dst) or self.is_listed(n.dst) or not self._fresh(n.dst, tx, clusters):
                continue
            for c in clusters:
                if self.store.add_member(c["id"], n.dst, via=n.src):
                    a = self.store.add_notice(c["id"], n.dst, n.src, sol(n.lamports), tx.signature, tx.ts, int(self.clock()))
                    a = dict(a, cluster_name=c["name"], target=c["target"], kols=c["kols"])
                    self._notify(c, a)
                    out.append(a)
                    self.changed()  # the webhook must start watching the new wallet
        return out

    def _fresh(self, wallet: str, tx, clusters: list[dict]) -> bool:
        """A brand-new wallet: its whole history is this funding (and maybe a few txs right after). One Helius call,
        rate-limited per cluster so a trader spraying SOL around can't run up the bill."""
        if self.history is None:
            return False
        now = self.clock()
        for c in clusters:
            recent = [t for t in self._checks.get(c["id"], []) if now - t < 3600]
            if len(recent) >= AUTO_CHECKS_PER_HOUR:
                return False
            self._checks[c["id"]] = recent + [now]
        for attempt in range(2):  # Helius's history can lag the webhook by a moment: look once more
            try:
                txs = self.history(wallet)
            except Exception:  # noqa: BLE001 - can't tell: don't add
                return False
            if txs or attempt:
                break
            self._stop.wait(self.retry_wait)
        # nothing older than just before the funding, and only a handful of transactions
        return 0 < len(txs) <= FRESH_MAX_TXS and min(t.ts for t in txs) >= tx.ts - FRESH_MAX_AGE_S

    def _sol_usd(self) -> float | None:
        try:
            return float(self.sol_price()) if self.sol_price else None
        except Exception:  # noqa: BLE001 - no price: sol_spent falls back to a rough one
            return None

    def token(self, mint: str) -> dict | None:
        """Token details (Solscan), cached for TOKEN_TTL_S; launchpad tokens and failures fall back to the cache."""
        now = int(self.clock())
        info, fresh = self.store.token(mint, now)
        if fresh or self.token_info is None:
            return info
        try:
            got = self.token_info(mint)
        except Exception:  # noqa: BLE001 - keep the stale copy (or None: counts as brand new)
            return info
        if got is not None:
            got = {**(info or {}), **{k: v for k, v in got.items() if v is not None}}  # keep an on-chain name we had
            self.store.save_token(mint, got, now)
        return got or info

    def name_of(self, mint: str, info: dict | None) -> dict | None:
        """`info` with the token's symbol and name filled in from its on-chain metadata when missing (~0.2 s, cached).
        Solscan often has no name for a token minutes old; the chain always does."""
        if (info or {}).get("symbol") or self.asset_name is None:
            return info
        try:
            nm = self.asset_name(mint)
        except Exception:  # noqa: BLE001 - no name: the alert shows the address
            nm = None
        if not nm:
            return info
        merged = {**(info or {}), **{k: v for k, v in nm.items() if v}}
        now = int(self.clock())
        cached, _ = self.store.token(mint, now)
        # stored as stale when there's no Solscan data yet, so the market cap / age lookup still happens
        self.store.save_token(mint, {**(cached or {}), **merged}, now if info else now - TOKEN_TTL_S - 1)
        return merged

    def supply(self, mint: str, info: dict | None) -> float | None:
        """A token's total supply: 1 billion for launchpad tokens, else Solscan's figure, else one Helius
        getTokenSupply call (saved with the token's details, so once per token). None when unknown."""
        if launchpad(mint):
            return LAUNCHPAD_SUPPLY
        s = (info or {}).get("supply")
        if isinstance(s, (int, float)) and s > 0:
            return float(s)
        if self.token_supply is None:
            return None
        cached = self.store.token(mint, 0)[0] or {}
        if isinstance(cached.get("supply"), (int, float)) and cached["supply"] > 0:
            return float(cached["supply"])
        try:
            s = self.token_supply(mint)
        except Exception:  # noqa: BLE001 - no supply: the alert leaves the figure out
            return None
        if not isinstance(s, (int, float)) or not s > 0:
            return None
        self.store.set_token_fields(mint, {"supply": float(s)})
        return float(s)

    def mcaps(self, mint: str, rows: list[dict], info: dict | None) -> dict:
        """wallet -> {sol, mcap}: the market cap each wallet traded at (SOL-weighted over its trades in the window).
        Wallets without a token amount are left out; no SOL price or no supply leaves everyone out."""
        rows = [r for r in rows if r.get("tokens")]
        if not rows:
            return {}
        px, sup = self._sol_usd(), self.supply(mint, info)
        out: dict[str, dict] = {}
        for r in rows:
            m = trade_mcap(r["sol"], r["tokens"], px, sup)
            if m is None:
                continue
            o = out.setdefault(r["wallet"], {"sol": 0.0, "w": 0.0})
            o["sol"] += r["sol"]
            o["w"] += r["sol"] * m
        return {w: {"sol": round(o["sol"], 4), "mcap": round(o["w"] / o["sol"], 2)} for w, o in out.items() if o["sol"] > 0}

    def _details_later(self, mint: str) -> None:
        """Fetch a token's details off the alert path; when they land, open pages refresh to show them."""
        pending = self.__dict__.setdefault("_pending_details", set())
        if mint in pending:
            return
        pending.add(mint)

        def run():
            try:
                if self.token(mint):
                    self.events.publish({"*"})
            finally:
                pending.discard(mint)
        if self.sync_details:
            run()
        else:
            threading.Thread(target=run, daemon=True, name="token-details").start()

    def _evaluate(self, c: dict, mint: str, ts: int, side: str = "buy") -> dict | None:
        rows = [r for r in self.store.trades(mint, side, self.store.members(c["id"]), ts - c["window_min"] * 60)
                if r["sol"] >= c.get("min_sol", DEFAULT_MIN_SOL)]   # dust trades don't count
        if len({r["wallet"] for r in rows}) < c["min_wallets"]:
            return None
        # only now (an alert would fire) is the token looked at. A launchpad token passes on its address alone, so the
        # alert goes out at once with whatever details are cached, and the details are fetched right after (the
        # Solscan call is ~0.5 s: too slow to sit in front of a trading alert). Others need the lookup to pass.
        if launchpad(mint) or not c.get("meme_only", 1):
            info = self.store.token(mint, int(self.clock()))[0]
            if (info is None or info.get("market_cap") is None) and self.token_info is not None:
                self._details_later(mint)
        else:
            info = self.token(mint)
            if not is_memecoin(mint, info, int(self.clock())):
                return None
        info = self.name_of(mint, info)  # every alert carries the token's name
        mcaps = self.mcaps(mint, rows, info)
        if not mcap_ok(c.get("min_mcap") or 0, entry_mcap(mcaps), (info or {}).get("market_cap")):
            return None
        alert, added = self.store.upsert_alert(c["id"], mint, rows, int(self.clock()), kind=side, mcaps=mcaps)
        if added == 0:
            return None
        alert = dict(alert, cluster_name=c["name"], target=c["target"], kols=c["kols"], new=added < 0,
                     token=token_view(mint, info))
        self._notify(c, alert)
        return alert

    def message(self, c: dict, a: dict) -> tuple[str, list[tuple[str, str]]]:
        """Telegram text (HTML) and its buttons. Laid out to scan on a phone: what happened and in which cluster on
        top, then the token, the size, the token facts, the wallets (KOLs by name, in bold), and the contract
        address as tap-to-copy code. Every outside string (token, cluster and KOL names) is escaped."""
        from html import escape as esc
        who = esc(c["name"] or short(c["target"]))
        names = {k["address"]: k["label"] or short(k["address"]) for k in c.get("kols") or []}  # traders by name
        wallet = lambda w: f"<b>{esc(names[w])}</b>" if w in names else esc(short(w))
        foot = f"<i>Wallets strongly linked on-chain to {who} · not financial advice</i>"
        if a.get("kind") == "new_wallet":
            by = wallet(a["wallets"][0])
            return (f"🆕 <b>NEW WALLET</b> · <b>{who}</b>\n\n"
                    f"💸 {by} funded a new wallet with {_sol(a['sol'])} SOL\n"
                    f"👛 <code>{a['mint']}</code>\n"
                    f"➕ Added to the cluster: its trades now count toward alerts.\n\n{foot}",
                    [("Solscan", f"https://solscan.io/account/{a['mint']}"), ("Alerts", f"{self.site_url}/alerts")])
        sell = a.get("kind") == "sell"
        n = len(a["wallets"])
        mins = max(1, round((a["last_ts"] - a["first_ts"]) / 60))
        t = a.get("token") or {}
        token = (f"<b>${esc(t['symbol'])}</b>" + (f" · {esc(t['name'])}" if t.get("name") and t["name"] != t["symbol"] else "")
                 if t.get("symbol") else f"<b>{esc(t['name'])}</b>" if t.get("name") else f"<b>Token {short(a['mint'])}</b>")
        entry = a.get("entry_mcap")
        facts = [x for x in ((f"🚀 {esc(t['launchpad'])}" if t.get("launchpad") else None),
                             (f"📊 {_usd(t['market_cap'])} mcap" if t.get("market_cap") and not entry else None),
                             (f"🕐 {_ago(int(self.clock()) - t['created_time']).replace(' ago', '')} old"
                              if t.get("created_time") else None)) if x]
        verb = "sold" if sell else "bought"
        what = (f"👥 {n} wallet{'s' if n != 1 else ''} {verb} within {mins} min" if a.get("new") else
                f"📈 Now {n} wallets have {verb} within {mins} min")
        size = f"💰 ~{_sol(a['sol'])} SOL {'out' if sell else 'in'}"
        if entry:  # the market cap the wallets traded at (their own amounts), next to today's figure
            size += (f"\n🎯 {'Sold' if sell else 'Bought'} at ~{_usd(entry)} mcap"
                     + (f" (now {_usd(t['market_cap'])})" if t.get("market_cap") else ""))
        text = (f"{'🔴 <b>SELL</b>' if sell else '🟢 <b>BUY</b>'} · <b>{who}</b>\n\n"
                f"🪙 {token}\n{what}\n{size}\n"
                + (" · ".join(facts) + "\n" if facts else "")
                + f"\n👛 {', '.join(wallet(w) for w in a['wallets'])}\n\n"
                f"📋 <code>{a['mint']}</code>\n\n{foot}")
        buttons = [("📈 Chart", f"https://dexscreener.com/solana/{a['mint']}"), ("🔍 Solscan", f"https://solscan.io/token/{a['mint']}"),
                   ("🔔 Alerts", f"{self.site_url}/alerts")]
        return text, buttons

    def _notify(self, c: dict, a: dict) -> None:
        self.events.publish(self.store.owners_of(c["id"]))  # open Alerts pages first: instant, no network
        if not self.telegram:
            return
        text, buttons = self.message(c, a)
        for owner in self.store.owners_of(c["id"]):
            chat = self.store.chat_for(owner)
            if chat is None:
                continue
            if self._tg_async:  # a send takes ~0.3 s: never let it hold up the next delivery
                self.tg_q.put((chat, text, buttons))
            else:
                self._send(chat, text, buttons)

    def _send(self, chat: int, text: str, buttons) -> bool:
        try:
            self.telegram.send(chat, text, buttons, html=True)
            self.stats["tg_sent"] = self.stats.get("tg_sent", 0) + 1
            return True
        except Exception as e:  # noqa: BLE001
            self.stats["tg_failed"] = self.stats.get("tg_failed", 0) + 1
            self.status["telegram"] = str(e)[:200]
            self.log(f"Telegram send failed: {str(e)[:200]}")
            return False

    def send_test(self, owner: str) -> str | None:
        """The Alerts page's "Send a test": a message to the owner's linked chat, sent now. Returns an error or None."""
        chat = self.store.chat_for(owner) if self.telegram else None
        if chat is None:
            return "Telegram isn't connected for your invite."
        n = len(self.store.clusters_for(owner))
        ok = self._send(chat, f"<b>Test alert</b> · UnderTheRug\nThis chat gets the alerts for your {n} cluster"
                              f"{'' if n == 1 else 's'}. Real alerts look like this, with Chart and Solscan buttons.",
                        [("Alerts", f"{self.site_url}/alerts")])
        return None if ok else "Telegram refused the message: " + str(self.status.get("telegram", ""))[:160]

    def _send_loop(self) -> None:
        while not self._stop.is_set():
            try:
                chat, text, buttons = self.tg_q.get(timeout=1)
            except queue.Empty:
                continue
            self._send(chat, text, buttons)

    def delays(self) -> dict:
        """Median / max of the recent delays (seconds), for the admin status line and the hourly log."""
        out = {}
        for k, v in self.timing.items():
            xs = sorted(v)
            if xs:
                out[k] = {"median": round(xs[len(xs) // 2], 2), "max": round(xs[-1], 2), "n": len(xs)}
        out["queued"] = self.q.qsize()
        return out

    # --- Helius webhook address list

    def sync(self) -> bool:
        """Push the watched-address list to Helius if it changed. Returns True when a call was made."""
        if not (self.webhooks and self.public_url and self.hook_secret):
            return False
        addrs = self.watched()
        digest = hashlib.sha256(("\n".join(addrs) + self.public_url).encode()).hexdigest()
        if digest == self.store.get_meta("synced"):
            return False
        old_id = self.store.get_meta("webhook_id")
        hook_id = self.webhooks.put(old_id, self.public_url.rstrip("/") + "/hooks/helius", addrs, self.hook_secret)
        self.store.set_meta("webhook_id", hook_id)
        self.store.set_meta("synced", digest)
        self.status["webhook"] = f"watching {len(addrs)} wallets"
        self.log(f"Helius webhook {'updated' if old_id == hook_id else 'created'} ({hook_id}): watching {len(addrs)} wallets")
        return True

    def _sync_loop(self) -> None:
        while not self._stop.is_set():
            if self.dirty.wait(timeout=SYNC_EVERY_S):
                self.dirty.clear()
                try:
                    self.sync()
                except Exception as e:  # noqa: BLE001 - try again next round
                    if self.status.get("webhook") != str(e)[:200]:  # say it once, not every minute
                        self.log(f"Helius webhook sync failed (retrying every minute): {str(e)[:200]}")
                    self.status["webhook"] = str(e)[:200]
                    self.dirty.set()
                self._stop.wait(SYNC_EVERY_S)  # never more than one edit (100 credits) a minute

    # --- Telegram bot

    def handle_update(self, u: dict) -> None:
        msg = u.get("message") or {}
        chat = (msg.get("chat") or {}).get("id")
        text = (msg.get("text") or "").strip()
        if not isinstance(chat, int) or (msg.get("chat") or {}).get("type") != "private":
            return
        page = (self.site_url or "https://undertherug.io") + "/alerts"
        linked = self.store.owner_of_chat(chat) is not None
        if text.startswith("/start"):
            code = text[6:].strip()
            if code.startswith("su_") and self.on_signup is not None:  # open sign-up / sign-in from the landing page
                r = self.on_signup(code[3:], chat, msg.get("from") or {})
                text, buttons = r if isinstance(r, tuple) else (r, [])
                self.telegram.send(chat, text, list(buttons))
                return
            if code.startswith("wl_") and self.on_waitlist is not None:  # a waitlist signup asking for their invite here
                self.telegram.send(chat, self.on_waitlist(code[3:], chat))
                return
            owner = self.store.claim_link(code, chat, int(self.clock())) if code else None
            if owner:
                n = len(self.store.clusters_for(owner))
                self.telegram.send(chat, f"Connected. Alerts for your {n} cluster{'' if n == 1 else 's'} will arrive here. "
                                         "Send /stop to disconnect.")
            elif linked:
                self.telegram.send(chat, "This chat is already connected. Alerts arrive here. Send /stop to disconnect.")
            else:
                self.telegram.send(chat, ("That link has expired (links last an hour). " if code else "") +
                                   f"Open {page} and tap Connect Telegram to link this chat.")
        elif text == "/stop":
            self.store.unlink(chat_id=chat)
            self.telegram.send(chat, "Disconnected. You won't get alerts here any more. Connect again any time from "
                                     f"{page}.")
        else:  # anything else: always answer, so the bot never looks dead
            self.telegram.send(chat, ("Connected: alerts for your clusters arrive here. Manage clusters at "
                                      f"{page}. Send /stop to disconnect.") if linked else
                               f"Not connected yet. Open {page} and tap Connect Telegram.")

    def _bot_loop(self) -> None:
        offset = 0
        while not self._stop.is_set():
            try:
                if self.telegram.username is None:
                    self.log(f"Telegram bot @{self.telegram.me()} is polling for messages")
                    hook = self.telegram.drop_webhook() if hasattr(self.telegram, "drop_webhook") else None
                    if hook:
                        self.log("Telegram: removed a webhook that was set on the bot (it blocks polling)")
                for u in self.telegram.updates(offset):
                    offset = max(offset, int(u.get("update_id", 0)) + 1)
                    self.handle_update(u)
                self.status["telegram"] = "connected"
            except Exception as e:  # noqa: BLE001
                if self.status.get("telegram") != str(e)[:200]:
                    hint = (" (another copy of the bot is running with the same token: stop it, e.g. a local utr serve)"
                            if "other getUpdates" in str(e) else "")
                    self.log(f"Telegram bot error (retrying): {str(e)[:200]}{hint}")
                self.status["telegram"] = str(e)[:200]
                self._stop.wait(10)


def _sol(x: float) -> str:
    """4.3546 -> 4.35, 9.5 -> 9.5, 3.0 -> 3, 0.01234 -> 0.0123, 250.4 -> 250."""
    x = float(x or 0)
    if x >= 100:
        return f"{x:.0f}"
    if x >= 1:
        return f"{x:.2f}".rstrip("0").rstrip(".")
    return f"{x:.3g}"


def _usd(n: float) -> str:
    return f"${n / 1e9:.1f}B" if n >= 1e9 else f"${n / 1e6:.1f}M" if n >= 1e6 else f"${n / 1e3:.0f}k" if n >= 1e3 else f"${n:.0f}"


def _ago(s: int) -> str:
    return "just now" if s < 120 else f"{s // 60} min ago" if s < 7200 else f"{s // 3600} h ago" if s < 172800 else f"{s // 86400} days ago"


def from_env(store: WatchStore, hubs, helius_key: str | None, base_url: str, source=None, kols=None,
             token_info=None, sol_price=None) -> Watcher:
    asset_name = getattr(source, "asset_name", None)
    token_supply = getattr(source, "token_supply", None)
    """The watcher as configured on a server: UTR_PUBLIC_URL + UTR_HELIUS_WEBHOOK_SECRET turn on the Helius webhook,
    TELEGRAM_BOT_TOKEN turns on the bot. Without them, clusters and the alerts page still work (no live trades)."""
    import os
    public = os.environ.get("UTR_PUBLIC_URL", "").strip() or None
    secret = os.environ.get("UTR_HELIUS_WEBHOOK_SECRET", "").strip() or None
    if secret and len(secret) < 24:
        secret = None
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() or None
    history = (lambda a: source.get_transactions(a, limit=FRESH_MAX_TXS + 1)) if source is not None else None
    is_listed = (lambda a: bool((kols() or {}).get(a))) if kols is not None else None
    return Watcher(store, hubs, webhooks=HeliusWebhooks(helius_key, base_url) if helius_key else None,
                   public_url=public, hook_secret=secret, telegram=Telegram(token) if token else None,
                   site_url=public or "https://undertherug.io", history=history, is_listed=is_listed,
                   token_info=token_info, sol_price=sol_price, asset_name=asset_name, token_supply=token_supply)
