"""X post image (1600x900, Case File look): $SANTAHAT, a KOL cluster's buy alert at ~$200k that peaked at $418k.
From a real alert (alert id 96, 2026-12-07 17:56 UTC, Cooker cluster). Wallets ANONYMIZED; ticker + token art shown.
Peak: GeckoTerminal 5-min candles of the PumpSwap pair, high $418k at ~19:00 UTC (supply 988.6M).

    python3 docs/marketing/posts/santahat.py   -> docs/marketing/posts/santahat.png
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "docs/marketing/build-log/src"))
from make import CHROME, page_cf  # noqa: E402

ROWS = [  # time (UTC), who, SOL, entry market cap
    ("17:46", "KOL main wallet", "15 SOL", "$163k"),
    ("17:56", "Linked wallet A", "25 SOL", "$187k"),
    ("17:56", "Linked wallet B", "25 SOL", "$201k")]

TOKEN = (HERE / "santahat-token.png").as_uri()   # the token's own art (sent by the owner)
HTML = page_cf("Cluster alert · $SANTAHAT", "Flagged at $200k.<br><em>Peaked at $418k.</em>",
               "A KOL's main wallet and 2 wallets strongly linked to it on-chain put 65 SOL in. One alert, not fifty.", f"""
<div class="tok paper"><img src="{TOKEN}" alt=""><div class="cap"><b>$SANTAHAT</b><span>Santa Hat</span></div></div>
<div class="slip paper">
  <div class="hd"><span>DISPATCH · BUY ALERT</span><span>ALERT SENT 17:56 UTC</span></div>
  {''.join(f'<div class="r"><span class="mono t">{t}</span><b>{w}</b><span class="mono">{s}</span><span class="mono mc">at {m} mcap</span></div>' for t, w, s, m in ROWS)}
  <div class="r tot"><span class="mono t"></span><b>3 wallets</b><span class="mono">65 SOL</span><span class="mono mc">within 10 min</span></div>
</div>
<div class="st1 stampx">2x within the hour<small>$200k to $418k mcap</small></div>
""", """
.slip { position: absolute; right: 70px; top: 330px; width: 740px; padding: 22px 30px 14px; border-radius: 4px; transform: rotate(-1deg); }
.hd { display: flex; justify-content: space-between; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 3px; color: #5f584d;
  border-bottom: 2px solid #161411; padding-bottom: 10px; margin-bottom: 4px; }
.r { display: grid; grid-template-columns: 80px 1fr 110px 180px; align-items: baseline; gap: 10px; padding: 11px 0;
  border-bottom: 1px dashed #b9b1a1; font-size: 24px; }
.r b { font: 800 26px "Cabinet Grotesk"; } .r .t { color: #5f584d; font-size: 19px; } .r .mono { font-size: 21px; }
.r .mc { text-align: right; color: #6f27d6; font-weight: 700; }
.tot { border-bottom: none; border-top: 2px solid #161411; } .tot b, .tot .mono { color: #161411; }
.out { border-bottom: none; } .out b, .out .mc { color: #b3261e; }
h1 { font-size: 76px; } .sub { max-width: 600px; font-size: 25px; }
.tok { position: absolute; left: 96px; top: 475px; width: 280px; padding: 12px 12px 10px; transform: rotate(-4deg); }
.tok img { display: block; width: 256px; height: 220px; object-fit: cover; object-position: center 60%; }
.tok .cap { display: flex; align-items: baseline; gap: 12px; margin-top: 8px; }
.tok .cap b { font: 800 30px "Cabinet Grotesk"; } .tok .cap span { font-size: 15px; color: #5f584d; white-space: nowrap; }
.st1 { position: absolute; left: 430px; bottom: 150px; color: #c9a6ff; background: rgba(14,13,12,.85); transform: rotate(-8deg); font-size: 26px; }
""")

if __name__ == "__main__":
    src, png = HERE / "santahat.html", HERE / "santahat.png"
    src.write_text(HTML)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    "--window-size=1600,900", "--virtual-time-budget=3000", f"--screenshot={png}", src.as_uri()],
                   check=True, capture_output=True)
    print(png)
