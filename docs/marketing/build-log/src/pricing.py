"""Draws the plans image (1600x900) in the build-log style, with headless Chrome.

    python3 docs/marketing/build-log/src/pricing.py

Writes docs/marketing/pricing.png. Plans and prices come from docs/marketing/pricing.md (owner, 2026-12-02).
"""
import subprocess

from make import CHROME, CSS, HERE, LOGO

OUT = HERE.parents[1] / "pricing.png"

PLANS = [
    ("Rookie", "Free", "", "Start free: every scanned report, open anytime.", False, [
        (True, "Every scanned KOL report, as often as you like"), (True, "Side wallets refreshed weekly"),
        (True, "1 new lookup a day"), (True, "2 watched clusters, buy alerts on site + Telegram"),
        (True, "Export, private wallet names"), (True, "Silent movers, 24 h delay")]),
    ("Detective", "$15", "/ month", "Stay current: daily data, every alert.", True, [
        (True, "Daily refresh, new wallets as they're funded"), (True, "2 new lookups a day"),
        (True, "5 watched clusters"), (True, "Sell alerts and new-wallet alerts"),
        (True, "Silent movers, live"), (True, "Everything in Rookie")]),
    ("Chief", "$45", "/ month", "Everything in Detective, at full speed.", False, [
        (True, "10 new lookups a day, front of the queue"), (True, "20 watched clusters"),
        (True, "All Detective features"), (True, 'Sherlock: AI alerts for unusual activity <span class="soon">SOON</span>')]),
]

def card(name, price, per, tag, feat, rows):
    items = "".join(f'<li class="{"" if ok else "no"}"><i>{"✓" if ok else "–"}</i><span>{t}</span></li>' for ok, t in rows)
    badge = '<div class="pop">MOST POPULAR</div>' if feat else ""
    return (f'<div class="panel pc{" feat" if feat else ""}">{badge}<div class="nm">{name}</div>'
            f'<div class="pr">{price}<span>{per}</span></div><div class="tg">{tag}</div><ul>{items}</ul></div>')


EXTRA = """
.tag { display: none; }
h1 { margin-top: 34px; font-size: 64px; } .sub { font-size: 24px; margin-top: 10px; }
.plans { display: grid; grid-template-columns: repeat(3, 1fr); gap: 26px; margin-top: 34px; }
.pc { padding: 28px 32px; position: relative; } .pc.feat { border: 2px solid #9945ff; background: rgba(40, 26, 66, .7); }
.pop { position: absolute; top: -15px; left: 32px; background: #9945ff; color: #fff; font: 700 14px ui-monospace, Menlo, monospace;
  letter-spacing: 2px; padding: 5px 12px; border-radius: 8px; }
.nm { font: 800 30px "Cabinet Grotesk"; color: #b98bff; } .feat .nm { color: #eeeff1; }
.pr { font: 800 60px/1.05 "Cabinet Grotesk"; margin-top: 6px; letter-spacing: -1px; } .pr span { font: 500 20px "Satoshi"; color: #828793; margin-left: 8px; letter-spacing: 0; }
.tg { font-size: 19px; color: #b7bbc4; margin: 8px 0 16px; }
ul { list-style: none; padding: 0; display: grid; gap: 10px; font-size: 19px; line-height: 1.3; }
li { display: flex; gap: 12px; } li i { font-style: normal; color: #3ccf8e; font-weight: 800; width: 16px; flex: none; }
li.no { color: #555a64; } li.no i { color: #555a64; }
.soon { font: 700 12px ui-monospace, Menlo, monospace; letter-spacing: 1.5px; color: #d8b47a; border: 1px solid #d8b47a;
  border-radius: 6px; padding: 2px 6px; margin-left: 6px; vertical-align: 2px; white-space: nowrap; }
.note { font-size: 18px; color: #828793; margin-top: 22px; } .note b { color: #d8b47a; font-weight: 600; }
.foot { bottom: 40px; }
"""

HTML = f"""<!doctype html><html><head><meta charset="utf-8"><style>{CSS}{EXTRA}</style></head><body>
<div class="brand">{LOGO}<span>under<i>the</i>rug</span></div>
<h1>Pick your <em>badge.</em></h1><p class="sub">From rookie to chief: fresher data, more lookups, sharper alerts.</p>
<div class="plans">{"".join(card(*p) for p in PLANS)}</div>
<div class="note"><b>Founding testers:</b> Detective free for 3 months, then $9/month locked in. Monthly billing.</div>
<div class="foot"><span>UNDERTHERUG.IO</span><span>EVIDENCE, NOT PROOF OF OWNERSHIP · NOT FINANCIAL ADVICE</span></div></body></html>"""


def main():
    src = HERE / "pricing.html"
    src.write_text(HTML)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    "--window-size=1600,900", "--virtual-time-budget=3000", f"--screenshot={OUT}", src.as_uri()],
                   check=True, capture_output=True)
    print(OUT)


if __name__ == "__main__":
    main()
