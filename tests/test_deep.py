"""Deep transfer scan for busy targets (planted KOL-style wallet, separate fixture)."""
import pytest

from undertherug.config import Config
from undertherug.links import build_link_report
from undertherug.score import score_report
from undertherug.sources import FixtureSource

from .scenario import BASE_TS, W, build_busy

NOW = BASE_TS + 60 * 86_400 + 60


@pytest.fixture
def busy_source():
    txs, labels = build_busy()
    return FixtureSource(txs, labels)


def cfg_for(**collect):
    return Config().with_overrides(collect={"target_max_txs": 60, "sol_usd": 150, **collect})


def run(src, hubs, solscan=None, **collect):
    rep = build_link_report(src, W["KOL"], cfg_for(**collect), hubs, now_ts=NOW, solscan=solscan)
    return rep, {s["address"]: s for s in score_report(rep.to_dict())}


def test_capped_history_misses_older_transfers(busy_source, hubs):
    rep, scored = run(busy_source, hubs, deep_transfers="never")
    assert rep.deep_scan is None
    for name in ("SIDE_K1", "SIDE_K2", "OLDFUNDER_K"):
        assert W[name] not in scored, name


def test_deep_scan_finds_older_big_transfers(busy_source, hubs):
    rep, scored = run(busy_source, hubs)
    d = rep.deep_scan
    assert d and d["stop_reason"] == "window"  # history goes on past 365 days (OLDSIDE, day -500)
    assert d["sol_threshold"] == pytest.approx(6.6667)
    assert d["dropped_small"] == 2            # 0.5 SOL to SMALLGUY, 2 SOL to SMALL2
    assert d["kept_unknown_value"] == 4       # 3 memecoin bags + 1 spam push: kept here, filtered later
    assert scored[W["SIDE_K1"]]["families"].get("funding")      # 30 SOL to a fresh wallet
    assert scored[W["SIDE_K2"]]["families"]["direct_transfer"]["reasons"][0]["text"].startswith("transfers both ways")
    assert scored[W["SIDE_K2"]]["band"] in ("likely", "possible")
    assert W["OLDFUNDER_K"] in scored
    assert W["SMALLGUY"] not in scored
    assert W["BAGS"] in scored


def test_deep_scan_skips_swaps_and_respects_its_call_cap(busy_source, hubs):
    h = build_link_report(busy_source, W["KOL"], cfg_for(), hubs, now_ts=NOW)
    assert h.deep_scan["scanned"] == 12  # only the plain transfers older than the capped history
    busy_source.transfer_scan = 10      # small server-side scan window: short and empty pages
    rep, _ = run(busy_source, hubs, deep_max_calls=2)
    assert rep.deep_scan["api_calls"] == 2 and rep.deep_scan["stop_reason"] == "max_calls"
    rep, scored = run(busy_source, hubs)  # empty pages still continue to the end
    assert rep.deep_scan["stop_reason"] == "window" and W["OLDFUNDER_K"] in scored


def test_without_sol_price_sol_cut_falls_back_to_min_funding(busy_source, hubs):
    rep, scored = run(busy_source, hubs, sol_usd=0)
    assert rep.deep_scan["sol_threshold"] is None
    assert rep.deep_scan["dropped_small"] == 0 and W["SMALLGUY"] in scored


def test_deep_scan_window(busy_source, hubs):
    rep, scored = run(busy_source, hubs, deep_window_days=30)
    assert rep.deep_scan["stop_reason"] == "window"
    assert W["OLDFUNDER_K"] not in scored and W["SIDE_K1"] in scored


def test_quiet_target_gets_no_deep_scan(scenario_source, cfg, hubs, now):
    assert build_link_report(scenario_source, W["TARGET"], cfg, hubs, now_ts=now).deep_scan is None


# --- year scan (Solscan finds large legs, Helius parses them, trades are dropped)

def test_year_scan_reaches_past_the_deep_scan(busy_source, hubs):
    rep, scored = run(busy_source, hubs, solscan=busy_source, deep_window_days=30)
    y = rep.year_scan
    assert y and y["stop_reason"] == "done" and y["unparsed"] == 0
    assert y["trades_dropped"] == 5            # the 10-SOL swaps: listed by Solscan, dropped as trades
    assert W["SIDE_K3"] in scored and W["SIDE_K4"] in scored   # day -200 and -100: beyond the 30-day deep scan
    assert W["OLDFUNDER_K"] in scored                           # day -40
    assert W["SMALL2"] not in scored                            # 2 SOL: below the 5 SOL year minimum
    assert W["POOL"] not in scored                              # trade counterparty never becomes a candidate


def test_year_scan_uses_sol_price_for_threshold(busy_source, hubs):
    rep, scored = run(busy_source, hubs, solscan=busy_source, deep_window_days=30, sol_usd=400)  # $1k = 2.5 SOL
    assert rep.year_scan["mins"]["SOL"] == 2.5
    assert W["SMALL2"] not in scored  # 2 SOL < 2.5


def test_year_scan_respects_parse_cap_and_budget(busy_source, hubs):
    rep, _ = run(busy_source, hubs, solscan=busy_source, deep_window_days=30, year_max_parse_calls=0)
    assert rep.year_scan["stop_reason"] == "max_parse_calls" and rep.year_scan["unparsed"] > 0
    assert W["SIDE_K3"] not in {c["address"] for c in rep.candidates}


def test_year_scan_skipped_without_solscan(busy_source, hubs):
    rep, _ = run(busy_source, hubs, deep_window_days=30)
    assert rep.year_scan is None
    assert any("year scan skipped" in t for t in rep.truncated)


def test_one_bad_transaction_id_does_not_sink_the_parse(busy_source, hubs):
    """Live (2026-12-01): a busy wallet's Solscan rows held an id Helius rejects ("invalid transaction-id"),
    which failed the whole lookup. Invalid ids are dropped first; a rejected batch is split to isolate the bad id."""
    from undertherug.context import LookupContext
    from undertherug.config import Config
    from undertherug.sources import SourceError
    from undertherug.yearscan import is_signature, parse_and_filter
    txs = list(busy_source._by_sig)[:40]
    bad = txs[7]

    class Picky(type(busy_source)):
        pass
    src = busy_source
    real = src.get_by_signatures
    calls = []

    def picky(sigs):
        calls.append(len(sigs))
        if bad in sigs:
            raise SourceError("Helius HTTP 400 on parse-by-signature: invalid transaction-id")
        return real(sigs)
    src.get_by_signatures = picky
    ctx = LookupContext(src, Config(), hubs, now_ts=src.latest_ts + 60)
    sigs = txs + ["not-a-signature", "1" * 70]                       # junk that isn't a 64-byte id
    assert not is_signature("not-a-signature") and is_signature(txs[0])
    kept, st = parse_and_filter(ctx, sigs, workers=2, max_calls=10)
    assert st["invalid_ids"] == 2 and st["rejected_ids"] == 1 and st["failed_batches"] == 0
    parsed_ids = {t.signature for t in kept} | set()
    assert bad not in parsed_ids and st["parsed"] == len(txs) - 1     # everything else still parsed
    assert any("skipped 3 transaction ids" in t for t in ctx.truncated)
    assert len(calls) <= 1 + 2 * 6                                     # bisecting costs a handful of calls


def _active_trader():
    """Not busy (a swap a day: the first page spans 100 days), but more history than the window keeps. A big
    transfer 200 days ago to OLD_SIDE is outside the window; a small one 20 days ago to NEAR stays inside."""
    from .scenario import JUPITER, Builder, addr
    b, now, day = Builder(), NOW - 60, 86_400
    b.transfer(now - 200 * day, W["KOL"], addr("OLD_SIDE"), 20)
    for i in range(150):
        b.swap(now - i * day - 3600, W["KOL"], JUPITER, 1, W["TOKEN_X"])
    b.transfer(now - 20 * day, W["KOL"], addr("NEAR"), 3)
    return FixtureSource(b.txs, {})


def test_year_scan_runs_for_a_history_cut_at_the_window(hubs):
    """Live (2026-12-02): a 2,206-tx trader wasn't busy, so its history stopped at 90 days and the year scan
    never ran: older large transfers were never looked at. Now a window-cut target gets the year scan alone."""
    from .scenario import addr
    src = _active_trader()
    kw = dict(window_days=60, target_window_min_txs=30, target_max_txs=3000)
    rep, _ = run(src, hubs, solscan=src, **kw)
    found = {c["address"] for c in rep.candidates}
    assert not rep.busy and rep.year_scan and rep.year_scan["kept"] >= 1
    assert addr("OLD_SIDE") in found and addr("NEAR") in found
    assert rep.deep_scan is None and rep.recent_scan is None              # the year scan only
    # switched off, or no Solscan key: the old behaviour (window only)
    rep, _ = run(src, hubs, solscan=src, year_scan_window_cut=False, **kw)
    assert rep.year_scan is None and addr("OLD_SIDE") not in {c["address"] for c in rep.candidates}
    rep, _ = run(src, hubs, **kw)
    assert rep.year_scan is None
    # a whole history inside the window needs no scan
    rep, _ = run(src, hubs, solscan=src, window_days=400, target_window_min_txs=30, target_max_txs=3000)
    assert rep.year_scan is None and addr("OLD_SIDE") in {c["address"] for c in rep.candidates}
