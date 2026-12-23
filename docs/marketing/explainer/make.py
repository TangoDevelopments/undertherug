"""One explainer image for X (1600x900): what UnderTheRug is, in the Case File look. Placeholders only, no real wallets.

    python3 docs/marketing/explainer/make.py   -> docs/marketing/explainer/what-is-undertherug.png
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "docs/marketing/build-log/src"))
sys.path.insert(0, str(ROOT / "design/brand/tools"))
from make import CHROME, page_cf  # noqa: E402
from board_svg import board_svg  # noqa: E402

# A sparse board (owner, 2026-12-06: the 40-wallet one was too busy): nine hand-placed notes, 7 strong (purple yarn)
# and 2 possible (sand thread), one index card, the sticky note and the stamp, with wide clear space between them.
SPOTS = [  # x, y (fractions of the board), size, strong link, paper note
    (.12, .16, 18, True, True), (.36, .10, 17, True, True), (.60, .12, 16, False, True),
    (.88, .46, 18, True, True), (.70, .66, 17, True, True), (.50, .86, 16, True, True),
    (.10, .44, 16, False, True), (.28, .62, 15, True, True), (.84, .27, 15, True, True)]
BOARD = board_svg(640, 520, spots=SPOTS, extras=("E1", "sticky"), pad=24, subject="TRADER A", case="FILE 01",
                  stamp="ON-CHAIN · 7 WALLETS", uid="wx")
STEPS = [("01", "Paste any Solana wallet", "a KOL, a caller, anyone you copy"),
         ("02", "We read the chain", "funding, transfers both ways, batch sends, trades in sync"),
         ("03", "See the wallets behind it", "ranked, each link with its transactions"),
         ("04", "Get alerts", "on Telegram when those wallets move together")]
HTML = page_cf("What is UnderTheRug", "Trade the person,<br><em>not the token.</em>",
               "", f"""
<div class="steps">{''.join(f'<div class="st"><span class="no">{n}</span><div><b>{t}</b><span>{d}</span></div></div>' for n, t, d in STEPS)}</div>
<div class="bd">{BOARD}</div>
<div class="free stampx">Free to start<small>every KOL report public</small></div>
""", """
h1 { font-size: 84px; }
.steps { margin-top: 40px; display: grid; gap: 18px; width: 690px; }
.st { display: flex; gap: 20px; align-items: baseline; }
.st .no { font: 800 22px ui-monospace, Menlo, monospace; color: #d8b47a; letter-spacing: 2px; }
.st b { display: block; font: 800 34px/1.1 "Cabinet Grotesk"; color: #f1ece2; }
.st div span { display: block; font-size: 22px; color: #a99f8f; margin-top: 4px; }
.bd { position: absolute; right: 70px; top: 150px; transform: rotate(1.5deg); box-shadow: 0 30px 60px -20px #000; }
.bd svg { display: block; border-radius: 6px; }
.free { position: absolute; left: 860px; bottom: 120px; color: #c9a6ff; background: rgba(14,13,12,.85); }
""")

if __name__ == "__main__":
    src, png = HERE / "what-is-undertherug.html", HERE / "what-is-undertherug.png"
    src.write_text(HTML)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    "--window-size=1600,900", "--virtual-time-budget=3000", f"--screenshot={png}", src.as_uri()],
                   check=True, capture_output=True)
    print(png)
