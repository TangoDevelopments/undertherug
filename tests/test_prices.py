"""Live SOL price: precedence, caching, failure handling (no network: the fetcher is stubbed)."""
from dataclasses import replace

from undertherug.cache import Cache
from undertherug.config import Config
from undertherug.prices import FALLBACK_SOL_USD, sol_usd


def with_key(cfg):
    return replace(cfg, prices=replace(cfg.prices, api_key="test-key"))


def test_live_price_used_and_cached(tmp_path):
    cache = Cache(tmp_path / "c.sqlite")
    calls = []
    fetch = lambda key: calls.append(key) or 91.5
    cfg = with_key(Config())
    assert sol_usd(cfg, cache, fetch=fetch) == (91.5, "coinmarketcap")
    assert sol_usd(cfg, cache, fetch=fetch) == (91.5, "coinmarketcap (cached)")
    assert len(calls) == 1


def test_manual_override_wins(tmp_path):
    cfg = with_key(Config()).with_overrides(activity={"sol_usd": 80})
    assert sol_usd(cfg, None, fetch=lambda k: 999) == (80, "config (activity.sol_usd)")


def test_failure_falls_back(tmp_path):
    def boom(key):
        raise RuntimeError("down")
    cache = Cache(tmp_path / "c.sqlite")
    cfg = with_key(Config())
    cache.save_price("SOL", 88.0, 0)  # very old
    assert sol_usd(cfg, cache, fetch=boom) == (88.0, "coinmarketcap (stale cache)")
    assert sol_usd(with_key(Config()).with_overrides(collect={"sol_usd": 200}), None, fetch=boom)[1] in (
        "config (collect.sol_usd)", "coinmarketcap (stale cache)")
    assert sol_usd(Config(), None) == (FALLBACK_SOL_USD, "fallback")  # no key at all
