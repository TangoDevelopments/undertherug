"""Bounded history collection with a per-lookup API budget."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable

from .config import CollectConfig
from .models import History
from .sources.base import DataSource


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Budget:
    max_api_calls: int
    calls: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    @property
    def remaining(self) -> int:
        return self.max_api_calls - self.calls

    def take(self) -> None:
        """Thread-safe: the year scan and the deep scan draw from one budget at the same time."""
        with self._lock:
            if self.calls >= self.max_api_calls:
                raise BudgetExceeded
            self.calls += 1


def fetch_history(
    source: DataSource,
    address: str,
    cfg: CollectConfig,
    budget: Budget,
    *,
    now_ts: int,
    max_txs: int | None = None,
    degree_cap: int | None = None,
    skip_for_degree: Callable | None = None,
    before: str | None = None,
    use_window: bool = True,
    window_min_txs: int = 0,
    since_ts: int | None = None,
) -> History:
    """Page newest-first until: history exhausted, window passed, tx cap hit, budget gone, or
    (if `degree_cap` is given) the wallet already has more unique counterparties than the cap,
    at which point it is a hub/bot and further pages would only burn budget.
    The window only applies once `window_min_txs` txs are kept, so a dormant wallet still shows its latest
    activity; `use_window=False` (the target) ignores it: busy wallets are bounded by the tx cap instead.
    `before`: start below this signature (continue an earlier fetch)."""
    seen: set[str] = set()
    cap = max_txs if max_txs is not None else cfg.max_txs_per_wallet
    since = now_ts - cfg.window_days * 86_400 if (use_window and cfg.window_days > 0) else None
    if since_ts is not None:  # explicit start (co-trading: reach back to the target's trading window)
        since, window_min_txs = since_ts, 0
    txs, calls = [], 0
    while True:
        if len(txs) >= cap:
            return History(address, txs[:cap], complete=False, stop_reason="max_txs", api_calls=calls)
        try:
            budget.take()
        except BudgetExceeded:
            return History(address, txs, complete=False, stop_reason="budget", api_calls=calls)
        calls += 1
        req = min(cfg.page_size, cap - len(txs))
        page = source.get_transactions(address, before=before, limit=req)
        for tx in page:
            # Past the window: stop once the minimum is kept, unless the wallet is nearing the degree cap
            # (an old hub must still be recognised as one; a normal dormant wallet stops here).
            near_hub = degree_cap is not None and len(seen) >= degree_cap // 2
            if since is not None and tx.ts < since and len(txs) >= window_min_txs and not near_hub:
                return History(address, txs, complete=False, stop_reason="window", api_calls=calls)
            txs.append(tx)
            if degree_cap is not None and not (skip_for_degree and skip_for_degree(tx)):
                seen |= tx.counterparties(address)
        if degree_cap is not None and len(seen) > degree_cap:
            return History(address, txs, complete=False, stop_reason="degree_cap", api_calls=calls)
        if len(page) < req:
            return History(address, txs, complete=True, stop_reason="exhausted", api_calls=calls)
        before = page[-1].signature


def top_up(source: DataSource, cached: History, cfg: CollectConfig, budget: Budget, *, max_pages: int
           ) -> tuple[list, int, bool]:
    """Fetch only what is newer than a cached history: page newest-first until a cached signature appears.
    Returns (new txs newest-first, api calls, met). met=False: no cached tx within max_pages (or budget
    ran out), so the gap can't be closed and the caller should refetch."""
    known = {t.signature for t in cached.txs}
    new, before, calls = [], None, 0
    while calls < max_pages:
        try:
            budget.take()
        except BudgetExceeded:
            return new, calls, False
        calls += 1
        page = source.get_transactions(cached.address, before=before, limit=cfg.page_size)
        for tx in page:
            if tx.signature in known:
                return new, calls, True
            new.append(tx)
        if len(page) < cfg.page_size:
            return new, calls, True  # reached the start of history (cached history was empty)
        before = page[-1].signature
    return new, calls, False
