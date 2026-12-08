from undertherug.collect import Budget, fetch_history
from undertherug.config import CollectConfig

from .scenario import BASE_TS, W


def test_paginates_to_exhaustion(scenario_source, now):
    cfg = CollectConfig(page_size=2)
    h = fetch_history(scenario_source, W["BUSY"], cfg, Budget(1000), now_ts=now)
    assert h.complete and h.stop_reason == "exhausted"
    assert len(h.txs) == 301
    assert len({t.signature for t in h.txs}) == 301
    assert [t.ts for t in h.txs] == sorted((t.ts for t in h.txs), reverse=True)


def test_max_txs_cap(scenario_source, now):
    h = fetch_history(scenario_source, W["BUSY"], CollectConfig(max_txs_per_wallet=50, page_size=20), Budget(100), now_ts=now)
    assert len(h.txs) == 50 and not h.complete and h.stop_reason == "max_txs"


def test_window_cuts_history(scenario_source):
    # OLDFRIEND's first funding is a day before BASE_TS; a 1-day window ending just after BASE_TS excludes it.
    h = fetch_history(scenario_source, W["OLDFRIEND"], CollectConfig(window_days=1), Budget(10), now_ts=BASE_TS + 3600)
    assert h.stop_reason == "window" and not h.complete
    assert len(h.txs) == 1


def test_budget_stops_cleanly(scenario_source, now):
    budget = Budget(2)
    h = fetch_history(scenario_source, W["BUSY"], CollectConfig(page_size=10), budget, now_ts=now)
    assert h.stop_reason == "budget" and len(h.txs) == 20 and budget.calls == 2
