"""The "open to everyone" announcement image (1600x900), in the build-log style.

    python3 docs/marketing/build-log/src/open.py   -> docs/marketing/open-to-everyone.png
"""
import subprocess
from pathlib import Path

from make import CHROME, CSS, HERE, LOGO

OUT = HERE.parents[1] / "open-to-everyone.png"

HTML = f"""<!doctype html><html><head><meta charset="utf-8"><style>{CSS}
.tagx {{ position: absolute; top: 84px; right: 88px; font: 700 18px ui-monospace, Menlo, monospace; letter-spacing: 3px; color: #3ccf8e; }}
.grid {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 26px; margin-top: 40px; }}
.c {{ padding: 30px 32px; }} .c.pick {{ border-color: rgba(153,69,255,.75); box-shadow: 0 0 40px rgba(153,69,255,.25); }}
.k {{ font: 700 18px ui-monospace, Menlo, monospace; letter-spacing: 3px; color: #b98bff; }}
.pr {{ font: 800 64px "Cabinet Grotesk"; margin: 8px 0 10px; }} .pr small {{ font: 500 22px "Satoshi"; color: #828793; }}
.c ul {{ margin: 0; padding-left: 24px; font-size: 22px; line-height: 1.6; color: #d4d6dc; }}
h1 {{ max-width: 1440px; font-size: 72px; }}
.pay {{ margin-top: 26px; font-size: 22px; color: #b7bbc4; }} .pay b {{ color: #eeeff1; }}
</style></head><body>
<div class="brand">{LOGO}<span>under<i>the</i>rug</span></div><div class="tagx">&#9679; OPEN TO EVERYONE</div>
<h1>See the wallets a trader <em>doesn't show you.</em></h1>
<div class="grid">
  <div class="panel c"><div class="k">ROOKIE</div><div class="pr">Free</div><ul>
    <li>Every scanned KOL report</li><li>1 new lookup a day</li><li>2 watched clusters + Telegram alerts</li></ul></div>
  <div class="panel c pick"><div class="k">DETECTIVE</div><div class="pr">$15<small>/month</small></div><ul>
    <li>Daily refreshes</li><li>New side wallets as they're funded</li><li>5 clusters, 2 lookups a day</li></ul></div>
  <div class="panel c"><div class="k">CHIEF</div><div class="pr">$45<small>/month</small></div><ul>
    <li>Everything in Detective</li><li>10 lookups a day, first in line</li><li>20 watched clusters</li></ul></div>
</div>
<p class="pay">Sign up in one tap with <b>Telegram</b> or <b>email</b>. Pay in <b>USDC or SOL</b>, straight from Phantom. No card.</p>
<div class="foot"><span>UNDERTHERUG.IO</span><span>EVIDENCE, NOT PROOF OF OWNERSHIP</span></div></body></html>"""

if __name__ == "__main__":
    src = HERE / "open-to-everyone.html"
    src.write_text(HTML)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    "--window-size=1600,900", "--virtual-time-budget=3000", f"--screenshot={OUT}", src.as_uri()],
                   check=True, capture_output=True)
    print(OUT)
