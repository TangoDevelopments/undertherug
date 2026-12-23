"""Live SOL price from CoinMarketCap (stdlib HTTP), cached for `max_age_min`.

Key from the CMC_API_KEY environment variable only (free Basic plan is enough: one call per lookup at most,
fewer with the cache). Used to value balances (activity labels). Order of precedence:
  activity.sol_usd (manual override) > live CoinMarketCap > collect.sol_usd (cut-off price) > $150 fallback.
Memecoins aren't priced here (most pump.fun tokens aren't listed).
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

CMC_URL = "https://pro-api.coinmarketcap.com/v2/cryptocurrency/quotes/latest?id=5426&convert=USD"  # 5426 = SOL
FALLBACK_SOL_USD = 150.0
_memo: dict[str, tuple[float, float]] = {}  # in-process cache when no SQLite cache is given


def fetch_cmc_sol_usd(api_key: str, timeout_s: float = 10.0) -> float:
    req = urllib.request.Request(CMC_URL, headers={"X-CMC_PRO_API_KEY": api_key, "Accept": "application/json",
                                                   "User-Agent": "undertherug/0.1"})
    from . import meter
    meter.add("cmc", "api")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"CoinMarketCap HTTP {e.code}") from None  # never echo the key
    except urllib.error.URLError as e:
        raise RuntimeError(f"CoinMarketCap network error: {e.reason}") from None
    data = raw.get("data") or {}
    entry = data.get("5426") or (data.get("SOL") or [None])[0] if isinstance(data, dict) else None
    price = (((entry or {}).get("quote") or {}).get("USD") or {}).get("price")
    if not isinstance(price, (int, float)) or price <= 0:
        raise RuntimeError("CoinMarketCap: no SOL price in response")
    return float(price)


def sol_usd(cfg, cache=None, *, fetch=fetch_cmc_sol_usd) -> tuple[float, str]:
    """(price, source). Never raises: falls back down the precedence list and says which one it used."""
    if cfg.activity.sol_usd:
        return cfg.activity.sol_usd, "config (activity.sol_usd)"
    key = cfg.prices.api_key
    if key and cfg.prices.source == "coinmarketcap":
        now = time.time()
        cached = cache.price("SOL") if cache is not None else _memo.get("SOL")
        if cached and now - cached[1] < cfg.prices.max_age_min * 60:
            return cached[0], "coinmarketcap (cached)"
        try:
            p = fetch(key)
            if cache is not None:
                cache.save_price("SOL", p, now)
            else:
                _memo["SOL"] = (p, now)
            return p, "coinmarketcap"
        except RuntimeError:
            if cached:
                return cached[0], "coinmarketcap (stale cache)"
    if cfg.collect.sol_usd:
        return cfg.collect.sol_usd, "config (collect.sol_usd)"
    return FALLBACK_SOL_USD, "fallback"
