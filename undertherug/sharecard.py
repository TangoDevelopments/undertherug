"""Share cards (1200x630 PNG link previews) for every saved report, drawn on the server.

X and Discord need a PNG or JPEG for og:image, and the stdlib can't draw text or decode the KOLs' JPEG pictures, so
this one module uses Pillow (`pip install pillow`, the `cards` extra). Without Pillow, or if the fonts can't be read,
`available()` is False and report pages keep the site's default preview: nothing else depends on it.

What a card shows comes from `card_facts` only: the name and X handle (KOL list / CabalSpy, never a tester's private
name), the picture file, the strong/possible counts, wallets traced, and each mapped wallet's band, distance and dot
size, rounded to what the drawing can show. Its hash (`card_key`) decides whether a refresh redraws the card, so a
refresh that changes nothing on the card costs nothing. No date is drawn (owner, 2026-12-03). No API calls: the data
is the saved report and the picture is already on disk (kols/avatars).

Fonts: the site's own Satoshi and Cabinet Grotesk woff2 files, read as they are (their licence allows images made
with them and forbids converting the files).
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import sqlite3
import threading
import time
from pathlib import Path

W, H, SS = 1200, 630, 2           # card size; shapes are drawn at 2x and scaled down for smooth edges
FONTS = Path(__file__).parent / "static" / "fonts"
DISP, SANS = FONTS / "CabinetGrotesk-Variable.woff2", FONTS / "Satoshi-Variable.woff2"
MAP_MAX = 60                      # wallets on the map
VERSION = 6                       # bump to redraw every card after a design change (2: Case File look, 3/4: notes + pins, 5: no overlaps, 6: long names)

_ok: bool | None = None
_fonts: dict = {}
_lock = threading.Lock()


def available() -> bool:
    """Pillow is installed and can read the site's fonts."""
    global _ok
    if _ok is None:
        try:
            _font(DISP, 30, 800)
            _font(SANS, 18, 500)
            _ok = True
        except Exception:  # noqa: BLE001 - no Pillow, or a FreeType without WOFF2 support: default previews
            _ok = False
    return _ok


def _font(path: Path, size: int, weight: int):
    from PIL import ImageFont
    k = (path, size, weight)
    f = _fonts.get(k)
    if f is None:
        f = ImageFont.truetype(str(path), size)
        f.set_variation_by_axes([weight])
        _fonts[k] = f
    return f


def short(a: str) -> str:
    return a[:4] + "…" + a[-4:]


def card_facts(R: dict, avatar: Path | None) -> dict:
    """Everything the card shows, from the report page's data (`R`, public fields only) and the picture file."""
    sb = (R.get("summary") or {}).get("side_bands") or {}
    prof = R.get("profile") or {}
    pts = [s for s in R.get("ranked") or [] if not s.get("other_kol") and s.get("band") in ("likely", "possible")]
    pts.sort(key=lambda s: (0 if s["band"] == "likely" else 1, -(s.get("score") or 0)))
    rmin, rmax = 92, 262
    dots = []
    for i, s in enumerate(pts[:MAP_MAX]):
        t = 1 - min(max(s.get("score") or 0, 0), 100) / 100
        h = 0
        for ch in s["address"]:  # steady per-wallet jitter, the same as the results page map: no perfect rings
            h = (h * 31 + ord(ch)) & 0xFFFFFFFF
        rad = min(rmax, max(rmin, rmin + t * (rmax - rmin) + (h % 41) - 20))
        vol = ((s.get("activity") or {}).get("volume_sol_recent")) or 0
        dots.append([i, round(rad), round(6 + min(16, math.sqrt(max(vol, 0)) * 1.4)), s["band"] == "likely"])
    av = None
    if avatar is not None:
        try:
            st = avatar.stat()
            av = [avatar.name, st.st_size, int(st.st_mtime)]
        except OSError:
            av = None
    return {"v": VERSION, "name": R.get("name") or short(R.get("target") or "?"), "kol": bool(R.get("name")),
            "handle": prof.get("handle"), "avatar": av, "strong": sb.get("likely", 0), "possible": sb.get("possible", 0),
            "traced": (R.get("summary") or {}).get("n_candidates") or 0, "dots": dots}


def card_key(facts: dict) -> str:
    return hashlib.sha256(json.dumps(facts, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


def _half(r: float) -> float:
    """Half the size of a wallet's mark on the card: a note (r >= 8) is a 2r square, a small one a pin of r*0.6."""
    return r + 3 if r >= 8 else max(3.2, r * .6) + 3


def _spread(items: list, centre: tuple, board: tuple, keep_out: list, pad: float = 2) -> list:
    """Push the wallets apart until no two marks overlap and none sits on a keep-out box (the photo, the stamp),
    staying on the board and near where their strength puts them. items: [[x, y, r, strong], ...] (changed in place)."""
    anchors = [(it[0], it[1]) for it in items]
    for step in range(320):
        hit = False
        for i in range(len(items)):
            a = items[i]; ha = _half(a[2])
            for j in range(i + 1, len(items)):
                b = items[j]; hb = _half(b[2])
                dx, dy = b[0] - a[0], b[1] - a[1]
                ox, oy = ha + hb + pad - abs(dx), ha + hb + pad - abs(dy)
                if ox <= 0 or oy <= 0:
                    continue
                hit = True
                if ox < oy:
                    sh = (ox if dx >= 0 else -ox) / 2; a[0] -= sh; b[0] += sh
                else:
                    sh = (oy if dy >= 0 else -oy) / 2; a[1] -= sh; b[1] += sh
        for k, it in enumerate(items):
            h = _half(it[2])
            if step < 220:  # stay near its place by strength
                it[0] += (anchors[k][0] - it[0]) * .02; it[1] += (anchors[k][1] - it[1]) * .02
            for x0, y0, x1, y1 in keep_out:
                ox = min(it[0] + h - x0, x1 - (it[0] - h)); oy = min(it[1] + h - y0, y1 - (it[1] - h))
                if ox > 0 and oy > 0:
                    hit = True
                    if ox < oy:
                        it[0] += -ox if it[0] < (x0 + x1) / 2 else ox
                    else:
                        it[1] += -oy if it[1] < (y0 + y1) / 2 else oy
            it[0] = min(max(it[0], board[0] + h), board[2] - h); it[1] = min(max(it[1], board[1] + h), board[3] - h)
        if not hit and step > 220:
            break
    return items


def draw(facts: dict, avatar: Path | None = None) -> bytes:
    """The card as PNG bytes (Pillow), in the site's Case File look: a case sheet on the left, the investigation
    board on the right (cork, the trader's polaroid, pins tied on with yarn: purple strong, sand possible), and the
    "strongly linked on-chain" stamp. ~0.25 s on a laptop."""
    from PIL import Image, ImageDraw, ImageFilter

    def rgba(h, a=255):
        h = h.lstrip("#")
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a
    INK, PAPER, BONE, MUTED, PURPLE, LILAC, SAND, PEN = ("#0e0d0c", "#ebe5d8", "#f1ece2", "#8f877a", "#9945ff", "#c9a6ff",
                                                         "#d8b47a", "#c8453a")
    img = Image.new("RGBA", (W, H), rgba(INK))
    # the board: a cork panel with a wooden edge, fibres from a fixed noise pattern (same card for the same facts)
    bx0, by0, bx1, by1 = 640, 28, W - 28, H - 28
    cork = Image.new("RGBA", (bx1 - bx0, by1 - by0), rgba("#21190f"))
    noise = Image.effect_noise((bx1 - bx0, by1 - by0), 40).point(lambda v: max(0, v - 118))
    speck = Image.new("RGBA", cork.size, rgba("#8c6642"))
    speck.putalpha(noise.point(lambda v: min(255, v * 2)))
    cork.alpha_composite(speck)
    vig = Image.radial_gradient("L").resize(cork.size).point(lambda v: min(255, max(0, (v - 70) * 2)))
    shade = Image.new("RGBA", cork.size, (0, 0, 0, 0)); shade.putalpha(vig.point(lambda v: v * 150 // 255))
    cork.alpha_composite(shade)
    img.alpha_composite(cork, (bx0, by0))
    dd = ImageDraw.Draw(img)
    dd.rectangle([bx0, by0, bx1, by1], outline=rgba("#2b2016"), width=8)
    cx, cy = (bx0 + bx1) // 2, (by0 + by1) // 2 + 6
    rmin, rmax = 92, 262
    sx, sy = (bx1 - bx0) / 2 / (rmax + 24), (by1 - by0) / 2 / (rmax + 24)   # fit the rings to the board
    lay = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    for r in (rmin + 40, rmax):  # pencil rings
        d.ellipse([(cx - r * sx) * SS, (cy - r * sy) * SS, (cx + r * sx) * SS, (cy + r * sy) * SS], outline=(241, 236, 226, 30), width=2)
    # where each wallet goes: by strength (closer = stronger), starting just outside the photo, then pushed apart so
    # no note or pin covers another, the photo or the stamp (the same idea as the site's board layout)
    placed = []
    for i, rad, r, strong in facts["dots"]:
        ang = i * 2.39996 - math.pi / 2
        dist = 112 + (min(max(rad, rmin), rmax) - rmin) / (rmax - rmin) * 138
        placed.append([cx + math.cos(ang) * dist, cy + math.sin(ang) * dist * 1.05, max(5, r * .7), strong])
    placed = [tuple(p) for p in _spread(placed, (cx, cy), (bx0 + 14, by0 + 14, bx1 - 14, by1 - 14),
                                        [(cx - 90, cy - 106, cx + 90, cy + 106), (bx1 - 350, by1 - 128, bx1, by1)])]
    for x, y, _r, strong in placed:  # yarn, sagging a little
        mx, my = (cx + x) / 2, (cy + y) / 2 + math.hypot(x - cx, y - cy) * .08
        pts = [((1 - t) ** 2 * cx + 2 * (1 - t) * t * mx + t * t * x, (1 - t) ** 2 * cy + 2 * (1 - t) * t * my + t * t * y)
               for t in (k / 12 for k in range(13))]
        col = (164, 107, 255, 200) if strong else (216, 180, 122, 150)
        d.line([(px * SS, py * SS) for px, py in pts], fill=col, width=3 if strong else 2)
    for x, y, r, strong in reversed(placed):  # square paper notes with a pin at the top; the small ones just a pushpin
        if r < 8:
            p = max(3.2, r * .6)
            d.ellipse([(x - p + 1) * SS, (y - p + 2) * SS, (x + p + 1) * SS, (y + p + 2) * SS], fill=(0, 0, 0, 110))
            d.ellipse([(x - p) * SS, (y - p) * SS, (x + p) * SS, (y + p) * SS], fill=rgba("#7b2fe0" if strong else "#a8813f"))
            d.ellipse([(x - p * .55) * SS, (y - p * .6) * SS, (x - p * .05) * SS, (y - p * .15) * SS], fill=(255, 255, 255, 120))
            continue
        d.rectangle([(x - r + 2) * SS, (y - r + 3) * SS, (x + r + 2) * SS, (y + r + 3) * SS], fill=(0, 0, 0, 100))
        d.rectangle([(x - r) * SS, (y - r) * SS, (x + r) * SS, (y + r) * SS], fill=rgba(PAPER, 235))
        d.rectangle([(x - r + 2.5) * SS, (y - r + 2.5) * SS, (x + r - 2.5) * SS, (y + r - 2.5) * SS], outline=rgba(LILAC if strong else SAND, 220), width=3)
        if r >= 8:  # a couple of pencil lines
            for k, w in ((0, .9), (1, .6)):
                ly = y - r * .1 + k * r * .4
                d.line([((x - r * .55) * SS, ly * SS), ((x - r * .55 + 2 * r * .55 * w) * SS, ly * SS)], fill=(143, 135, 122, 200), width=2)
        p, py = 3.5, y - r + 3.5
        d.ellipse([(x - p) * SS, (py - p) * SS, (x + p) * SS, (py + p) * SS], fill=rgba("#7b2fe0" if strong else "#a8813f"))
        d.ellipse([(x - p + 1.3) * SS, (py - p + 1) * SS, (x - .5) * SS, (py - 1.3) * SS], fill=(255, 255, 255, 120))
    img.alpha_composite(lay.resize((W, H), Image.LANCZOS))
    # the trader: a polaroid in the middle, tilted, taped, circled in red pen
    pw, ph, ps = 150, 182, 126
    pol = Image.new("RGBA", (pw, ph), rgba(BONE))
    pd = ImageDraw.Draw(pol)
    drew = False
    if avatar is not None and facts.get("avatar"):
        try:
            av = Image.open(avatar).convert("RGBA")
            side = min(av.size)
            av = av.crop(((av.width - side) // 2, (av.height - side) // 2, (av.width + side) // 2, (av.height + side) // 2))
            pol.alpha_composite(av.resize((ps, ps), Image.LANCZOS), (12, 12))
            drew = True
        except Exception:  # noqa: BLE001 - a broken picture: initials instead
            drew = False
    if not drew:
        pd.rectangle([12, 12, 12 + ps, 12 + ps], fill=rgba("#d9d1c0"))
        ini = "".join(w[0] for w in facts["name"].split()[:2] if w).upper() if facts.get("kol") else "?"
        pd.text((12 + ps / 2, 12 + ps / 2), ini or "?", font=_font(DISP, 44, 800), fill=rgba("#3a342c"), anchor="mm")
    nm, s = facts["name"].upper(), 22
    while s > 12 and pd.textlength(nm, font=_font(DISP, s, 800)) > pw - 16:
        s -= 1
    while len(nm) > 2 and pd.textlength(nm, font=_font(DISP, s, 800)) > pw - 16:  # still too long: cut it with "…"
        nm = nm[:-2].rstrip() + "…"
    pd.text((pw / 2, ph - 22), nm, font=_font(DISP, s, 800), fill=rgba("#161411"), anchor="mm")
    pol = pol.rotate(4, resample=Image.BICUBIC, expand=True)
    sh = Image.new("RGBA", pol.size, (0, 0, 0, 0)); sh.putalpha(pol.getchannel("A").point(lambda v: v * 150 // 255))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8)), (cx - pol.width // 2 + 5, cy - pol.height // 2 + 9))
    img.alpha_composite(pol, (cx - pol.width // 2, cy - pol.height // 2))
    top = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    td = ImageDraw.Draw(top)
    td.ellipse([(cx - 112) * SS, (cy - 124) * SS, (cx + 112) * SS, (cy + 124) * SS], outline=rgba(PEN, 190), width=7)
    tape = [(cx - 34, cy - 104), (cx + 30, cy - 98), (cx + 28, cy - 80), (cx - 36, cy - 86)]
    td.polygon([(x * SS, y * SS) for x, y in tape], fill=rgba(SAND, 140))
    img.alpha_composite(top.resize((W, H), Image.LANCZOS))
    dd = ImageDraw.Draw(img)
    # left: the case sheet
    L = 64
    x = L
    f30 = _font(DISP, 30, 800)
    for t, col in (("under", BONE), ("the", PURPLE), ("rug", BONE)):
        dd.text((x, 88), t, font=f30, fill=rgba(col), anchor="ls")
        x += dd.textlength(t, font=f30)
    dd.text((L, 142), "CASE FILE  ·  SIDE WALLETS", font=_font(SANS, 17, 700), fill=rgba(SAND), anchor="ls")
    name, s = facts["name"], 54
    while s > 18 and dd.textlength(name, font=_font(DISP, s, 800)) > 540:
        s -= 1
    while len(name) > 2 and dd.textlength(name, font=_font(DISP, s, 800)) > 540:
        name = name[:-2].rstrip() + "…"
    dd.text((L, 202), name, font=_font(DISP, s, 800), fill=rgba(BONE), anchor="ls")
    if facts.get("handle"):
        dd.text((L, 238), "@" + facts["handle"], font=_font(SANS, 22, 500), fill=rgba(MUTED), anchor="ls")
    n_s, n_p = facts["strong"], facts["possible"]
    big = f"{n_s} WALLET{'' if n_s == 1 else 'S'}"
    s = 96
    while s > 40 and dd.textlength(big, font=_font(DISP, s, 800)) > 540:
        s -= 2
    dd.text((L, 352), big, font=_font(DISP, s, 800), fill=rgba(PURPLE), anchor="ls")
    dd.text((L, 404), "STRONGLY LINKED ON-CHAIN", font=_font(DISP, 40, 800), fill=rgba(BONE), anchor="ls")
    dd.text((L, 448), f"+ {n_p} possible link{'' if n_p == 1 else 's'} · {facts['traced']:,} wallets traced",
            font=_font(SANS, 23, 500), fill=rgba("#c9c1b3"), anchor="ls")
    dd.rectangle([L, 520, 600, 520], fill=rgba("#26231f"))
    dd.text((L, 562), "undertherug.io", font=_font(SANS, 21, 700), fill=rgba(BONE), anchor="ls")
    dd.text((L, 592), "On-chain evidence, not proof of ownership. Not financial advice.", font=_font(SANS, 15, 500),
            fill=rgba(MUTED), anchor="ls")
    # the stamp, over the board's corner
    if n_s:
        st = Image.new("RGBA", (330, 96), (0, 0, 0, 0))
        sd = ImageDraw.Draw(st)
        sd.rounded_rectangle([4, 4, 326, 92], radius=8, outline=rgba(LILAC, 215), width=5)
        sd.text((165, 44), "STRONGLY LINKED", font=_font(DISP, 34, 800), fill=rgba(LILAC, 215), anchor="mm")
        sd.text((165, 74), f"ON-CHAIN  ·  {n_s} WALLET{'' if n_s == 1 else 'S'}", font=_font(SANS, 15, 700), fill=rgba(LILAC, 215), anchor="mm")
        st = st.rotate(11, resample=Image.BICUBIC, expand=True)
        img.alpha_composite(st, (bx1 - st.width - 6, by1 - st.height - 4))
    buf = io.BytesIO()  # 256 colours: the cork's grain makes a full-colour PNG ~600 KB; this is ~150 KB, looks the same
    img.convert("RGB").quantize(256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE).save(buf, "PNG", optimize=True)
    return buf.getvalue()


class CardStore:
    """One card per wallet (usage DB, table share_card): its key, the PNG, when it was drawn."""

    def __init__(self, path: str | Path):
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            # key: what the card shows (card_key); src: the saved report it was last checked against
            self._db.execute("CREATE TABLE IF NOT EXISTS share_card (address TEXT PRIMARY KEY, key TEXT NOT NULL, "
                             "png BLOB NOT NULL, drawn INTEGER NOT NULL, ms INTEGER, src TEXT)")

    def key(self, address: str) -> str | None:
        with self._lock:
            r = self._db.execute("SELECT key FROM share_card WHERE address=?", (address,)).fetchone()
        return r[0] if r else None

    def src(self, address: str) -> str | None:
        with self._lock:
            r = self._db.execute("SELECT src FROM share_card WHERE address=?", (address,)).fetchone()
        return r[0] if r else None

    def set_src(self, address: str, src: str | None) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE share_card SET src=? WHERE address=?", (src, address))

    def keys(self) -> dict[str, str]:
        with self._lock:
            return dict(self._db.execute("SELECT address, key FROM share_card").fetchall())

    def png(self, address: str) -> tuple[bytes, str] | None:
        with self._lock:
            r = self._db.execute("SELECT png, key FROM share_card WHERE address=?", (address,)).fetchone()
        return (bytes(r[0]), r[1]) if r else None

    def put(self, address: str, key: str, png: bytes, now: float, ms: int, src: str | None = None) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO share_card (address, key, png, drawn, ms, src) VALUES (?,?,?,?,?,?)",
                             (address, key, png, int(now), ms, src))

    def drop(self, address: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM share_card WHERE address=?", (address,))

    def stats(self) -> dict:
        with self._lock:
            n, size, ms = self._db.execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(png)),0), AVG(ms) FROM share_card").fetchone()
        return {"cards": n, "bytes": size, "avg_ms": round(ms) if ms is not None else None}


def ensure(store: CardStore, address: str, R: dict, avatar: Path | None, now: float | None = None,
           src: str | None = None) -> tuple[str, bool] | None:
    """Draw the card unless the stored one already shows the same thing. Returns (key, drawn now), or None when cards
    can't be drawn here. One drawing at a time (the e2-small has two shared cores)."""
    if not available():
        return None
    facts = card_facts(R, avatar)
    k = card_key(facts)
    if store.key(address) == k:
        if src is not None and store.src(address) != src:
            store.set_src(address, src)
        return k, False
    with _lock:
        if store.key(address) == k:
            return k, False
        t = time.perf_counter()
        png = draw(facts, avatar if facts.get("avatar") else None)
        store.put(address, k, png, now if now is not None else time.time(), round((time.perf_counter() - t) * 1000), src)
    return k, True
