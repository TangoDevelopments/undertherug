"""`utr label FILE...`: a local page for labelling ranked wallets as linked / not linked / unsure.

Owner-only and local: binds to 127.0.0.1, never fetches anything (all data comes from saved lookups), and saves
labels to a gitignored JSON file (labels.LabelStore). The page shows the same plain-English evidence and Solscan
links as `utr view`, plus what the truth TOML already says. Labels are ground truth for `utr validate` and for
measuring an AI judge later; they never change a score or create a link.
"""
from __future__ import annotations

import json
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import ScoringConfig
from .labels import LABELS, LabelStore
from .view import HTML, _serve, build_view, static_file

KEEP = ("address", "rank", "band", "score", "plain", "activity", "kol")


def load_lookups(files: list[str], sc: ScoringConfig | None, bands: list[str], truth_path: str | None = None) -> list[dict]:
    """One entry per saved lookup: target, name, picture, and the wallets in `bands` with their evidence."""
    from .kols import default_db
    kols = default_db()
    truth: dict[str, dict] = {}
    if truth_path and Path(truth_path).is_file():
        with open(truth_path, "rb") as f:
            truth = {c["target"]: c for c in tomllib.load(f).get("case", [])}
    out, seen = [], set()
    for path in files:
        try:
            rep = json.load(open(path))
        except (OSError, ValueError):
            continue
        if not isinstance(rep, dict) or "candidates" not in rep or rep.get("target") in seen:
            continue  # e.g. reports/index.json, or the same target twice (first file wins)
        seen.add(rep["target"])
        v = build_view(rep, sc, None, kols)
        case = truth.get(rep["target"], {})
        said = {a: "linked" for a in case.get("linked", [])} | {a: "not_linked" for a in case.get("not_linked", [])}
        wallets = []
        for s in v["ranked"]:
            if s["band"] not in bands:
                continue
            w = {k: s.get(k) for k in KEEP}
            w["truth"] = said.get(s["address"])
            w["identity"] = (rep.get("identities") or {}).get(s["address"])  # local page only (owner's eyes)
            wallets.append(w)
        out.append({"target": rep["target"], "file": Path(path).name, "name": v["name"], "profile": v["profile"],
                    "wallets": wallets})
    return out


def make_label_server(lookups: list[dict], store: LabelStore, host: str = "127.0.0.1", port: int = 8766):
    from .pages import CSP, label_page
    index = {(lk["target"], w["address"]): w for lk in lookups for w in lk["wallets"]}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data, code: int = 200) -> None:
            self._send(code, json.dumps(data).encode(), "application/json")

        def _local(self) -> bool:
            # only this machine's own page: blocks other sites posting here and DNS-rebinding tricks
            h = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            o = self.headers.get("Origin")
            okhost = h in ("127.0.0.1", "localhost", "[::1]")
            return okhost and (o is None or o.split("://", 1)[-1].rsplit(":", 1)[0] in ("127.0.0.1", "localhost", "[::1]"))

        def do_GET(self):  # noqa: N802
            if not self._local():
                return self.send_error(403)
            path = self.path.partition("?")[0]
            if path == "/":
                data = {"lookups": lookups, "labels": store.load(), "label_kinds": list(LABELS)}
                return self._send(200, label_page(data).encode(), HTML)
            hit = static_file(path)
            if hit is None:
                return self.send_error(404)
            self._send(200, *hit)

        def do_POST(self):  # noqa: N802
            if not self._local() or self.path != "/api/label":
                return self.send_error(403)
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
                return self._json({"error": "JSON only"}, 415)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 4096:
                return self._json({"error": "too large"}, 413)
            try:
                b = json.loads(self.rfile.read(n) or b"{}")
                t, a, lab = b.get("target"), b.get("address"), b.get("label")
                w = index.get((t, a))
                if w is None:
                    return self._json({"error": "not a wallet on this page"}, 400)
                row = store.set(t, a, lab, str(b.get("note") or ""), band=w["band"], score=w["score"])
            except (ValueError, TypeError, AttributeError) as e:
                return self._json({"error": str(e)}, 400)
            self._json({"ok": True, "row": row})

        def log_message(self, fmt, *args):
            pass

    return ThreadingHTTPServer((host, port), Handler)


def serve_labels(files: list[str], labels_path: str, truth_path: str | None, sc: ScoringConfig | None,
                 bands: list[str], host: str = "127.0.0.1", port: int = 8766, open_browser: bool = False) -> int:
    import sys
    lookups = load_lookups(files, sc, bands, truth_path)
    if not lookups:
        print("error: no saved lookups in those files", file=sys.stderr)
        return 1
    n = sum(len(lk["wallets"]) for lk in lookups)
    print(f"{len(lookups)} lookups, {n} wallets to label; labels go to {labels_path}", file=sys.stderr)
    store = LabelStore(labels_path)
    return _serve(lambda: make_label_server(lookups, store, host, port), host, port, "label page", open_browser)
