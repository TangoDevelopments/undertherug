"""X post drafts (docs/marketing/x-autopilot.md, rollout step 1: drafts only). When the admin publishes a Today's
three report, a draft thread for @UnderTheRugIO is written from that report and sent to the admin bot; the owner
copies it to X by hand and taps Posted or Skip. Nothing is ever posted automatically.

Same rules as the product:
- Scripts establish the facts (`daily_facts`, from the published public copy only); the wording comes from a
  fixed template, or, when the owner opts in (UTR_X_MODEL + ANTHROPIC_API_KEY), from a model that sees only the
  facts packet.
- Every draft passes `check` before the owner sees it: length (URLs count 23), banned words (x_banned.txt), the
  disclaimer, the report link, no number / address / handle / URL that isn't in the packet, no full address, and
  no wallet from the owner's private files (that check runs on the packet too, before any model call).
Stdlib only.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import urllib.error
import urllib.request
from pathlib import Path

DISCLAIMER = "Evidence, not proof of ownership. Not financial advice."
MAX_LEN, URL_LEN = 280, 23
DAILY_CAP = 3
B58_FULL = re.compile(r"(?<![1-9A-HJ-NP-Za-km-z])[1-9A-HJ-NP-Za-km-z]{32,44}(?![1-9A-HJ-NP-Za-km-z])")
URL = re.compile(r"https?://\S+|\bundertherug\.io(?:/\S*)?", re.I)
SHORT = re.compile(r"[1-9A-HJ-NP-Za-km-z]{2,8}…[1-9A-HJ-NP-Za-km-z]{2,8}")
HANDLE = re.compile(r"@\w{1,15}")
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
BRAND = re.compile(r"@?UnderTheRug(?:IO)?|undertherug\.io\S*", re.I)


def banned_words() -> list[str]:
    """The banned phrases, one per line in x_banned.txt next to this file (# comments). Grows without code changes."""
    f = Path(__file__).with_name("x_banned.txt")
    try:
        lines = f.read_text().splitlines()
    except OSError:
        return []
    return [w.strip().lower() for w in lines if w.strip() and not w.strip().startswith("#")]


def tweet_len(t: str) -> int:
    """X's count, roughly: every URL is 23, characters past U+10FF (emoji, CJK) count 2."""
    t = URL.sub("x" * URL_LEN, t)
    return sum(2 if ord(c) > 0x10FF else 1 for c in t)


def _strings(x) -> list[str]:
    if isinstance(x, dict):
        return [s for v in x.values() for s in _strings(v)]
    if isinstance(x, (list, tuple)):
        return [s for v in x for s in _strings(v)]
    return [str(x)] if x is not None else []


def _tokens(text: str) -> dict[str, set[str]]:
    """URLs, shortened addresses, handles and numbers in `text` (each taken out before the next is looked for)."""
    out = {}
    for k, rx in (("url", URL), ("address", SHORT), ("handle", HANDLE), ("number", NUMBER)):
        found = rx.findall(text)
        out[k] = {f.rstrip(".,;:!?)") for f in found}
        text = rx.sub(" ", text)
    return out


def _unlink(text: str, packet: dict) -> str:
    """`text` without the report's own link: a report lives at /w/<main wallet>, the one full address allowed."""
    url = packet.get("report_url")
    return text.replace(url, " ") if url else text


def check_packet(packet: dict, private: set[str]) -> list[str]:
    """Problems with a facts packet itself: a full address, or anything from the owner's private files."""
    errs = []
    blob = _unlink("\n".join(_strings(packet)), packet)
    if B58_FULL.search(blob):
        errs.append("The facts packet has a full-length address.")
    if any(p in blob for p in private) or any(p[:4] + "…" + p[-4:] in blob for p in private):
        errs.append("The facts packet names a wallet from your private files.")
    return errs


def check(tweets: list[str], packet: dict, private: set[str] = frozenset(), banned: list[str] | None = None) -> list[str]:
    """Everything wrong with a draft ([] = it may go to the owner)."""
    banned = banned_words() if banned is None else banned
    errs = check_packet(packet, private)
    if not tweets or not all(isinstance(t, str) and t.strip() for t in tweets):
        return errs + ["The draft is empty."]
    allowed = {k: set().union(*(_tokens(s)[k] for s in _strings(packet))) for k in ("url", "address", "handle", "number")}
    allowed["url"].add("undertherug.io")         # the bare site name, and the brand's own handle
    allowed["handle"].add("@UnderTheRugIO")
    for i, t in enumerate(tweets, 1):
        n = tweet_len(t)
        if n > MAX_LEN:
            errs.append(f"Post {i} is {n} characters (max {MAX_LEN}).")
        if B58_FULL.search(_unlink(t, packet)):
            errs.append(f"Post {i} has a full-length address.")
        if any(p in t for p in private):
            errs.append(f"Post {i} names a wallet from your private files.")
        plain = BRAND.sub(" ", t.replace(DISCLAIMER, " ")).lower()
        for w in banned:
            if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", plain):
                errs.append(f"Post {i} uses a banned word: \"{w}\".")
        for k, found in _tokens(t).items():
            for tok in sorted(found - allowed[k]):
                errs.append(f"Post {i} has a {k} that isn't in the facts: {tok}")
    if DISCLAIMER not in tweets[-1]:
        errs.append("The last post must end with the disclaimer.")
    if packet.get("report_url") and not any(packet["report_url"] in t for t in tweets):
        errs.append("The draft must link the report.")
    return errs


# --- facts (script)

def _short(a: str) -> str:
    return f"{a[:4]}…{a[-4:]}"


def daily_facts(data: dict, report_url: str) -> dict:
    """The facts packet for a published report, from its public copy (public.public_view) only: the KOL, the counts,
    and the two strongest side wallets with the report's own plain-language reason and one transaction."""
    name = data.get("name") or (data.get("profile") or {}).get("name") or "this trader"
    handle = (data.get("profile") or {}).get("handle")
    side = [s for s in data.get("ranked") or [] if not s.get("other_kol")]
    counts = {"strong": sum(1 for s in side if s.get("band") == "likely"),
              "possible": sum(1 for s in side if s.get("band") == "possible")}
    top = []
    for s in [s for s in side if s.get("band") == "likely"][:5]:
        sig = max((g for g in (s.get("plain") or {}).get("signals") or [] if g.get("sentence")),
                  key=lambda g: g.get("points") or 0, default=None)
        if sig is None:
            continue
        tx = next(iter(sig.get("sigs") or []), None)
        top.append({"wallet": _short(s["address"]), "signal": sig.get("title"), "reason": sig["sentence"],
                    "tx_url": f"https://solscan.io/tx/{tx}" if tx else None})
    return {"kind": "daily_report", "kol": {"name": name, "handle": f"@{handle.lstrip('@')}" if handle else None,
                                            "main_wallet": _short(data["target"])},
            "counts": counts, "top_links": top, "report_url": report_url, "disclaimer": DISCLAIMER}


# --- wording: the template

def template_daily(p: dict, private: set[str] = frozenset(), banned: list[str] | None = None) -> list[str]:
    """Post #6 from first-10-posts.md: a short thread. A wallet whose reason doesn't pass the checker is skipped."""
    k, c = p["kol"], p["counts"]
    who = f"{k['name']} ({k['handle']})" if k.get("handle") else k["name"]
    more = f", plus {c['possible']} possible" if c["possible"] else ""
    if c["strong"]:
        head = f"Today's report: {who}.\n\n{c['strong']} wallet{'s' if c['strong'] != 1 else ''} strongly linked on-chain{more}. 🧵"
    else:
        head = f"Today's report: {who}.\n\nNo wallets strongly linked on-chain yet{more}. 🧵"
    tweets = [head]
    for i, t in enumerate(p.get("top_links") or []):
        body = f"{'The strongest' if len(tweets) == 1 else 'Another one'}: {t['wallet']}\n\n{t['reason']}"
        if t.get("tx_url"):
            body += f"\n\nCheck it: {t['tx_url']}"
        if not check([body, DISCLAIMER], {**p, "report_url": None}, private, banned):
            tweets.append(body)
        if len(tweets) == 3:
            break
    tweets.append(f"Full report, every link with its transactions: {p['report_url']}\n\n{DISCLAIMER}")
    return tweets


# --- wording: a model (opt-in)

STYLE = """You write posts for @UnderTheRugIO, a Solana tool that finds wallets strongly linked on-chain to a trader.
Rules:
- Say "strongly linked on-chain". Never say or imply who owns a wallet ("same person", "alt", "his wallet").
- No accusations (rug, insider, scam, exposed, caught). Show the pattern; readers decide.
- No buy/sell calls, no price talk, no hype words.
- Use ONLY names, numbers, wallets, handles and links that appear in the facts. Copy wallets exactly as shortened.
- Each post at most 270 characters. Plain, calm, specific. At most one emoji in the whole thread.
- The last post links the report and ends with exactly: "Evidence, not proof of ownership. Not financial advice."
Answer with JSON only: {"tweets": ["first post", "second post", ...]} (3 or 4 posts)."""


def model_draft(packet: dict, key: str, model: str, examples: list[list[str]] = (), errors: list[str] = (),
                timeout: float = 60) -> list[str]:
    """One model call (Anthropic Messages API, urllib). Raises on any failure; the caller falls back."""
    user = "Facts:\n" + json.dumps(packet, ensure_ascii=False, indent=1)
    if examples:
        user += "\n\nPast posts the owner approved (match the voice, not the facts):\n" + \
                "\n---\n".join("\n\n".join(e) for e in examples[:5])
    if errors:
        user += "\n\nYour last draft was rejected for:\n- " + "\n- ".join(errors) + "\nFix all of them."
    body = json.dumps({"model": model, "max_tokens": 1200, "system": STYLE,
                       "messages": [{"role": "user", "content": user}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, method="POST", headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read())
    text = "".join(b.get("text", "") for b in out.get("content") or [] if b.get("type") == "text")
    m = re.search(r"\{.*\}", text, re.S)
    tweets = json.loads(m.group(0))["tweets"] if m else None
    if not isinstance(tweets, list) or not all(isinstance(t, str) for t in tweets):
        raise ValueError("the model didn't answer with {\"tweets\": [...]}")
    return [t.strip() for t in tweets]


def write_draft(packet: dict, private: set[str], key: str | None = None, model: str | None = None,
                examples: list[list[str]] = (), call=model_draft) -> dict:
    """{tweets, errors, model, note}: the model's draft if it's on and passes (one retry with the errors), else the
    template. `errors` non-empty means nothing may be sent but the failure."""
    pre = check_packet(packet, private)
    if pre:
        return {"tweets": [], "errors": pre, "model": None, "note": None}
    note = None
    if key and model:
        errs: list[str] = []
        for _ in range(2):
            try:
                tw = call(packet, key, model, examples, errs)
            except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
                note = f"The model call failed ({str(e)[:120]}); this is the template."
                break
            errs = check(tw, packet, private)
            if not errs:
                return {"tweets": tw, "errors": [], "model": model, "note": None}
        else:
            note = "The model's draft failed the checker twice (" + "; ".join(errs[:3]) + "); this is the template."
    tw = template_daily(packet, private)
    return {"tweets": tw, "errors": check(tw, packet, private), "model": None, "note": note}


def intent_url(text: str) -> str:
    """X's compose page with the text filled in (the owner still presses Post)."""
    from urllib.parse import quote
    return "https://x.com/intent/post?text=" + quote(text, safe="")


# --- storage (the usage DB)

class XDraftStore:
    COLS = ("id", "kind", "ref", "facts", "tweets", "status", "errors", "model", "note", "created", "done_at")

    def __init__(self, path: str | Path):
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            # status: drafted (waiting for the owner) | failed (didn't pass the checker) | posted | skipped
            self._db.execute("CREATE TABLE IF NOT EXISTS x_draft (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, "
                             "ref TEXT, facts TEXT NOT NULL, tweets TEXT NOT NULL, status TEXT NOT NULL, errors TEXT, "
                             "model TEXT, note TEXT, created INTEGER NOT NULL, done_at INTEGER)")

    def _row(self, r) -> dict:
        d = dict(zip(self.COLS, r))
        d["facts"], d["tweets"], d["errors"] = json.loads(d["facts"]), json.loads(d["tweets"]), json.loads(d["errors"] or "[]")
        return d

    def add(self, kind: str, ref: str, facts: dict, draft: dict, now: float) -> int:
        with self._lock, self._db:
            return self._db.execute(
                "INSERT INTO x_draft (kind, ref, facts, tweets, status, errors, model, note, created) VALUES (?,?,?,?,?,?,?,?,?)",
                (kind, ref, json.dumps(facts, ensure_ascii=False), json.dumps(draft["tweets"], ensure_ascii=False),
                 "failed" if draft["errors"] else "drafted", json.dumps(draft["errors"]), draft.get("model"),
                 draft.get("note"), int(now))).lastrowid

    def get(self, did: int) -> dict | None:
        with self._lock:
            r = self._db.execute(f"SELECT {', '.join(self.COLS)} FROM x_draft WHERE id=?", (did,)).fetchone()
        return self._row(r) if r else None

    def has(self, kind: str, ref: str) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM x_draft WHERE kind=? AND ref=?", (kind, ref)).fetchone() is not None

    def since(self, ts: float) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM x_draft WHERE created >= ?", (int(ts),)).fetchone()[0]

    def count(self, kind: str, since: float) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM x_draft WHERE kind=? AND created >= ?",
                                    (kind, int(since))).fetchone()[0]

    def recent(self, limit: int = 12) -> list[dict]:
        with self._lock:
            rows = self._db.execute(f"SELECT {', '.join(self.COLS)} FROM x_draft ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [self._row(r) for r in rows]

    def open_rows(self, limit: int = 12) -> list[dict]:
        """Drafts still waiting on the owner (drafted, or failed and not dismissed), newest first."""
        with self._lock:
            rows = self._db.execute(f"SELECT {', '.join(self.COLS)} FROM x_draft WHERE status IN ('drafted','failed')"
                                    " ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [self._row(r) for r in rows]

    def done_count(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM x_draft WHERE status IN ('posted','skipped')").fetchone()[0]

    def posted(self, limit: int = 5) -> list[list[str]]:
        with self._lock:
            rows = self._db.execute("SELECT tweets FROM x_draft WHERE status='posted' ORDER BY done_at DESC LIMIT ?",
                                    (limit,)).fetchall()
        return [json.loads(t) for (t,) in rows]

    def set_status(self, did: int, status: str, now: float) -> bool:
        """drafted -> posted | skipped (and back to drafted, to undo); failed -> skipped (dismissed). False if nothing
        changed."""
        with self._lock, self._db:
            cur = self._db.execute("UPDATE x_draft SET status=?, done_at=? WHERE id=? AND (status IN ('drafted','posted','skipped')"
                                   " OR (status='failed' AND ?='skipped')) AND status != ?",
                                   (status, int(now) if status != "drafted" else None, did, status, status))
            return cur.rowcount > 0
