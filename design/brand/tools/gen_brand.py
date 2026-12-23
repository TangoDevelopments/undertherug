"""Generate UnderTheRug brand SVGs (A2 'profile rug' mark) with outlined type."""
import io, math, os, random, sys
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
import uharfbuzz as hb

REPO = sys.argv[1]
OUT = os.path.join(REPO, "design", "brand")
FONTS = os.path.join(REPO, "undertherug", "static", "fonts")
os.makedirs(os.path.join(OUT, "signals"), exist_ok=True)

BG, INK, PURPLE, PURPLE_LT, SAND = "#07080a", "#eeeff1", "#9945ff", "#b98bff", "#d8b47a"


class Face:
    def __init__(self, path, wght):
        f = TTFont(path)
        inst = instantiateVariableFont(f, {"wght": wght})
        buf = io.BytesIO(); inst.flavor = None; inst.save(buf)
        self.tt = TTFont(io.BytesIO(buf.getvalue()))
        self.gs = self.tt.getGlyphSet()
        self.order = self.tt.getGlyphOrder()
        face = hb.Face(buf.getvalue()); self.hbfont = hb.Font(face)
        self.upm = self.tt["head"].unitsPerEm

    def path(self, text, size, x, y, tracking=0.0):
        """Return (svg path d, advance width) for text with baseline at (x, y)."""
        b = hb.Buffer(); b.add_str(text); b.guess_segment_properties()
        hb.shape(self.hbfont, b, {"kern": True, "liga": True})
        s = size / self.upm; pen = SVGPathPen(self.gs); cx = 0.0
        for info, pos in zip(b.glyph_infos, b.glyph_positions):
            name = self.order[info.codepoint]
            tp = TransformPen(pen, (s, 0, 0, -s, x + (cx + pos.x_offset) * s, y - pos.y_offset * s))
            self.gs[name].draw(tp)
            cx += pos.x_advance + tracking * self.upm
        w = (cx - tracking * self.upm) * s
        d = pen.getCommands()
        return round_d(d), w


def round_d(d):
    import re
    return re.sub(r"-?\d+\.\d+", lambda m: f"{float(m.group()):.2f}".rstrip("0").rstrip("."), d)


cab = Face(os.path.join(FONTS, "CabinetGrotesk-Variable.woff2"), 800)
sat_m = Face(os.path.join(FONTS, "Satoshi-Variable.woff2"), 500)
sat_b = Face(os.path.join(FONTS, "Satoshi-Variable.woff2"), 700)

# ---------- mark (32-unit grid) ----------
RUG = "M5 7H21L30 16V22A3 3 0 0 1 27 25H5A3 3 0 0 1 2 22V10A3 3 0 0 1 5 7Z"
FLAP = "M21 7L30 16H21Z"
# A2 + devil: the default profile picture, with horns, cut out of the rug
CUT_FULL = ('<circle cx="12" cy="14" r="3.2"/>'
            '<path d="M9.3 12.2C8.3 10.6 8.4 9 9.2 8C9.8 9.6 10.6 10.6 11.4 11.2Z"/>'
            '<path d="M14.7 12.2C15.7 10.6 15.6 9 14.8 8C14.2 9.6 13.4 10.6 12.6 11.2Z"/>'
            '<path d="M6 23C6 20 8.7 19 12 19S18 20 18 23Z"/>')
# <=24px: bigger head and horns so they survive at 16px
CUT_SMALL = ('<circle cx="12" cy="14.6" r="3.3"/>'
             '<path d="M8.9 13C7.7 11.2 7.8 9.2 8.7 8C9.5 9.8 10.4 11 11.4 11.5Z"/>'
             '<path d="M15.1 13C16.3 11.2 16.2 9.2 15.3 8C14.5 9.8 13.6 11 12.6 11.5Z"/>'
             '<path d="M5.5 23.5C5.5 20.2 8.5 19.2 12 19.2S18.5 20.2 18.5 23.5Z"/>')


def mark_g(mid, rug=INK, flap=PURPLE, small=False, tx=0, ty=0, scale=1):
    cut = CUT_SMALL if small else CUT_FULL
    return (f'<g transform="translate({tx:.2f} {ty:.2f}) scale({scale:.4f})">'
            f'<mask id="{mid}" maskUnits="userSpaceOnUse" x="0" y="0" width="32" height="32"><rect width="32" height="32" fill="#fff"/><g fill="#000">{cut}</g></mask>'
            f'<path d="{RUG}" fill="{rug}" mask="url(#{mid})"/><path d="{FLAP}" fill="{flap}"/></g>')


def svg(w, h, body, extra=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" fill="none">'
            f'{extra}{body}</svg>\n')


def write(name, content):
    with open(os.path.join(OUT, name), "w") as fh:
        fh.write(content)


# mark files
write("mark.svg", svg(32, 32, mark_g("m")))
write("mark-small.svg", svg(32, 32, mark_g("m", small=True)))
write("mark-white.svg", svg(32, 32, mark_g("m", rug="#ffffff", flap="#ffffff")))
write("mark-on-light.svg", svg(32, 32, mark_g("m", rug=BG)))
write("favicon.svg",
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
      f'<style>.r{{fill:{INK}}}@media (prefers-color-scheme: light){{.r{{fill:{BG}}}}}</style>'
      f'<mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="32" height="32"><rect width="32" height="32" fill="#fff"/><g fill="#000">{CUT_SMALL}</g></mask>'
      f'<path class="r" d="{RUG}" mask="url(#m)"/><path d="{FLAP}" fill="{PURPLE}"/></svg>\n')

# ---------- wordmark + lockups ----------
FS = 100  # font size in user units
TRACK = -0.03
CAP = 67.0  # cap height at 100
def wordmark_paths(x, y, size=FS, ink=INK, accent=PURPLE):
    out, cx = [], x
    for part, col in (("under", ink), ("the", accent), ("rug", ink)):
        d, w = cab.path(part, size, cx, y, TRACK)
        out.append(f'<path d="{d}" fill="{col}"/>')
        cx += w + TRACK * size
    return "".join(out), cx - x

wm, wm_w = wordmark_paths(0, 0)
# horizontal lockup: rug body (18 units) spans baseline..cap height
s = CAP / 18.0
mark_w = 32 * s
pad = 8
base = pad + 87  # baseline y (ascender room)
lock_h = base + 26 + pad
gap = 0.26 * FS
mx = pad - 2 * s  # rug left edge (x=2) sits at pad
my = base - 25 * s  # rug bottom (y=25) on baseline
text_x = pad + 28 * s + gap

def lockup(ink=INK, accent=PURPLE, rug=None, flap=PURPLE, mid="m"):
    rug = rug or ink
    body = mark_g(mid, rug=rug, flap=flap, tx=mx, ty=my, scale=s)
    t, w = wordmark_paths(text_x, base, ink=ink, accent=accent)
    return body + t, text_x + w + pad

b, W = lockup()
write("lockup.svg", svg(round(W), round(lock_h), b))
b, W = lockup(ink=BG, accent=PURPLE, rug=BG)
write("lockup-on-light.svg", svg(round(W), round(lock_h), b))
b, W = lockup(ink="#ffffff", accent="#ffffff", rug="#ffffff", flap="#ffffff")
write("lockup-white.svg", svg(round(W), round(lock_h), b))
t, w = wordmark_paths(pad, base)
write("wordmark.svg", svg(round(w + 2 * pad), round(lock_h), t))

# stacked lockup: mark above, centred
st_mark = 2.2 * FS  # mark box size
t_w = wm_w
SW = max(t_w, st_mark) + 2 * pad
sx = (SW - st_mark) / 2
body = mark_g("m", tx=sx, ty=pad, scale=st_mark / 32)
tb, _ = wordmark_paths((SW - t_w) / 2, pad + st_mark * 0.84 + 87)
write("lockup-stacked.svg", svg(round(SW), round(pad + st_mark * 0.84 + 87 + 26 + pad), body + tb))

# ---------- app icons ----------
def glow(cid, cx, cy, r, op=0.28):
    return (f'<radialGradient id="{cid}" cx="{cx}" cy="{cy}" r="{r}" gradientUnits="userSpaceOnUse">'
            f'<stop offset="0" stop-color="{PURPLE}" stop-opacity="{op}"/><stop offset="1" stop-color="{PURPLE}" stop-opacity="0"/></radialGradient>')

def app_icon(size, mark_frac=0.62):
    m = size * mark_frac
    o = (size - m) / 2
    defs = f'<defs>{glow("g", size/2, size*0.56, size*0.55)}</defs>'
    body = (f'<rect width="{size}" height="{size}" fill="{BG}"/><rect width="{size}" height="{size}" fill="url(#g)"/>'
            + mark_g("m", tx=o, ty=o, scale=m / 32))
    return svg(size, size, body, defs)

write("app-icon-512.svg", app_icon(512, 0.58))   # maskable: mark inside the 80% safe circle
write("apple-touch-icon.svg", app_icon(180, 0.64))

# X avatar: purple field, white rug, dark flap (X crops to a circle)
A = 400
m = A * 0.58; o = (A - m) / 2
write("x-avatar.svg", svg(A, A, f'<rect width="{A}" height="{A}" fill="{PURPLE}"/>' + mark_g("m", rug="#ffffff", flap=BG, tx=o, ty=o + 4, scale=m / 32)))
write("x-avatar-dark.svg", svg(A, A, f'<defs>{glow("g", A/2, A*0.55, A*0.6, 0.35)}</defs><rect width="{A}" height="{A}" fill="{BG}"/><rect width="{A}" height="{A}" fill="url(#g)"/>' + mark_g("m", tx=o, ty=o + 4, scale=m / 32)))

# ---------- wallet map motif ----------
def wallet_map(cx, cy, scale, seed, n_strong=9, n_possible=12, rmax=1.0, center="avatar", mid="c"):
    rnd = random.Random(seed)
    lines, nodes = [], []
    def place(n, rmin, rmaxf, kind):
        for i in range(n):
            a = (i + rnd.random() * 0.7) / n * 2 * math.pi + (0.3 if kind == "p" else 0)
            r = (rmin + rnd.random() * (rmaxf - rmin)) * scale
            x, y = cx + math.cos(a) * r, cy + math.sin(a) * r * 0.86
            if kind == "s":
                nr = (5 + rnd.random() * 9) * scale / 200
                lines.append(f'<path d="M{cx:.1f} {cy:.1f}L{x:.1f} {y:.1f}" stroke="{PURPLE}" stroke-opacity=".55" stroke-width="{max(1.2, 1.6*scale/200):.2f}"/>')
                nodes.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{nr*2.1:.1f}" fill="{PURPLE}" fill-opacity=".16" stroke="{PURPLE}" stroke-opacity=".7" stroke-width="{max(1.2, 1.5*scale/200):.2f}"/><circle cx="{x:.1f}" cy="{y:.1f}" r="{nr:.1f}" fill="{PURPLE}"/>')
            else:
                nr = (3 + rnd.random() * 5) * scale / 200
                lines.append(f'<path d="M{cx:.1f} {cy:.1f}L{x:.1f} {y:.1f}" stroke="{SAND}" stroke-opacity=".32" stroke-width="{max(1, 1.1*scale/200):.2f}"/>')
                nodes.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{nr*2:.1f}" stroke="{SAND}" stroke-opacity=".8" stroke-width="{max(1.1, 1.3*scale/200):.2f}"/><circle cx="{x:.1f}" cy="{y:.1f}" r="{nr*0.75:.1f}" fill="{SAND}"/>')
    place(n_strong, 0.32, 0.62 * rmax, "s")
    place(n_possible, 0.7 * rmax, 1.0 * rmax, "p")
    cr = 34 * scale / 200
    # centre: anonymous default avatar, cut out of a light disc
    centre = (f'<circle cx="{cx}" cy="{cy}" r="{cr*1.9:.1f}" fill="{PURPLE}" fill-opacity=".18"/>'
              f'<circle cx="{cx}" cy="{cy}" r="{cr*1.25:.1f}" stroke="{PURPLE}" stroke-width="{2*scale/200:.2f}"/>'
              f'<mask id="{mid}" maskUnits="userSpaceOnUse" x="{cx-cr:.1f}" y="{cy-cr:.1f}" width="{2*cr:.1f}" height="{2*cr:.1f}"><rect x="{cx-cr:.1f}" y="{cy-cr:.1f}" width="{2*cr:.1f}" height="{2*cr:.1f}" fill="#fff"/>'
              f'<circle cx="{cx}" cy="{cy - cr*0.22:.1f}" r="{cr*0.34:.1f}" fill="#000"/><ellipse cx="{cx}" cy="{cy + cr*0.78:.1f}" rx="{cr*0.62:.1f}" ry="{cr*0.5:.1f}" fill="#000"/></mask>'
              f'<circle cx="{cx}" cy="{cy}" r="{cr:.1f}" fill="{INK}" mask="url(#{mid})"/>')
    return "".join(lines) + "".join(nodes) + centre


def mono_caps(text, size, x, y, face=sat_b, track=0.2, col=PURPLE_LT):
    d, w = face.path(text, size, x, y, track)
    return f'<path d="{d}" fill="{col}"/>', w

# ---------- Open Graph card 1200x630 ----------
W, H = 1200, 630
defs = f'<defs>{glow("g", 905, 330, 420, 0.30)}</defs>'
body = [f'<rect width="{W}" height="{H}" fill="{BG}"/><rect width="{W}" height="{H}" fill="url(#g)"/>']
body.append(wallet_map(905, 330, 300, seed=7, mid="c"))
ls = 0.36
body.append(f'<g transform="translate(72 64) scale({ls})">{lockup(mid="lm")[0]}</g>')
d, w1 = cab.path("Lift the", 132, 66, 318, -0.045); body.append(f'<path d="{d}" fill="{INK}"/>')
d, _ = cab.path("rug.", 132, 66, 440, -0.045); body.append(f'<path d="{d}" fill="{PURPLE}"/>')
d, _ = sat_m.path("See the wallets a trader", 32, 72, 508, -0.01); body.append(f'<path d="{d}" fill="{INK}"/>')
d, _ = sat_m.path("doesn’t show you.", 32, 72, 550, -0.01); body.append(f'<path d="{d}" fill="{INK}"/>')
p, _ = mono_caps("UNDERTHERUG.IO", 16, 1128 - 0, 590, track=0.22, col="#b7bbc4")
# right-align the url
_, uw = sat_b.path("UNDERTHERUG.IO", 16, 0, 0, 0.22)
p, _ = mono_caps("UNDERTHERUG.IO", 16, W - 72 - uw, 590, track=0.22, col="#b7bbc4")
body.append(p)
write("og-card.svg", svg(W, H, "".join(body), defs))

# ---------- X banner 1500x500 ----------
W, H = 1500, 500
defs = f'<defs>{glow("g", 1240, 250, 380, 0.28)}</defs>'
body = [f'<rect width="{W}" height="{H}" fill="{BG}"/><rect width="{W}" height="{H}" fill="url(#g)"/>']
body.append(wallet_map(1240, 250, 205, seed=11, n_strong=10, n_possible=14, mid="c"))
p, _ = mono_caps("PRIVATE BETA · SOLANA", 16, 434, 142, track=0.22)
body.append(p)
d, _ = cab.path("Trade the person,", 72, 430, 224, -0.045); body.append(f'<path d="{d}" fill="{INK}"/>')
d, _ = cab.path("not the token.", 72, 430, 296, -0.045); body.append(f'<path d="{d}" fill="{PURPLE}"/>')
d, _ = sat_m.path("See the wallets a trader doesn’t show you.", 23, 434, 344, -0.01); body.append(f'<path d="{d}" fill="#b7bbc4"/>')
write("x-banner.svg", svg(W, H, "".join(body), defs))

# ---------- signal icons (24 grid, currentColor lines, purple accent) ----------
SW_ = 'stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"'
SIG = {
    "funding": f'<path d="M8 12H15.5M13 9.5L15.5 12L13 14.5" {SW_}/><circle cx="5" cy="12" r="2.5" fill="{PURPLE}"/><circle cx="19.5" cy="12" r="2.5" {SW_}/>',
    "back-and-forth": f'<path d="M8.5 9.5H15.5M13.5 7.5L15.5 9.5L13.5 11.5M15.5 14.5H8.5M10.5 12.5L8.5 14.5L10.5 16.5" {SW_}/><circle cx="4.5" cy="12" r="2.5" fill="{PURPLE}"/><circle cx="19.5" cy="12" r="2.5" {SW_}/>',
    "batch-sends": f'<path d="M7.5 12L16.8 5.8M7.5 12H16.5M7.5 12L16.8 18.2" {SW_}/><circle cx="5" cy="12" r="2.5" fill="{PURPLE}"/><circle cx="19" cy="4.8" r="2" {SW_}/><circle cx="19" cy="12" r="2" {SW_}/><circle cx="19" cy="19.2" r="2" {SW_}/>',
    "same-destination": f'<path d="M7.2 5.8L16.5 12M7.5 12H16.5M7.2 18.2L16.5 12" {SW_}/><circle cx="5" cy="4.8" r="2" {SW_}/><circle cx="5" cy="12" r="2" {SW_}/><circle cx="5" cy="19.2" r="2" {SW_}/><circle cx="19" cy="12" r="2.5" fill="{PURPLE}"/>',
    "trading-in-sync": f'<path d="M4 5V9M9 5V9M19.5 5V9M4 15V19M9 15V19M19.5 15V19" {SW_}/><path d="M14.25 4V20" stroke="{PURPLE}" stroke-width="2.25" stroke-linecap="round"/>',
}
for k, v in SIG.items():
    write(f"signals/{k}.svg", f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none">{v}</svg>\n')

print("lockup", round(W), "wm", round(wm_w))
for fn in sorted(os.listdir(OUT)):
    print(fn)
