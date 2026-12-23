"""Draws the build-log images (1600x900, X's 16:9) from HTML with headless Chrome.

    python3 docs/marketing/build-log/src/make.py

No real wallets anywhere: every address and name in these images is a placeholder.
"""
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE.parents[3] / "undertherug" / "buildlog" / "images"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

LOGO = ('<svg viewBox="0 0 32 32" width="40" height="40"><mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="32" '
        'height="32"><rect width="32" height="32" fill="#fff"/><g fill="#000"><circle cx="12" cy="14.6" r="3.3"/><path d="M8.9 '
        '13C7.7 11.2 7.8 9.2 8.7 8C9.5 9.8 10.4 11 11.4 11.5Z"/><path d="M15.1 13C16.3 11.2 16.2 9.2 15.3 8C14.5 9.8 13.6 11 '
        '12.6 11.5Z"/><path d="M5.5 23.5C5.5 20.2 8.5 19.2 12 19.2S18.5 20.2 18.5 23.5Z"/></g></mask><path fill="#eeeff1" '
        'd="M5 7H21L30 16V22A3 3 0 0 1 27 25H5A3 3 0 0 1 2 22V10A3 3 0 0 1 5 7Z" mask="url(#m)"/><path d="M21 7L30 16H21Z" '
        'fill="#9945ff"/></svg>')

CSS = """
@font-face { font-family: "Cabinet Grotesk"; src: url("CabinetGrotesk-Variable.woff2"); font-weight: 100 900; }
@font-face { font-family: "Satoshi"; src: url("Satoshi-Variable.woff2"); font-weight: 300 900; }
* { box-sizing: border-box; margin: 0; }
html, body { width: 1600px; height: 900px; overflow: hidden; }
body { background: radial-gradient(1100px 700px at 78% 45%, #1f1233 0%, #0b0a10 55%, #07080a 100%); color: #eeeff1;
  font-family: "Satoshi", system-ui, sans-serif; padding: 72px 88px; position: relative; }
.brand { display: flex; align-items: center; gap: 12px; font: 800 30px "Cabinet Grotesk"; letter-spacing: -.5px; }
.brand i { font-style: normal; color: #9945ff; }
.tag { position: absolute; top: 84px; right: 88px; font: 700 18px ui-monospace, Menlo, monospace; letter-spacing: 3px;
  color: #b98bff; text-transform: uppercase; }
h1 { font: 800 76px/1.02 "Cabinet Grotesk"; letter-spacing: -2px; margin-top: 52px; max-width: 1200px; }
h1 em { font-style: normal; color: #9945ff; }
.sub { font-size: 28px; color: #b7bbc4; margin-top: 18px; max-width: 1100px; line-height: 1.35; }
.foot { position: absolute; bottom: 60px; left: 88px; right: 88px; display: flex; justify-content: space-between;
  font: 600 18px ui-monospace, Menlo, monospace; letter-spacing: 3px; color: #828793; }
.panel { background: rgba(22, 25, 32, .78); border: 1px solid rgba(255,255,255,.1); border-radius: 22px; }
.mono { font-family: ui-monospace, "SF Mono", Menlo, monospace; }
.purple { color: #9945ff; } .sand { color: #d8b47a; } .ok { color: #3ccf8e; } .muted { color: #828793; }
"""


def page(n: int, title: str, sub: str, body: str, extra_css: str = "") -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>{CSS}{extra_css}</style></head><body>
<div class="brand">{LOGO}<span>under<i>the</i>rug</span></div><div class="tag">Build log #{n}</div>
<h1>{title}</h1>{f'<p class="sub">{sub}</p>' if sub else ''}{body}
<div class="foot"><span>UNDERTHERUG.IO</span><span>EVIDENCE, NOT PROOF OF OWNERSHIP</span></div></body></html>"""


CF_CSS = """
body { background: #0e0d0c; color: #f1ece2; }
body::after { content: ""; position: absolute; inset: 0; pointer-events: none; opacity: .07;
  background: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180'%3E%3Cfilter id='n'%3E%3CfeTurbulence baseFrequency='.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='180' height='180' filter='url(%23n)'/%3E%3C/svg%3E"); }
.kick { font: 700 18px ui-monospace, Menlo, monospace; letter-spacing: 4px; color: #d8b47a; text-transform: uppercase; margin-top: 46px; }
h1 { text-transform: uppercase; font-size: 76px; line-height: .92; letter-spacing: -2px; margin-top: 14px; } h1 em { color: #9945ff; }
.sub { color: #c9c1b3; } .foot { color: #8f877a; }
.paper { background: #ebe5d8; color: #161411; box-shadow: 0 30px 50px -24px #000; }
.stampx { display: inline-block; border: 4px solid currentColor; border-radius: 8px; color: #c9a6ff; padding: 12px 18px 10px;
  font: 800 30px "Cabinet Grotesk"; letter-spacing: 1px; text-transform: uppercase; text-align: center; transform: rotate(-10deg); opacity: .92; }
.stampx small { display: block; font: 700 14px ui-monospace, Menlo, monospace; letter-spacing: 3px; margin-top: 6px; }
"""


def page_cf(kicker: str, title: str, sub: str, body: str, extra_css: str = "") -> str:
    """The Case File look (2026-12-03 on). No build-log number on the image (owner): the post text carries it."""
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>{CSS}{CF_CSS}{extra_css}</style></head><body>
<div class="brand">{LOGO}<span>under<i>the</i>rug</span></div><div class="kick">{kicker}</div>
<h1>{title}</h1>{f'<p class="sub">{sub}</p>' if sub else ''}{body}
<div class="foot"><span>UNDERTHERUG.IO</span><span>EVIDENCE, NOT PROOF OF OWNERSHIP</span></div></body></html>"""


SIGNALS = [("Funding", "who paid for it"), ("Back and forth", "transfers both ways"), ("Batch sends", "split in the same minute"),
           ("Same destination", "profits land together"), ("Trading in sync", "same tokens, seconds apart")]

IMAGES = {}

# 1: the pipeline
IMAGES[1] = page(1, "One wallet in.<br><em>Every link explained.</em>", "", f"""
<div class="flow">
  <div class="panel box w"><div class="k">Paste a wallet</div><div class="mono big">AbC1…xYz9</div>
    <div class="muted s">its funding, transfers and trades</div></div>
  <div class="arrow">→</div>
  <div class="sig">{''.join(f'<div class="panel row"><b>{t}</b><span class="muted">{d}</span></div>' for t, d in SIGNALS)}</div>
  <div class="arrow">→</div>
  <div class="panel box r"><div class="k">Ranked, with proof</div>
    <div class="band"><i style="background:#9945ff"></i>Strongly linked</div>
    <div class="band"><i style="background:#b98bff;opacity:.6"></i>Possibly linked</div>
    <div class="band"><i style="background:#555a64"></i>Weak</div>
    <div class="muted s">every link opens its transactions on Solscan</div></div>
</div>""", """
.flow { display: flex; align-items: center; gap: 26px; margin-top: 58px; }
.box { padding: 30px 32px; width: 360px; } .box .k { font: 700 18px ui-monospace, Menlo, monospace; letter-spacing: 2px;
  text-transform: uppercase; color: #b98bff; } .big { font-size: 38px; margin: 18px 0 12px; } .s { font-size: 20px; margin-top: 14px; line-height: 1.35; }
.arrow { font-size: 54px; color: #9945ff; }
.sig { display: grid; gap: 12px; width: 470px; } .row { padding: 15px 22px; display: flex; justify-content: space-between;
  align-items: baseline; font-size: 23px; } .row span { font-size: 18px; }
.band { display: flex; align-items: center; gap: 14px; font-size: 25px; margin-top: 18px; }
.band i { width: 18px; height: 18px; border-radius: 50%; display: inline-block; }
""")

# 2: checked by hand
IMAGES[2] = page(2, "Checked by hand.", "We went through our test traders' linked wallets one by one.", """
<div class="stats">
  <div class="panel st main"><div class="n">96<span>/96</span></div><div class="l">wallets ranked <b class="purple">strongly linked</b> held up</div></div>
  <div class="panel st"><div class="n sm">16<span>/20</span></div><div class="l">in the <b>possible</b> band: that's where the doubt lives, and we label it that way</div></div>
</div>""", """
.stats { display: grid; grid-template-columns: 1.25fr 1fr; gap: 28px; margin-top: 64px; }
.st { padding: 44px 48px; } .n { font: 800 190px/1 "Cabinet Grotesk"; letter-spacing: -6px; color: #9945ff; }
.n span { color: #555a64; font-size: .55em; letter-spacing: -2px; } .n.sm { font-size: 150px; color: #eeeff1; }
.l { font-size: 30px; color: #b7bbc4; margin-top: 18px; line-height: 1.3; } .l b { color: #eeeff1; }
""")

# 3: one-way vs both ways
IMAGES[3] = page(3, "One-way funding is everywhere.<br><em>Both ways isn't.</em>", "", """
<div class="two">
  <div class="panel c"><div class="k muted">ONE WAY</div>
    <svg viewBox="0 0 520 170" width="520" height="170"><circle cx="80" cy="85" r="50" fill="#1c1f27" stroke="#555a64" stroke-width="3"/>
      <circle cx="440" cy="85" r="50" fill="#1c1f27" stroke="#555a64" stroke-width="3"/>
      <line x1="140" y1="85" x2="372" y2="85" stroke="#828793" stroke-width="4"/><path d="M372 72 L398 85 L372 98Z" fill="#828793"/>
      <text x="80" y="94" fill="#eeeff1" font-size="26" text-anchor="middle" font-family="Satoshi">Trader</text>
      <text x="440" y="94" fill="#eeeff1" font-size="26" text-anchor="middle" font-family="Satoshi">Wallet</text>
      <text x="260" y="66" fill="#828793" font-size="22" text-anchor="middle" font-family="Menlo">SOL, once</text></svg>
    <p>Hundreds of wallets got SOL from a trader once. On its own, it says little.</p></div>
  <div class="panel c hi"><div class="k purple">BOTH WAYS</div>
    <svg viewBox="0 0 520 170" width="520" height="170"><circle cx="80" cy="85" r="50" fill="#2a1747" stroke="#9945ff" stroke-width="3"/>
      <circle cx="440" cy="85" r="50" fill="#2a1747" stroke="#9945ff" stroke-width="3"/>
      <line x1="140" y1="66" x2="372" y2="66" stroke="#9945ff" stroke-width="4"/><path d="M372 53 L398 66 L372 79Z" fill="#9945ff"/>
      <line x1="148" y1="106" x2="380" y2="106" stroke="#d8b47a" stroke-width="4"/><path d="M148 93 L122 106 L148 119Z" fill="#d8b47a"/>
      <text x="80" y="94" fill="#eeeff1" font-size="26" text-anchor="middle" font-family="Satoshi">Trader</text>
      <text x="440" y="94" fill="#eeeff1" font-size="26" text-anchor="middle" font-family="Satoshi">Wallet</text></svg>
    <p><b class="big">69 of 69</b> wallets we checked with money going both ways were linked.</p></div>
</div>""", """
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 30px; margin-top: 60px; }
.c { padding: 34px 40px; } .c .k { font: 700 20px ui-monospace, Menlo, monospace; letter-spacing: 3px; margin-bottom: 18px; }
.c.hi { border-color: rgba(153,69,255,.55); box-shadow: 0 0 80px rgba(153,69,255,.18); }
.c p { font-size: 28px; color: #b7bbc4; line-height: 1.35; margin-top: 18px; } .big { font: 800 40px "Cabinet Grotesk"; }
""")

# 4: a year back
dots = "".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{c}"/>' for x, y, r, c in [
    (120, 70, 11, "#d8b47a"), (210, 120, 8, "#d8b47a"), (300, 60, 13, "#d8b47a"), (390, 110, 9, "#d8b47a"), (470, 75, 10, "#d8b47a"),
    (560, 125, 8, "#d8b47a"), (640, 65, 12, "#d8b47a"), (730, 105, 9, "#d8b47a"), (800, 80, 8, "#d8b47a"),
    (930, 95, 9, "#9945ff"), (1000, 60, 8, "#9945ff"), (1080, 120, 10, "#9945ff"), (1150, 85, 8, "#9945ff"), (1230, 105, 9, "#9945ff"),
    (1290, 70, 11, "#9945ff"), (1350, 115, 8, "#9945ff")])
IMAGES[4] = page(4, "Reaching a year back.", "History runs out after a few months. Older large transfers get their own scan.", f"""
<div class="panel tl">
  <svg viewBox="0 0 1420 230" width="100%" height="200">
    <rect x="860" y="20" width="540" height="150" rx="14" fill="rgba(153,69,255,.12)" stroke="rgba(153,69,255,.5)"/>
    <rect x="20" y="20" width="830" height="150" rx="14" fill="rgba(216,180,122,.07)" stroke="rgba(216,180,122,.45)" stroke-dasharray="8 8"/>
    {dots}
    <line x1="20" y1="195" x2="1400" y2="195" stroke="#555a64" stroke-width="2"/>
    <text x="20" y="226" fill="#828793" font-size="22" font-family="Menlo">12 months ago</text>
    <text x="1400" y="226" fill="#828793" font-size="22" font-family="Menlo" text-anchor="end">today</text>
  </svg>
  <div class="lg"><span><i style="background:#9945ff"></i>full history (recent months)</span>
    <span><i style="background:#d8b47a"></i>large transfers found by the year scan</span></div>
</div>
<div class="res"><div><b>3 → 5</b><span>strongly linked</span></div><div><b>7 → 20</b><span>possibly linked</span></div>
  <div class="note muted">one active trader, before and after</div></div>""", """
.tl { margin-top: 34px; padding: 22px 30px 18px; } .lg { display: flex; gap: 40px; font-size: 22px; color: #b7bbc4; margin-top: 8px; }
.lg i { width: 14px; height: 14px; border-radius: 50%; display: inline-block; margin-right: 10px; }
.res { display: flex; gap: 60px; align-items: baseline; margin-top: 18px; } .res b { font: 800 64px "Cabinet Grotesk"; color: #eeeff1; margin-right: 14px; }
.res span { font-size: 26px; color: #b7bbc4; } .note { font-size: 22px; margin-left: auto; }
""")

# 5: the live lookup
STEPS = [("done", "Wallet history", "2,206 transactions · 0:16"), ("done", "A year of large transfers", "done: past year · 0:12"),
         ("done", "Funding tree", "14 wallets in the tree · 0:11"), ("done", "Direct transfers", "7 wallets traded money with it · 0:01"),
         ("done", "Shared destinations", "1 shared · 0:09"), ("run", "Matching trades", "")]
CHK = {"done": "&#10003;"}
rows = "".join(f'<div class="stp {s}"><span class="ic">{CHK.get(s, "")}</span><span class="t">{t}</span><span class="d mono">{d}</span></div>' for s, t, d in STEPS)
IMAGES[5] = page(5, "No black box. <em>Watch it work.</em>", "", f"""
<div class="panel lk"><div class="lr mono">● LOOKUP RUNNING</div><div class="who">A trader <span class="mono muted">(AbC1…xYz9)</span></div>
  <div class="bar"><i></i></div>{rows}</div>""", """
.lk { margin-top: 36px; padding: 26px 40px; width: 1424px; } .lr { color: #b98bff; letter-spacing: 3px; font-size: 18px; font-weight: 700; }
.who { font: 800 44px "Cabinet Grotesk"; margin: 8px 0 14px; } .who span { font-size: 26px; font-weight: 400; }
.bar { height: 6px; background: #1c1f27; border-radius: 4px; margin-bottom: 10px; } .bar i { display: block; height: 100%; width: 78%; background: #9945ff; border-radius: 4px; }
.stp { display: grid; grid-template-columns: 46px 1fr auto; align-items: center; padding: 6px 0; font-size: 25px; }
.stp .d { color: #828793; font-size: 20px; } .stp.wait .t { color: #555a64; }
.ic { width: 28px; height: 28px; border-radius: 50%; display: inline-block; }
.done .ic { background: #9945ff; color: #fff; font-size: 17px; font-weight: 800; display: grid; place-items: center; }
.run .ic { border: 3px solid #9945ff; border-left-color: transparent; } .wait .ic { border: 3px solid #555a64; }
""")

# 6: cluster alerts
IMAGES[6] = page(6, "Watch a cluster, <em>not a wallet.</em>", "", """
<div class="six">
  <div class="panel tg"><div class="hd"><span class="av">U</span><div><b>UnderTheRug alerts</b><div class="muted">bot</div></div></div>
    <div class="msg">🔔 <b>Trader A cluster</b><br>3 wallets traded <b>$TOKEN</b> within 4 min<br>
      <span class="mono muted">AbC1…xYz9 · DeF2…uVw3 · GhJ3…kLm4</span><br><span class="muted">seconds after it landed on-chain</span>
      <div class="btns"><span>Open on UnderTheRug</span><span>Solscan</span></div></div>
    <div class="msg">🆕 <b>New linked wallet</b> in Trader A cluster<br><span class="mono muted">MnO5…pQr6</span> · added to the cluster</div></div>
  <ul class="pts"><li>A trader and their linked wallets, saved as one cluster</li><li>Pings on the site and on Telegram</li>
    <li>New linked wallets join on their own</li><li>Filter by token type and trade size</li></ul>
</div>""", """
.six { display: grid; grid-template-columns: 760px 1fr; gap: 56px; margin-top: 40px; align-items: start; }
.tg { padding: 24px 28px; background: #17212b; border-color: rgba(255,255,255,.08); }
.hd { display: flex; gap: 14px; align-items: center; font-size: 22px; padding-bottom: 14px; border-bottom: 1px solid rgba(255,255,255,.08); }
.av { width: 46px; height: 46px; border-radius: 50%; background: #9945ff; display: grid; place-items: center; font-weight: 800; }
.msg { background: #182533; border-radius: 16px; padding: 14px 22px; margin-top: 12px; font-size: 23px; line-height: 1.45; }
.msg .mono { font-size: 19px; } .btns { display: flex; gap: 10px; margin-top: 12px; }
.btns span { flex: 1; text-align: center; background: #2b5278; border-radius: 10px; padding: 8px; font-size: 19px; }
.pts { list-style: none; padding: 0; font-size: 30px; line-height: 1.35; color: #b7bbc4; display: grid; gap: 22px; margin-top: 16px; }
.pts li::before { content: ""; display: inline-block; width: 12px; height: 12px; border-radius: 50%; background: #9945ff; margin-right: 16px; vertical-align: middle; }
""")

# 7: what we leave out
OUT_ = [("Exchanges and bridges", "everyone touches them"), ("Routers and protocols", "programs, not people"),
        ("Bots and busy hubs", "thousands of counterparties"), ("Other traders' public wallets", "shown apart, never counted")]
IMAGES[7] = page(7, "The links we <em>refuse</em> to make.", "Filtered out before anything is scored.", f"""
<div class="seven"><div class="outs">{''.join(f'<div class="panel o"><span class="x">✕</span><b>{t}</b><span class="muted">{d}</span></div>' for t, d in OUT_)}</div>
  <div class="panel keep"><div class="k purple">WHAT'S LEFT</div><div class="kk">Fewer links.<br>Ones you can check.</div></div></div>""", """
.seven { display: grid; grid-template-columns: 1fr 470px; gap: 34px; margin-top: 50px; }
.outs { display: grid; gap: 14px; } .o { display: grid; grid-template-columns: 40px 1fr auto; align-items: center; padding: 20px 26px; font-size: 26px; }
.o .muted { font-size: 21px; } .x { color: #ff7a7a; font-size: 24px; }
.keep { padding: 40px; display: flex; flex-direction: column; justify-content: center; border-color: rgba(153,69,255,.55);
  box-shadow: 0 0 90px rgba(153,69,255,.2); } .keep .k { font: 700 20px ui-monospace, Menlo, monospace; letter-spacing: 3px; }
.kk { font: 800 56px/1.08 "Cabinet Grotesk"; margin-top: 18px; letter-spacing: -1px; }
""")

# 8: a report a day
cards = "".join(f"""<div class="panel rc"><div class="ava" style="background:{c}"></div><b>Trader {n}</b>
  <div class="mono muted">AbC{i}…xYz{i}</div><div class="cnt"><span class="purple">{s}</span> strongly linked</div>
  <div class="muted p">{p} possibly linked</div></div>"""
                for i, (n, c, s, p) in enumerate([("A", "#9945ff", 5, 12), ("B", "#d8b47a", 3, 8), ("C", "#3ccf8e", 7, 4)], 1))
IMAGES[8] = page(8, "Today's three.", "A public report a day. Every link with its transactions, no sign-in needed.", f"""
<div class="eight">{cards}</div>
<div class="row8"><span>🌙 refreshed every night</span><span>🆕 new linked wallets get a badge</span><span>🔗 one link per trader</span></div>""", """
.eight { display: grid; grid-template-columns: repeat(3, 1fr); gap: 26px; margin-top: 46px; }
.rc { padding: 32px; position: relative; font-size: 30px; } .ava { width: 74px; height: 74px; border-radius: 50%; margin-bottom: 18px; opacity: .85; }
.rc .mono { font-size: 20px; margin-top: 6px; } .cnt { margin-top: 22px; font-size: 26px; } .cnt span { font: 800 46px "Cabinet Grotesk"; }
.p { font-size: 22px; margin-top: 6px; }
.new { position: absolute; top: 30px; right: 30px; background: rgba(60,207,142,.15); color: #3ccf8e; border: 1px solid #3ccf8e;
  border-radius: 999px; padding: 4px 14px; font-size: 18px; font-weight: 700; }
.row8 { display: flex; gap: 44px; margin-top: 34px; font-size: 25px; color: #b7bbc4; }
""")

# 9: one trader, one row (search + trader view)
W9 = [("AbC1…xYz9", "4", "2", "Open report"), ("DeF2…uVw3", "1", "0", "Open report"), ("GhJ3…kLm4", None, None, "Look up")]
rows9 = "".join(
    f'<div class="tw"><span class="mono">{a}</span>'
    + (f'<span class="n"><b class="purple">{s}</b> strong · <b class="sand">{p}</b> possible</span>' if s else '<span class="n muted">not looked up yet</span>')
    + f'<span class="bt">{b}</span></div>' for a, s, p, b in W9)
IMAGES[9] = page(9, "One trader, <em>one row.</em>", "Several public wallets under one X account now show up as one result.", f"""
<div class="nine">
  <div class="panel sr"><div class="q mono">trader a<i></i></div>
    <div class="hit on"><span class="ava a1"></span><div><b>Trader A</b><div class="mono muted">@trader_a · 3 wallets</div></div></div>
    <div class="hit"><span class="ava a2"></span><div><b>Trader A</b><div class="mono muted">@another_a · 1 wallet</div></div></div>
    <div class="cap muted">same name, different account: kept apart</div></div>
  <div class="arrow">→</div>
  <div class="panel tv"><div class="th"><span class="ava a1 big"></span><div><b>Trader A</b><div class="mono muted">@trader_a · 3 wallets</div></div></div>
    {rows9}<div class="cap muted">each wallet keeps its own lookup and report</div></div>
</div>""", """
.nine { display: grid; grid-template-columns: 560px 60px 1fr; gap: 24px; margin-top: 44px; align-items: start; }
.sr, .tv { padding: 24px 28px; } .q { font-size: 24px; padding: 14px 18px; border: 2px solid #9945ff; border-radius: 14px; margin-bottom: 14px; }
.q i { display: inline-block; width: 2px; height: 26px; background: #eeeff1; vertical-align: middle; margin-left: 3px; }
.hit { display: flex; gap: 16px; align-items: center; padding: 12px 14px; border-radius: 14px; font-size: 26px; }
.hit.on { background: #1c1f27; } .hit .mono, .th .mono { font-size: 20px; margin-top: 2px; }
.ava { width: 54px; height: 54px; border-radius: 50%; flex: none; } .ava.big { width: 70px; height: 70px; }
.a1 { background: linear-gradient(135deg, #9945ff, #3a2a5c); } .a2 { background: linear-gradient(135deg, #d8b47a, #3a3020); }
.arrow { font-size: 54px; color: #9945ff; text-align: center; margin-top: 120px; }
.th { display: flex; gap: 18px; align-items: center; font-size: 30px; margin-bottom: 14px; }
.tw { display: grid; grid-template-columns: 1fr auto auto; gap: 22px; align-items: center; padding: 14px 18px; margin-top: 10px;
  border: 1px solid rgba(255,255,255,.1); border-radius: 14px; font-size: 22px; }
.tw .mono { font-size: 22px; } .tw .n b { font: 800 28px "Cabinet Grotesk"; }
.bt { border: 1px solid rgba(255,255,255,.18); border-radius: 10px; padding: 6px 14px; font-size: 19px; font-weight: 700; }
.cap { font-size: 20px; margin-top: 16px; padding-left: 4px; }
""")


# 10: the market cap each wallet traded at
IMAGES[10] = page(10, "Bought at <em>what</em> market cap?", "Cluster alerts now show the market cap the linked wallets traded at, next to today's.", """
<div class="ten">
  <div class="panel tg"><div class="hd"><span class="av">U</span><div><b>UnderTheRug alerts</b><div class="muted">bot</div></div></div>
    <div class="msg">🟢 <b>BUY</b> · <b>Trader A</b><br>🪙 <b>$TOKEN</b><br>👥 3 wallets bought within 2 min<br>💰 ~3.5 SOL in<br>
      🎯 Bought at ~<b>$150k</b> mcap <span class="muted">(now $310k)</span></div>
    <div class="msg">🔴 <b>SELL</b> · <b>Trader A</b> · <b>$TOKEN</b><br>🎯 Sold at ~<b>$475k</b> mcap</div></div>
  <div class="panel per"><div class="k purple">PER WALLET</div>
    <div class="pw"><span class="mono">AbC1…xYz9</span><b>@ $100k</b></div>
    <div class="pw"><span class="purple">Trader A</span><b>@ $200k</b></div>
    <div class="pw"><span class="mono">GhJ3…kLm4</span><b>@ $250k</b></div>
    <div class="cap muted">from each trade's own SOL and token amounts.<br>Missing data? The figure is left out.</div></div>
</div>""", """
.ten { display: grid; grid-template-columns: 820px 1fr; gap: 44px; margin-top: 30px; align-items: start; }
.tg { padding: 24px 28px; background: #17212b; border-color: rgba(255,255,255,.08); }
.hd { display: flex; gap: 14px; align-items: center; font-size: 22px; padding-bottom: 14px; border-bottom: 1px solid rgba(255,255,255,.08); }
.av { width: 46px; height: 46px; border-radius: 50%; background: #9945ff; display: grid; place-items: center; font-weight: 800; }
.msg { background: #182533; border-radius: 16px; padding: 14px 22px; margin-top: 12px; font-size: 23px; line-height: 1.45; }
.msg .mono { font-size: 19px; }
.per { padding: 30px 32px; } .per .k { font: 700 20px ui-monospace, Menlo, monospace; letter-spacing: 3px; margin-bottom: 10px; }
.pw { display: flex; justify-content: space-between; align-items: center; padding: 16px 18px; margin-top: 10px; font-size: 24px;
  border: 1px solid rgba(255,255,255,.1); border-radius: 14px; } .pw b { font: 800 28px "Cabinet Grotesk"; }
.cap { font-size: 20px; margin-top: 18px; line-height: 1.4; }
""")


# 11: home page sorted and paged
CARDS11 = [('Trader A', '@trader_a · 3 wallets', 12, 3), ('Trader B', '@trader_b', 10, 4), ('Trader C', '@trader_c', 10, 0), ('Trader D', '@trader_d', 9, 4), ('Trader E', '@trader_e', 8, 2), ('Trader F', '@trader_f', 7, 3)]
cards11 = "".join(f'<div class="panel kc"><div class="kh"><span class="ava11"></span><div><b>{n}</b><div class="mono muted">{h}</div></div></div>'
                  f'<div class="kn"><span class="purple"><b>{s}</b> strong</span><span class="sand"><b>{p}</b> possible</span></div></div>'
                  for n, h, s, p in CARDS11)
IMAGES[11] = page(11, "Most links <em>first.</em>", "The KOL list now opens on the traders with the most strongly linked wallets.", f"""
<div class="el">
  <div class="bar11"><div class="seg11"><span class="on">Strong links</span><span>PnL</span><span>A–Z</span></div>
    <span class="mono muted">1,000+ traders, a page at a time</span></div>
  <div class="grid11">{cards11}</div>
  <div class="pg11 mono"><span class="muted">← Prev</span><b>1 of 42</b><span>Next →</span></div>
</div>""", """
.el { margin-top: 34px; } .bar11 { display: flex; justify-content: space-between; align-items: center; }
.seg11 { display: inline-flex; padding: 5px; border-radius: 16px; border: 1px solid rgba(255,255,255,.12); background: rgba(255,255,255,.04); }
.seg11 span { font: 700 22px "Satoshi"; padding: 10px 24px; border-radius: 12px; color: #828793; }
.seg11 .on { background: rgba(153,69,255,.18); color: #c9a6ff; box-shadow: inset 0 0 0 1px rgba(153,69,255,.5); }
.bar11 .mono { font-size: 20px; }
.grid11 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; margin-top: 22px; }
.kc { padding: 20px 24px; } .kh { display: flex; gap: 16px; align-items: center; font-size: 26px; } .kh .mono { font-size: 18px; margin-top: 2px; }
.ava11 { width: 50px; height: 50px; border-radius: 50%; background: linear-gradient(135deg, #9945ff, #3a2a5c); flex: none; }
.kn { display: flex; gap: 26px; margin-top: 12px; font-size: 20px; } .kn b { font: 800 34px "Cabinet Grotesk"; margin-right: 6px; }
.pg11 { display: flex; justify-content: flex-end; gap: 26px; margin-top: 18px; font-size: 20px; align-items: center; }
""")


# 13: open sign-up
IMAGES[13] = page(13, "Open to <em>everyone.</em>", "No invite, no card, no password: sign up in one tap.", """
<div class="th">
  <div class="panel auth13">
    <div class="tgb">&#10148;&nbsp; Continue with Telegram</div>
    <div class="or13 muted"><i></i>or<i></i></div>
    <div class="em13"><span class="mono muted">you@email.com</span><span class="eb">Email me a code</span></div>
    <div class="code13 mono">4 8 2 &nbsp;1 9 7</div>
    <div class="muted cap13">Telegram: press Start, the page signs you in.<br>Email: a 6-digit code, good for 10 minutes.</div>
  </div>
  <div class="panel rk13"><div class="k purple">ROOKIE &middot; FREE</div><div class="pr13">$0</div>
    <ul><li>Every scanned KOL report</li><li>1 new lookup a day</li><li>2 watched clusters, alerts on Telegram</li>
    <li>Export and private wallet names</li></ul></div>
</div>""", """
.th { display: grid; grid-template-columns: 760px 1fr; gap: 44px; margin-top: 34px; align-items: start; }
.auth13 { padding: 34px 36px; }
.tgb { background: #9945ff; color: #fff; border-radius: 16px; padding: 22px; text-align: center; font: 800 28px "Satoshi"; }
.or13 { display: flex; align-items: center; gap: 16px; margin: 18px 0; font-size: 20px; } .or13 i { flex: 1; height: 1px; background: rgba(255,255,255,.12); }
.em13 { display: flex; gap: 14px; } .em13 > span { border: 1px solid rgba(255,255,255,.14); border-radius: 14px; padding: 18px 20px; font-size: 22px; }
.em13 .mono { flex: 1; } .eb { font: 700 22px "Satoshi"; }
.code13 { margin-top: 18px; border: 1px solid rgba(153,69,255,.6); border-radius: 14px; padding: 16px 20px; font-size: 30px; letter-spacing: 4px; }
.cap13 { font-size: 20px; margin-top: 18px; line-height: 1.45; }
.rk13 { padding: 34px 36px; } .rk13 .k { font: 700 20px ui-monospace, Menlo, monospace; letter-spacing: 3px; }
.pr13 { font: 800 76px "Cabinet Grotesk"; margin: 10px 0 6px; }
.rk13 ul { margin: 0; padding-left: 26px; font-size: 24px; line-height: 1.7; }
""")

IMAGES[14] = page(14, "Pay with <em>crypto.</em>", "USDC or SOL on Solana, from any wallet. No card, no subscription.", """
<div class="th14">
  <div class="panel ord14">
    <div class="k14 muted">SEND EXACTLY</div>
    <div class="amt14 mono">40.503809 <span class="purple">USDC</span></div>
    <div class="muted s14">Detective, 3 months &middot; $40.50 (10% off)</div>
    <div class="row14"><span class="btn14">Open in wallet</span><span class="wait14"><i></i>Waiting for the payment&hellip;</span></div>
    <div class="ok14 ok">&#10003; Paid. Detective until Mar 2</div>
  </div>
  <div class="panel pl14">
    <div class="p14"><b>1 month</b><span>$15</span></div>
    <div class="p14"><b>3 months</b><span>$40.50 <em class="ok">&minus;10%</em></span></div>
    <div class="p14"><b>12 months</b><span>$144 <em class="ok">&minus;20%</em></span></div>
    <div class="muted cap14">Checked on-chain, plan on in seconds.<br>Top up to extend; it never auto-charges.</div>
  </div>
</div>""", """
.th14 { display: grid; grid-template-columns: 820px 1fr; gap: 44px; margin-top: 34px; align-items: start; }
.ord14 { padding: 34px 38px; } .k14 { font: 700 20px ui-monospace, Menlo, monospace; letter-spacing: 3px; }
.amt14 { font-size: 60px; font-weight: 700; margin: 10px 0 6px; } .s14 { font-size: 24px; }
.row14 { display: flex; gap: 22px; align-items: center; margin-top: 26px; }
.btn14 { background: #9945ff; color: #fff; border-radius: 14px; padding: 16px 26px; font: 800 24px "Satoshi"; }
.wait14 { display: inline-flex; gap: 12px; align-items: center; font-size: 22px; color: #828793; }
.wait14 i { width: 12px; height: 12px; border-radius: 50%; background: #3ccf8e; box-shadow: 0 0 10px #3ccf8e; }
.ok14 { margin-top: 26px; font: 700 26px "Satoshi"; }
.pl14 { padding: 30px 34px; } .p14 { display: flex; justify-content: space-between; font-size: 28px; padding: 14px 0;
  border-bottom: 1px solid rgba(255,255,255,.08); } .p14 em { font-style: normal; font-size: 22px; margin-left: 8px; }
.cap14 { font-size: 20px; margin-top: 20px; line-height: 1.45; }
""")


IMAGES[15] = page(15, "Launch prices. <em>Paid plans from $4.99.</em>", "Detective and Chief at a third of the price, while we're new.", """
<div class="th15">
  <div class="panel c15"><div class="n15">DETECTIVE <span class="lt15">LAUNCH PRICE</span></div>
    <div class="pr15"><s>$15</s>$4.99<small>/month</small></div>
    <div class="muted f15">Daily refreshes &middot; 2 new lookups a day &middot; 5 clusters, sell alerts</div></div>
  <div class="panel c15"><div class="n15">CHIEF <span class="lt15">LAUNCH PRICE</span></div>
    <div class="pr15"><s>$45</s>$14.99<small>/month</small></div>
    <div class="muted f15">10 new lookups a day &middot; front of the queue &middot; 20 clusters</div></div>
</div>
<div class="tg15"><span class="seg15"><b>Monthly</b><span>3 months <em>&minus;10%</em></span><span>12 months <em>&minus;20%</em></span></span>
  <span class="seg15"><span><i class="u15"></i>USDC</span><span><i class="s15"></i>SOL</span></span></div>""", """
.th15 { display: grid; grid-template-columns: 1fr 1fr; gap: 36px; margin-top: 40px; }
.c15 { padding: 34px 40px; } .n15 { font: 700 22px ui-monospace, Menlo, monospace; letter-spacing: 3px; color: #b98bff; display: flex; gap: 16px; align-items: center; }
.lt15 { font: 800 15px "Satoshi"; letter-spacing: 1.5px; color: #06140d; background: #3ccf8e; border-radius: 999px; padding: 4px 12px; }
.pr15 { font: 800 92px "Satoshi"; margin: 16px 0 8px; display: flex; align-items: baseline; gap: 18px; }
.pr15 s { font-size: 40px; color: #555a64; text-decoration-color: rgba(255,122,122,.8); text-decoration-thickness: 3px; }
.pr15 small { font: 500 26px "Satoshi"; color: #b7bbc4; } .f15 { font-size: 22px; line-height: 1.4; }
.tg15 { display: flex; gap: 26px; margin-top: 34px; }
.seg15 { display: inline-flex; gap: 6px; padding: 6px; border-radius: 16px; background: #101216; border: 1px solid rgba(255,255,255,.12); font-size: 24px; }
.seg15 > * { padding: 12px 22px; border-radius: 12px; color: #828793; display: inline-flex; gap: 12px; align-items: center; }
.seg15 b { background: #1c1f27; color: #eeeff1; } .seg15 em { font-style: normal; font-weight: 800; font-size: 19px; color: #4be3a0;
  background: rgba(60,207,142,.14); border: 1px solid rgba(60,207,142,.4); border-radius: 999px; padding: 2px 12px; }
.seg15 i { width: 14px; height: 14px; border-radius: 50%; } .u15 { background: #2775ca; } .s15 { background: linear-gradient(135deg, #9945ff, #14f195); }
""")


# 16: every report is public, with its own share card
dots16 = "".join(f'<i style="left:{x}px;top:{y}px;width:{r}px;height:{r}px" class="{c}"></i>' for x, y, r, c in [
    (300, 60, 16, "s"), (360, 120, 12, "s"), (210, 40, 10, "p"), (120, 90, 14, "s"), (90, 170, 10, "p"), (150, 250, 16, "s"),
    (250, 270, 12, "s"), (340, 230, 10, "p"), (390, 180, 14, "s"), (60, 230, 12, "s"), (200, 300, 10, "p"), (330, 300, 12, "s")])
IMAGES[16] = page(16, "Every report is <em>public</em>.", "Open any scanned wallet's report without signing in. Share the link: it shows its own card.", f"""
<div class="th16">
  <div class="panel lk16"><div class="bar16 mono">undertherug.io/w/AbC1&hellip;xYz9</div>
    <div class="who16"><span class="ava16"></span><div><b>Trader A</b><div class="mono muted">AbC1&hellip;xYz9</div></div></div>
    <div class="h16"><span class="purple">12 wallets</span> strongly linked to Trader A.</div>
    <div class="row16"><span class="btn16">&#9673; Watch Trader A</span><span class="muted">Sign up free to get alerts</span></div></div>
  <div class="panel cd16"><div class="cdl16"><div class="brand16">under<i>the</i>rug</div><b>Trader A</b>
    <div class="big16">12 wallets</div><div class="sm16">strongly linked on-chain</div><div class="muted xs16">+ 5 possible links</div></div>
    <div class="map16">{dots16}<span class="mid16"></span></div></div>
</div>""", """
.th16 { display: grid; grid-template-columns: 640px 1fr; gap: 40px; margin-top: 40px; align-items: start; }
.lk16 { padding: 30px 34px; } .bar16 { background: #101216; border: 1px solid rgba(255,255,255,.12); border-radius: 12px; padding: 12px 18px;
  font-size: 21px; color: #b7bbc4; } .who16 { display: flex; gap: 16px; align-items: center; margin-top: 26px; font-size: 26px; }
.who16 .mono { font-size: 18px; } .ava16 { width: 62px; height: 62px; border-radius: 50%; background: linear-gradient(135deg, #9945ff, #3b1b6e); }
.h16 { font: 800 44px/1.05 "Cabinet Grotesk"; margin-top: 20px; letter-spacing: -1px; }
.row16 { display: flex; gap: 20px; align-items: center; margin-top: 26px; font-size: 20px; }
.btn16 { background: #9945ff; color: #fff; border-radius: 14px; padding: 14px 22px; font: 800 22px "Satoshi"; }
.cd16 { display: grid; grid-template-columns: 330px 1fr; height: 380px; overflow: hidden; background: #07080a; }
.cdl16 { padding: 30px 0 0 34px; font-size: 30px; } .brand16 { font: 800 22px "Cabinet Grotesk"; margin-bottom: 26px; } .brand16 i { font-style: normal; color: #b98bff; }
.big16 { font: 800 60px "Cabinet Grotesk"; color: #b98bff; margin-top: 14px; white-space: nowrap; } .sm16 { font: 800 26px "Cabinet Grotesk"; white-space: nowrap; } .xs16 { font-size: 20px; margin-top: 8px; }
.map16 { position: relative; background: radial-gradient(220px 220px at 50% 50%, rgba(153,69,255,.3), transparent 70%); }
.map16 i { position: absolute; border-radius: 50%; } .map16 i.s { background: #9945ff; box-shadow: 0 0 12px #9945ff; } .map16 i.p { background: #d8b47a; }
.mid16 { position: absolute; left: 216px; top: 156px; width: 60px; height: 60px; border-radius: 50%; background: #161920; border: 3px solid #eeeff1; }
""")


# 17: every KOL, free to browse
cards17 = "".join(f"""<div class="panel k17"><div class="h17"><span class="av17" style="background:{c}"></span><div><b>Trader {n}</b>
  <div class="mono muted">@trader_{n.lower()}</div></div></div><div class="n17"><span class="purple">{s}</span> strong <span class="sand">{p}</span> possible</div></div>"""
                  for n, c, s, p in [("A", "#9945ff", 12, 5), ("B", "#d8b47a", 7, 9), ("C", "#3ccf8e", 21, 4), ("D", "#5b8def", 3, 11),
                                     ("E", "#ff7aa8", 9, 2), ("F", "#b98bff", 15, 6)])
IMAGES[17] = page(17, "Every KOL. <em>Free to browse.</em>", "One page with every trader we've scanned. Open any report, no sign-in needed.", f"""
<div class="pill17"><i></i>KOLs &rarr;</div>
<div class="g17">{cards17}</div>""", """
.pill17 { position: absolute; top: 74px; right: 300px; display: inline-flex; gap: 12px; align-items: center; padding: 10px 22px;
  border-radius: 999px; border: 1px solid rgba(153,69,255,.6); background: linear-gradient(180deg, rgba(153,69,255,.28), rgba(153,69,255,.08));
  box-shadow: 0 0 30px -6px rgba(153,69,255,.8); font: 700 22px "Satoshi"; }
.pill17 i { width: 10px; height: 10px; border-radius: 50%; background: #9945ff; box-shadow: 0 0 10px #9945ff; }
.g17 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 22px; margin-top: 40px; }
.k17 { padding: 24px 26px; } .h17 { display: flex; gap: 16px; align-items: center; font-size: 26px; } .h17 .mono { font-size: 18px; }
.av17 { width: 56px; height: 56px; border-radius: 50%; opacity: .85; } .n17 { margin-top: 16px; font-size: 21px; color: #b7bbc4; }
.n17 span { font: 800 32px "Satoshi"; margin-left: 10px; } .n17 span:first-child { margin-left: 0; }
""")


# 18: the Case File facelift: case-file cards, the investigation board, the stamp
import sys as _sys
_sys.path.insert(0, str(HERE.parents[3] / "design" / "brand" / "tools"))
from board_svg import board_svg  # noqa: E402  (the same board as the X banner and link preview: matches the live map)
BOARD18 = board_svg(660, 500, n=44, subject="TRADER A", case="FILE 01", stamp="ON-CHAIN · 12 WALLETS", uid="b18")
IMAGES[18] = page_cf("New look", "A new look:<br><em>case files.</em>", "Every trader is a case file. Every report is an investigation board: pins, yarn, the transactions behind each link.", f"""
<div class="b18">{BOARD18}</div>
<div class="f18"><span>FILE 01</span><b>Trader A</b><div class="mono">@trader_a</div><div class="n18"><b class="pu18">12</b> strong <b class="sa18">5</b> possible</div></div>
""", """
h1 { font-size: 70px; line-height: .95; } .sub { max-width: 640px; font-size: 26px; }
.b18 { position: absolute; right: 70px; top: 150px; z-index: 1; width: 680px; height: 520px; border-radius: 6px; overflow: hidden;
  background: radial-gradient(ellipse at 50% 45%, #2a2016 0%, #1b140d 70%, #120d09 100%); box-shadow: inset 0 0 0 9px #2b2016, 0 40px 80px -30px #000; }
.b18 svg { position: absolute; left: 10px; top: 10px; }
.t18a { font: 700 15px ui-monospace, Menlo, monospace; fill: #161411; } .t18b { font: 600 14px "Satoshi"; fill: #5f584d; }
.t18c { font: 700 15px "Cabinet Grotesk"; fill: #2a2118; } .t18n { font: 800 20px "Cabinet Grotesk"; fill: #161411; }
.st18 { position: absolute; right: 26px; bottom: 30px; transform: rotate(-11deg); border: 4px solid #c9a6ff; color: #c9a6ff; border-radius: 8px;
  padding: 12px 18px 10px; font: 800 30px "Cabinet Grotesk"; letter-spacing: 1px; text-align: center; opacity: .9; }
.st18 small { display: block; font: 700 14px ui-monospace, Menlo, monospace; letter-spacing: 3px; margin-top: 6px; }
.f18 { position: absolute; left: 88px; top: 520px; width: 380px; background: #ebe5d8; color: #161411; padding: 26px 28px; transform: rotate(-1.2deg);
  box-shadow: 0 30px 50px -24px #000; font-size: 28px; } .f18 b { font: 800 34px "Cabinet Grotesk"; } .f18 .mono { color: #5f584d; font-size: 18px; }
.f18 span { position: absolute; top: -14px; right: 18px; background: #d8b47a; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 2px; padding: 4px 9px; }
.n18 { margin-top: 14px; font-size: 20px; color: #5f584d; } .n18 b { font-size: 34px; margin-right: 4px; } .pu18 { color: #6f27d6; } .sa18 { color: #8a6428; margin-left: 14px; }
""")


# 19: every scanned KOL's report, free and public (Case File look)
files19 = "".join(f"""<div class="paper k19" style="transform:rotate({r}deg)"><span class="t19">FILE {i:02d}</span>
  <div class="h19"><span class="av19" style="background:{c}"></span><div><b>Trader {n}</b><div class="mono h19s">@trader_{n.lower()}</div></div></div>
  <div class="n19"><b class="pu19">{st}</b> strong <b class="sa19">{p}</b> possible</div></div>"""
                  for i, (n, c, st, p, r) in enumerate([("A", "#5a4a7a", 12, 5, -1.2), ("B", "#7a6248", 7, 9, .8), ("C", "#4a6a58", 21, 4, -.4),
                                                        ("D", "#4a5a7a", 3, 11, 1.1), ("E", "#7a4a5a", 9, 2, -.9), ("F", "#6a5a8a", 15, 6, .5)], 1))
IMAGES[19] = page_cf("Free to browse", "Every KOL report.<br><em>Free. Public.</em>",
                     "Every trader we've scanned, open to anyone: the wallets strongly linked to them on-chain and the transactions behind each link. No sign-in.", f"""
<div class="g19">{files19}</div>
<div class="url19 mono">undertherug.io/kols</div>
<div class="stampx st19">Free<small>NO SIGN-IN NEEDED</small></div>""", """
h1 { font-size: 72px; } .sub { max-width: 640px; font-size: 25px; }
.g19 { position: absolute; right: 80px; top: 150px; width: 760px; display: grid; grid-template-columns: repeat(2, 1fr); gap: 30px 28px; }
.k19 { position: relative; padding: 22px 24px 20px; border-radius: 2px; }
.t19 { position: absolute; top: -13px; right: 16px; background: #d8b47a; color: #161411; font: 700 14px ui-monospace, Menlo, monospace; letter-spacing: 2px; padding: 4px 8px; }
.h19 { display: flex; gap: 14px; align-items: center; } .h19 b { font: 800 28px "Cabinet Grotesk"; }
.h19s { font-size: 16px; color: #5f584d; } .av19 { width: 52px; height: 52px; border: 3px solid #fff; border-radius: 3px; box-shadow: 0 3px 8px -3px rgba(0,0,0,.5); }
.n19 { margin-top: 12px; font-size: 18px; color: #5f584d; } .n19 b { font: 800 28px "Cabinet Grotesk"; margin-right: 3px; }
.pu19 { color: #6f27d6; } .sa19 { color: #8a6428; margin-left: 12px; }
.url19 { position: absolute; left: 88px; top: 560px; font-size: 24px; color: #f1ece2; border-bottom: 2px solid #d8b47a; padding-bottom: 6px; }
.st19 { position: absolute; left: 470px; top: 600px; font-size: 44px; }
""")


# 20: fewer false links: a friend who pays you back, a swap pool (Case File look; placeholders only)
IMAGES[20] = page_cf("Fewer false links", "Not every money trail<br><em>is a side wallet.</em>",
                     "Strong now needs trading evidence or money moves only one owner makes. Every link still comes with its transactions.", """
<div class="paper c20 a20"><span class="t20">EXHIBIT A</span><b>A friend</b>
  <div class="r20"><span>20 SOL in</span><span class="mono">tx 4kQ…9aZ</span></div>
  <div class="r20"><span>USDC back, 4 days later</span><span class="mono">tx 7Hn…2pX</span></div>
  <div class="m20">one payment, one repayment, no trading together</div>
  <div class="stampx s20">Not strong<small>A PAYMENT, NOT A SIDE WALLET</small></div></div>
<div class="paper c20 b20"><span class="t20">EXHIBIT B</span><b>A swap pool</b>
  <div class="r20"><span>Liquidity in, liquidity out</span><span class="mono">Pool 9xP…kD2</span></div>
  <div class="m20">a program account: no private key</div>
  <div class="stampx s20 r2">Filtered<small>NOT A WALLET</small></div></div>
<div class="k20"><b>96/96</b> strong links still hold up on our hand-checked traders</div>""", """
h1 { font-size: 66px; line-height: .98; } .sub { max-width: 620px; font-size: 25px; }
.c20 { position: absolute; width: 640px; padding: 30px 34px 96px; border-radius: 2px; font-size: 22px; }
.c20 > b { font: 800 36px "Cabinet Grotesk"; display: block; margin-bottom: 10px; }
.a20 { right: 90px; top: 92px; transform: rotate(-1.1deg); } .b20 { right: 140px; top: 476px; transform: rotate(.9deg); }
.t20 { position: absolute; top: -14px; right: 18px; background: #d8b47a; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 2px; padding: 4px 9px; }
.r20 { display: flex; justify-content: space-between; border-bottom: 1px dashed #b9b1a1; padding: 8px 0; }
.r20 .mono { color: #5f584d; font-size: 18px; } .m20 { margin-top: 12px; color: #5f584d; font-size: 19px; }
.s20 { position: absolute; right: 30px; bottom: 0px; transform: rotate(-9deg); color: #b3261e; background: rgba(235,229,216,.9); font-size: 27px; }
.s20.r2 { color: #6f27d6; transform: rotate(7deg); }
.k20 { position: absolute; left: 88px; top: 600px; width: 520px; font-size: 24px; color: #d9d2c4; }
.k20 b { display: block; font: 800 96px/1 "Cabinet Grotesk"; color: #c9a6ff; margin-bottom: 8px; }
""")



# 21: a minimum market cap per cluster (Case File look; placeholders only)
IMAGES[21] = page_cf("Quieter alerts", "Set a floor.<br><em>Skip the tiny ones.</em>",
                     "Each cluster now has a minimum market cap. Type any amount. Judged on the market cap at the wallets' own trades.", """
<div class="paper set21"><span class="t21">CLUSTER: WHALES</span>
  <div class="o21"><span>Minimum trade</span><b>0.5 SOL</b></div>
  <div class="o21"><span>Minimum market cap</span><b class="in21">$ 250k</b></div></div>
<div class="paper d21 q21"><b>$TOKEN A</b><div class="m21">3 wallets traded at ~$18k mcap</div>
  <div class="stampx s21">Quiet<small>BELOW $250K</small></div></div>
<div class="paper d21 p21"><b>$TOKEN B</b><div class="m21">3 wallets traded at ~$740k mcap</div>
  <div class="stampx s21 g21">Alert sent<small>ABOVE $250K</small></div></div>""", """
h1 { font-size: 70px; line-height: .98; } .sub { max-width: 600px; font-size: 25px; }
.set21 { position: absolute; left: 88px; top: 560px; width: 520px; padding: 30px 32px 22px; border-radius: 2px; transform: rotate(-.8deg); font-size: 22px; }
.t21, .d21::before { position: absolute; top: -14px; right: 18px; background: #d8b47a; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 2px; padding: 4px 9px; }
.o21 { display: flex; justify-content: space-between; align-items: center; border-bottom: 1px dashed #b9b1a1; padding: 10px 0; color: #5f584d; }
.o21 b { font: 800 26px "Cabinet Grotesk"; color: #161411; } .in21 { border: 2px solid #6f27d6; border-radius: 8px; padding: 2px 14px; }
.d21 { position: absolute; right: 100px; width: 620px; padding: 30px 34px 90px; border-radius: 2px; font-size: 22px; }
.d21::before { content: "DISPATCH"; } .d21 > b { font: 800 40px "Cabinet Grotesk"; display: block; }
.q21 { top: 110px; transform: rotate(1deg); opacity: .82; } .p21 { top: 450px; transform: rotate(-1deg); }
.m21 { color: #5f584d; margin-top: 8px; }
.s21 { position: absolute; right: 30px; bottom: 6px; transform: rotate(-8deg); color: #8a6428; background: rgba(235,229,216,.9); font-size: 30px; }
.s21.g21 { color: #6f27d6; transform: rotate(6deg); }
""")

# 22: smarter lookups: token accounts point to their owner wallet; exchange deposit addresses stay out (placeholders only)
IMAGES[22] = page_cf("Smarter lookups", "Fewer dead ends.<br><em>Cleaner results.</em>",
                     "A token account points you to the wallet behind it. An exchange deposit address stays out of the ranking.", """
<div class="paper c22 a22"><span class="t22">EXHIBIT A</span><b>A token account</b>
  <div class="m22">holds $TOKEN for the wallet <span class="mono">AbC1…xYz9</span></div>
  <div class="btn22">Look up AbC1…xYz9</div>
  <div class="stampx s22">Not a wallet<small>LOOK UP THE OWNER INSTEAD</small></div></div>
<div class="paper c22 b22"><span class="t22">EXHIBIT B</span><b>An exchange deposit address</b>
  <div class="r22"><span>Swept to hot wallet 1</span><span>22%</span></div>
  <div class="r22"><span>Swept to hot wallet 2</span><span>20%</span></div>
  <div class="r22"><span>…and 9 more hot wallets</span><span>58%</span></div>
  <div class="stampx s22 g22">Cash-out<small>NOT A SIDE WALLET</small></div></div>""", """
h1 { font-size: 70px; line-height: .98; } .sub { max-width: 600px; font-size: 25px; }
.c22 { position: absolute; right: 90px; width: 660px; padding: 30px 34px 96px; border-radius: 2px; font-size: 22px; }
.c22 > b { font: 800 36px "Cabinet Grotesk"; display: block; margin-bottom: 10px; }
.a22 { top: 92px; transform: rotate(-1deg); } .b22 { top: 456px; transform: rotate(.8deg); }
.t22 { position: absolute; top: -14px; right: 18px; background: #d8b47a; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 2px; padding: 4px 9px; }
.m22 { color: #5f584d; } .m22 .mono { color: #161411; }
.btn22 { display: inline-block; margin-top: 16px; background: #6f27d6; color: #fff; border-radius: 10px; padding: 8px 18px; font: 700 20px "Satoshi"; }
.r22 { display: flex; justify-content: space-between; border-bottom: 1px dashed #b9b1a1; padding: 8px 0; color: #5f584d; }
.s22 { position: absolute; right: 30px; bottom: 4px; transform: rotate(-8deg); color: #b3261e; background: rgba(235,229,216,.9); font-size: 28px; }
.s22.g22 { color: #6f27d6; transform: rotate(6deg); }
""")


# 23: old transfers found in the other wallet's history (placeholders only)
IMAGES[23] = page_cf("Older links", "Out of view.<br><em>Not out of reach.</em>",
                     "A busy trader's oldest transfers fall out of view. The wallet on the other side still has them.", """
<div class="paper c23 a23"><span class="t23">TRADER'S HISTORY</span><b>Busy trader</b>
  <div class="r23"><span>Today … 3 months ago</span><span>thousands of trades</span></div>
  <div class="r23 f23"><span>Older than that</span><span>out of view</span></div>
  <div class="stampx s23">Cut off<small>TOO MANY MOVES</small></div></div>
<div class="paper c23 b23"><span class="t23">EXHIBIT A</span><b>Wallet <span class="mono">AbC1…xYz9</span></b>
  <div class="r23"><span>Its first transaction, long ago</span><span></span></div>
  <div class="r23"><span>Received 40 SOL from the trader</span><span>tx 5kQ…</span></div>
  <div class="stampx s23 g23">Found again<small>FUNDED FRESH BY THE TRADER</small></div></div>""", """
h1 { font-size: 70px; line-height: .98; } .sub { max-width: 600px; font-size: 25px; }
.c23 { position: absolute; right: 90px; width: 660px; padding: 30px 34px 96px; border-radius: 2px; font-size: 22px; }
.c23 > b { font: 800 36px "Cabinet Grotesk"; display: block; margin-bottom: 10px; }
.a23 { top: 92px; transform: rotate(-1deg); opacity: .85; } .b23 { top: 456px; transform: rotate(.8deg); }
.t23 { position: absolute; top: -14px; right: 18px; background: #d8b47a; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 2px; padding: 4px 9px; }
.c23 .mono { color: #161411; }
.r23 { display: flex; justify-content: space-between; border-bottom: 1px dashed #b9b1a1; padding: 8px 0; color: #5f584d; }
.f23 { opacity: .45; text-decoration: line-through; }
.s23 { position: absolute; right: 30px; bottom: 4px; transform: rotate(-8deg); color: #b3261e; background: rgba(235,229,216,.9); font-size: 28px; }
.s23.g23 { color: #6f27d6; transform: rotate(6deg); }
""")


# 24: the AI second opinion on possible links: one AI review memo (placeholders only)
IMAGES[24] = page_cf("AI second opinion", "Possible link?<br><em>AI takes a look.</em>",
                     "Every possible link gets an AI review of its evidence. It can move a wallet one step up or down, never add one, and must cite the transactions it relied on.", """
<div class="paper slip24"><span class="t24">EXHIBIT</span><b>Wallet <span class="mono">AbC1…xYz9</span></b>
  <div class="m24">Script score 59 · Possible link</div></div>
<div class="paper memo24"><span class="t24">AI REVIEW</span>
  <div class="h24">Second opinion</div>
  <div class="q24">Read: the evidence packet only</div>
  <ol class="r24">
    <li>Funded fresh by the trader, 7 SOL</li>
    <li>Sent 14 SOL back two days later</li>
    <li>Money went both ways, not a one-off payment</li>
  </ol>
  <div class="c24"><span>Cites</span><span class="mono">tx 5kQ…</span><span class="mono">tx 2CW…</span></div>
  <div class="d24">Doubt: no trading in sync seen</div>
  <div class="v24"><span>Score</span><b>59 <i>+6</i> = 65</b></div>
  <div class="stampx s24">AI: up<small>POSSIBLE TO STRONG</small></div></div>
<div class="rule24"><b>The rules it works under</b>
  <div>One step up or down, at most</div><div>Never adds a wallet</div><div>No cited transaction, no change</div></div>""", """
h1 { font-size: 70px; line-height: .98; } .sub { max-width: 620px; font-size: 24px; }
.t24 { position: absolute; top: -14px; right: 18px; background: #d8b47a; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 2px; padding: 4px 9px; }
.mono { font-family: ui-monospace, Menlo, monospace; }
.slip24 { position: absolute; left: 88px; top: 540px; width: 520px; padding: 26px 30px 22px; border-radius: 2px; font-size: 21px; transform: rotate(-1.2deg); opacity: .92; }
.slip24 > b { font: 800 30px "Cabinet Grotesk"; display: block; } .m24 { color: #5f584d; margin-top: 6px; }
.slip24::after { content: "sent for review →"; position: absolute; right: -2px; bottom: -40px; color: #d8b47a; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 1.5px; text-transform: uppercase; }
.memo24 { position: absolute; right: 90px; top: 70px; width: 720px; padding: 34px 40px 40px; border-radius: 2px; font-size: 22px; transform: rotate(.7deg); }
.h24 { font: 800 44px "Cabinet Grotesk"; color: #161411; } .q24 { color: #8a6428; font: 700 15px ui-monospace, Menlo, monospace; letter-spacing: 1.5px; text-transform: uppercase; margin: 6px 0 14px; }
.r24 { margin: 0 0 14px 24px; padding: 0; color: #161411; } .r24 li { padding: 7px 0; border-bottom: 1px dashed #b9b1a1; }
.c24 { display: flex; gap: 16px; align-items: center; color: #5f584d; font-size: 20px; } .c24 .mono { color: #6f27d6; border-bottom: 2px solid #6f27d6; }
.d24 { color: #5f584d; font-style: italic; margin-top: 12px; font-size: 20px; }
.v24 { display: flex; justify-content: space-between; align-items: baseline; margin-top: 18px; padding-top: 12px; border-top: 2px solid #161411; width: 330px; }
.v24 span { color: #5f584d; } .v24 b { font: 800 34px "Cabinet Grotesk"; } .v24 i { font-style: normal; color: #6f27d6; }
.s24 { position: absolute; right: 34px; bottom: 26px; transform: rotate(-8deg); color: #6f27d6; background: rgba(235,229,216,.9); font-size: 34px; }
.rule24 { position: absolute; right: 90px; top: 580px; width: 720px; display: grid; grid-template-columns: 150px 1fr 1fr 1fr; gap: 22px; align-items: stretch; color: #d9d2c4; font-size: 18px; }
.rule24 b { color: #d8b47a; font: 700 14px ui-monospace, Menlo, monospace; letter-spacing: 1.5px; text-transform: uppercase; flex: none; width: 150px; }
.rule24 div { border-left: 2px solid #6f27d6; padding: 4px 0 4px 10px; } .rule24 b { align-self: center; }
""")

def main(only=None):
    """Draws every image, or only the numbers given (python3 make.py 9)."""
    for n, html in IMAGES.items():
        if only and n not in only:
            continue
        src = HERE / f"build-log-{n}.html"
        src.write_text(html)
        png = OUT / f"build-log-{n}.png"
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                        "--window-size=1600,900", "--virtual-time-budget=3000", f"--screenshot={png}", src.as_uri()],
                       check=True, capture_output=True)
        print(png)


if __name__ == "__main__":
    import sys
    main({int(a) for a in sys.argv[1:]} or None)
