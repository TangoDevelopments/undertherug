"""Beta web app (`utr serve`): users browse saved KOL lookups and run a few of their own.

- Access: open sign-up (signup.py: Telegram or an email code, a free Rookie account), invite codes in a private
  TOML file (`beta.local.toml`, gitignored), plus testers an admin creates on
  /admin (stored in the usage DB as a hash of their code; the code itself is shown once). Signing in sets an
  HMAC-signed, HttpOnly session cookie (secret from the UTR_SECRET env var). Removing a code from the file, or
  pausing a tester on /admin, revokes it on the next request.
- Allowance: each user has a plan (plans.py: Rookie by default) that sets fresh lookups per UTC day and watched
  clusters; `daily_lookups` in the file or on /admin overrides the plan's lookups. Viewing any saved report is free; a lookup
  that fails is refunded; joining a lookup someone else already started costs nothing.
- One lookup at a time (a FIFO queue), so the data providers' rate limits hold; requests for the same wallet
  share one job, and the live page shows the place in line.
- Pages reuse `view.py`: the live progress page while a lookup runs, the review page once a report exists.
Stdlib only. Bind to 127.0.0.1 and put an HTTPS proxy (Caddy, Cloudflare) in front; see deploy/.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import queue
import secrets
import sqlite3
import threading
import time
import tomllib
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from .addresses import is_valid_address
from .plans import DEFAULT_PLAN, PLANS, clean_plan, plan_of
from .progress import Progress
from .view import static_file

COOKIE = "utr_session"
SESSION_DAYS = 30
LOGIN_TRIES = 10        # per client per LOGIN_WINDOW_S
LOGIN_WINDOW_S = 600
# robots.txt (G2): everything public is crawlable; the app, its API and webhooks are not
ROBOTS_DISALLOW = ("/api/", "/admin", "/alerts", "/plan", "/hooks/")
from .pages import CSP


def html_esc(x) -> str:
    import html
    return html.escape(str(x if x is not None else ""), quote=False)


def _page(items: list, page, per: int, key: str) -> dict:
    """items[page] of `per`, clamped to the pages there are (1-based)."""
    pages = max(1, -(-len(items) // per))
    try:
        page = min(max(1, int(page)), pages)
    except (TypeError, ValueError):
        page = 1
    return {key: items[(page - 1) * per: page * per], "page": page, "pages": pages, "total": len(items)}


@dataclass(frozen=True)
class Invite:
    id: str
    name: str
    daily_lookups: int
    admin: bool = False
    plan: str = DEFAULT_PLAN

    @property
    def clusters(self) -> int | None:
        """Watched clusters allowed at once; None = no limit (admins)."""
        return None if self.admin else plan_of(self.plan).clusters


class Invites:
    """Invite codes from TOML: [invites] "<code>" = {name = "...", plan = "detective", admin = false}; an optional
    daily_lookups overrides the plan's lookups a day (plan defaults to Rookie).
    Re-read when the file changes, so removing a code revokes it. With a `Usage` store attached (BetaApp does that),
    testers created on /admin sign in too, and the admin's edits (name, daily lookups, paused) apply to everyone
    except admins, who are managed in the file only."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.store: "Usage | None" = None
        self._mtime = None
        self._by_code: dict[str, Invite] = {}
        self._by_id: dict[str, Invite] = {}
        self._lock = threading.Lock()
        self.clock = time.time          # BetaApp sets its own (paid plans end at plan_until)
        self._load()

    def _live_plan(self, row: dict | None) -> str | None:
        """The row's plan while it's on: no end date, or an end still ahead (payments.py). None when it ran out."""
        if not row or not row.get("plan"):
            return None
        until = row.get("plan_until")
        return row["plan"] if until is None or until > self.clock() else None

    def _load(self) -> None:
        mt = self.path.stat().st_mtime
        if mt == self._mtime:
            return
        raw = tomllib.loads(self.path.read_text()).get("invites", {})
        by_code = {}
        for code, v in raw.items():
            if len(code) < 12:
                raise ValueError(f"{self.path}: invite codes must be at least 12 characters")
            iid = hashlib.sha256(code.encode()).hexdigest()[:12]
            plan = clean_plan(v.get("plan") or DEFAULT_PLAN)
            by_code[code] = Invite(iid, str(v.get("name") or iid), int(v.get("daily_lookups", plan_of(plan).daily_lookups)),
                                   bool(v.get("admin")), plan)
        self._by_code, self._by_id, self._mtime = by_code, {i.id: i for i in by_code.values()}, mt

    def attach(self, store: "Usage") -> None:
        self.store = store

    def _apply(self, inv: Invite) -> Invite | None:
        """A file tester with the admin's edits applied; None when paused. Admins are never edited."""
        row = self.store.tester(inv.id) if self.store is not None and not inv.admin else None
        if row is None:
            return inv
        if row["disabled"]:
            return None
        plan = self._live_plan(row) or inv.plan
        if row["daily_lookups"] is not None:
            daily = row["daily_lookups"]
        else:  # the admin's plan change brings that plan's lookups, unless the file set its own number
            daily = inv.daily_lookups if plan == inv.plan else plan_of(plan).daily_lookups
        return Invite(inv.id, row["name"] or inv.name, daily, False, plan)

    def _from_row(self, row: dict | None) -> Invite | None:
        if row is None or row["disabled"] or not (row["code_hash"] or row.get("source") in ("email", "telegram")):
            return None
        plan = plan_of(self._live_plan(row)).key
        daily = plan_of(plan).daily_lookups if row["daily_lookups"] is None else int(row["daily_lookups"])
        return Invite(row["id"], row["name"] or row["id"], daily, False, plan)

    def check(self, code: str) -> Invite | None:
        with self._lock:
            self._load()
            hit = None
            for c, inv in self._by_code.items():  # constant-time compare against every code
                if hmac.compare_digest(c.encode(), code.encode()):
                    hit = inv
            if hit is not None:
                return self._apply(hit)
        if self.store is not None and len(code) >= 12:  # created on /admin: stored as a hash of the code
            return self._from_row(self.store.tester_by_hash(hashlib.sha256(code.encode()).hexdigest()))
        return None

    def by_id(self, iid: str) -> Invite | None:
        with self._lock:
            self._load()
            inv = self._by_id.get(iid)
        if inv is not None:
            return self._apply(inv)
        return self._from_row(self.store.tester(iid)) if self.store is not None else None

    def everyone(self) -> list[dict]:
        """Every tester for /admin: the file's (source "file") and the ones created there (source "app")."""
        with self._lock:
            self._load()
            filed = list(self._by_id.values())
        rows = {r["id"]: r for r in self.store.testers()} if self.store is not None else {}
        out = []
        for inv in filed:
            r = rows.get(inv.id) if not inv.admin else None
            eff = self._apply(inv) if r is not None else inv
            eff = eff or Invite(inv.id, inv.name, inv.daily_lookups if r["daily_lookups"] is None else r["daily_lookups"],
                                False, self._live_plan(r) or inv.plan)  # paused: still listed with its settings
            out.append({"id": inv.id, "name": (r or {}).get("name") or inv.name,
                        "daily_lookups": eff.daily_lookups, "plan": eff.plan,
                        "admin": inv.admin, "source": "file", "disabled": bool(r and r["disabled"]),
                        "created": (r or {}).get("created"), **self._paid(r)})
        for r in rows.values():
            signup = r.get("source") in ("email", "telegram")
            if (r["code_hash"] or signup) and r["id"] not in self._by_id:
                p = plan_of(self._live_plan(r))
                out.append({"id": r["id"], "name": r["name"], "plan": p.key, "admin": False,
                            "daily_lookups": p.daily_lookups if r["daily_lookups"] is None else r["daily_lookups"],
                            "source": r["source"] if signup else "app", "email": r.get("email"), "src": r.get("src"),
                            "disabled": bool(r["disabled"]), "created": r["created"], **self._paid(r)})
        return out

    def _paid(self, r: dict | None) -> dict:
        """Payment facts for /admin: the paid plan's end (also when it has run out) and the founding flag."""
        r = r or {}
        return {"plan_until": r.get("plan_until"), "paid_plan": r.get("plan") if r.get("plan_until") else None,
                "founding": bool(r.get("founding"))}


def sign_session(secret: bytes, iid: str, issued: int) -> str:
    msg = f"{iid}.{issued}"
    return f"{msg}.{hmac.new(secret, msg.encode(), hashlib.sha256).hexdigest()[:40]}"


def read_session(secret: bytes, value: str, now: float) -> str | None:
    try:
        iid, issued, sig = value.split(".")
        ok = hmac.compare_digest(sign_session(secret, iid, int(issued)), value)
    except ValueError:
        return None
    if not ok or now - int(issued) > SESSION_DAYS * 86400:
        return None
    return iid


class Usage:
    """Per-invite daily lookup counts and a log of who asked for what (SQLite)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._db:
            self._db.execute("CREATE TABLE IF NOT EXISTS usage (invite TEXT, day TEXT, n INTEGER, PRIMARY KEY (invite, day))")
            self._db.execute("CREATE TABLE IF NOT EXISTS log (ts INTEGER, invite TEXT, address TEXT, what TEXT)")
            # a tester's own names for wallets that aren't listed KOLs: shown only to that tester
            self._db.execute("CREATE TABLE IF NOT EXISTS wallet_name (invite TEXT, address TEXT, name TEXT, updated INTEGER, "
                             "PRIMARY KEY (invite, address))")
            # testers made on /admin (code_hash set: sha256 of their code, never the code), and the admin's edits to
            # file testers (code_hash NULL: only the non-NULL fields override the file)
            self._db.execute("CREATE TABLE IF NOT EXISTS tester (id TEXT PRIMARY KEY, code_hash TEXT UNIQUE, name TEXT, "
                             "daily_lookups INTEGER, created INTEGER, disabled INTEGER NOT NULL DEFAULT 0)")
            if "plan" not in {r[1] for r in self._db.execute("PRAGMA table_info(tester)")}:
                self._db.execute("ALTER TABLE tester ADD COLUMN plan TEXT")  # plans.py key; NULL = file's plan / Rookie
            # open sign-up (signup.py): the account's email or Telegram user id, how it signed up, and its IP as a keyed hash
            have = {r[1] for r in self._db.execute("PRAGMA table_info(tester)")}
            # payments.py: a paid plan's end (NULL = no end: Rookie, or a plan an admin set) and the founding-tester flag
            for col, typ in (("email", "TEXT"), ("tg_user", "INTEGER"), ("ip", "TEXT"), ("source", "TEXT"),
                             ("plan_until", "INTEGER"), ("founding", "INTEGER NOT NULL DEFAULT 0"),
                             ("src", "TEXT")):  # src: the ?src= tag the browser carried to sign-up (G1), NULL = none
                if col not in have:
                    self._db.execute(f"ALTER TABLE tester ADD COLUMN {col} {typ}")
            self._db.execute("CREATE UNIQUE INDEX IF NOT EXISTS tester_email ON tester(email)")
            self._db.execute("CREATE UNIQUE INDEX IF NOT EXISTS tester_tg ON tester(tg_user)")
            # pending email codes (only a keyed hash of the code)
            self._db.execute("CREATE TABLE IF NOT EXISTS signup_code (email TEXT PRIMARY KEY, hash TEXT NOT NULL, "
                             "expires INTEGER NOT NULL, tries INTEGER NOT NULL DEFAULT 0)")
            if "link" not in {r[1] for r in self._db.execute("PRAGMA table_info(signup_code)")}:
                self._db.execute("ALTER TABLE signup_code ADD COLUMN link TEXT")  # hash of the email's one-time sign-in link
            self._db.execute("CREATE TABLE IF NOT EXISTS seen (invite TEXT PRIMARY KEY, ts INTEGER)")
            # the public waitlist (landing page): X handle, optional Telegram, who they want looked up, and referrals
            self._db.execute("CREATE TABLE IF NOT EXISTS waitlist (id INTEGER PRIMARY KEY, x_handle TEXT UNIQUE NOT NULL, "
                             "telegram TEXT, wants TEXT, ref TEXT UNIQUE NOT NULL, referred_by TEXT, created INTEGER NOT NULL, "
                             "status TEXT NOT NULL DEFAULT 'waiting', tester TEXT, invited INTEGER)")
            if "tg_chat" not in {r[1] for r in self._db.execute("PRAGMA table_info(waitlist)")}:
                self._db.execute("ALTER TABLE waitlist ADD COLUMN tg_chat INTEGER")  # their chat with the alerts bot
            # the first time each tester did something (signin, view, lookup, ...): referral credit and the funnel
            self._db.execute("CREATE TABLE IF NOT EXISTS milestone (invite TEXT, kind TEXT, ts INTEGER, PRIMARY KEY (invite, kind))")
            # small saved values that must outlive a restart (the last good CabalSpy leaderboard per period)
            self._db.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
            # outbound API calls per day (meter.py, saved every minute by the beta app)
            self._db.execute("CREATE TABLE IF NOT EXISTS api_usage (day TEXT, provider TEXT, kind TEXT, n INTEGER, "
                             "PRIMARY KEY (day, provider, kind))")
            # which reports get looked at (one row per wallet and day): the weekly refresh keeps those fresh
            self._db.execute("CREATE TABLE IF NOT EXISTS report_view (address TEXT, day TEXT, PRIMARY KEY (address, day))")
            # signed-out views of public /w/ reports (G1): one row per day, report and visitor (a keyed hash of the
            # IP that changes every day, never the IP). Kept apart from report_view: these never pull a report into
            # the weekly refresh, so crawlers can't cause API spend.
            self._db.execute("CREATE TABLE IF NOT EXISTS public_view (day TEXT, address TEXT, visitor TEXT, "
                             "PRIMARY KEY (day, address, visitor))")
            # when each linked wallet (strong or possible) was first found for a looked-up wallet; baseline = found by
            # the first lookup (or already there when this started), so not "new"
            self._db.execute("CREATE TABLE IF NOT EXISTS first_seen (target TEXT, wallet TEXT, ts INTEGER, band TEXT, "
                             "baseline INTEGER NOT NULL, PRIMARY KEY (target, wallet))")
        self._seen: dict[str, float] = {}
        self._done: set[tuple[str, str]] = set()

    @staticmethod
    def day(now: float) -> str:
        return datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%d")

    def used(self, iid: str, now: float) -> int:
        with self._lock:
            r = self._db.execute("SELECT n FROM usage WHERE invite=? AND day=?", (iid, self.day(now))).fetchone()
        return r[0] if r else 0

    def charge(self, inv: Invite, now: float) -> bool:
        """Take one lookup from today's allowance; False if none left. Admins are never limited."""
        with self._lock, self._db:
            d = self.day(now)
            r = self._db.execute("SELECT n FROM usage WHERE invite=? AND day=?", (inv.id, d)).fetchone()
            n = r[0] if r else 0
            if not inv.admin and n >= inv.daily_lookups:
                return False
            self._db.execute("INSERT INTO usage (invite, day, n) VALUES (?,?,1) "
                             "ON CONFLICT(invite, day) DO UPDATE SET n = n + 1", (inv.id, d))
            return True

    def refund(self, iid: str, day: str) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE usage SET n = MAX(n - 1, 0) WHERE invite=? AND day=?", (iid, day))

    def log(self, iid: str, address: str, what: str, now: float) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO log (ts, invite, address, what) VALUES (?,?,?,?)", (int(now), iid, address, what))

    def set_name(self, iid: str, address: str, name: str | None, now: float) -> str | None:
        """Save (or with an empty name, clear) this tester's name for a wallet. Returns the cleaned name."""
        from .watch import clean_cluster_name
        name = clean_cluster_name(name)
        with self._lock, self._db:
            if name:
                self._db.execute("INSERT OR REPLACE INTO wallet_name (invite, address, name, updated) VALUES (?,?,?,?)",
                                 (iid, address, name, int(now)))
            else:
                self._db.execute("DELETE FROM wallet_name WHERE invite=? AND address=?", (iid, address))
        return name

    def names_for(self, iid: str) -> dict:
        with self._lock:
            return dict(self._db.execute("SELECT address, name FROM wallet_name WHERE invite=?", (iid,)).fetchall())

    # --- testers (/admin)

    TESTER_KEYS = ("id", "code_hash", "name", "daily_lookups", "created", "disabled", "plan", "email", "tg_user", "source",
                   "plan_until", "founding", "src")
    TESTER_COLS = ", ".join(TESTER_KEYS)

    def _tester_row(self, r) -> dict | None:
        return dict(zip(self.TESTER_KEYS, r)) if r else None

    def tester(self, iid: str) -> dict | None:
        with self._lock:
            return self._tester_row(self._db.execute(f"SELECT {self.TESTER_COLS} FROM tester WHERE id=?", (iid,)).fetchone())

    def tester_by_hash(self, h: str) -> dict | None:
        with self._lock:
            return self._tester_row(self._db.execute(f"SELECT {self.TESTER_COLS} FROM tester WHERE code_hash=?", (h,)).fetchone())

    def testers(self) -> list[dict]:
        with self._lock:
            return [self._tester_row(r) for r in self._db.execute(f"SELECT {self.TESTER_COLS} FROM tester ORDER BY created")]

    @staticmethod
    def new_code() -> str:
        """An invite code that reads well when pasted: utr-xxxxx-xxxxx-xxxxx (about 74 bits)."""
        abc = "abcdefghjkmnpqrstuvwxyz23456789"
        return "utr-" + "-".join("".join(secrets.choice(abc) for _ in range(5)) for _ in range(3))

    def add_tester(self, name: str, daily_lookups: int | None, now: float, plan: str = DEFAULT_PLAN) -> tuple[str, str]:
        """(tester id, code). Only the code's hash is stored, so the code can't be shown again. daily_lookups None =
        the plan's."""
        code, iid = self.new_code(), secrets.token_hex(6)
        with self._lock, self._db:
            self._db.execute("INSERT INTO tester (id, code_hash, name, daily_lookups, created, disabled, plan) "
                             "VALUES (?,?,?,?,?,0,?)", (iid, hashlib.sha256(code.encode()).hexdigest(), name,
                                                         None if daily_lookups is None else int(daily_lookups), int(now), plan))
        return iid, code

    def edit_tester(self, iid: str, *, name: str | None = None, daily_lookups: int | None = None,
                    disabled: bool | None = None, plan: str | None = None, follow_plan: bool = False,
                    now: float = 0) -> None:
        """A changed plan brings that plan's lookups a day unless daily_lookups is given in the same edit;
        follow_plan drops any own number."""
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO tester (id, created, disabled) VALUES (?,?,0)", (iid, int(now)))
            if plan is not None:
                self._db.execute("UPDATE tester SET plan=?, daily_lookups=NULL WHERE id=? AND IFNULL(plan, '')<>?",
                                 (plan, iid, plan))
            if follow_plan:
                self._db.execute("UPDATE tester SET daily_lookups=NULL WHERE id=?", (iid,))
            if name is not None:
                self._db.execute("UPDATE tester SET name=? WHERE id=?", (name, iid))
            if daily_lookups is not None:
                self._db.execute("UPDATE tester SET daily_lookups=? WHERE id=?", (int(daily_lookups), iid))
            if disabled is not None:
                self._db.execute("UPDATE tester SET disabled=? WHERE id=?", (int(bool(disabled)), iid))

    def set_paid_plan(self, iid: str, plan: str, until: int, now: float) -> None:
        """A paid plan with an end date (payments.py). A new plan drops any own lookups-a-day number."""
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO tester (id, created, disabled) VALUES (?,?,0)", (iid, int(now)))
            self._db.execute("UPDATE tester SET daily_lookups=NULL WHERE id=? AND IFNULL(plan, '')<>?", (iid, plan))
            self._db.execute("UPDATE tester SET plan=?, plan_until=? WHERE id=?", (plan, int(until), iid))

    def set_founding(self, iid: str, on: bool, now: float) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO tester (id, created, disabled) VALUES (?,?,0)", (iid, int(now)))
            self._db.execute("UPDATE tester SET founding=? WHERE id=?", (int(bool(on)), iid))

    def clear_plan_end(self, iid: str) -> None:
        """An admin set the plan by hand: it has no end date."""
        with self._lock, self._db:
            self._db.execute("UPDATE tester SET plan_until=NULL WHERE id=?", (iid,))

    # --- open sign-up (signup.py)

    def account_by(self, *, email: str | None = None, tg_user: int | None = None) -> dict | None:
        col, v = ("email", email) if email is not None else ("tg_user", int(tg_user))
        with self._lock:
            return self._tester_row(self._db.execute(f"SELECT {self.TESTER_COLS} FROM tester WHERE {col}=?", (v,)).fetchone())

    def add_signup(self, name: str, ip: str, now: float, *, email: str | None = None, tg_user: int | None = None,
                   src: str | None = None) -> str | None:
        """A new Rookie account; None if that email / Telegram account already has one. `src`: the ?src= tag."""
        iid = secrets.token_hex(6)
        try:
            with self._lock, self._db:
                self._db.execute("INSERT INTO tester (id, name, created, disabled, email, tg_user, ip, source, src) "
                                 "VALUES (?,?,?,0,?,?,?,?,?)", (iid, name[:40], int(now), email, tg_user, ip,
                                                                 "email" if email is not None else "telegram", src))
        except sqlite3.IntegrityError:
            return None
        return iid

    def signups_since(self, ts: float, ip: str | None = None) -> int:
        q, args = "SELECT COUNT(*) FROM tester WHERE source IN ('email', 'telegram') AND created >= ?", [int(ts)]
        if ip is not None:
            q, args = q + " AND ip=?", args + [ip]
        with self._lock:
            return self._db.execute(q, args).fetchone()[0]

    def put_code(self, email: str, h: str, expires: float, link: str | None = None) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO signup_code (email, hash, expires, tries, link) VALUES (?,?,?,0,?)",
                             (email, h, int(expires), link))

    def take_link(self, link: str, now: float) -> str | None:
        """The email whose one-time sign-in link this is (the code and link are used up together), else None."""
        with self._lock, self._db:
            r = self._db.execute("SELECT email, expires FROM signup_code WHERE link=?", (link,)).fetchone()
            if r is None:
                return None
            self._db.execute("DELETE FROM signup_code WHERE email=?", (r[0],))
            return r[0] if r[1] >= now else None

    def take_code(self, email: str, h: str, now: float, max_tries: int) -> str:
        """"ok" (the code is used up), "wrong", or "none" (no live code: never sent, expired, or too many tries)."""
        with self._lock, self._db:
            r = self._db.execute("SELECT hash, expires, tries FROM signup_code WHERE email=?", (email,)).fetchone()
            if r is None or r[1] < now or r[2] >= max_tries:
                self._db.execute("DELETE FROM signup_code WHERE email=?", (email,))
                return "none"
            if hmac.compare_digest(r[0], h):
                self._db.execute("DELETE FROM signup_code WHERE email=?", (email,))
                return "ok"
            self._db.execute("UPDATE signup_code SET tries = tries + 1 WHERE email=?", (email,))
            return "wrong"

    def new_tester_code(self, iid: str) -> str | None:
        """A fresh code for a tester made on /admin (the old one stops working); None for file testers."""
        code = self.new_code()
        with self._lock, self._db:
            n = self._db.execute("UPDATE tester SET code_hash=? WHERE id=? AND code_hash IS NOT NULL",
                                 (hashlib.sha256(code.encode()).hexdigest(), iid)).rowcount
        return code if n else None

    def delete_person(self, iid: str | None = None, waitlist_id: int | None = None) -> dict:
        """Permanently delete a tester made on /admin and/or a waitlist entry, with everything stored for them:
        lookup counts and history, first-time marks, last seen, private wallet names, and the waitlist entry tied to
        the tester (or the tester tied to the entry). Their X handle can then sign up again. Returns what went."""
        with self._lock, self._db:
            if waitlist_id is not None and iid is None:
                r = self._db.execute("SELECT tester FROM waitlist WHERE id=?", (waitlist_id,)).fetchone()
                iid = r[0] if r else None
            wl = self._db.execute("DELETE FROM waitlist WHERE id=? OR (tester IS NOT NULL AND tester=?)",
                                  (waitlist_id if waitlist_id is not None else -1, iid or "")).rowcount
            t = 0
            if iid:
                t = self._db.execute("DELETE FROM tester WHERE id=? AND (code_hash IS NOT NULL OR source IN ('email', 'telegram'))", (iid,)).rowcount
                for table in ("usage", "log", "milestone", "seen", "wallet_name"):
                    self._db.execute(f"DELETE FROM {table} WHERE invite=?", (iid,))
        self._seen.pop(iid, None)
        self._done = {k for k in self._done if k[0] != iid}
        return {"tester": iid if t else None, "waitlist": wl}

    def add_api(self, counts: dict) -> None:
        if not counts:
            return
        with self._lock, self._db:
            for (d, prov, kind), n in counts.items():
                self._db.execute("INSERT INTO api_usage (day, provider, kind, n) VALUES (?,?,?,?) "
                                 "ON CONFLICT(day, provider, kind) DO UPDATE SET n = n + excluded.n", (d, prov, kind, int(n)))

    def api_usage(self, since_day: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT day, provider, kind, n FROM api_usage WHERE day >= ? ORDER BY day", (since_day,)).fetchall()
        return [{"day": d, "provider": p, "kind": k, "n": n} for d, p, k, n in rows]

    def viewed(self, address: str, now: float) -> None:
        k = (address, self.day(now))
        if k in self._done:
            return
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO report_view (address, day) VALUES (?,?)", k)
        self._done.add(k)

    PUBLIC_VIEW_DAYS = 400   # signed-out view rows are dropped after this many days

    def public_viewed(self, address: str, visitor: str, now: float) -> bool:
        """Count a signed-out view of a public report: once per visitor, report and UTC day. True if it counted."""
        d = self.day(now)
        with self._lock, self._db:
            n = self._db.execute("INSERT OR IGNORE INTO public_view (day, address, visitor) VALUES (?,?,?)",
                                 (d, address, visitor)).rowcount
            if self.__dict__.get("_pv_pruned") != d:   # once a day
                self._db.execute("DELETE FROM public_view WHERE day < ?", (self.day(now - self.PUBLIC_VIEW_DAYS * 86400),))
                self._pv_pruned = d
        return bool(n)

    def public_views(self, since_day: str, top: int = 10) -> dict:
        """Signed-out report views since a day: per day (views, distinct visitors) and the most-viewed reports."""
        with self._lock:
            days = self._db.execute("SELECT day, COUNT(*), COUNT(DISTINCT visitor) FROM public_view WHERE day >= ? "
                                    "GROUP BY day ORDER BY day", (since_day,)).fetchall()
            most = self._db.execute("SELECT address, COUNT(*) FROM public_view WHERE day >= ? "
                                    "GROUP BY address ORDER BY COUNT(*) DESC, address LIMIT ?", (since_day, top)).fetchall()
        return {"days": [{"day": d, "views": n, "visitors": v} for d, n, v in days],
                "top": [{"address": a, "views": n} for a, n in most]}

    def viewed_since(self, day: str) -> set[str]:
        with self._lock:
            return {a for (a,) in self._db.execute("SELECT DISTINCT address FROM report_view WHERE day >= ?", (day,))}

    def first_seen(self, target: str) -> dict[str, tuple[int, bool]]:
        with self._lock:
            return {w: (ts, bool(b)) for w, ts, b in self._db.execute(
                "SELECT wallet, ts, baseline FROM first_seen WHERE target=?", (target,))}

    def record_seen(self, target: str, linked: list[tuple[str, str]], ts: int) -> list[str]:
        """Remember when each (wallet, band) linked to `target` was first found. The first time a target is recorded
        everything is baseline. Returns the wallets that are new (not baseline) this time."""
        with self._lock, self._db:
            known = {w for (w,) in self._db.execute("SELECT wallet FROM first_seen WHERE target=?", (target,))}
            base = int(not known)
            new = [(w, b) for w, b in linked if w not in known]
            self._db.executemany("INSERT OR IGNORE INTO first_seen (target, wallet, ts, band, baseline) VALUES (?,?,?,?,?)",
                                 [(target, w, int(ts), b, base) for w, b in new])
        return [] if base else [w for w, _ in new]

    def milestones(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        with self._lock:
            for iid, kind, ts in self._db.execute("SELECT invite, kind, ts FROM milestone"):
                out.setdefault(iid, {})[kind] = ts
        return out

    def seen_all(self) -> dict[str, int]:
        with self._lock:
            return dict(self._db.execute("SELECT invite, ts FROM seen").fetchall())

    def kv_get(self, k: str):
        with self._lock:
            r = self._db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        try:
            return json.loads(r[0]) if r else None
        except ValueError:
            return None

    def kv_put(self, k: str, v) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO kv (k, v) VALUES (?,?)", (k, json.dumps(v, separators=(",", ":"))))

    def touch(self, iid: str, now: float) -> None:
        """Remember when a tester was last on the site (written at most once a minute per tester)."""
        if now - self._seen.get(iid, 0) < 60:
            return
        self._seen[iid] = now
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO seen (invite, ts) VALUES (?,?)", (iid, int(now)))

    def milestone(self, iid: str, kind: str, now: float) -> bool:
        """Record the first time a tester did `kind` (later times are ignored). True when this was the first time."""
        if (iid, kind) in self._done:
            return False
        with self._lock, self._db:
            n = self._db.execute("INSERT OR IGNORE INTO milestone (invite, kind, ts) VALUES (?,?,?)", (iid, kind, int(now))).rowcount
        self._done.add((iid, kind))
        return n > 0

    # --- waitlist (landing page) and referrals

    WAIT_COLS = ("id", "x_handle", "telegram", "wants", "ref", "referred_by", "created", "status", "tester", "invited", "tg_chat")

    def join_waitlist(self, x: str, telegram: str | None, wants: str | None, referred_by: str | None, now: float) -> dict | None:
        """Add a signup; None when that X handle is already on the list. A referral code that doesn't exist is dropped."""
        abc = "abcdefghjkmnpqrstuvwxyz23456789"
        with self._lock, self._db:
            if self._db.execute("SELECT 1 FROM waitlist WHERE x_handle=?", (x.lower(),)).fetchone():
                return None
            if referred_by and not self._db.execute("SELECT 1 FROM waitlist WHERE ref=?", (referred_by,)).fetchone():
                referred_by = None
            ref = "".join(secrets.choice(abc) for _ in range(8))
            self._db.execute("INSERT INTO waitlist (x_handle, telegram, wants, ref, referred_by, created) VALUES (?,?,?,?,?,?)",
                             (x.lower(), telegram, wants, ref, referred_by, int(now)))
        return {"ref": ref}

    def waitlist(self) -> list[dict]:
        """Every signup with its referrals and place in line. A referral counts once the referred person has been
        invited and has opened a report or run a lookup (so made-up signups earn nothing); the line is ordered by
        counted referrals, then by who joined first."""
        with self._lock:
            rows = [dict(zip(self.WAIT_COLS, r)) for r in self._db.execute(f"SELECT {', '.join(self.WAIT_COLS)} FROM waitlist")]
            active = {i for (i,) in self._db.execute("SELECT DISTINCT invite FROM milestone WHERE kind IN ('view', 'lookup')")}
        joined: dict[str, int] = {}
        counted: dict[str, int] = {}
        for r in rows:
            if r["referred_by"]:
                joined[r["referred_by"]] = joined.get(r["referred_by"], 0) + 1
                if r["tester"] in active:
                    counted[r["referred_by"]] = counted.get(r["referred_by"], 0) + 1
        for r in rows:
            r["referrals"], r["counted"] = joined.get(r["ref"], 0), counted.get(r["ref"], 0)
        waiting = sorted((r for r in rows if r["status"] == "waiting"), key=lambda r: (-r["counted"], r["created"], r["id"]))
        for i, r in enumerate(waiting, 1):
            r["position"] = i
        rest = sorted((r for r in rows if r["status"] != "waiting"), key=lambda r: -(r["invited"] or r["created"]))
        return waiting + rest

    def waitlist_status(self, ref: str) -> dict | None:
        rows = self.waitlist()
        me = next((r for r in rows if r["ref"] == ref), None)
        if me is None:
            return None
        return {"status": me["status"], "position": me.get("position"), "waiting": sum(1 for r in rows if r["status"] == "waiting"),
                "referrals": me["referrals"], "counted": me["counted"], "ref": ref, "tg": bool(me["tg_chat"])}

    def set_waitlist_chat(self, ref: str, chat_id: int) -> bool:
        with self._lock, self._db:
            return self._db.execute("UPDATE waitlist SET tg_chat=? WHERE ref=?", (int(chat_id), ref)).rowcount > 0

    def waitlist_waiting(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM waitlist WHERE status='waiting'").fetchone()[0]

    def waitlist_entry(self, wid: int) -> dict | None:
        with self._lock:
            r = self._db.execute(f"SELECT {', '.join(self.WAIT_COLS)} FROM waitlist WHERE id=?", (wid,)).fetchone()
        return dict(zip(self.WAIT_COLS, r)) if r else None

    def set_waitlist(self, wid: int, status: str, tester: str | None, now: float) -> bool:
        with self._lock, self._db:
            return self._db.execute("UPDATE waitlist SET status=?, tester=COALESCE(?, tester), invited=? WHERE id=?",
                                    (status, tester, int(now) if status == "invited" else None, wid)).rowcount > 0

    def activity(self, now: float, days: int = 14, recent: int = 60) -> dict:
        """Numbers for /admin: per tester (today, last 7 days, all time, last lookup, last seen), lookups per day,
        and the newest log lines."""
        today = self.day(now)
        week = [self.day(now - 86400 * i) for i in range(7)]
        span = [self.day(now - 86400 * i) for i in range(days - 1, -1, -1)]
        with self._lock:
            per: dict[str, dict] = {}
            for iid, day, n in self._db.execute("SELECT invite, day, n FROM usage WHERE day >= ?", (span[0],)):
                p = per.setdefault(iid, {"today": 0, "week": 0})
                p["today"] += n if day == today else 0
                p["week"] += n if day in week else 0
            for iid, n, last in self._db.execute("SELECT invite, COUNT(*), MAX(ts) FROM log WHERE what='lookup' GROUP BY invite"):
                per.setdefault(iid, {"today": 0, "week": 0}).update(total=n, last_lookup=last)
            for iid, ts in self._db.execute("SELECT invite, ts FROM seen"):
                per.setdefault(iid, {"today": 0, "week": 0})["seen"] = ts
            by_day = dict(self._db.execute("SELECT day, SUM(n) FROM usage WHERE day >= ? GROUP BY day", (span[0],)).fetchall())
            log = self._db.execute("SELECT ts, invite, address, what FROM log ORDER BY ts DESC, rowid DESC LIMIT ?",
                                   (recent,)).fetchall()
        return {"per": per, "daily": [{"day": d, "n": by_day.get(d, 0)} for d in span],
                "log": [{"ts": t, "invite": i, "address": a, "what": w} for t, i, a, w in log]}

    def recent(self, iid: str, limit: int = 15) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT address, MAX(ts) FROM log WHERE invite=? GROUP BY address "
                                    "ORDER BY MAX(ts) DESC LIMIT ?", (iid, limit)).fetchall()
        return [{"address": a, "ts": t} for a, t in rows]


@dataclass
class Job:
    address: str
    refresh: bool
    progress: Progress
    charged: list = field(default_factory=list)  # (invite id, day) to refund if it fails
    status: str = "queued"                       # queued | running | done | error
    error: str | None = None
    report: dict | None = None                   # kept here too, so a run without a cache still shows its result
    finished_at: float | None = None


class Backend:
    """What the app needs from the lookup side; `LiveBackend` below, fakes in tests."""

    def lookup(self, address: str, refresh: bool, progress) -> dict: ...
    def saved(self, address: str) -> dict | None: ...            # newest report of any age, with cached_result
    def not_a_wallet(self, address: str) -> dict | None: return None  # accounts.not_a_wallet; None = go ahead
    def is_fresh(self, rep: dict) -> bool: ...
    def kol_index(self) -> dict | None: ...
    def leaderboard(self, period: str) -> list[dict]: ...
    def scoring(self): ...
    def config(self): ...


class BetaApp:
    def __init__(self, backend: Backend, invites: Invites, usage: Usage, secret: bytes, *,
                 trust_proxy: bool = False, clock=time.time, watch=None):
        self.b, self.invites, self.usage, self.secret = backend, invites, usage, secret
        self.watch = watch                  # watch.Watcher: saved clusters + alerts (None: feature off)
        if watch is not None:               # overload guard: a wallet muted for flooding -> admin bot message
            watch.on_flood = lambda m: self.tell_admins("alerts_flood", m)
        self.trust_proxy, self.clock = trust_proxy, clock
        self.jobs: dict[str, Job] = {}
        self._nw_memo: dict[str, tuple] = {}   # address -> (checked at, not_a_wallet answer)
        self.order: list[str] = []          # queued + running addresses, in order
        self._q: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._logins: dict[str, list[float]] = {}
        self._views: "OrderedDict[str, tuple[float, dict]]" = OrderedDict()  # address -> (report time, view data)
        self._xpick_lock, self._views_lock = threading.Lock(), threading.Lock()
        self.worker = threading.Thread(target=self._work, name="utr-queue", daemon=True)
        invites.attach(usage)               # testers created on /admin sign in too
        invites.clock = clock               # paid plans end on this clock
        self.pay = None                     # payments.Payments when UTR_PAY_WALLET is set (crypto checkout)
        self.admin_bot = None               # admin_bot.AdminBot when TELEGRAM_ADMIN_BOT_TOKEN is set
        self.judge = None                   # judge.Judge when UTR_JUDGE_MODEL + ANTHROPIC_API_KEY are set
        self.mailer = None                  # signup.SmtpMailer for email sign-up codes (None: email sign-up off)
        if watch is not None:
            watch.on_waitlist = self.waitlist_telegram  # /start wl_<ref> on the alerts bot
            watch.on_signup = self.telegram_signup      # /start su_<id>: open sign-up (signup.py)
        from .public import PublicStore
        self.public = PublicStore(usage.path)  # retired Today's three: kept only so old /r/<kol> links redirect
        from .sharecard import CardStore
        self.cards = CardStore(usage.path)      # share cards for every saved report (sharecard.py)
        from .xdrafts import XDraftStore
        self.xdrafts = XDraftStore(usage.path)  # X post drafts for the admin bot (xdrafts.py)
        self.runners = None                 # runners.Runners: the daily runner board (admin-only for now)
        self._sherlock_lock = threading.Lock()
        self._runner_wallets: dict[str, dict] = {}

    # --- AI judge (judge.py): a second opinion on possible-band wallets, in the background

    def start_judge(self, judge) -> None:
        self.judge = judge
        judge.on_done = self._judged
        judge.start()

    def _judge_for(self, address: str):
        """The judge for this report, or None: off, or a wallet in the owner's private files (never sent to the
        model API)."""
        if self.judge is None or address in self._excluded():
            return None
        return self.judge

    JUDGE_URGENT_S = 3600   # reports this fresh (a new lookup, a refresh) are judged ahead of the backfill

    def _judge_stamp(self, address: str) -> int:
        return self.judge.store.stamp(address) if self.judge is not None else 0

    def _judged(self, address: str) -> None:
        """New verdicts for a report: its page data is rebuilt when it is next opened (its memo key holds the verdict
        stamp), and its band counts are re-read on the gentle background thread, so list pages (home, /kols, admin)
        never re-score a report inside a request while the judge works through the backfill."""
        with self._views_lock:
            self._views.pop(address, None)
        self._reread_later(address)

    # --- daily runner board (runners.py; admin-only while it's tested)

    RUNNER_WALLETS_EVERY_S = 6 * 3600

    def start_runners(self, runners) -> None:
        """Turn the board on: its wallets join the alerts webhook, their trades feed the board, a scan runs every
        minute. The wallet list is rebuilt from the saved reports every few hours (after nightly refreshes)."""
        self.runners = runners
        if self.watch is not None:   # only KOL main wallets go on the webhook (runners.watch_list, with ceilings)
            self.watch.extra_watch = runners.watch_list
            self.watch.on_trade = runners.on_trade
            self.watch.on_touch = runners.on_touch
            runners.on_watch_change = self.watch.changed
        runners.on_strong = self._on_lead   # an admin-bot ping per new 80+ token + Sherlock's Telegram alerts
        runners.on_three_x = self.lead_3x_draft   # a lead at 3x: a ready-to-post X draft + card in the admin bot
        threading.Thread(target=self._runner_wallets_loop, name="utr-runner-wallets", daemon=True).start()
        runners.start()

    def runner_wallets(self) -> dict[str, dict]:
        return self._runner_wallets

    def build_runner_wallets(self) -> dict[str, dict]:
        """{wallet: {trader, name, role}}: every listed KOL with a saved report (BOARD_ALL_KOLS: every kols/ wallet)
        and the other wallets of the same X handle (role "kol": watched live, capped), and each report's strong side
        wallets (role "side", counted as that KOL: only matched in holder checks, never watched live). Wallets in the
        owner's private files are left out."""
        from .kols import handle_key
        from .runners import BOARD_ALL_KOLS
        db, private = self.kols(), self._excluded()
        out: dict[str, dict] = {}

        def who(address: str) -> dict:
            prof = (db.profile(address) if db is not None else None) or {}
            return {"trader": handle_key(prof.get("handle")) or address, "name": self.kol_name(address) or prof.get("name"),
                    "role": "kol"}
        kols = [w["address"] for w in (self.b.kol_index() or {}).get("wallets", []) if w.get("file")]
        if BOARD_ALL_KOLS and db is not None:
            kols += [a for a in db.rows if a not in kols]
        for a in kols:
            if a in private or not self.kol_name(a):
                continue
            me = who(a)
            out.setdefault(a, me)
            prof = (db.profile(a) if db is not None else None) or {}
            for other in (db.wallets_of(prof.get("handle")) if db is not None and prof.get("handle") else []):
                if other not in private:
                    out.setdefault(other, me)
            rep = self.saved(a)
            if rep is None:
                continue
            try:
                v = self._view(a, rep, keep=False)
            except Exception:  # noqa: BLE001 - a report that won't score: its KOL still counts
                continue
            for x in v.get("ranked", []):
                if x.get("band") == "likely" and not x.get("other_kol") and x["address"] not in private:
                    out.setdefault(x["address"], dict(me, role="side"))
            time.sleep(0.05)
        return out

    def _runner_wallets_loop(self) -> None:
        time.sleep(20)
        while True:
            try:
                got = self.build_runner_wallets()
                if got != self._runner_wallets:
                    self._runner_wallets = got
                    if self.watch is not None:
                        self.watch.changed()
            except Exception as e:  # noqa: BLE001
                import sys
                print(f"runners: wallet list failed: {str(e)[:200]}", file=sys.stderr, flush=True)
            time.sleep(self.RUNNER_WALLETS_EVERY_S)

    # --- Sherlock on Telegram (owner, 2026-12-14): a message for each new lead (= 80+ token, never a score shown) to
    # every user who switched it on and has the alerts bot connected. Opt-in, free; kv "sherlock_tg" = their ids.

    SHERLOCK_SEND_GAP_S = 0.05     # Telegram allows ~30 messages a second to different chats

    def sherlock_tg(self, iid: str) -> dict:
        w = self.watch
        tg = w.telegram if w is not None else None
        return {"configured": tg is not None, "linked": bool(tg and w.store.chat_for(iid)),
                "on": iid in set(self.usage.kv_get("sherlock_tg") or [])}

    def set_sherlock_tg(self, iid: str, on: bool) -> dict:
        with self._sherlock_lock:
            ids = [x for x in (self.usage.kv_get("sherlock_tg") or []) if x != iid] + ([iid] if on else [])
            self.usage.kv_put("sherlock_tg", ids)
        return self.sherlock_tg(iid)

    @staticmethod
    def lead_text(st: dict) -> str:
        """The Telegram message for a new lead: the token, its market cap, the KOLs in (names), the contract.
        No score, no "buy" wording (Sherlock's rules)."""
        from .admin_bot import esc
        f = st.get("first_fdv")
        money = "–" if f is None else (f"${f / 1e6:.1f}M" if f >= 1e6 else f"${f / 1e3:.0f}k" if f >= 1e3 else f"${f:.0f}")
        who = ", ".join(esc(k) for k in json.loads(st.get("kols") or "[]")[:5])
        sym = esc(st.get("symbol") or st["mint"][:6])
        return (f"🔎 <b>Sherlock · new lead</b>\n<b>${sym}</b> · {money} market cap\n"
                + (f"KOL wallets in: {who}\n" if who else "") + f"<code>{esc(st['mint'])}</code>\n"
                "Followed for 24 hours on the board. Not financial advice.")

    def _on_lead(self, st: dict) -> None:
        self.tell_admins("runner_strong", st)
        if self.watch is None or self.watch.telegram is None or not (self.usage.kv_get("sherlock_tg") or []):
            return
        threading.Thread(target=self._send_lead, args=(st,), name="utr-sherlock-tg", daemon=True).start()

    def _send_lead(self, st: dict) -> int:
        """Sends one lead to every subscriber with a chat (on its own thread: the board pass never waits)."""
        w, sent, failed = self.watch, 0, 0
        text = self.lead_text(st)
        buttons = [("📈 Chart", f"https://dexscreener.com/solana/{st['mint']}"), ("🔎 Sherlock", f"{self.site_url()}/runners")]
        for iid in list(self.usage.kv_get("sherlock_tg") or []):
            chat = w.store.chat_for(iid)
            if not chat:
                continue
            try:
                w.telegram.send(chat, text, buttons, html=True)
                sent += 1
            except Exception:  # noqa: BLE001 - one blocked chat must not stop the rest
                failed += 1
            time.sleep(self.SHERLOCK_SEND_GAP_S)
        import sys
        print(f"sherlock: lead ${st.get('symbol') or st['mint'][:6]} sent to {sent} chats ({failed} failed)", file=sys.stderr, flush=True)
        return sent

    def lead_3x_draft(self, st: dict) -> int | None:
        """A Sherlock lead first reached 3x (runners.py `claim_three_x`, on its own thread): a template X draft
        (leadpost.py, checker-gated, no model) + its Case File card to the admin bot, to post by hand. Once per lead,
        at most leadpost.DAILY_CAP a UTC day. Returns the draft id (None: capped or already drafted)."""
        import sys
        from . import leadpost, sharecard
        now = self.clock()
        ref = str(st["id"])
        if self.xdrafts.has("sherlock_3x", ref):
            return None
        if self.xdrafts.count("sherlock_3x", now - now % 86400) >= leadpost.DAILY_CAP:
            print(f"sherlock: ${st.get('symbol')} at 3x, no X draft (daily cap {leadpost.DAILY_CAP})", file=sys.stderr, flush=True)
            return None
        f = leadpost.facts(st)
        d = leadpost.draft(f)
        did = self.xdrafts.add("sherlock_3x", ref, f, d, now)
        png = None
        if not d["errors"] and sharecard.available():
            pic = None
            try:
                got = self.runners.image(st["mint"]) if self.runners is not None else None
                pic = got[0] if got else None
            except Exception:  # noqa: BLE001 - no picture: the card draws the symbol's letter
                pic = None
            try:
                png = leadpost.draw(f, pic)
            except Exception as e:  # noqa: BLE001 - the text still goes out
                print(f"sherlock: 3x card failed: {str(e)[:200]}", file=sys.stderr, flush=True)
        self.tell_admins("lead_3x", self.xdrafts.get(did), png, st["mint"])
        return did

    def runners_data(self, admin: bool = True) -> dict:
        """The board: admins get all of it; everyone else (signed in) only the 80+ calls (`Runners.public_board`)."""
        r = self.runners
        if r is None:
            return {"on": False, "view": "admin" if admin else "user"}
        if not admin:
            return dict(r.public_board(), on=True, view="user")
        return dict(r.latest() or {"updated": None, "hot": [], "volume_only": [], "listings": [], "record": [],
                                   "stats": {}, "errors": dict(r.errors)}, on=True, view="admin",
                    wallets=len(self._runner_wallets))

    # --- payments (payments.py): crypto checkout for the paid plans

    def start_payments(self, pay) -> None:
        """Turn the checkout on: scan the wallet in the background and remind people before a plan ends."""
        self.pay = pay
        threading.Thread(target=pay.loop, args=(self.usage.testers,), name="utr-pay", daemon=True).start()

    def _user_chat(self, iid: str) -> int | None:
        """The user's chat with the alerts bot: the one they connected for alerts, else the Telegram account they
        signed up with (they pressed Start on this bot to sign up, so it may write to them)."""
        w = self.watch
        if w is None or w.telegram is None:
            return None
        return w.store.chat_for(iid) or (self.usage.tester(iid) or {}).get("tg_user")

    def tell_user(self, iid: str, text: str, buttons=()) -> bool:
        """A Telegram message from the alerts bot to the user (False when there's no chat; never raises)."""
        try:
            chat = self._user_chat(iid)
            if chat:
                self.watch.telegram.send(chat, text, list(buttons))
                return True
        except Exception:  # noqa: BLE001
            pass
        return False

    def send_receipt(self, iid: str, r: dict) -> dict:
        """A payment receipt (payments.py) by email when the account has one and mail is set up, and on Telegram
        when the user has a chat with the alerts bot. Returns where it went."""
        from .payments import receipt_html, receipt_text
        site = self.site_url()
        text = receipt_text(r, site)
        out = {"telegram": self.tell_user(iid, text, [("Transaction", f"https://solscan.io/tx/{r['signature']}")]
                                          if r.get("signature") else []), "email": False}
        email = (self.usage.tester(iid) or {}).get("email")
        if email and self.mailer is not None:
            try:
                self.mailer.send(email, f"UnderTheRug receipt: {r['plan']}, {r['months']} month"
                                        f"{'s' if r['months'] > 1 else ''}", text, receipt_html(r, site))
                out["email"] = True
            except Exception:  # noqa: BLE001 - the payment stands; the admin sees no receipt went
                pass
        if not (out["telegram"] or out["email"]):
            self.tell_admins("receipt_undelivered", r)
        return out

    def plan_data(self, inv: Invite) -> dict:
        """The Plan page: the plans, the user's own plan and end date, and the checkout when payments are on."""
        plans = [{"key": p.key, "name": p.name, "usd": p.usd_month, "cents": p.cents_month, "was_cents": p.was_cents, "daily_lookups": p.daily_lookups,
                  "clusters": p.clusters} for p in PLANS.values()]
        base = {"plans": plans, "plan": inv.plan, "admin": inv.admin}
        if self.pay is None:
            return dict(base, pay={"on": False})
        return dict(base, pay=self.pay.offer(inv))

    def tell_admins(self, what: str, *args) -> None:
        """A message for the admin bot (no-op without one; never raises)."""
        bot = self.admin_bot
        if bot is None:
            return
        try:
            getattr(bot, what)(*args)
        except Exception:  # noqa: BLE001 - a message must never break a page or a lookup
            pass

    def start(self) -> "BetaApp":
        self.worker.start()
        threading.Thread(target=self._meter_loop, name="utr-meter", daemon=True).start()
        threading.Thread(target=self._nightly_loop, name="utr-nightly", daemon=True).start()
        threading.Thread(target=self._warm_reports, name="utr-warm", daemon=True).start()
        threading.Thread(target=self._draw_cards, args=(self.CARDS_START_DELAY_S,), name="utr-cards", daemon=True).start()
        return self

    # --- scheduled refreshes: nightly for watched wallets and today's picks, weekly for KOLs people view

    NIGHTLY_HOUR_UTC = 3          # UTR_NIGHTLY_HOUR overrides
    WEEKLY_AGE_H = 7 * 24         # a viewed KOL's report older than this is refreshed
    SKIP_AGE_H = 20               # a report younger than this is left alone
    VIEWED_DAYS = 30

    def nightly_plan(self) -> list[tuple[str, str]]:
        """[(wallet, why)] in order: watched main wallets and today's X pick (nightly), then KOLs on the list that were
        viewed in the last 30 days and whose report is a week old (weekly). Fresh reports are skipped."""
        from .public import day_of
        now = self.clock()
        nightly: dict[str, str] = {}
        if self.watch is not None:
            for a in sorted(self.watch.store.watched_targets()):
                nightly.setdefault(a, "watched")
        pick = self.xpick()
        if pick:
            nightly.setdefault(pick["address"], "X pick")
        viewed = self.usage.viewed_since(day_of(now - self.VIEWED_DAYS * 86400))
        weekly = [w["address"] for w in (self.b.kol_index() or {}).get("wallets", [])
                  if w.get("file") and w["address"] in viewed and w["address"] not in nightly]
        age = self.report_age_h
        out = [(a, why) for a, why in nightly.items() if (age(a) is None or age(a) >= self.SKIP_AGE_H)]
        out += [(a, "weekly") for a in weekly if age(a) is not None and age(a) >= self.WEEKLY_AGE_H]
        return out

    def _queue(self, address: str, refresh: bool) -> Job | None:
        """Queue a lookup that isn't anyone's (scheduled): no allowance charged, not in the lookup log."""
        with self._lock:
            job = self.jobs.get(address)
            if job is not None and job.status in ("queued", "running"):
                return job
            job = Job(address, refresh, Progress(address, self.b.config(), self.names().get(address)))
            self.jobs[address] = job
            self.order.append(address)
            self._q.put(address)
            return job

    def run_nightly(self, timeout_s: float = 3600) -> dict:
        """Refresh everything in the plan, one at a time (each waits for the one before, so people's own lookups
        aren't stuck behind the whole batch). Returns a summary, also kept for /admin and sent to the admin bot."""
        from . import meter
        state = self.__dict__.setdefault("_nightly", {})
        if state.get("running"):
            return state
        plan = self.nightly_plan()
        started = time.time()
        state.clear()
        state.update(running=True, started=int(started), total=len(plan), done=0, failed=[], refreshed=0, calls=0)
        try:
            for address, why in plan:
                job = self._queue(address, refresh=self.saved(address) is not None)
                end = time.monotonic() + timeout_s
                while job.status in ("queued", "running") and time.monotonic() < end:
                    time.sleep(1)
                state["done"] += 1
                if job.status == "done":
                    state["refreshed"] += 1
                    state["calls"] += int((job.report or {}).get("api_calls") or 0)
                else:
                    state["failed"].append({"address": address, "name": self.names().get(address), "error": job.error})
        finally:
            state.update(running=False, finished=int(time.time()), seconds=round(time.time() - started))
            self.usage.kv_put("nightly:last", {k: v for k, v in state.items() if k != "running"})
            self.flush_meter()
            if plan:
                self.tell_admins("nightly_summary", dict(state))
        try:  # today's X pick is fresh now: its draft goes to the admin bot
            self.xpick_draft()
        except Exception as e:  # noqa: BLE001
            import sys
            print(f"x pick draft failed: {str(e)[:160]}", file=sys.stderr)
        return state

    def nightly_status(self) -> dict:
        import os
        try:
            hour = int(os.environ.get("UTR_NIGHTLY_HOUR", self.NIGHTLY_HOUR_UTC)) % 24
        except ValueError:
            hour = self.NIGHTLY_HOUR_UTC
        cur = self.__dict__.get("_nightly") or {}
        return {"hour_utc": hour, "running": bool(cur.get("running")), "progress": cur if cur.get("running") else None,
                "last": self.usage.kv_get("nightly:last"), "planned": len(self.nightly_plan())}

    def _nightly_loop(self) -> None:
        while True:
            time.sleep(60)
            try:
                st = self.nightly_status()
                now = datetime.now(tz=timezone.utc)
                if now.hour == st["hour_utc"] and self.usage.kv_get("nightly:day") != now.strftime("%Y-%m-%d"):
                    self.usage.kv_put("nightly:day", now.strftime("%Y-%m-%d"))
                    self.run_nightly()
            except Exception:  # noqa: BLE001 - try again tomorrow
                pass

    # --- first-seen dates: "New" badges and messages to people watching

    def _linked(self, address: str, rep: dict) -> list[dict]:
        return [x for x in self._view(address, rep)["ranked"]
                if x["band"] in ("likely", "possible") and not x.get("other_kol")]

    def seen_map(self, address: str, rep: dict | None) -> dict:
        """{wallet: {"ts", "new"}} for a report's linked wallets; records a baseline the first time."""
        if rep is None:
            return {}
        fs = self.usage.first_seen(address)
        if not fs:
            created = int((rep.get("cached_result") or {}).get("created_at") or self.clock())
            self.usage.record_seen(address, [(x["address"], x["band"]) for x in self._linked(address, rep)], created)
            fs = self.usage.first_seen(address)
        week = self.clock() - 7 * 86400
        return {w: {"ts": ts, "new": (not base) and ts >= week} for w, (ts, base) in fs.items()}

    def after_lookup(self, address: str) -> None:
        """A lookup or refresh finished: record first-seen dates, and tell people watching this wallet about new
        strongly linked wallets (added to their cluster when its auto-add is on)."""
        rep = self.saved(address)
        if rep is None:
            return
        linked = self._linked(address, rep)
        had = bool(self.usage.first_seen(address))
        new = self.usage.record_seen(address, [(x["address"], x["band"]) for x in linked], int(self.clock()))
        strong_new = [x for x in linked if x["address"] in set(new) and x["band"] == "likely"]
        if not had or not strong_new or self.watch is None:
            return
        tg = self._alerts_bot()
        who = self.names().get(address) or (address[:4] + "…" + address[-4:])
        site = self.watch.site_url
        changed = False
        for cl in self.watch.store.clusters_watching(address):
            added = []
            if cl.get("auto_add"):
                for x in strong_new:
                    if self.watch.store.add_member(cl["id"], x["address"], "strong", via=address):
                        added.append(x["address"])
                changed = changed or bool(added)
            chat = self.watch.store.chat_for(cl["owner"])
            if tg is None or chat is None:
                continue
            lines = [f"🆕 <b>New side wallet{'s' if len(strong_new) > 1 else ''}</b> · {html_esc(cl.get('name') or who)}",
                     f"Strongly linked on-chain to <b>{html_esc(who)}</b>, found on the latest refresh:"]
            for x in strong_new[:5]:
                sig = ", ".join(g["title"] for g in ((x.get("plain") or {}).get("signals") or []) if g.get("points", 0) > 0)[:80]
                lines.append(f"👛 <code>{x['address']}</code>" + (f" ({html_esc(sig)})" if sig else ""))
            lines.append("✅ Added to this cluster." if added else "Open the report to add it to your cluster.")
            try:
                tg.send(chat, "\n".join(lines), buttons=[("🔍 Report", f"{site}/w/{address}")], html=True)
            except Exception:  # noqa: BLE001
                pass
        if changed:
            self.watch.changed()

    # --- API usage (meter.py): saved every minute; a daily summary and spike warning go to the admin bot

    HELIUS_PLAN_CREDITS = 10_000_000   # Developer plan; UTR_HELIUS_MONTHLY_CREDITS overrides
    SPIKE_FACTOR, SPIKE_FLOOR = 3.0, 300_000

    def flush_meter(self) -> None:
        from . import meter
        self.usage.add_api(meter.drain())

    def _meter_loop(self) -> None:
        while True:
            time.sleep(60)
            try:
                self.flush_meter()
                self.check_solscan()
                self._usage_messages()
            except Exception:  # noqa: BLE001 - counting must never take anything down
                pass

    def api_data(self, days: int = 14) -> dict:
        """Calls (and estimated Helius credits) per day for the last `days` days, today, and the month so far."""
        import os
        from . import meter
        now = time.time()  # calls are dated by the real clock (meter.day), not the app's clock
        span = [Usage.day(now - 86400 * i) for i in range(days - 1, -1, -1)]
        month = Usage.day(now)[:8] + "01"
        per: dict[str, dict] = {d: {"day": d, "helius": 0, "credits": 0, "solscan": 0, "cabalspy": 0, "cmc": 0, "kinds": {}}
                                for d in span}
        mtd = ss_mtd = 0
        for r in self.usage.api_usage(min(span[0], month)):
            c = meter.credits(r["provider"], r["kind"], r["n"])
            if r["provider"] == "helius" and r["day"] >= month:
                mtd += c
            if r["provider"] == "solscan" and r["day"] >= month:
                ss_mtd += c
            x = per.get(r["day"])
            if x is None:
                continue
            if r["provider"] == "helius":
                x["helius"] += r["n"]
                x["credits"] += c
                x["kinds"][r["kind"]] = x["kinds"].get(r["kind"], 0) + r["n"]
            elif r["provider"] in x:
                x[r["provider"]] += r["n"]
        try:
            plan = int(os.environ.get("UTR_HELIUS_MONTHLY_CREDITS") or self.HELIUS_PLAN_CREDITS)
        except ValueError:
            plan = self.HELIUS_PLAN_CREDITS
        try:
            ss_plan = int(os.environ.get("UTR_SOLSCAN_MONTHLY_CU") or self.SOLSCAN_PLAN_CU)
        except ValueError:
            ss_plan = self.SOLSCAN_PLAN_CU
        for x in per.values():
            x["solscan_cu"] = meter.credits("solscan", "api", x["solscan"])
        live = self.usage.kv_get("solscan:usage")
        return {"days": [per[d] for d in span], "today": per[span[-1]], "month_credits": mtd, "plan_credits": plan,
                "solscan": {"month_cu": ss_mtd, "plan_cu": ss_plan, "live": live},
                "estimate": "Helius credits are estimated from its published per-call rates."}

    SOLSCAN_LOW = 0.10                    # warn once a day when less than this share of the month's CU is left
    SOLSCAN_PLAN_CU = 20_000_000          # Lite plan; UTR_SOLSCAN_MONTHLY_CU overrides
    SOLSCAN_CHECK_S = 3600                # the real numbers (monitor/usage, 100 CU a check): at most hourly

    def solscan_usage_fetch(self) -> dict | None:
        """Solscan's own CU numbers, or None without a key. Replaced in tests."""
        import os
        from .config import SolscanConfig
        from .sources.solscan import SolscanSource
        key = os.environ.get("SOLSCAN_API_KEY", "").strip()
        if not key:
            return None
        return SolscanSource(SolscanConfig(api_key=key), max_retries=1).usage()

    def check_solscan(self, force: bool = False) -> dict | None:
        """Refresh the saved Solscan CU numbers when they're an hour old (or `force`). Never raises."""
        now = time.time()
        last = self.usage.kv_get("solscan:usage")
        if not force and last and now - last.get("fetched_at", 0) < self.SOLSCAN_CHECK_S:
            return last
        try:
            got = self.solscan_usage_fetch()
        except Exception as e:  # noqa: BLE001 - keep the last good numbers, say why they're stale
            if last:
                last = dict(last, error=str(e)[:160])
                self.usage.kv_put("solscan:usage", last)
            return last
        if got is None:
            return last
        got = dict(got, fetched_at=int(now), error=None)
        self.usage.kv_put("solscan:usage", got)
        return got

    def _usage_messages(self) -> None:
        """Once a day: yesterday's usage to the admin bot. And once a day at most: a warning when today's Helius
        credits pass 3x the last week's daily average (and at least 300k)."""
        if self.admin_bot is None:
            return
        d = self.api_data(8)
        days, today = d["days"], d["days"][-1]
        yday = days[-2]
        if self.usage.kv_get("api:summary_day") != yday["day"]:
            self.usage.kv_put("api:summary_day", yday["day"])
            self.tell_admins("usage_summary", yday, d["month_credits"], d["plan_credits"], d["solscan"])
        L = (d["solscan"].get("live") or {})
        rem, plan_cu = L.get("remaining"), d["solscan"]["plan_cu"]
        if rem is not None and plan_cu and rem < self.SOLSCAN_LOW * plan_cu and self.usage.kv_get("api:ss_low_day") != today["day"]:
            self.usage.kv_put("api:ss_low_day", today["day"])
            self.tell_admins("solscan_low", L, plan_cu)
        prev = [x["credits"] for x in days[:-1]]
        avg = sum(prev) / len(prev) if prev else 0
        if today["credits"] > max(self.SPIKE_FACTOR * avg, self.SPIKE_FLOOR) and self.usage.kv_get("api:spike_day") != today["day"]:
            self.usage.kv_put("api:spike_day", today["day"])
            self.tell_admins("usage_spike", today, avg)

    def funnel(self) -> dict:
        """Where people drop off. Sign-ups (open sign-up): signed up -> opened a report -> ran a lookup -> watched a
        cluster -> got an alert -> came back. Waitlist (closed): joined -> connected Telegram -> invited -> signed in. Testers (everyone
        but admins): -> signed in -> opened a report or ran a lookup -> watched a cluster -> got an alert -> came back
        7+ days after first signing in. Plus where signups came from (referrals)."""
        now = self.clock()
        ms = self.usage.milestones()
        tg_linked: set[str] = set()   # accounts with the alerts bot linked now (G1: the "Telegram linked" step)
        if self.watch is not None:  # record watching and alerts as milestones, so they outlast deleted clusters/alerts
            for owner, c in self.watch.store.owner_counts(0).items():
                if c.get("telegram"):
                    tg_linked.add(owner)
                if c.get("clusters"):
                    self.usage.milestone(owner, "watch", now)
            for owner, ts in self.watch.store.first_alerts().items():
                self.usage.milestone(owner, "alert", ts)
            ms = self.usage.milestones()
        seen = self.usage.seen_all()
        wl = [w for w in self.usage.waitlist() if w["status"] != "removed"]
        testers = [t for t in self.invites.everyone() if not t["admin"]]
        ids = [t["id"] for t in testers]
        has = lambda iid, *kinds: any(k in ms.get(iid, {}) for k in kinds)
        signed = [i for i in ids if has(i, "signin")]
        back = [i for i in signed if (seen.get(i) or 0) - ms[i]["signin"] >= 7 * 86400]
        by_ref: dict[str, dict] = {}
        handle = {w["ref"]: w["x_handle"] for w in wl}
        for w in wl:
            if w["referred_by"] in handle:
                r = by_ref.setdefault(w["referred_by"], {"handle": handle[w["referred_by"]], "joined": 0, "counted": 0})
                r["joined"] += 1
        for w in wl:
            if w["ref"] in by_ref:
                by_ref[w["ref"]]["counted"] = w["counted"]
        signups = [t for t in testers if t["source"] in ("email", "telegram")]
        su_ids = [t["id"] for t in signups]
        by_src: dict[str, dict] = {}   # G1: sign-ups by the ?src= tag they arrived with ("" = none)
        for t in signups:
            r = by_src.setdefault(t.get("src") or "", {"src": t.get("src") or "", "signups": 0, "opened": 0,
                                                         "lookup": 0, "telegram": 0, "today": 0})
            r["signups"] += 1
            r["opened"] += has(t["id"], "view", "lookup")
            r["lookup"] += has(t["id"], "lookup")
            r["telegram"] += t["id"] in tg_linked
            r["today"] += (t.get("created") or 0) >= self._day_start(now)
        return {"signups": [["Signed up", len(su_ids)],
                            ["Opened a report or ran a lookup", sum(1 for i in su_ids if has(i, "view", "lookup"))],
                            ["Ran a lookup", sum(1 for i in su_ids if has(i, "lookup"))],
                            ["Telegram linked", sum(1 for i in su_ids if i in tg_linked)],
                            ["Watched a cluster", sum(1 for i in su_ids if has(i, "watch"))],
                            ["Got an alert", sum(1 for i in su_ids if has(i, "alert"))],
                            ["Came back after 7+ days", sum(1 for i in su_ids if i in back)]],
                "signup_src": sorted(by_src.values(), key=lambda r: (not r["src"], -r["signups"], r["src"])),
                "signup_by": {"telegram": sum(1 for t in signups if t["source"] == "telegram"),
                              "email": sum(1 for t in signups if t["source"] == "email"),
                              "today": self.usage.signups_since(self._day_start(now))},
                "waitlist": [["Joined the waitlist", len(wl)],
                             ["Connected Telegram", sum(1 for w in wl if w.get("tg_chat"))],
                             ["Invited", sum(1 for w in wl if w["status"] == "invited")],
                             ["Signed in", sum(1 for w in wl if w["status"] == "invited" and has(w["tester"], "signin"))]],
                "testers": [["Testers", len(ids)], ["Signed in", len(signed)],
                            ["Opened a report or ran a lookup", sum(1 for i in ids if has(i, "view", "lookup"))],
                            ["Watched a cluster", sum(1 for i in ids if has(i, "watch"))],
                            ["Got an alert", sum(1 for i in ids if has(i, "alert"))],
                            ["Came back after 7+ days", len(back)]],
                "sources": {"referral": sum(1 for w in wl if w["referred_by"] in handle), "direct": sum(1 for w in wl if w["referred_by"] not in handle)},
                "referrers": sorted(by_ref.values(), key=lambda r: (-r["counted"], -r["joined"]))[:5]}

    # --- lookups

    NOT_WALLET_TTL_S = 86_400   # remembered answers of the wallet check (accounts.py), per address
    NOT_WALLET_MAX = 5000

    def not_a_wallet(self, address: str) -> dict | None:
        """Memoized `Backend.not_a_wallet`: a token account, mint, program or pool account is not looked up."""
        now = self.clock()
        memo = self._nw_memo
        hit = memo.get(address)
        if hit is not None and now - hit[0] < self.NOT_WALLET_TTL_S:
            return hit[1]
        out = self.b.not_a_wallet(address)
        if len(memo) >= self.NOT_WALLET_MAX:
            memo.clear()
        memo[address] = (now, out)
        return out

    def request_lookup(self, inv: Invite, address: str, refresh: bool) -> tuple[int, dict]:
        """(http status, body). Charges the allowance only for a new job. Not a wallet (a token account, mint,
        program or pool account): 422 with the reason, and a token account's owner wallet to look up instead."""
        with self._lock:
            job = self.jobs.get(address)
            running = job is not None and job.status in ("queued", "running")
        if not running:
            nw = self.not_a_wallet(address)
            if nw:
                return 422, {"status": "not_wallet", **nw}
        now = self.clock()
        with self._lock:
            job = self.jobs.get(address)
            if job is not None and job.status in ("queued", "running"):
                return 200, {"status": "joined", "position": self._ahead(address)}
            if not refresh:
                rep = self.saved(address)
                if rep is not None and self.b.is_fresh(rep):
                    return 200, {"status": "ready"}
            elif not self._may_refresh(self.saved(address)):  # just looked up: nothing worth paying for yet
                return 200, {"status": "ready", "note": "Updated less than an hour ago."}
            if not self.usage.charge(inv, now):
                return 429, {"status": "limit", "error": f"You've used all {inv.daily_lookups} lookups for today "
                                                          "(resets at midnight UTC). Saved reports stay free to view."}
            job = Job(address, refresh, Progress(address, self.b.config(), self.names().get(address)),
                      charged=[(inv.id, Usage.day(now))])
            self.jobs[address] = job
            self.order.append(address)
            self.usage.log(inv.id, address, "lookup", now)
            self.usage.milestone(inv.id, "lookup", now)
            self._q.put(address)
            return 202, {"status": "queued", "position": self._ahead(address)}

    STREAM_MAX = 300        # open live streams at once: one per signed-in tab, each holds one server thread
    STREAM_MAX_S = 600      # a stream ends after this; the browser reconnects
    STREAM_PING_S = 15      # keep-alive comment interval

    def stream_open(self) -> bool:
        with self._lock:
            n = getattr(self, "_streams", 0)
            if n >= self.STREAM_MAX:
                return False
            self._streams = n + 1
            return True

    def stream_close(self) -> None:
        with self._lock:
            self._streams = max(getattr(self, "_streams", 1) - 1, 0)

    REFRESH_MIN_AGE_S = 3600  # a report younger than this can't be refreshed (no charge, no API calls)

    def _may_refresh(self, rep: dict | None) -> bool:
        age = ((rep or {}).get("cached_result") or {}).get("age_hours")
        return rep is None or age is None or age * 3600 >= self.REFRESH_MIN_AGE_S

    # --- saved clusters and alerts (watch.py)

    def watch_cluster(self, inv: Invite, target: str, auto_add: bool = False, into: int | None = None,
                      name: str | None = None) -> tuple[int, dict]:
        """Save (or refresh) the user's cluster for a looked-up trader: the trader plus every strong side wallet of
        the report as scored now (other KOLs' wallets excluded). Members come from the server, never the browser."""
        if self.watch is None:
            return 404, {"error": "Alerts aren't switched on here."}
        rep = self.saved(target)
        if rep is None:  # the side wallets come from a report: offer the lookup
            return 404, {"error": "Look this wallet up first, then add it.", "lookup": f"/w/{target}"}
        v = self._view(target, rep)
        side = [s["address"] for s in v["ranked"] if s["band"] == "likely" and not s.get("other_kol")]
        from .watch import LimitError
        try:
            st = self.watch.store
            if into is None and name is not None:  # the results popup's "new cluster" with its own name
                into = st.create_cluster(inv.id, admin=inv.admin, limit=inv.clusters, now=int(self.clock()), first=target, name=name,
                                         auto_add=auto_add)
            cid = st.save_cluster(inv.id, target, v.get("name") or self.my_name(inv, target), [(target, "target")] + [(a, "strong") for a in side],
                                  admin=inv.admin, limit=inv.clusters, now=int(self.clock()), auto_add=auto_add if into is None else None, into=into)
        except LimitError as e:
            return 409, {"error": str(e)}
        self.watch.changed()
        return 200, {"id": cid, "members": len(self.watch.store.members(cid)), "added": 1 + len(side)}

    def kol_name(self, address: str) -> str | None:
        """The public name of a listed KOL (your list or CabalSpy), else None."""
        db = self.kols()
        prof = (db.profile(address) if db is not None else None) or {}
        return self.names().get(address) or prof.get("name")

    def my_name(self, inv: Invite | None, address: str) -> str | None:
        """The tester's own name for a wallet that isn't a listed KOL (a KOL keeps its public name)."""
        if inv is None or self.kol_name(address):
            return None
        return self.usage.names_for(inv.id).get(address)

    def name_wallet(self, inv: Invite, address: str, name) -> tuple[int, dict]:
        if not is_valid_address(address):
            return 400, {"error": "That isn't a Solana wallet address."}
        if self.kol_name(address):
            return 409, {"error": "This wallet is a listed KOL: it already has a name."}
        clean = self.usage.set_name(inv.id, address, name if isinstance(name, str) else None, self.clock())
        if self.watch is not None:  # the tester's own clusters show it too
            self.watch.store.relabel(inv.id, address, clean)
        return 200, {"name": clean}

    def cluster_preview(self, address: str, inv: Invite | None = None) -> dict:
        """What the New cluster popup shows for a pick: name, picture, and the side wallets a report would bring."""
        db = self.kols()
        prof = (db.profile(address) if db is not None else None) or {}
        out = {"address": address, "name": self.names().get(address) or prof.get("name") or self.my_name(inv, address),
               "handle": prof.get("handle"),
               "avatar": prof.get("avatar"), "report": False, "side": 0}
        rep = self.saved(address)
        if rep is not None:
            v = self._view(address, rep)
            out.update(report=True, name=out["name"] or v.get("name"),
                       side=sum(1 for s in v["ranked"] if s["band"] == "likely" and not s.get("other_kol")))
        return out

    def create_cluster(self, inv: Invite, body: dict) -> tuple[int, dict]:
        """The New cluster popup: a name, up to 10 picks (KOLs or any wallets; a KOL with a report may bring its
        strong side wallets), and the alert settings. Side wallets always come from the server's reports."""
        from .watch import MAX_KOLS, LimitError
        items = body.get("items") or []
        if not isinstance(items, list) or not items:
            return 400, {"error": "Add at least one KOL or wallet."}
        picks = []
        for it in items[:MAX_KOLS + 1]:
            a = str((it or {}).get("address", "")).strip()
            if not is_valid_address(a):
                return 400, {"error": "That isn't a Solana wallet address."}
            picks.append((a, bool((it or {}).get("side", True))))
        picks = list(dict(picks).items())
        if len(picks) > MAX_KOLS:
            return 400, {"error": f"A cluster holds up to {MAX_KOLS} KOLs or wallets."}
        st = self.watch.store
        try:
            cid = st.create_cluster(inv.id, admin=inv.admin, limit=inv.clusters, now=int(self.clock()), first=picks[0][0], name=body.get("name"),
                                    auto_add=bool(body.get("auto_add")), min_wallets=int(body.get("min_wallets", 2)),
                                    window_min=int(body.get("window_min", 15)), min_sol=float(body.get("min_sol", 0.1)),
                                    meme_only=bool(body.get("meme_only", True)), sells=bool(body.get("sells", False)),
                                    sound=bool(body.get("sound", True)), min_mcap=float(body.get("min_mcap") or 0))
        except LimitError as e:
            return 409, {"error": str(e)}
        for a, with_side in picks:
            p = self.cluster_preview(a, inv)
            side = []
            if p["report"] and with_side:
                v = self._view(a, self.saved(a))
                side = [s["address"] for s in v["ranked"] if s["band"] == "likely" and not s.get("other_kol")]
            st.add_kol(cid, a, p["name"], side)
        self.watch.changed()
        return 200, {"id": cid, "members": len(st.members(cid))}

    def cluster_wallets(self, inv: Invite, cid: int) -> dict | None:
        """A cluster's wallets for the Alerts page: each with why it's there (the KOL, a strong link and its score from
        that KOL's report, or which KOL funded it), plus the ones the owner ruled out."""
        rows = self.watch.store.member_rows(inv.id, cid)
        if rows is None:
            return None
        mine = self.usage.names_for(inv.id)
        kol_of = {m["address"]: m["label"] for m in rows["members"] if m["role"] == "target"}
        scores: dict = {}
        for k in kol_of:
            rep = self.saved(k)
            if rep is not None:
                scores[k] = {x["address"]: (x["score"], x["band"]) for x in self._view(k, rep)["ranked"]}

        def info(m):
            a = m["address"]
            sc = scores.get(m.get("via") or "", {}).get(a)
            return {"address": a, "role": m["role"], "via": m.get("via"),
                    "via_name": kol_of.get(m.get("via")) or self.kol_name(m.get("via") or "") or mine.get(m.get("via") or ""),
                    "name": (m.get("label") if m["role"] == "target" else None) or self.kol_name(a) or mine.get(a),
                    "score": sc[0] if sc else None, "band": sc[1] if sc else None}
        return {"members": [info(m) for m in rows["members"]], "excluded": [info(m) for m in rows["excluded"]]}

    def watch_state(self, inv: Invite, target: str) -> dict | None:
        if self.watch is None:
            return None
        st = self.watch.store
        c = st.cluster_of(inv.id, target)
        return {"watching": c is not None, "id": c and c["id"],
                "clusters": [{"id": x["id"], "name": x["name"], "n": x["n_members"],
                              "has": any(k["address"] == target for k in x["kols"])} for x in st.clusters_for(inv.id)],
                "limit": inv.clusters}

    def alerts_data(self, inv: Invite, page: int = 1) -> dict:
        from .watch import ALERTS_PER_PAGE, KEEP_ALERT_DAYS
        st = self.watch.store
        tg = self.watch.telegram
        clusters = st.clusters_for(inv.id)
        total = st.count_alerts(inv.id)
        pages = max(1, -(-total // ALERTS_PER_PAGE))
        page = min(max(int(page), 1), pages)
        return {"clusters": clusters, "alerts": st.alerts_for(inv.id, ALERTS_PER_PAGE, (page - 1) * ALERTS_PER_PAGE),
                "page": page, "pages": pages, "total": total, "keep_days": KEEP_ALERT_DAYS,
                "limit": inv.clusters,
                "muted": [c["id"] for c in clusters if not c.get("sound", 1)],
                "telegram": {"configured": tg is not None, "linked": st.chat_for(inv.id) is not None,
                             "bot": tg.username if tg else None},
                "live": bool(self.watch.webhooks and self.watch.public_url and self.watch.hook_secret),
                "status": dict(self.watch.status, webhook_id=st.get_meta("webhook_id"), stats=dict(self.watch.stats),
                               delays=self.watch.delays(), guard=self.watch.guard_status())
                if inv.admin else None}

    def _ahead(self, address: str) -> int:
        return self.order.index(address) if address in self.order else 0

    def _work(self) -> None:
        while True:
            address = self._q.get()
            job = self.jobs[address]
            job.status = "running"
            try:
                if hasattr(self.b, "match"):  # name and picture from the saved KOL list (no API call) before the scan
                    job.progress.matched(*self.b.match(address))
                job.report = self.b.lookup(address, job.refresh, job.progress)
                job.finished_at = self.clock()
                job.status = "done"
                self.__dict__.setdefault("_bands", {}).pop(address, None)  # the home card shows the new counts
                self._maybe_list(address, job.report)
                job.progress.finish()
                try:
                    self.after_lookup(address)
                except Exception:  # noqa: BLE001 - dates and messages must never fail a lookup
                    pass
                self.card(address)   # the share card: drawn now, or redrawn when what it shows changed
            except Exception as e:  # noqa: BLE001 - one failed lookup must not stop the queue
                job.status, job.error = "error", f"{type(e).__name__}: {e}"
                import sys
                import traceback
                print(f"lookup failed: {address}{' (refresh)' if job.refresh else ''}: {job.error}", file=sys.stderr)
                traceback.print_exc(file=sys.stderr)  # the server log (journalctl -u undertherug) keeps the cause
                self.tell_admins("lookup_failed", self.names().get(address) or address, job.error, job.refresh)
                job.progress.finish(error=job.error)
                for iid, day in job.charged:
                    self.usage.refund(iid, day)
            finally:
                with self._lock:
                    if address in self.order:
                        self.order.remove(address)
                self._q.task_done()

    def kols(self):
        from .kols import default_db
        return default_db()

    def names(self) -> dict:
        """Wallet -> display name: your KOL list first, then CabalSpy's public labels."""
        db = self.kols()
        out = dict(db.names()) if db is not None else {}
        out.update({w["address"]: w["name"] for w in (self.b.kol_index() or {}).get("wallets", []) if w.get("name")})
        return out

    def find(self, q: str) -> str | None:
        """A KOL name or @handle -> wallet (exact, then a unique prefix), from the list and CabalSpy."""
        q = q.strip().lower()
        if not q:
            return None
        pairs = [(n.lower(), a) for a, n in self.names().items()]
        db = self.kols()
        if db is not None:
            pairs += [(n.lower(), a) for n, a in db.search_index() if n.startswith("@")]
        exact = {a for n, a in pairs if n == q or n == "@" + q.lstrip("@")}
        if len(exact) == 1:
            return exact.pop()
        pre = {a for n, a in pairs if n.startswith(q)}
        return pre.pop() if len(pre) == 1 else None

    def find_trader(self, q: str) -> str | None:
        """A name or @handle that matches several wallets of one trader (same X handle) -> that handle, else None."""
        from .kols import handle_key
        q = q.strip().lower()
        db = self.kols()
        if not q or db is None:
            return None
        pairs = [(n.lower(), a) for n, a in db.search_index()]
        for hits in ({a for n, a in pairs if n == q or n == "@" + q.lstrip("@")}, {a for n, a in pairs if n.startswith(q)}):
            keys = {handle_key((db.get(a) or {}).get("handle")) for a in hits}
            if len(hits) > 1 and len(keys) == 1 and None not in keys:
                return (db.get(next(iter(hits))) or {}).get("handle")
            if hits:
                return None
        return None

    def trader(self, handle: str) -> dict | None:
        """The trader view: one X handle's listed wallets, each with its report's strong / possible counts (None
        when it hasn't been looked up). Every wallet keeps its own report at /w/<address>."""
        db = self.kols()
        t = db.trader(handle) if db is not None else None
        if t is None:
            return None
        listed = {w["address"] for w in (self.b.kol_index() or {}).get("wallets", []) if w.get("file")}
        names = self.names()
        for w in t["wallets"]:
            a = w["address"]
            w["name"] = names.get(a) or w["name"]
            w["bands"] = self.card_bands(a) if a in listed or self._has_result(a) else None
        return t

    def suggest(self, q: str, limit: int = 8, inv: Invite | None = None) -> list[dict]:
        """Search-box suggestions: the tester's own named wallets first, then KOLs by name, @handle or address prefix,
        from CabalSpy's list and your KOL list. Only reads local data; nothing is looked up."""
        db = self.kols()
        ql = q.strip().lower().lstrip("@")
        mine = []
        if inv is not None and ql:
            for a, n in sorted(self.usage.names_for(inv.id).items(), key=lambda x: x[1].lower()):
                if (ql in n.lower() or a.lower().startswith(ql)) and not self.kol_name(a):
                    mine.append({"address": a, "name": n, "handle": None, "avatar": None, "mine": True})
        out = mine[:limit] + [r for r in (db.search(q, limit) if db is not None else []) if r["address"] not in {m["address"] for m in mine}]
        out = out[:limit]
        seen = {r["address"] for r in out} | {w["address"] for r in out for w in r.get("wallets", [])}
        if ql and len(out) < limit:  # KOLs on your own list that CabalSpy doesn't have
            for a, n in sorted(self.names().items(), key=lambda x: x[1].lower()):
                if a not in seen and ql in n.lower():
                    out.append({"address": a, "name": n, "handle": None, "avatar": None})
                    if len(out) >= limit:
                        break
        return out

    def landing_demo(self) -> tuple[list, dict, dict | None]:
        """The public page's map: a real KOL lookup with every linked wallet's address replaced by an opaque id,
        so who is linked to whom is not published. With UTR_SHOWCASE set (a wallet whose lookup has been run),
        that lookup is used, shown as "A Top KOL" with a blurred stand-in (never the real name or picture); else the first KOL in
        the list, unnamed. Cached for 10 minutes. Returns (points, counts, showcase profile or None)."""
        import os
        now = self.clock()
        hit = getattr(self, "_demo", None)
        if hit and now - hit[0] < 600:
            return hit[1], hit[2], hit[3]
        pts, counts, show = [], {}, None
        try:
            from .view import build_view
            pick = os.environ.get("UTR_SHOWCASE", "").strip()
            wallets = [{"address": pick, "file": True}] if is_valid_address(pick) else []
            wallets += (self.b.kol_index() or {}).get("wallets", [])
            for w in wallets:
                rep = self.saved(w["address"]) if w.get("file") else None
                if rep is None:
                    continue
                d = build_view(rep, self.b.scoring(), kols=self.kols(), judge=self._judge_for(w["address"]))
                if w["address"] == pick:  # unnamed; his real photo, lightly blurred, under a URL without his address
                    show = {"name": "A Top KOL", "anon": True}
                    if self.showcase_avatar() is not None:
                        show["photo"] = "/showcase-avatar"
                mine = [x for x in d["ranked"] if not x.get("other_kol")]  # other KOLs aren't side wallets
                for i, s in enumerate(x for x in mine if x["band"] != "weak"):
                    if i >= 40:
                        break
                    p = dict(s["map"], a=f"w{i}")
                    p.pop("kol", None); p.pop("kav", None)  # anonymous dots: no names on the public page
                    pts.append(p)
                counts = {"likely": sum(1 for x in mine if x["band"] == "likely"),
                          "possible": sum(1 for x in mine if x["band"] == "possible"), "n": d["summary"]["n_candidates"]}
                break
        except Exception:  # noqa: BLE001 - the landing page must load even if a report is unreadable
            pts, counts, show = [], {}, None
        self._demo = (now, pts, counts, show)
        return pts, counts, show

    def tx_count(self) -> int | None:
        """Transactions in the history cache: the landing page's live 'analysed' counter (refreshed every 10 min)."""
        now = self.clock()
        hit = getattr(self, "_txc", None)
        if hit and now - hit[0] < 600:
            return hit[1]
        n = None
        try:
            cache = getattr(self.b, "cache", None)
            n = cache.stats()["txs"] if cache is not None else None
        except Exception:  # noqa: BLE001 - a counter must never break the landing page
            n = None
        self._txc = (now, n)
        return n

    def _maybe_list(self, address: str, rep: dict | None) -> bool:
        """A wallet CabalSpy lists as a KOL goes on the KOL list once it has a report. Never raises."""
        if rep is None or not hasattr(self.b, "save_kol"):
            return False
        try:
            db = self.kols()
            row = db.get(address) if db is not None else None
            if not row or row.get("type") not in (None, "kol"):
                return False
            ix = self.b.kol_index() or {}
            if any(w["address"] == address and w.get("file") for w in ix.get("wallets", [])) and \
                    (rep.get("cached_result") or {}).get("age_hours", 0) > 0.05:
                return False  # already listed; only a fresh lookup refreshes its row
            with self._lock:
                return self.b.save_kol(address, self.names().get(address) or row.get("name"), rep)
        except Exception:  # noqa: BLE001 - listing is a convenience; it must never break a lookup or a page
            return False

    FACES = 84

    def faces(self, day: str | None = None) -> list[dict]:
        """The landing page's wall of KOL faces: a fresh random sample of KOLs with pictures each UTC day, served
        as /face/<yyyymmdd>/<n>.<ext> so no wallet address reaches the page. The URL names the day and the
        picture's type, so it never changes meaning: Cloudflare caches it (it caches by image extension) and
        browsers keep it a day. [{"n": 0, "name": "...", "src": "/face/20261214/0.png"}, ...]"""
        import random
        day = day or datetime.fromtimestamp(self.clock(), tz=timezone.utc).strftime("%Y%m%d")
        memo = getattr(self, "_faces", None)
        if not isinstance(memo, dict):
            memo = self._faces = {}
        if day in memo:
            return memo[day][1]
        db = self.kols()
        rows = sorted((r for r in (db.rows.values() if db is not None else ()) if r.get("avatar") and r.get("name")),
                      key=lambda r: r["address"])
        pick = random.Random(f"{day[:4]}-{day[4:6]}-{day[6:]}").sample(rows, min(self.FACES, len(rows)))  # same daily pick as before
        files = [r["avatar"] for r in pick]
        public = [{"n": i, "name": r["name"], "src": f"/face/{day}/{i}.{r['avatar'].rsplit('.', 1)[-1]}"}
                  for i, r in enumerate(pick)]
        for old in sorted(memo)[:-2]:  # keep today and yesterday (a page opened just before midnight)
            memo.pop(old, None)
        memo[day] = (files, public)
        return public

    def face(self, path: str) -> tuple[bytes, str] | None:
        """/face/<n> (today's pick; pages from before the dated URLs) or /face/<yyyymmdd>/<n>.<ext> (that day's
        pick: today or yesterday only, and the extension must match the file)."""
        import re
        m = re.fullmatch(r"(?:(\d{8})/)?(\d{1,3})(?:\.(png|jpg|gif|webp))?", path)
        if not m or bool(m.group(1)) != bool(m.group(3)):
            return None
        today = self.clock()
        days = [datetime.fromtimestamp(today - k * 86400, tz=timezone.utc).strftime("%Y%m%d") for k in (0, 1)]
        day = m.group(1) or days[0]
        if day not in days:
            return None
        self.faces(day)
        files = self._faces[day][0]
        db = self.kols()
        i = int(m.group(2))
        if db is None or i >= len(files) or (m.group(3) and not files[i].endswith("." + m.group(3))):
            return None
        return db.avatar_file(files[i])

    def showcase_avatar(self) -> tuple[bytes, str] | None:
        """The UTR_SHOWCASE wallet's picture, for the landing page's blurred teaser."""
        import os
        pick = os.environ.get("UTR_SHOWCASE", "").strip()
        db = self.kols()
        r = db.get(pick) if (db is not None and is_valid_address(pick)) else None
        return db.avatar_file(r["avatar"]) if r and r.get("avatar") else None

    def progress(self, address: str, since: int | None = None) -> dict | None:
        job = self.jobs.get(address)
        if job is None:
            return None
        snap = job.progress.snapshot(since=since)
        snap["queued"] = job.status == "queued"
        snap["ahead"] = self._ahead(address) if job.status == "queued" else 0
        return snap

    def saved(self, address: str) -> dict | None:
        """Newest report: the backend's (cache or KOL folder), else the one this app's last lookup produced."""
        rep = self.b.saved(address)
        job = self.jobs.get(address)
        if job is not None and job.report is not None:
            mine = dict(job.report, cached_result={"created_at": int(job.finished_at),
                                                   "age_hours": round((self.clock() - job.finished_at) / 3600, 2)})
            if rep is None or (rep.get("cached_result") or {}).get("created_at", 0) < int(job.finished_at):
                rep = mine
        return rep

    def view_data(self, inv: Invite, address: str) -> dict | None:
        rep = self.saved(address)
        if rep is None:
            return None
        ix = self.b.kol_index() or {}
        if not any(w["address"] == address and w.get("file") for w in ix.get("wallets", [])):
            self._maybe_list(address, rep)   # a KOL looked up before this existed (or via the CLI) joins the list now
        data = dict(self._view(address, rep))
        left = self.allowance(inv)
        data["back"] = "/"
        data["refresh"] = {"stale": not self.b.is_fresh(rep), "left": left, "can": self._may_refresh(rep),
                           "age_hours": (rep.get("cached_result") or {}).get("age_hours")}
        data["watch"] = self.watch_state(inv, address)
        data["kol"] = bool(self.kol_name(address))
        data["my_name"] = self.my_name(inv, address)  # only this tester sees it
        data["first_seen"] = self.seen_map(address, rep)
        self.usage.viewed(address, self.clock())
        return data

    VIEWS_KEPT = 120     # scored pages kept in memory (public pages can be opened for any saved report)

    def _view(self, address: str, rep: dict, keep: bool = True) -> dict:
        """The scored page data for a saved report, cached until the report changes. The results page and the KOL
        cards both read it, so their counts always agree."""
        from .view import build_view
        created = ((rep.get("cached_result") or {}).get("created_at", 0), self._judge_stamp(address))
        hit = self._views.get(address)
        if hit is None or hit[0] != created:
            names = {w["address"]: w["name"] for w in (self.b.kol_index() or {}).get("wallets", []) if w.get("name")}
            hit = (created, build_view(rep, self.b.scoring(), {a: n for a, n in names.items() if a == address},
                                       kols=self.kols(), judge=self._judge_for(address),
                                       judge_urgent=self.clock() - (created[0] or 0) < self.JUDGE_URGENT_S))
            if not keep:
                return hit[1]
        with self._views_lock:
            self._views[address] = hit
            self._views.move_to_end(address)
            while len(self._views) > self.VIEWS_KEPT:
                self._views.popitem(last=False)
        return hit[1]

    # CabalSpy leaderboard: fetched only when someone opens the page, then kept this long (each fetch costs 10
    # CabalSpy credits; at most ~14 fetches a day with these, well inside the free plan's 10,000 a month)
    LEADERBOARD_TTL_S = {"1d": 3 * 3600, "7d": 6 * 3600, "30d": 12 * 3600}

    def _board(self, period: str) -> dict:
        """The cached CabalSpy board for a period: {period, rows, fetched_at, error}; fetched_at None when there is
        none and the fetch failed."""
        now = self.clock()
        cache = self.__dict__.setdefault("_lb", {})
        with self._lock:
            hit = cache.get(period)
        if hit is None:  # after a restart: the last good board, saved (CabalSpy may be out of credits)
            hit = self.usage.kv_get(f"leaderboard:{period}")
            if hit is not None:
                hit = dict(hit, error=None)
        fresh = hit is not None and now - hit["fetched_at"] < self.LEADERBOARD_TTL_S.get(period, 3600)
        if not fresh:
            try:
                rows = self.b.leaderboard(period)
                hit = {"period": period, "rows": rows, "fetched_at": now, "error": None}
                self.usage.kv_put(f"leaderboard:{period}", hit)
            except Exception as e:  # noqa: BLE001 - keep showing the last good board, say it's stale
                if hit is None:
                    return {"period": period, "rows": [], "fetched_at": None, "error": str(e)[:200]}
                hit = dict(hit, error=str(e)[:200])
            with self._lock:
                cache[period] = hit
        return hit

    def leaderboard(self, period: str) -> dict:
        """{period, rows, fetched_at, error, total}: every KOL wallet that traded in the period (a few hundred, small),
        best realized PnL first, each with its saved-report counts if we have a report. The page sorts and shows 100."""
        hit = self._board(period)
        if hit["fetched_at"] is None:
            return {"period": period, "rows": [], "fetched_at": None, "error": hit["error"]}
        db = self.kols()
        listed = {w["address"] for w in (self.b.kol_index() or {}).get("wallets", []) if w.get("file")}
        top = sorted(hit["rows"], key=lambda r: -(r["pnl_usd"] if r["pnl_usd"] is not None else -1e18))
        out = []
        for r in top:
            r = dict(r)
            prof = db.profile(r["address"]) if db is not None else None
            r["avatar"] = (prof or {}).get("avatar")
            r["bands"] = self.card_bands(r["address"]) if r["address"] in listed or self._has_result(r["address"]) else None
            out.append(r)
        return {"period": period, "rows": out, "fetched_at": hit["fetched_at"], "error": hit["error"],
                "total": len(hit["rows"])}

    def _has_result(self, address: str) -> bool:
        cache = getattr(self.b, "cache", None)
        if cache is None:
            return False
        try:
            from .refresh import config_key
            return cache.result(address, config_key(self.b.config()), max_age_s=10 ** 10, now=self.clock()) is not None
        except Exception:  # noqa: BLE001
            return False

    BANDS_TTL_S = 300    # without a version stamp (test backends): counts re-read at most this often per wallet
    INFO_MAX_S = 3600    # with one: re-read anyway after an hour (known identities can change the counts)

    def _info_ver(self, address: str):
        ver_fn = getattr(self.b, "saved_version", None)
        job = self.jobs.get(address)
        return ver_fn, (ver_fn(address) if ver_fn else None, job.finished_at if job is not None and job.report is not None else None) + (
                        (0,) if self.judge is not None else ())   # same shape as the memos saved on 2026-12-10;
        # new verdicts refresh the counts in the background (_judged), never by missing the memo inside a request

    def report_info(self, address: str) -> dict | None:
        """{"bands": strong/possible counts as its results page shows them, "created_at": report time}, or None
        without a report. Memoized per wallet and keyed by the report's version stamp, so pages that list many
        KOLs (/admin, leaderboard, home, nightly plan) don't decompress and parse every report on each request:
        that held the GIL for seconds and stalled every other request.
        The memo is also saved in the usage DB (kv "rinfo:<address>"), so a restart (every deploy) starts warm
        instead of re-parsing every report inside the first page request; and an entry older than INFO_MAX_S with
        an unchanged report is served as is and re-read in the background, never inside a request."""
        m = self.__dict__.setdefault("_bands", {})
        ver_fn, ver = self._info_ver(address)
        hit = m.get(address)
        now = time.monotonic()
        if hit is not None and (not ver_fn or hit[1] == ver):
            if now - hit[0] < (self.INFO_MAX_S if ver_fn else self.BANDS_TTL_S):
                return hit[2]
            if ver_fn:  # same report, just old: answer now, re-read later
                self._reread_later(address)
                return hit[2]
        if hit is None and ver_fn:
            d = self.usage.kv_get("rinfo:" + address)
            if isinstance(d, dict) and d.get("ver") == list(ver):
                m[address] = (now, ver, d.get("info"))
                return d.get("info")
        return self._read_info(address, ver_fn, ver)

    def _read_info(self, address: str, ver_fn, ver) -> dict | None:
        info = None
        try:
            rep = self.saved(address)
            if rep is not None:
                info = {"bands": self._view(address, rep)["summary"]["side_bands"],
                        "created_at": (rep.get("cached_result") or {}).get("created_at")}
        except Exception:  # noqa: BLE001 - a bad report must not break a page
            info = None
        self.__dict__.setdefault("_bands", {})[address] = (time.monotonic(), ver, info)
        if ver_fn:
            try:
                self.usage.kv_put("rinfo:" + address, {"ver": list(ver), "info": info})
            except Exception:  # noqa: BLE001
                pass
        return info

    def _reread_later(self, address: str) -> None:
        """Queue an old memo entry for a gentle background re-read (one thread, pausing between reports)."""
        with self._lock:
            pend = self.__dict__.setdefault("_reread", [])
            if address in pend:
                return
            pend.append(address)
            if self.__dict__.get("_reread_on"):
                return
            self._reread_on = True
        threading.Thread(target=self._reread_loop, name="utr-reread", daemon=True).start()

    def _reread_loop(self) -> None:
        while True:
            with self._lock:
                pend = self.__dict__.get("_reread") or []
                if not pend:
                    self._reread_on = False
                    return
                a = pend.pop(0)
            t0 = time.monotonic()
            ver_fn, ver = self._info_ver(a)
            self._read_info(a, ver_fn, ver)
            time.sleep(max(0.05, 2 * (time.monotonic() - t0)))  # pages get at least two thirds of the time

    def card_bands(self, address: str, memo: bool = False) -> dict | None:
        """A KOL card's strong / possible counts: the same numbers its results page shows (see report_info)."""
        info = self.report_info(address)
        return info["bands"] if info else None

    def report_age_h(self, address: str) -> float | None:
        info = self.report_info(address)
        t = (info or {}).get("created_at")
        return round((self.clock() - t) / 3600, 2) if t else None

    def _warm_reports(self) -> None:
        """After a start: fill the report memo for every listed KOL in the background, a little at a time, so the
        first /admin or leaderboard load isn't the one paying for it."""
        time.sleep(5)
        for w in list((self.b.kol_index() or {}).get("wallets", [])):
            if w.get("file"):
                t0 = time.monotonic()
                self.report_info(w["address"])   # usually from the saved memo: no parsing
                time.sleep(max(0.05, 2 * (time.monotonic() - t0)))  # a report that had to be parsed: pause longer

    # --- home page: KOL cards and saved wallets, sorted and paged on the server (1000+ KOLs)

    HOME_KOLS_PER = 24
    HOME_SAVED_PER = 20
    HOME_SORTS = ("strong", "pnl", "az")
    HOME_PNL_PERIOD = "30d"   # PnL sort: realized PnL on CabalSpy's 30-day board (the leaderboard's cache)

    def _home_groups(self, public: bool = False) -> list[list[dict]]:
        """Every listed KOL with a report, as one group per trader (same X handle), each wallet a card row. `public`
        (the signed-out /kols page) leaves out wallets in the owner's private files."""
        from .kols import group_by_handle
        ix = self.b.kol_index() or {"wallets": []}
        db = self.kols()
        excl = self._excluded() if public else set()
        rows = []
        for w in ix.get("wallets", []):
            if not w.get("file") or w["address"] in excl:
                continue
            k = {key: w.get(key) for key in ("address", "name", "bands", "top_score", "status")}
            k["bands"] = self.card_bands(w["address"], memo=True) or k["bands"]  # as scored now, like its results page
            prof = db.profile(w["address"]) if db is not None else None
            if prof:
                k["name"] = k["name"] or prof["name"]
                k["avatar"], k["handle"] = prof["avatar"], prof["handle"]
            rows.append(k)
        return group_by_handle(rows)

    def _pnl_map(self) -> dict[str, float]:
        try:
            hit = self._board(self.HOME_PNL_PERIOD)
        except Exception:  # noqa: BLE001 - no PnL: every card sorts last, in name order
            return {}
        return {r["address"]: r["pnl_usd"] for r in hit.get("rows") or [] if r.get("pnl_usd") is not None}

    def home_kols(self, sort: str = "strong", page: int = 1, public: bool = False) -> dict:
        """One page of KOL cards: {groups: [[wallet, ...], ...], sort, page, pages, total}. A trader with several
        wallets is one group and is never split across pages. Sorts: strong (most strong links, then possible, then
        name), pnl (realized 30-day PnL, KOLs without one last), az (name)."""
        sort = sort if sort in self.HOME_SORTS else "strong"
        groups = self._home_groups(public)

        def name(g):
            n = [r["name"] for r in g if r.get("name")]
            return (max(n, key=n.count) if n else ("@" + g[0]["handle"] if g[0].get("handle") else g[0]["address"])).lower()

        def total(g, key):
            return sum(((r.get("bands") or {}).get(key) or 0) for r in g)

        if sort == "strong":
            groups.sort(key=lambda g: (-total(g, "likely"), -total(g, "possible"), name(g)))
        elif sort == "az":
            groups.sort(key=name)
        else:
            pnl = self._pnl_map()
            for g in groups:
                for r in g:
                    r["pnl_usd"] = pnl.get(r["address"])

            def key(g):
                vals = [r["pnl_usd"] for r in g if r.get("pnl_usd") is not None]
                return (0, -sum(vals), name(g)) if vals else (1, 0, name(g))
            groups.sort(key=key)
        return {"sort": sort, **_page(groups, page, self.HOME_KOLS_PER, "groups")}

    def home_saved(self, inv: Invite, page: int = 1) -> dict:
        """One page of the tester's own named wallets (not listed KOLs), A-Z: {saved, page, pages, total}."""
        db = self.kols()
        public = set(self.names()) | (set(db.names()) if db is not None else set())
        rows = sorted(({"address": a, "name": n} for a, n in self.usage.names_for(inv.id).items() if a not in public),
                      key=lambda x: (x["name"].lower(), x["address"]))
        return _page(rows, page, self.HOME_SAVED_PER, "saved")

    # --- admin (/admin): activity and testers

    MAX_DAILY = 100

    def admin_data(self, inv: Invite | None = None) -> dict:
        self.flush_meter()
        now = self.clock()
        act = self.usage.activity(now)
        w = self.watch.store.owner_counts(int(now) - 86400) if self.watch is not None else {}
        people = self.invites.everyone()
        names = {p["id"]: p["name"] for p in people}
        kols = self.names()   # public KOL names only: testers' private wallet names stay private
        testers = []
        for p in people:
            a, c = act["per"].get(p["id"], {}), w.get(p["id"], {})
            testers.append(dict(p, today=a.get("today", 0), week=a.get("week", 0), total=a.get("total", 0),
                                last_lookup=a.get("last_lookup"), seen=a.get("seen"), clusters=c.get("clusters", 0),
                                alerts_24h=c.get("alerts_24h", 0), telegram=bool(c.get("telegram"))))
        testers.sort(key=lambda t: (t["disabled"], -(t["seen"] or 0), t["name"].lower()))
        with self._lock:
            queue_now = [{"address": a, "name": kols.get(a), "status": self.jobs[a].status} for a in self.order if a in self.jobs]
        active = [t for t in testers if not t["disabled"]]
        return {"now": int(now),
                "summary": {"testers": len(active), "seen_24h": sum(1 for t in active if (t["seen"] or 0) >= now - 86400),
                            "today": sum(t["today"] for t in testers), "week": sum(t["week"] for t in testers),
                            "clusters": sum(t["clusters"] for t in testers), "alerts_24h": sum(t["alerts_24h"] for t in testers),
                            "telegram": sum(1 for t in testers if t["telegram"]), "queue": len(queue_now),
                            "waitlist": self.usage.waitlist_waiting(),
                            "signups_today": self.usage.signups_since(self._day_start(now)),
                            "signups": sum(1 for t in testers if t["source"] in ("email", "telegram"))},
                "testers": testers, "daily": act["daily"], "queue": queue_now,
                "plans": [{"key": p.key, "name": p.name, "daily_lookups": p.daily_lookups, "clusters": p.clusters}
                          for p in PLANS.values()],
                "log": [dict(r, who=names.get(r["invite"], r["invite"]), name=kols.get(r["address"])) for r in act["log"]],
                "alerts_on": self.watch is not None,
                "alerts_guard": self.watch.guard_status() if self.watch is not None else None,
                "waitlist": self.usage.waitlist(),
                "xpick": self.xpick_admin(),
                "cards": self.cards.stats(),
                "x": self.x_admin(),
                "buildlog": self.buildlog_status(),
                "jabs": self.jab_status(),
                "funnel": self.funnel(),
                "public_views": self.public_views_data(),
                "payments": self.pay.admin_data() if self.pay is not None else {"on": False},
                "nightly": self.nightly_status(),
                "api": self.api_data(),
                "bot": {"configured": self.admin_bot is not None,
                        "username": getattr(getattr(self.admin_bot, "tg", None), "username", None),
                        "status": getattr(self.admin_bot, "status", None),
                        "linked": bool(inv is not None and self.admin_bot is not None and self.admin_bot.chats(inv.id))}}

    def _clean_daily(self, v) -> int:
        n = int(v)
        if not 0 <= n <= self.MAX_DAILY:
            raise ValueError(f"Daily lookups must be between 0 and {self.MAX_DAILY}.")
        return n

    def _daily_for(self, plan: str, v) -> int | None:
        """An admin's lookups-a-day for a tester on `plan`: None (follow the plan) when empty or the plan's own number."""
        if v is None or v == "":
            return None
        n = self._clean_daily(v)
        return None if n == plan_of(plan).daily_lookups else n

    @staticmethod
    def _daily_error(e: Exception) -> str:
        msg = str(e) if isinstance(e, ValueError) else ""
        return msg if "between" in msg or msg.startswith("Plan ") else "Daily lookups must be a number."

    def admin_create(self, body: dict) -> tuple[int, dict]:
        from .watch import clean_cluster_name
        name = clean_cluster_name(body.get("name"))
        if not name:
            return 400, {"error": "Give the tester a name."}
        try:
            plan = clean_plan(body.get("plan") or DEFAULT_PLAN)
            daily = self._daily_for(plan, body.get("daily_lookups"))
        except (TypeError, ValueError) as e:
            return 400, {"error": self._daily_error(e)}
        iid, code = self.usage.add_tester(name, daily, self.clock(), plan)
        return 200, {"id": iid, "code": code}

    def admin_update(self, body: dict) -> tuple[int, dict]:
        from .watch import clean_cluster_name
        iid = str(body.get("id", ""))
        t = next((p for p in self.invites.everyone() if p["id"] == iid), None)
        if t is None:
            return 404, {"error": "No such tester."}
        if t["admin"]:
            return 400, {"error": "Admins are managed in beta.local.toml."}
        kw = {}
        if "name" in body:
            kw["name"] = clean_cluster_name(body.get("name"))
            if not kw["name"]:
                return 400, {"error": "The name can't be empty."}
        try:
            if "plan" in body:
                kw["plan"] = clean_plan(body.get("plan"))
            if "daily_lookups" in body:  # the plan's own number is stored as "follow the plan"
                kw["daily_lookups"] = self._daily_for(kw.get("plan") or t["plan"], body.get("daily_lookups"))
        except (TypeError, ValueError) as e:
            return 400, {"error": self._daily_error(e)}
        if "daily_lookups" in kw and kw["daily_lookups"] is None:  # back to the plan's number
            del kw["daily_lookups"]
            kw["follow_plan"] = True
        if "disabled" in body:
            kw["disabled"] = bool(body.get("disabled"))
        self.usage.edit_tester(iid, now=self.clock(), **kw)
        if kw.get("plan") and kw["plan"] != t["plan"]:  # set by hand: no end date (a paid plan's end is dropped)
            self.usage.clear_plan_end(iid)
        return 200, {"ok": True}

    def admin_founding(self, body: dict) -> tuple[int, dict]:
        """Founding tester on/off: Detective free for 90 days (once), then the list price."""
        iid = str(body.get("id", ""))
        t = next((p for p in self.invites.everyone() if p["id"] == iid), None)
        if t is None or t["admin"]:
            return 404, {"error": "No such tester."}
        from .payments import make_founding
        out = make_founding(self.usage, iid, bool(body.get("on")), self.clock())
        return 200, dict(out, ok=True)

    def admin_credit(self, body: dict) -> tuple[int, dict]:
        if self.pay is None:
            return 400, {"error": "Payments aren't switched on (UTR_PAY_WALLET)."}
        return self.pay.credit(str(body.get("id", "")))

    # --- the owner's private wallets (public.exclusions): never public, never carded, never picked

    def _excluded(self) -> set[str]:
        """The owner's private wallets (validation files, own lookups): never published. Re-read every 10 minutes."""
        from .public import exclusions
        hit = getattr(self, "_excl", None)
        if hit is None or self.clock() - hit[0] > 600:
            hit = (self.clock(), exclusions())
            self._excl = hit
        return hit[1]

    # --- public reports: every saved report opens at /w/<address> for everyone, signed in or not (owner, 2026-12-03)

    def public_report_data(self, address: str, keep: bool = True) -> dict | None:
        """A saved report as a signed-out visitor sees it: page fields only (public.public_view: no tester data, no
        private wallet names, no lookup internals), never a wallet in the owner's private files."""
        from .public import public_view
        if address in self._excluded():
            return None
        rep = self.saved(address)
        if rep is None:
            return None
        d = public_view(self._view(address, rep, keep=keep))
        d["data_at"] = (rep.get("cached_result") or {}).get("created_at")
        d["first_seen"] = self.seen_map(address, rep)
        if address in self._noindex():
            d["noindex"] = True   # page meta only (G2): kept out of search
        return d

    # --- search basics (G2): sitemap.xml + robots.txt for the public pages

    def _noindex(self) -> set[str]:
        """Public reports kept out of search (public.noindex): no sitemap entry, a robots noindex tag. Re-read every 10 min."""
        from .public import noindex
        hit = getattr(self, "_noidx", None)
        if hit is None or self.clock() - hit[0] > 600:
            hit = (self.clock(), noindex())
            self._noidx = hit
        return hit[1]

    SITEMAP_TTL_S = 600

    def public_addresses(self) -> list[tuple[str, int | None]]:
        """Every public report for the sitemap as (address, report time): the same rule as public_report_data (a saved
        report, never a wallet in the owner's private files), minus noindex wallets and reports with 0 strong links.
        Counts come from the report memo (report_info), times from the cheap version stamp."""
        lister = getattr(self.b, "saved_addresses", None)
        if lister is None:
            return []
        excl, ver_fn, out = self._excluded() | self._noindex(), getattr(self.b, "saved_version", None), []
        for a in lister():
            if a in excl or not is_valid_address(a):
                continue
            if not ((self.report_info(a) or {}).get("bands") or {}).get("likely"):
                continue  # 0 strong links: a thin page, left out of search (owner, 2026-12-05); still public at /w/
            v = ver_fn(a) if ver_fn else None
            out.append((a, abs(v) if v else None))  # a KOL-folder report's stamp is its -mtime
        return out

    def sitemap_xml(self) -> bytes:
        """/sitemap.xml: the landing page, /kols, /runners (Sherlock) and every public /w/<address>. Rebuilt at most every 10 minutes."""
        hit = getattr(self, "_sitemap", None)
        if hit is not None and self.clock() - hit[0] < self.SITEMAP_TTL_S:
            return hit[1]
        from xml.sax.saxutils import escape
        from .pages import SITE_URL
        rows = [(f"{SITE_URL}/", None), (f"{SITE_URL}/kols", None), (f"{SITE_URL}/runners", None)]
        rows += [(f"{SITE_URL}/w/{a}", t) for a, t in self.public_addresses()]
        lines = ['<?xml version="1.0" encoding="UTF-8"?>',
                 '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
        for url, t in rows:
            mod = f"<lastmod>{datetime.fromtimestamp(t, tz=timezone.utc).strftime('%Y-%m-%d')}</lastmod>" if t else ""
            lines.append(f"<url><loc>{escape(url)}</loc>{mod}</url>")
        body = ("\n".join(lines + ["</urlset>"]) + "\n").encode()
        self._sitemap = (self.clock(), body)
        return body

    @staticmethod
    def robots_txt() -> bytes:
        from .pages import SITE_URL
        return ("User-agent: *\nAllow: /\n" + "".join(f"Disallow: {p}\n" for p in ROBOTS_DISALLOW) +
                f"\nSitemap: {SITE_URL}/sitemap.xml\n").encode()

    def public_view_hit(self, address: str, client: str, ua: str | None) -> bool:
        """A signed-out visitor opened a public report: count it (once per visitor, report and UTC day), unless the
        user agent is an obvious bot. Never touches report_view, so these views never pull a report into the weekly
        refresh (no API spend from crawlers). Only the day-salted keyed hash of the IP is stored."""
        from . import signup as su
        if su.is_bot(ua):
            return False
        now = self.clock()
        try:
            return self.usage.public_viewed(address, su.visitor_key(self.secret, client, Usage.day(now)), now)
        except sqlite3.Error:  # counting must never break the page
            return False

    def public_views_data(self, days: int = 14) -> dict:
        """/admin: signed-out report views per day (last `days`, gaps filled) and the most-viewed reports (30 days)."""
        now = self.clock()
        per = {d["day"]: d for d in self.usage.public_views(Usage.day(now - (days - 1) * 86400))["days"]}
        series = []
        for i in range(days - 1, -1, -1):
            d = Usage.day(now - i * 86400)
            series.append(per.get(d, {"day": d, "views": 0, "visitors": 0}))
        names, excl = self.names(), self._excluded()
        top = [dict(t, name=names.get(t["address"])) for t in self.usage.public_views(Usage.day(now - 29 * 86400))["top"]
               if t["address"] not in excl]
        return {"days": series, "top": top, "today": series[-1]["views"],
                "week": sum(d["views"] for d in series[-7:])}

    def _avatar_file(self, address: str) -> Path | None:
        db = self.kols()
        r = db.get(address) if db is not None else None
        if not r or not r.get("avatar"):
            return None
        f = db.avatars / r["avatar"]
        return f if f.is_file() else None

    def card(self, address: str, data: dict | None = None, keep: bool = True) -> str | None:
        """The share card's version for this wallet (the og:image ?v=), drawn first when what it shows has changed.
        None when there's no card: no Pillow here, nothing saved, or a wallet in the owner's private files."""
        from . import sharecard
        if not sharecard.available() or address in self._excluded():
            return None
        d = data if data is not None else self.public_report_data(address, keep=keep)
        if d is None:
            return None
        try:
            r = sharecard.ensure(self.cards, address, d, self._avatar_file(address), self.clock(),
                                 src=self._card_src(address))
        except Exception as e:  # noqa: BLE001 - a card must never break a page or a lookup
            import sys
            print(f"share card failed for {address[:8]}: {str(e)[:160]}", file=sys.stderr)
            return None
        return r[0] if r else None

    def _card_src(self, address: str) -> str:
        """Which saved report a card was last checked against: the backfill skips a wallet whose report is unchanged."""
        from .sharecard import VERSION
        _, ver = self._info_ver(address)
        return f"{VERSION}:{ver[0]}:{ver[1]}"

    CARDS_START_DELAY_S = 60      # the start-up card check waits this long, so a restart's first minute stays quick

    def _draw_cards(self, delay: float = 0) -> None:
        """At start-up: a card for every saved report that has none or whose report changed since its card was
        checked. One at a time with a pause, so pages stay quick. No API calls."""
        from . import sharecard
        time.sleep(delay)
        lister = getattr(self.b, "saved_addresses", None)
        if not sharecard.available() or lister is None:
            return
        excl, drawn, started = self._excluded(), 0, time.time()
        for a in lister():
            if a in excl or self.cards.src(a) == self._card_src(a):
                continue
            if self.card(a, keep=False) is not None:
                drawn += 1
            time.sleep(0.2)
        if drawn:
            import sys
            print(f"share cards: checked/drew {drawn} in {round(time.time() - started)} s", file=sys.stderr)

    def public_candidates(self) -> list[dict]:
        """KOLs the daily X pick can choose: on the KOL list with a name, looked up already, at least one strong link,
        not in the owner's private files."""
        db, names, excl = self.kols(), self.names(), self._excluded()
        out = []
        for w in (self.b.kol_index() or {}).get("wallets", []):
            a = w["address"]
            prof = (db.profile(a) if db is not None else None) or {}
            name = names.get(a) or prof.get("name")
            if not w.get("file") or not name or a in excl:
                continue
            bands = self.card_bands(a) or {}
            if not bands.get("likely"):
                continue
            out.append({"address": a, "name": name, "avatar": prof.get("avatar"), "handle": prof.get("handle"),
                        "strong": bands.get("likely", 0), "possible": bands.get("possible", 0),
                        "age_hours": self.report_age_h(a)})
        return out

    # --- today's X pick: one KOL a day, at random, for the admin to post about on X by hand (owner, 2026-12-03;
    # replaces Today's three). Refreshed by the nightly run, then its X draft goes to the admin bot with the card.

    XPICK_REST_DAYS = 14          # a KOL picked in the last this many days isn't picked again (while others are left)

    def xpick(self, swap: bool = False) -> dict | None:
        """Today's pick ({day, address, name, draft}), choosing one at random the first time it's asked for each UTC
        day (or on Swap). None when no KOL qualifies."""
        import random
        from .public import day_of
        now = self.clock()
        today, cut = day_of(now), day_of(now - self.XPICK_REST_DAYS * 86400)
        with self._xpick_lock:
            st = self.usage.kv_get("xpick") or {}
            cur = st.get("address") if st.get("day") == today else None
            if cur and not swap:
                return st
            hist = {a: d for a, d in (st.get("hist") or {}).items() if d >= cut}
            cands = [c for c in self.public_candidates() if c["address"] != cur]
            pool = [c for c in cands if c["address"] not in hist] or cands
            if not pool:  # nobody (else) qualifies: a swap leaves today's pick as it is
                return None
            c = random.choice(pool)
            hist[c["address"]] = today
            st = {"day": today, "address": c["address"], "name": c["name"], "draft": None, "hist": hist}
            self.usage.kv_put("xpick", st)
            return st

    def xpick_admin(self) -> dict:
        st = self.xpick()
        out = {"candidates": len(self.public_candidates()), "excluded": len(self._excluded()), "pick": None}
        if st:
            a = st["address"]
            bands, job, key = self.card_bands(a) or {}, self.jobs.get(a), self.card(a)
            out["pick"] = {"address": a, "name": st["name"], "day": st["day"], "url": f"/w/{a}",
                           "strong": bands.get("likely", 0), "possible": bands.get("possible", 0),
                           "age_hours": self.report_age_h(a), "draft": st.get("draft"),
                           "card": f"/w/{a}/card.png?v={key}" if key else None,
                           "job": job.status if job is not None and job.status in ("queued", "running", "error") else None}
        return out

    def xpick_refresh(self, inv: Invite) -> tuple[int, dict]:
        st = self.xpick()
        if not st:
            return 400, {"error": "Nothing picked."}
        return 200, self.request_lookup(inv, st["address"], True)[1]

    def xpick_swap(self) -> tuple[int, dict]:
        st = self.xpick(swap=True)
        if not st:
            return 400, {"error": "No other KOL to pick."}
        return 200, {"ok": True, "name": st["name"]}

    def xpick_draft(self) -> tuple[int, dict]:
        """Write today's pick's X thread (template; the model with UTR_X_MODEL + ANTHROPIC_API_KEY, in the background)
        and send it to the admin bot with the share card. Once per pick and day, at most DAILY_CAP drafts a day."""
        import os
        from .xdrafts import DAILY_CAP, daily_facts, write_draft
        st = self.xpick()
        if not st:
            return 400, {"error": "No KOL to pick: none has a strong link outside your private files."}
        a, now = st["address"], self.clock()
        ref = f"{st['day']}:{a}"
        if self.xdrafts.has("daily_report", ref):
            return 200, {"ok": True, "note": "Already drafted: it's in the X drafts list and the admin bot."}
        if self.xdrafts.since(now - now % 86400) >= DAILY_CAP:
            return 429, {"error": f"{DAILY_CAP} X drafts today already."}
        data = self.public_report_data(a)
        if data is None:
            return 400, {"error": "No saved report for this wallet."}
        packet = daily_facts(data, f"{self.site_url()}/w/{a}")
        key, model = os.environ.get("ANTHROPIC_API_KEY"), os.environ.get("UTR_X_MODEL")

        def run():
            d = write_draft(packet, self._excluded(), key, model, self.xdrafts.posted())
            did = self.xdrafts.add("daily_report", ref, packet, d, self.clock())
            with self._xpick_lock:
                s2 = self.usage.kv_get("xpick") or {}
                if s2.get("address") == a and s2.get("day") == st["day"]:
                    s2["draft"] = did
                    self.usage.kv_put("xpick", s2)
            png = self.cards.png(a) if self.card(a) else None
            self.tell_admins("x_draft", self.xdrafts.get(did), png[0] if png else None)
        if key and model:
            threading.Thread(target=run, name="utr-x-draft", daemon=True).start()
            return 200, {"ok": True, "note": "Drafting with the model: it arrives in the admin bot shortly."}
        run()
        return 200, {"ok": True}

    # --- X post drafts (xdrafts.py): sent to the admin bot, posted by hand

    def site_url(self) -> str:
        for o in (self.admin_bot, self.watch):
            if getattr(o, "site_url", None):
                return o.site_url.rstrip("/")
        return "https://undertherug.io"

    # --- daily queues for X, posted by hand: build-log posts (buildlog.py) and trolly jabs (jabs.py), one a day each
    # to the admin bot. Same mechanics: a markdown queue shipped with the code, sent ones in the usage DB.

    BUILDLOG_HOUR_UTC = 15        # UTR_BUILDLOG_HOUR overrides
    JAB_HOUR_UTC = 21             # UTR_JAB_HOUR overrides (owner, 2026-12-04: 4 pm US Eastern)
    BUILDLOG_GAP_H = 20           # never two scheduled ones of a queue closer than this
    QUEUES = {"buildlog": ("UTR_BUILDLOG_HOUR", "BUILDLOG_HOUR_UTC", "build-log posts", "buildlog/posts.md"),
              "jab": ("UTR_JAB_HOUR", "JAB_HOUR_UTC", "jabs", "jabs/posts.md")}

    def _queue_posts(self, q: str) -> list[dict]:
        from . import buildlog, jabs
        return (buildlog if q == "buildlog" else jabs).posts()

    def _jab_model(self) -> tuple[str, str] | None:
        import os
        key, model = os.environ.get("ANTHROPIC_API_KEY"), os.environ.get("UTR_JAB_MODEL")
        return (key, model) if key and model else None

    def _queue_status(self, q: str) -> dict:
        import os
        env, hour, _, _ = self.QUEUES[q]
        ps, sent = self._queue_posts(q), self.usage.kv_get(f"{q}:sent") or {}
        nxt = next((p for p in ps if str(p["n"]) not in sent), None)
        st = {"total": len(ps), "sent": sum(1 for p in ps if str(p["n"]) in sent),
              "next": {"n": nxt["n"], "title": nxt["title"]} if nxt else None,
              "last": max(sent.values(), default=None),
              "hour_utc": int(os.environ.get(env, getattr(self, hour))) % 24}
        if q == "jab":
            m = self._jab_model()
            st["model"] = m[1] if m else None
            if nxt is None and m:
                st["next"] = {"n": None, "title": f"written by {m[1]} (queue empty)"}
        return st

    def _queue_send(self, q: str) -> tuple[int, dict]:
        """Send the next unsent post of queue `q` to the admin bot now (a jab: model-written once the queue is empty,
        if the model is on)."""
        bot = self.admin_bot
        if bot is None or not bot.chats():
            return 400, {"error": "Connect the admin bot first."}
        _, _, what, file = self.QUEUES[q]
        with self._lock:
            ps, sent = self._queue_posts(q), dict(self.usage.kv_get(f"{q}:sent") or {})
            todo = [p for p in ps if str(p["n"]) not in sent]
            if todo:
                p = todo[0]
                sent[str(p["n"])] = int(self.clock())
                self.usage.kv_put(f"{q}:sent", sent)
        if not todo:
            m = self._jab_model() if q == "jab" else None
            if m is None:
                return 400, {"error": f"All {len(ps)} {what} are sent. Add the next one to {file}."}
            from html import escape
            from .jabs import write_model_jab
            text, errs = write_model_jab(*m, [x["text"] for x in ps])
            if text is None:
                self.tell_admins("notify", "⚠️ <b>Today's jab</b>: the model's post didn't pass the checker, so "
                                 "nothing was sent.\n" + "\n".join(escape(e) for e in errs[:4]))
                return 502, {"error": "The model's jab didn't pass the checker: " + "; ".join(errs[:3])}
            with self._lock:
                sent = dict(self.usage.kv_get(f"{q}:sent") or {})
                sent[f"model:{int(self.clock())}"] = int(self.clock())
                self.usage.kv_put(f"{q}:sent", sent)
            p = {"n": None, "title": f"written by {m[1]}", "text": text, "image": None}
            self.tell_admins("jab", p, 0)
            return 200, {"ok": True, "sent": None, "left": 0, "model": m[1]}
        if q == "buildlog":
            from .buildlog import image
            self.tell_admins("buildlog", p, image(p["image"]), len(todo) - 1)
        else:
            self.tell_admins("jab", p, len(todo) - 1)
        return 200, {"ok": True, "sent": p["n"], "left": len(todo) - 1}

    def _queue_due(self, q: str, now: float) -> bool:
        st = self._queue_status(q)
        if st["next"] is None:
            return False
        if st["last"] is None:
            return True                                   # never sent one: the first goes out right away
        hour = datetime.fromtimestamp(now, tz=timezone.utc).hour
        return hour == st["hour_utc"] and now - st["last"] >= self.BUILDLOG_GAP_H * 3600

    def buildlog_status(self) -> dict:
        return self._queue_status("buildlog")

    def buildlog_send(self) -> tuple[int, dict]:
        return self._queue_send("buildlog")

    def buildlog_due(self, now: float) -> bool:
        return self._queue_due("buildlog", now)

    def jab_status(self) -> dict:
        return self._queue_status("jab")

    def jab_send(self) -> tuple[int, dict]:
        return self._queue_send("jab")

    def jab_due(self, now: float) -> bool:
        return self._queue_due("jab", now)

    def start_buildlog(self) -> None:
        """One thread for both daily queues (build log and jabs)."""
        def loop():
            time.sleep(15)                                # let the admin bot connect first
            while True:
                for q in self.QUEUES:
                    try:
                        if self.admin_bot is not None and self.admin_bot.chats() and self._queue_due(q, time.time()):
                            self._queue_send(q)
                    except Exception:  # noqa: BLE001
                        pass
                time.sleep(60)
        threading.Thread(target=loop, name="utr-buildlog", daemon=True).start()

    def x_set_status(self, body: dict) -> tuple[int, dict]:
        st = str(body.get("status") or "")
        try:
            did = int(body.get("id"))
        except (TypeError, ValueError):
            return 400, {"error": "No such draft."}
        if st not in ("posted", "skipped", "drafted") or self.xdrafts.get(did) is None:
            return 400, {"error": "No such draft."}
        self.xdrafts.set_status(did, st, self.clock())
        return 200, {"ok": True, "status": self.xdrafts.get(did)["status"]}

    def x_admin(self) -> dict:
        import os
        from .xdrafts import intent_url
        rows = self.xdrafts.open_rows(12)          # posted / skipped ones are cleared from /admin (owner, 2026-12-04)
        for r in rows:
            r["intent"] = intent_url(r["tweets"][0]) if r["tweets"] else None
            r.pop("facts", None)
        return {"rows": rows, "done": self.xdrafts.done_count(),
                "model": os.environ.get("UTR_X_MODEL") if os.environ.get("ANTHROPIC_API_KEY") else None}

    def public_slugs(self) -> dict[str, str]:
        """Wallet -> its one public link name (/r/<slug>), for every KOL ever picked. The first KOL to use a name keeps
        it; a later one with the same name gets a short address suffix. All-digit names get a "kol-" prefix (numbers
        are the old per-report links)."""
        from .public import slug
        out: dict[str, str] = {}
        taken: set[str] = set()
        for r in sorted(self.public._rows(), key=lambda r: r["id"]):
            if r["address"] in out:
                continue
            s_ = slug(r["name"])
            s_ = "kol-" + s_ if s_.isdigit() else s_
            if s_ in taken:
                s_ = f"{s_}-{r['address'][:4].lower()}"
            out[r["address"]] = s_
            taken.add(s_)
        return out

    # --- the admin bot (admin_bot.py)

    def admin_run_nightly(self) -> tuple[int, dict]:
        if (self.__dict__.get("_nightly") or {}).get("running"):
            return 409, {"error": "Already running."}
        threading.Thread(target=self.run_nightly, name="utr-nightly-now", daemon=True).start()
        return 200, {"ok": True}

    def admin_bot_link(self, inv: Invite) -> tuple[int, dict]:
        b = self.admin_bot
        if b is None or not b.tg.username:
            return 503, {"error": "The admin bot isn't set up (TELEGRAM_ADMIN_BOT_TOKEN) or hasn't connected yet."}
        return 200, {"url": b.link_url(inv.id)}

    def admin_bot_test(self, inv: Invite) -> tuple[int, dict]:
        if self.admin_bot is None:
            return 503, {"error": "The admin bot isn't set up."}
        now = time.time()
        last = self.__dict__.setdefault("_bot_tests", {})
        if now - last.get(inv.id, 0) < 5:
            return 429, {"error": "One test every few seconds."}
        last[inv.id] = now
        err = self.admin_bot.send_test(inv.id)
        return (400, {"error": err}) if err else (200, {"ok": True})

    def admin_bot_unlink(self, inv: Invite) -> tuple[int, dict]:
        if self.admin_bot is not None:
            self.admin_bot.unlink(invite_id=inv.id)
        return 200, {"ok": True}

    # --- waitlist (public signups on the landing page)

    JOIN_TRIES = 5          # signups added per client per LOGIN_WINDOW_S

    @staticmethod
    def _handle(v, pattern: str, prefixes: tuple) -> str | None:
        import re
        v = str(v or "").strip()
        for p in prefixes:
            if v.lower().startswith(p):
                v = v[len(p):]
        v = v.split("?")[0].strip("/").lstrip("@")
        return v if re.fullmatch(pattern, v) else None

    def join_waitlist(self, client: str, body: dict) -> tuple[int, dict]:
        from .watch import clean_cluster_name
        now = self.clock()
        with self._lock:  # only signups that were added count toward the limit
            joins = [t for t in self.__dict__.setdefault("_joins", {}).get(client, []) if now - t < LOGIN_WINDOW_S]
            self._joins[client] = joins
        if len(joins) >= self.JOIN_TRIES:
            return 429, {"error": "Too many signups from here. Try again in a few minutes."}
        x = self._handle(body.get("x"), r"[A-Za-z0-9_]{1,15}", ("https://", "http://", "www.", "x.com/", "twitter.com/"))
        if x is None:
            return 400, {"error": "Enter your X handle, like @username."}
        tg = None
        if str(body.get("telegram") or "").strip():
            tg = self._handle(body.get("telegram"), r"[A-Za-z0-9_]{5,32}", ("https://", "http://", "t.me/", "telegram.me/"))
            if tg is None:
                return 400, {"error": "That Telegram handle doesn't look right (5-32 letters, numbers or _)."}
        wants = str(body.get("wants") or "")
        import re
        wants = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", " ", wants).strip()[:200] or None
        ref = str(body.get("ref") or "").strip().lower()[:16] or None
        out = self.usage.join_waitlist(x, tg, wants, ref, now)
        if out is None:
            return 409, {"error": "That X handle is already on the list."}
        with self._lock:
            self._joins.setdefault(client, []).append(now)
        st = self.waitlist_status(out["ref"])
        if self.admin_bot is not None:
            rows = self.usage.waitlist()
            me = next((r for r in rows if r["ref"] == out["ref"]), None)
            ref_by = next((r["x_handle"] for r in rows if me and me["referred_by"] and r["ref"] == me["referred_by"]), None)
            if me is not None:
                self.tell_admins("waitlist_signup", me, st, ref_by)
        return 200, st

    # --- open sign-up (signup.py): Telegram via the alerts bot, or a one-time email code; new accounts are Rookie

    def signup_options(self) -> dict:
        from .signup import tg_login_url
        tg = self._alerts_bot()
        on = os.environ.get("UTR_TG_LOGIN", "").strip() == "1"   # after BotFather /setdomain (deploy/DEPLOY.md s9)
        login = tg_login_url(getattr(tg, "token", ""), self.site_url()) if tg is not None and on else None
        return {"telegram": tg is not None, "email": self.mailer is not None, "tg_login": login}

    def _tg_account(self, uid: int, chat_id: int | None, user: dict, ip: str,
                    src: str | None = None) -> tuple[str | None, bool, str | None]:
        """(account id, newly made, error) for a Telegram user: their account, or a tester who linked this chat for
        alerts, or a new Rookie account (sign-up caps apply)."""
        from .watch import clean_cluster_name
        row = self.usage.account_by(tg_user=uid)
        iid, err, new = (row["id"] if row else None), None, False
        if iid is None and self.watch is not None and chat_id is not None:
            o = self.watch.store.owner_of_chat(chat_id)
            if o and (self.invites.by_id(o) is not None or (self.usage.tester(o) or {}).get("disabled")):
                iid = o  # (a link left by a deleted account is ignored)
        if iid is None:
            err = self._signup_room(ip)
            if err is None:
                name = clean_cluster_name(" ".join(x for x in (user.get("first_name"), user.get("last_name")) if x)) \
                    or (("@" + str(user["username"])[:32]) if user.get("username") else f"tg{uid}")
                inv = self._new_account(name, ip, tg_user=uid, src=src)
                iid, new = (inv.id if inv else None), inv is not None
                if inv is None:
                    err = "Something went wrong. Try again."
        elif self.invites.by_id(iid) is None:
            err = "This account is paused."
        return (None if err else iid), new, err

    def tg_login(self, client: str, body: dict, src: str | None = None) -> tuple[int, dict, Invite | None]:
        """Telegram Login came back to the landing page (#tgAuthResult=...), which posts the fields here: check
        Telegram's signature, then sign in or sign up. Each approval works once. The bot may write to them
        (request_access=write), so their private chat (= their user id) gets the alerts."""
        from . import signup as su
        tg = self._alerts_bot()
        if tg is None:
            return 404, {"error": "Telegram sign-in isn't available right now."}, None
        now = self.clock()
        user = su.tg_login_check(body.get("auth") if isinstance(body.get("auth"), dict) else {}, getattr(tg, "token", ""), now)
        if user is None:
            return 401, {"error": "Telegram didn't confirm that sign-in (or it's too old). Tap Continue with Telegram again."}, None
        with self._lock:
            used = self.__dict__.setdefault("_tg_login_used", {})
            for k in [k for k, t in used.items() if now - t > su.TG_LOGIN_MAX_AGE_S + 120]:
                del used[k]
            if user["hash"] in used:
                return 401, {"error": "That sign-in was already used. Tap Continue with Telegram again."}, None
            used[user["hash"]] = now
        iid, new, err = self._tg_account(user["id"], user["id"], user, su.ip_key(self.secret, client), src)
        if err:
            return 403, {"error": err}, None
        if self.watch is not None:
            try:
                if self.watch.store.chat_for(iid) is None:
                    self.watch.store.link_chat(iid, user["id"], int(now))
                if new:
                    self.watch.telegram.send(user["id"], "✅ Welcome to UnderTheRug! Your free Rookie account is ready. "
                                                         "Alerts for the clusters you watch will arrive in this chat.")
            except Exception:  # noqa: BLE001 - alerts can be linked later from /alerts
                pass
        inv = self.invites.by_id(iid)
        return (200, {"ok": True, "new": new}, inv) if inv is not None else (403, {"error": "This account is paused."}, None)

    def _day_start(self, now: float) -> float:
        return datetime.fromtimestamp(now, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    def _signup_room(self, ip: str) -> str | None:
        """Why a new account can't be made now (None = it can): the site-wide or the per-IP cap for today."""
        from . import signup as su
        now = self.clock()
        start, cap = self._day_start(now), su.daily_cap()
        n = self.usage.signups_since(start)
        if n >= cap:
            day = Usage.day(now)
            if cap and self.usage.kv_get("signup:cap_day") != day:  # tell the admins once a day
                self.usage.kv_put("signup:cap_day", day)
                self.tell_admins("signup_cap", n)
            return "Sign-ups are full for today. Try again tomorrow." if cap else "Sign-up is closed right now."
        if self.usage.signups_since(start, ip) >= su.SIGNUPS_PER_IP_DAY:
            return "Too many new accounts from this network today. Try again tomorrow."
        return None

    def _new_account(self, name: str, ip: str, *, email: str | None = None, tg_user: int | None = None,
                     src: str | None = None) -> Invite | None:
        iid = self.usage.add_signup(name, ip, self.clock(), email=email, tg_user=tg_user, src=src)
        inv = self.invites.by_id(iid) if iid else None
        if inv is not None:
            self.usage.milestone(inv.id, "signup", self.clock())
            how = ("Telegram" if tg_user is not None else "email") + (f" · src {src}" if src else "")
            self.tell_admins("new_signup", inv.name, how, self.usage.signups_since(self._day_start(self.clock())))
        return inv

    def signed_in(self, inv: Invite) -> None:
        """First sign-in milestone (the funnel); the admin bot hears about invited testers' first sign-in."""
        if self.usage.milestone(inv.id, "signin", self.clock()) and not inv.admin:
            row = self.usage.tester(inv.id)
            if not (row and row.get("source") in ("email", "telegram")):  # sign-ups were announced as new_signup
                self.tell_admins("first_signin", inv.name)

    # Telegram: the page gets a one-time bot link plus a secret; /start su_<id> in the bot makes or finds the account;
    # the page polls with the secret and gets the cookie.

    def tg_signup_start(self, client: str, src: str | None = None) -> tuple[int, dict]:
        from . import signup as su
        tg = self._alerts_bot()
        if tg is None:
            return 404, {"error": "Telegram sign-up isn't available right now."}
        now = self.clock()
        lid, sec = secrets.token_urlsafe(12), secrets.token_urlsafe(24)
        with self._lock:
            pend = self.__dict__.setdefault("_tg_pending", {})
            for k in [k for k, v in pend.items() if now - v["ts"] > su.TG_LINK_TTL_S]:
                del pend[k]
            if len(pend) > 5000:
                return 429, {"error": "Too many sign-ups at once. Try again in a minute."}
            pend[lid] = {"ts": now, "secret": hashlib.sha256(sec.encode()).hexdigest(), "ip": su.ip_key(self.secret, client),
                         "iid": None, "error": None, "src": src}
        return 200, {"url": f"https://t.me/{tg.username}?start=su_{lid}", "id": lid, "secret": sec}

    def tg_signup_poll(self, lid: str, sec: str) -> tuple[str, Invite | None, str | None]:
        """("pending" | "ready" | "error" | "expired", the account when ready, the error to show)."""
        from . import signup as su
        now = self.clock()
        with self._lock:
            p = self.__dict__.setdefault("_tg_pending", {}).get(str(lid))
            if p is None or now - p["ts"] > su.TG_LINK_TTL_S or \
                    not hmac.compare_digest(p["secret"], hashlib.sha256(str(sec).encode()).hexdigest()):
                return "expired", None, None
            if p["error"]:
                return "error", None, p["error"]
            if p["iid"] is None:
                return "pending", None, None
            del self._tg_pending[lid]  # one use
            iid = p["iid"]
        inv = self.invites.by_id(iid)
        return ("ready", inv, None) if inv is not None else ("error", None, "This account is paused.")

    def telegram_signup(self, lid: str, chat_id: int, user: dict):
        """The alerts bot got /start su_<id> from a private chat: find or make the account, link the chat for alerts.
        Returns the bot's reply. (No "open the site" button: Telegram opens links in its own browser, owner 2026-12-03;
        with UTR_TG_LOGIN=1 the landing page uses Telegram Login instead, see tg_login.)"""
        from . import signup as su
        from .watch import clean_cluster_name
        now = self.clock()
        site = self.watch.site_url if self.watch is not None else "https://undertherug.io"
        with self._lock:
            p = self.__dict__.setdefault("_tg_pending", {}).get(str(lid)[:40])
            if p is not None and now - p["ts"] > su.TG_LINK_TTL_S:
                p = None
        if p is None:
            return f"That sign-up link has expired (they last 10 minutes). Open {site} and tap Continue with Telegram again."
        uid = int(user.get("id") or chat_id)
        if user.get("is_bot"):
            return "Bots can't sign up."
        iid, new, err = self._tg_account(uid, chat_id, user, p["ip"], p.get("src"))
        with self._lock:
            p["iid"], p["error"] = iid if not err else None, err
        if err:
            return err
        if self.watch is not None:
            try:
                if self.watch.store.chat_for(iid) is None:
                    self.watch.store.link_chat(iid, int(chat_id), int(now))
            except Exception:  # noqa: BLE001 - alerts can be linked later from /alerts
                pass
        back = "Go back to your UnderTheRug page: you're signed in there."
        return (f"✅ Welcome to UnderTheRug! Your free Rookie account is ready. {back}\n\n"
                "Alerts for the clusters you watch will arrive in this chat." if new else f"✅ Signed in. {back}")

    # Email: a 6-digit code by mail, then the code signs in (or signs up)

    def email_signup_start(self, client: str, body: dict) -> tuple[int, dict]:
        from . import signup as su
        if self.mailer is None:
            return 404, {"error": "Email sign-up isn't available right now."}
        email = su.clean_email(body.get("email"))
        if email is None:
            return 400, {"error": "Enter a valid email address."}
        now, ip = self.clock(), su.ip_key(self.secret, client)
        with self._lock:
            sends = self.__dict__.setdefault("_mail_sends", {})
            for k in list(sends):
                sends[k] = [t for t in sends[k] if now - t < 3600]
                if not sends[k]:
                    del sends[k]
            if len(sends.get("ip:" + ip, [])) >= su.SENDS_PER_IP_H or len(sends.get("to:" + email, [])) >= su.SENDS_PER_EMAIL_H:
                return 429, {"error": "Too many codes asked for. Try again in an hour, or use the last code you got."}
        row = self.usage.account_by(email=email)
        if row is None:
            err = self._signup_room(ip)
            if err:
                return 429, {"error": err}
        elif row["disabled"]:
            return 403, {"error": "This account is paused."}
        code, token = f"{secrets.randbelow(10 ** 6):06d}", secrets.token_urlsafe(24)
        self.usage.put_code(email, su.code_hash(self.secret, email, code), now + su.CODE_TTL_S,
                            su.link_hash(self.secret, token))
        site = (self.watch.site_url if self.watch is not None else "https://undertherug.io").split("://")[-1]
        try:
            self.mailer.send(email, *su.code_email(code, site, token))
        except Exception as e:  # noqa: BLE001 - SMTP down or the address refused
            su.log(f"email code to {su.masked(email)} FAILED: {type(e).__name__}: {str(e)[:200]}")
            return 502, {"error": "We couldn't send the email. Check the address, or try Telegram."}
        su.log(f"email code sent to {su.masked(email)}")
        with self._lock:
            sends.setdefault("ip:" + ip, []).append(now)
            sends.setdefault("to:" + email, []).append(now)
        return 200, {"ok": True, "email": email}

    def email_signup_verify(self, client: str, body: dict, src: str | None = None) -> tuple[int, dict, Invite | None]:
        from . import signup as su
        email = su.clean_email(body.get("email"))
        code = "".join(c for c in str(body.get("code") or "") if c.isdigit())
        if email is None or len(code) != 6:
            return 400, {"error": "Enter the 6-digit code from the email."}, None
        r = self.usage.take_code(email, su.code_hash(self.secret, email, code), self.clock(), su.CODE_TRIES)
        if r == "wrong":
            return 401, {"error": "That code isn't right."}, None
        if r != "ok":
            return 401, {"error": "That code has expired. Ask for a new one."}, None
        return self._email_account(client, email, src)

    def email_signup_link(self, client: str, body: dict, src: str | None = None) -> tuple[int, dict, Invite | None]:
        """The sign-in button in the code email: /#mail=<token>, posted by the landing page (a link a mail scanner
        merely fetches signs nobody in). Same 10 minutes as the code; using either uses up both."""
        from . import signup as su
        token = str(body.get("token") or "").strip()[:64]
        email = self.usage.take_link(su.link_hash(self.secret, token), self.clock()) if len(token) >= 20 else None
        if email is None:
            return 401, {"error": "That sign-in link has expired or was already used. Ask for a new code."}, None
        return self._email_account(client, email, src)

    def _email_account(self, client: str, email: str, src: str | None = None) -> tuple[int, dict, Invite | None]:
        """Sign in to the account this (just proven) email has, or make one."""
        from . import signup as su
        row = self.usage.account_by(email=email)
        if row is not None:
            inv = self.invites.by_id(row["id"])
            return (200, {"ok": True}, inv) if inv is not None else (403, {"error": "This account is paused."}, None)
        ip = su.ip_key(self.secret, client)
        err = self._signup_room(ip)
        if err:
            return 429, {"error": err}, None
        inv = self._new_account(email.split("@")[0][:24], ip, email=email, src=src)
        if inv is None:  # signed up a moment ago from another tab
            row = self.usage.account_by(email=email)
            inv = self.invites.by_id(row["id"]) if row else None
        return (200, {"ok": True, "new": True}, inv) if inv is not None else (500, {"error": "Something went wrong."}, None)

    def _alerts_bot(self):
        tg = getattr(self.watch, "telegram", None) if self.watch is not None else None
        return tg if tg is not None and getattr(tg, "username", None) else None

    def waitlist_status(self, ref: str) -> dict | None:
        """A signup's place in line, plus the link that connects the alerts bot (their invite arrives there)."""
        st = self.usage.waitlist_status(ref)
        tg = self._alerts_bot()
        if st is not None and tg is not None and st["status"] == "waiting":
            st["tg_url"] = f"https://t.me/{tg.username}?start=wl_{ref}"
        return st

    def waitlist_telegram(self, ref: str, chat_id: int) -> str:
        """The alerts bot got /start wl_<ref>: remember the chat, so the invite can be sent there."""
        st = self.usage.waitlist_status(ref.lower()[:16])
        if st is None or st["status"] == "removed":
            return "That waitlist link isn't valid. Join at " + (self.watch.site_url if self.watch else "undertherug.io")
        if st["status"] == "invited":
            return "You're already in: check your earlier message from this bot for your sign-in link."
        first = not st["tg"]
        self.usage.set_waitlist_chat(st["ref"], chat_id)
        if first:
            w = next((r for r in self.usage.waitlist() if r["ref"] == st["ref"]), None)
            if w is not None:
                self.tell_admins("waitlist_connected", w)
        return (f"✅ You're on the UnderTheRug waitlist: #{st['position']} of {st['waiting']}.\n\n"
                "When you're let in, your invite arrives right here: one tap to sign in. Alerts for the traders you "
                "watch will come to this chat too.")

    def _deliver_invite(self, w: dict, iid: str, code: str) -> bool:
        """Send the invite through the alerts bot to a signup who started it; their alerts get this chat too."""
        tg = self._alerts_bot()
        if tg is None or not w.get("tg_chat"):
            return False
        site = self.watch.site_url
        try:
            tg.send(int(w["tg_chat"]), "🎉 <b>You're in!</b>\nYour UnderTheRug invite is ready. Tap <b>Sign in</b>, or use "
                    f"this code on {site.split('://')[-1]}:\n<code>{code}</code>\n\nAlerts for the clusters you watch will "
                    "arrive in this chat.", buttons=[("🔑 Sign in", f"{site}/#code={code}")], html=True)
        except Exception:  # noqa: BLE001 - the admin is told it wasn't delivered and sends it by hand
            return False
        try:
            self.watch.store.link_chat(iid, int(w["tg_chat"]), int(self.clock()))
        except Exception:  # noqa: BLE001
            pass
        return True

    def admin_invite(self, body: dict) -> tuple[int, dict]:
        try:
            wid = int(body.get("id"))
            plan = clean_plan(body.get("plan") or DEFAULT_PLAN)
            daily = self._daily_for(plan, body.get("daily_lookups"))
        except (TypeError, ValueError):
            return 400, {"error": "bad request"}
        w = self.usage.waitlist_entry(wid)
        if w is None:
            return 404, {"error": "Not on the waitlist."}
        if w["status"] == "invited":
            return 400, {"error": "Already invited."}
        name = "@" + w["x_handle"]
        iid, code = self.usage.add_tester(name, daily, self.clock(), plan)
        self.usage.set_waitlist(wid, "invited", iid, self.clock())
        return 200, {"id": iid, "code": code, "name": name, "delivered": self._deliver_invite(w, iid, code)}

    def admin_waitlist_remove(self, body: dict) -> tuple[int, dict]:
        try:
            wid = int(body.get("id"))
        except (TypeError, ValueError):
            return 400, {"error": "bad request"}
        w = self.usage.waitlist_entry(wid)
        if w is None or w["status"] == "invited":
            return 400, {"error": "Only people still waiting can be removed."}
        self.usage.set_waitlist(wid, "removed" if not body.get("restore") else "waiting", None, self.clock())
        return 200, {"ok": True}

    def admin_delete(self, body: dict) -> tuple[int, dict]:
        """Delete a tester made on /admin (id) or a waitlist entry (waitlist_id), with all their data, everywhere."""
        iid = str(body.get("id") or "") or None
        wid = body.get("waitlist_id")
        try:
            wid = int(wid) if wid is not None else None
        except (TypeError, ValueError):
            return 400, {"error": "bad request"}
        if iid is not None:
            t = next((p for p in self.invites.everyone() if p["id"] == iid), None)
            if t is None:
                return 404, {"error": "No such tester."}
            if t["source"] == "file":
                return 400, {"error": "This tester's code is in beta.local.toml: remove the line there (pausing works here)."}
        elif wid is None or self.usage.waitlist_entry(wid) is None:
            return 404, {"error": "Not on the waitlist."}
        out = self.usage.delete_person(iid, wid)
        who = out["tester"]
        if who and self.watch is not None:
            out["clusters"] = self.watch.store.delete_owner(who)
            self.watch.changed()  # the Helius webhook drops their wallets
        with self._lock:
            for job in self.jobs.values():  # nothing to refund to a deleted account
                job.charged = [c for c in job.charged if c[0] != who]
        return 200, dict(out, ok=True)

    def admin_new_code(self, body: dict) -> tuple[int, dict]:
        code = self.usage.new_tester_code(str(body.get("id", "")))
        if code is None:
            return 400, {"error": "Only testers created here get a new code; file testers change it in beta.local.toml."}
        return 200, {"code": code}

    def allowance(self, inv: Invite) -> int | None:
        return None if inv.admin else max(inv.daily_lookups - self.usage.used(inv.id, self.clock()), 0)

    # --- sessions

    def session(self, headers) -> Invite | None:
        raw = headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE and v:
                iid = read_session(self.secret, v, self.clock())
                inv = self.invites.by_id(iid) if iid else None
                if inv is not None:
                    self.usage.touch(inv.id, self.clock())
                return inv
        return None

    def login_allowed(self, client: str) -> bool:
        now = self.clock()
        with self._lock:
            tries = [t for t in self._logins.get(client, []) if now - t < LOGIN_WINDOW_S]
            tries.append(now)
            self._logins[client] = tries
            return len(tries) <= LOGIN_TRIES

    def cookie_for(self, inv: Invite, secure: bool) -> str:
        v = sign_session(self.secret, inv.id, int(self.clock()))
        return (f"{COOKIE}={v}; Path=/; Max-Age={SESSION_DAYS * 86400}; HttpOnly; SameSite=Lax"
                + ("; Secure" if secure else ""))


def make_server(app: BetaApp, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    from . import app_pages as pages
    from . import signup as su

    class Handler(BaseHTTPRequestHandler):
        server_version = "utr"
        sys_version = ""

        def log_message(self, fmt, *args):
            pass

        # --- helpers
        def _client(self) -> str:
            if app.trust_proxy:
                return (self.headers.get("CF-Connecting-IP") or
                        (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip() or self.client_address[0])
            return self.client_address[0]

        def _secure(self) -> bool:
            return app.trust_proxy and self.headers.get("X-Forwarded-Proto", "") == "https"

        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if "Cache-Control" not in (extra or {}):  # one Cache-Control only: a caller's own replaces the default
                self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "same-origin")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            if self.__dict__.get("_src_cookie"):  # a page opened with ?src= (G1): remember it until sign-up
                self.send_header("Set-Cookie", self._src_cookie)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _html(self, html: str, code: int = 200, extra: dict | None = None) -> None:
            self._send(code, html.encode(), "text/html; charset=utf-8", extra)

        def _json(self, data, code: int = 200) -> None:
            self._send(code, json.dumps(data).encode(), "application/json")

        def _stream_alerts(self, inv) -> None:
            """Server-Sent Events: "alerts" events with the user's current alerts, the moment one of their clusters
            fires; a comment every 15 s keeps proxies (Cloudflare) from closing an idle connection. Ends after 10
            minutes so threads recycle; the browser reconnects by itself."""
            self.close_connection = True
            self.send_response(200)
            # Exactly "text/event-stream" (some proxy versions only stream that exact type and buffer it with a
            # charset parameter), and "no-transform" so no proxy compresses it: a compressed or buffered stream
            # arrives in chunks, which is what alerts looked like live (the server side measured 1-2 s).
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache, no-store, no-transform")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            ev = app.watch.events
            seq, end = ev.seq, time.monotonic() + app.STREAM_MAX_S
            try:
                self.wfile.write(b"retry: 2000\n\n")
                while time.monotonic() < end:
                    new, owners = ev.wait(seq, app.STREAM_PING_S)
                    if new != seq and (inv.id in owners or "*" in owners):
                        d = app.alerts_data(inv)
                        body = json.dumps({**{k: d[k] for k in ("alerts", "status", "live", "muted", "page", "pages", "total", "telegram")},
                                           "sent": time.time()})  # page 1; lets the page measure server -> browser delay
                        self.wfile.write(f"event: alerts\ndata: {body}\n\n".encode())
                    else:
                        self.wfile.write(b": ping\n\n")
                    seq = new
            except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
                pass  # the page went away

        def _stream_runners(self, admin: bool) -> None:
            """Server-Sent Events: a "board" event with the whole board each time a pass finishes (a full pass every
            20 s, a quick one seconds after any KOL trade); same headers and lifetime as the alerts stream."""
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache, no-store, no-transform")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            ev = app.runners.events
            seq, end = ev.seq, time.monotonic() + app.STREAM_MAX_S
            try:
                self.wfile.write(b"retry: 2000\n\n")
                self.wfile.write(f"event: board\ndata: {json.dumps(app.runners_data(admin))}\n\n".encode())
                while time.monotonic() < end:
                    new, _ = ev.wait(seq, app.STREAM_PING_S)
                    if new != seq:
                        self.wfile.write(f"event: board\ndata: {json.dumps(app.runners_data(admin))}\n\n".encode())
                    else:
                        self.wfile.write(b": ping\n\n")
                    seq = new
            except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
                pass

        def _redirect(self, to: str, extra: dict | None = None) -> None:
            self._send(303, b"", "text/plain", {"Location": to, **(extra or {})})

        def _same_origin(self) -> bool:
            origin = self.headers.get("Origin")
            host = self.headers.get("Host", "")
            return origin in (f"https://{host}", f"http://{host}")

        def _body(self, limit: int = 4096) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(min(n, limit)) if n > 0 else b""

        # --- routes
        def do_HEAD(self):  # noqa: N802
            self.do_GET()

        def do_GET(self):  # noqa: N802
            path, _, query = self.path.partition("?")
            st = static_file(path) or (app.showcase_avatar() if path == "/showcase-avatar" else None) or \
                (app.face(path[len("/face/"):]) if path.startswith("/face/") else None)
            if st is not None:
                dated = path.startswith("/face/") and "." in path  # /face/<day>/<n>.<ext>: never changes meaning
                return self._send(200, st[0], st[1], {"Cache-Control": "public, max-age=86400, immutable" if dated
                                                      else "public, max-age=3600"})
            if path.startswith("/ti/"):  # a runner-board token's picture, fetched once and served from here (CSP)
                mint = path[len("/ti/"):]
                img = app.runners.image(mint) if app.runners is not None and is_valid_address(mint) else None
                if img is None:
                    return self._send(404, b"", "text/plain", {"Cache-Control": "public, max-age=600"})
                return self._send(200, img[0], img[1], {"Cache-Control": "public, max-age=86400"})
            inv = app.session(self.headers)
            self._src_cookie = None
            if inv is None and "src=" in query and not path.startswith("/api/"):
                # ?src=<x|tg|...> on any page: kept in the browser until sign-up; the first tag wins (G1)
                src = su.clean_src((parse_qs(query).get("src") or [""])[0])
                if src and su.src_from_cookie(self.headers.get("Cookie")) is None:
                    self._src_cookie = su.src_cookie(src, self._secure())
            if path.startswith("/r/"):  # the retired Today's three: every old link moves to the wallet's own report
                import re as _re
                m = _re.fullmatch(r"/r/(\d+)(?:-[a-z0-9-]*)?(/card\.png)?", path)   # old per-report links, drafts
                if m:
                    rec = app.public.get(int(m.group(1)))
                    addr = rec["address"] if rec is not None and rec["status"] == "live" else None
                else:                                                               # /r/<kol>, /r/<kol>/card.png
                    m = _re.fullmatch(r"/r/([a-z0-9-]+)(/card\.png)?/?", path)
                    addr = next((a for a, x in app.public_slugs().items() if m and x == m.group(1)), None)
                if addr and addr not in app._excluded():
                    return self._send(301, b"", "text/plain", {"Location": f"/w/{addr}{m.group(2) or ''}"})
                return self._html(pages.public_missing(app, inv, None), 404)
            if path == "/reports":
                return self._send(301, b"", "text/plain", {"Location": "/"})
            if path in ("/kols", "/api/kols/list"):  # every KOL with a report, free to browse without signing in
                q = parse_qs(query)
                d = app.home_kols((q.get("sort") or ["strong"])[0], (q.get("page") or ["1"])[0], public=True)
                return self._json(d) if path == "/api/kols/list" else self._html(pages.kols(app, inv, d))
            if path.startswith("/w/") and path.endswith("/card.png"):  # every report's share card (link previews)
                a = path[len("/w/"):-len("/card.png")]
                got = None
                if is_valid_address(a) and a not in app._excluded():
                    got = app.cards.png(a)
                    if got is None and app.card(a):   # not drawn yet (e.g. a report saved before cards existed)
                        got = app.cards.png(a)
                if got is None:
                    return self._send(404, b"not found", "text/plain")
                return self._send(200, got[0], "image/png",
                                  {"Cache-Control": f"public, max-age={86400 if 'v=' in query else 3600}"})
            if path == "/sitemap.xml":   # search basics (G2): public pages only, never the owner's private wallets
                return self._send(200, app.sitemap_xml(), "application/xml; charset=utf-8",
                                  {"Cache-Control": "public, max-age=3600"})
            if path == "/robots.txt":
                return self._send(200, app.robots_txt(), "text/plain; charset=utf-8", {"Cache-Control": "public, max-age=3600"})
            if path in ("/runners", "/api/runners", "/api/runners/stream"):
                # Sherlock (owner, 2026-12-14): open to everyone, signed out too (leads only; Telegram needs sign-in,
                # an open page gets a toast + sound per new lead). Admins get the whole board (?view=user previews).
                full = inv is not None and inv.admin and (parse_qs(query).get("view") or [""])[0] != "user"
                if path == "/runners":
                    return self._html(pages.runners(app, inv, full))
                if path == "/api/runners":
                    return self._json(app.runners_data(full))
                if app.runners is None:
                    return self._json({"error": "The runner board is off here."}, 404)
                if not app.stream_open():
                    return self._json({"error": "too many live pages; refresh in a minute"}, 503)
                try:
                    return self._stream_runners(full)
                finally:
                    app.stream_close()
            if path == "/login":
                return self._redirect("/") if inv else self._html(pages.login(app, None))
            if inv is None:
                if path == "/":
                    return self._html(pages.login(app, None))
                if path.startswith("/w/") and path.count("/") == 2:  # every saved report is public (owner, 2026-12-03)
                    a = path[len("/w/"):]
                    d = app.public_report_data(a) if is_valid_address(a) else None
                    if d is None:
                        return self._html(pages.public_missing(app, None, a if is_valid_address(a) else None), 404)
                    if self.command == "GET":   # signed-out views, counted apart from report_view (G1)
                        app.public_view_hit(a, self._client(), self.headers.get("User-Agent"))
                    return self._html(pages.public_report(app, None, d, app.card(a, d)))
                return self._json({"error": "sign in first"}, 401) if path.startswith("/api/") else self._redirect("/")
            if path == "/":
                return self._html(pages.home(app, inv))
            parts = path.strip("/").split("/")
            if len(parts) == 2 and parts[0] == "w":
                a = parts[1]
                if not is_valid_address(a):
                    return self._html(pages.message("That isn't a Solana wallet address.", app, inv), 404)
                if app.progress(a) is not None and app.jobs[a].status in ("queued", "running"):
                    return self._html(pages.live(app, inv, a))
                data = app.view_data(inv, a)
                if data is not None:
                    app.usage.milestone(inv.id, "view", app.clock())
                    return self._html(pages.results(app, inv, data, app.card(a, data)))
                return self._html(pages.not_yet(app, inv, a, app.jobs.get(a)))
            if path == "/alerts":
                if app.watch is None:
                    return self._redirect("/")
                return self._html(pages.alerts(app, inv))
            if path == "/admin" and inv.admin:
                return self._html(pages.admin(app, inv))
            if path == "/plan":
                return self._html(pages.plan(app, inv))
            if path == "/api/pay/order":  # the Plan page polls its open order (the background scan settles it)
                d = app.pay.status(inv.id, (parse_qs(query).get("id") or [""])[0][:40]) if app.pay is not None else None
                return self._json({"order": d, "plan": app.plan_data(inv)["pay"].get("state")}) if d else \
                    self._json({"error": "no such payment"}, 404)
            if path == "/api/admin" and inv.admin:
                return self._json(app.admin_data(inv))
            # the runner board (/runners, /api/runners, /api/runners/stream) is served above, for everyone
            if path == "/api/sherlock/telegram":   # the Sherlock page waits here for a Connect to land
                return self._json(app.sherlock_tg(inv.id))
            if path == "/leaderboard":
                from .kols import LEADERBOARD_PERIODS
                period = (parse_qs(query).get("period") or ["7d"])[0]
                period = period if period in LEADERBOARD_PERIODS else "7d"
                return self._html(pages.leaderboard(app, inv, period))
            if path == "/api/alerts/stream":  # the Alerts page listens here: alerts are pushed the instant they exist
                if app.watch is None:
                    return self._json({"error": "Alerts aren't switched on here."}, 404)
                if not app.stream_open():
                    return self._json({"error": "too many live pages; refresh in a minute"}, 503)
                try:
                    return self._stream_alerts(inv)
                finally:
                    app.stream_close()
            if path == "/api/alerts":  # the Alerts page's fallback check (and its first state after a reconnect)
                if app.watch is None:
                    return self._json({"error": "Alerts aren't switched on here."}, 404)
                try:
                    page = int((parse_qs(query).get("page") or ["1"])[0])
                except ValueError:
                    page = 1
                d = app.alerts_data(inv, page)
                return self._json({k: d[k] for k in ("alerts", "status", "live", "muted", "page", "pages", "total", "telegram")})
            if path == "/api/clusters/wallets":
                if app.watch is None:
                    return self._json({"error": "Alerts aren't switched on here."}, 404)
                try:
                    cid = int((parse_qs(query).get("id") or ["0"])[0])
                except ValueError:
                    cid = 0
                d = app.cluster_wallets(inv, cid)
                return self._json(d) if d is not None else self._json({"error": "no such cluster"}, 404)
            if path == "/api/clusters/preview":
                if app.watch is None:
                    return self._json({"error": "Alerts aren't switched on here."}, 404)
                a = (parse_qs(query).get("target") or [""])[0].strip()
                if not is_valid_address(a):
                    return self._json({"error": "That isn't a Solana wallet address."}, 400)
                return self._json(app.cluster_preview(a))
            if path == "/api/kols":
                q = (parse_qs(query).get("q") or [""])[0][:80]
                return self._json({"results": app.suggest(q, inv=inv)})
            if path == "/api/find":
                q = (parse_qs(query).get("q") or [""])[0][:80]
                ql = q.strip().lower()
                a = next((x for x, n in app.usage.names_for(inv.id).items() if n.lower() == ql), None) or app.find(q)
                if a:
                    return self._json({"address": a})
                h = app.find_trader(q)   # several wallets, one trader: the page opens the trader view
                return self._json({"handle": h}) if h else self._json({"error": "No KOL by that name."}, 404)
            if path in ("/api/home/kols", "/api/home/saved"):  # home page pagers (and the KOL sort pills)
                q = parse_qs(query)
                pg = (q.get("page") or ["1"])[0]
                if path == "/api/home/saved":
                    return self._json(app.home_saved(inv, pg))
                return self._json(app.home_kols((q.get("sort") or ["strong"])[0], pg))
            if path == "/api/trader":
                t = app.trader((parse_qs(query).get("handle") or [""])[0][:40])
                return self._json(t) if t else self._json({"error": "No KOL with that X handle."}, 404)
            if len(parts) == 3 and parts[:2] == ["api", "progress"] and is_valid_address(parts[2]):
                from .view import since_of
                p = app.progress(parts[2], since_of(parse_qs(query)))
                return self._json(p) if p is not None else self._json({"error": "no lookup"}, 404)
            if len(parts) == 3 and parts[:2] == ["api", "report"] and is_valid_address(parts[2]):
                d = app.view_data(inv, parts[2])
                return self._json(d) if d is not None else self._json({"error": "no report"}, 404)
            return self._html(pages.message("Page not found.", app, inv), 404)

        def do_POST(self):  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path == "/hooks/helius":  # Helius webhook: server-to-server, authenticated by its shared secret
                w = app.watch
                if w is None or not w.hook_secret:
                    return self._json({"error": "not found"}, 404)
                if not hmac.compare_digest((self.headers.get("Authorization") or "").encode(), w.hook_secret.encode()):
                    return self._json({"error": "unauthorized"}, 401)
                # raw bytes: parsed on the ingest thread, so this answer never waits on CPU work (overload guard)
                return self._json({"ok": w.accept(self._body(limit=20_000_000))})
            if not self._same_origin():
                return self._json({"error": "cross-site request refused"}, 403)
            if path.startswith("/api/signup/"):  # open sign-up (signup.py): Telegram or an email code
                if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                    return self._json({"error": "JSON body expected"}, 415)
                try:
                    body = json.loads(self._body() or b"{}")
                    if not isinstance(body, dict):
                        raise ValueError
                except ValueError:
                    return self._json({"error": "bad request"}, 400)
                client, inv = self._client(), None
                src = su.src_from_cookie(self.headers.get("Cookie"))   # the ?src= tag this browser arrived with (G1)
                if path == "/api/signup/telegram/poll":  # every 2 s while the page waits: not counted as a try
                    st, inv, err = app.tg_signup_poll(str(body.get("id", ""))[:40], str(body.get("secret", ""))[:80])
                    code, out = (200, {"status": st}) if st != "error" else (403, {"status": st, "error": err})
                elif not app.login_allowed(client):
                    return self._json({"error": "Too many tries. Wait a few minutes."}, 429)
                elif path == "/api/signup/telegram":
                    code, out = app.tg_signup_start(client, src)
                elif path == "/api/signup/email":
                    code, out = app.email_signup_start(client, body)
                elif path == "/api/signup/email/verify":
                    code, out, inv = app.email_signup_verify(client, body, src)
                elif path == "/api/signup/email/link":
                    code, out, inv = app.email_signup_link(client, body, src)
                elif path == "/api/signup/telegram/login":
                    code, out, inv = app.tg_login(client, body, src)
                else:
                    return self._json({"error": "not found"}, 404)
                if inv is None:
                    return self._json(out, code)
                app.signed_in(inv)
                return self._send(code, json.dumps(out).encode(), "application/json",
                                  {"Set-Cookie": app.cookie_for(inv, self._secure())})
            if path == "/login":
                if not app.login_allowed(self._client()):
                    return self._html(pages.login(app, "Too many tries. Wait a few minutes."), 429)
                code = (parse_qs(self._body().decode(errors="replace")).get("code") or [""])[0].strip()
                inv = app.invites.check(code) if code else None
                if inv is None:
                    return self._html(pages.login(app, "That invite code isn't valid."), 401)
                app.signed_in(inv)
                return self._redirect("/", {"Set-Cookie": app.cookie_for(inv, self._secure())})
            if path == "/logout":
                return self._redirect("/", {"Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"})
            inv = app.session(self.headers)
            if inv is None:
                return self._json({"error": "sign in first"}, 401)
            if path == "/api/wallet/name":  # a tester's private name for a wallet
                if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                    return self._json({"error": "JSON body expected"}, 415)
                try:
                    body = json.loads(self._body() or b"{}")
                except ValueError:
                    return self._json({"error": "bad request"}, 400)
                code, out = app.name_wallet(inv, str((body or {}).get("address", "")).strip(), (body or {}).get("name"))
                return self._json(out, code)
            if path.startswith("/api/admin/"):  # admins only; anyone else gets the same 404 as a missing page
                if not inv.admin:
                    return self._json({"error": "not found"}, 404)
                if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                    return self._json({"error": "JSON body expected"}, 415)
                try:
                    body = json.loads(self._body() or b"{}")
                    if not isinstance(body, dict):
                        raise ValueError
                except ValueError:
                    return self._json({"error": "bad request"}, 400)
                fn = {"/api/admin/testers/create": lambda: app.admin_create(body),
                      "/api/admin/testers/update": lambda: app.admin_update(body),
                      "/api/admin/testers/code": lambda: app.admin_new_code(body),
                      "/api/admin/testers/founding": lambda: app.admin_founding(body),
                      "/api/admin/payments/credit": lambda: app.admin_credit(body),
                      "/api/admin/delete": lambda: app.admin_delete(body),
                      "/api/admin/waitlist/invite": lambda: app.admin_invite(body),
                      "/api/admin/waitlist/remove": lambda: app.admin_waitlist_remove(body),
                      "/api/admin/xpick/swap": lambda: app.xpick_swap(),
                      "/api/admin/xpick/draft": lambda: app.xpick_draft(),
                      "/api/admin/xpick/refresh": lambda: app.xpick_refresh(inv),
                      "/api/admin/nightly/run": lambda: app.admin_run_nightly(),
                      "/api/admin/x/status": lambda: app.x_set_status(body),
                      "/api/admin/buildlog/send": lambda: app.buildlog_send(),
                      "/api/admin/jab/send": lambda: app.jab_send(),
                      "/api/admin/bot/link": lambda: app.admin_bot_link(inv),
                      "/api/admin/bot/test": lambda: app.admin_bot_test(inv),
                      "/api/admin/bot/unlink": lambda: app.admin_bot_unlink(inv)}.get(path)
                if fn is None:
                    return self._json({"error": "not found"}, 404)
                try:
                    code, out = fn()
                except (TypeError, ValueError, KeyError):
                    return self._json({"error": "bad request"}, 400)
                return self._json(out, code)
            if path in ("/api/pay/order/new", "/api/pay/order/cancel", "/api/pay/order/tx"):  # crypto checkout (payments.py)
                if app.pay is None:
                    return self._json({"error": "Payments aren't open yet."}, 404)
                if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                    return self._json({"error": "JSON body expected"}, 415)
                try:
                    body = json.loads(self._body() or b"{}")
                    if not isinstance(body, dict):
                        raise ValueError
                except ValueError:
                    return self._json({"error": "bad request"}, 400)
                if path.endswith("/cancel"):
                    ok = app.pay.cancel(inv.id, str(body.get("id", ""))[:40])
                    return self._json({"ok": ok}, 200 if ok else 404)
                if path.endswith("/tx"):  # the wallet popup: an unsigned transaction for the wallet to sign and send
                    code, out = app.pay.tx_for(inv.id, str(body.get("id", ""))[:40], str(body.get("payer", ""))[:60])
                    return self._json(out, code)
                code, out = app.pay.create(inv, body)
                return self._json(out, code)
            if path == "/api/lookup":
                if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                    return self._json({"error": "JSON body expected"}, 415)
                try:
                    body = json.loads(self._body() or b"{}")
                except ValueError:
                    return self._json({"error": "bad JSON"}, 400)
                a = str(body.get("address", "")).strip()
                if not is_valid_address(a):
                    return self._json({"error": "That isn't a Solana wallet address."}, 400)
                code, out = app.request_lookup(inv, a, bool(body.get("refresh")))
                return self._json(out, code)
            if path.startswith("/api/clusters") or path.startswith("/api/telegram"):
                if app.watch is None:
                    return self._json({"error": "Alerts aren't switched on here."}, 404)
                if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                    return self._json({"error": "JSON body expected"}, 415)
                try:
                    body = json.loads(self._body() or b"{}")
                    st = app.watch.store
                    if path == "/api/clusters":
                        a = str(body.get("target", "")).strip()
                        if not is_valid_address(a):
                            return self._json({"error": "That isn't a Solana wallet address."}, 400)
                        into = body.get("into")
                        code, out = app.watch_cluster(inv, a, bool(body.get("auto_add")), int(into) if into else None,
                                                      name=body.get("name"))
                        if code == 200:
                            app.usage.milestone(inv.id, "watch", app.clock())
                        return self._json(out, code)
                    if path == "/api/clusters/rule":
                        auto, ms, meme, sells = body.get("auto_add"), body.get("min_sol"), body.get("meme_only"), body.get("sells")
                        sound = body.get("sound")
                        ok = st.set_rule(inv.id, int(body.get("id")), int(body.get("min_wallets")), int(body.get("window_min")),
                                         None if auto is None else bool(auto), None if ms is None else float(ms),
                                         None if meme is None else bool(meme), None if sells is None else bool(sells),
                                         None if sound is None else bool(sound),
                                         None if body.get("min_mcap") is None else float(body.get("min_mcap")))
                        return self._json({"ok": ok}, 200 if ok else 404)
                    if path == "/api/clusters/create":
                        code, out = app.create_cluster(inv, body)
                        if code == 200:
                            app.usage.milestone(inv.id, "watch", app.clock())
                        return self._json(out, code)
                    if path == "/api/clusters/rename":
                        cid = int(body.get("id"))
                        ok = st.rename(inv.id, cid, body.get("name"))
                        cl = next((c for c in st.clusters_for(inv.id) if c["id"] == cid), None) if ok else None
                        return self._json({"ok": ok, "name": cl["name"] if cl else None, "own_name": cl["own_name"] if cl else None},
                                          200 if ok else 404)
                    if path in ("/api/clusters/exclude", "/api/clusters/restore"):
                        a = str(body.get("address", ""))
                        cid = int(body.get("id"))
                        ok = is_valid_address(a) and (st.exclude(inv.id, cid, a, int(app.clock())) if path.endswith("exclude")
                                                        else st.restore(inv.id, cid, a))
                        if ok:
                            app.watch.changed()  # the Helius webhook follows the new wallet list
                        return self._json({"ok": bool(ok)}, 200 if ok else 404)
                    if path == "/api/clusters/remove_kol":
                        t = str(body.get("target", ""))
                        ok = is_valid_address(t) and st.remove_kol(inv.id, int(body.get("id")), t)
                        if ok:
                            app.watch.changed()
                        return self._json({"ok": bool(ok)}, 200 if ok else 404)
                    if path == "/api/clusters/delete":
                        ok = st.delete_cluster(inv.id, int(body.get("id")))
                        if ok:
                            app.watch.changed()
                        return self._json({"ok": ok}, 200 if ok else 404)
                    if path == "/api/telegram/link":
                        tg = app.watch.telegram
                        if tg is None or not tg.username:
                            return self._json({"error": "The Telegram bot isn't set up yet."}, 503)
                        code = st.new_link_code(inv.id, int(app.clock()))
                        return self._json({"url": f"https://t.me/{tg.username}?start={code}"})
                    if path == "/api/telegram/test":
                        now = time.time()
                        last = app.__dict__.setdefault("_tg_tests", {})
                        if now - last.get(inv.id, 0) < 5:
                            return self._json({"error": "One test every few seconds."}, 429)
                        last[inv.id] = now
                        err = app.watch.send_test(inv.id)
                        return self._json({"error": err} if err else {"ok": True}, 400 if err else 200)
                    if path == "/api/telegram/sherlock":   # Sherlock's new-lead alerts on Telegram: on / off
                        return self._json(app.set_sherlock_tg(inv.id, bool(body.get("on"))))
                    if path == "/api/telegram/unlink":
                        st.unlink(owner=inv.id)
                        return self._json({"ok": True})
                except (ValueError, TypeError) as e:
                    return self._json({"error": str(e)[:200] or "bad request"}, 400)
            return self._json({"error": "not found"}, 404)

    return ThreadingHTTPServer((host, port), Handler)


class LiveBackend(Backend):
    """Real lookups: one source, one cache, one Solscan client, shared by every job (they run one at a time)."""

    def __init__(self, cfg, hubs, source, cache, solscan=None, now_ts=None, reports_dir: str | None = None):
        self.cfg, self.hubs, self.source, self.cache, self.solscan = cfg, hubs, source, cache, solscan
        self.now_ts, self.reports_dir = now_ts, reports_dir

    def _now(self) -> int:
        return int(self.now_ts if self.now_ts is not None else time.time())

    def lookup(self, address, refresh, progress):
        from .refresh import lookup
        rep, _ = lookup(address, self.cfg, self.hubs, source=self.source, cache=self.cache, solscan=self.solscan,
                        now_ts=self.now_ts, refresh=refresh, progress=progress)
        return rep

    def not_a_wallet(self, address):
        """One RPC call: a token account, mint, program or pool account is no wallet (accounts.py). Fails open."""
        from .accounts import not_a_wallet
        get = getattr(self.source, "account_info", None)
        if get is None:
            return None
        try:
            info = get(address)
        except Exception:  # noqa: BLE001 - a check that can't run never blocks a lookup
            return None
        out = not_a_wallet(address, info)
        if out and out.get("mint") and out["kind"] == "token_account" and hasattr(self.source, "asset_name"):
            try:
                sym = (self.source.asset_name(out["mint"]) or {}).get("symbol")
            except Exception:  # noqa: BLE001
                sym = None
            if sym:
                out = not_a_wallet(address, info, symbol=sym)
        return out

    def saved(self, address):
        from .identity import ensure_identities
        from .refresh import config_key
        if self.cache is not None:
            rep = self.cache.result(address, config_key(self.cfg), max_age_s=10 ** 10, now=self._now())
            if rep is not None:
                return ensure_identities(rep, self.source, cache=self.cache, now=self._now())
        if self.reports_dir:  # a `utr refresh` folder: only files its index names
            ix = self.kol_index() or {}
            row = next((w for w in ix.get("wallets", []) if w["address"] == address and w.get("file")), None)
            if row:
                f = (Path(self.reports_dir) / row["file"]).resolve()
                if f.parent == Path(self.reports_dir).resolve() and f.exists():
                    rep = ensure_identities(json.loads(f.read_text()), self.source, cache=self.cache, now=self._now())
                    created = int(f.stat().st_mtime)
                    rep["cached_result"] = {"created_at": created, "age_hours": round((self._now() - created) / 3600, 2)}
                    return rep
        return None

    def saved_version(self, address) -> int | None:
        """A cheap stamp that changes whenever saved(address) would return a different report (no JSON parsing)."""
        from .refresh import config_key
        if self.cache is not None:
            t = self.cache.result_time(address, config_key(self.cfg))
            if t is not None:
                return t
        if self.reports_dir:
            ix = self.kol_index() or {}
            row = next((w for w in ix.get("wallets", []) if w["address"] == address and w.get("file")), None)
            if row:
                f = Path(self.reports_dir) / row["file"]
                try:
                    return -int(f.stat().st_mtime)   # negative: never equal to a cache stamp
                except OSError:
                    return None
        return None

    def saved_addresses(self) -> list[str]:
        """Every wallet with a saved report: the cache's, then the KOL folder's (newest first, no duplicates)."""
        from .refresh import config_key
        out = list(self.cache.result_addresses(config_key(self.cfg))) if self.cache is not None else []
        seen = set(out)
        for w in (self.kol_index() or {}).get("wallets", []):
            if w.get("file") and w["address"] not in seen:
                out.append(w["address"])
                seen.add(w["address"])
        return out

    def match(self, address):
        from .kols import match_wallet
        return match_wallet(address)

    def leaderboard(self, period: str) -> list[dict]:
        import os
        from .kols import fetch_leaderboard
        return fetch_leaderboard(os.environ.get("CABALSPY_API_KEY", "") or None, period)

    def save_kol(self, address: str, name: str | None, rep: dict) -> bool:
        """Put a looked-up CabalSpy KOL on the home page's KOL list (reports folder)."""
        if not self.reports_dir:
            return False
        from .refresh import add_to_list
        add_to_list(self.reports_dir, address, name, rep, self.cfg.scoring)
        return True

    def is_fresh(self, rep):
        age = (rep.get("cached_result") or {}).get("age_hours")
        return age is not None and age <= self.cfg.collect.result_max_age_hours

    def kol_index(self):
        if not self.reports_dir or not Path(self.reports_dir).is_dir():
            return None
        from .view import read_dir
        return read_dir(self.reports_dir)

    def scoring(self):
        return self.cfg.scoring

    def config(self):
        return self.cfg
