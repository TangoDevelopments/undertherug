"""The X header in the Case File look (2026-12-03): 1500x500 PNG, drawn from HTML with headless Chrome.

    python3 design/brand/tools/x-banner-case-file.py

Writes design/brand/png/x-banner-case-file.png (and the HTML next to this script). No real wallets or traders:
the subject is the anonymous silhouette, addresses are placeholders. Text stays in the top-left two thirds, clear of
the profile picture that X lays over the bottom-left corner.
"""
import math
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parents[2]
FONTS = ROOT / "undertherug" / "static" / "fonts"
OUT = HERE.parent / "png" / "x-banner-case-file.png"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

LOGO = ('<svg viewBox="0 0 32 32" width="34" height="34"><mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="32" '
        'height="32"><rect width="32" height="32" fill="#fff"/><g fill="#000"><circle cx="12" cy="14.6" r="3.3"/><path d="M8.9 '
        '13C7.7 11.2 7.8 9.2 8.7 8C9.5 9.8 10.4 11 11.4 11.5Z"/><path d="M15.1 13C16.3 11.2 16.2 9.2 15.3 8C14.5 9.8 13.6 11 '
        '12.6 11.5Z"/><path d="M5.5 23.5C5.5 20.2 8.5 19.2 12 19.2S18.5 20.2 18.5 23.5Z"/></g></mask><path fill="#f1ece2" '
        'd="M5 7H21L30 16V22A3 3 0 0 1 27 25H5A3 3 0 0 1 2 22V10A3 3 0 0 1 5 7Z" mask="url(#m)"/><path d="M21 7L30 16H21Z" '
        'fill="#9945ff"/></svg>')

import sys
sys.path.insert(0, str(HERE))
from board_svg import board_svg  # noqa: E402

# A sparse board (owner, 2026-12-04: the 40-wallet one was cluttered): ten hand-placed wallet notes around the
# subject, one index card, the sticky note and the stamp, with wide clear space between them.
SPOTS = [  # x, y (fractions of the board), size, strong link, paper note
    (.13, .19, 18, True, True), (.32, .09, 17, True, True), (.49, .07, 15, False, True), (.66, .10, 17, True, True),
    (.90, .50, 18, True, True), (.73, .69, 16, False, True), (.50, .89, 17, True, True), (.29, .85, 16, True, True),
    (.07, .47, 16, False, True), (.22, .57, 15, True, True)]
BOARD = board_svg(664, 404, spots=SPOTS, extras=("E1", "sticky"), pad=24, centre=(.44, .5))

HTML = f"""<!doctype html><html><head><meta charset="utf-8"><style>
@font-face {{ font-family: "Cabinet Grotesk"; src: url("{(FONTS / 'CabinetGrotesk-Variable.woff2').as_uri()}"); font-weight: 100 900; }}
@font-face {{ font-family: "Satoshi"; src: url("{(FONTS / 'Satoshi-Variable.woff2').as_uri()}"); font-weight: 300 900; }}
* {{ box-sizing: border-box; margin: 0; }}
html, body {{ width: 1500px; height: 500px; overflow: hidden; }}
body {{ background: #0e0d0c; color: #f1ece2; font-family: "Satoshi", sans-serif; position: relative; }}
body::after {{ content: ""; position: absolute; inset: 0; pointer-events: none; opacity: .07;
  background: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180'%3E%3Cfilter id='n'%3E%3CfeTurbulence baseFrequency='.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='180' height='180' filter='url(%23n)'/%3E%3C/svg%3E"); }}
.left {{ position: absolute; left: 84px; top: 58px; width: 640px; }}
.brand {{ display: flex; align-items: center; gap: 10px; font: 800 28px "Cabinet Grotesk"; letter-spacing: -.5px; }}
.brand i {{ font-style: normal; color: #9945ff; }}
.kick {{ margin-top: 34px; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 4px; color: #d8b47a; }}
h1 {{ font: 800 92px/.86 "Cabinet Grotesk"; letter-spacing: -3px; text-transform: uppercase; margin-top: 12px; }}
h1 em {{ font-style: normal; color: #9945ff; position: relative; }}
.sub {{ margin-top: 18px; font: 600 23px "Satoshi"; color: #c9c1b3; }}
.url {{ margin-top: 14px; font: 600 16px ui-monospace, Menlo, monospace; letter-spacing: 2px; color: #8f877a; }}
.board {{ position: absolute; right: 40px; top: 40px; width: 680px; height: 420px; border-radius: 5px; overflow: hidden;
  background: radial-gradient(ellipse at 50% 45%, #2a2016 0%, #1b140d 70%, #120d09 100%);
  box-shadow: inset 0 0 0 8px #2b2016, 0 30px 60px -30px #000; }}
.board svg {{ position: absolute; left: 8px; top: 8px; }}
.t-a {{ font: 700 13px ui-monospace, Menlo, monospace; fill: #161411; }} .t-b {{ font: 600 12px "Satoshi"; fill: #5f584d; }}
.t-c {{ font: 700 13.5px "Cabinet Grotesk"; fill: #2a2118; }} .t-n {{ font: 800 17px "Cabinet Grotesk"; fill: #161411; }}
.t-s {{ font: 600 8.5px ui-monospace, Menlo, monospace; fill: #6b6357; letter-spacing: 1px; }}
.stamp {{ position: absolute; right: 30px; bottom: 26px; transform: rotate(-10deg); border: 4px solid #c9a6ff; color: #c9a6ff;
  border-radius: 8px; padding: 10px 16px 8px; font: 800 27px "Cabinet Grotesk"; letter-spacing: 1px; text-align: center; opacity: .92; }}
.stamp small {{ display: block; font: 700 12px ui-monospace, Menlo, monospace; letter-spacing: 3px; margin-top: 5px; }}
</style></head><body>
<div class="left">
  <div class="brand">{LOGO}<span>under<i>the</i>rug</span></div>
  <div class="kick">CASE FILES &middot; SOLANA</div>
  <h1>Lift the <em>rug.</em></h1>
  <div class="sub">See the wallets a trader doesn't show you.</div>
  <div class="url">UNDERTHERUG.IO</div>
</div>
<div class="board">{BOARD}</div>
</body></html>"""


def main():
    src = HERE / "x-banner-case-file.html"
    src.write_text(HTML)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    "--window-size=1500,500", "--virtual-time-budget=3000", f"--screenshot={OUT}", src.as_uri()],
                   check=True, capture_output=True)
    print(OUT)


if __name__ == "__main__":
    main()
