"""Sherlock 3x posts (owner, 2026-12-14): when a lead (a token in the runner board's 80+ log) first reaches 3x its
lead price inside its 24 h window, the owner gets a ready-to-post X draft in the admin bot, with a Case File card.
The app never posts to X: the owner posts by hand.

- `facts`: the numbers, from the `strong` row only (symbol, lead date, market cap at the lead, the peak, the x, how
  many tracked traders were in). Never a trader name, a wallet or the contract address.
- `draft`: a fixed template (AI features are being sunset: no model calls), checked by `xdrafts.check` (length,
  banned words, every number from the facts, the link, the disclaimer). A symbol with a banned word fails the check
  and the owner gets "write this one by hand".
- `draw`: the 1600x900 PNG card, drawn with Pillow (the `cards` extra, like sharecard.py) in the site's fonts.
"""
from __future__ import annotations

import io
import json
import time

from .xdrafts import DISCLAIMER, MAX_LEN, check, tweet_len

URL = "https://undertherug.io/?src=x"
W, H = 1600, 900
DAILY_CAP = 3            # 3x drafts a UTC day at most (a hot day must not flood the admin bot)


def money(v: float | None) -> str:
    if v is None:
        return "–"
    if v >= 1e6:
        return "$" + f"{v / 1e6:.2f}".rstrip("0").rstrip(".") + "M"
    if v >= 1e3:
        return f"${v / 1e3:.0f}k"
    return f"${v:.0f}"


def times(x: float) -> str:
    """3.27 -> "3.2" (rounded down: never more than it did)."""
    t = int(x * 10) / 10
    return f"{t:.0f}" if t == int(t) else f"{t:.1f}"


def facts(st: dict) -> dict:
    """The packet for one 80+ log row that reached 3x. `kols` = how many tracked traders were in at the lead."""
    x = st["peak_price"] / st["first_price"]
    peak = st.get("peak_fdv") or ((st.get("first_fdv") or 0) * x or None)
    sym = (st.get("symbol") or "").strip().lstrip("$") or "?"
    return {"symbol": "$" + sym, "date": time.strftime("%b %d", time.gmtime(st["first_ts"])).replace(" 0", " "),
            "lead_mcap": money(st.get("first_fdv")), "peak_mcap": money(peak), "x": times(x) + "x",
            "pct": f"+{(x - 1) * 100:,.0f}%", "kols": len(json.loads(st.get("kols") or "[]")), "report_url": URL}


def text(f: dict, long: bool = True) -> str:
    n = f["kols"]
    who = f", with {n} KOL wallet{'' if n == 1 else 's'} in" if n else ""
    return (f"{f['symbol']} became a Sherlock lead on {f['date']} at a {f['lead_mcap']} market cap{who}.\n\n"
            f"It's at {f['x']} since: a {f['peak_mcap']} peak.\n\n"
            + ("Every lead is followed for a day, then closed as Solved or Lost.\n\n" if long else "")
            + f"{URL}\n\n{DISCLAIMER}")


def draft(f: dict) -> dict:
    """{"tweets": [one post], "errors": [...]} (errors = the checker's; [] = ready to post)."""
    t = text(f)
    if tweet_len(t) > MAX_LEN:
        t = text(f, long=False)
    return {"tweets": [t], "errors": check([t], f, frozenset())}


# --- the card

def draw(f: dict, pic: bytes | None = None) -> bytes:
    """The card as PNG bytes: the Sherlock case sheet on the left, the lead's paper card on the right (token picture,
    symbol, market cap at the lead -> the peak, the x, tracked traders in), a 3X stamp. No names, no addresses."""
    from PIL import Image, ImageDraw, ImageFilter

    from .sharecard import DISP, SANS, _font

    def rgba(h, a=255):
        h = h.lstrip("#")
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a
    INK, PAPER, BONE, MUTED, PURPLE, SAND, GREEN, DARK = ("#0e0d0c", "#ebe5d8", "#f1ece2", "#8f877a", "#9945ff",
                                                         "#d8b47a", "#2f7d3a", "#161411")
    img = Image.new("RGBA", (W, H), rgba(INK))
    d = ImageDraw.Draw(img)

    def fit(s: str, size: int, weight: int, width: int, path=DISP, floor: int = 20):
        while size > floor and d.textlength(s, font=_font(path, size, weight)) > width:
            size -= 2
        while len(s) > 2 and d.textlength(s, font=_font(path, size, weight)) > width:
            s = s[:-2].rstrip() + "…"
        return s, _font(path, size, weight)

    # brand + left column
    L, x = 88, 88
    f34 = _font(DISP, 34, 800)
    for t, col in (("under", BONE), ("the", PURPLE), ("rug", BONE)):
        d.text((x, 110), t, font=f34, fill=rgba(col), anchor="ls")
        x += d.textlength(t, font=f34)
    d.text((L, 220), "SHERLOCK  ·  A REAL LEAD", font=_font(SANS, 22, 700), fill=rgba(SAND), anchor="ls")
    h1, f1 = fit(f"Found at {f['lead_mcap']}.", 76, 800, 600)
    d.text((L, 318), h1, font=f1, fill=rgba(BONE), anchor="ls")
    h2, f2 = fit(f"{f['x']} since.", 76, 800, 600)
    d.text((L, 404), h2, font=f2, fill=rgba(PURPLE), anchor="ls")
    n = f["kols"]
    lines = ([f"Sherlock flagged it with {n} KOL", f"wallet{'' if n == 1 else 's'} in, while it was still early."] if n
             else ["Sherlock flagged it while it", "was still early."]) + ["Every lead is followed for a day."]
    for i, ln in enumerate(lines):
        d.text((L, 476 + i * 40), ln, font=_font(SANS, 28, 500), fill=rgba("#c9c1b3"), anchor="ls")
    d.text((L, 700), "UNDERTHERUG.IO", font=_font(SANS, 30, 700), fill=rgba(SAND), anchor="ls")
    d.rectangle([L, 712, L + d.textlength("UNDERTHERUG.IO", font=_font(SANS, 30, 700)), 715], fill=rgba(SAND))
    d.text((L, H - 56), "SHERLOCK · BETA", font=_font(SANS, 18, 700), fill=rgba(MUTED), anchor="ls")
    d.text((W - 88, H - 56), "ON-CHAIN DATA. NOT FINANCIAL ADVICE.", font=_font(SANS, 18, 700), fill=rgba(MUTED), anchor="rs")

    # the lead's paper card, with a soft shadow
    cx0, cy0, cw, ch = 760, 250, 760, 420
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rectangle([cx0 + 6, cy0 + 26, cx0 + cw - 6, cy0 + ch + 20], fill=(0, 0, 0, 200))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(22)))
    d = ImageDraw.Draw(img)
    d.rectangle([cx0, cy0, cx0 + cw, cy0 + ch], fill=rgba(PAPER))
    px, py, ps = cx0 + 36, cy0 + 32, 84
    drew = False
    if pic:
        try:
            im = Image.open(io.BytesIO(pic)).convert("RGBA")
            side = min(im.size)
            im = im.crop(((im.width - side) // 2, (im.height - side) // 2, (im.width + side) // 2, (im.height + side) // 2))
            img.alpha_composite(im.resize((ps, ps), Image.LANCZOS), (px, py))
            drew = True
        except Exception:  # noqa: BLE001 - a picture Pillow can't read: the symbol's first letter instead
            drew = False
    if not drew:
        d.rectangle([px, py, px + ps, py + ps], fill=rgba("#d9d1c0"))
        d.text((px + ps / 2, py + ps / 2), f["symbol"].lstrip("$")[:1].upper() or "?", font=_font(DISP, 44, 800),
               fill=rgba("#3a342c"), anchor="mm")
    sym, fs = fit(f["symbol"], 56, 800, 360)
    d.text((px + ps + 24, py + 52), sym, font=fs, fill=rgba(DARK), anchor="ls")
    d.text((px + ps + 24, py + 82), f"Sherlock lead · {f['date']}", font=_font(SANS, 21, 500), fill=rgba("#5f584d"), anchor="ls")
    ly = cy0 + 150
    d.rectangle([cx0 + 36, ly, cx0 + cw - 36, ly + 2], fill=rgba(DARK))
    col2 = cx0 + 36 + (cw - 72) // 2
    for xx, big, small, colr in ((cx0 + 36, f["lead_mcap"], "MCAP AT THE LEAD", DARK),
                                 (col2, f"{f['peak_mcap']} · {f['x']}", "PEAK SINCE", GREEN)):
        b, fb = fit(big, 60, 900, (cw - 72) // 2 - 16)
        d.text((xx, ly + 92), b, font=fb, fill=rgba(colr), anchor="ls")
        d.text((xx, ly + 126), small, font=_font(SANS, 18, 700), fill=rgba("#5f584d"), anchor="ls")
    ky = cy0 + ch - 44
    x = cx0 + 36
    if n:
        for t, col, w in (("KOL wallets in: ", "#5f584d", 500), (f"{n} tracked trader{'' if n == 1 else 's'}", DARK, 700)):
            d.text((x, ky), t, font=_font(SANS, 23, w), fill=rgba(col), anchor="ls")
            x += d.textlength(t, font=_font(SANS, 23, w))
        x += 14
    d.text((x, ky), f"A REAL LEAD, {f['date'].upper()}", font=_font(SANS, 16, 700), fill=rgba("#8a6428"), anchor="ls")

    # the stamp, tilted over the card's top right corner
    st = Image.new("RGBA", (300, 150), (0, 0, 0, 0))
    sd = ImageDraw.Draw(st)
    sd.rounded_rectangle([5, 5, 295, 145], radius=10, fill=rgba(PAPER, 235), outline=rgba(PURPLE, 230), width=7)
    sd.text((150, 70), f["x"].upper(), font=_font(DISP, 64, 900), fill=rgba(PURPLE, 230), anchor="mm")
    sd.text((150, 118), "SINCE THE LEAD", font=_font(SANS, 18, 700), fill=rgba(PURPLE, 230), anchor="mm")
    st = st.rotate(-9, resample=Image.BICUBIC, expand=True)
    img.alpha_composite(st, (cx0 + cw - st.width + 50, cy0 - st.height // 2 - 10))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()
