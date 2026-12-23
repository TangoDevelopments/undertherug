"""X teaser image (1600x900, Case File look; "coming soon, free for everyone"): $MOONCAT, flagged by the runner board at 80+ ~2 min after launch
(Jupiter createdAt 01:01:37 UTC, flag 01:03:12 UTC).
Facts from the server's runners.sqlite 80+ log (strong id for HrXV…ETCH): flagged 2026-12-11 01:03 UTC at a $141.9k
market cap, score 80.1, 5-min volume $335k (GeckoTerminal candle); 5 side wallets of 4 tracked traders (strongly
linked on-chain) holding at the flag (holder check); $797.7k at 03:54 UTC. Traders ANONYMIZED, as in jim.py.
Token art: Jupiter's icon (static.datapi.jup.ag), saved as mooncat-token.webp.

    python3 docs/marketing/posts/mooncat.py   -> docs/marketing/posts/mooncat.png
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "docs/marketing/build-log/src"))
from make import CHROME, page_cf  # noqa: E402

ROWS = [  # time (UTC), what, detail; None = redacted (the teaser keeps how it works under wraps)
    ("01:01", "Token launches", ""),
    ("01:03", "Flagged", "$142k mcap"),
    ("01:03", None, None),
    ("01:03", None, None),
    ("03:54", "Trading near", "$798k mcap")]


def row(t, w, d):
    if w is None:
        return f'<div class="r"><span class="mono t">{t}</span><i class="bar w1"></i><i class="bar w2"></i></div>'
    return f'<div class="r"><span class="mono t">{t}</span><b>{w}</b><span class="mono mc">{d}</span></div>'


TOKEN = (HERE / "mooncat-token.webp").as_uri()
HTML = page_cf("Coming soon · free for everyone", "Spotting the day's runners.<br><em>Early.</em>",
               "A sneak peek at something we've been building. Overnight it flagged $MOONCAT 2 minutes after launch.", f"""
<div class="tok paper"><img src="{TOKEN}" alt=""><div class="cap"><b>$MOONCAT</b></div></div>
<div class="slip paper">
  <div class="hd"><span>HOT SHEET · CASE #001</span><span>DEC 11 UTC</span></div>
  {''.join(row(*r) for r in ROWS)}
  <div class="cls stampx">Classified<small>for now</small></div>
</div>
<div class="st1 stampx">$142k to ~$800k<small>in under 3 hours</small></div>
""", """
.slip { position: absolute; right: 70px; top: 372px; width: 760px; padding: 22px 30px 14px; border-radius: 4px; transform: rotate(-1deg); }
.hd { display: flex; justify-content: space-between; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 3px; color: #5f584d;
  border-bottom: 2px solid #161411; padding-bottom: 10px; margin-bottom: 4px; }
.r { display: grid; grid-template-columns: 80px 1fr 170px; align-items: center; gap: 10px; padding: 11px 0; min-height: 30px;
  border-bottom: 1px dashed #b9b1a1; font-size: 24px; }
.r:last-of-type { border-bottom: none; }
.r b { font: 800 24px "Cabinet Grotesk"; } .r .t { color: #5f584d; font-size: 19px; } .r .mono { font-size: 21px; }
.r .mc { text-align: right; color: #6f27d6; font-weight: 700; }
.bar { display: block; height: 22px; background: #161411; border-radius: 2px; } .bar.w1 { width: 86%; } .bar.w2 { width: 70%; justify-self: end; }
.cls { position: absolute; right: 250px; top: 168px; color: #b3261e; transform: rotate(-12deg); font-size: 34px; background: rgba(235,229,216,.6); }
h1 { font-size: 84px; } .sub { max-width: 600px; font-size: 25px; }
.tok { position: absolute; left: 96px; top: 500px; width: 240px; padding: 12px 12px 10px; transform: rotate(-4deg); }
.tok img { display: block; width: 216px; height: 216px; object-fit: cover; }
.tok .cap { display: flex; align-items: baseline; gap: 12px; margin-top: 8px; }
.tok .cap b { font: 800 30px "Cabinet Grotesk"; }
.st1 { position: absolute; left: 400px; bottom: 120px; color: #c9a6ff; background: rgba(14,13,12,.85); transform: rotate(-8deg); font-size: 28px; }
""")

if __name__ == "__main__":
    src, png = HERE / "mooncat.html", HERE / "mooncat.png"
    src.write_text(HTML)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    "--window-size=1600,900", "--virtual-time-budget=3000", f"--screenshot={png}", src.as_uri()],
                   check=True, capture_output=True)
    print(png)
