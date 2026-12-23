"""X post image (1600x900, Case File look): $JIM (Jim Rainbow), a tracked cluster in at ~$145k that peaked at $520k.
From a real alert (alert id 106, 2026-12-08, owner's "good wallets" cluster). Wallets ANONYMIZED; ticker + token art shown.
Cluster buys 18:47-18:56 UTC (alert sent 18:56:46, ~$300k: the slip shows the buys, not the alert time).
Peak: GeckoTerminal 1-min candles of the Raydium pair, high $520k at 19:00 UTC (supply 1B).

    python3 docs/marketing/posts/jim.py   -> docs/marketing/posts/jim.png
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "docs/marketing/build-log/src"))
from make import CHROME, page_cf  # noqa: E402

ROWS = [  # time (UTC), who, SOL, entry market cap
    ("18:47", "Trader A, linked wallet", "1 SOL", "$145k"),
    ("18:48", "Trader A, main wallet", "5 SOL", "$131k"),
    ("18:56", "Trader B", "16 SOL", "$341k")]

TOKEN = (HERE / "jim-token.png").as_uri()   # the token's own art (sent by the owner)
HTML = page_cf("Cluster alert · $JIM", "Cluster in at $145k.<br><em>Peaked at $520k.</em>",
               "Two tracked traders, plus a wallet strongly linked on-chain to one of them, all went in within 10 minutes.", f"""
<div class="tok paper"><img src="{TOKEN}" alt=""><div class="cap"><b>$JIM</b><span>Jim Rainbow</span></div></div>
<div class="slip paper">
  <div class="hd"><span>DISPATCH · BUY ALERT</span><span>CLUSTER BUYS · DEC 8 UTC</span></div>
  {''.join(f'<div class="r"><span class="mono t">{t}</span><b>{w}</b><span class="mono">{s}</span><span class="mono mc">at {m} mcap</span></div>' for t, w, s, m in ROWS)}
  <div class="r tot"><span class="mono t"></span><b>3 wallets</b><span class="mono">22 SOL</span><span class="mono mc">within 10 min</span></div>
</div>
<div class="st1 stampx">3.6x from the first buy<small>$145k to $520k mcap</small></div>
""", """
.slip { position: absolute; right: 70px; top: 330px; width: 740px; padding: 22px 30px 14px; border-radius: 4px; transform: rotate(-1deg); }
.hd { display: flex; justify-content: space-between; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 3px; color: #5f584d;
  border-bottom: 2px solid #161411; padding-bottom: 10px; margin-bottom: 4px; }
.r { display: grid; grid-template-columns: 80px 1fr 90px 180px; align-items: baseline; gap: 10px; padding: 11px 0;
  border-bottom: 1px dashed #b9b1a1; font-size: 24px; }
.r b { font: 800 26px "Cabinet Grotesk"; } .r .t { color: #5f584d; font-size: 19px; } .r .mono { font-size: 21px; }
.r .mc { text-align: right; color: #6f27d6; font-weight: 700; }
.tot { border-bottom: none; border-top: 2px solid #161411; } .tot b, .tot .mono { color: #161411; }
.out { border-bottom: none; } .out b, .out .mc { color: #b3261e; }
h1 { font-size: 76px; } .sub { max-width: 600px; font-size: 25px; }
.tok { position: absolute; left: 96px; top: 475px; width: 280px; padding: 12px 12px 10px; transform: rotate(-4deg); }
.tok img { display: block; width: 256px; height: 220px; object-fit: cover; object-position: center 35%; }
.tok .cap { display: flex; align-items: baseline; gap: 12px; margin-top: 8px; }
.tok .cap b { font: 800 30px "Cabinet Grotesk"; } .tok .cap span { font-size: 15px; color: #5f584d; white-space: nowrap; }
.st1 { position: absolute; left: 430px; bottom: 150px; color: #c9a6ff; background: rgba(14,13,12,.85); transform: rotate(-8deg); font-size: 26px; }
""")

if __name__ == "__main__":
    src, png = HERE / "jim.html", HERE / "jim.png"
    src.write_text(HTML)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    "--window-size=1600,900", "--virtual-time-budget=3000", f"--screenshot={png}", src.as_uri()],
                   check=True, capture_output=True)
    print(png)
