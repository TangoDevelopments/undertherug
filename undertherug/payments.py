"""Crypto payments for the paid plans (owner, 2026-12-02): Solana Pay straight to the owner's wallet, in USDC or SOL,
checked on-chain with the Helius RPC the app already uses. No processor, no extra account, no extra keys.

How a payment works:
1. A signed-in user picks Detective or Chief, 1, 3 or 12 months (10% / 20% off for 3 / 12) and a coin. That makes an
   *order*: a price in cents, an exact amount in the coin's smallest unit, a random Solana Pay `reference` key and a
   30-minute quote (SOL is priced from the live SOL/USD price at that moment).
   The amount is the price plus a few millionths of USDC (or a few thousand lamports), unique among recent orders,
   so a payment typed by hand (no reference) still names its order.
2. They pay from any wallet: the `solana:` link (wallets add the reference) or the address and exact amount copied.
3. While an order is open the app reads the wallet's newest transactions (and its USDC account's) every few
   seconds; slower for a day after, to catch late payments. A transaction pays the order whose reference it carries,
   else the order whose exact amount arrived. It must have succeeded, be newer than the order and have reached the
   wallet (balance changes in the transaction itself, not anything a client says).
4. Paid in time: the plan is set with an end date (paying again extends it; switching plan converts the days left
   at the two prices). Expired plans fall back to Rookie (or a file tester's own plan) where the plan is read.

Idempotent: every transaction is handled once (`pay_seen`), a signature can pay only one order (UNIQUE), and an order
turns paid in one conditional UPDATE, so a re-scan, two threads or a restart never credit twice. Underpaid, late and
unmatched payments are never credited automatically: the admin bot hears about them and /admin has a Credit button.

Switched on by UTR_PAY_WALLET (the receiving address, ideally a wallet used for nothing else); HELIUS_API_KEY as
everywhere else. No keys or secrets in files.
"""
from __future__ import annotations

import base64
import calendar
import hashlib
import os
import secrets
import sqlite3
import threading
import time
import urllib.parse
from pathlib import Path

from .addresses import b58decode, b58encode, is_valid_address
from .plans import FOUNDING_DAYS, MONTH_S, PLANS, PREPAY_DISCOUNT, clean_plan, plan_of, price_cents

USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
SYSTEM_PROGRAM = "11111111111111111111111111111111"
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
ATA_PROGRAM = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
TAIL = {"USDC": 10 ** 4, "SOL": 10 ** 5}   # an order's amount = a round base price + a tail below this (its "odd cents")
DECIMALS = {"USDC": 6, "SOL": 9}
QUOTE_S = 30 * 60          # an order's quote holds this long
GRACE_S = 15 * 60          # a payment that lands this long after the quote ran out still counts
WATCH_S = 24 * 3600        # orders are watched this long after they were made (late payments reach the admin)
FAST_S, SLOW_S = 4, 120    # scan interval while an order is open / while only old orders are watched
REMIND_S = 3 * 86400       # "your plan ends soon" this long before the end

ORDER_KEYS = ("id", "invite", "plan", "months", "usd_cents", "coin", "amount", "reference", "sol_usd", "created",
              "expires", "status", "signature", "paid", "received", "payer", "until", "founding", "note")


class Chain:
    """What payments needs from Solana (tests use a fake)."""

    def signatures(self, address: str, limit: int = 25) -> list[dict]: ...   # newest first: signature, blockTime, err
    def transaction(self, signature: str) -> dict | None: ...                # getTransaction, jsonParsed
    def token_accounts(self, owner: str, mint: str) -> list[str]: ...
    def token_balances(self, owner: str, mint: str) -> list[tuple[str, int]]: ...  # (account, smallest units)
    def account_exists(self, address: str) -> bool: ...
    def latest_blockhash(self) -> str: ...


class HeliusChain(Chain):
    """The app's HeliusSource RPC (metered like every other call)."""

    def __init__(self, source):
        self.s = source

    def signatures(self, address, limit=25):
        return self.s._rpc("getSignaturesForAddress", [address, {"limit": limit, "commitment": "confirmed"}]) or []

    def transaction(self, signature):
        return self.s._rpc("getTransaction", [signature, {"encoding": "jsonParsed", "commitment": "confirmed",
                                                          "maxSupportedTransactionVersion": 1}])

    def token_accounts(self, owner, mint):
        return [a for a, _ in self.token_balances(owner, mint)]

    def token_balances(self, owner, mint):
        res = self.s._rpc("getTokenAccountsByOwner", [owner, {"mint": mint}, {"encoding": "jsonParsed"}]) or {}
        out = []
        for a in res.get("value") or []:
            info = (((a.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info") or {}
            if a.get("pubkey"):
                out.append((a["pubkey"], int((info.get("tokenAmount") or {}).get("amount") or 0)))
        return out

    def account_exists(self, address):
        return bool((self.s._rpc("getAccountInfo", [address, {"encoding": "base64", "dataSlice": {"offset": 0, "length": 0}}])
                     or {}).get("value"))

    def latest_blockhash(self):
        return self.s._rpc("getLatestBlockhash", [{"commitment": "confirmed"}])["value"]["blockhash"]


# --- Solana transactions, built here so the page needs no Solana library (the wallet signs and sends the bytes)

_P = 2 ** 255 - 19
_D = (-121665 * pow(121666, _P - 2, _P)) % _P


def on_curve(key: bytes) -> bool:
    """Whether 32 bytes decode to a point on ed25519 (a PDA must not)."""
    y = int.from_bytes(key, "little") & ((1 << 255) - 1)
    if y >= _P:
        return False
    y2 = y * y % _P
    x2 = (y2 - 1) * pow(_D * y2 + 1, _P - 2, _P) % _P
    if x2 == 0:
        return not (key[31] >> 7)  # x = 0 can't carry the sign bit
    return pow(x2, (_P - 1) // 2, _P) == 1


def find_pda(seeds: list[bytes], program: str) -> str:
    prog = b58decode(program)
    for bump in range(255, -1, -1):
        h = hashlib.sha256(b"".join(seeds) + bytes([bump]) + prog + b"ProgramDerivedAddress").digest()
        if not on_curve(h):
            return b58encode(h)
    raise ValueError("no program address")


def ata(owner: str, mint: str = USDC_MINT) -> str:
    """The owner's associated token account for a mint (where wallets send tokens by default)."""
    return find_pda([b58decode(owner), b58decode(TOKEN_PROGRAM), b58decode(mint)], ATA_PROGRAM)


def _cu16(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def build_tx(payer: str, instructions: list[tuple[str, list[tuple[str, bool]], bytes]], blockhash: str) -> bytes:
    """An unsigned legacy transaction: one signer (the payer, also the fee payer). Each instruction is
    (program, [(account, writable)], data). Returns the wire bytes with an empty signature slot."""
    w: dict[str, bool] = {payer: True}
    order = [payer]
    for prog, accts, _ in instructions:
        for a, wr in accts + [(prog, False)]:
            if a not in w:
                order.append(a)
                w[a] = False
            w[a] = w[a] or wr
    rest = order[1:]
    keys = [payer] + [a for a in rest if w[a]] + [a for a in rest if not w[a]]
    idx = {k: i for i, k in enumerate(keys)}
    msg = bytearray([1, 0, sum(1 for a in rest if not w[a])])
    msg += _cu16(len(keys)) + b"".join(b58decode(k).rjust(32, b"\0") for k in keys) + b58decode(blockhash).rjust(32, b"\0")
    msg += _cu16(len(instructions))
    for prog, accts, data in instructions:
        msg += bytes([idx[prog]]) + _cu16(len(accts)) + bytes(idx[a] for a, _ in accts) + _cu16(len(data)) + data
    return _cu16(1) + bytes(64) + bytes(msg)


def fmt_amount(amount: int, coin: str) -> str:
    """Smallest units -> a decimal string with every digit that matters (15.000123, 0.081234567)."""
    d = DECIMALS[coin]
    s = f"{amount / 10 ** d:.{d}f}" if amount < 10 ** 15 else str(amount)
    return s.rstrip("0").rstrip(".") if "." in s else s


def received(tx: dict, wallet: str) -> tuple[int, int, str | None]:
    """(lamports, USDC units) the wallet gained in a transaction, and who paid the fee (first signer)."""
    msg = ((tx.get("transaction") or {}).get("message") or {})
    keys = [k.get("pubkey") if isinstance(k, dict) else k for k in msg.get("accountKeys") or []]
    meta = tx.get("meta") or {}
    sol = 0
    if wallet in keys:
        i = keys.index(wallet)
        pre, post = meta.get("preBalances") or [], meta.get("postBalances") or []
        if i < len(pre) and i < len(post):
            sol = int(post[i]) - int(pre[i])

    def usdc(rows):
        return sum(int(((r.get("uiTokenAmount") or {}).get("amount")) or 0) for r in rows or []
                   if r.get("owner") == wallet and r.get("mint") == USDC_MINT)
    tok = usdc(meta.get("postTokenBalances")) - usdc(meta.get("preTokenBalances"))
    return sol, tok, (keys[0] if keys else None)


def tx_keys(tx: dict) -> set[str]:
    msg = ((tx.get("transaction") or {}).get("message") or {})
    keys = {k.get("pubkey") if isinstance(k, dict) else k for k in msg.get("accountKeys") or []}
    for ins in msg.get("instructions") or []:  # a reference passed only inside a parsed instruction still counts
        for a in (ins.get("accounts") or []) if isinstance(ins, dict) else []:
            keys.add(a)
    return {k for k in keys if k}


class PayStore:
    """Orders and handled transactions, in the usage DB (next to the `tester` table the plans live in)."""

    def __init__(self, path: str | Path):
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._db:
            self._db.execute("CREATE TABLE IF NOT EXISTS payment (id TEXT PRIMARY KEY, invite TEXT NOT NULL, plan TEXT NOT NULL, "
                             "months INTEGER NOT NULL, usd_cents INTEGER NOT NULL, coin TEXT NOT NULL, amount INTEGER NOT NULL, "
                             "reference TEXT UNIQUE NOT NULL, sol_usd REAL, created INTEGER NOT NULL, expires INTEGER NOT NULL, "
                             "status TEXT NOT NULL DEFAULT 'open', signature TEXT UNIQUE, paid INTEGER, received INTEGER, "
                             "payer TEXT, until INTEGER, founding INTEGER NOT NULL DEFAULT 0, note TEXT)")
            self._db.execute("CREATE INDEX IF NOT EXISTS payment_invite ON payment(invite, created)")
            # every incoming transaction handled once; unmatched ones keep what arrived for the admin
            self._db.execute("CREATE TABLE IF NOT EXISTS pay_seen (signature TEXT PRIMARY KEY, ts INTEGER NOT NULL, "
                             "order_id TEXT, lamports INTEGER, usdc INTEGER, payer TEXT)")

    def _rows(self, q: str, args=()) -> list[dict]:
        with self._lock:
            return [dict(zip(ORDER_KEYS, r)) for r in self._db.execute(f"SELECT {', '.join(ORDER_KEYS)} FROM payment {q}", args)]

    def get(self, oid: str) -> dict | None:
        r = self._rows("WHERE id=?", (oid,))
        return r[0] if r else None

    def for_invite(self, iid: str, limit: int = 10) -> list[dict]:
        return self._rows("WHERE invite=? ORDER BY created DESC LIMIT ?", (iid, limit))

    def watched(self, since: float) -> list[dict]:
        """Orders a payment may still arrive for: open, or made within WATCH_S and not paid yet."""
        return self._rows("WHERE status IN ('open', 'expired', 'cancelled') AND created >= ? ORDER BY created", (int(since),))

    def recent(self, limit: int = 40) -> list[dict]:
        return self._rows("WHERE status <> 'cancelled' OR signature IS NOT NULL ORDER BY created DESC LIMIT ?", (limit,))

    def add(self, o: dict) -> bool:
        """False when the amount is already taken by another watched order of the same coin (pick another)."""
        with self._lock, self._db:
            if self._db.execute("SELECT 1 FROM payment WHERE coin=? AND amount=? AND created >= ? AND status IN "
                                "('open', 'expired', 'cancelled')", (o["coin"], o["amount"], o["created"] - WATCH_S)).fetchone():
                return False
            self._db.execute(f"INSERT INTO payment ({', '.join(o)}) VALUES ({', '.join('?' * len(o))})", tuple(o.values()))
            return True

    def cancel_open(self, iid: str) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE payment SET status='cancelled' WHERE invite=? AND status='open'", (iid,))

    def expire(self, now: float) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE payment SET status='expired' WHERE status='open' AND expires < ?", (int(now),))

    def settle(self, oid: str, status: str, sig: str | None, received_: int, payer: str | None, paid: int,
               note: str | None = None) -> bool:
        """Move an unpaid order to paid/short/late once. False if it was already settled or the signature is used."""
        with self._lock, self._db:
            try:
                n = self._db.execute("UPDATE payment SET status=?, signature=?, received=?, payer=?, paid=?, note=? WHERE id=? "
                                     "AND status IN ('open', 'expired', 'cancelled', 'short', 'late')",
                                     (status, sig, received_, payer, paid, note, oid)).rowcount
            except sqlite3.IntegrityError:  # this signature already paid another order
                return False
        return n == 1

    def set_until(self, oid: str, until: int) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE payment SET until=? WHERE id=?", (until, oid))

    def seen(self, sig: str) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM pay_seen WHERE signature=?", (sig,)).fetchone() is not None

    def mark_seen(self, sig: str, now: float, oid: str | None = None, lamports: int = 0, usdc: int = 0,
                  payer: str | None = None) -> bool:
        with self._lock, self._db:
            return self._db.execute("INSERT OR IGNORE INTO pay_seen (signature, ts, order_id, lamports, usdc, payer) "
                                    "VALUES (?,?,?,?,?,?)", (sig, int(now), oid, lamports, usdc, payer)).rowcount == 1

    def unmatched(self, since: float) -> list[dict]:
        with self._lock:
            return [dict(zip(("signature", "ts", "lamports", "usdc", "payer"), r)) for r in self._db.execute(
                "SELECT signature, ts, lamports, usdc, payer FROM pay_seen WHERE order_id IS NULL AND ts >= ? "
                "AND (lamports > 0 OR usdc > 0) ORDER BY ts DESC LIMIT 20", (int(since),))]

    def totals(self, since: float) -> dict:
        with self._lock:
            n, cents = self._db.execute("SELECT COUNT(*), IFNULL(SUM(usd_cents), 0) FROM payment WHERE status='paid' AND paid >= ?",
                                        (int(since),)).fetchone()
        return {"paid": n, "usd": cents / 100}


class Payments:
    def __init__(self, usage, chain: Chain, wallet: str, *, sol_price, clock=time.time, notify=None, tell_user=None,
                 receipt=None, site_url: str = "https://undertherug.io"):
        if not is_valid_address(wallet):
            raise ValueError("UTR_PAY_WALLET isn't a Solana address")
        self.usage, self.chain, self.wallet = usage, chain, wallet
        self.store = PayStore(usage.path)
        self.sol_price = sol_price          # () -> SOL in USD (live CoinMarketCap, cached)
        self.clock = clock
        self.notify = notify or (lambda what, *a: None)   # BetaApp.tell_admins
        self.tell_user = tell_user or (lambda iid, text: None)
        # BetaApp.send_receipt: email + Telegram; without one, a short Telegram line
        self.receipt = receipt or (lambda iid, r: self.tell_user(iid, receipt_text(r, self.site_url)))
        self.site_url = site_url
        self._usdc_accts: tuple[float, list[str]] = (0.0, [])
        self._last_scan = 0.0
        self._last_remind = 0.0
        self._scan_lock = threading.Lock()

    # --- what a user sees

    def plan_state(self, iid: str) -> dict:
        return plan_state(self.usage, iid, self.clock())

    def offer(self, inv) -> dict:
        st = self.plan_state(inv.id)
        st["plan"] = inv.plan  # what the app enforces right now (file plans included)
        prices = {p.key: {m: price_cents(p.key, m) for m in PREPAY_DISCOUNT}
                  for p in PLANS.values() if p.usd_month > 0}
        try:  # for showing the plans in SOL; an order still gets its own quote at that moment
            sol_usd = float(self.sol_price()) or None
        except Exception:  # noqa: BLE001 - no price: the page shows dollars only
            sol_usd = None
        open_ = next((o for o in self.store.for_invite(inv.id, 3) if o["status"] == "open"), None)
        return {"on": True, "state": st, "prices": prices, "discounts": PREPAY_DISCOUNT, "coins": list(DECIMALS), "sol_usd": sol_usd,
                "order": self.public(open_) if open_ else None,
                "history": [self.public(o) for o in self.store.for_invite(inv.id, 10) if o["status"] in ("paid", "short", "late")]}

    @staticmethod
    def base(o: dict) -> int:
        """The round price in the coin (what a wallet popup or QR sends): the order's amount without its tail."""
        return o["amount"] - o["amount"] % TAIL[o["coin"]]

    def public(self, o: dict) -> dict:
        """An order as its owner's page shows it. `amount` (with its odd cents) is for paying by hand; the QR, the
        solana: link and the wallet popup send the round `pay_amount` and carry the reference instead."""
        amt = fmt_amount(o["amount"], o["coin"])
        pay = fmt_amount(self.base(o), o["coin"])
        q = {"amount": pay, "reference": o["reference"], "label": "UnderTheRug",
             "message": f"{plan_of(o['plan']).name}, {o['months']} month{'s' if o['months'] > 1 else ''}"}
        if o["coin"] == "USDC":
            q = {"amount": pay, "spl-token": USDC_MINT, **{k: v for k, v in q.items() if k != "amount"}}
        return {"id": o["id"], "plan": o["plan"], "plan_name": plan_of(o["plan"]).name, "months": o["months"],
                "usd": o["usd_cents"] / 100, "coin": o["coin"], "amount": amt, "pay_amount": pay, "wallet": self.wallet, "reference": o["reference"],
                "url": f"solana:{self.wallet}?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote),
                "created": o["created"], "expires": o["expires"], "status": o["status"], "signature": o["signature"],
                "paid": o["paid"], "until": o["until"], "sol_usd": o["sol_usd"]}

    def create(self, inv, body: dict) -> tuple[int, dict]:
        if inv.admin:
            return 400, {"error": "Admins don't need a plan."}
        try:
            plan = clean_plan(body.get("plan"))
        except ValueError:
            return 400, {"error": "Pick Detective or Chief."}
        try:
            months = int(body.get("months") or 1)
        except (TypeError, ValueError):
            return 400, {"error": "Pay for 1, 3 or 12 months."}
        try:
            cents = price_cents(plan, months)
        except ValueError as e:
            return 400, {"error": str(e)}
        coin = str(body.get("coin") or "USDC").upper()
        if coin not in DECIMALS:
            return 400, {"error": "Pay with USDC or SOL."}
        now = self.clock()
        sol_usd = None
        if coin == "USDC":
            base = cents * 10 ** 4                         # cents -> millionths of a dollar
        else:
            try:
                sol_usd = float(self.sol_price())
            except Exception:  # noqa: BLE001 - no price, no SOL quote
                sol_usd = 0
            if not sol_usd or sol_usd <= 0:
                return 503, {"error": "No SOL price right now. Pay with USDC, or try again in a minute."}
            base = round(cents / 100 / sol_usd * 1e9 / 1e5) * 10 ** 5   # whole 0.0001 SOL
        self.store.cancel_open(inv.id)  # one open order per user (a cancelled one still counts if it gets paid)
        for _ in range(20):
            o = {"id": secrets.token_hex(8), "invite": inv.id, "plan": plan, "months": months, "usd_cents": cents,
                 "coin": coin, "amount": base + secrets.randbelow(9999) + 1, "reference": b58encode(secrets.token_bytes(32)),
                 "sol_usd": sol_usd, "created": int(now), "expires": int(now + QUOTE_S), "status": "open",
                 "founding": int(self.plan_state(inv.id)["founding"])}
            if self.store.add(o):
                self._last_scan = 0  # look right away
                return 200, {"order": self.public(self.store.get(o["id"]))}
        return 503, {"error": "Too many open payments right now. Try again in a minute."}

    def tx_for(self, iid: str, oid: str, payer: str) -> tuple[int, dict]:
        """The order's payment as an unsigned transaction from `payer`, for the wallet popup: the round price to the
        payment wallet with the order's reference attached (Solana Pay style). USDC goes from the payer's USDC account
        holding enough to the payment wallet's own USDC account (created in the same transaction if it doesn't exist
        yet, at the payer's cost of ~0.002 SOL, once ever)."""
        o = self.store.get(oid)
        if o is None or o["invite"] != iid:
            return 404, {"error": "No such payment."}
        if o["status"] != "open":
            return 409, {"error": "This quote isn't open any more. Pick a plan again."}
        if not is_valid_address(payer) or payer == self.wallet:
            return 400, {"error": "That wallet can't pay this."}
        amount, ref = self.base(o), (o["reference"], False)
        try:
            if o["coin"] == "SOL":
                ins = [(SYSTEM_PROGRAM, [(payer, True), (self.wallet, True), ref],
                        (2).to_bytes(4, "little") + amount.to_bytes(8, "little"))]
            else:
                src = max(self.chain.token_balances(payer, USDC_MINT), key=lambda x: x[1], default=None)
                if src is None or src[1] < amount:
                    return 400, {"error": f"This wallet doesn't hold {fmt_amount(amount, 'USDC')} USDC on Solana."}
                dest = ata(self.wallet)
                ins = []
                if not self.chain.account_exists(dest):
                    ins.append((ATA_PROGRAM, [(payer, True), (dest, True), (self.wallet, False), (USDC_MINT, False),
                                              (SYSTEM_PROGRAM, False), (TOKEN_PROGRAM, False)], bytes([1])))
                ins.append((TOKEN_PROGRAM, [(src[0], True), (USDC_MINT, False), (dest, True), (payer, False), ref],
                            bytes([12]) + amount.to_bytes(8, "little") + bytes([DECIMALS["USDC"]])))
            tx = build_tx(payer, ins, self.chain.latest_blockhash())
        except Exception:  # noqa: BLE001 - RPC trouble: the QR and the address still work
            return 503, {"error": "Couldn't reach Solana just now. Try again, or scan the QR code."}
        return 200, {"tx": base64.b64encode(tx).decode(), "amount": fmt_amount(amount, o["coin"]), "coin": o["coin"]}

    def status(self, iid: str, oid: str) -> dict | None:
        o = self.store.get(oid)
        return self.public(o) if o is not None and o["invite"] == iid else None

    def cancel(self, iid: str, oid: str) -> bool:
        o = self.store.get(oid)
        if o is None or o["invite"] != iid or o["status"] != "open":
            return False
        self.store.cancel_open(iid)
        return True

    # --- the plan

    def extend(self, iid: str, plan: str, seconds: float, now: float) -> int:
        return extend(self.usage, iid, plan, seconds, now)

    def make_founding(self, iid: str, on: bool) -> dict:
        return make_founding(self.usage, iid, on, self.clock())

    # --- checking the chain

    def _usdc_accounts(self, now: float) -> list[str]:
        t, accts = self._usdc_accts
        if now - t > 3600 or not accts and now - t > 60:
            try:
                accts = self.chain.token_accounts(self.wallet, USDC_MINT)
            except Exception:  # noqa: BLE001 - keep the old list; the wallet scan still sees a first USDC payment
                pass
            self._usdc_accts = (now, accts)
        mine = ata(self.wallet)
        return accts if mine in accts else accts + [mine]   # watched even before it exists

    def due(self, now: float) -> bool:
        watched = self.store.watched(now - WATCH_S)
        if not watched:
            return False
        fast = any(o["status"] == "open" or o["expires"] + GRACE_S > now for o in watched)
        return now - self._last_scan >= (FAST_S if fast else SLOW_S)

    def scan(self, force: bool = False) -> list[dict]:
        """One pass over the wallet's newest transactions. Returns the orders it settled."""
        if not self._scan_lock.acquire(blocking=False):
            return []
        try:
            now = self.clock()
            self.store.expire(now)
            if not force and not self.due(now):
                return []
            self._last_scan = now
            watched = self.store.watched(now - WATCH_S)
            if not watched:
                return []
            oldest = min(o["created"] for o in watched) - 60
            sigs: dict[str, dict] = {}
            for addr in [self.wallet] + self._usdc_accounts(now):
                try:
                    for s in self.chain.signatures(addr, 25):
                        if s.get("signature") and not s.get("err") and (s.get("blockTime") or now) >= oldest:
                            sigs.setdefault(s["signature"], s)
                except Exception:  # noqa: BLE001 - the next pass tries again
                    continue
            done = []
            for sig, s in sorted(sigs.items(), key=lambda kv: kv[1].get("blockTime") or 0):
                if self.store.seen(sig):
                    continue
                try:
                    tx = self.chain.transaction(sig)
                except Exception:  # noqa: BLE001
                    continue
                if tx is None:
                    continue  # not visible yet at this commitment: next pass
                r = self._handle(sig, tx, watched, now)
                if r is not None:
                    done.append(r)
            return done
        finally:
            self._scan_lock.release()

    def _handle(self, sig: str, tx: dict, watched: list[dict], now: float) -> dict | None:
        meta = tx.get("meta") or {}
        bt = tx.get("blockTime") or now
        lam, usdc, payer = received(tx, self.wallet)
        if meta.get("err") is not None or (lam <= 0 and usdc <= 0):
            self.store.mark_seen(sig, now)
            return None
        keys = tx_keys(tx)
        got = {"SOL": lam, "USDC": usdc}
        live = [o for o in watched if o["created"] - 60 <= bt]
        o = next((o for o in live if o["reference"] in keys), None)
        need = self.base(o) if o is not None else None   # the reference names the order: the round price is enough
        if o is None:
            o = next((o for o in live if got[o["coin"]] == o["amount"]), None)
            need = o["amount"] if o is not None else None
        if o is None:
            if self.store.mark_seen(sig, now, None, lam, usdc, payer):
                self.notify("payment_unmatched", {"signature": sig, "sol": fmt_amount(max(lam, 0), "SOL"),
                                                  "usdc": fmt_amount(max(usdc, 0), "USDC"), "payer": payer})
            return None
        amt = got[o["coin"]]
        if amt < need:
            status, note = "short", f"received {fmt_amount(max(amt, 0), o['coin'])} of {fmt_amount(need, o['coin'])} {o['coin']}"
        elif bt > o["expires"] + GRACE_S:
            status, note = "late", "paid after the quote ran out"
        else:
            status, note = "paid", None
        if not self.store.settle(o["id"], status, sig, amt, payer, int(bt), note):
            self.store.mark_seen(sig, now, o["id"], lam, usdc, payer)
            return None
        self.store.mark_seen(sig, now, o["id"], lam, usdc, payer)
        o = self.store.get(o["id"])
        if status == "paid":
            o = self._grant(o, now)
            self.notify("payment", self._admin_view(o))
            self._send_receipt(o)
        else:
            self.notify("payment_problem", self._admin_view(o))
        return o

    def _grant(self, o: dict, now: float) -> dict:
        until = self.extend(o["invite"], o["plan"], o["months"] * MONTH_S, now)
        self.store.set_until(o["id"], until)
        self.usage.milestone(o["invite"], "paid", now)
        return self.store.get(o["id"])

    def credit(self, oid: str) -> tuple[int, dict]:
        """Admin: credit an order the scan wouldn't (underpaid, late, or paid by hand to the wrong amount)."""
        o = self.store.get(oid)
        if o is None:
            return 404, {"error": "No such payment."}
        if o["status"] == "paid":
            return 409, {"error": "Already paid."}
        now = self.clock()
        if not self.store.settle(o["id"], "paid", o["signature"], o["received"] or 0, o["payer"], o["paid"] or int(now),
                                 "credited by an admin"):
            return 409, {"error": "Already paid."}
        o = self._grant(self.store.get(oid), now)
        self.notify("payment", dict(self._admin_view(o), manual=True))
        self._send_receipt(o)
        return 200, {"ok": True, "until": o["until"]}

    def receipt_of(self, o: dict) -> dict:
        """What a receipt says: one paid order."""
        row = self.usage.tester(o["invite"]) or {}
        disc = PREPAY_DISCOUNT.get(o["months"], 0)
        return {"number": o["id"], "name": row.get("name") or "", "plan": plan_of(o["plan"]).name, "months": o["months"],
                "usd": o["usd_cents"] / 100, "discount": disc, "founding": bool(o["founding"]),
                "coin": o["coin"], "amount": fmt_amount(max(o["received"] or o["amount"], 0), o["coin"]),
                "sol_usd": o["sol_usd"], "paid": o["paid"] or int(self.clock()), "signature": o["signature"],
                "payer": o["payer"], "to": self.wallet, "until": o["until"], "manual": (o["note"] or "") == "credited by an admin"}

    def _send_receipt(self, o: dict) -> None:
        try:
            self.receipt(o["invite"], self.receipt_of(o))
        except Exception:  # noqa: BLE001 - a receipt must never undo or block a payment
            pass

    def _admin_view(self, o: dict) -> dict:
        row = self.usage.tester(o["invite"]) or {}
        return dict(self.public(o), name=row.get("name") or o["invite"], invite=o["invite"], note=o["note"],
                    received=fmt_amount(max(o["received"] or 0, 0), o["coin"]) if o["received"] is not None else None,
                    payer=o["payer"])

    def admin_data(self) -> dict:
        now = self.clock()
        g = time.gmtime(now)
        start = calendar.timegm((g.tm_year, g.tm_mon, 1, 0, 0, 0))
        return {"on": True, "wallet": self.wallet, "recent": [self._admin_view(o) for o in self.store.recent(40)],
                "unmatched": self.store.unmatched(now - 14 * 86400), "month": self.store.totals(start),
                "all": self.store.totals(0)}

    # --- reminders

    def remind(self, testers: list[dict]) -> int:
        """Telegram nudges: 3 days before a paid plan ends, and when it has ended. Once per end date."""
        now, n = self.clock(), 0
        for t in testers:
            until, plan = t.get("plan_until"), t.get("plan")
            if not until or not plan or plan == "rookie":
                continue
            if now < until <= now + REMIND_S and self.usage.milestone(t["id"], f"renew:{until}", now):
                self.tell_user(t["id"], f"Your {plan.title()} plan ends {_day(until)}. Renew any time with USDC or SOL: "
                                        f"{self.site_url}/plan")
                n += 1
            elif until <= now and now - until < 7 * 86400 and self.usage.milestone(t["id"], f"ended:{until}", now):
                self.tell_user(t["id"], f"Your {plan.title()} plan has ended; you're on Rookie (free) now. "
                                        f"Pick it up again at {self.site_url}/plan")
                n += 1
        return n

    def loop(self, testers) -> None:
        """Background thread body: scan when due, remind once an hour."""
        while True:
            try:
                self.scan()
                now = self.clock()
                if now - self._last_remind > 3600:
                    self._last_remind = now
                    self.remind(testers())
            except Exception:  # noqa: BLE001 - never kill the thread
                pass
            time.sleep(2)


def plan_state(usage, iid: str, now: float) -> dict:
    """The tester row's plan facts: {plan, until, founding, admin_set (a paid plan an admin set, no end date)}."""
    row = usage.tester(iid) or {}
    until = row.get("plan_until")
    live = row.get("plan") if row.get("plan") and (until is None or until > now) else None
    return {"plan": live or "rookie", "until": until if live and until else None,
            "founding": bool(row.get("founding")), "admin_set": bool(live and until is None and live != "rookie")}


def extend(usage, iid: str, plan: str, seconds: float, now: float) -> int:
    """Add paid time on `plan`; returns the new end. Same plan still on: from its current end. Another paid plan
    still on: its days left are converted at the two monthly prices. Otherwise from now."""
    st = plan_state(usage, iid, now)
    base = now
    if st["until"] and st["until"] > now and st["plan"] != "rookie":
        left = st["until"] - now
        base = st["until"] if st["plan"] == plan else now + left * plan_of(st["plan"]).usd_month / plan_of(plan).usd_month
    until = int(base + seconds)
    usage.set_paid_plan(iid, plan, until, now)
    return until


def make_founding(usage, iid: str, on: bool, now: float) -> dict:
    """Founding tester (admin flag): Detective free for FOUNDING_DAYS, given once, then the list price like
    everyone (no founding price since 2026-12-03). Someone on paid Chief gets the same value in Chief days; a plan an admin set by
    hand (no end date) is left alone. Turning it off keeps the time already given."""
    row = usage.tester(iid) or {}
    until = None
    if on and not row.get("founding"):
        usage.set_founding(iid, True, now)
        st = plan_state(usage, iid, now)
        if st["plan"] == "chief" and st["until"]:
            until = extend(usage, iid, "chief", FOUNDING_DAYS * 86400 * plan_of("detective").usd_month / plan_of("chief").usd_month, now)
        elif not st["admin_set"]:
            until = extend(usage, iid, "detective", FOUNDING_DAYS * 86400, now)
    elif not on:
        usage.set_founding(iid, False, now)
    return {"founding": on, "until": until}


def _when(ts) -> str:
    return time.strftime("%b %-d, %Y %H:%M UTC", time.gmtime(ts))


def receipt_lines(r: dict) -> list[tuple[str, str]]:
    """(label, value) rows shared by the email and the Telegram receipt."""
    what = f"{r['plan']}, {r['months']} month{'s' if r['months'] > 1 else ''}"
    price = f"${r['usd']:,.2f}" + (f" ({r['discount']}% off for {r['months']} months)" if r["discount"] else "")
    rows = [("Receipt", r["number"]), ("Date", _when(r["paid"])), ("Plan", what), ("Price", price),
            ("Paid", f"{r['amount']} {r['coin']}" + (f" (SOL at ${r['sol_usd']:,.2f})" if r.get("sol_usd") else ""))]
    if r.get("signature"):
        rows.append(("Transaction", r["signature"]))
    elif r.get("manual"):
        rows.append(("Transaction", "credited by UnderTheRug"))
    rows.append(("Plan ends", _day(r["until"])))
    return rows


def receipt_text(r: dict, site_url: str) -> str:
    rows = receipt_lines(r)
    body = "\n".join(f"{k}: {v}" for k, v in rows)
    tx = f"\nhttps://solscan.io/tx/{r['signature']}" if r.get("signature") else ""
    return (f"Payment received, thank you{', ' + r['name'] if r.get('name') else ''}!\n\n{body}{tx}\n\n"
            f"Your plan: {site_url}/plan\nNo subscription: nothing is charged again. Top it up any time.")


def receipt_html(r: dict, site_url: str) -> str:
    import html as _h
    e = _h.escape
    cells = "".join(f'<tr><td style="padding:6px 16px 6px 0;color:#6b707b">{e(k)}</td>'
                    f'<td style="padding:6px 0;font-family:Menlo,monospace;word-break:break-all">{e(str(v))}</td></tr>'
                    for k, v in receipt_lines(r))
    tx = (f'<p><a href="https://solscan.io/tx/{e(r["signature"])}">See the transaction on Solscan</a></p>'
          if r.get("signature") else "")
    return (f'<div style="font-family:-apple-system,Segoe UI,sans-serif;font-size:15px;color:#111;max-width:560px">'
            f'<h2 style="margin:0 0 6px">Payment received</h2><p style="margin:0 0 14px;color:#444">Thank you'
            f'{", " + e(r["name"]) if r.get("name") else ""}. Here is your receipt.</p><table style="border-collapse:collapse">'
            f'{cells}</table>{tx}<p style="color:#444">No subscription: nothing is charged again. '
            f'<a href="{e(site_url)}/plan">Your plan</a>. Top it up any time.</p>'
            f'<p style="color:#888;font-size:12px">UnderTheRug &middot; {e(site_url)}</p></div>')


def _day(ts) -> str:
    return time.strftime("%b %-d, %Y", time.gmtime(ts)) if ts else "?"


def from_env(usage, source, *, sol_price, notify=None, tell_user=None, receipt=None,
             site_url="https://undertherug.io") -> Payments | None:
    """Payments when UTR_PAY_WALLET is set (and a Helius source exists); else None (the Plan page says 'soon')."""
    w = os.environ.get("UTR_PAY_WALLET", "").strip()
    if not w or source is None or not hasattr(source, "_rpc"):
        return None
    return Payments(usage, HeliusChain(source), w, sol_price=sol_price, notify=notify, tell_user=tell_user, receipt=receipt,
                    site_url=site_url)
