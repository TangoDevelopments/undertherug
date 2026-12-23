"""Outbound API calls per UTC day, provider and kind: one process-wide, thread-safe counter that every API client
adds to. The beta app saves the counts to its usage DB every minute (`BetaApp._meter_loop`); /admin and the admin
bot read them from there. Credits are estimates from the providers' published per-call rates (check the provider's
own dashboard for the bill). Stdlib only.
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone

_lock = threading.Lock()
_counts: dict[tuple[str, str, str], int] = {}

# Helius credits per call (Helius's published rates, 2025-26: standard RPC 1, DAS 10, Enhanced Transactions / wallet
# APIs 100, webhook management 100, each delivered webhook event 1). Unknown kinds count 1.
HELIUS_CREDITS = {"enhanced": 100, "rpc": 1, "das": 10, "webhook_api": 100, "webhook_event": 1}
DAS_METHODS = {"getAsset", "getAssetBatch", "getAssetsByOwner", "searchAssets", "getAssetProof", "getTokenAccounts"}


def day(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d") if ts is not None else \
        datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")


def add(provider: str, kind: str, n: int = 1) -> None:
    if n <= 0:
        return
    k = (day(), provider, kind)
    with _lock:
        _counts[k] = _counts.get(k, 0) + n


def drain() -> dict[tuple[str, str, str], int]:
    """Everything counted since the last drain (and reset)."""
    with _lock:
        out = dict(_counts)
        _counts.clear()
    return out


# Solscan Pro API v2: a flat 100 compute units (CU) per call, every endpoint (Solscan's docs, 2026).
SOLSCAN_CU_PER_CALL = 100


def credits(provider: str, kind: str, n: int) -> int:
    """Estimated Helius credits, or Solscan CU, for `n` calls. Other providers: 0."""
    if provider == "helius":
        return n * HELIUS_CREDITS.get(kind, 1)
    if provider == "solscan":
        return n * SOLSCAN_CU_PER_CALL
    return 0
