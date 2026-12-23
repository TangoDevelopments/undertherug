"""X post image: a real buy alert on $JESUS, as an alert slip in the Case File look (1600x900).

    python3 docs/marketing/posts/jesus-alert.py

Facts from the server's watch DB (alert #72, read 2026-12-05): buy alert, 3 wallets in one tracked cluster, first
buy 2026-12-04 16:50 UTC, alert 17:02 UTC, SOL-weighted entry ~$530k (wallets ~$527k / ~$531k / ~$667k). Peak
~$1.2M is the owner's figure. The wallets are anonymized (Wallet A/B/C): no addresses, names, handles or SOL
amounts, and the time is rounded so the buyers can't be picked out of the token's trades.
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
SRC = HERE.parent / "build-log" / "src"
sys.path.insert(0, str(SRC))
from make import CHROME, page_cf  # noqa: E402

CLIP = ("<svg class='clip' viewBox='0 0 16 44'><path d='M11 13v21a3 3 0 0 1-6 0V8a4 4 0 0 1 8 0v28a6 6 0 0 1-12 0V12' "
        "fill='none' stroke='#9b5cff' stroke-width='1.9' stroke-linecap='round'/></svg>")

WALLETS = [("Wallet A", "~$530k"), ("Wallet B", "~$530k"), ("Wallet C", "~$670k")]
rows = "".join(f'<div class="w"><span>{n}</span><span class="dash"></span><span class="mono">bought @ {m}</span></div>'
               for n, m in WALLETS)

HTML = page_cf("Alert, as it happened", "Three wallets.<br><em>One alert.</em>",
               "A cluster we watch went into the same token within 12 minutes. The alert landed with the market cap they paid.", f"""
<div class="paper slip">{CLIP}
  <div class="hd"><span>DISPATCH</span><span>BUY ALERT</span></div>
  <div class="tok">$JESUS</div>
  <div class="when mono">DEC 4, 2026 &nbsp;/&nbsp; ~17:00 UTC &nbsp;/&nbsp; A TRACKED CLUSTER</div>
  {rows}
  <div class="nums">
    <div><div class="k">Entry market cap</div><div class="v">~$530k</div></div>
    <div class="ar">→</div>
    <div><div class="k">Peak after the alert</div><div class="v pu">~$1.2M</div></div>
  </div>
  <div class="stampx st">~2.3x<small>FROM ALERT TO PEAK</small></div>
</div>
<div class="pol">{CLIP.replace('#9b5cff', '#c4beb3')}<img src="jesus-coin.webp"><span>$JESUS</span></div>
<div class="note">A past alert, not a signal.<br>Wallets anonymized.</div>""", """
h1 { font-size: 74px; line-height: .95; } .sub { max-width: 600px; font-size: 26px; }
.slip { position: absolute; right: 100px; top: 112px; width: 720px; padding: 34px 40px 44px; border-radius: 2px; transform: rotate(-1deg); }
.clip { position: absolute; top: -22px; right: 46px; width: 20px; height: 56px; transform: rotate(8deg); filter: drop-shadow(1px 2px 1.5px rgba(0,0,0,.45)); }
.hd { display: flex; justify-content: space-between; font: 700 16px ui-monospace, Menlo, monospace; letter-spacing: 4px; color: #5f584d;
  border-bottom: 2px solid #161411; padding-bottom: 10px; }
.tok { font: 800 84px/1 "Cabinet Grotesk"; letter-spacing: -2px; margin-top: 22px; }
.when { font-size: 17px; letter-spacing: 2px; color: #5f584d; margin: 12px 0 18px; }
.w { display: flex; align-items: baseline; gap: 12px; font-size: 25px; padding: 8px 0; }
.w span:first-child { font-weight: 700; } .w .dash { flex: 1; border-bottom: 2px dashed #cfc7b7; }
.w .mono { font-size: 20px; color: #3a352d; }
.nums { display: flex; align-items: flex-end; gap: 28px; margin-top: 22px; border-top: 1px dashed #b9b1a1; padding-top: 20px; }
.nums .k { font: 700 14px ui-monospace, Menlo, monospace; letter-spacing: 2px; text-transform: uppercase; color: #5f584d; }
.nums .v { font: 800 62px/1.05 "Cabinet Grotesk"; letter-spacing: -1px; } .nums .pu { color: #6f27d6; }
.ar { font-size: 44px; color: #8a6428; padding-bottom: 10px; }
.st { position: absolute; right: -36px; bottom: -46px; color: #b3261e; background: rgba(235,229,216,.85); font-size: 44px; transform: rotate(-9deg); }
.pol { position: absolute; left: 470px; top: 500px; width: 250px; background: #f4f0e8; padding: 12px 12px 0; transform: rotate(-4deg);
  box-shadow: 0 26px 40px -18px #000; z-index: 2; }
.pol img { display: block; width: 226px; height: 226px; object-fit: cover; filter: grayscale(1) contrast(1.05); }
.pol span { display: block; text-align: center; font: 800 26px/56px "Cabinet Grotesk"; color: #161411; }
.pol .clip { right: auto; left: 30px; transform: rotate(-8deg); }
.note { position: absolute; left: 88px; top: 580px; width: 370px; font: 600 18px/1.5 ui-monospace, Menlo, monospace; letter-spacing: 1px; color: #d8b47a; }
""")


def main():
    # page_cf's fonts are relative to the build-log sources: point them there.
    html = HTML.replace('url("CabinetGrotesk', f'url("{SRC.as_uri()}/CabinetGrotesk').replace('url("Satoshi', f'url("{SRC.as_uri()}/Satoshi')
    src = HERE / "jesus-alert.html"
    src.write_text(html)
    png = HERE / "jesus-alert.png"
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    "--window-size=1600,900", "--virtual-time-budget=3000", f"--screenshot={png}", src.as_uri()],
                   check=True, capture_output=True)
    print(png)


if __name__ == "__main__":
    main()
