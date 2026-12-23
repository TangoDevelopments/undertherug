"""Internal web view (`utr view`): one saved lookup as a local page.

The page shows what `score.score_report` produced: nothing here weighs or creates a link. Stdlib only: the
data is embedded in one self-contained HTML page (inline CSS/JS, no CDNs) and also served as JSON at
`/api/report`. The server binds to 127.0.0.1 unless told otherwise.
"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

from .config import ScoringConfig
from .render import deep_scan_line, recent_scan_line, year_scan_line
from .score import BAND_TEXT, FAMILIES, score_report

FAMILY_TITLE = {"funding": "Funding", "direct_transfer": "Direct transfers", "distribution": "Batch sends",
                "shared_sweep": "Shared destinations", "co_trading": "Co-trading"}
ACTIVITY_LABELS = ("active", "holding", "dormant", "empty", "pass-through", "unknown")
DEAD = ("empty", "pass-through")


def build_view(rep: dict, sc: ScoringConfig | None = None, labels: dict[str, str] | None = None, kols=None,
               judge=None, judge_urgent: bool = False) -> dict:
    """Everything the page needs, as plain JSON: ranked candidates (without the AI packets), service
    accounts, service-like wallets and the lookup's summary. With a judge (judge.Judge), cached AI verdicts move
    possible-band wallets one band at most, and wallets without one are queued for it (never waited for)."""
    from .explain import explain_all
    sc = sc or ScoringConfig()
    ranked = score_report(rep, sc)
    if judge is not None:
        judge.apply(rep["target"], ranked, sc, urgent=judge_urgent)
    profile = kols.profile(rep["target"]) if kols is not None else None
    name = (labels or {}).get(rep["target"]) or (profile or {}).get("name")
    plain = explain_all(rep, ranked, sc, name)
    own = (kols.get(rep["target"]) if kols is not None else None) or {}
    own_handle = (own.get("handle") or "").lower() or None
    for s in ranked:
        s.pop("packet", None)
        s["plain"] = plain.get(s["address"], {"why": "", "signals": []})
        k = kols.get(s["address"]) if kols is not None else None
        if k and k.get("name"):  # a linked wallet that CabalSpy itself lists as a KOL wallet: worth seeing
            s["kol"] = {"name": k["name"], "handle": k.get("handle"),
                        "avatar": (kols.profile(s["address"]) or {}).get("avatar")}  # their polaroid on the board
        other = other_trader(s["address"], k, (rep.get("identities") or {}).get(s["address"]), own_handle)
        if other:  # publicly someone else's wallet: shown apart, not counted as this trader's side wallet
            s["other_kol"] = other
        s["map"] = map_point(s)
    scans = [line(rep[k]) for k, line in (("deep_scan", deep_scan_line), ("recent_scan", recent_scan_line),
                                          ("year_scan", year_scan_line)) if rep.get(k)]
    bands = {b: sum(1 for s in ranked if s["band"] == b) for b in BAND_TEXT}
    side_bands = {b: sum(1 for s in ranked if s["band"] == b and not s.get("other_kol")) for b in BAND_TEXT}
    acts: dict[str, int] = {}
    for s in ranked:
        k = (s.get("activity") or {}).get("label") or "none"
        acts[k] = acts.get(k, 0) + 1
    return {
        "target": rep["target"],
        "name": name,
        "profile": {"name": name, "handle": (profile or {}).get("handle"), "avatar": (profile or {}).get("avatar")},
        "labels": labels or {},
        "summary": {
            "api_calls": rep.get("api_calls"),
            "timings": rep.get("timings") or {},
            "busy": rep.get("busy"),
            "scans": scans,
            "scans_reused": (rep.get("cache") or {}).get("scans_reused", []),
            "cache": rep.get("cache"),
            "cached_result": rep.get("cached_result"),
            "activity": rep.get("activity"),
            "co_trading": rep.get("co_trading"),
            "truncated": rep.get("truncated", []),
            "filtered_links": rep.get("filtered_links", {}),
            "n_candidates": len(ranked),
            "bands": bands,
            "side_bands": side_bands,  # without other KOLs' wallets: what the headline and the KOL cards show
            "activity_counts": acts,
        },
        "band_text": BAND_TEXT,
        "families": list(FAMILIES),
        "family_title": FAMILY_TITLE,
        "activity_labels": list(ACTIVITY_LABELS),
        "dead_labels": list(DEAD),
        "ranked": ranked,
        "service_accounts": rep.get("service_accounts", []),
        "service_like": rep.get("service_like", []),
        "known_services": known_services(rep),
    }


def known_services(rep: dict) -> list[dict]:
    """Candidates left out because Helius names them as a company or protocol account (never people)."""
    from .identity import is_service
    return [{"address": a, "name": v.get("name"), "category": v.get("category")}
            for a, v in sorted((rep.get("identities") or {}).items()) if is_service(v)]


def _handle_of(ident: dict | None) -> str | None:
    """X handle from a Helius identity of a person ("Kev @Kevsznx", or an x.com website), else None."""
    if not ident or ident.get("category") != "Individual":
        return None
    import re
    m = re.search(r"@([A-Za-z0-9_]{1,15})\b", ident.get("name") or "") or \
        re.search(r"(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})", ident.get("website") or "")
    return m.group(1) if m else None


def other_trader(address: str, kol_row: dict | None, ident: dict | None, own_handle: str | None) -> dict | None:
    """{name, handle} when a linked wallet is publicly listed as ANOTHER trader's (CabalSpy KOL list, or a Helius
    identity naming a person with an X handle). A wallet listed under the looked-up trader's own handle is theirs,
    so it stays a side wallet (returns None)."""
    if kol_row and kol_row.get("name"):  # the KOL list: public names, shown (as the KOL chips already are)
        name, handle = kol_row["name"], kol_row.get("handle")
    elif _handle_of(ident):  # known to Helius only: kept apart, but unnamed on pages (no identity claims)
        name, handle = None, _handle_of(ident)
    else:
        return None
    if own_handle and handle and handle.lower() == own_handle:
        return None
    return {"name": name, "handle": handle if name else None}


def map_point(s: dict) -> dict:
    """What the wallet map needs: distance from score, colour from band, size from 30-day SOL volume."""
    a = s.get("activity") or {}
    return {"a": s["address"], "score": s["score"], "band": {"likely": "s", "possible": "p"}.get(s["band"], "w"),
            "why": (s.get("plain") or {}).get("why", ""), "vol": a.get("volume_sol_recent"),
            "covers": a.get("volume_covers_window"), "bal": a.get("balance_usd"), "label": a.get("label"),
            "seen": a.get("days_since_last"), "kol": (s.get("kol") or {}).get("name"),
            "kav": (s.get("kol") or {}).get("avatar")}


def _embed(data: dict) -> str:
    # JSON inside <script>: escape what could close the tag or start a comment
    return (json.dumps(data, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def render_page(data: dict, inline: bool = False) -> str:
    from .pages import results_page
    return results_page(data, inline=inline)


def _make(route, host: str, port: int) -> ThreadingHTTPServer:
    """route(path) -> (body bytes, content type) or None for 404."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            try:
                path, _, q = self.path.partition("?")
                hit = route(path, parse_qs(q))
            except Exception as e:  # noqa: BLE001 - a bad report file should not kill the server
                self.send_error(500, f"{type(e).__name__}: {e}")
                return
            if hit is None:
                self.send_error(404)
                return
            body, ctype = hit
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            from .pages import CSP
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):  # keep the terminal quiet
            pass

    return ThreadingHTTPServer((host, port), Handler)


HTML, JSON_T = "text/html; charset=utf-8", "application/json"
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_FILES = {  # the only files ever served from disk by the view servers
    "/static/app.css": ("app.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/static/sounds/pop.mp3": ("sounds/pop.mp3", "audio/mpeg"),  # alert sound
    "/static/fonts/Satoshi-Variable.woff2": ("fonts/Satoshi-Variable.woff2", "font/woff2"),
    "/static/fonts/CabinetGrotesk-Variable.woff2": ("fonts/CabinetGrotesk-Variable.woff2", "font/woff2"),
    # brand icons and share card (built from design/brand)
    "/static/brand/favicon.svg": ("brand/favicon.svg", "image/svg+xml"),
    "/static/brand/favicon-32.png": ("brand/favicon-32.png", "image/png"),
    "/static/brand/apple-touch-icon.png": ("brand/apple-touch-icon.png", "image/png"),
    "/static/brand/app-icon-192.png": ("brand/app-icon-192.png", "image/png"),
    "/static/brand/app-icon-512.png": ("brand/app-icon-512.png", "image/png"),
    "/static/brand/og-card.png": ("brand/og-card.png", "image/png"),
    "/static/brand/site.webmanifest": ("brand/site.webmanifest", "application/manifest+json"),
    "/static/brand/default-avatar.svg": ("brand/default-avatar.svg", "image/svg+xml"),  # non-KOL wallets
    # root paths browsers and iOS request on their own
    "/favicon.ico": ("brand/favicon-32.png", "image/png"),
    "/apple-touch-icon.png": ("brand/apple-touch-icon.png", "image/png"),
}


def static_file(path: str):
    hit = STATIC_FILES.get(path)
    if hit is not None:
        f = STATIC_DIR / hit[0]  # fonts and the alert sound aren't in the public repo: 404 when missing
        return (f.read_bytes(), hit[1]) if f.is_file() else None
    if path.startswith("/avatars/"):  # only files the KOL database recorded (see kols.KolDB.avatar_file)
        from .kols import default_db
        db = default_db()
        return db.avatar_file(path[len("/avatars/"):]) if db is not None else None
    return None


def since_of(q: dict) -> int | None:
    try:
        return int((q.get("since") or [""])[0])
    except ValueError:
        return None


def make_server(data: dict, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    page = render_page(data).encode()
    api = json.dumps(data).encode()
    return _make(lambda path, q: static_file(path) or ((page, HTML) if path in ("/", "/index.html") else
                 (api, JSON_T) if path == "/api/report" else None), host, port)


# --- a `utr refresh` folder: list page + one page per saved report

def read_dir(folder: str | Path) -> dict:
    """The folder's index.json, or one built from the report files in it (no index: a hand-made folder).
    Only addresses listed here are ever opened."""
    folder = Path(folder)
    ix_path = folder / "index.json"
    if ix_path.exists():
        index = json.loads(ix_path.read_text())
    else:
        rows = []
        for f in sorted(folder.glob("*.json")):
            try:
                rep = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(rep, dict) and "target" in rep and "candidates" in rep:
                rows.append({"address": rep["target"], "name": None, "status": "ok", "file": f.name,
                             "api_calls": rep.get("api_calls"), "bands": None, "busy": rep.get("busy")})
        index = {"list": None, "wallets": rows, "totals": {"wallets": len(rows)}}
    return index


def make_dir_server(folder: str | Path, sc: ScoringConfig | None = None, host: str = "127.0.0.1",
                    port: int = 8765) -> ThreadingHTTPServer:
    folder = Path(folder).resolve()
    memo: dict[str, tuple[float, bytes, bytes]] = {}

    def report_view(addr: str) -> tuple[bytes, bytes] | None:
        index = read_dir(folder)
        row = next((w for w in index["wallets"] if w["address"] == addr and w.get("file")), None)
        if row is None:
            return None
        f = (folder / row["file"]).resolve()
        if f.parent != folder or not f.exists():  # never leave the folder
            return None
        mt = f.stat().st_mtime
        if addr not in memo or memo[addr][0] != mt:
            names = {w["address"]: w["name"] for w in index["wallets"] if w.get("name")}
            from .kols import default_db
            data = build_view(json.loads(f.read_text()), sc, {k: n for k, n in names.items() if k == addr}, kols=default_db())
            data["back"] = "/"
            memo[addr] = (mt, render_page(data).encode(), json.dumps(data).encode(), data["summary"]["side_bands"])
        return memo[addr][1], memo[addr][2]

    def listed() -> dict:
        """The index, with each card's counts from the report as it is scored now (the index keeps the counts
        from when the report was saved, which go stale when scoring changes)."""
        index = read_dir(folder)
        for w in index["wallets"]:
            if w.get("file") and report_view(w["address"]) is not None:
                w["bands"] = memo[w["address"]][3]
        return index

    def route(path: str, q: dict):
        st = static_file(path)
        if st:
            return st
        if path in ("/", "/index.html"):
            from .pages import list_page
            return list_page(listed()).encode(), HTML
        if path == "/api/index":
            return json.dumps(listed()).encode(), JSON_T
        parts = path.strip("/").split("/")
        if len(parts) in (2, 3) and parts[0] == "w" and (len(parts) == 2 or parts[2] == "api"):
            hit = report_view(parts[1])
            if hit is not None:
                return (hit[0], HTML) if len(parts) == 2 else (hit[1], JSON_T)
        return None

    return _make(route, host, port)


def serve_dir(folder: str, sc: ScoringConfig | None = None, host: str = "127.0.0.1", port: int = 8765,
              open_browser: bool = False) -> int:
    if not Path(folder).is_dir():
        print(f"error: not a folder: {folder}", file=sys.stderr)
        return 2
    return _serve(lambda: make_dir_server(folder, sc, host, port), host, port,
                  f"UnderTheRug reports in {folder}", open_browser)


# --- a lookup running now: progress page first, the review page once it finishes

class LiveLookup:
    """Runs `run(progress) -> (report, labels, cached)` in a background thread and keeps what the pages need."""

    def __init__(self, target: str, run, sc: ScoringConfig | None = None, cfg=None, name: str | None = None):
        from .progress import Progress
        self.target = target
        self.name = name
        self.progress = Progress(target, cfg, name)
        self.sc = sc
        self._run = run
        self.data: dict | None = None
        self.page: bytes | None = None
        self.thread = threading.Thread(target=self._work, name="utr-lookup", daemon=True)

    def start(self) -> "LiveLookup":
        self.thread.start()
        return self

    def _work(self) -> None:
        try:
            rep, labels, cached = self._run(self.progress)
            from .kols import default_db
            data = build_view(rep, self.sc, labels, kols=default_db())
            self.data, self.page = data, render_page(data).encode()
            self.progress.finish(cached=cached)
        except Exception as e:  # noqa: BLE001 - shown on the page instead of killing the server
            self.progress.finish(error=f"{type(e).__name__}: {e}")


def make_live_server(live: LiveLookup, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    from .pages import live_page
    waiting = live_page({"target": live.target, "name": live.name, "profile": getattr(live, "profile", None) or {},
                         "progress": "/api/progress"}).encode()

    def route(path: str, q: dict):
        st = static_file(path)
        if st:
            return st
        if path in ("/", "/index.html"):
            return (live.page, HTML) if live.page is not None else (waiting, HTML)
        if path == "/api/progress":
            return json.dumps(live.progress.snapshot(since=since_of(q))).encode(), JSON_T
        if path == "/api/report" and live.data is not None:
            return json.dumps(live.data).encode(), JSON_T
        return None

    return _make(route, host, port)


def serve_live(live: LiveLookup, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> int:
    def make():
        srv = make_live_server(live, host, port)
        live.start()  # only once the port is ours, so a busy port costs no API calls
        return srv
    return _serve(make, host, port, f"UnderTheRug lookup of {live.target}", open_browser)


def serve(data: dict, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> int:
    return _serve(lambda: make_server(data, host, port), host, port,
                  f"UnderTheRug view for {data['target']}", open_browser)


def _serve(make, host: str, port: int, what: str, open_browser: bool) -> int:
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(f"warning: serving on {host}: other machines on the network can open this page", file=sys.stderr)
    try:
        srv = make()
    except OSError as e:
        print(f"error: cannot serve on {host}:{port}: {e} (try --port 0)", file=sys.stderr)
        return 1
    h, p = srv.server_address[:2]
    url = f"http://{'localhost' if h in ('127.0.0.1', '::1') else h}:{p}/"
    print(f"{what}: {url}  (Ctrl+C to stop)", file=sys.stderr)
    if open_browser:
        import webbrowser
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0



