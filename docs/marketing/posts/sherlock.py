"""Launch post animation for Sherlock (the runners board, open in beta, 2026-12-14): a 13 s clip, Case File look.

    python3 docs/marketing/posts/sherlock.py            -> docs/marketing/posts/sherlock.mp4 (+ sherlock.png poster)
    python3 docs/marketing/posts/sherlock.py --still 7  -> one frame at 7 s (sherlock-7.png), for checking

How: sherlock.html draws the whole scene as a pure function of time (`render(t)`, t from the URL hash). Headless
Chrome screenshots each frame (6 at a time); sherlock_encode.swift (AVFoundation, built into macOS) writes the
H.264 MP4 when this Mac's swift works; the GIF (Pillow) always. Real coins from the board's history (FEED, LEAD
below, pictures in sherlock-coins/); no trader names, no wallets. Run with .venv/bin/python (the GIF needs Pillow).
"""
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "docs/marketing/build-log/src"))
from make import CF_CSS, CHROME, CSS, LOGO  # noqa: E402

FPS, SECONDS, W, H = 25, 13.0, 1600, 900

# Real coins from the board's history (owner, 2026-12-14). The skipped feed: tokens the board listed on volume alone
# (no KOL wallets in), with their market cap then and their own pictures from the board's cache (sherlock-coins/).
# Left out: loaded names (MANIPULATO...), names of real people or companies, non-memecoins.
FEED = [("ARC", "$19k", "ARC.webp"), ("ICE", "$75k", "ICE.webp"), ("RICH", "$78k", "RICH.png"), ("GOONMAN", "$68k", "GOONMAN.png"),
        ("YHCTE", "$30k", "YHCTE.webp"), ("ALON", "$76k", "ALON.png"), ("DOG", "$91k", "DOG.png"), ("GILLA", "$49k", "GILLA.png"),
        ("DURIO", "$86k", "DURIO.png"), ("ETCH", "$156k", "ETCH.png"), ("LHASO", "$91k", "LHASO.png"), ("ICE", "$75k", "ICE.webp")]
# The lead: CALYPSO, a real lead (scored 80+ on 2026-12-11 20:13 UTC at a $173k market cap, 6 KOL wallets in; peaked at
# $2.15M, 12.5x, within its 24 h: Solved +1,155%). Its picture comes from Jupiter's token icon CDN.
LEAD = {"sym": "CALYPSO", "img": "CALYPSO.webp", "fdv": 172_602, "peak": 2_153_894, "x": 12.5, "pct": "+1,155%", "kols": 6,
        "date": "DEC 11"}
COINS = (HERE / "sherlock-coins").as_uri()

HTML = f"""<!doctype html><html><head><meta charset="utf-8"><style>{CSS}{CF_CSS}
body {{ width: {W}px; height: {H}px; overflow: hidden; margin: 0; padding: 0; position: relative; }}
.brand {{ position: absolute; left: 88px; top: 70px; z-index: 5; }}
.foot {{ position: absolute; left: 88px; right: 88px; bottom: 56px; display: flex; justify-content: space-between; z-index: 5; }}
.layer {{ position: absolute; inset: 0; }}
.mono {{ font-family: ui-monospace, Menlo, monospace; }}
/* 1: the stamp */
#k1 {{ position: absolute; left: 0; right: 0; top: 250px; text-align: center; font: 700 20px ui-monospace, Menlo, monospace;
  letter-spacing: 8px; color: #d8b47a; }}
#big {{ position: absolute; left: 50%; top: 300px; font: 900 190px/1 "Cabinet Grotesk"; letter-spacing: 4px; color: #9945ff;
  border: 12px solid #9945ff; border-radius: 22px; padding: 18px 46px 8px; white-space: nowrap; }}
#tag {{ position: absolute; left: 0; right: 0; top: 600px; text-align: center; font: 800 54px "Cabinet Grotesk";
  text-transform: uppercase; letter-spacing: -1px; color: #f1ece2; }}
#tag .cur {{ display: inline-block; width: 4px; height: 50px; background: #d8b47a; vertical-align: -6px; margin-left: 6px; }}
/* 2: scanning */
.ttl {{ position: absolute; left: 88px; top: 190px; width: 640px; }}
.ttl h2 {{ font: 900 84px/.95 "Cabinet Grotesk"; text-transform: uppercase; letter-spacing: -2px; margin: 0; }}
.ttl h2 em {{ color: #9945ff; font-style: normal; }}
.ttl p {{ font-size: 28px; color: #c9c1b3; margin-top: 22px; line-height: 1.35; }}
#feedbox {{ position: absolute; right: 110px; top: 150px; width: 680px; height: 600px; overflow: hidden;
  -webkit-mask-image: linear-gradient(transparent, #000 14%, #000 86%, transparent); }}
#feed {{ position: absolute; left: 0; right: 0; }}
.fr {{ display: grid; grid-template-columns: 52px 1fr 150px 230px; gap: 0 14px; align-items: center; height: 74px; padding: 0 26px; margin-bottom: 10px;
  background: #1b1916; border: 1px solid #2c2925; border-radius: 4px; font-size: 26px; }}
.fr b {{ font: 800 30px "Cabinet Grotesk"; }} .fr img {{ width: 44px; height: 44px; border-radius: 4px; object-fit: cover; }} .fr .v {{ color: #8f877a; text-align: right; font-size: 22px; }}
.fr .why {{ text-align: right; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 2px; color: #6b645a; }}
.fr.noise {{ opacity: .35; }} .fr.noise b {{ text-decoration: line-through; text-decoration-color: #8f877a; }}
.fr.hit {{ background: #ebe5d8; color: #161411; border-color: #9945ff; box-shadow: 0 0 0 4px #9945ff, 0 30px 50px -20px #000; }}
.fr.hit .why {{ color: #6f27d6; }} .fr.hit .v {{ color: #5f584d; }}
#lens {{ position: absolute; width: 190px; height: 190px; border: 10px solid #d8b47a; border-radius: 50%;
  box-shadow: 0 0 0 4px #0e0d0c, inset 0 0 40px rgba(216,180,122,.25); }}
#lens::after {{ content: ""; position: absolute; width: 22px; height: 110px; background: #d8b47a; border-radius: 8px;
  right: -48px; bottom: -92px; transform: rotate(-45deg); }}
/* 3: the lead */
.t3 {{ width: 560px; }} .t3 h2 {{ font-size: 70px; }} .t3 p {{ font-size: 25px; }}
#card {{ position: absolute; right: 100px; top: 300px; width: 760px; padding: 30px 36px; border-radius: 4px; }}
#card .top {{ display: flex; align-items: center; gap: 22px; }}
#card .pic {{ width: 76px; height: 76px; border-radius: 4px; object-fit: cover; }}
#card .sym {{ font: 900 52px "Cabinet Grotesk"; }} #card .ago {{ color: #5f584d; font-size: 20px; }}
#card .nums {{ display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-top: 26px; padding-top: 22px; border-top: 2px solid #161411; }}
#card .n b {{ display: block; font: 900 58px "Cabinet Grotesk"; }} #card .n small {{ color: #5f584d; font-size: 18px; letter-spacing: 1px; }}
#now b {{ color: #2f7d3a; white-space: nowrap; font-size: 50px; }}
#card .kols {{ margin-top: 18px; color: #5f584d; font-size: 21px; }} #card .kols b {{ color: #161411; }}
#card .real {{ font: 700 14px ui-monospace, Menlo, monospace; letter-spacing: 2px; color: #8a6428; }}
.slam {{ position: absolute; font-size: 44px; padding: 14px 24px 10px; border-width: 6px; background: rgba(235,229,216,.92); }}
#hot {{ right: 40px; top: 26px; color: #c2410c; }}
#solved {{ right: 24px; top: 26px; color: #6f27d6; font-size: 30px; padding: 10px 16px 8px; border-width: 5px; }}
#later {{ position: absolute; right: 100px; top: 250px; font: 700 20px ui-monospace, Menlo, monospace; letter-spacing: 6px; color: #d8b47a; }}
#tg {{ position: absolute; right: 100px; top: 150px; width: 560px; display: flex; gap: 16px; align-items: center; padding: 16px 20px;
  background: #22201c; border: 1px solid #3a3631; border-radius: 16px; box-shadow: 0 20px 40px -18px #000; }}
#tg .ic {{ width: 52px; height: 52px; border-radius: 50%; background: #2aabee; display: grid; place-items: center; flex: none; }}
#tg .t1 {{ font: 700 19px "Satoshi"; color: #f1ece2; }} #tg .t2 {{ font-size: 18px; color: #c9c1b3; margin-top: 2px; }}
/* 5: call to action */
#cta {{ position: absolute; left: 0; right: 0; top: 230px; text-align: center; }}
#cta .s {{ font-size: 40px; padding: 12px 26px 8px; border-width: 6px; color: #9945ff; }}
#cta h2 {{ font: 900 96px/.95 "Cabinet Grotesk"; text-transform: uppercase; letter-spacing: -2px; margin: 46px 0 0; }}
#cta h2 em {{ color: #9945ff; font-style: normal; }}
#cta p {{ font-size: 32px; color: #c9c1b3; margin-top: 26px; }}
#cta .url {{ display: inline-block; margin-top: 34px; font: 700 34px ui-monospace, Menlo, monospace; letter-spacing: 4px; color: #d8b47a;
  border-bottom: 3px solid #d8b47a; padding-bottom: 6px; }}
</style></head><body>
<div class="brand">{LOGO}<span>under<i>the</i>rug</span></div>

<div class="layer" id="s1"><div id="k1">UNDERTHERUG PRESENTS</div><div id="big">SHERLOCK</div><div id="tag"></div></div>

<div class="layer" id="s2"><div class="ttl"><h2>Every hot token.<br><em>One question.</em></h2>
  <p>Is KOL money moving in, while it's still early? Most of the feed is noise. Sherlock skips it.</p></div>
  <div id="feedbox"><div id="feed">{''.join(f'<div class="fr" data-i="{i}"><img src="{COINS}/{f}" alt=""><b>${s}</b><span class="v">{v} mcap</span><span class="why"></span></div>' for i, (s, v, f) in enumerate(FEED * 3))}</div></div>
  <div id="lens"></div></div>

<div class="layer" id="s3"><div class="ttl t3"><h2>A new lead.<br><em>Followed<br>for a day.</em></h2>
  <p>On the board and in your Telegram the moment it shows up. Then we watch what it does.</p></div>
  <div id="tg"><div class="ic"><svg width="28" height="28" viewBox="0 0 24 24"><path fill="#fff" d="M9.8 15.6 9.6 19c.4 0 .6-.2.8-.4l1.9-1.8 4 2.9c.7.4 1.3.2 1.5-.7l2.7-12.6c.3-1.1-.4-1.6-1.1-1.3L3.6 10.6c-1.1.4-1.1 1.1-.2 1.3l4.1 1.3 9.5-6c.4-.3.9-.1.5.2"/></svg></div>
    <div><div class="t1">Sherlock · new lead</div><div class="t2">${LEAD["sym"]} · $173k market cap · {LEAD["kols"]} KOL wallets in</div></div></div>
  <div id="later">24 HOURS LATER</div>
  <div class="paper" id="card"><div class="top"><img class="pic" src="{COINS}/{LEAD["img"]}" alt=""><div><div class="sym">${LEAD["sym"]}</div><div class="ago">lead 4 min ago</div></div></div>
    <div class="nums"><div class="n"><b>$173k</b><small>MCAP AT THE LEAD</small></div><div class="n" id="now"><b>$173k</b><small id="nowl">NOW</small></div></div>
    <div class="kols">KOL wallets in: <b>{LEAD["kols"]} tracked traders</b> <span class="real">· A REAL LEAD, {LEAD["date"]}</span></div>
    <span class="stampx slam" id="hot">HOT</span><span class="stampx slam" id="solved">SOLVED ({LEAD["pct"]})</span></div></div>

<div class="layer" id="s5"><div id="cta"><span class="stampx s">SHERLOCK · BETA</span>
  <h2>Finding the crime<br><em>before it happens.</em></h2>
  <p>Free for every signed-in user. Leads on the site and on Telegram.</p><div class="url">UNDERTHERUG.IO</div></div></div>

<div class="foot"><span>SHERLOCK · BETA</span><span>ON-CHAIN DATA. NOT FINANCIAL ADVICE.</span></div>
<script>"""

SCRIPT = r"""
const $ = (id) => document.getElementById(id);
const cl = (x) => Math.max(0, Math.min(1, x));
const seg = (t, a, b) => cl((t - a) / (b - a));
const out = (x) => 1 - Math.pow(1 - x, 3);
const back = (x) => { const c = 1.7; return 1 + (c + 1) * Math.pow(x - 1, 3) + c * Math.pow(x - 1, 2); };
const show = (id, t, a, b, fade = 0.35) => { const o = Math.min(seg(t, a, a + fade), 1 - seg(t, b - fade, b)); $(id).style.opacity = o; return o; };
// a stamp slamming down: big and tilted, then settled, with a little bounce
function slam(el, t, at, rot) {
  const p = seg(t, at, at + 0.28);
  el.style.opacity = t < at ? 0 : Math.min(1, p * 2.5);
  const s = 1 + (1 - back(p)) * 1.6;
  el.style.transform = `rotate(${rot}deg) scale(${t < at ? 2.6 : s})`;
}
const money = (n) => n >= 1e6 ? "$" + (n / 1e6).toFixed(2) + "M" : "$" + Math.round(n / 1e3) + "k";
const TAG = "Finding the crime before it happens.";
function render(t) {
  // 1: the stamp (0 - 3.1)
  show("s1", t, 0, 3.1, 0.4);
  $("k1").style.opacity = seg(t, 0.1, 0.6);
  const big = $("big"), p = seg(t, 0.45, 0.8);
  big.style.opacity = t < 0.45 ? 0 : Math.min(1, p * 2);
  const shake = t > 0.8 && t < 1.0 ? Math.sin((t - 0.8) * 120) * 6 * (1 - seg(t, 0.8, 1.0)) : 0;
  big.style.transform = `translate(calc(-50% + ${shake}px), ${shake / 2}px) rotate(-6deg) scale(${1 + (1 - back(p)) * 1.4})`;
  const n = Math.round(TAG.length * seg(t, 1.1, 2.3));
  $("tag").innerHTML = TAG.slice(0, n) + (t < 2.8 && Math.floor(t * 3) % 2 === 0 ? '<span class="cur"></span>' : "");
  // 2: scanning (3.0 - 6.2)
  const o2 = show("s2", t, 3.0, 6.2, 0.4);
  const scroll = Math.min(t, 5.0) - 3.0, stop = seg(t, 4.6, 5.0);
  $("feed").style.transform = `translateY(${-scroll * 300 * (1 - stop * 0.2) + 40}px)`;
  // the row that sits under the lens when the feed stops (y ~ 470 at 5.0 s) is the hit; rows above it were judged
  const rows = [...document.querySelectorAll(".fr")];
  const stopY = (r) => r.offsetTop + (-2.0 * 300 * 0.8 + 40) + 150;   // its page y once the feed has stopped
  const hit = rows.reduce((b, r) => Math.abs(stopY(r) - 470) < Math.abs(stopY(b) - 470) ? r : b);
  rows.forEach((r) => {
    const i = +r.dataset.i, y = r.getBoundingClientRect().top, isHit = r === hit;
    if (isHit) { r.querySelector("b").textContent = "$" + LEAD.sym; r.querySelector(".v").textContent = "$173k mcap";
      r.querySelector("img").src = LEAD.img; }
    const judged = y < (isHit ? -999 : 420) && t > 3.3;
    r.className = "fr" + (isHit && t > 5.0 ? " hit" : judged ? " noise" : "");
    r.querySelector(".why").textContent = r.className.includes("hit") ? LEAD.kols + " KOL WALLETS IN" : r.className.includes("noise") ? "NO KOL WALLETS" : "";
  });
  const lens = $("lens"), a = (t - 3.0) * 2.2;
  const lx = 1060 + Math.cos(a) * 150 * (1 - stop) - stop * 120, ly = 330 + Math.sin(a * 1.3) * 140 * (1 - stop) + stop * 45;
  lens.style.left = lx + "px"; lens.style.top = ly + "px"; lens.style.opacity = o2 * (1 - seg(t, 5.3, 5.6));
  // 3: the lead (6.0 - 10.2)
  show("s3", t, 6.0, 10.2, 0.4);
  const cin = out(seg(t, 6.1, 6.6));
  $("card").style.transform = `translateX(${(1 - cin) * 500}px) rotate(${-1 + cin}deg)`;
  const tg = out(seg(t, 6.5, 6.9));
  $("tg").style.transform = `translateY(${(1 - tg) * -40}px)`; $("tg").style.opacity = tg * (1 - seg(t, 8.4, 8.7));
  const grow = out(seg(t, 6.9, 8.6));
  const later = t > 8.75;
  $("later").style.opacity = seg(t, 8.75, 8.95);
  // the real path, compressed: from the lead price to its peak, which took ~19 h (the card's clock says so)
  const live = LEAD.fdv * Math.pow(LEAD.peak / LEAD.fdv, grow);
  $("now").querySelector("b").textContent = later ? `${money(LEAD.peak)} (${LEAD.x}x)` : money(live) + (grow > 0.02 ? ` (${(live / LEAD.fdv).toFixed(1)}x)` : "");
  $("nowl").textContent = later ? "PEAK" : "NOW";
  const mins = 4 + grow * (19.5 * 60 - 4);    // CALYPSO peaked ~19.5 h after the lead
  $("card").querySelector(".ago").textContent = later ? "closed after 24 h" : "lead " + (mins < 60 ? Math.round(mins) + " min" : Math.round(mins / 60) + " h") + " ago";
  slam($("hot"), t, 7.5, -8);
  if (later) $("hot").style.opacity = 1 - seg(t, 8.75, 8.85);
  slam($("solved"), t, 9.0, -7);
  // 4: call to action (10.1 - end)
  show("s5", t, 10.1, 99, 0.45);
  const st = $("cta").querySelector(".s"); const sp = seg(t, 10.3, 10.6);
  st.style.transform = `rotate(-4deg) scale(${t < 10.3 ? 2.4 : 1 + (1 - back(sp)) * 1.4})`; st.style.opacity = t < 10.3 ? 0 : Math.min(1, sp * 2.5);
}
render(parseFloat((location.hash || "#0").slice(1)) || 0);
"""

HTML += (f"const LEAD = {{sym: {LEAD['sym']!r}, img: {COINS + '/' + LEAD['img']!r}, fdv: {LEAD['fdv']}, peak: {LEAD['peak']}, "
         f"x: {LEAD['x']}, kols: {LEAD['kols']}}};\n") + SCRIPT + "</script></body></html>"



def shot(html: Path, t: float, png: Path) -> None:
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    f"--window-size={W},{H}", "--virtual-time-budget=1500", f"--screenshot={png}", f"{html.as_uri()}#{t:.3f}"],
                   check=True, capture_output=True)


def main(argv: list[str]) -> int:
    html = HERE / "sherlock.html"
    html.write_text(HTML)
    if "--gif" in argv:   # re-render frames FROM-TO (seconds) into an existing frames folder, then the GIF
        frames, a, b = Path(argv[argv.index("--gif") + 1]), float(argv[argv.index("--gif") + 2]), float(argv[argv.index("--gif") + 3])
        with ThreadPoolExecutor(max_workers=6) as ex:
            list(ex.map(lambda i: shot(html, i / FPS, frames / f"f{i:04d}.png"), range(int(a * FPS), int(b * FPS))))
        make_gif(frames, HERE / "sherlock.gif")
        return 0
    if "--still" in argv:
        t = float(argv[argv.index("--still") + 1])
        out = HERE / f"sherlock-{t:g}.png"
        shot(html, t, out)
        print(out)
        return 0
    frames = Path(tempfile.mkdtemp(prefix="sherlock-frames-"))
    n = int(SECONDS * FPS)
    with ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(lambda i: shot(html, i / FPS, frames / f"f{i:04d}.png"), range(n)))
    shutil.copy(frames / f"f{int(12.0 * FPS):04d}.png", HERE / "sherlock.png")   # poster: the call to action
    make_gif(frames, HERE / "sherlock.gif")
    mp4 = HERE / "sherlock.mp4"
    try:   # needs a working swift (Xcode or healthy Command Line Tools); the GIF is the fallback X plays fine
        subprocess.run(["swift", str(HERE / "sherlock_encode.swift"), str(frames), str(mp4), str(FPS)], check=True,
                       capture_output=True)
        print(mp4)
    except subprocess.CalledProcessError:
        print("no MP4 (swift failed); frames kept in", frames)
        return 0
    shutil.rmtree(frames)
    return 0


def make_gif(frames: Path, out: Path, width: int = 1200, step: int = 2) -> None:
    """Every `step`-th frame, resized; ONE palette (255 colours) sampled from 40 frames across the clip (so the orange, gold and
    green survive and unchanged areas compress between frames: ~5 MB, under X's 15 MB GIF limit); last frame 2.5 s."""
    from PIL import Image
    fr = sorted(frames.glob("f*.png"))[::step]
    h = width * H // W
    imgs = [Image.open(p).convert("RGB").resize((width, h), Image.LANCZOS) for p in fr]
    picks = [imgs[int(i * (len(imgs) - 1) / 39)] for i in range(40)]
    sheet = Image.new("RGB", (width, h * len(picks)))
    for i, im in enumerate(picks):
        sheet.paste(im, (0, h * i))
    pal = sheet.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    q = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in imgs]
    durs = [int(1000 * step / FPS)] * len(q)
    durs[-1] = 2500
    q[0].save(out, save_all=True, append_images=q[1:], duration=durs, loop=0, optimize=True, disposal=1)
    print(out, f"{out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
