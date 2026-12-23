"""X post image (1600x900, Case File look): one KOL cluster in at a memecoin's launch, one out 15 minutes later.
From a real alert (2026-12-07, Cooker cluster). Wallets ANONYMIZED; the ticker and the token's art are shown (owner's call).
Market cap now: DexScreener main pair, read 2026-12-07 ~00:55 UTC (~$162k).

    python3 docs/marketing/posts/launch-entry.py   -> docs/marketing/posts/launch-entry.png
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "docs/marketing/build-log/src"))
from make import CHROME, page_cf  # noqa: E402

ROWS = [  # time (UTC), who, SOL, entry market cap
    ("00:32", "Linked wallet A", "15 SOL", "$55k"),
    ("00:32", "Linked wallet B", "10 SOL", "$59k"),
    ("00:32", "Linked wallet C", "15 SOL", "$61k"),
    ("00:34", "KOL main wallet", "10 SOL", "$72k")]

TOKEN = (HERE / "launch-entry-token.png").as_uri()   # the token's own art (sent by the owner)
HTML = page_cf("Cluster alert · $USDC", "Flagged at $55k.<br><em>Now $160k.</em>",
               "A KOL's main wallet and 3 wallets strongly linked to it on-chain went in 2 minutes after launch.", f"""
<div class="tok paper"><img src="{TOKEN}" alt=""><div class="cap"><b>$USDC</b><span>United States Dog Coin</span></div></div>
<div class="slip paper">
  <div class="hd"><span>DISPATCH · BUY ALERT</span><span>TOKEN LAUNCHED 00:32 UTC</span></div>
  {''.join(f'<div class="r"><span class="mono t">{t}</span><b>{w}</b><span class="mono">{s}</span><span class="mono mc">at {m} mcap</span></div>' for t, w, s, m in ROWS)}
  <div class="r tot"><span class="mono t"></span><b>4 wallets</b><span class="mono">50 SOL</span><span class="mono mc">within 2 min</span></div>
</div>
<div class="st1 stampx">~3x since the alert<small>$55k to $160k mcap</small></div>
""", """
.slip { position: absolute; right: 70px; top: 300px; width: 740px; padding: 22px 30px 14px; border-radius: 4px; transform: rotate(-1deg); }
.hd { display: flex; justify-content: space-between; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 3px; color: #5f584d;
  border-bottom: 2px solid #161411; padding-bottom: 10px; margin-bottom: 4px; }
.r { display: grid; grid-template-columns: 80px 1fr 110px 180px; align-items: baseline; gap: 10px; padding: 11px 0;
  border-bottom: 1px dashed #b9b1a1; font-size: 24px; }
.r b { font: 800 26px "Cabinet Grotesk"; } .r .t { color: #5f584d; font-size: 19px; } .r .mono { font-size: 21px; }
.r .mc { text-align: right; color: #6f27d6; font-weight: 700; }
.tot { border-bottom: none; border-top: 2px solid #161411; } .tot b, .tot .mono { color: #161411; }
.out { border-bottom: none; } .out b, .out .mc { color: #b3261e; }
h1 { font-size: 92px; } .sub { max-width: 600px; font-size: 25px; }
.tok { position: absolute; left: 96px; top: 480px; width: 280px; padding: 12px 12px 10px; transform: rotate(-4deg); }
.tok img { display: block; width: 256px; height: 196px; object-fit: cover; }
.tok .cap { display: flex; align-items: baseline; gap: 12px; margin-top: 8px; }
.tok .cap b { font: 800 30px "Cabinet Grotesk"; } .tok .cap span { font-size: 15px; color: #5f584d; white-space: nowrap; }
.st1 { position: absolute; left: 430px; bottom: 150px; color: #c9a6ff; background: rgba(14,13,12,.85); transform: rotate(-8deg); font-size: 26px; }
""")

if __name__ == "__main__":
    src, png = HERE / "launch-entry.html", HERE / "launch-entry.png"
    src.write_text(HTML)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    "--window-size=1600,900", "--virtual-time-budget=3000", f"--screenshot={png}", src.as_uri()],
                   check=True, capture_output=True)
    print(png)
