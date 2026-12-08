"""The investigation board as SVG markup, for marketing images (X banner, link preview card, build-log posts), drawn
the way the live wallet map draws it (static/app.js `WalletMap`):

- the subject: a taped polaroid with the horned default silhouette, circled in red pen
- wallets: small ones are round pushpins, bigger ones tilted square paper notes with a pin at the top and pencil
  scribbles; purple yarn for strong links, dashed sand thread for possible ones
- a few things that stand out: two index cards ("E1", "E2"), a sticky note, another trader's polaroid
- the "strongly linked on-chain" stamp
- nothing overlaps: every wallet starts at its place by strength, then is pushed clear of the others and of the
  photo, cards, note and stamp (the same idea as the site's `layout()` and sharecard `_spread`)

No real wallets or traders: the subject is anonymous, addresses are placeholders.

    from board_svg import board_svg
    svg = board_svg(660, 420)            # an <svg> element, width x height
"""
from __future__ import annotations

import math

PAPER, PHOTO, INK, INK2 = "#ebe5d8", "#f1ece2", "#161411", "#5f584d"
STRONG, POSSIBLE, PEN, LILAC = "#a46bff", "#d8b47a", "#c8453a", "#c9a6ff"
PIN = {True: ("#dcc2ff", "#5a1fb0"), False: ("#ffe9bf", "#9a7034")}

# the horned default profile picture (the brand mark's figure), in a 88x88 box centred on 0,0
DEVIL = ('<circle cx="0" cy="-8" r="15"/>'
         '<path d="M-10 -19C-16 -24 -17 -31 -14 -36C-12 -30 -9 -26 -4 -23Z"/>'
         '<path d="M10 -19C16 -24 17 -31 14 -36C12 -30 9 -26 4 -23Z"/>'
         '<path d="M-34 44C-34 22 -18 12 0 12S34 22 34 44Z"/>')
SCRIBBLES = ["M-6 -1q1 -1.4 2 0t2 0t2 0t2 0t2 0 M-6 3q1 -1.2 2 0t2 0t2 0t1.5 0 M-6 7q1 -1.2 2 0t2 0",
             "M-6 -2q1.2 -1.3 2.4 0t2.4 0t2.4 0t2.4 0 M-6 2q1 -1 2 0t2 0t2 0 M-6 6q1 -1.2 2 0t2 0t2 0t2 0",
             "M-6 -1q1 -1.2 2 0t2 0t2 0 M-6 3q1.1 -1.3 2.2 0t2.2 0t2.2 0t2.2 0 M-6 7l6 -.5"]


def _half(w: dict) -> float:
    return w["r"] + 3 if w["note"] else w["r"] * .6 + 3


def _spread(ws: list, keep: list, box: tuple, pad: float = 3) -> None:
    """Push wallets apart (and off the keep-out boxes) until nothing overlaps; ws gain final x, y."""
    for w in ws:
        w["ax"], w["ay"] = w["x"], w["y"]
    for step in range(360):
        hit = False
        for i, a in enumerate(ws):
            ha = _half(a)
            for b in ws[i + 1:]:
                hb = _half(b)
                dx, dy = b["x"] - a["x"], b["y"] - a["y"]
                ox, oy = ha + hb + pad - abs(dx), ha + hb + pad - abs(dy)
                if ox > 0 and oy > 0:
                    hit = True
                    if ox < oy:
                        s = (ox if dx >= 0 else -ox) / 2; a["x"] -= s; b["x"] += s
                    else:
                        s = (oy if dy >= 0 else -oy) / 2; a["y"] -= s; b["y"] += s
        for w in ws:
            h = _half(w)
            if step < 240:
                w["x"] += (w["ax"] - w["x"]) * .03; w["y"] += (w["ay"] - w["y"]) * .03
            for x0, y0, x1, y1 in keep:
                ox = min(w["x"] + h - x0, x1 - (w["x"] - h)) + pad
                oy = min(w["y"] + h - y0, y1 - (w["y"] - h)) + pad
                if ox > 0 and oy > 0:
                    hit = True
                    if ox < oy:
                        w["x"] += -ox if w["x"] < (x0 + x1) / 2 else ox
                    else:
                        w["y"] += -oy if w["y"] < (y0 + y1) / 2 else oy
            w["x"] = min(max(w["x"], box[0] + h), box[2] - h)
            w["y"] = min(max(w["y"], box[1] + h), box[3] - h)
        if not hit and step > 240:
            break


def board_svg(W: int, H: int, *, n: int = 44, subject: str = "SUBJECT", case: str = "CASE 0001", stamp: str = "ON-CHAIN",
              uid: str = "b", spots: list | None = None, extras: tuple = ("E1", "E2", "sticky", "other"), pad: float = 3,
              centre: tuple = (.5, .5)) -> str:
    """spots: hand-placed wallets instead of the n generated ones, each (x, y, size, strong, note) with x, y as
    fractions of the board and size in px before scaling (the sparse X banner). extras: which of the index cards,
    sticky note and second trader to draw. pad: clear space kept between wallets. centre: the subject's place."""
    k = min(H / 420, W / 560)                     # paper items scale with the board (by its tighter side)
    cx, cy = W * centre[0], H * centre[1]
    pw, ph = 104 * k, 128 * k                     # the subject's polaroid
    # what stands out, at fixed places (and kept clear of): two index cards, a sticky note, a second trader, the stamp
    cards = [(W * .03, H * .70, "E1 · AbC1…xYz9", "Funded by the subject", -4),
             (W * .05, H * .08, "E2 · Qr7m…Lk2P", "Trades in sync", 3)]
    cards = [c for c in cards if c[2][:2] in extras]
    cw, chh = 150 * k, 50 * k
    sticky = (W - 150 * k, 16 * k, 132 * k, 92 * k)
    other = (W * .74, H * .50, 62 * k, 78 * k)    # centre x, y, width, height
    stamp_box = (W - 300 * k, H - 104 * k, W - 10 * k, H - 8 * k)
    keep = [(cx - pw / 2 - 16 * k, cy - ph / 2 - 16 * k, cx + pw / 2 + 16 * k, cy + ph / 2 + 14 * k),
            *[(x, y - 6 * k, x + cw, y + chh + 6 * k) for x, y, *_ in cards],
            *([(sticky[0] - 6 * k, sticky[1], sticky[0] + sticky[2], sticky[1] + sticky[3] + 8 * k)] if "sticky" in extras else []),
            *([(other[0] - other[2] / 2 - 6 * k, other[1] - other[3] / 2 - 8 * k, other[0] + other[2] / 2 + 6 * k,
                other[1] + other[3] / 2 + 6 * k)] if "other" in extras else []),
            stamp_box]
    # the wallets: placed by strength (closer = stronger), sized by SOL; about a third big enough to be notes
    ws = []
    for i, (fx, fy, size, strong, note) in enumerate(spots or []):
        ws.append({"x": W * fx, "y": H * fy, "r": size * k, "note": note, "strong": strong, "i": i})
    for i in range(0 if spots else n):
        a = -math.pi / 2 + i * 2.39996
        t = (100 + (i * 37 % 150)) / 250          # 0.4 .. 1: how far out, by strength
        strong = i % 5 != 0
        note = i % 3 == 0 or i % 7 == 1
        r = ((10 + (i * 5 % 6)) if note else (5 + (i * 3 % 4))) * k
        ws.append({"x": cx + math.cos(a) * t * (W / 2 - 30 * k), "y": cy + math.sin(a) * t * (H / 2 - 30 * k), "r": r, "note": note,
                   "strong": strong, "i": i})
    _spread(ws, keep, (8 * k, 8 * k, W - 8 * k, H - 8 * k), pad)

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}"><defs>']
    for s, (c1, c2) in PIN.items():
        out.append(f'<radialGradient id="{uid}p{int(s)}" cx="35%" cy="30%" r="70%"><stop offset="0" stop-color="{c1}"/>'
                   f'<stop offset="1" stop-color="{c2}"/></radialGradient>')
    out.append(f'<filter id="{uid}sh" x="-30%" y="-30%" width="160%" height="160%"><feDropShadow dx="1.5" dy="3" stdDeviation="2" '
               f'flood-color="#000" flood-opacity=".5"/></filter>'
               f'<clipPath id="{uid}ph"><rect x="-44" y="-54" width="88" height="88"/></clipPath>'
               f'<clipPath id="{uid}op"><rect x="-26" y="-33" width="52" height="52"/></clipPath></defs>')

    def yarn(x, y, strong):
        dist = math.hypot(x - cx, y - cy)
        col = STRONG if strong else POSSIBLE
        dash = "" if strong else ' stroke-dasharray="6 4"'
        return (f'<path d="M{cx:.1f} {cy:.1f}Q{(cx + x) / 2:.1f} {(cy + y) / 2 + dist * .09:.1f} {x:.1f} {y:.1f}" fill="none" '
                f'stroke="{col}" stroke-width="{1.7 * k if strong else 1.3 * k:.2f}" stroke-linecap="round" opacity=".85"{dash}/>')

    def pin(x, y, strong, r=3.6):
        r *= k
        return (f'<circle cx="{x + 1:.1f}" cy="{y + 2:.1f}" r="{r:.1f}" fill="#000" opacity=".45"/>'
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="url(#{uid}p{int(strong)})"/>')
    # yarn first, under everything
    for w in ws:
        out.append(yarn(w["x"], w["y"], w["strong"]))
    for x, y, *_ in cards:
        out.append(yarn(x + cw - 16 * k, y + 3 * k, True))
    if "other" in extras:
        out.append(yarn(other[0], other[1] - other[3] / 2, True))
    if "sticky" in extras:
        out.append(yarn(sticky[0] + sticky[2] / 2, sticky[1] + 6 * k, False))
    # wallets: round pushpins, or tilted square notes with scribbles and a pin at the top
    for w in ws:
        x, y, r = w["x"], w["y"], w["r"]
        if not w["note"]:
            out.append(pin(x, y, w["strong"], max(3.2, r / k * .6)))
            continue
        rot = (w["i"] % 5 - 2) * 2.4
        col = STRONG if w["strong"] else POSSIBLE
        out.append(f'<g transform="translate({x:.1f} {y:.1f}) rotate({rot})">'
                   f'<rect x="{-r + 1.5:.1f}" y="{-r + 2.5:.1f}" width="{2 * r:.1f}" height="{2 * r:.1f}" fill="#000" opacity=".4"/>'
                   f'<rect x="{-r:.1f}" y="{-r:.1f}" width="{2 * r:.1f}" height="{2 * r:.1f}" fill="{PAPER}"/>'
                   f'<rect x="{-r + 2.5 * k:.1f}" y="{-r + 2.5 * k:.1f}" width="{2 * r - 5 * k:.1f}" height="{2 * r - 5 * k:.1f}" fill="none" '
                   f'stroke="{col}" stroke-width="{1.1 * k:.2f}" opacity=".75"/>'
                   f'<path d="{SCRIBBLES[w["i"] % 3]}" transform="scale({r / 10:.3f})" fill="none" stroke="#8f877a" '
                   f'stroke-width="{.8 / (r / 10) * k:.2f}" stroke-linecap="round" opacity=".85"/>'
                   f'</g>' + pin(x, y - r + 3.6 * k, w["strong"], 3.3))
    # index cards
    for x, y, top, why, rot in cards:
        out.append(f'<g transform="translate({x:.1f} {y:.1f}) rotate({rot})" filter="url(#{uid}sh)">'
                   f'<rect width="{cw:.1f}" height="{chh:.1f}" fill="{PAPER}"/>'
                   f'<line x1="{7 * k:.1f}" x2="{cw - 7 * k:.1f}" y1="{22 * k:.1f}" y2="{22 * k:.1f}" stroke="#c9a8a0" stroke-width=".7"/>'
                   f'<text x="{9 * k:.1f}" y="{17 * k:.1f}" font-family="ui-monospace, Menlo, monospace" font-weight="700" font-size="{12.5 * k:.1f}" fill="{INK}">{top}</text>'
                   f'<text x="{9 * k:.1f}" y="{39 * k:.1f}" font-family="Satoshi" font-weight="600" font-size="{12 * k:.1f}" fill="{INK2}">{why}</text></g>'
                   + pin(x + cw - 16 * k, y + 3 * k, True))  # at the right end, clear of the address
    # sticky note
    if "sticky" in extras:
        sx, sy, sw, sh = sticky
        out.append(f'<g transform="translate({sx:.1f} {sy:.1f}) rotate(4)" filter="url(#{uid}sh)">'
                   f'<path d="M0 0H{sw:.1f}V{sh - 12 * k:.1f}L{sw - 12 * k:.1f} {sh:.1f}H0Z" fill="#e7cf96"/>'
                   + "".join(f'<text x="{10 * k:.1f}" y="{(28 + 19 * j) * k:.1f}" font-family="Cabinet Grotesk" font-weight="700" '
                             f'font-size="{13.5 * k:.1f}" fill="#2a2118">{t}</text>'
                             for j, t in enumerate(("Trades the same", "tokens within", "seconds of them"))) + '</g>'
                   + pin(sx + sw / 2, sy + 6 * k, False))
    # a second trader's polaroid (another known trader linked on-chain)
    if "other" in extras:
        ox_, oy_, ow, oh = other
        out.append(f'<g transform="translate({ox_:.1f} {oy_:.1f}) rotate(5) scale({k:.3f})" filter="url(#{uid}sh)">'
                   f'<rect x="-31" y="-39" width="62" height="78" fill="{PHOTO}"/>'
                   f'<rect x="-26" y="-33" width="52" height="52" fill="#4a3a2e"/>'
                   f'<g clip-path="url(#{uid}op)" fill="#a8927a" transform="translate(0 -7) scale(.58)">{DEVIL}</g>'
                   f'<text x="0" y="33" text-anchor="middle" font-family="Cabinet Grotesk" font-weight="800" font-size="11" fill="{INK}">TRADER B</text>'
                   f'<rect x="-12" y="-44" width="24" height="9" fill="{POSSIBLE}" opacity=".6"/></g>'
                   + pin(ox_, oy_ - oh / 2 + 4 * k, True))
    # the subject: polaroid, tape, horned silhouette, red pen circle
    out.append(f'<g transform="translate({cx:.1f} {cy:.1f}) rotate(-3) scale({k:.3f})" filter="url(#{uid}sh)">'
               f'<rect x="-52" y="-62" width="104" height="128" fill="{PHOTO}"/>'
               f'<rect x="-44" y="-54" width="88" height="88" fill="#3a2e4f"/>'
               f'<g clip-path="url(#{uid}ph)" fill="#8d7fb0">{DEVIL}</g>'
               f'<text x="0" y="52" text-anchor="middle" font-family="Cabinet Grotesk" font-weight="800" font-size="17" fill="{INK}">{subject}</text>'
               f'<text x="0" y="61" text-anchor="middle" font-family="ui-monospace, Menlo, monospace" font-weight="600" font-size="8.5" '
               f'fill="#6b6357" letter-spacing="1">{case}</text>'
               f'<rect x="-22" y="-72" width="44" height="16" fill="{POSSIBLE}" opacity=".6"/></g>')
    out.append(f'<ellipse cx="{cx:.1f}" cy="{cy + 2 * k:.1f}" rx="{84 * k:.1f}" ry="{94 * k:.1f}" fill="none" stroke="{PEN}" '
               f'stroke-width="{2.6 * k:.2f}" opacity=".8" transform="rotate(-8 {cx:.1f} {cy:.1f})"/>')
    # the stamp
    x0, y0, x1, y1 = stamp_box
    out.append(f'<g transform="translate({(x0 + x1) / 2:.1f} {(y0 + y1) / 2:.1f}) rotate(-10)" opacity=".92">'
               f'<rect x="{-128 * k:.1f}" y="{-34 * k:.1f}" width="{256 * k:.1f}" height="{68 * k:.1f}" rx="{8 * k:.1f}" fill="none" '
               f'stroke="{LILAC}" stroke-width="{4 * k:.1f}"/>'
               f'<text x="0" y="{4 * k:.1f}" text-anchor="middle" font-family="Cabinet Grotesk" font-weight="800" font-size="{27 * k:.1f}" '
               f'letter-spacing="1" fill="{LILAC}">STRONGLY LINKED</text>'
               f'<text x="0" y="{22 * k:.1f}" text-anchor="middle" font-family="ui-monospace, Menlo, monospace" font-weight="700" '
               f'font-size="{11 * k:.1f}" letter-spacing="3" fill="{LILAC}">{stamp}</text></g>')
    out.append("</svg>")
    return "".join(out)
