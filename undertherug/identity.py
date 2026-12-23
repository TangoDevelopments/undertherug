"""Known identities for candidate wallets (Helius wallet identity API: POST /v1/wallet/batch-identity).

Helius names exchanges, protocol accounts and some public people ("Binance Hot Wallet 2", "Jupiter Perps Vault
Authority", "Cooker @CookerFlips"). A wallet it identifies as anything other than an individual is a service, not
someone's side wallet, so scoring leaves it out (score.score_report), the way it already leaves out exchange
deposit addresses. People and flagged wallets (e.g. "Pump.fun Serial Deployer", category "Exploiter, Hackers &
Scams") stay in: they rank on the evidence like anyone else. Their names and flags are shown only on the owner's
local pages (`utr label`), never on public pages: no identity claims about linked wallets.

Coverage is sparse (on 2026-12-01, 3 of 162 strong/possible wallets across the saved lookups were known), but it
is cheap: 100 wallets per call, and answers are cached for 30 days (unknown ones too).
"""
from __future__ import annotations

import time

CHUNK = 100
TTL_S = 30 * 86400


def compact(raw: dict) -> dict:
    """What we keep from a Helius identity: type, category, name, tags (no icons or domain names)."""
    return {"type": raw.get("type") or "unknown", "category": raw.get("category"), "name": raw.get("name"),
            "tags": list(raw.get("tags") or [])[:8]}


def is_known(ident: dict | None) -> bool:
    return bool(ident) and (ident.get("type") or "unknown") != "unknown"


# kept in the ranking: people, and flagged wallets (a "Pump.fun Serial Deployer" may well be a trader's own wallet)
PERSON_LIKE = ("Individual", "Exploiter, Hackers & Scams")


def is_service(ident: dict | None) -> bool:
    """An exchange, trading bot, market maker, fee or protocol account: known to Helius, and not a person or a
    flagged wallet that someone may run on the side."""
    return is_known(ident) and ident.get("category") not in PERSON_LIKE


def fetch_identities(source, addresses: list[str], *, cache=None, budget=None, now: int | None = None) -> dict:
    """{address: compact identity} for the known ones among `addresses`. Uses the cache first; sources without
    an `identities` method (older fixtures, replays without the data) return {}."""
    get = getattr(source, "identities", None)
    if get is None or not addresses:
        return {}
    now = int(now if now is not None else time.time())
    seen: dict[str, dict] = {}
    todo = []
    for a in dict.fromkeys(addresses):
        hit = cache.identity(a, max_age_s=TTL_S, now=now) if cache is not None and hasattr(cache, "identity") else None
        if hit is not None:
            seen[a] = hit
        else:
            todo.append(a)
    for i in range(0, len(todo), CHUNK):
        chunk = todo[i:i + CHUNK]
        if budget is not None:  # one call; never blocks a lookup that ran out of budget elsewhere
            budget.max_api_calls += 1
            budget.take()
        got = {a: compact(r) for a, r in (get(chunk) or {}).items()}
        for a in chunk:
            seen[a] = got.get(a, {"type": "unknown"})
            if cache is not None and hasattr(cache, "save_identity"):
                cache.save_identity(a, seen[a], now=now)
    return {a: v for a, v in seen.items() if is_known(v)}


def ensure_identities(rep: dict, source, *, cache=None, now: int | None = None) -> dict:
    """Reports saved before the identity check (result cache, reports/ files) get it on the way out, so known
    exchanges and protocol accounts drop out of old reports too. Costs one call per 100 candidates the first
    time, then nothing (identities are cached). Never fails: on an error the report is returned as it was."""
    if not isinstance(rep, dict) or "identities" in rep or "candidates" not in rep:
        return rep
    try:
        rep["identities"] = fetch_identities(source, [c["address"] for c in rep["candidates"]], cache=cache, now=now)
    except Exception:  # noqa: BLE001 - an old report without identities is still a valid report
        pass
    return rep
