"""`utr inspect ADDRESS`: dump one wallet's recent transactions as the tool sees them (debugging).

One page by default (1 API call). Shows, per tx: time, type/source, programs (labelled), fee payer,
every SOL and token movement, and whether the tool would treat it as a trade.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from .collect import Budget, fetch_history
from .filters import is_trade
from .models import WSOL_MINT, sol

STABLES = {"EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "USDC", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "USDT",
           "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB": "USD1", WSOL_MINT: "wSOL"}


def _s(a: str) -> str:
    return a if len(a) <= 12 else f"{a[:4]}…{a[-4:]}"


def inspect_wallet(source, address: str, cfg, hubs, *, limit: int = 100, now_ts: int | None = None) -> str:
    import time
    now = int(now_ts if now_ts is not None else time.time())
    c = cfg.collect.__class__(**{**cfg.collect.__dict__, "window_days": 0, "page_size": min(100, limit)})
    h = fetch_history(source, address, c, Budget(max(1, (limit + 99) // 100)), now_ts=now, max_txs=limit)
    me = lambda a: "ME" if a == address else (hubs.label(a) and f"{_s(a)}[{hubs.label(a)}]") or _s(a)
    out = [f"{address}: {len(h.txs)} txs shown (history {'complete' if h.complete else 'partial: ' + h.stop_reason}), "
           f"{h.api_calls} API call(s)", ""]
    payers, flows = Counter(), Counter()
    for tx in h.txs:
        ts = datetime.fromtimestamp(tx.ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        progs = ",".join(hubs.label(p) or _s(p) for p in sorted(tx.programs))
        flag = " TRADE" if is_trade(tx, hubs) else ""
        flag += " FAILED" if tx.failed else ""
        payers[me(tx.fee_payer)] += 1
        out.append(f"{ts} {tx.signature[:12]}… {tx.type}/{tx.source}{flag}  payer={me(tx.fee_payer)}  progs={progs}")
        for n in tx.native:
            if address in (n.src, n.dst):
                out.append(f"    SOL  {me(n.src)} -> {me(n.dst)}  {sol(n.lamports):.6f}")
                flows[("out" if n.src == address else "in", "SOL", me(n.dst if n.src == address else n.src))] += 1
        for t in tx.tokens:
            if address in (t.src, t.dst) or t.src_token_account == address or t.dst_token_account == address:
                name = STABLES.get(t.mint, _s(t.mint))
                out.append(f"    TOK  {me(t.src) if t.src else '(none)'} -> {me(t.dst) if t.dst else '(none: burn?)'}  "
                           f"{t.amount:g} {name}")
                flows[("out" if t.src == address else "in", name, me(t.dst if t.src == address else t.src))] += 1
    out += ["", "fee payers: " + ", ".join(f"{k}×{v}" for k, v in payers.most_common(5)),
            "flows (direction, asset, counterparty) × count:"]
    out += [f"    {d:3} {a:6} {cp}  ×{n}" for (d, a, cp), n in flows.most_common(25)]
    out += ["", "full addresses of counterparties above (for follow-up `utr inspect`):"]
    full: dict[str, str] = {}
    for tx in h.txs:
        for a in [n.src for n in tx.native] + [n.dst for n in tx.native] + [t.src for t in tx.tokens] + [t.dst for t in tx.tokens]:
            if a and a != address:
                full.setdefault(me(a), a)
    seen = []
    for (_, _, cp), _n in flows.most_common(25):
        if cp in full and cp not in seen:
            seen.append(cp)
            out.append(f"    {cp:28} {full[cp]}")
    return "\n".join(out)
