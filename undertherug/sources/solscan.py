"""Solscan Pro API (stdlib HTTP): account/transfer with per-token amount filters, parallel pages.

Used only to *find* a busy wallet's large SOL / wSOL / stablecoin movements over a long window.
Its rows include trade legs (a swap's SOL leg is an ordinary transfer), so the signatures are handed
to Helius to parse and the normal filters drop the trades.
Notes from live tests (2026-11-30, Lite plan): the documented USD `value[]` filter is ignored;
`amount[]` with `token` works; pages are numbered, so they can be fetched concurrently.
"""
from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from ..config import SolscanConfig
from .base import SourceError

NATIVE_SOL = "So11111111111111111111111111111111111111111"  # Solscan's token id for native SOL
PAGE_SIZE = 100


class SolscanSource:
    name = "solscan"

    def __init__(self, cfg: SolscanConfig, *, max_retries: int = 4):
        if not cfg.api_key:
            raise SourceError("SOLSCAN_API_KEY is not set")
        self.cfg = cfg
        self.max_retries = max_retries

    def big_transfers(self, address: str, *, since_ts: int, mins: dict[str, float]) -> tuple[list[dict], int, bool]:
        """Rows for every leg of `address` whose asset meets its minimum since `since_ts`.
        `mins` maps "SOL" or a mint to the smallest amount kept. Returns (rows, api_calls, capped)."""
        rows: list[dict] = []
        calls = 0
        for asset, lo in mins.items():
            token = NATIVE_SOL if asset == "SOL" else asset
            r, c, capped = self._pages(address, since_ts, self.cfg.max_calls - calls, token=token, lo=lo)
            rows += r
            calls += c
            if capped:
                return rows, calls, True
        return rows, calls, False

    def all_transfers(self, address: str, *, since_ts: int, max_calls: int) -> tuple[list[dict], int, bool]:
        """Every non-zero token/SOL transfer leg of `address` since `since_ts` (trade legs and spam included).
        Returns (rows, api_calls, capped)."""
        return self._pages(address, since_ts, max_calls)

    def _pages(self, address: str, since_ts: int, max_calls: int, *, token: str | None = None,
               lo: float | None = None) -> tuple[list[dict], int, bool]:
        rows: list[dict] = []
        calls, page = 0, 1
        with ThreadPoolExecutor(self.cfg.workers) as ex:
            while True:
                if calls >= max_calls:
                    return rows, calls, True
                n = min(self.cfg.workers, max_calls - calls)
                batch = list(ex.map(lambda p: self._page(address, since_ts, p, token, lo), range(page, page + n)))
                calls += n
                done = False
                for b in batch:
                    rows += b
                    done = done or len(b) < PAGE_SIZE
                if done:
                    return rows, calls, False
                page += n

    def _page(self, address: str, since_ts: int, page: int, token: str | None, lo: float | None) -> list[dict]:
        params = [("address", address), ("page_size", PAGE_SIZE), ("page", page), ("sort_order", "desc"),
                  ("from_time", since_ts), ("activity_type[]", "ACTIVITY_SPL_TRANSFER"), ("exclude_amount_zero", "true")]
        if token:
            params.append(("token", token))
        if lo is not None:
            params += [("amount[]", lo), ("amount[]", 10**15)]
        url = f"{self.cfg.base_url.rstrip('/')}/v2.0/account/transfer?{urllib.parse.urlencode(params)}"
        raw = self._get_json(url)
        if not isinstance(raw, dict) or not raw.get("success", False):
            raise SourceError(f"unexpected Solscan response: {str(raw)[:200]}")
        return raw.get("data") or []

    def token_meta(self, mint: str) -> dict | None:
        """One token's details (GET /v2.0/token/meta): symbol, name, created_time, market_cap, holder. None when
        Solscan doesn't know the token (yet). Untrusted data: strings cleaned, numbers checked."""
        from ..kols import clean_name
        url = f"{self.cfg.base_url.rstrip('/')}/v2.0/token/meta?{urllib.parse.urlencode({'address': mint})}"
        try:
            body = self._get_json(url)
        except SourceError as e:
            if "HTTP 404" in str(e) or "HTTP 400" in str(e):
                return None
            raise
        d = (body or {}).get("data") if isinstance(body, dict) else None
        if not isinstance(d, dict) or not d:
            return None

        def num(v):
            try:
                f = float(v)
            except (TypeError, ValueError):
                return None
            return f if f == f and 0 <= f < 1e15 else None
        created = num(d.get("created_time")) or num(d.get("first_mint_time"))
        return {"symbol": clean_name(d.get("symbol")), "name": clean_name(d.get("name")),
                "created_time": int(created) if created else None, "market_cap": num(d.get("market_cap")),
                "holder": int(num(d.get("holder")) or 0) or None, "supply": _supply(d)}

    def usage(self) -> dict:
        """The plan's real CU numbers (GET /v2.0/monitor/usage, itself 100 CU): {used, remaining, total_24h,
        requests_24h, reset (last CU reset), renew, end}. Numbers checked; dates kept as Solscan's strings."""
        body = self._get_json(f"{self.cfg.base_url.rstrip('/')}/v2.0/monitor/usage")
        d = (body or {}).get("data") if isinstance(body, dict) else None
        if not isinstance(d, dict):
            raise SourceError(f"unexpected Solscan usage response: {str(body)[:200]}")

        def num(v):
            try:
                f = float(v)
            except (TypeError, ValueError):
                return None
            return int(f) if f == f and 0 <= f < 1e13 else None

        def date(v):
            return str(v)[:40] if isinstance(v, (str, int, float)) and v != "" else None
        return {"used": num(d.get("usage_cus")), "remaining": num(d.get("remaining_cus")),
                "total_24h": num(d.get("total_cu_24h")), "requests_24h": num(d.get("total_requests_24h")),
                "reset": date(d.get("last_cu_reset_date")), "renew": date(d.get("renew_date")), "end": date(d.get("end_date"))}

    def token_swaps(self, mint: str, page: int = 1, page_size: int = PAGE_SIZE, oldest_first: bool = False) -> list[dict]:
        """A token's newest swaps, newest first (GET /v2.0/token/defi/activities, 100 CU a call): raw rows with
        from_address, block_time, block_id, trans_id, value (USD) and routers. The runner board reads them for hot
        tokens. `oldest_first`: its first swaps instead (the launch block, for the board's bundle log)."""
        q = [("address", mint), ("page", page), ("page_size", page_size), ("sort_by", "block_time"),
             ("sort_order", "asc" if oldest_first else "desc"), ("activity_type[]", "ACTIVITY_TOKEN_SWAP"), ("activity_type[]", "ACTIVITY_AGG_TOKEN_SWAP")]
        body = self._get_json(f"{self.cfg.base_url.rstrip('/')}/v2.0/token/defi/activities?{urllib.parse.urlencode(q)}")
        if not isinstance(body, dict) or not body.get("success"):
            raise SourceError("Solscan: token swaps failed")
        return [r for r in (body.get("data") or []) if isinstance(r, dict)]

    def _get_json(self, url: str):
        delay = 1.0
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url, headers={"token": self.cfg.api_key, "Accept": "application/json",
                                                       "User-Agent": "undertherug/0.1"})
            from .. import meter
            meter.add("solscan", "api")
            try:
                with urllib.request.urlopen(req, timeout=self.cfg.timeout_s) as resp:
                    return json.loads(resp.read())
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    time.sleep(delay)
                    delay *= 2
                    continue
                raise SourceError(f"Solscan HTTP {e.code}") from None  # never echo headers
            except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError) as e:
                # a network blip (dropped or reset connection, read timeout): wait and try again
                if attempt < self.max_retries:
                    time.sleep(delay)
                    delay *= 2
                    continue
                why = e.reason if isinstance(e, urllib.error.URLError) else type(e).__name__
                raise SourceError(f"Solscan network error: {why}") from None
        raise SourceError("Solscan: retries exhausted")


def _supply(d: dict) -> float | None:
    """Total supply from Solscan's token meta: `supply` is in base units, scaled by `decimals`. When Solscan also
    gives a price and market cap, the two must roughly agree (within 2x), else None: a wrong supply would put a
    wrong market cap on every alert for the token."""
    try:
        raw, dec = int(str(d.get("supply"))), int(d.get("decimals"))
    except (TypeError, ValueError):
        return None
    if raw <= 0 or not 0 <= dec <= 18:
        return None
    s = raw / 10 ** dec
    try:
        mc, px = float(d.get("market_cap")), float(d.get("price"))
    except (TypeError, ValueError):
        return s
    if mc > 0 and px > 0 and not 0.5 <= s * px / mc <= 2:
        return None
    return s
