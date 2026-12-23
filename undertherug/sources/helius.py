"""Live Helius Enhanced Transactions adapter (stdlib HTTP). Not exercised by tests.

Endpoint: GET {base_url}/v0/addresses/{address}/transactions?api-key=...&limit=..&before=..
Verify current limits, pricing and base URL before use; the base URL is configurable.
"""
from __future__ import annotations

import http.client
import json
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from ..config import HeliusConfig
from ..models import Tx
from .base import SourceError
from .helius_normalize import normalize_helius_tx


class HeliusSource:
    name = "helius"

    def __init__(self, cfg: HeliusConfig, *, max_retries: int = 6):
        if not cfg.api_key:
            raise SourceError("HELIUS_API_KEY is not set")
        self.cfg = cfg
        self.max_retries = max_retries
        self._lock = threading.Lock()
        self._next_slot = 0.0
        self.throttled = 0  # 429s seen (reported in timings)
        self._rpc_lock = threading.Lock()
        self._rpc_next = 0.0

    def _pace(self) -> None:
        """Shared rate limit: requests from all threads start at least 1/max_rps apart."""
        if self.cfg.max_rps <= 0:
            return
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next_slot)
            self._next_slot = start + 1.0 / self.cfg.max_rps
        if start > now:
            time.sleep(start - now)

    def get_transactions(self, address: str, *, before: str | None = None, limit: int = 100) -> list[Tx]:
        params = {"api-key": self.cfg.api_key, "limit": str(min(limit, 100))}
        if before:
            params["before"] = before
        url = f"{self.cfg.base_url.rstrip('/')}/v0/addresses/{urllib.parse.quote(address)}/transactions?{urllib.parse.urlencode(params)}"
        raw = self._get_json(url)
        if not isinstance(raw, list):
            raise SourceError(f"unexpected Helius response: {str(raw)[:200]}")
        return [normalize_helius_tx(r) for r in raw]

    def get_transfers(self, address: str, *, before: str | None = None, limit: int = 100) -> tuple[list[Tx], str | None]:
        """Same endpoint with `type=TRANSFER`. Helius scans a window of history per call; when that window
        holds no match it answers with an error naming the signature to continue `before` from."""
        params = {"api-key": self.cfg.api_key, "limit": str(min(limit, 100)), "type": "TRANSFER"}
        if before:
            params["before"] = before
        url = f"{self.cfg.base_url.rstrip('/')}/v0/addresses/{urllib.parse.quote(address)}/transactions?{urllib.parse.urlencode(params)}"
        try:
            raw = self._get_json(url)
        except _ContinueFrom as c:
            return [], c.signature
        if not isinstance(raw, list):
            raise SourceError(f"unexpected Helius response: {str(raw)[:200]}")
        txs = [normalize_helius_tx(r) for r in raw]
        return txs, (txs[-1].signature if txs else None)

    def get_by_signatures(self, signatures: list[str]) -> list[Tx]:
        """One API call: parse up to 100 transactions by signature (POST /v0/transactions)."""
        if len(signatures) > 100:
            raise ValueError("at most 100 signatures per call")
        url = f"{self.cfg.base_url.rstrip('/')}/v0/transactions?{urllib.parse.urlencode({'api-key': self.cfg.api_key})}"
        raw = self._get_json(url, body={"transactions": signatures})
        if not isinstance(raw, list):
            raise SourceError(f"unexpected Helius response: {str(raw)[:200]}")
        return [normalize_helius_tx(r) for r in raw if r]

    def identities(self, addresses: list[str]) -> dict[str, dict]:
        """One API call: known identities (exchange, protocol, named person) for up to 100 wallets."""
        if len(addresses) > 100:
            raise ValueError("at most 100 addresses per call")
        url = f"{self.cfg.base_url.rstrip('/')}/v1/wallet/batch-identity?{urllib.parse.urlencode({'api-key': self.cfg.api_key})}"
        raw = self._get_json(url, body={"addresses": addresses})
        if not isinstance(raw, list):
            raise SourceError(f"unexpected Helius response: {str(raw)[:200]}")
        return {r["address"]: r for r in raw if isinstance(r, dict) and r.get("address")}

    # --- standard RPC: balances (cheap; own rate limit)

    def _rpc(self, method: str, params: list):
        with self._rpc_lock:
            now = time.monotonic()
            start = max(now, self._rpc_next)
            self._rpc_next = start + 1.0 / max(self.cfg.rpc_max_rps, 0.1)
        if start > now:
            time.sleep(start - now)
        url = f"{self.cfg.rpc_url.rstrip('/')}/?{urllib.parse.urlencode({'api-key': self.cfg.api_key})}"
        raw = self._get_json(url, body={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, paced=False)
        if not isinstance(raw, dict) or "result" not in raw:
            raise SourceError(f"Helius RPC {method}: unexpected response")
        return raw["result"]

    def account_info(self, address: str) -> dict | None:
        """getAccountInfo (jsonParsed): the account's `value`, None when no account exists (an empty wallet)."""
        res = self._rpc("getAccountInfo", [address, {"encoding": "jsonParsed"}])
        return (res or {}).get("value") if isinstance(res, dict) else None

    def asset_name(self, mint: str) -> dict | None:
        """A token's on-chain name and symbol (DAS getAsset; ~0.2 s). Known from the moment a launchpad creates the
        token, before indexers like Solscan have it. None if there's no metadata."""
        from ..kols import clean_name
        try:
            res = self._rpc("getAsset", {"id": mint})
        except SourceError:
            return None
        md = ((res or {}).get("content") or {}).get("metadata") or {}
        sym, name = clean_name(md.get("symbol")), clean_name(md.get("name"))
        return {"symbol": sym, "name": name} if (sym or name) else None

    def token_holders(self, mint: str, max_pages: int = 5) -> dict:
        """Every holder of a token (DAS getTokenAccounts, 1,000 accounts a page, 10 credits a page), up to
        `max_pages`: {"owners": {owner: raw amount}, "complete": all pages read, "pages": n, "supply": raw supply}.
        Empty accounts are skipped; one owner's accounts add up."""
        owners: dict[str, int] = {}
        accounts: dict[str, str] = {}    # owner -> its largest token account (for last_activity)
        biggest: dict[str, int] = {}
        complete, page = False, 0
        while page < max_pages:
            page += 1
            res = self._rpc("getTokenAccounts", {"mint": mint, "limit": 1000, "page": page,
                                                 "options": {"showZeroBalance": False}}) or {}
            accts = res.get("token_accounts") or [] if isinstance(res, dict) else []
            for a in accts:
                try:
                    amt = int(a.get("amount") or 0)
                except (TypeError, ValueError, AttributeError):
                    continue
                if amt > 0 and isinstance(a.get("owner"), str):
                    owners[a["owner"]] = owners.get(a["owner"], 0) + amt
                    if isinstance(a.get("address"), str) and amt > biggest.get(a["owner"], 0):
                        biggest[a["owner"]], accounts[a["owner"]] = amt, a["address"]
            if len(accts) < 1000:
                complete = True
                break
        supply = None
        try:
            supply = int(((self._rpc("getTokenSupply", [mint]) or {}).get("value") or {}).get("amount"))
        except (SourceError, TypeError, ValueError, AttributeError):
            pass
        return {"owners": owners, "accounts": accounts, "complete": complete, "pages": page, "supply": supply}

    def token_balances(self, mint: str, owners: list[str]) -> dict:
        """What each of `owners` holds of a token now (DAS getTokenAccounts by owner + mint, 10 credits a wallet):
        {"owners": {owner: raw amount, 0 if none}, "supply": raw supply or None}. A wallet whose read fails is left
        out (unknown, not 0)."""
        got: dict[str, int] = {}
        for o in owners:
            try:
                res = self._rpc("getTokenAccounts", {"mint": mint, "owner": o, "limit": 100,
                                                     "options": {"showZeroBalance": False}}) or {}
                got[o] = sum(int(a.get("amount") or 0) for a in (res.get("token_accounts") or [])
                             if isinstance(a, dict) and a.get("owner") == o)
            except (SourceError, TypeError, ValueError, AttributeError):
                continue
        supply = None
        try:
            supply = int(((self._rpc("getTokenSupply", [mint]) or {}).get("value") or {}).get("amount"))
        except (SourceError, TypeError, ValueError, AttributeError):
            pass
        return {"owners": got, "supply": supply}

    def last_activity(self, addresses: list[str]) -> dict[str, int | None]:
        """When each account last appeared in a transaction (getSignaturesForAddress, limit 1, 1 credit each):
        {address: unix time, or None if unknown}. Errors give None for that address."""
        out: dict[str, int | None] = {}
        for a in addresses:
            try:
                res = self._rpc("getSignaturesForAddress", [a, {"limit": 1}]) or []
                out[a] = int(res[0]["blockTime"]) if res and res[0].get("blockTime") else None
            except (SourceError, TypeError, ValueError, KeyError, IndexError, AttributeError):
                out[a] = None
        return out

    def token_supply(self, mint: str) -> float | None:
        """A token's total supply in whole tokens (RPC getTokenSupply). None if the answer isn't usable."""
        try:
            v = (self._rpc("getTokenSupply", [mint]) or {}).get("value") or {}
            s = int(v.get("amount")) / 10 ** int(v.get("decimals"))
        except (SourceError, TypeError, ValueError, AttributeError):
            return None
        return s if s > 0 else None

    def sol_balances(self, addresses: list[str]) -> dict[str, int]:
        """Lamports per address (missing account = 0), 100 per getMultipleAccounts call."""
        out: dict[str, int] = {}
        for i in range(0, len(addresses), 100):
            chunk = addresses[i:i + 100]
            res = self._rpc("getMultipleAccounts", [chunk, {"encoding": "base64", "dataSlice": {"offset": 0, "length": 0}}])
            for a, acc in zip(chunk, res.get("value") or []):
                out[a] = int(acc["lamports"]) if acc else 0
        return out

    def token_balance(self, owner: str, mint: str) -> float:
        res = self._rpc("getTokenAccountsByOwner", [owner, {"mint": mint}, {"encoding": "jsonParsed"}])
        total = 0.0
        for acc in res.get("value") or []:
            info = (((acc.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info") or {}
            total += float((info.get("tokenAmount") or {}).get("uiAmount") or 0)
        return total

    def _get_json(self, url: str, body: dict | None = None, paced: bool = True):
        delay = 1.0
        for attempt in range(self.max_retries + 1):
            data = json.dumps(body).encode() if body is not None else None
            headers = {"Accept": "application/json", "User-Agent": "undertherug/0.1"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(url, data=data, headers=headers)
            if paced:
                self._pace()
            from .. import meter
            meth = (body or {}).get("method") if isinstance(body, dict) else None
            meter.add("helius", ("das" if meth in meter.DAS_METHODS else "rpc") if meth else "enhanced")
            try:
                with urllib.request.urlopen(req, timeout=self.cfg.timeout_s) as resp:
                    return json.loads(resp.read())
            except urllib.error.HTTPError as e:
                try:
                    err_body = e.read().decode("utf-8", "replace")[:2000]
                except Exception:  # noqa: BLE001
                    err_body = ""
                cont = _continuation_in(err_body)
                if cont:
                    raise _ContinueFrom(cont) from None
                if e.code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    if e.code == 429:
                        self.throttled += 1
                    wait = delay
                    ra = e.headers.get("Retry-After") if e.headers else None
                    if ra and ra.strip().isdigit():
                        wait = max(wait, float(ra))
                    time.sleep(wait + random.uniform(0, 0.5 * wait))
                    delay = min(delay * 2, 30)
                    continue
                # never echo the URL (it contains the API key); say which call and what Helius objected to
                raise SourceError(f"Helius HTTP {e.code} on {_call_name(url, body)}: {_reason(err_body, self.cfg.api_key)}") from None
            except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError) as e:
                # a network blip (no route, a dropped or reset connection, a read timeout): wait and try again;
                # on a busy wallet's hundreds of calls one of these is likely, and it must not sink the lookup
                if attempt < self.max_retries:
                    time.sleep(delay + random.uniform(0, 0.5 * delay))
                    delay = min(delay * 2, 30)
                    continue
                why = e.reason if isinstance(e, urllib.error.URLError) else (f"{type(e).__name__}: {e}" if str(e) else type(e).__name__)
                raise SourceError(f"Helius network error on {_call_name(url, body)}: {why}") from None
        raise SourceError("Helius: retries exhausted")


class _ContinueFrom(Exception):
    def __init__(self, signature: str):
        self.signature = signature


_SIG_RE = re.compile(r"[1-9A-HJ-NP-Za-km-z]{64,90}")


def _call_name(url: str, body) -> str:
    """Which kind of request failed, without the key or any address."""
    path = urllib.parse.urlsplit(url).path
    if path.endswith("/v0/transactions"):
        n = len((body or {}).get("transactions", []))
        return f"parse-by-signature ({n} signatures)"
    if "/transactions" in path:
        return "transfers page" if "type=TRANSFER" in url else "history page"
    return "RPC" if body and "jsonrpc" in body else "request"


def _reason(text: str, key: str | None) -> str:
    """Helius's own error message, shortened, with the key scrubbed."""
    msg = text
    try:
        d = json.loads(text)
        msg = (d.get("error") if isinstance(d, dict) else None) or text
        if isinstance(msg, dict):
            msg = msg.get("message") or json.dumps(msg)
    except ValueError:
        pass
    msg = " ".join(str(msg).split())[:200]
    return (msg.replace(key, "<key>") if key else msg) or "no details"


def _continuation_in(body: str) -> str | None:
    """Type-filtered queries that find nothing in the scanned window return an error whose message
    names the signature to continue from (`before` / `before-signature`). Anything else: None."""
    if "before" not in body:
        return None
    m = _SIG_RE.search(body)
    return m.group(0) if m else None
