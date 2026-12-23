"""Public KOL profiles from CabalSpy (`utr kols sync`): wallet -> name, X handle, avatar.

CabalSpy's list endpoint returns every wallet it tracks with a display name, avatar URL and socials. We fetch it
once, keep it in `kols/cabalspy.json`, and download each avatar once into `kols/avatars/`, so pages show
pictures from our own site (the CSP allows images from 'self' only, and visitors' browsers never call out).

Everything from the API is untrusted data: addresses are validated, names cleaned and capped, X handles parsed
from x.com / twitter.com URLs only, avatars accepted only from cabalspy.xyz over HTTPS, at most 1 MB, and only
when the bytes are really PNG / JPEG / WebP / GIF. The API key comes from CABALSPY_API_KEY (never files or URLs:
it goes in an Authorization header, so it doesn't end up in logs).
Names are CabalSpy's public labels for wallets the KOL is known by; they are shown as labels, never as a claim
about who owns a wallet linked to it.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .addresses import is_valid_address

API = "https://api.cabalspy.xyz/v1/wallets"
DEMO_API = "https://demo-api.cabalspy.xyz/v1/wallets"
AVATAR_HOSTS = {"cabalspy.xyz", "www.cabalspy.xyz"}
MAX_AVATAR_BYTES = 1_000_000
UA = "undertherug/0.1"
KINDS = {b"\x89PNG\r\n\x1a\n": "png", b"\xff\xd8\xff": "jpg", b"GIF87a": "gif", b"GIF89a": "gif"}
TYPES = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}


class KolError(RuntimeError):
    pass


def image_kind(b: bytes) -> str | None:
    for magic, kind in KINDS.items():
        if b.startswith(magic):
            return kind
    if len(b) >= 12 and b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    return None


def clean_name(s) -> str | None:
    if not isinstance(s, str):
        return None
    s = re.sub(r"[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]", "", s).strip()
    return s[:60] or None


def x_handle(url) -> str | None:
    if not isinstance(url, str):
        return None
    m = re.match(r"^https?://(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/?(?:[?#].*)?$", url.strip())
    return m.group(1) if m else None


def avatar_url_ok(url) -> bool:
    if not isinstance(url, str):
        return False
    u = urllib.parse.urlsplit(url.strip())
    return u.scheme == "https" and u.hostname in AVATAR_HOSTS and not u.username and not u.port


def normalize(row: dict) -> dict | None:
    a = row.get("wallet_address")
    if not isinstance(a, str) or not is_valid_address(a):
        return None
    return {"address": a, "name": clean_name(row.get("name")), "handle": x_handle(row.get("twitter")),
            "image_url": row["image_url"].strip() if avatar_url_ok(row.get("image_url")) else None,
            "type": row.get("type") if row.get("type") in ("kol", "smart", "whale") else None}


def _get_json(url: str, api_key: str | None, timeout: float = 30) -> dict:  # noqa: D401
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json",
                                               **({"Authorization": f"Bearer {api_key}"} if api_key else {})})
    from . import meter
    meter.add("cabalspy", "leaderboard" if "/leaderboard" in url else "lookup" if "/lookup" in url else "list")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(20_000_000))
    except urllib.error.HTTPError as e:
        msg = {401: "API key missing", 403: "API key invalid or credits used up", 429: "rate limited"}.get(e.code, "")
        raise KolError(f"CabalSpy answered {e.code} {msg}".strip()) from None
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise KolError(f"CabalSpy request failed: {e}") from None


def fetch_list(api_key: str | None, *, types=("kol",), blockchain: str = "solana", demo: bool = False,
               get=_get_json, page: int = 500, max_pages: int = 50) -> list[dict]:
    """Every wallet of the given types, normalized. Pages with the cursor so a large list can't time out."""
    base = DEMO_API if demo else API
    if not demo and not api_key:
        raise KolError("set CABALSPY_API_KEY (CabalSpy offers a free key), or use --demo for 5 sample rows")
    out, seen = [], set()
    for t in types:
        cursor = ""
        for _ in range(max_pages):
            q = {"blockchain": blockchain, "type": t, "limit": page}
            if cursor:
                q["cursor"] = cursor
            body = get(f"{base}?{urllib.parse.urlencode(q)}", None if demo else api_key)
            if not body.get("success"):
                raise KolError(f"CabalSpy error: {str(body.get('error') or body)[:200]}")
            data = body.get("data") or {}
            for row in data.get("wallets") or []:
                n = normalize(row)
                if n and n["address"] not in seen:
                    seen.add(n["address"])
                    out.append(n)
            pg = data.get("pagination") or {}
            cursor = pg.get("next_cursor") or ""
            if not pg.get("has_more") or not cursor or demo:
                break
    return out


def _safe_url(url: str) -> str:
    """Percent-encode the path (CabalSpy has file names with spaces, e.g. 'x_400x400 (1).jpg')."""
    u = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((u.scheme, u.netloc, urllib.parse.quote(urllib.parse.unquote(u.path), safe="/"), u.query, ""))


LEADERBOARD_API = "https://api.cabalspy.xyz/v1/wallets/leaderboard"
LEADERBOARD_PERIODS = ("1d", "7d", "30d")


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) < 1e15 else None  # no NaN / absurd values


def leaderboard_row(e: dict) -> dict | None:
    """One CabalSpy leaderboard entry, validated and reduced to what the page shows (untrusted data)."""
    a = e.get("wallet")
    if not isinstance(a, str) or not is_valid_address(a):
        return None
    p, st = e.get("profile") or {}, e.get("period_stats") or {}
    wr, tk = e.get("period_win_rate_distribution") or {}, e.get("period_history_tokens") or {}
    return {"address": a, "name": clean_name(p.get("name")), "handle": x_handle(p.get("twitter")),
            "pnl_usd": _num(st.get("realized_pnl_usd")), "pnl_sol": _num(st.get("realized_pnl")),
            "pnl_pct": _num(st.get("realized_pnl_percentage")), "volume_usd": _num(st.get("total_volume_usd")),
            "volume_sol": _num(st.get("total_volume")), "trades": _num(st.get("total_txn")),
            "hold_min": _num(st.get("avg_hold_time_minutes")), "win_rate": _num(wr.get("win_rate_percentage")),
            "wins": _num(wr.get("win_count")), "closed": _num(wr.get("closed_count")), "tokens": _num(tk.get("total_tokens"))}


def fetch_leaderboard(api_key: str | None, period: str = "7d", *, get=_get_json, max_pages: int = 5) -> list[dict]:
    """Every Solana KOL wallet that traded in `period` (1d / 7d / 30d), from CabalSpy's leaderboard. CabalSpy ranks
    by volume; callers sort as they like. One request (10 CabalSpy credits) per page; normally one page."""
    if period not in LEADERBOARD_PERIODS:
        raise KolError(f"period must be one of {', '.join(LEADERBOARD_PERIODS)}")
    if not api_key:
        raise KolError("no CABALSPY_API_KEY")
    out, seen, cursor = [], set(), ""
    for _ in range(max_pages):
        q = {"blockchain": "solana", "type": "kol", "period": period}
        if cursor:
            q["cursor"] = cursor
        body = get(f"{LEADERBOARD_API}?{urllib.parse.urlencode(q)}", api_key)
        if not body.get("success"):
            raise KolError(f"CabalSpy error: {str(body.get('error') or body)[:200]}")
        data = body.get("data") or {}
        for e in data.get("leaderboard") or []:
            r = leaderboard_row(e) if isinstance(e, dict) else None
            if r and r["address"] not in seen:
                seen.add(r["address"])
                out.append(r)
        pg = data.get("pagination") or {}
        cursor = pg.get("next_cursor") or ""
        if not pg.get("has_more") or not cursor:
            break
    return out


def _get_bytes(url: str, timeout: float = 20) -> bytes:
    req = urllib.request.Request(_safe_url(url), headers={"User-Agent": UA, "Accept": "image/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if urllib.parse.urlsplit(r.geturl()).hostname not in AVATAR_HOSTS:   # redirected elsewhere: refuse
            raise KolError("avatar redirected off cabalspy.xyz")
        b = r.read(MAX_AVATAR_BYTES + 1)
    if len(b) > MAX_AVATAR_BYTES:
        raise KolError("avatar too large")
    return b


def handle_key(handle) -> str | None:
    """The grouping key for a trader: their X handle, case-insensitive (CabalSpy spells some handles two ways)."""
    return handle.strip().lstrip("@").lower() or None if isinstance(handle, str) else None


def group_by_handle(rows: list[dict]) -> list[list[dict]]:
    """Rows -> one group per trader, in the order each trader first appears. Rows with the same X handle
    (case-insensitive) go together; a row with no handle stays on its own. UI grouping only: every wallet keeps
    its own lookup and report."""
    groups: list[list[dict]] = []
    at: dict[str, int] = {}
    for r in rows:
        k = handle_key(r.get("handle"))
        if k is None:
            groups.append([r])
        elif k in at:
            groups[at[k]].append(r)
        else:
            at[k] = len(groups)
            groups.append([r])
    return groups


class KolDB:
    """kols/cabalspy.json + kols/avatars/<address>.<ext>. Lookups by wallet address or by name."""

    def __init__(self, folder: str | Path = "kols"):
        self.folder = Path(folder)
        self.path = self.folder / "cabalspy.json"
        self.avatars = self.folder / "avatars"
        self._mtime = None
        self.rows: dict[str, dict] = {}
        self.fetched_at = None
        self._load()

    def _load(self) -> None:
        try:
            mt = self.path.stat().st_mtime
        except OSError:
            self.rows, self._mtime = {}, None
            return
        if mt == self._mtime:
            return
        data = json.loads(self.path.read_text())
        self.rows = {r["address"]: r for r in data.get("wallets", []) if is_valid_address(r.get("address", ""))}
        self.fetched_at, self._mtime = data.get("fetched_at"), mt

    def save(self, rows: list[dict]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        old = self.rows
        for r in rows:  # keep the avatar we already have unless the picture changed
            o = old.get(r["address"])
            if o and o.get("avatar") and o.get("image_url") == r.get("image_url"):
                r["avatar"] = o["avatar"]
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"source": "cabalspy", "fetched_at": int(time.time()), "wallets": rows}, indent=1))
        os.replace(tmp, self.path)
        self._mtime = None
        self._load()

    def get(self, address: str) -> dict | None:
        self._load()
        return self.rows.get(address)

    def profile(self, address: str) -> dict | None:
        """What a page shows: name, X handle, avatar URL on our own site (or None)."""
        r = self.get(address)
        if not r:
            return None
        av = r.get("avatar")
        return {"name": r.get("name"), "handle": r.get("handle"),
                "avatar": f"/avatars/{av}" if av and (self.avatars / av).is_file() else None}

    def avatar_file(self, filename: str) -> tuple[bytes, str] | None:
        """Bytes and type of an avatar we downloaded; only names this database recorded are ever opened."""
        self._load()
        m = re.fullmatch(r"([1-9A-HJ-NP-Za-km-z]{32,44})\.(png|jpg|gif|webp)", filename)
        if not m or (self.rows.get(m.group(1)) or {}).get("avatar") != filename:
            return None
        p = self.avatars / filename
        return (p.read_bytes(), TYPES[m.group(2)]) if p.is_file() else None

    def _handles(self) -> dict[str, list[str]]:
        """handle key -> its wallets (sorted), rebuilt when the file changes."""
        self._load()
        hit = getattr(self, "_hix", None)
        if hit is None or hit[0] != self._mtime or hit[1] is not self.rows:
            ix: dict[str, list[str]] = {}
            for a in sorted(self.rows):
                k = handle_key(self.rows[a].get("handle"))
                if k:
                    ix.setdefault(k, []).append(a)
            hit = (self._mtime, self.rows, ix)
            self._hix = hit
        return hit[2]

    def wallets_of(self, handle) -> list[str]:
        """Every listed wallet of one X handle (case-insensitive), sorted by address; [] if none."""
        k = handle_key(handle)
        return list(self._handles().get(k, [])) if k else []

    def trader(self, handle) -> dict | None:
        """One trader (an X handle) and their listed wallets: {handle, name, avatar, wallets: [{address, name,
        avatar}]}. The trader's name is the one most of their wallets use (the first wallet's on a tie)."""
        wallets = self.wallets_of(handle)
        if not wallets:
            return None
        profs = [dict(self.profile(a) or {}, address=a) for a in wallets]
        names = [p["name"] for p in profs if p.get("name")]
        name = max(names, key=names.count) if names else None
        return {"handle": profs[0].get("handle"), "name": name or "@" + (profs[0].get("handle") or ""),
                "avatar": next((p["avatar"] for p in profs if p.get("avatar")), None),
                "wallets": [{"address": p["address"], "name": p.get("name"), "avatar": p.get("avatar")} for p in profs]}

    def names(self) -> dict[str, str]:
        self._load()
        return {a: r["name"] for a, r in self.rows.items() if r.get("name")}

    def search_index(self) -> list[list[str]]:
        """[[name, address], ...] for the search box (name or @handle -> wallet)."""
        self._load()
        out = []
        for a, r in self.rows.items():
            if r.get("name"):
                out.append([r["name"], a])
            if r.get("handle"):
                out.append(["@" + r["handle"], a])
        return sorted(out, key=lambda x: x[0].lower())

    def search(self, q: str, limit: int = 8) -> list[dict]:
        """KOLs whose name or @handle matches q, best first: exact, then starts with, then a word starts with, then
        contains. A wallet-address prefix (4+ characters) also matches. Each: address, name, handle, avatar URL.
        One row per trader: wallets sharing an X handle collapse into the best-matching one, which then also carries
        "wallets" (every wallet of that handle, the matched one first), so any of a trader's names finds them all."""
        self._load()
        q = q.strip().lower()
        h = q.lstrip("@")
        if not h:
            return []
        ranked = []
        for a, r in self.rows.items():
            name, handle = (r.get("name") or "").lower(), (r.get("handle") or "").lower()
            if not name and not handle:
                continue
            words = re.split(r"[^0-9a-z\u00c0-\uffff]+", name)
            if h in (name, handle):
                rank = 0
            elif name.startswith(h):
                rank = 1
            elif handle.startswith(h):
                rank = 2
            elif any(w.startswith(h) for w in words if w):
                rank = 3
            elif h in name or h in handle:
                rank = 4
            elif len(q) >= 4 and a.lower().startswith(q):
                rank = 5
            else:
                continue
            ranked.append((rank, len(name or handle), name or handle, a))
        ranked.sort()
        out, seen = [], set()
        for *_, a in ranked:
            if len(out) >= limit:
                break
            prof = self.profile(a) or {}
            k = handle_key(prof.get("handle"))
            if k is not None and k in seen:
                continue
            row = {"address": a, "name": prof.get("name") or ("@" + prof["handle"] if prof.get("handle") else None),
                   "handle": prof.get("handle"), "avatar": prof.get("avatar")}
            if k is not None:
                seen.add(k)
                group = self.wallets_of(k)
                if len(group) > 1:
                    row["avatar"] = row["avatar"] or next((p["avatar"] for p in map(self.profile, group) if p and p.get("avatar")), None)
                    row["wallets"] = [{"address": w, "name": (self.profile(w) or {}).get("name"),
                                       "avatar": (self.profile(w) or {}).get("avatar")}
                                      for w in [a] + [w for w in group if w != a]]
            out.append(row)
        return out

    def download_avatars(self, get=_get_bytes, workers: int = 6, log=None) -> dict:
        """Fetch avatars we don't have yet. Returns counts."""
        self._load()
        self.avatars.mkdir(parents=True, exist_ok=True)
        todo = [r for r in self.rows.values() if r.get("image_url") and not r.get("avatar")]
        stats = {"downloaded": 0, "rejected": 0, "failed": 0, "already": len([r for r in self.rows.values() if r.get("avatar")])}

        def one(r):
            try:
                b = get(r["image_url"])
            except Exception as e:  # noqa: BLE001 - one bad image never stops the rest
                return r, None, f"failed: {e}"
            kind = image_kind(b)
            if kind is None:
                return r, None, "rejected: not a PNG / JPEG / WebP / GIF"
            return r, (b, kind), None

        with ThreadPoolExecutor(max(1, workers)) as ex:
            for r, got, err in ex.map(one, todo):
                if got is None:
                    stats["rejected" if err.startswith("rejected") else "failed"] += 1
                    if log:
                        log(f"{r['address'][:4]}…: {err}")
                    continue
                b, kind = got
                name = f"{r['address']}.{kind}"
                (self.avatars / name).write_bytes(b)
                r["avatar"] = name
                stats["downloaded"] += 1
        self.save(list(self.rows.values()))
        return stats


def match_wallet(address: str, db: "KolDB | None" = None) -> tuple[dict | None, str]:
    """Before a scan: the wallet's name and picture, from the saved KOL list only (`utr kols sync`, run by hand).
    Never calls CabalSpy: lookups, refreshes and the nightly refresh spend no CabalSpy credits. A wallet that isn't
    on the list just gets no name or picture. Returns (profile for pages or None, a one-line note for the live feed).
    Never raises."""
    try:
        db = db if db is not None else KolDB(os.environ.get("UTR_KOLS_DIR", "kols"))
        known = db.profile(address)
    except Exception:  # noqa: BLE001 - a missing or broken list must never stop a lookup
        return None, "No saved KOL list; continuing without a name"
    if known:
        return known, "Known from the KOL list: " + _who(db.get(address))
    return None, "Not on the saved KOL list"


def _who(r: dict | None) -> str:
    if not r:
        return "?"
    kind = {"kol": "KOL", "smart": "smart money", "whale": "whale"}.get(r.get("type") or "", "tracked wallet")
    return (r.get("name") or "unnamed") + (f" (@{r['handle']})" if r.get("handle") else "") + f", {kind}"


def default_db() -> KolDB | None:
    """The project's KOL database if it has been synced, else None."""
    db = KolDB(os.environ.get("UTR_KOLS_DIR", "kols"))
    return db if db.rows else None
