"""AI judge (build step 4): a second opinion on possible-band wallets, read from their evidence packets only.

Shape (owner, 2026-12-01; shipped after the offline eval of 2026-12-11, README "AI judge"):
- Only wallets the scoring put in the possible band are judged. A verdict moves a wallet one band at most
  (possible -> strong or possible -> weak), by an adjustment of -20..+20 points on the script score.
- Every verdict must cite signatures that appear in its packet; a verdict that cites none, or any signature that
  is not in the packet, is kept as rejected and changes nothing. The model never sees anything but the packet, and
  its output never creates a link: wallets outside the ranked list are never touched.
- Verdicts are cached per evidence-packet hash (with the model and prompt version), so a refresh re-judges only
  the wallets whose evidence changed. Fields that drift on every refresh (balance, days since last activity, recent
  trades, transaction counts) are left out of the hash.
- Judging runs on background threads after a report is scored; pages never wait for it. Wallets of reports made
  in the last hour (new lookups, refreshes) go ahead of older reports' backfill; UTR_JUDGE_WORKERS calls at once
  (default 4). Off unless UTR_JUDGE_MODEL is set (and ANTHROPIC_API_KEY); capped per UTC day (UTR_JUDGE_PER_DAY).
Stdlib only: the model is called over urllib, like jabs.py and xdrafts.py.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import logging
import os
import queue
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger("undertherug.judge")

PROMPT_VERSION = 1
MAX_ADJ = 20
DEFAULT_PER_DAY = 3000   # model calls per UTC day (Haiku 5.5: ~$0.001 each, so ~$3/day at most)
DEFAULT_WORKERS = 4      # model calls at once (~7.5 s each with Haiku 5.5)

SYSTEM = """You review on-chain evidence that two Solana wallets are controlled by the same owner.
You get one evidence packet: structured facts produced by deterministic scripts (transfers, funding, shared
destinations, co-trades), each with its transaction signature. Judge only from the packet; never assume facts that
are not in it. Typical innocent explanations: a friend or business partner paying or repaying (often one exchange,
in different assets), a payout or exchange service, a shared exchange deposit address used by unrelated people,
copy-trading, active memecoin traders overlapping on popular tokens by chance. Typical same-owner patterns: money
going back and forth many times, the target funding fresh wallets that then trade or send funds back, splitting
token positions across wallets, trading the same tokens in the same slot.
Answer with the verdict object. adjustment is in points (-20..20) on the script score; use 0 when the packet does not
clearly support moving it. cited_signatures must be signatures that appear in the packet. Say "strongly linked
on-chain", never "same person"."""

VERDICT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["wallet_class", "link_strength", "confidence", "adjustment", "reasons", "cited_signatures",
                 "concerns"],
    "properties": {
        "wallet_class": {"enum": ["personal_trader", "exchange_custodial", "bot_mev", "protocol", "spam_dust",
                                  "burner", "unknown"]},
        "link_strength": {"enum": ["strong", "plausible", "coincidental", "infrastructure_mediated",
                                   "insufficient_evidence"]},
        "confidence": {"type": "number"},
        "adjustment": {"type": "integer"},
        "reasons": {"type": "array", "items": {"type": "string"}},
        "cited_signatures": {"type": "array", "items": {"type": "string"}},
        "concerns": {"type": "array", "items": {"type": "string"}},
    },
}  # schemas/verdict.schema.json without the numeric / size limits structured outputs don't take (clamped here)

# candidate_profile fields that change on every refresh without the evidence changing
_DRIFT = ("days_since_last_activity", "balance_usd", "recent_trades", "tx_count", "unique_counterparties")


def packet_sigs(packet: dict) -> set[str]:
    out = set()
    for ln in packet.get("links") or []:
        for k in ("sig", "target_sig"):
            if ln.get(k):
                out.add(ln[k])
    return out


def packet_hash(packet: dict, model: str) -> str:
    stable = dict(packet)
    prof = dict(stable.get("candidate_profile") or {})
    for k in _DRIFT:
        prof.pop(k, None)
    stable["candidate_profile"] = prof
    blob = json.dumps({"p": stable, "m": model, "v": PROMPT_VERSION}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


_WORDING = ((re.compile(r"\bsame[- ](?:person|people|owner|individual)\b", re.I), "linked-wallet"),
            (re.compile(r"\bcommon (?:control|ownership)\b", re.I), "a strong on-chain link"))


def plain(text) -> str:
    """Site wording (CLAUDE.md rules): "strongly linked on-chain", never "same person" / "same owner"."""
    text = str(text)[:400]
    for rx, sub in _WORDING:
        text = rx.sub(sub, text)
    return text


def check_verdict(v: dict, packet: dict) -> dict:
    """A clean verdict: adjustment clamped to -20..20, confidence to 0..1, lists trimmed. "rejected" (adjustment 0)
    when it cites no signature or any signature that is not in the packet."""
    sigs = packet_sigs(packet)
    cited = [s for s in (v.get("cited_signatures") or []) if isinstance(s, str)]
    bad = [s for s in cited if s not in sigs]
    try:
        adj = max(-MAX_ADJ, min(MAX_ADJ, int(v.get("adjustment") or 0)))
        conf = max(0.0, min(1.0, float(v.get("confidence") or 0)))
    except (TypeError, ValueError):
        adj, conf, bad = 0, 0.0, bad or ["bad adjustment"]
    rejected = bool(bad) or not cited
    return {
        "wallet_class": v.get("wallet_class") or "unknown",
        "link_strength": v.get("link_strength") or "insufficient_evidence",
        "confidence": round(conf, 2),
        "adjustment": 0 if rejected else adj,
        "reasons": [plain(x) for x in (v.get("reasons") or [])][:8],
        "concerns": [plain(x) for x in (v.get("concerns") or [])][:8],
        "cited_signatures": [] if rejected else cited[:20],
        "rejected": rejected,
    }


def call_model(key: str, model: str, packet: dict, timeout: float = 90) -> tuple[dict | None, dict]:
    """One Messages API call with the verdict schema as structured output. (verdict or None on refusal, usage)."""
    body = json.dumps({
        "model": model, "max_tokens": 4000, "system": SYSTEM,
        "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": VERDICT_SCHEMA}},
        "messages": [{"role": "user", "content": "Evidence packet:\n" + json.dumps(packet)}],
    }).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, method="POST", headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read())
    usage = out.get("usage") or {}
    if out.get("stop_reason") == "refusal":
        return None, usage
    text = "".join(b.get("text", "") for b in out.get("content") or [] if b.get("type") == "text")
    return json.loads(text), usage


def band_for(score: float, sc) -> str:
    return "likely" if score >= sc.likely_min else "possible" if score >= sc.possible_min else "weak"


def apply_verdicts(ranked: list[dict], get, model: str, sc) -> list[tuple[str, str, dict]]:
    """Apply cached verdicts to a score_report() list in place (possible band only, one band at most) and re-rank.
    Returns [(hash, address, packet)] for possible-band wallets with no verdict yet. `get(hash)` -> verdict | None."""
    missing = []
    changed = False
    for s in ranked:
        if s.get("band") != "possible" or not s.get("packet"):
            continue
        h = packet_hash(s["packet"], model)
        v = get(h)
        if v is None:
            missing.append((h, s["address"], s["packet"]))
            continue
        if v.get("rejected"):
            continue
        before = s["score"]
        new = round(before + v["adjustment"], 1)
        s["judge"] = {"model": model, "score_before": before, "band_before": "possible",
                      "adjustment": v["adjustment"], "link_strength": v["link_strength"],
                      "wallet_class": v["wallet_class"], "confidence": v["confidence"],
                      "reasons": v["reasons"], "concerns": v["concerns"], "cited": v["cited_signatures"]}
        if new != before:
            s["score"], s["band"] = new, band_for(new, sc)  # possible +/- 20 can only reach the next band
            changed = True
    if changed:
        ranked.sort(key=lambda s: (s["score"], len(s.get("independent_families") or ()),
                                   len(s.get("signatures") or ())), reverse=True)
        for i, s in enumerate(ranked, 1):
            s["rank"] = i
    return missing


class JudgeStore:
    """Verdicts by packet hash (a table in the usage DB), plus a per-target stamp so page memos know to rebuild."""

    def __init__(self, path: str | Path):
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute("CREATE TABLE IF NOT EXISTS judge_verdict (hash TEXT PRIMARY KEY, target TEXT NOT NULL, "
                             "address TEXT NOT NULL, model TEXT NOT NULL, verdict TEXT NOT NULL, "
                             "in_tokens INTEGER, out_tokens INTEGER, created INTEGER NOT NULL)")
            self._db.execute("CREATE INDEX IF NOT EXISTS judge_verdict_target ON judge_verdict (target)")
        self._memo: dict[str, dict | None] = {}
        self._stamps: dict[str, int] = {}

    def get(self, h: str) -> dict | None:
        if h in self._memo:
            return self._memo[h]
        with self._lock:
            r = self._db.execute("SELECT verdict FROM judge_verdict WHERE hash=?", (h,)).fetchone()
        v = json.loads(r[0]) if r else None
        if v is not None:
            self._memo[h] = v
        return v

    def put(self, h: str, target: str, address: str, model: str, verdict: dict, usage: dict, now: float) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO judge_verdict VALUES (?,?,?,?,?,?,?,?)",
                             (h, target, address, model, json.dumps(verdict), int(usage.get("input_tokens") or 0),
                              int(usage.get("output_tokens") or 0), int(now)))
        self._memo[h] = verdict
        self._stamps.pop(target, None)

    def stamp(self, target: str) -> int:
        """Changes whenever a verdict for this target is written: part of the page memo keys."""
        if target not in self._stamps:
            with self._lock:
                r = self._db.execute("SELECT COUNT(*), COALESCE(MAX(created), 0) FROM judge_verdict WHERE target=?",
                                     (target,)).fetchone()
            self._stamps[target] = int(r[0]) * 10_000_000_000 + int(r[1])
        return self._stamps[target]

    def calls_since(self, ts: float) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM judge_verdict WHERE created >= ?", (int(ts),)).fetchone()[0]

    def stats(self, since: float) -> dict:
        with self._lock:
            n, i, o, rej, up, down = self._db.execute(
                "SELECT COUNT(*), COALESCE(SUM(in_tokens),0), COALESCE(SUM(out_tokens),0), "
                "SUM(json_extract(verdict,'$.rejected')), SUM(json_extract(verdict,'$.adjustment') > 0), "
                "SUM(json_extract(verdict,'$.adjustment') < 0) FROM judge_verdict WHERE created >= ?",
                (int(since),)).fetchone()
        return {"verdicts": n, "in_tokens": i, "out_tokens": o, "rejected": rej or 0, "up": up or 0,
                "down": down or 0}


class Judge:
    """The background judge. `want(target, missing, urgent)` queues wallets; `workers` threads (UTR_JUDGE_WORKERS,
    default 4) call the model one wallet each at a time, urgent ones first (new lookups and refreshes ahead of the
    backfill of older reports), and store the checked verdicts. `on_done(target)` runs once a target has nothing
    left queued or in flight (its page memo refreshes then, not after every verdict)."""

    URGENT, BACKFILL = 0, 1

    def __init__(self, store: JudgeStore, model: str, key: str, *, per_day: int = DEFAULT_PER_DAY,
                 workers: int = DEFAULT_WORKERS, call=None, clock=time.time, on_done=None):
        self.store, self.model, self.key, self.per_day = store, model, key, per_day
        self.workers = max(1, workers)
        self.call = call or call_model
        self.clock, self.on_done = clock, on_done
        self._q: queue.PriorityQueue = queue.PriorityQueue()
        self._seq = itertools.count()
        self._pending: dict[str, int] = {}       # packet hash -> priority queued at
        self._left: dict[str, int] = {}          # target -> wallets queued or in flight
        self._wrote: set[str] = set()            # targets with a new verdict since their last on_done
        self._inflight = 0                       # calls reserved against the daily cap, not stored yet
        self._lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self.last_error: str | None = None

    @classmethod
    def from_env(cls, store: JudgeStore, **kw) -> "Judge | None":
        model = os.environ.get("UTR_JUDGE_MODEL", "").strip()
        key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if not model or not key:
            return None

        def num(name, default):
            try:
                return int(os.environ.get(name, default))
            except ValueError:
                return default
        return cls(store, model, key, per_day=num("UTR_JUDGE_PER_DAY", DEFAULT_PER_DAY),
                   workers=num("UTR_JUDGE_WORKERS", DEFAULT_WORKERS), **kw)

    def start(self) -> "Judge":
        while len(self._threads) < self.workers:
            t = threading.Thread(target=self._work, name=f"utr-judge-{len(self._threads) + 1}", daemon=True)
            t.start()
            self._threads.append(t)
        return self

    def apply(self, target: str, ranked: list[dict], sc, *, queue_missing: bool = True, urgent: bool = False) -> None:
        missing = apply_verdicts(ranked, self.store.get, self.model, sc)
        if missing and queue_missing:
            self.want(target, missing, urgent=urgent)

    def want(self, target: str, missing: list[tuple[str, str, dict]], urgent: bool = False) -> None:
        """Queue wallets. A wallet already queued as backfill is queued again as urgent (the stale entry is
        skipped when it comes up)."""
        prio = self.URGENT if urgent else self.BACKFILL
        with self._lock:
            for h, address, packet in missing:
                was = self._pending.get(h)
                if was is not None and was <= prio:
                    continue
                if was is None:
                    self._left[target] = self._left.get(target, 0) + 1
                self._pending[h] = prio
                self._q.put((prio, next(self._seq), target, h, address, packet))

    def queued(self) -> int:
        with self._lock:
            return len(self._pending)

    def _day_start(self) -> float:
        now = self.clock()
        return now - now % 86400

    def _reserve(self) -> bool:
        with self._lock:
            if self.store.calls_since(self._day_start()) + self._inflight >= self.per_day:
                return False
            self._inflight += 1
            return True

    def judge_one(self, target: str, h: str, address: str, packet: dict) -> bool:
        """One wallet: call the model (within the daily cap) and store the checked verdict. True when stored."""
        if self.store.get(h) is not None:
            return False
        if not self._reserve():
            self.last_error = "daily cap reached"
            log.warning("judge: daily cap of %d reached; %s left for later", self.per_day, address[:6])
            return False
        try:
            try:
                raw, usage = self.call(self.key, self.model, packet)
            except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
                self.last_error = str(e)[:200]
                log.warning("judge: model call failed for %s: %s", address[:6], self.last_error)
                return False          # not stored: tried again the next time the page is built
            v = check_verdict(raw, packet) if raw is not None else {
                "wallet_class": "unknown", "link_strength": "insufficient_evidence", "confidence": 0.0,
                "adjustment": 0, "reasons": [], "concerns": ["refused"], "cited_signatures": [], "rejected": True}
            self.store.put(h, target, address, self.model, v, usage or {}, self.clock())
            return True
        finally:
            with self._lock:
                self._inflight -= 1

    def _finish(self, target: str, h: str, wrote: bool) -> None:
        with self._lock:
            self._pending.pop(h, None)
            if wrote:
                self._wrote.add(target)
            left = self._left.get(target, 1) - 1
            if left > 0:
                self._left[target] = left
                return
            self._left.pop(target, None)
            notify = target in self._wrote
            self._wrote.discard(target)
        if notify and self.on_done is not None:
            try:
                self.on_done(target)
            except Exception:  # noqa: BLE001 - a memo refresh must not stop the judge
                log.exception("judge: on_done failed")

    def run_one(self, target: str, items: list[tuple[str, str, dict]]) -> int:
        """Judge one target's wallets now, in this thread (tests). Returns verdicts written."""
        done = 0
        for h, address, packet in items:
            done += self.judge_one(target, h, address, packet)
        if done and self.on_done is not None:
            self.on_done(target)
        return done

    def _work(self) -> None:
        while True:
            prio, _, target, h, address, packet = self._q.get()
            with self._lock:
                stale = self._pending.get(h) != prio      # re-queued as urgent: that entry does the work
            if stale:
                continue
            wrote = False
            try:
                wrote = self.judge_one(target, h, address, packet)
            except Exception:  # noqa: BLE001
                log.exception("judge: wallet %s failed", address[:6])
            finally:
                self._finish(target, h, wrote)
