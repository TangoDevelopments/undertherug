/* UnderTheRug pages. Each page embeds its data as JSON (<script id="data">) and names itself in <body data-page>.
   Everything taken from data is set with textContent / attributes, never parsed as HTML. */
"use strict";
(function () {
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
const D = JSON.parse((document.getElementById("data") || {}).textContent || "{}");
const $ = (id) => document.getElementById(id);
const B58 = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;
const SOLSCAN = "https://solscan.io/";
const shortA = (a) => (a && a.length > 12 ? a.slice(0, 4) + "…" + a.slice(-4) : a || "");
const fmtSol = (n) => (n >= 100 ? Math.round(n).toLocaleString() : (+n).toFixed(1));
const usd = (n) => "$" + Math.round(n).toLocaleString();
const NS = "http://www.w3.org/2000/svg";
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") e.className = v; else if (k === "text") e.textContent = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids) if (c != null && c !== false) e.append(c instanceof Node ? c : String(c));
  return e;
}
function mk(tag, attrs, parent) { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.append(e); return e; }
const acctUrl = (a) => SOLSCAN + "account/" + encodeURIComponent(a);
const txUrl = (s) => SOLSCAN + "tx/" + encodeURIComponent(s);
const ext = {target: "_blank", rel: "noopener noreferrer"};
const ago = (d) => (d == null ? null : d < 1 ? "today" : d < 2 ? "yesterday" : Math.round(d) + " days ago");
function clock(s) { s = Math.max(0, Math.round(s)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); }

// ---------- static SVG (our own markup, no data) ----------
const GLYPHS = `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs><style>
.gl{stroke:var(--gl-line,rgba(255,255,255,.16));stroke-width:1.5;fill:none}.gn{fill:var(--gl-node,#161920);stroke:var(--gl-ring,rgba(255,255,255,.3));stroke-width:1.5}.gt{fill:var(--gl-text,#eeeff1)}
.gd{fill:#9945ff;filter:drop-shadow(0 0 4px rgba(153,69,255,.9))}
@keyframes mv1{0%{transform:translateX(0);opacity:0}10%,90%{opacity:1}100%{transform:translateX(72px);opacity:0}}
@keyframes pp{0%,100%{transform:translateX(0)}50%{transform:translateX(72px)}}
@keyframes fanA{0%{transform:translate(0,0);opacity:0}15%{opacity:1}100%{transform:translate(70px,-20px);opacity:.9}}
@keyframes fanB{0%{transform:translate(0,0);opacity:0}15%{opacity:1}100%{transform:translate(70px,0);opacity:.9}}
@keyframes fanC{0%{transform:translate(0,0);opacity:0}15%{opacity:1}100%{transform:translate(70px,20px);opacity:.9}}
@keyframes tick{0%,100%{opacity:.18}8%,20%{opacity:1}}</style>
<symbol id="g-funding" viewBox="0 0 120 64"><path class="gl" d="M24 32h72"/><circle class="gn" cx="24" cy="32" r="9"/><circle class="gt" cx="24" cy="32" r="4"/><circle class="gn" cx="96" cy="32" r="7"/><circle class="gd" cx="24" cy="32" r="3.5" style="animation:mv1 2.2s ease-in-out infinite"/></symbol>
<symbol id="g-direct_transfer" viewBox="0 0 120 64"><path class="gl" d="M24 32h72"/><circle class="gn" cx="24" cy="32" r="9"/><circle class="gt" cx="24" cy="32" r="4"/><circle class="gn" cx="96" cy="32" r="7"/><circle class="gd" cx="24" cy="32" r="3.5" style="animation:pp 2.4s ease-in-out infinite"/></symbol>
<symbol id="g-distribution" viewBox="0 0 120 64"><path class="gl" d="M24 32L94 12M24 32h70M24 32l70 20"/><circle class="gn" cx="24" cy="32" r="9"/><circle class="gt" cx="24" cy="32" r="4"/><circle class="gn" cx="96" cy="12" r="6"/><circle class="gn" cx="96" cy="32" r="6"/><circle class="gn" cx="96" cy="52" r="6"/><circle class="gd" cx="24" cy="32" r="3" style="animation:fanA 2s ease-out infinite"/><circle class="gd" cx="24" cy="32" r="3" style="animation:fanB 2s ease-out infinite"/><circle class="gd" cx="24" cy="32" r="3" style="animation:fanC 2s ease-out infinite"/></symbol>
<symbol id="g-shared_sweep" viewBox="0 0 120 64"><path class="gl" d="M26 12l70 20M26 32h70M26 52l70-20"/><circle class="gn" cx="24" cy="12" r="6"/><circle class="gn" cx="24" cy="32" r="6"/><circle class="gt" cx="24" cy="32" r="3"/><circle class="gn" cx="24" cy="52" r="6"/><circle class="gn" cx="96" cy="32" r="9"/><circle class="gd" cx="24" cy="12" r="3" style="animation:fanC 2.2s ease-in infinite"/><circle class="gd" cx="24" cy="32" r="3" style="animation:mv1 2.2s ease-in infinite"/><circle class="gd" cx="24" cy="52" r="3" style="animation:fanA 2.2s ease-in infinite"/></symbol>
<symbol id="g-co_trading" viewBox="0 0 120 64"><path class="gl" d="M10 20h100M10 44h100"/><g fill="#eeeff1"><rect x="20" y="14" width="3" height="12" rx="1.5" style="animation:tick 3s infinite"/><rect x="48" y="14" width="3" height="12" rx="1.5" style="animation:tick 3s .75s infinite"/><rect x="66" y="14" width="3" height="12" rx="1.5" style="animation:tick 3s 1.5s infinite"/><rect x="96" y="14" width="3" height="12" rx="1.5" style="animation:tick 3s 2.25s infinite"/></g><g fill="#9945ff"><rect x="21" y="38" width="3" height="12" rx="1.5" style="animation:tick 3s infinite"/><rect x="49" y="38" width="3" height="12" rx="1.5" style="animation:tick 3s .75s infinite"/><rect x="67" y="38" width="3" height="12" rx="1.5" style="animation:tick 3s 1.5s infinite"/><rect x="97" y="38" width="3" height="12" rx="1.5" style="animation:tick 3s 2.25s infinite"/></g></symbol>
<symbol id="g-ai" viewBox="0 0 120 64"><path class="gl" d="M24 32h72"/><circle class="gn" cx="24" cy="32" r="7"/><circle class="gn" cx="96" cy="32" r="7"/><circle class="gn" cx="60" cy="28" r="13" style="fill:none"/><path class="gl" d="M69 37l11 11"/></symbol>
</defs></svg>`;
function glyph(key) { const s = mk("svg", {viewBox: "0 0 120 64", "aria-hidden": "true"}); mk("use", {href: "#g-" + key}, s); return s; }
const CHEV = '<svg class="chev" width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M6 3.5L10.5 8 6 12.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>';

// ---------- the wallet map, drawn as an investigation board ----------
// Distance = link strength, size of a wallet's paper tag = SOL traded in 30 days (as before). The looked-up wallet is
// a taped polaroid in the middle; each linked wallet is pinned on and tied to it with yarn (purple strong, dashed sand
// possible). The few that matter most get more than a pin: other known traders their own polaroid, the strongest an
// index card ("exhibit"), the one standout signal of each kind a sticky note. Emptied wallets are crossed out.
// Pins are tacks: laid out once with no overlaps (`layout`), then they stay put (a dragged one stays where it's put).
// Motion (none with prefers-reduced-motion): pins drop in, sparks run along the yarn, a torch follows the pointer,
// the red pen circles the subject.
const SOL_USD = 150;
const NOTE_MIN = 8;      // a wallet this big (SOL) is a square paper note; smaller ones are just a round pushpin (owner:
                        // no white circles on any map, but the small ones stay pins)
const SCRIBBLE_MIN = 10; // notes this big or bigger carry a few pencil scribbles
// pencil scribbles on a note, in a 20x20 box centred on the pin (scaled to the note): short wavy lines like handwriting
const SCRIBBLES = [
  ["M-6 -1q1 -1.4 2 0t2 0t2 0t2 0t2 0", "M-6 3q1 -1.2 2 0t2 0t2 0t1.5 0", "M-6 7q1 -1.2 2 0t2 0"],
  ["M-6 -2q1.2 -1.3 2.4 0t2.4 0t2.4 0t2.4 0", "M-6 2q1 -1 2 0t2 0t2 0", "M-6 6q1 -1.2 2 0t2 0t2 0t2 0t1 0"],
  ["M-6 -1q1 -1.2 2 0t2 0t2 0", "M-6 3q1.1 -1.3 2.2 0t2.2 0t2.2 0t2.2 0", "M-6 7l6 -.5"]];
const COL = {s: ["#a46bff", "#c9a6ff"], p: ["#d8b47a", "#d8b47a"], w: ["#7d7468", "#9a9184"]};
const BOARD = {paper: "#ebe5d8", photo: "#f1ece2", ink: "#1a1715", pen: "#c8453a"};
const CARD_WHY = {"funded": "Funded by the subject", "back & forth": "SOL back and forth", "batch": "Batch sends, same minute",
  "same destination": "Same destination", "in sync": "Trades in sync"};
const STICKY = {"in sync": ["#e7cf96", "Trades the same", "tokens within", "seconds of them"],
  "batch": ["#c9a6ff", "Gets a slice of", "the same bag in", "the same minute"],
  "same destination": ["#f0b9a6", "Empties into the", "same place as", "the subject"],
  "back & forth": ["#b9d9c2", "SOL goes back", "and forth, again", "and again"]};
// a name on a polaroid: shrink it to fit the given width (down to `min` px), then cut it with "…" if it still doesn't.
// Measured once now and again when the web fonts have loaded (the display font is wider than the fallback).
function fitText(t, maxW, size, min) {
  const full = t.textContent;
  const fit = () => {
    if (!t.isConnected) return;
    t.textContent = full; t.style.fontSize = size + "px";
    let w = t.getComputedTextLength(); if (!w) return;
    if (w > maxW) { const s = Math.max(min, size * maxW / w); t.style.fontSize = s.toFixed(2) + "px"; w = t.getComputedTextLength(); }
    for (let n = full.length - 1; w > maxW && n > 1; n--) { t.textContent = full.slice(0, n).trimEnd() + "…"; w = t.getComputedTextLength(); }
    if (t.textContent !== full) { let tt = t.querySelector("title"); if (!tt) { tt = document.createElementNS(NS, "title"); } tt.textContent = full; t.append(tt); }
  };
  fit();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(fit);
  return t;
}
class WalletMap {
  constructor(svg, data, o = {}) {
    this.svg = svg; svg.classList.add("mapsvg", "boardsvg");
    this.o = Object.assign({labels: 8, intro: true, delay: 350, stagger: 140, rMin: 92, rMax: 235, lo: 40, onSelect: null,
      tips: true, name: "", addr: "", cards: 4, stickies: 3, kols: 4, sy: .82}, o);
    this.wrap = svg.parentElement; this.wrap.classList.add("board"); this.t0 = performance.now(); this.nodes = []; this.byA = new Map(); this.count = 0;
    this.tip = el("div", {class: "map-tip", hidden: true}); this.wrap.append(this.tip);
    this.mouse = null; this.drag = null; this.hover = null; this.pinned = null; this.alive = true;
    this.sparks = []; this.nextSpark = 2400; this.torch = {x: 0, y: 0};
    this.base(); this.bind();
    [...data].sort((a, b) => b.score - a.score).forEach((d) => this.upsert(d, {intro: true}));
    requestAnimationFrame((t) => this.tick(t));
  }
  base() {
    const svg = this.svg; svg.textContent = ""; const id = svg.id || ("m" + Math.random().toString(36).slice(2));
    const vb = svg.viewBox.baseVal; this.vb = vb; this.k = Math.max(1, vb.width / 460);  // paper items scale with the board
    const defs = mk("defs", {}, svg);
    const pin = (k, c1, c2) => { const g = mk("radialGradient", {id: `${id}-pin-${k}`, cx: "35%", cy: "30%", r: "70%"}, defs);
      mk("stop", {offset: "0%", "stop-color": c1}, g); mk("stop", {offset: "100%", "stop-color": c2}, g); };
    pin("s", "#dcc2ff", "#5a1fb0"); pin("p", "#ffe9bf", "#9a7034"); pin("w", "#d8d2c6", "#5d574e");
    const sh = mk("filter", {id: id + "-drop", x: "-40%", y: "-40%", width: "180%", height: "180%"}, defs);
    mk("feDropShadow", {dx: 1.2, dy: 2.4, stdDeviation: 1.6, "flood-color": "#000", "flood-opacity": .55}, sh);
    const gl = mk("filter", {id: id + "-glow", x: "-200%", y: "-200%", width: "500%", height: "500%"}, defs);
    mk("feGaussianBlur", {stdDeviation: 1.8, result: "b"}, gl); const gm = mk("feMerge", {}, gl); mk("feMergeNode", {in: "b"}, gm); mk("feMergeNode", {in: "SourceGraphic"}, gm);
    // pencil rings where strong and possible links sit
    const rings = mk("g", {class: "pencil"}, svg);
    [[this.o.rMin + (this.o.rMax - this.o.rMin) * .35, "strong"], [this.o.rMax + 8, "possible"]].forEach(([r, t]) => {
      mk("ellipse", {rx: r, ry: r * this.o.sy, fill: "none", stroke: "rgba(241,236,226,.12)", "stroke-dasharray": "1 5", "stroke-width": 1.1}, rings);
      // no "strong" / "possible" words on the rings: alone on an empty board they read as a glitch; the legend says it
    });
    this.edges = mk("g", {}, svg); this.fx = mk("g", {}, svg); this.layer = mk("g", {}, svg); this.upper = mk("g", {}, svg);
    this.centerG = mk("g", {}, svg); this.sparkG = mk("g", {}, svg);
    if (!reduce) this.wrap.classList.add("torch-on");  // the torch is drawn on the board's frame (CSS), never past it
    this.defs = defs; this.id = id; this.drawCenter();
  }
  setCenter(name, avatar) {  // the looked-up wallet's name / picture arrived (CabalSpy match during a scan)
    if (name) this.o.name = name; if (avatar) this.o.avatar = avatar;
    if (this.center) this.center.remove();
    this.drawCenter();
  }
  drawCenter() {
    const defs = this.defs, id = this.id;
    const who = this.o.addr ? `${this.o.name} (${this.o.addr})` : this.o.name;
    const c = mk("g", {class: "mnode center", role: "img", "aria-label": "Looked-up wallet: " + who}, this.centerG); this.center = c;
    const p = mk("g", {class: "polaroid", filter: `url(#${id}-drop)`, transform: `rotate(-3) scale(${this.k})`}, c); this.photo = p;
    mk("rect", {x: -32, y: -38, width: 64, height: 80, fill: BOARD.photo, rx: 1}, p);
    if (!defs.querySelector(`#${id}-pc`)) { const cp = mk("clipPath", {id: id + "-pc"}, defs); mk("rect", {x: -27, y: -33, width: 54, height: 54}, cp); }
    const shot = mk("g", {"clip-path": `url(#${id}-pc)`}, p);
    mk("rect", {x: -27, y: -33, width: 54, height: 54, fill: "#2a2520"}, shot);
    if (this.o.anon && this.o.photo === "/showcase-avatar") {  // landing teaser: real photo, lightly blurred
      if (!defs.querySelector(`#${id}-pb`)) { const f = mk("filter", {id: id + "-pb"}, defs); mk("feGaussianBlur", {stdDeviation: 2.6}, f); }
      mk("image", {href: this.o.photo, x: -30, y: -36, width: 60, height: 60, filter: `url(#${id}-pb)`, preserveAspectRatio: "xMidYMid slice"}, shot);
    } else if (this.o.anon) {  // blurred stand-in silhouette
      if (!defs.querySelector(`#${id}-anb`)) { const f = mk("filter", {id: id + "-anb"}, defs); mk("feGaussianBlur", {stdDeviation: 3}, f); }
      const fig = mk("g", {filter: `url(#${id}-anb)`, fill: "#8d8476"}, shot);
      mk("circle", {cy: -12, r: 10}, fig); mk("ellipse", {cy: 16, rx: 19, ry: 13}, fig);
    } else if (this.o.avatar && /^\/avatars\//.test(this.o.avatar)) {
      mk("image", {href: this.o.avatar, x: -27, y: -33, width: 54, height: 54, preserveAspectRatio: "xMidYMid slice"}, shot);
    } else {  // no picture of its own: the default horned profile picture
      mk("rect", {x: -27, y: -33, width: 54, height: 54, fill: "#d9d1c0"}, shot);
      const fig = mk("g", {transform: "translate(-27 -31) scale(1.35)", fill: "#3a342c"}, shot);
      fig.insertAdjacentHTML("afterbegin", DEVIL_FIG);  // our own constant markup, never data
    }
    // the caption: a trader's name with their short address under it; an unnamed wallet shows its short address as the
    // caption with "SUBJECT" under it. Both lines fit the photo's width (shrink, then "…").
    const nm = (this.o.name || "").toUpperCase();
    const big = nm || this.o.addr || "", small = nm ? (this.o.addr || "") : "SUBJECT";
    if (big) { const t = mk("text", {y: 32, "text-anchor": "middle", class: "mname" + (nm ? "" : " maddr")}, p); t.textContent = big; fitText(t, 56, nm ? 10 : 8.5, 6); }
    const t2 = mk("text", {y: 39.5, "text-anchor": "middle", class: "mlabel dim"}, p); t2.textContent = small; fitText(t2, 56, 5.6, 4.5);
    mk("rect", {x: -14, y: -45, width: 28, height: 11, fill: "#d8b47a", opacity: .55, transform: "rotate(6)"}, p);
    mk("circle", {cy: -34, r: 4.2, fill: `url(#${id}-pin-s)`}, p);
    // red pen round the subject, drawn once the yarn is out
    this.pen = mk("ellipse", {rx: 50 * this.k, ry: 56 * this.k, fill: "none", stroke: BOARD.pen, "stroke-width": 1.8, opacity: .75, transform: "rotate(-8)", "stroke-linecap": "round", class: "redpen"}, c);
    this.penL = 2 * Math.PI * 53 * this.k; this.pen.setAttribute("stroke-dasharray", this.penL);
    this.pen.setAttribute("stroke-dashoffset", reduce || !this.o.intro ? 0 : this.penL);
  }
  place(n) {
    const d = n.d, o = this.o;
    const dist = d.score >= o.lo ? o.rMin + (100 - d.score) / (100 - o.lo) * (o.rMax - o.rMin) + (n.i % 3) * 14 : o.rMax + 22 + (n.i % 2) * 12;
    n.ax = Math.cos(n.ang) * dist; n.ay = Math.sin(n.ang) * dist * this.o.sy;
    n.dead = d.label === "empty" || d.label === "pass-through";
    const known = d.vol != null || d.bal != null;
    const sol = d.vol > 0 ? d.vol : (d.bal || 0) / SOL_USD;
    n.rt = d.band === "w" ? 4.5 : n.dead ? 5.5 : !known ? 7 : Math.max(6, Math.min(20, 5 + 2.2 * Math.sqrt(sol)));
  }
  // which wallets get more than a pin: known traders (polaroid), one sticky note per standout signal, the strongest
  // few as index cards. Re-decided as a live lookup finds more; a node whose kind changes is redrawn.
  label() {
    const o = this.o, live = this.nodes.filter((n) => n.d.band !== "w" && !n.dead).sort((a, b) => b.d.score - a.d.score || b.rt - a.rt);
    const kind = new Map(); let k = 0, s = 0, c = 0; const seen = new Set();
    for (const n of live) if (k < o.kols && n.d.kol && n.d.kav && /^\/avatars\//.test(n.d.kav)) { kind.set(n, "kol"); k++; }
    for (const n of live) if (!kind.has(n) && s < o.stickies && STICKY[n.d.why] && !seen.has(n.d.why)) { kind.set(n, "sticky"); seen.add(n.d.why); s++; }
    for (const n of live) if (!kind.has(n) && c < o.cards && n.d.band === "s") { kind.set(n, "card"); c++; }
    let ex = 0;
    for (const n of [...this.nodes].sort((a, b) => b.d.score - a.d.score)) {
      const want = kind.get(n) || "tag";
      if (want === "card") n.ex = ++ex;
      if (want !== n.kind || (want === "card" && n.exShown !== n.ex)) this.dress(n, want);
    }
  }
  dress(n, kind) {
    const id = this.id, d = n.d, b = d.band, body = n.body; body.textContent = ""; n.kind = kind;
    const txt = (p, a, s) => { const t = mk("text", a, p); t.textContent = s; return t; };
    const pinAt = (y, r) => mk("circle", {cy: y, r, fill: `url(#${id}-pin-${b})`, class: "pin"}, body);
    (kind === "tag" ? this.layer : this.upper).append(n.g);
    n.disc = n.ring = null;
    if (kind === "tag") body.removeAttribute("transform"); else body.setAttribute("transform", `scale(${this.k})`);
    if (kind === "kol") {  // another known trader: their own small polaroid
      const p = mk("g", {transform: "translate(-20 -4)", filter: `url(#${id}-drop)`}, body);
      mk("rect", {width: 40, height: 50, fill: BOARD.photo, rx: 1}, p);
      mk("image", {href: d.kav, x: 4, y: 4, width: 32, height: 32, preserveAspectRatio: "xMidYMid slice"}, p);
      fitText(txt(p, {x: 20, y: 45, class: "mcard-k", "text-anchor": "middle"}, d.kol), 35, 7.4, 5);
      mk("rect", {x: 12, y: -3, width: 16, height: 6, fill: "#d8b47a", opacity: .55, transform: "rotate(-5 20 0)"}, p);
      pinAt(-1, 3.4); n.cr = 24 * this.k; Object.assign(n, {ox: 0, oy: 21 * this.k, hw: 21 * this.k, hh: 27 * this.k});
    } else if (kind === "sticky") {  // the standout fact, on a sticky note
      const [fill, ...lines] = STICKY[d.why];
      const p = mk("g", {transform: "translate(-28 -5)", filter: `url(#${id}-drop)`}, body);
      mk("path", {d: "M0 0H56V44L50 50H0Z", fill}, p); mk("path", {d: "M56 44H50V50Z", fill: "rgba(0,0,0,.18)"}, p);
      if (!this.o.anon && !this.o.hideAddr) txt(p, {x: 5, y: 8, class: "mcard-s2"}, shortA(d.a));
      lines.forEach((l, i) => txt(p, {x: 5, y: 19 + i * 9.5, class: "mcard-s"}, l));
      pinAt(-1, 3.4); n.cr = 26 * this.k; Object.assign(n, {ox: 0, oy: 20 * this.k, hw: 29 * this.k, hh: 26 * this.k});
    } else if (kind === "card") {  // a typed index card: exhibit number, address, the main reason
      const p = mk("g", {transform: "translate(-40 -3)", filter: `url(#${id}-drop)`}, body);
      mk("rect", {width: 80, height: 31, fill: BOARD.paper, rx: 1}, p);
      mk("line", {x1: 4, x2: 76, y1: 14.5, y2: 14.5, stroke: "#c9a8a0", "stroke-width": .5}, p);
      txt(p, {x: 5, y: 11.5, class: "mcard-a"}, this.o.anon || this.o.hideAddr ? "Linked wallet" : shortA(d.a));
      txt(p, {x: 75, y: 11.5, class: "mcard-e", "text-anchor": "end"}, "E" + n.ex);
      txt(p, {x: 5, y: 24, class: "mcard-w"}, CARD_WHY[d.why] || "Several signals agree");
      n.exShown = n.ex; pinAt(-1, 3.4); n.cr = 30 * this.k; Object.assign(n, {ox: 0, oy: 12.5 * this.k, hw: 41 * this.k, hh: 16.5 * this.k});
    } else {  // sized by SOL: a square paper note with a pin (pencil scribbles on the bigger ones), or for the small
      // ones just a round pushpin; emptied wallets crossed out in red pen
      n.note = n.rt >= NOTE_MIN; n.scrib = null;
      if (n.note) {
        n.shadow = mk("rect", {fill: "rgba(0,0,0,.4)"}, body);
        n.disc = mk("rect", {fill: BOARD.paper}, body);
        n.ring = mk("rect", {fill: "none", "stroke-width": 1.1}, body);
      } else {  // the pushpin itself is the node: a coloured head with a highlight and a short shadow
        n.shadow = mk("circle", {cx: 1, cy: 2, fill: "rgba(0,0,0,.45)"}, body);
        n.disc = mk("circle", {fill: `url(#${id}-pin-${b})`}, body);
        n.ring = null;
      }
      if (n.note && n.rt >= SCRIBBLE_MIN) {  // a few pencil lines, as if something was jotted on it (scaled with the note)
        n.scrib = mk("g", {fill: "none", stroke: "#8f877a", "stroke-width": .8, "stroke-linecap": "round", opacity: .8}, body);
        SCRIBBLES[n.i % SCRIBBLES.length].forEach((d) => mk("path", {d, "vector-effect": "non-scaling-stroke"}, n.scrib));
      }
      n.cross = mk("path", {stroke: BOARD.pen, "stroke-width": 1.5, "stroke-linecap": "round", opacity: .85}, body);
      n.pinEl = n.note ? pinAt(0, b === "w" ? 2.4 : 3) : null; n.cr = null; n.rcDrawn = -1; Object.assign(n, {ox: 0, oy: 0, hw: 0, hh: 0});
    }
    this.paint(n); this.dirty = true;
  }
  paint(n) {
    const b = n.d.band, [col] = COL[b];
    n.line.setAttribute("stroke", col);
    n.line.setAttribute("stroke-dasharray", b === "p" ? "4 3" : b === "w" ? "1.5 3" : "none");
    n.lineOp = (b === "s" ? .8 : b === "p" ? .65 : .25) * (n.dead ? .35 : 1);
    n.line.setAttribute("stroke-width", b === "s" ? 1.2 + Math.max(n.d.score - 60, 0) / 50 : 1);
    if (n.disc) {
      n.disc.setAttribute("opacity", n.dead ? .45 : b === "w" ? .5 : .95);
      if (n.note) n.disc.setAttribute("fill", BOARD.paper); else n.disc.setAttribute("fill", `url(#${this.id}-pin-${b})`);  // band may change (live)
      if (n.ring) { n.ring.setAttribute("stroke", col); n.ring.setAttribute("opacity", b === "w" ? .4 : .75); }
      n.cross.style.display = n.dead && n.note ? "" : "none";  // an emptied pushpin is just greyed (below), no X over it
      if (!n.note && n.dead) n.disc.setAttribute("fill", `url(#${this.id}-pin-w)`);
    }
    n.g.setAttribute("aria-label", `${n.d.kol ? n.d.kol + ", " : ""}${shortA(n.d.a)}: ${b === "s" ? "strong" : b === "p" ? "possible" : "weak so far"} link, score ${Math.round(n.d.score)}`);
  }
  upsert(d, opt = {}) {
    let n = this.byA.get(d.a);
    if (!n) {
      if (!d.band) return null;
      const i = this.count++, ang = -Math.PI / 2 + i * 2.39996;
      n = {d: {why: "", ...d}, i, ang, x: 0, y: 0, vx: 0, vy: 0, phase: i * 1.7, s: 0, rc: 2, born: 0, spin: (i % 5 - 2) * 1.6};
      n.line = mk("path", {fill: "none", "stroke-linecap": "round", class: "yarn"}, this.edges);
      n.g = mk("g", {class: "mnode", tabindex: this.o.tips ? 0 : -1, role: "button"}, this.layer);
      n.hit = mk("circle", {r: 22, fill: "rgba(0,0,0,0)", class: "hit"}, n.g);
      n.body = mk("g", {class: "lift"}, n.g);
      this.place(n);
      if (opt.intro && this.o.intro && !reduce) n.born = this.o.delay + i * this.o.stagger;
      else if (opt.intro) { n.s = 1; n.rc = n.rt; }
      if (opt.intro) n.snap = true;
      else { const far = this.o.rMax + 70; n.x = Math.cos(ang) * far; n.y = Math.sin(ang) * far * .82; n.born = performance.now() - this.t0; }
      this.bindNode(n); this.nodes.push(n); this.byA.set(d.a, n);
      this.dress(n, "tag");
    } else {
      for (const [k, v] of Object.entries(d)) if (v !== undefined && v !== null) n.d[k] = v;
      this.place(n); this.dirty = true;
    }
    this.paint(n); this.label();
    if (opt.pulse && !reduce) this.pulse(n);
    if (this.hover === n) this.setHover(n);
    return n;
  }
  pulse(n) {
    const p = mk("circle", {r: Math.max(n.cr || n.rc, 6) + 4, fill: "none", stroke: COL[n.d.band][0], "stroke-width": 1.5, class: "pulse", transform: `translate(${n.x} ${n.y})`}, this.fx);
    setTimeout(() => p.remove(), 900);
  }
  drop() {  // a wallet ruled out during a live lookup: a crossed-out tag that falls off the board
    if (reduce) return;
    const ang = Math.random() * 6.28, r = this.o.rMax + 30;
    const g = mk("g", {class: "gone", transform: `translate(${Math.cos(ang) * r} ${Math.sin(ang) * r * .82})`}, this.fx);
    mk("circle", {r: 6, fill: BOARD.paper, opacity: .5}, g);
    mk("path", {d: "M-3.5 -3.5L3.5 3.5M3.5 -3.5L-3.5 3.5", stroke: BOARD.pen, "stroke-width": 1.5, "stroke-linecap": "round"}, g);
    setTimeout(() => g.remove(), 1700);
  }
  bindNode(n) {
    const g = n.g;
    g.addEventListener("pointerdown", (e) => { e.preventDefault(); try { g.setPointerCapture(e.pointerId); } catch (_) {} this.drag = {n, moved: false, x0: e.clientX, y0: e.clientY}; if (this.o.tips) this.setHover(n); });
    g.addEventListener("pointerup", () => { const dr = this.drag; this.drag = null;
      if (dr && dr.moved) { n.fixed = true; n.tx = n.x; n.ty = n.y; this.dirty = true; }
      if (dr && !dr.moved && this.o.tips) this.select(n); });
    if (!this.o.tips) return;
    g.addEventListener("pointerenter", () => this.setHover(n));
    g.addEventListener("pointerleave", () => this.setHover(null));
    g.addEventListener("focus", () => this.setHover(n)); g.addEventListener("blur", () => this.setHover(null));
    g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); this.select(n); } });
  }
  bind() {
    this.svg.addEventListener("pointermove", (e) => {
      const p = this.toSvg(e); this.mouse = p;
      if (this.drag) { if (Math.hypot(e.clientX - this.drag.x0, e.clientY - this.drag.y0) > 4) this.drag.moved = true;
        const n = this.drag.n; n.x = p.x; n.y = p.y; }
    });
    this.svg.addEventListener("pointerleave", () => { this.mouse = null; });
    addEventListener("pointerup", () => { this.drag = null; });
  }
  toSvg(e) { const pt = this.svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY; return pt.matrixTransform(this.svg.getScreenCTM().inverse()); }
  select(n) { if (this.o.onSelect) this.o.onSelect(n.d.a); else { this.pinned = this.pinned === n ? null : n; this.setHover(this.pinned); } }
  highlight(a) { this.setHover(a ? this.byA.get(a) || null : null); }
  setHover(n) {
    if (!n && this.pinned) n = this.pinned;
    this.hover = n;
    this.svg.classList.toggle("focused", !!n);
    this.nodes.forEach((m) => { m.g.classList.toggle("hot", m === n); m.line.classList.toggle("hot", m === n); });
    if (!n || !this.o.tips) { this.tip.hidden = true; return; }
    const d = n.d, b = d.band;
    const traded = d.vol == null ? "Trading volume: not checked yet" : d.vol > 0 ? `${fmtSol(d.vol)}${d.covers === false ? "+" : ""} SOL traded (30 days)` : "No trades in 30 days";
    const seen = d.seen == null ? "" : d.seen < 1 ? "active today" : `last seen ${Math.round(d.seen)} d ago`;
    this.tip.textContent = "";
    // native append() prints null as the text "null": only pass real nodes
    this.tip.append(...[el("div", {class: "mt-a", text: (n.kind === "card" ? "E" + n.ex + " · " : "") + shortA(d.a)}), d.kol ? el("div", {class: "mt-r mt-kol", text: "Listed on CabalSpy as " + d.kol}) : null,
      el("div", {class: "mt-s " + (b === "s" ? "strong" : b === "p" ? "possible" : "weak")}, b === "s" ? "Strong link " : b === "p" ? "Possible link " : "Weak so far ",
        el("span", {text: "score " + Math.round(d.score)})),
      el("div", {class: "mt-r", text: traded})].filter(Boolean));
    if (d.bal != null || seen) this.tip.append(el("div", {class: "mt-r", text: [d.bal != null ? "Holds " + usd(d.bal) : "", seen].filter(Boolean).join(" · ")}));
    if (n.dead) this.tip.append(el("div", {class: "mt-r mt-why", text: "Emptied: crossed out on the board"}));
    if (d.other) this.tip.append(el("div", {class: "mt-r mt-why", text: "Another trader's public wallet: shown on the board, not counted as a side wallet"}));
    if (d.why) this.tip.append(el("div", {class: "mt-r mt-why", text: `Main link to ${this.o.name || "this wallet"}: ${d.why}`}));
    if (this.o.onSelect) this.tip.append(el("div", {class: "mt-hint", text: "Click to open"}));
    this.tip.hidden = false; this.placeTip();
  }
  placeTip() {
    const n = this.hover; if (!n || this.tip.hidden) return;
    const m = this.svg.getScreenCTM(); if (!m) return;
    const w = this.wrap.getBoundingClientRect(), r = n.cr || n.rc;
    const sx = m.a * n.x + m.e - w.left, sy = m.d * n.y + m.f - w.top;
    const tw = this.tip.offsetWidth, th = this.tip.offsetHeight;
    let left = sx + r * m.a + 14; const top = sy - th / 2;
    if (left + tw > w.width - 8) left = sx - r * m.a - 14 - tw;
    this.tip.style.left = Math.max(8, left) + "px"; this.tip.style.top = Math.min(Math.max(8, top), w.height - th - 8) + "px";
  }
  // a point on a node's yarn (a sagging quadratic from the photo to the pin), t in 0..1
  yarnAt(n, t) { const cx = n.x / 2, cy = n.y / 2 + n.sag, u = 1 - t; return [2 * u * t * cx + t * t * n.x, 2 * u * t * cy + t * t * n.y]; }
  // where every pin goes: start at its place by strength, then push apart anything that overlaps (paper items by their
  // real size, the subject's polaroid kept clear) until nothing does; pinned once, it stays put (tacks on a wall)
  box(n) { return n.kind === "tag" ? [0, 0, n.rt + 2, n.rt + 2] : [n.ox, n.oy, n.hw, n.hh]; }
  layout() {
    const N = this.nodes, vb = this.vb, pad = 4, cw = 36 * this.k + pad, ch = 46 * this.k + pad;
    for (const n of N) if (!n.fixed) { n.tx = n.ax; n.ty = n.ay; }
    const B = N.map((n) => this.box(n));
    for (let it = 0; it < 360; it++) {
      let hit = 0;
      for (let i = 0; i < N.length; i++) for (let j = i + 1; j < N.length; j++) {
        const a = N[i], b = N[j], A = B[i], C = B[j];
        const dx = (b.tx + C[0]) - (a.tx + A[0]), dy = (b.ty + C[1]) - (a.ty + A[1]);
        const ox = A[2] + C[2] + pad - Math.abs(dx), oy = A[3] + C[3] + pad - Math.abs(dy);
        if (ox <= 0 || oy <= 0) continue;
        hit++;
        const wa = a.fixed ? 0 : b.fixed ? 1 : .5, wb = 1 - wa;
        if (ox < oy) { const s = dx >= 0 ? ox : -ox; a.tx -= s * wa; b.tx += s * wb; }
        else { const s = dy >= 0 ? oy : -oy; a.ty -= s * wa; b.ty += s * wb; }
      }
      for (let i = 0; i < N.length; i++) {
        const n = N[i], [bx, by, hw, hh] = B[i]; if (n.fixed) continue;
        if (it < 240) { n.tx += (n.ax - n.tx) * .03; n.ty += (n.ay - n.ty) * .03; }  // stay near its place by strength
        for (const [kx, ky, kw, kh] of [[0, 0, cw, ch], ...(this.o.keepOut || [])]) {  // the photo, and the board's stamp / legend
          const cx = n.tx + bx - kx, cy = n.ty + by - ky, ox = kw + hw + pad - Math.abs(cx), oy = kh + hh + pad - Math.abs(cy);
          if (ox > 0 && oy > 0) { hit++; if (ox < oy) n.tx += cx >= 0 ? ox : -ox; else n.ty += cy >= 0 ? oy : -oy; }
        }
        n.tx = Math.max(vb.x + hw + 4 - bx, Math.min(vb.x + vb.width - hw - 4 - bx, n.tx));
        n.ty = Math.max(vb.y + hh + 4 - by, Math.min(vb.y + vb.height - hh - 4 - by, n.ty));
      }
      if (!hit && it > 240) break;
    }
    for (const n of N) if (n.snap) { n.x = n.tx; n.y = n.ty; n.snap = false; }
  }
  tick(t) {
    if (!this.alive || !this.svg.isConnected) return;
    const el_ = t - this.t0, N = this.nodes, visible = this.svg.getBoundingClientRect().width > 0;
    if (this.dirty) { this.dirty = false; this.layout(); }
    if (visible) {
      for (const n of N) {
        if (el_ < n.born) { n.g.setAttribute("opacity", 0); n.line.style.opacity = 0; continue; }
        n.s = Math.min(1, n.s + .05);
        if (!(this.drag && this.drag.n === n)) { n.x += (n.tx - n.x) * .18; n.y += (n.ty - n.y) * .18; }  // only moves when re-pinned
        if (Math.abs(n.rc - n.rt) > .05) n.rc += (n.rt - n.rc) * .08;
        if (n.kind === "tag" && ((n.rt >= NOTE_MIN) !== n.note || (n.rt >= SCRIBBLE_MIN && !n.scrib))) this.dress(n, "tag");  // grew (live lookup)
        if (n.disc && Math.abs(n.rc - n.rcDrawn) > .05) {
          const r = n.rc.toFixed(2); n.rcDrawn = n.rc;
          if (n.note) {
            const sq = (el, inset, dx, dy) => { const h = n.rc - inset; el.setAttribute("x", (dx - h).toFixed(2)); el.setAttribute("y", (dy - h).toFixed(2));
              el.setAttribute("width", (2 * h).toFixed(2)); el.setAttribute("height", (2 * h).toFixed(2)); };
            sq(n.disc, 0, 0, 0); sq(n.shadow, 0, 1.2, 2.2); sq(n.ring, 2, 0, 0);
            if (n.scrib) n.scrib.setAttribute("transform", `scale(${(n.rc / 10).toFixed(3)})`);
            n.pinEl.setAttribute("cy", (Math.min(3.5, n.rc * .45) - n.rc).toFixed(2));
          } else { const pr = Math.max(2.6, n.rc * .6).toFixed(2); n.disc.setAttribute("r", pr); n.shadow.setAttribute("r", pr); }
          const k = (n.rc * .7).toFixed(2); n.cross.setAttribute("d", `M-${k} -${k}L${k} ${k}M${k} -${k}L-${k} ${k}`);
          n.hit.setAttribute("r", Math.max(n.rc + 6, 14).toFixed(2));
        } else if (!n.disc) n.hit.setAttribute("r", Math.max(n.hw, n.hh));
        const ease = 1 - Math.pow(1 - n.s, 3), hot = this.hover === n;
        const flash = n.flash ? Math.max(0, 1 - (el_ - n.flash) / 450) : 0;
        n.g.setAttribute("transform", `translate(${n.x.toFixed(2)} ${(n.y - (1 - ease) * 18).toFixed(2)}) rotate(${n.kind === "tag" && !n.note ? 0 : n.spin}) scale(${((hot ? 1.1 : 1) + flash * .14).toFixed(3)})`);
        n.g.setAttribute("opacity", (n.dead ? .55 : n.d.band === "w" ? .6 : 1) * Math.min(1, n.s * 3));
        n.sag = Math.hypot(n.x, n.y) * .09;
        const ex = n.x * ease, ey = n.y * ease;
        n.line.setAttribute("d", `M0 0Q${(ex / 2).toFixed(1)} ${(ey / 2 + n.sag * ease).toFixed(1)} ${ex.toFixed(1)} ${ey.toFixed(1)}`);
        n.line.style.opacity = n.lineOp * ease;
      }
      if (!reduce) {
        const done = N.length ? Math.max(...N.map((n) => n.born)) + 600 : 0;
        if (this.o.intro) this.pen.setAttribute("stroke-dashoffset", (this.penL * (1 - Math.max(0, Math.min(1, (el_ - done) / 900)))).toFixed(1));
        const vb = this.vb, goal = this.mouse || {x: Math.sin(el_ / 4300) * vb.width * .3, y: Math.sin(el_ / 2900) * vb.height * .25};
        this.torch.x += (goal.x - this.torch.x) * .06; this.torch.y += (goal.y - this.torch.y) * .06;
        const m = this.svg.getScreenCTM(), w = this.wrap.getBoundingClientRect();
        if (m) { this.wrap.style.setProperty("--tx", (m.a * this.torch.x + m.e - w.left).toFixed(0) + "px");
          this.wrap.style.setProperty("--ty", (m.d * this.torch.y + m.f - w.top).toFixed(0) + "px"); }
        if (el_ > this.nextSpark) {  // a spark runs along a string, from the photo out to a wallet
          this.nextSpark = el_ + 500 + Math.random() * 800;
          const pool = N.filter((n) => !n.dead && n.d.band !== "w" && n.s >= 1);
          if (pool.length) { const n = pool[(Math.random() * pool.length) | 0];
            this.sparks.push({n, t: el_, c: mk("circle", {r: 2.4, fill: n.d.band === "s" ? "#e6d4ff" : "#ffe9bf", filter: `url(#${this.id}-glow)`}, this.sparkG)}); }
        }
        for (let i = this.sparks.length - 1; i >= 0; i--) {
          const s = this.sparks[i], p = (el_ - s.t) / 1100;
          if (p >= 1) { s.c.remove(); this.sparks.splice(i, 1); s.n.flash = el_; continue; }
          const [x, y] = this.yarnAt(s.n, p * p * (3 - 2 * p));
          s.c.setAttribute("cx", x.toFixed(1)); s.c.setAttribute("cy", y.toFixed(1)); s.c.setAttribute("opacity", Math.sin(p * Math.PI).toFixed(2));
        }
      }
      this.placeTip();
    }
    requestAnimationFrame((tt) => this.tick(tt));
  }
}

// ---------- shared bits ----------
const ANON_SVG = '<svg viewBox="0 0 40 40" aria-hidden="true"><defs><filter id="anonblur"><feGaussianBlur stdDeviation="2.2"/></filter>' +
  '<radialGradient id="anonbg" cx="50%" cy="40%" r="70%"><stop offset="0" stop-color="#3a2a5c"/><stop offset="1" stop-color="#151320"/></radialGradient></defs>' +
  '<circle cx="20" cy="20" r="20" fill="url(#anonbg)"/><g filter="url(#anonblur)" fill="#9a8ab8" opacity=".85">' +
  '<circle cx="20" cy="16" r="7.5"/><ellipse cx="20" cy="36" rx="13" ry="10"/></g></svg>';
// the default profile picture for wallets that aren't known KOLs: the brand's horned silhouette
// (design/brand/default-avatar.svg; the .av span's round crop clips the shoulders)
const DEVIL_FIG = '<g transform="translate(20 16) scale(2.1875) translate(-12 -14)"><circle cx="12" cy="14" r="3.2"/>' +
  '<path d="M9.3 12.2C8.3 10.6 8.4 9 9.2 8C9.8 9.6 10.6 10.6 11.4 11.2Z"/><path d="M14.7 12.2C15.7 10.6 15.6 9 14.8 8C14.2 9.6 13.4 10.6 12.6 11.2Z"/>' +
  '</g><path d="M7 42V35C7 28.5 12.8 25 20 25S33 28.5 33 35V42Z"/>';
const PLAIN_SVG = '<svg viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" fill="#1c1f27"/>' +
  '<g fill="#6c717d">' + DEVIL_FIG + '</g></svg>';
// served pages point at the same picture as a file (static/brand/default-avatar.svg, from
// design/brand/default-avatar-square.svg; body data-avatar carries its versioned URL). A saved standalone report has
// no /static, and a file that won't load falls back: both draw PLAIN_SVG inline.
function defaultAvatar(cls) {  // any wallet without a picture of its own: the default profile picture
  const plain = () => {
    const s = el("span", {class: "av plain " + (cls || ""), "aria-hidden": "true"});
    s.insertAdjacentHTML("afterbegin", PLAIN_SVG); return s;  // our own constant markup, never data
  };
  const url = document.body && document.body.dataset.avatar;
  if (!url) return plain();
  const img = el("img", {class: "av plain " + (cls || ""), src: url, alt: "", "aria-hidden": "true", width: 40, height: 40});
  img.addEventListener("error", () => img.replaceWith(plain()), {once: true});
  return img;
}
function avatar(prof, name, cls) {
  if (prof && prof.anon && prof.photo === "/showcase-avatar") {  // the landing teaser: real photo, lightly blurred
    const w = el("span", {class: "av blurred " + (cls || ""), "aria-hidden": "true"});
    w.append(el("img", {src: prof.photo, alt: "", width: 40, height: 40}));
    return w;
  }
  if (prof && prof.anon) {  // a stand-in, not a blurred real photo: nothing about the person is sent
    const s = el("span", {class: "av anon " + (cls || ""), "aria-hidden": "true"}); s.insertAdjacentHTML("afterbegin", ANON_SVG); return s;  // our own constant markup, never data
  }
  const src = prof && !prof.plain && prof.avatar;
  if (src && /^\/avatars\/[1-9A-HJ-NP-Za-km-z]{32,44}\.(png|jpg|gif|webp)$/.test(src)) {  // a KOL's CabalSpy picture
    const img = el("img", {class: "av " + (cls || ""), src, alt: "", loading: "lazy", width: 40, height: 40});
    img.addEventListener("error", () => img.replaceWith(defaultAvatar(cls)), {once: true});
    return img;
  }
  return defaultAvatar(cls);  // no picture (any non-KOL wallet, or a KOL CabalSpy has none for): never blank
}
function bars(band, score) {
  const k = band === "likely" ? 4 : band === "possible" ? (score >= 45 ? 3 : 2) : 1;
  return el("span", {class: "bars", "aria-hidden": "true"}, ...[0, 1, 2, 3].map((i) => el("i", {class: i < k ? "on" : null})));
}
const BANDTXT = {likely: "Strong link", possible: "Possible link", weak: "Weak link"};
const BANDCLS = {likely: "strong", possible: "possible", weak: "weak"};
let suggN = 0;
function wireSearch(form, input, err, opts) {
  // opts.pick(address, name): what choosing a wallet does (default: open its page)
  if (!form) return;
  const say = (m) => { if (err) err.textContent = m; else { input.value = ""; input.placeholder = m; } input.focus(); };
  // live suggestions: KOLs by name, @handle or address prefix (local data only; picking one doesn't start a lookup)
  const id = "sugg" + (++suggN);
  const list = el("ul", {class: "sugg", id, role: "listbox", hidden: ""});
  form.append(list);
  input.setAttribute("role", "combobox"); input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-controls", id); input.setAttribute("aria-expanded", "false");
  let items = [], active = -1, timer = null, ticket = 0;
  let chosen = null;
  const choose = (r) => {  // a trader with several wallets opens the trader view; one wallet goes straight on
    if (r.wallets && r.wallets.length > 1 && r.handle) { close(); input.value = ""; traderView(r.handle, opts); return; }
    chosen = r; go(r.address);
  };
  const go = (a) => { if (opts && opts.pick) { close(); const n = chosen && chosen.address === a ? chosen.name : null; chosen = null; input.value = ""; opts.pick(a, n); }
    else location.href = "/w/" + encodeURIComponent(a); };
  const close = () => { list.hidden = true; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); active = -1; };
  const mark = (i) => {
    active = i;
    [...list.children].forEach((li, j) => li.setAttribute("aria-selected", j === i ? "true" : "false"));
    if (i >= 0) { input.setAttribute("aria-activedescendant", id + "-" + i); list.children[i].scrollIntoView({block: "nearest"}); }
    else input.removeAttribute("aria-activedescendant");
  };
  const show = (rows) => {
    items = rows.filter((r) => B58.test(r.address)); list.textContent = "";
    if (!items.length) return close();
    items.forEach((r, i) => {
      const li = el("li", {id: id + "-" + i, role: "option", "aria-selected": "false"},
        avatar(r, r.name), el("span", {class: "sg-txt"}, el("b", {text: r.name || shortA(r.address)}),
          el("span", {class: "muted", text: (r.mine ? "Your name · " : r.handle ? "@" + r.handle + " · " : "") +
            (r.wallets && r.wallets.length > 1 ? r.wallets.length + " wallets" : shortA(r.address))})));
      li.addEventListener("mousedown", (e) => { e.preventDefault(); choose(r); });
      li.addEventListener("mousemove", () => { if (active !== i) mark(i); });
      list.append(li);
    });
    list.hidden = false; input.setAttribute("aria-expanded", "true"); mark(-1);
  };
  input.addEventListener("input", () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (err) err.textContent = "";
    if (!q || (B58.test(q) && q.length >= 32)) { ticket++; return close(); }
    timer = setTimeout(async () => {
      const t = ++ticket;
      try {
        const r = await fetch("/api/kols?q=" + encodeURIComponent(q), {cache: "no-store"});
        const b = r.ok ? await r.json() : {results: []};
        if (t === ticket) show(b.results || []);
      } catch (_) { if (t === ticket) close(); }
    }, 120);
  });
  input.addEventListener("keydown", (e) => {
    if (list.hidden || !items.length) return;
    if (e.key === "ArrowDown") { e.preventDefault(); mark((active + 1) % items.length); }
    else if (e.key === "ArrowUp") { e.preventDefault(); mark(active <= 0 ? items.length - 1 : active - 1); }
    else if (e.key === "Escape") { close(); }
  });
  input.addEventListener("blur", () => setTimeout(close, 100));
  input.addEventListener("focus", () => { if (items.length && input.value.trim()) { list.hidden = false; input.setAttribute("aria-expanded", "true"); } });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!list.hidden && active >= 0 && items[active]) { choose(items[active]); return; }
    const a = input.value.trim();
    if (!a) return;
    if (B58.test(a)) { go(a); return; }
    if (!list.hidden && items.length === 1) { choose(items[0]); return; }
    try {  // a KOL name or @handle
      const r = await fetch("/api/find?q=" + encodeURIComponent(a), {cache: "no-store"});
      const b = await r.json().catch(() => ({}));
      if (r.ok && b.address && B58.test(b.address)) { go(b.address); return; }
      if (r.ok && b.handle) { close(); input.value = ""; traderView(b.handle, opts); return; }
      say(items.length ? "Several KOLs match. Pick one from the list." : (b.error || "No KOL by that name. Paste a wallet address instead."));
    } catch (_) { say("Paste a Solana wallet address."); }
  });
}
// --- in-app dialogs (no browser confirm/prompt). Esc closes only the topmost one (a dialog can open over another)
const MODALS = [];
function openModal(title, opts) {
  const prev = document.activeElement;
  const back = el("div", {class: "modal-back"});
  const x = el("button", {class: "modal-x", type: "button", "aria-label": "Close", text: "×"});
  const body = el("div", {class: "modal-b"}), foot = el("div", {class: "modal-f"});
  const box = el("div", {class: "modal" + (opts && opts.wide ? " wide" : ""), role: "dialog", "aria-modal": "true", "aria-label": title},
    el("div", {class: "modal-h"}, el("h3", {text: title}), x), body, foot);
  back.append(box);
  const onKey = (e) => { if (e.key === "Escape" && MODALS[MODALS.length - 1] === box) close(); };
  let closed = false;
  function close() {
    if (closed) return; closed = true;
    MODALS.splice(MODALS.indexOf(box), 1);
    document.removeEventListener("keydown", onKey); back.remove(); if (!MODALS.length) document.body.classList.remove("modal-open");
    if (prev && prev.focus) prev.focus();
    if (opts && opts.onClose) opts.onClose();
  }
  x.addEventListener("click", close);
  back.addEventListener("mousedown", (e) => { if (e.target === back) close(); });
  document.addEventListener("keydown", onKey);
  document.body.append(back); document.body.classList.add("modal-open"); MODALS.push(box);
  setTimeout(() => { const f = box.querySelector("input, select, button.primary"); if (f) f.focus(); }, 0);
  return {body, foot, close, box};
}
// --- traders: CabalSpy lists each wallet on its own; wallets with the same X handle (any case) are one trader.
// Grouping is for the page only: every wallet keeps its own lookup and report.
function groupByHandle(rows) {  // [[row, ...], ...] in first-seen order; a row with no handle stays alone
  const out = [], at = new Map();
  for (const r of rows) {
    const k = r.handle ? String(r.handle).toLowerCase() : null;
    if (k && at.has(k)) out[at.get(k)].push(r);
    else { if (k) at.set(k, out.length); out.push([r]); }
  }
  return out;
}
function traderName(g) {  // the name most of a trader's wallets use (the first one's on a tie)
  const n = g.map((r) => r.name).filter(Boolean);
  let best = null, top = 0;
  for (const x of n) { const c = n.filter((y) => y === x).length; if (c > top) { best = x; top = c; } }
  return best || (g[0].handle ? "@" + g[0].handle : shortA(g[0].address));
}
// the trader view: every wallet of one X handle, each opening its own report (or, in a picker, added on its own)
async function traderView(handle, opts) {
  const pick = opts && opts.pick;
  const m = openModal("Trader", {wide: true});
  const done = el("button", {class: "btn primary sm", type: "button", text: "Done"});
  done.addEventListener("click", m.close);
  m.body.append(el("p", {class: "muted", text: "Loading…"}));
  let t;
  try {
    const r = await fetch("/api/trader?handle=" + encodeURIComponent(handle), {cache: "no-store"});
    t = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(t.error || "Couldn't load this trader.");
  } catch (e) { m.body.textContent = ""; m.body.append(el("p", {class: "err", text: e.message})); m.foot.append(done); return; }
  const ws = (t.wallets || []).filter((w) => B58.test(w.address));
  m.body.textContent = "";
  m.body.append(el("div", {class: "tv-h"}, avatar(t, t.name, "lg"), el("div", {class: "tv-ht"}, el("b", {text: t.name}),
      el("span", {class: "muted", text: `@${t.handle} · ${ws.length} wallet${ws.length === 1 ? "" : "s"}`}))),
    el("p", {class: "muted tv-note", text: pick ? "These wallets are listed under one X account. Add any of them; a wallet with a saved report can bring its strong side wallets."
      : "These wallets are listed under one X account. Each has its own lookup and report."}));
  const list = el("div", {class: "tv-list"});
  for (const w of ws) {
    const b = w.bands;
    const nums = b ? el("span", {class: "tv-n"}, el("b", {class: "s", text: String(b.likely || 0)}), " strong · ",
      el("b", {class: "p", text: String(b.possible || 0)}), " possible") : el("span", {class: "tv-n muted", text: "Not looked up yet"});
    const who = el("span", {class: "tv-who"}, el("b", {text: w.name || shortA(w.address)}),
      el("span", {class: "mono muted", title: w.address, text: shortA(w.address)}), copyIcon(w.address, "Copy address"));
    let act;
    if (pick) {
      act = el("button", {class: "btn ghost sm", type: "button", text: "Add"});
      act.addEventListener("click", () => { act.disabled = true; act.textContent = "Added"; pick(w.address, w.name || t.name); });
    } else act = el("a", {class: "btn ghost sm", href: "/w/" + encodeURIComponent(w.address), text: b ? "Open report" : "Look up"});
    list.append(el("div", {class: "tv-row"}, who, nums, act));
  }
  m.body.append(list);
  m.foot.append(done);
}
function confirmModal(title, text, okLabel) {
  return new Promise((resolve) => {
    let done = false;
    const m = openModal(title, {onClose: () => { if (!done) { done = true; resolve(false); } }});  // Esc / outside = Cancel
    m.body.append(el("p", {class: "modal-text", text}));
    const no = el("button", {class: "btn ghost sm", type: "button", text: "Cancel"});
    const yes = el("button", {class: "btn danger sm", type: "button", text: okLabel || "Remove"});
    const finish = (v) => { if (!done) { done = true; m.close(); resolve(v); } };
    no.addEventListener("click", () => finish(false)); yes.addEventListener("click", () => finish(true));
    m.foot.append(no, yes); setTimeout(() => yes.focus(), 0);
  });
}
async function postJSON(path, body) {
  const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body || {})});
  let b = {}; try { b = await r.json(); } catch (_) {}
  if (!r.ok) { const e = new Error(b.error || "Something went wrong (" + r.status + ")"); e.lookup = b.lookup; throw e; }
  return b;
}
async function postLookup(address, refresh) {
  const r = await fetch("/api/lookup", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({address, refresh: !!refresh})});
  let body = {}; try { body = await r.json(); } catch (_) {}
  if (!r.ok) { const e = new Error(body.error || "Something went wrong (" + r.status + ")"); if (body.status === "not_wallet") e.notWallet = body; throw e; }
  return body;
}
// A lookup refused because the address isn't a wallet (a token account, mint, pool...): say why, and for a token
// account offer its owner wallet. Returns false for any other error (the caller shows the message as usual).
function notWalletNote(box, e) {
  const nw = e && e.notWallet;
  if (!nw) return false;
  box.textContent = ""; box.classList.add("nw-note");
  box.append(el("span", {text: nw.error}));
  if (nw.owner) {
    const go = el("button", {class: "btn primary sm", type: "button", text: "Look up " + shortA(nw.owner)});
    go.addEventListener("click", async () => {
      go.disabled = true; go.textContent = "Starting…";
      try { await postLookup(nw.owner, false); location.href = "/w/" + encodeURIComponent(nw.owner); }
      catch (e2) { go.disabled = false; go.textContent = "Look up " + shortA(nw.owner); box.firstChild.textContent = e2.message; }
    });
    box.append(go);
  }
  return true;
}
function startDust(canvas) {
  if (!canvas) return;
  const ctx = canvas.getContext("2d"); let W, H; const motes = [];
  const size = () => { const r = canvas.getBoundingClientRect(); W = canvas.width = r.width * devicePixelRatio; H = canvas.height = r.height * devicePixelRatio; };
  size(); addEventListener("resize", size);
  for (let i = 0; i < 70; i++) motes.push({x: Math.random(), y: Math.random(), v: .00025 + Math.random() * .0006, r: .6 + Math.random() * 1.6, a: .15 + Math.random() * .45, w: Math.random() * 6.28});
  (function frame() {
    ctx.clearRect(0, 0, W, H);
    for (const m of motes) {
      if (!reduce) { m.y -= m.v; m.w += .01; if (m.y < -.02) { m.y = 1.02; m.x = Math.random(); } }
      ctx.beginPath(); ctx.arc((m.x + Math.sin(m.w) * .006) * W, m.y * H, m.r * devicePixelRatio, 0, 6.28);
      ctx.fillStyle = `rgba(${200 + (m.r * 20 | 0)}, ${170 + (m.r * 10 | 0)}, 120, ${m.a * .8 * (1 - Math.abs(m.y - .6))})`;  // dust in lamplight ctx.fill();
    }
    if (!reduce) requestAnimationFrame(frame);
  })();
}

// ---------- results ----------
// ---------- copy and export (results page) ----------
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (_) {}
  const t = el("textarea", {style: "position:fixed;opacity:0;top:0;left:0", readonly: true}); t.value = text;  // file:// and older browsers
  document.body.append(t); t.select();
  let ok = false; try { ok = document.execCommand("copy"); } catch (_) {}
  t.remove(); return ok;
}
const COPY_SVG = '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true"><rect x="5.5" y="5.5" width="8" height="8" rx="1.8" stroke="currentColor" stroke-width="1.5"/><path d="M10.5 3.5v-.3A1.7 1.7 0 0 0 8.8 1.5H3.2A1.7 1.7 0 0 0 1.5 3.2v5.6a1.7 1.7 0 0 0 1.7 1.7h.3" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>';
const CHECK_SVG = '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3 8.5l3.2 3L13 4.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';
function copyIcon(text, label) {  // a small icon button that copies one address
  const b = el("button", {class: "cp", type: "button", title: "Copy address", "aria-label": label || "Copy address"});
  const icon = (svg) => { b.textContent = ""; b.insertAdjacentHTML("afterbegin", svg); };  // our own constant markup
  icon(COPY_SVG);
  const stop = (e) => e.stopPropagation();
  b.addEventListener("keydown", stop);
  b.addEventListener("click", async (e) => {
    stop(e);
    const ok = await copyText(text);
    icon(ok ? CHECK_SVG : COPY_SVG); b.classList.toggle("ok", ok); b.title = ok ? "Copied" : "Copy failed";
    clearTimeout(b._t); b._t = setTimeout(() => { icon(COPY_SVG); b.classList.remove("ok"); b.title = "Copy address"; }, 1400);
  });
  return b;
}
// a minimal .xlsx writer: inline strings, numbers, a bold style, column widths, links. Stored zip, no library.
const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
function crc32(b) { let c = 0xFFFFFFFF; for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 0xFF] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; }
function zipStore(files) {  // [[name, string]] -> Uint8Array
  const enc = new TextEncoder(), parts = [], central = []; let off = 0;
  const u16 = (v) => [v & 255, (v >>> 8) & 255], u32 = (v) => [v & 255, (v >>> 8) & 255, (v >>> 16) & 255, (v >>> 24) & 255];
  const d = new Date(), time = (d.getHours() << 11) | (d.getMinutes() << 5) | (d.getSeconds() >> 1);
  const date = ((d.getFullYear() - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate();
  for (const [name, text] of files) {
    const nb = enc.encode(name), data = enc.encode(text), crc = crc32(data);
    const common = [...u16(20), ...u16(0x0800), ...u16(0), ...u16(time), ...u16(date), ...u32(crc), ...u32(data.length), ...u32(data.length), ...u16(nb.length), ...u16(0)];
    const local = new Uint8Array([...u32(0x04034b50), ...common]);
    parts.push(local, nb, data);
    central.push(new Uint8Array([...u32(0x02014b50), ...u16(20), ...common, ...u16(0), ...u16(0), ...u16(0), ...u32(0), ...u32(off)]), nb);
    off += local.length + nb.length + data.length;
  }
  const csize = central.reduce((n, p) => n + p.length, 0);
  const end = new Uint8Array([...u32(0x06054b50), ...u16(0), ...u16(0), ...u16(files.length), ...u16(files.length), ...u32(csize), ...u32(off), ...u16(0)]);
  const all = [...parts, ...central, end], out = new Uint8Array(all.reduce((n, p) => n + p.length, 0));
  let i = 0; for (const p of all) { out.set(p, i); i += p.length; }
  return out;
}
// sheets: [{name, widths: [..], rows: [[cell...]]}]; a cell is a string, a number, null, {v, bold}, or {link, text}
function xlsx(sheets) {
  const x = (s) => String(s).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const col = (i) => { let s = ""; i++; while (i) { const m = (i - 1) % 26; s = String.fromCharCode(65 + m) + s; i = Math.floor((i - 1) / 26); } return s; };
  const sheetXml = (sh) => {
    const rows = sh.rows.map((r, ri) => `<row r="${ri + 1}">` + r.map((c, ci) => {
      if (c == null || c === "") return "";
      const ref = col(ci) + (ri + 1), o = typeof c === "object" ? c : {v: c}, s = o.bold ? ' s="1"' : "";
      if (o.link) return `<c r="${ref}" t="str" s="2"><f>HYPERLINK("${x(o.link)}","${x(o.text)}")</f><v>${x(o.text)}</v></c>`;
      if (typeof o.v === "number" && isFinite(o.v)) return `<c r="${ref}"${s}><v>${o.v}</v></c>`;
      return `<c r="${ref}" t="inlineStr"${s}><is><t xml:space="preserve">${x(o.v)}</t></is></c>`;
    }).join("") + "</row>").join("");
    const cols = (sh.widths || []).map((w, i) => `<col min="${i + 1}" max="${i + 1}" width="${w}" customWidth="1"/>`).join("");
    return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">` +
      (sh.freeze ? `<sheetViews><sheetView workbookViewId="0"><pane ySplit="${sh.freeze}" topLeftCell="A${sh.freeze + 1}" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>` : "") +
      (cols ? `<cols>${cols}</cols>` : "") + `<sheetData>${rows}</sheetData></worksheet>`;
  };
  const files = [
    ["[Content_Types].xml", `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>` +
      sheets.map((_, i) => `<Override PartName="/xl/worksheets/sheet${i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join("") + `</Types>`],
    ["_rels/.rels", `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>`],
    ["xl/workbook.xml", `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>` +
      sheets.map((sh, i) => `<sheet name="${x(sh.name.replace(/[\\/?*[\]:]/g, " ").slice(0, 31))}" sheetId="${i + 1}" r:id="rId${i + 1}"/>`).join("") + `</sheets></workbook>`],
    ["xl/_rels/workbook.xml.rels", `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">` +
      sheets.map((_, i) => `<Relationship Id="rId${i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${i + 1}.xml"/>`).join("") +
      `<Relationship Id="rId${sheets.length + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>`],
    ["xl/styles.xml", `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="3"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font><font><u/><sz val="11"/><color rgb="FF7B3FE4"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/><xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>`],
    ...sheets.map((sh, i) => [`xl/worksheets/sheet${i + 1}.xml`, sheetXml(sh)]),
  ];
  return new Blob([zipStore(files)], {type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"});
}
function download(blob, filename) {
  const a = el("a", {href: URL.createObjectURL(blob), download: filename}); document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
// "New": a linked wallet first found on a refresh in the last 7 days (not by the first lookup)
function newChip(address) {
  const f = (D.first_seen || {})[address];
  if (!f || !f.new) return null;
  const when = new Date(f.ts * 1000).toLocaleDateString(undefined, {month: "short", day: "numeric"});
  return el("span", {class: "newchip", title: `First found on ${when}, by a refresh`, text: "New"});
}
function pageResults() {
  const S = D.summary || {};
  let name = D.name || D.my_name || shortA(D.target);
  if (!D.guest) document.title = (D.name || D.my_name ? (D.name || D.my_name) + " · " : "") + "UnderTheRug";  // signed out: the server title (search)
  if (D.back) { const b = $("back"); b.href = D.back; b.hidden = false; if (D.refresh) b.textContent = "← Lookup"; }  // the beta app: back to Lookup
  $("r-name").textContent = D.name || ""; $("r-name").hidden = !D.name;
  if (!D.name && D.refresh && D.kol === false) privateName();  // the beta app: name a wallet that isn't a listed KOL
  $("r-av").replaceWith(D.name || (D.profile && D.profile.avatar) ? avatar(D.profile, D.name, "lg") : avatar({plain: true}, null, "lg"));
  if (D.profile && D.profile.handle) { const x = $("r-x"); x.href = "https://x.com/" + encodeURIComponent(D.profile.handle); x.textContent = "@" + D.profile.handle; x.hidden = false; }
  if (D.guest) {  // signed out: a sign-up banner on top, the way in at the bottom, no lookup internals
    const R = D.rookie || {lookups: 1, clusters: 2}, bar = $("r-pub"); bar.hidden = false; bar.classList.add("guest-banner");
    bar.append(el("div", {class: "gb-t"}, el("b", {text: "You're seeing a free public report."}),
        el("span", {class: "muted", text: `Sign up free to look up any wallet (${R.lookups} a day) and get Telegram alerts when a trader's wallets move together. No card.`})),
      el("div", {class: "gb-b"}, el("a", {class: "btn primary sm", href: "/#signin", text: "Sign up / Sign in"})));
    $("r-pub-cta").hidden = false; $("m-details").hidden = true;
  }
  $("r-addr").textContent = D.target; $("r-solscan").href = acctUrl(D.target);
  $("r-addr").after(copyIcon(D.target, "Copy the main wallet address"));
  // wallets publicly listed as ANOTHER trader's are shown apart, not counted as this trader's side wallets
  const mine = D.ranked.filter((s) => !s.other_kol), others = D.ranked.filter((s) => s.other_kol && s.band !== "weak");
  const sb = S.side_bands || {};  // the same counts the KOL cards show
  const nS = sb.likely ?? mine.filter((s) => s.band === "likely").length, nP = sb.possible ?? mine.filter((s) => s.band === "possible").length;
  const drawH1 = () => { $("r-h1").textContent = "";
    $("r-h1").append(el("em", {text: nS + (nS === 1 ? " wallet" : " wallets")}), ` strongly linked to ${name}.`); };
  drawH1();
  // your own name for this wallet: saved on the server for your invite only, edited in place like a cluster name
  function privateName() {
    const box = $("r-name"); box.hidden = false; box.textContent = ""; box.classList.add("r-mine");
    const nm = el("span", {class: "r-mine-n", text: D.my_name || ""});
    const pen = el("button", {class: "link al-ren", type: "button", title: D.my_name ? "Rename (only you see this name)" : "Name this wallet",
      "aria-label": D.my_name ? `Rename ${D.my_name}` : "Name this wallet"});
    const svg = mk("svg", {viewBox: "0 0 24 24", width: "15", height: "15", fill: "none", stroke: "currentColor", "stroke-width": "2",
      "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true"}, pen);
    mk("path", {d: "M12 20h9"}, svg); mk("path", {d: "M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"}, svg);
    const add = el("button", {class: "link r-mine-add", type: "button", text: "+ Name this wallet"});
    const tag = el("span", {class: "r-mine-tag", title: "Saved to your invite. Nobody else sees it.", text: "Only you"});
    let err = "";
    const draw = () => { box.textContent = "";
      if (D.my_name) { nm.textContent = D.my_name; box.append(nm, pen, tag); } else if (!D.watch) box.append(add);  // else: the Save button
      if (err) { box.append(el("span", {class: "r-mine-err", text: err})); err = ""; } };
    const edit = () => {
      const input = el("input", {class: "al-nm-in r-mine-in", maxlength: 40, value: D.my_name || "", placeholder: "e.g. Whale from Discord", "aria-label": "Your name for this wallet"});
      let done = false;
      const finish = async (keep) => {
        if (done) return; done = true;
        const v = input.value.trim();
        if (keep && v !== (D.my_name || "")) {
          try { const out = await postJSON("/api/wallet/name", {address: D.target, name: v}); D.my_name = out.name || null; }
          catch (e) { err = e.message; }
        }
        D.applyName(); (D.my_name ? pen : add).focus();
      };
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); finish(true); } else if (e.key === "Escape") finish(false); });
      input.addEventListener("blur", () => finish(true));
      box.textContent = ""; box.append(input, tag); input.focus(); input.select();
    };
    pen.addEventListener("click", edit); add.addEventListener("click", edit);
    D.applyName = () => { name = D.my_name || shortA(D.target); drawH1();
      document.title = (D.my_name ? D.my_name + " · " : "") + "UnderTheRug"; draw(); };
    draw();
  }
  const h = S.cached_result ? S.cached_result.age_hours : null;
  const age = h == null ? null : h < 1 ? "less than an hour ago" : h < 48 ? Math.round(h) + " h ago" : Math.round(h / 24) + " days ago";
  // emptied wallets (nothing left, or money only passing through) are still linked, just not where the action is
  const dead = (s) => ["empty", "pass-through"].includes((s.activity || {}).label);
  const linked = mine.filter((s) => s.band !== "weak");
  const nA = linked.filter((s) => !dead(s)).length, nQ = linked.length - nA;
  $("r-sub").textContent = (nQ ? `${nA} still hold or trade; ${nQ} have been emptied. ` : "") +
    `Plus ${nP} possible link${nP === 1 ? "" : "s"}, out of ${S.n_candidates} wallets traced around ${name} on-chain.` + (age && !D.refresh && !D.guest ? ` Looked up ${age}.` : "");
  if (D.guest) {  // signed out: the whole report, with a sign-up prompt where Watch and Refresh would be
    const who = D.name || shortA(D.target);
    $("r-age").hidden = false; $("r-age-t").textContent = age ? `Looked up ${age}` : "Saved report";
    $("r-cta").hidden = false; $("r-watch-t").textContent = `Watch ${who}`;
    $("r-watch").title = "Get an alert when several of these wallets trade the same token within minutes.";
    $("r-refresh").title = "Checks only what's new since the last lookup.";
    $("r-watch").addEventListener("click", () => joinPrompt("watch", who));
    $("r-refresh").addEventListener("click", () => joinPrompt("refresh", who));
  }
  if (D.refresh) {  // the beta app: how old this is, and a refresh that fetches only what's new
    const R = D.refresh, btn = $("r-refresh"), note = $("r-age-n");
    $("r-age").hidden = false;
    $("r-age-t").textContent = age ? `Looked up ${age}` : "Saved report";
    const left = R.left == null ? "" : ` Uses 1 of your ${R.left} lookups left today.`;
    if (!R.can) { btn.disabled = true; note.textContent = "Refreshed within the last hour."; }
    else if (R.left === 0) { btn.disabled = true; note.textContent = "No lookups left today (resets at midnight UTC)."; }
    else btn.title = "Checks only what's new since the last lookup, so it's quicker than the first one." + left;
    if (D.watch) {  // saved clusters: watch this trader + strong side wallets for alerts
      const wb = $("r-watch"), wt = $("r-watch-t"); $("r-cta").hidden = false;
      let who = D.name || D.my_name || shortA(D.target);
      // a wallet that isn't a listed KOL and has no name of yours yet: Save (name it) first, then Watch
      const saving = () => !D.name && D.kol === false && !D.my_name;
      const setWatch = () => { who = D.name || D.my_name || shortA(D.target); wt.textContent = `Watch ${who}`; wb.classList.remove("save");
        wb.title = "Get an alert when several of these wallets trade the same token within minutes."; };
      const watching = () => { wt.textContent = `Watching ${who}`; wb.classList.add("on"); wb.title = "Add to another cluster, or manage your alerts"; };
      if (saving()) { wt.textContent = "Save wallet"; wb.classList.add("save"); wb.title = "Name this wallet so you can find it again. Only you see the name."; }
      else if (D.watch.watching) { setWatch(); watching(); }
      else setWatch();
      function saveModal() {
        const m = openModal("Save this wallet");
        const input = el("input", {class: "field", maxlength: 40, placeholder: "Name it, e.g. Whale from Discord", "aria-label": "Your name for this wallet"});
        const err = el("div", {class: "err", role: "alert"});
        const cancel = el("button", {class: "btn ghost sm", type: "button", text: "Cancel"});
        const go = el("button", {class: "btn primary sm", type: "button", text: "Save", disabled: true});
        input.addEventListener("input", () => { go.disabled = !input.value.trim(); });
        const save = async () => {
          if (!input.value.trim()) return;
          go.disabled = true; err.textContent = "";
          try {
            const out = await postJSON("/api/wallet/name", {address: D.target, name: input.value});
            D.my_name = out.name; m.close();
            if (D.applyName) D.applyName();
            setWatch(); note.textContent = `Saved as ${out.name}. Find it on your home page or in search.`;
          } catch (e) { err.textContent = e.message; go.disabled = false; }
        };
        input.addEventListener("keydown", (e) => { if (e.key === "Enter") save(); });
        cancel.addEventListener("click", m.close); go.addEventListener("click", save);
        m.body.append(el("p", {class: "modal-text", text: "Give it a name you'll recognise. Only you see it: it shows on your home page, in search and in your alerts."}),
          input, err);
        m.foot.append(cancel, go);
        setTimeout(() => input.focus(), 0);
      }
      // popup: add this KOL to one of your clusters, or start a new one (with its own name)
      wb.addEventListener("click", () => {
        if (saving()) return saveModal();
        const CL = D.watch.clusters || [], room = D.watch.limit == null || CL.length < D.watch.limit;
        const m = openModal(`Watch ${who}`);
        const opts = el("div", {class: "m-opts", role: "radiogroup", "aria-label": "Where to add"});
        let choice = null;
        const name = el("input", {class: "field", maxlength: 40, value: D.name || D.my_name || "", placeholder: "Cluster name", "aria-label": "New cluster name"});
        const auto = el("input", {type: "checkbox", checked: true});
        const newExtra = el("div", {class: "m-new"}, name, el("label", {class: "al-auto"}, auto, ` Auto-add new wallets ${who} funds`));
        const err = el("div", {class: "err", role: "alert"});
        const cancel = el("button", {class: "btn ghost sm", type: "button", text: "Cancel"});
        const go = el("button", {class: "btn primary sm", type: "button", text: "Add"});
        const pick = (v) => { choice = v; [...opts.children].forEach((o) => o.setAttribute("aria-checked", o.dataset.v === String(v)));
          newExtra.hidden = v !== "new"; go.textContent = v === "new" ? "Create cluster" : "Add to cluster"; go.disabled = v == null; };
        const opt = (v, title, sub, disabled) => {
          const o = el("button", {class: "m-opt", type: "button", role: "radio", "data-v": String(v), "aria-checked": "false", disabled: disabled || null},
            el("span", {class: "m-dot"}), el("span", {class: "m-opt-t"}, el("b", {text: title}), el("span", {class: "muted", text: sub})));
          o.addEventListener("click", () => pick(v)); opts.append(o);
        };
        CL.forEach((c) => opt(c.id, c.name, c.has ? `${who} is already in it` : `${c.n} wallets`, c.has));
        opt("new", "New cluster", room ? `${who} and their strong side wallets` : `You're watching ${D.watch.limit} clusters already`, !room);
        cancel.addEventListener("click", m.close);
        go.addEventListener("click", async () => {
          go.disabled = true; err.textContent = "";
          try {
            const out = await postJSON("/api/clusters", choice === "new" ? {target: D.target, auto_add: auto.checked, name: name.value || null} : {target: D.target, into: choice});
            if (choice === "new") D.watch.clusters.unshift({id: out.id, name: name.value || D.name || who, n: out.members, has: true});
            else { const c = D.watch.clusters.find((x) => x.id === choice); if (c) { c.has = true; c.n = out.members; } }
            watching(); m.close();
            note.textContent = choice === "new" ? `Watching ${out.members} wallets.` : `Added ${out.added} wallets; the cluster now watches ${out.members}.`;
          } catch (e) { err.textContent = e.message; go.disabled = false; }
        });
        const intro = el("p", {class: "modal-text", text: CL.length ? "Add to one of your clusters, or start a new one. " : "Start a cluster with this trader and their strong side wallets. "});
        if (CL.length) intro.append(el("a", {href: "/alerts", text: "Manage alerts →"}));
        m.body.append(intro, opts, newExtra, err);
        m.foot.append(cancel, go);
        const first = CL.find((c) => !c.has);
        pick(first ? first.id : room ? "new" : null);
      });
    }
    btn.addEventListener("click", async () => {
      btn.disabled = true; note.textContent = "Starting…";
      try { await postLookup(D.target, true); location.reload(); }
      catch (e) { if (!notWalletNote(note, e)) note.textContent = e.message; btn.disabled = false; }
    });
  }
  $("k-s").textContent = nS; $("k-p").textContent = nP; $("k-a").textContent = nA;
  if (nS > 0 && $("r-stamp")) {  // the board's stamp: only when there is something strongly linked
    const st = $("r-stamp"); st.textContent = "Strongly linked"; st.append(el("small", {text: `on-chain · ${nS} wallet${nS === 1 ? "" : "s"}`})); st.hidden = false;
  }
  // copy all / export: the main wallet plus its strong and possible side wallets (not other KOLs' public wallets)
  const byBand = (b) => mine.filter((s) => s.band === b).sort((x, y) => y.score - x.score);
  const flash = (b, text) => { const t = b.dataset.t || (b.dataset.t = b.textContent); b.textContent = text; clearTimeout(b._t); b._t = setTimeout(() => { b.textContent = t; }, 1600); };
  $("r-copy").addEventListener("click", async (e) => {
    const strong = byBand("likely"), poss = byBand("possible");
    const parts = [`${name}: ${D.target}`];
    if (strong.length) parts.push("Strong side wallets:\n" + strong.map((s) => s.address).join("\n"));
    if (poss.length) parts.push("Possible side wallets:\n" + poss.map((s) => s.address).join("\n"));
    if (!strong.length && !poss.length) parts.push("No strong or possible side wallets found.");
    const n = strong.length + poss.length;
    flash(e.currentTarget, await copyText(parts.join("\n\n") + "\n") ? `Copied ${n} wallet${n === 1 ? "" : "s"}` : "Copy failed");
  });
  $("r-export").addEventListener("click", (e) => {
    const num = (v) => (v == null || !isFinite(v) ? null : Math.round(v * 100) / 100);
    const head = ["Rank", "Address", "Strength", "Score", "Status", "Last active (days ago)", "Trades (30 d)", "SOL traded (30 d)", "Holds (USD)", "Signals", "Listed as", "Solscan"].map((v) => ({v, bold: true}));
    const line = (s) => { const a = s.activity || {}, k = s.other_kol || s.kol;
      return [s.rank, s.address, (BANDTXT[s.band] || s.band).replace(" link", ""), Math.round(s.score), a.label || null, num(a.days_since_last),
        a.trades_recent ?? null, num(a.volume_sol_recent), num(a.balance_usd),
        ((s.plain || {}).signals || []).filter((g) => g.points > 0).map((g) => g.title).join(", ") || null,
        k ? (k.name || "Another trader's public wallet") + (k.handle ? " @" + k.handle : "") : null, {link: acctUrl(s.address), text: "Open"}]; };
    const today = new Date().toISOString().slice(0, 10);
    const widths = [12, 48, 10, 7, 13, 12, 11, 13, 12, 44, 22, 9];
    const top = [[{v: `${name}: wallets strongly linked on-chain`, bold: true}], ["Main wallet", D.target, null, null, null, null, null, null, null, null, null, {link: acctUrl(D.target), text: "Open"}],
      ["Exported", today], ["Note", "On-chain evidence, not proof of ownership. Strong = several independent signals agree; Possible = some evidence."], []];
    const sheets = [{name: "Side wallets", widths, freeze: top.length + 1, rows: [...top, head, ...byBand("likely").map(line), ...byBand("possible").map(line)]}];
    if (others.length) sheets.push({name: "Other KOLs linked", widths, freeze: 1, rows: [head, ...others.map(line)]});
    const slug = ((D.name || D.my_name ? name + "-" : "") + D.target.slice(0, 6)).replace(/[^\w.-]+/g, "-").replace(/-+/g, "-");
    download(xlsx(sheets), `UnderTheRug-${slug}-${today}.xlsx`);
    flash(e.currentTarget, "Downloaded");
  });
  // map
  // active wallets get the bubbles first; emptied ones fill what's left, drawn faint
  const pts = [...linked].sort((a, b) => dead(a) - dead(b) || b.score - a.score).slice(0, 70).map((s) => s.map)
    // other known traders linked on-chain go on the board too, as their own polaroids (not counted as side wallets)
    .concat(others.filter((s) => s.map.kav).slice(0, 4).map((s) => ({...s.map, other: true})));
  const map = new WalletMap($("resmap"), pts, {labels: 0, stagger: 50, rMin: 95, rMax: 215, sy: 1.02,
    keepOut: [[200, -232, 100, 40], [0, 250, 300, 22]],  // the stamp (top right) and the legend strip (bottom)
    name: D.name || "", addr: shortA(D.target),
    avatar: D.profile && D.profile.avatar,
    onSelect: (a) => openRow(a, true)});
  // list
  const st = {show: "possible", sort: "score", quietOpen: false, q: ""};
  const segs = [...document.querySelectorAll("#r-seg button")];
  segs.forEach((b) => b.addEventListener("click", () => { st.show = b.dataset.show; draw(); }));
  const sorts = [...document.querySelectorAll("#r-sort button")];
  sorts.forEach((b) => b.addEventListener("click", () => { st.sort = b.dataset.sort; draw(); }));
  $("r-q").addEventListener("input", (e) => { st.q = e.target.value.trim().toLowerCase(); draw(); });
  const ORDER = ["likely", "possible", "weak"];
  const heat = (s) => { const a = s.activity || {}; return [a.volume_sol_recent || 0, a.trades_recent || 0, a.balance_usd || 0]; };
  const byHeat = (x, y) => { const a = heat(x), b = heat(y); return b[0] - a[0] || b[1] - a[1] || b[2] - a[2] || y.score - x.score; };
  const rows = new Map();
  function row(s) {
    const a = s.activity || {}, p = s.plain || {signals: []};
    const it = el("div", {class: "item" + (dead(s) ? " dim" : ""), "data-a": s.address});
    const stBits = [a.label ? a.label[0].toUpperCase() + a.label.slice(1) : "No activity data", ago(a.days_since_last)].filter(Boolean).join(" · ");
    const stEl = el("div", {class: "st " + (a.label || "")}, el("i"), stBits);
    if (a.ever_traded === false && a.label !== "pass-through") stEl.append(" · ", el("span", {class: "nt", text: "no trades seen", title: `no trades in the ${a.tx_count || ""} transactions fetched`}));
    const lr = el("div", {class: "lrow", tabindex: 0, role: "button", "aria-expanded": "false"},
      el("span", {class: "rk", text: String(s.rank).padStart(2, "0")}),
      el("div", {class: "w"}, el("div", {class: "mono", title: s.address}, el("span", {class: "nw"}, shortA(s.address), copyIcon(s.address)), newChip(s.address),
        s.other_kol ? el("span", {class: "kolchip", title: "Publicly listed as another trader's wallet",
          text: s.other_kol.name ? s.other_kol.name + (s.other_kol.handle ? " @" + s.other_kol.handle : "") : "Another trader's public wallet"})
          : s.kol ? el("span", {class: "kolchip", title: "This wallet is listed on CabalSpy as a KOL wallet", text: s.kol.name}) : null), stEl),
      el("div", {class: "tags"}, ...p.signals.filter((g) => g.points > 0).map((g) => el("span", {class: "chip", text: g.title})), judgeStamp(s)),
      el("span", {class: "strength " + BANDCLS[s.band]}, BANDTXT[s.band] + " ", bars(s.band, s.score)));
    lr.insertAdjacentHTML("beforeend", CHEV);
    let built = false;
    const toggle = () => {
      if (!built) { it.append(detail(s)); built = true; }
      it.classList.toggle("open"); lr.setAttribute("aria-expanded", it.classList.contains("open"));
    };
    lr.addEventListener("click", toggle);
    lr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
    lr.addEventListener("pointerenter", () => map.highlight(s.address)); lr.addEventListener("pointerleave", () => map.highlight(null));
    it.append(lr); it._toggle = toggle;
    return it;
  }
  // AI judge (judge.py): a second opinion on possible-band wallets; it moves one band at most and cites transactions
  function judgeStamp(s) {
    const j = s.judge;
    if (!j || !j.adjustment || j.band_before === s.band) return null;
    const up = j.adjustment > 0;
    return el("span", {class: "stamp-tag ai " + (up ? "up" : "down"), title: "AI second opinion: moved " + (up ? "up" : "down") + " from Possible",
      text: up ? "AI: up" : "AI: down"});
  }
  function judgeBlock(s) {
    const j = s.judge;
    if (!j) return null;
    const moved = j.band_before !== s.band;
    const head = moved ? `Moved ${j.adjustment > 0 ? "up" : "down"} from Possible` : (j.adjustment ? "Kept at Possible" : "No change");
    const links = el("div");
    (j.cited || []).slice(0, 8).forEach((x, i) => links.append(i ? " · " : "", el("a", {href: txUrl(x), ...ext, title: x, text: x.slice(0, 8) + "…"})));
    const body = el("div", {}, el("h4", {}, "AI second opinion", el("span", {class: j.adjustment < 0 ? "neg" : null,
      text: (j.adjustment > 0 ? "+" : "") + j.adjustment})), el("p", {class: "ai-head", text: head}));
    (j.reasons || []).slice(0, 3).forEach((r) => body.append(el("p", {text: r})));
    if ((j.concerns || []).length) body.append(el("p", {class: "muted", text: "Doubts: " + j.concerns.slice(0, 2).join(" ")}));
    body.append(el("p", {class: "muted ai-note", text: "Reviewed by AI from the evidence above only. It can move a possible link one step up or down, never add one."}), links);
    return el("div", {class: "e ai-judge"}, glyph("ai"), body);
  }
  function detail(s) {
    const a = s.activity || {}, p = s.plain || {signals: []};
    const ev = el("div", {class: "ev"});
    const jb = judgeBlock(s);
    if (jb) ev.append(jb);
    for (const g of p.signals) {
      const sigs = g.sigs || [];
      const links = el("div");
      if (sigs.length) {
        links.append(el("a", {class: "txs", href: txUrl(sigs[0]), ...ext, text: sigs.length === 1 ? "View the transaction ↗" : `View ${sigs.length} transactions ↗`}));
        if (sigs.length > 1) {
          const more = el("div", {class: "more", hidden: true});
          sigs.slice(0, 60).forEach((x) => more.append(el("a", {href: txUrl(x), ...ext, title: x, text: x.slice(0, 8) + "…"})));
          if (sigs.length > 60) more.append(el("span", {class: "muted", text: `+${sigs.length - 60} more`}));
          const t = el("button", {class: "link", type: "button", text: " · list all", style: "font-size:13px"});
          t.addEventListener("click", () => { more.hidden = !more.hidden; t.textContent = more.hidden ? " · list all" : " · hide"; });
          links.append(t, more);
          links.firstChild.href = txUrl(sigs[0]);
        }
      }
      ev.append(el("div", {class: "e"}, glyph(g.key), el("div", {},
        el("h4", {}, g.title, el("span", {class: g.points < 0 ? "neg" : null, text: (g.points > 0 ? "+" : "") + Math.round(g.points)})),
        el("p", {text: g.sentence}), links)));
    }
    const facts = [["Status", a.label || "unknown"], ["Last seen", ago(a.days_since_last) || "?"]];
    if (a.trades_recent != null) facts.push(["Trades (30 d)", a.trades_recent.toLocaleString()]);
    if (a.volume_sol_recent != null) facts.push(["Traded (30 d)", a.volume_sol_recent ? fmtSol(a.volume_sol_recent) + (a.volume_covers_window === false ? "+" : "") + " SOL" : "none"]);
    if (a.balance_usd != null) facts.push(["Holds", a.balance_usd < 1 ? "under $1" : usd(a.balance_usd)]);
    if (a.tx_count != null) facts.push(["Transactions read", a.tx_count.toLocaleString()]);
    facts.push(["Score", Math.round(s.score) + " / 100" + (s.judge && s.judge.adjustment ? ` (AI ${s.judge.adjustment > 0 ? "+" : ""}${s.judge.adjustment})` : "")]);
    const dl = el("dl"); facts.forEach(([k, v]) => dl.append(el("dt", {text: k}), el("dd", {text: v})));
    const side = el("div", {class: "side"}, el("h5", {text: "This wallet"}), dl, el("div", {class: "mono full", text: s.address}),
      el("a", {class: "btn ghost sm", href: acctUrl(s.address), ...ext, text: "Open on Solscan ↗"}));
    return el("div", {class: "detail"}, ev, side);
  }
  function draw() {
    const upto = ORDER.indexOf(st.show);
    segs.forEach((b) => b.setAttribute("aria-pressed", b.dataset.show === st.show));
    const list = $("rows"); list.textContent = "";
    sorts.forEach((b) => b.setAttribute("aria-pressed", b.dataset.sort === st.sort));
    const shown = mine.filter((s) => ORDER.indexOf(s.band) <= upto && (!st.q || s.address.toLowerCase().includes(st.q)));
    $("r-count").textContent = `${shown.length} of ${mine.length} wallets`;
    if (!shown.length) { list.append(el("div", {class: "empty", text: "No wallets match these filters."})); return; }
    const live = shown.filter((s) => !dead(s)), quiet = shown.filter(dead);
    if (st.sort === "activity") live.sort(byHeat);
    const frag = document.createDocumentFragment();
    const put = (s) => { let r = rows.get(s.address); if (!r) { r = row(s); rows.set(s.address, r); } frag.append(r); };
    live.forEach(put);
    if (quiet.length) {  // folded: emptied wallets are evidence, not where the action is
      const open = st.quietOpen || !!st.q || !live.length;
      const g = el("button", {class: "quiet-row", type: "button", "aria-expanded": String(open)},
        el("span", {class: "q-n", text: String(quiet.length)}),
        el("span", {}, el("b", {text: `emptied wallet${quiet.length === 1 ? "" : "s"}`}),
          el("span", {class: "muted", text: " · still linked, nothing left in them now"})),
        el("span", {class: "q-t", text: open ? "Hide" : "Show"}));
      g.addEventListener("click", () => { st.quietOpen = !open; draw(); });
      frag.append(g);
      if (open) quiet.forEach(put);
    }
    list.append(frag);
  }
  function openRow(a, scroll) {
    let r = rows.get(a);
    const s = D.ranked.find((x) => x.address === a);
    if (s && ORDER.indexOf(s.band) > ORDER.indexOf(st.show)) { st.show = s.band; draw(); r = rows.get(a); }
    if (s && dead(s) && !st.quietOpen) { st.quietOpen = true; draw(); r = rows.get(a); }
    if (!r || !r.isConnected) { st.q = ""; $("r-q").value = ""; draw(); r = rows.get(a); }
    if (!r) return;
    if (!r.classList.contains("open")) r._toggle();
    if (scroll) { r.scrollIntoView({behavior: reduce ? "auto" : "smooth", block: "center"}); r.classList.add("flash"); setTimeout(() => r.classList.remove("flash"), 1200); }
  }
  draw();
  if (others.length) {  // other KOLs: same rows (evidence, strength), in their own section
    $("r-others").hidden = false;
    $("r-others-sub").textContent = `${others.length} strongly or possibly linked`;
    others.forEach((s) => { const r = row(s); rows.set(s.address, r); $("r-others-rows").append(r); });
  }
  const first = mine[0]; if (first && first.band !== "weak") openRow(first.address, false);
  // folded extras
  const sa = D.service_accounts || [];
  $("m-svc-n").textContent = sa.length;
  if (!sa.length) $("m-svc").append(el("div", {class: "muted", text: "None found."}));
  else {
    const t = el("table", {class: "plain"}, el("tr", {}, ...["Deposit address", "Swept to", "Paid in by"].map((h) => el("th", {text: h}))));
    for (const x of sa) {
      const who = el("div");
      for (const s of x.senders || []) who.append(el("div", {}, s.wallet === D.target ? name : el("a", {class: "mono txs", href: acctUrl(s.wallet), ...ext, text: shortA(s.wallet)}), ` ×${s.n}`));
      t.append(el("tr", {}, el("td", {}, el("a", {class: "mono txs", href: acctUrl(x.address), ...ext, text: shortA(x.address)})),
        el("td", {}, el("a", {class: "mono txs", href: acctUrl(x.collector), ...ext, text: shortA(x.collector)}), el("div", {class: "muted", text: (x.collector_label || "").replace(" (verify)", "")})), el("td", {}, who)));
    }
    $("m-svc").append(el("div", {class: "tw"}, t));
  }
  const sl = D.service_like || [];
  $("m-sl-n").textContent = sl.length;
  if (!sl.length) $("m-sl").append(el("div", {class: "muted", text: "None found."}));
  sl.forEach((a) => $("m-sl").append(el("div", {}, el("a", {class: "mono txs", href: acctUrl(a), ...ext, text: a}))));
  for (const k of D.known_services || []) {  // named by Helius as a company or protocol account: left out
    $("m-sl").append(el("div", {}, el("a", {class: "mono txs", href: acctUrl(k.address), ...ext, text: shortA(k.address)}),
      el("span", {class: "muted", text: ` ${k.name || ""} · ${k.category || ""}`})));
  }
  $("m-sl-n").textContent = sl.length + (D.known_services || []).length;
  if (sl.length === 0 && (D.known_services || []).length) { const e = $("m-sl").querySelector(".muted"); if (e && e.textContent === "None found.") e.remove(); }
  const kv = $("m-kv"), kvr = (k, v) => kv.append(el("div", {text: k}), el("div", {text: v}));
  kvr("API calls", String(S.api_calls ?? "?"));
  if ((S.timings || {}).total != null) {
    kvr("Time", S.timings.total + " s");
    const T = S.timings, parts = [["History", T.target], ["Funding", T.funding_total], ["Transfers", T.direct], ["Destinations", T.sweeps],
      ["Matching trades", T.co_trading], ["Wallet activity", T.activity]].filter(([, v]) => v != null);
    if (parts.length) kvr("Time by step", parts.map(([k, v]) => `${k} ${v} s`).join(" · "));
  }
  kvr("Busy trader", S.busy ? "yes" : "no");
  if (S.scans && S.scans.length) S.scans.forEach((x, i) => kvr(i ? "" : "Scans", x));
  if (S.cache) kvr("Cache", `${S.cache.hit} reused, ${S.cache.topup} topped up, ${S.cache.miss} fetched`);
  if ((S.truncated || []).length) kvr("Limits hit", S.truncated.length + " (see the JSON report)");
}

// ---------- live lookup ----------
function pageLive() {
  const name = D.name || shortA(D.target);
  document.title = "Looking up " + name;
  $("l-name").textContent = D.name || shortA(D.target);
  $("l-addr").textContent = D.name ? "(" + shortA(D.target) + ")" : "";
  $("l-av").replaceWith(D.name || (D.profile && D.profile.avatar) ? avatar(D.profile, D.name, "lg") : avatar({plain: true}, null, "lg"));
  const map = new WalletMap($("livemap"), [], {labels: 7, rMin: 92, rMax: 215, name: D.name || "", addr: shortA(D.target),
    avatar: D.profile && D.profile.avatar});
  const feed = $("feed"), ctr = {checked: new Set(), drop: new Set(), band: new Map()};
  $("f-checks").addEventListener("change", (e) => feed.classList.toggle("hide-checks", !e.target.checked));
  let since = 0, misses = 0, done = false, shownProfile = !!(D.profile && (D.profile.avatar || D.profile.name));
  const setCtr = () => {
    $("c-checked").textContent = ctr.checked.size; $("c-drop").textContent = ctr.drop.size;
    let s = 0, p = 0; ctr.band.forEach((b) => { if (b === "s") s++; else if (b === "p") p++; });
    $("c-s").textContent = s; $("c-p").textContent = p;
  };
  function addRow(e) {
    const icon = {found: "+", evidence: "↗", drop: "✕", activity: "●", check: "·", note: "•"}[e.kind] || "•";
    const tx = el("span", {class: "fx"});
    if (e.a) tx.append(el("span", {class: "mono", title: e.a, text: shortA(e.a)}), " ");
    tx.append(e.text || "");
    if (e.promoted) tx.append(" ", el("span", {class: "up " + e.promoted, text: e.promoted === "s" ? "now strong" : "now possible"}));
    const r = el("div", {class: "fr " + e.kind}, el("span", {class: "ft", text: clock(e.t)}), el("span", {class: "fi", text: icon}), tx);
    if (e.a) { r.addEventListener("pointerenter", () => map.highlight(e.a)); r.addEventListener("pointerleave", () => map.highlight(null)); }
    feed.prepend(r); while (feed.children.length > 250) feed.lastChild.remove();
  }
  function onEvent(e) {
    if (e.a && e.kind !== "activity") ctr.checked.add(e.a);
    if (e.kind === "drop") { ctr.drop.add(e.a); map.drop(); }
    if ((e.kind === "found" || e.kind === "evidence") && e.point) {
      if (e.band !== "w") ctr.band.set(e.a, e.band); else ctr.band.delete(e.a);
      if (e.band !== "w" || map.byA.has(e.a)) map.upsert(e.point, {pulse: e.kind !== "found" || e.band !== "w"});
    }
    if (e.kind === "activity" && e.point && map.byA.has(e.a)) map.upsert(e.point);
    if (!e.quiet || e.promoted) addRow(e.quiet ? Object.assign({}, e, {text: "score settled"}) : e);
  }
  function steps(list) {
    const tl = $("l-steps");
    if (!tl.children.length) list.forEach((s) => tl.append(el("li", {"data-k": s.key}, el("span", {class: "ic"}), el("span", {class: "t", text: s.label}), el("span", {class: "s"}))));
    for (const s of list) {
      const li = tl.querySelector(`[data-k="${s.key}"]`); if (!li) continue;
      li.className = s.status;
      li.querySelector(".s").textContent = s.status === "skipped" ? (s.detail || "") : [s.detail, s.seconds != null && s.status === "done" ? clock(s.seconds) : null].filter(Boolean).join(" · ");
    }
  }
  async function poll() {
    if (done) return;
    try {
      const r = await fetch(D.progress + (D.progress.includes("?") ? "&" : "?") + "since=" + since, {cache: "no-store"});
      if (r.status === 401) { location.href = "/"; return; }
      const p = await r.json(); misses = 0;
      if (p.queued) {
        $("l-status").textContent = "Waiting in line";
        $("l-queue").hidden = false;
        $("l-queue").textContent = p.ahead ? `${p.ahead} lookup${p.ahead === 1 ? "" : "s"} ahead of this one. It starts automatically; you can leave this page open.` : "Starting…";
      } else $("l-queue").hidden = true;
      if (p.steps) steps(p.steps);
      if (p.profile && !shownProfile && (p.profile.name || p.profile.avatar)) {  // CabalSpy matched it mid-scan
        shownProfile = true;
        const nm = p.profile.name || D.name;
        if (nm) { $("l-name").textContent = nm; $("l-addr").textContent = "(" + shortA(D.target) + ")"; document.title = "Looking up " + nm; }
        const slot = document.querySelector(".who-h > :first-child");
        if (slot) slot.replaceWith(avatar(p.profile, nm, "lg"));
        map.setCenter(nm, p.profile.avatar);
      }
      (p.events || []).forEach(onEvent);
      if (p.seq != null) since = p.seq;
      setCtr();
      $("l-prog").style.width = Math.round((p.fraction || 0) * 100) + "%";
      if (!p.queued) $("l-clock").textContent = `${clock(p.elapsed || 0)} elapsed` + (p.eta_s != null && !p.done ? ` · about ${p.eta_s < 60 ? "a minute" : Math.round(p.eta_s / 60) + " min"} left` : "");
      if (p.error) { done = true; $("l-status").textContent = "Lookup failed"; $("l-dot").classList.add("off");
        $("l-failed").hidden = false; $("l-failed").textContent = "The lookup failed: " + p.error + ". It wasn't counted against your lookups."; return; }
      if (p.done) { done = true; $("l-status").textContent = p.cached ? "Saved report ready" : "Lookup complete"; $("l-dot").classList.add("off");
        $("l-done").hidden = false; setTimeout(() => location.reload(), reduce ? 400 : 2600); return; }
    } catch (_) { if (++misses > 8) { $("l-clock").textContent = "Lost contact with the server; retrying…"; } }
    setTimeout(poll, 1000);
  }
  $("l-see").addEventListener("click", () => location.reload());
  poll();
}

// ---------- home (beta app) and lists ----------
function kolCards(box, kols, emptyText) { kolGroupCards(box, groupByHandle(kols), emptyText); }
function kolGroupCards(box, groups, emptyText) {  // groups: [[wallet, ...], ...], already one per trader
  if (!groups.length) { box.append(el("div", {class: "empty", text: emptyText})); return; }
  for (const g of groups) {
    if (g.length > 1) { const c = traderCard(g); pnlLine(c, g); box.append(c); continue; }
    const k = g[0];
    const b = k.bands || {};
    const card = el("a", {class: "kol", href: "/w/" + encodeURIComponent(k.address)},
      el("div", {class: "kol-h"}, avatar(k, k.name), el("div", {}, el("b", {text: k.name || shortA(k.address)}),
        el("span", {class: "mono", text: k.handle ? "@" + k.handle : shortA(k.address)}))),
      el("div", {class: "nums"}, el("span", {class: "s"}, el("b", {text: b.likely ?? "–"}), "strong"), el("span", {class: "p"}, el("b", {text: b.possible ?? "–"}), "possible")));
    if (k.status === "error" || k.status === "skipped") card.append(el("div", {class: "st bad", text: "Last refresh failed"}));
    pnlLine(card, g); box.append(card);
  }
}
function pnlLine(card, g) {  // home, PnL sort: the 30-day realized PnL the cards are ordered by (a trader's total)
  if (!("pnl_usd" in g[0])) return;
  const v = g.map((r) => r.pnl_usd).filter((x) => x != null);
  if (!v.length) { card.append(el("div", {class: "kol-pnl muted", text: "No 30-day PnL"})); return; }
  const t = v.reduce((a, b) => a + b, 0);
  card.append(el("div", {class: "kol-pnl " + (t >= 0 ? "pu" : "pd"), text: (t < 0 ? "−" : "+") + usdShort(Math.abs(t)) + " PnL, 30 days"}));
}
// one card for a trader with several listed wallets: a line per wallet, each opening its own report
function traderCard(g) {
  const name = traderName(g), face = g.find((k) => k.avatar) || g[0];
  const head = el("button", {class: "kol-h kol-th", type: "button", title: "Open the trader view"}, avatar(face, name),
    el("div", {}, el("b", {text: name}), el("span", {class: "mono", text: "@" + g[0].handle + " · " + g.length + " wallets"})));
  head.addEventListener("click", () => { if (D.guest) location.href = "/w/" + encodeURIComponent(g[0].address); else traderView(g[0].handle); });
  const lines = g.map((k) => {
    const b = k.bands || {};
    return el("a", {class: "kol-w", href: "/w/" + encodeURIComponent(k.address), title: k.address},
      el("span", {class: "mono", text: shortA(k.address)}),
      el("span", {class: "kw-n"}, el("b", {class: "s", text: String(b.likely ?? "–")}), " strong ", el("b", {class: "p", text: String(b.possible ?? "–")}), " possible"),
      (k.status === "error" || k.status === "skipped") ? el("span", {class: "st bad", text: "Refresh failed"}) : null);
  });
  return el("div", {class: "kol grp"}, head, el("div", {class: "kol-ws"}, ...lines));
}
// signed out: what Watch and Refresh (and looking up a wallet) need, and the way in
function joinPrompt(kind, who) {
  const R = D.rookie || {lookups: 1, clusters: 2};
  const m = openModal(kind === "watch" ? `Watch ${who}` : kind === "refresh" ? "Refresh this report" : "Look up a wallet");
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
  m.body.append(el("p", {class: "modal-text", text: kind === "watch"
      ? `Sign up free to get an alert when ${who} and the wallets strongly linked to them trade the same token within minutes.`
      : kind === "refresh" ? "Sign up free to refresh reports and look up any wallet yourself."
      : "Sign up free to look up any wallet and see every wallet strongly linked to it on-chain."}),
    el("p", {class: "muted", text: `The free plan: ${plural(R.lookups, "lookup")} a day, every saved report, ${plural(R.clusters, "watched cluster")} with Telegram alerts. No card.`}));
  const later = el("button", {class: "btn ghost sm", type: "button", text: "Not now"});
  later.addEventListener("click", m.close);
  m.foot.append(later, el("a", {class: "btn primary sm", href: "/#signin", text: "Sign up free"}));
}
function pageMissing() {  // no public report here: a wallet nobody has scanned yet, or an old link that's gone
  const box = $("pm-card");
  if (D.address) {
    box.append(el("span", {class: "kicker", text: "Not scanned yet"}), el("h1", {text: "There's no report for this wallet yet."}),
      el("p", {}, el("span", {class: "mono", text: D.address})),
      el("p", {text: "Sign up free to look it up: you'll see every wallet strongly linked to it on-chain, with the transactions behind each link."}));
  } else box.append(el("span", {class: "kicker", text: "Report not found"}), el("h1", {text: "There's no report at this link."}),
    el("p", {text: "It may have been taken down."}));
  box.append(el("div", {class: "closing-cta"}, D.signed_in ? el("a", {class: "btn primary", href: "/", text: "Back to Lookup"})
    : el("a", {class: "btn primary", href: "/#signin", text: "Sign up free"}), el("a", {class: "btn ghost", href: "/", text: "Home"})));
}
function pager(box, P, go) {  // ← Prev  n of N  Next →
  box.textContent = ""; box.hidden = P.pages <= 1;
  if (P.pages <= 1) return;
  const prev = el("button", {class: "btn ghost sm", type: "button", text: "← Prev", disabled: P.page <= 1});
  const next = el("button", {class: "btn ghost sm", type: "button", text: "Next →", disabled: P.page >= P.pages});
  prev.addEventListener("click", () => go(P.page - 1)); next.addEventListener("click", () => go(P.page + 1));
  box.append(el("span", {class: "muted", text: `${P.total} in all`}), el("span", {class: "al-pg"}, prev, el("span", {class: "al-pg-n", text: `${P.page} of ${P.pages}`}), next));
}
// KOL cards a page at a time, with the sort pills (home and /kols; the server sorts, groups traders, then pages)
function kolBrowser(first, api) {
  const SORT_KEY = "utr.homeSort", sorts = ["strong", "pnl", "az"];
  let K = first || {groups: [], page: 1, pages: 1, total: 0, sort: "strong"};
  const pills = [...$("h-sort").querySelectorAll("button")];
  function draw() {
    const box = $("h-kols"); box.textContent = "";
    kolGroupCards(box, K.groups || [], "No KOL wallets yet.");
    pills.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.s === K.sort)));
    $("h-count").textContent = K.total ? `${K.total} trader${K.total === 1 ? "" : "s"}` : "";
    pager($("h-kols-pager"), K, (n) => load(K.sort, n, true));
  }
  async function load(sort, page, scroll) {
    try {
      const r = await fetch(`${api}?sort=${encodeURIComponent(sort)}&page=${page}`, {cache: "no-store"}); if (!r.ok) return;
      K = await r.json(); draw();
      if (scroll) $("h-sort").scrollIntoView({behavior: reduce ? "auto" : "smooth", block: "start"});
    } catch (_) {}
  }
  pills.forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.s === K.sort) return;
    try { localStorage.setItem(SORT_KEY, b.dataset.s); } catch (_) {}
    load(b.dataset.s, 1, false);
  }));
  draw();
  let want = null;
  try { want = localStorage.getItem(SORT_KEY); } catch (_) {}
  if (want && want !== K.sort && sorts.includes(want)) load(want, 1, false);  // the viewer's last choice
}
function pageKols() {  // every KOL with a report, for anyone (signed out: cards open the public reports)
  kolBrowser(D, "/api/kols/list");
  if (D.guest) $("kl-cta").hidden = false;
}
function pageHome() {
  $("h-name").textContent = D.name;
  $("h-left").textContent = D.left == null ? "Unlimited lookups." :
    `${D.left} of ${D.daily} new lookups left today (resets at midnight UTC). Saved reports are free to view.` + (D.queue ? ` ${D.queue} lookup${D.queue === 1 ? "" : "s"} running or waiting.` : "");
  wireSearch($("h-search"), $("h-addr"), $("h-err"));
  // KOL cards and saved wallets come a page at a time (the server sorts, groups traders, then pages)
  let S = D.saved || {saved: [], page: 1, pages: 1, total: 0};
  const homePager = pager;
  kolBrowser(D.kols, "/api/home/kols");
  function savedRow(r) {  // a saved wallet: opens its report; Remove drops the name (the report stays), with Undo
    const row = el("div", {class: "sv-row"});
    const rm = el("button", {class: "btn ghost sm sv-rm", type: "button", text: "Remove", title: "Remove from your saved wallets",
      "aria-label": "Remove " + r.name + " from your saved wallets"});
    const show = () => {
      row.textContent = "";
      row.append(el("a", {href: "/w/" + encodeURIComponent(r.address)},
        el("span", {class: "rc-who"}, avatar({plain: true}), el("span", {class: "rc-txt"}, el("b", {text: r.name}),
          el("span", {class: "mono", title: r.address, text: shortA(r.address)}))), el("span", {class: "muted", text: "Open →"})), rm);
    };
    rm.addEventListener("click", async () => {
      rm.disabled = true;
      try { await postJSON("/api/wallet/name", {address: r.address, name: ""}); }
      catch (e) { rm.disabled = false; rm.textContent = "Try again"; return; }
      savedCount(-1);
      const undo = el("button", {class: "btn ghost sm", type: "button", text: "Undo"});
      row.textContent = "";
      row.classList.add("sv-gone");
      row.append(el("span", {class: "muted", text: `Removed "${r.name}" from your saved wallets.`}), undo);
      undo.focus();
      undo.addEventListener("click", async () => {
        undo.disabled = true;
        try { await postJSON("/api/wallet/name", {address: r.address, name: r.name}); }
        catch (e) { undo.disabled = false; return; }
        savedCount(1); row.classList.remove("sv-gone"); rm.disabled = false; show(); rm.focus();
      });
    });
    show();
    return row;
  }
  function drawSaved() {  // wallets the tester named on their results pages
    const sb = $("h-saved"); sb.textContent = "";
    $("h-saved-h").hidden = sb.hidden = !S.total;
    for (const r of S.saved || []) sb.append(savedRow(r));
    homePager($("h-saved-pager"), S, savedGo);
  }
  async function savedGo(n) {
    try {
      const r = await fetch("/api/home/saved?page=" + n, {cache: "no-store"}); if (!r.ok) return;
      S = await r.json(); drawSaved(); $("h-saved-h").scrollIntoView({behavior: reduce ? "auto" : "smooth", block: "start"});
    } catch (_) {}
  }
  function savedCount(d) { S.total += d; homePager($("h-saved-pager"), S, savedGo); }
  drawSaved();
  const rb = $("h-recent");
  if (!D.recent.length) rb.append(el("div", {class: "empty", text: "Nothing yet. Paste a wallet above."}));
  for (const r of D.recent) {
    const who = el("span", {class: "rc-who"}, r.name ? avatar(r, r.name) : avatar({plain: true}),
      el("span", {class: "rc-txt"}, r.name ? el("b", {text: r.name, title: r.mine ? "Your name for this wallet (only you see it)" : null}) : null,
        el("span", {class: "mono", title: r.address, text: shortA(r.address)})));
    rb.append(el("a", {href: "/w/" + encodeURIComponent(r.address)}, who, el("span", {class: "muted", text: new Date(r.ts * 1000).toLocaleString()})));
  }
}
function pageList() {
  const t = D.totals || {};
  $("ls-sub").textContent = `${t.wallets || D.wallets.length} wallets` + (D.finished_at ? " · refreshed " + new Date(D.finished_at * 1000).toLocaleString() : "");
  kolCards($("ls-kols"), (D.wallets || []).filter((w) => w.file), "No reports in this folder.");
}
function pageNotYet() {
  $("n-addr").textContent = D.address; $("n-solscan").href = acctUrl(D.address);
  const who = D.who || {};
  if (who.name) {  // a known KOL: their name and picture, so a name search lands somewhere recognisable
    const w = $("n-who"); w.hidden = false;
    w.append(avatar(who, who.name), el("span", {}, el("b", {text: who.name}), who.handle ? el("a", {class: "muted n-x", href: "https://x.com/" + encodeURIComponent(who.handle), ...ext, title: "Open on X", text: "@" + who.handle + " ↗"}) : null));
    $("n-h1").textContent = `Look up ${who.name}?`; $("n-go").textContent = `Look up ${who.name}`;
  }
  $("n-msg").textContent = (D.failed ? `The last lookup failed (${D.failed}); it wasn't counted. ` : "No report for this wallet yet. ") +
    "A lookup takes 1 to 4 minutes, and you can watch every step." + (D.left == null ? "" : ` It uses 1 of your ${D.left} lookups left today.`);
  const go = $("n-go"); if (D.left === 0) go.disabled = true;
  go.addEventListener("click", async () => { go.disabled = true; $("n-err").textContent = "";
    try { await postLookup(D.address, false); location.reload(); } catch (e) { if (notWalletNote($("n-err"), e)) go.hidden = true; else $("n-err").textContent = e.message; go.disabled = false; } });
}
function kolWall(faces, count) {
  // A rug woven from KOL faces: tilted, drifting, dimmed; one at a time is "matched" (lit, with its name)
  if (faces.length < 20) return;
  const sec = $("kolwall"), rug = $("kw-rug"), tag = $("kw-tag");
  sec.hidden = false;
  if (count) $("kw-count").textContent = String(count).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const cells = [];
  const fill = () => {
    for (let i = 0; i < 112; i++) {
      const f = faces[i % faces.length];
      const c = el("div", {class: "f", title: f.name});
      c.append(el("img", {src: f.src || "/face/" + f.n, alt: "", loading: "lazy", decoding: "async", width: 74, height: 74}));
      c._name = f.name; rug.append(c); cells.push(c);
    }
  };
  // only load the pictures once the section is near the screen
  const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { io.disconnect(); fill(); if (!reduce) loop(); } }, {rootMargin: "300px"});
  io.observe(sec);
  let lit = null;
  function loop() {
    const stage = sec.querySelector(".kw-stage").getBoundingClientRect();
    // margins scale with the stage so phones (about 375px wide) still have faces to light up
    const mx = Math.min(120, stage.width * .14), my = Math.min(60, stage.height * .15);
    const visible = cells.filter((c) => { const r = c.getBoundingClientRect(); return r.top > stage.top + my && r.bottom < stage.bottom - my && r.left > stage.left + mx && r.right < stage.right - mx; });
    if (lit) lit.classList.remove("lit");
    if (visible.length && document.visibilityState === "visible") {
      lit = visible[Math.floor(Math.random() * visible.length)];
      lit.classList.add("lit");
      const r = lit.getBoundingClientRect();
      tag.textContent = ""; tag.append(el("i"), el("span", {text: "Matched"}), el("em", {text: "\u00b7 " + lit._name}));
      tag.style.top = (r.top - stage.top + r.height / 2 - 16) + "px";
      tag.hidden = false;
      // the tag sits right of the face, or left of it when that would run off the screen
      const tw = tag.offsetWidth, right = r.right - stage.left + 10, left = r.left - stage.left - 10 - tw;
      tag.style.left = Math.max(4, right + tw <= stage.width - 4 ? right : left >= 4 ? left : stage.width - 4 - tw) + "px";
    } else tag.hidden = true;
    setTimeout(loop, 1700);
  }
}
function pageLanding() {
  startDust($("dust"));
  const commas = (n) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  if (D.tx_count) $("txcount").textContent = commas(D.tx_count); else $("txstat").hidden = true;  // live from the cache

  // never show a code left over from before (signed out, back button, browser autofill): the field starts empty
  const code = $("lg-code");
  const invited = location.hash.startsWith("#code=") ? decodeURIComponent(location.hash.slice(6)).trim() : "";
  if (invited && code && !D.error) {  // the Sign in button in the invite message: sign straight in
    history.replaceState(null, "", "/");
    code.value = invited; $("lg-form").submit(); return;
  }
  // no invite-code box any more: only the one-tap /#code= links from old invite messages use the hidden form
  if (D.error) $("su-err").textContent = D.error === "That invite code isn't valid." ? "That sign-in link isn't valid any more. Sign up below." : D.error;
  signUp(D.signup || {});
  // the "Sign in" button in the code email: /#mail=<one-time token>; posted here, so a link a mail scanner only
  // fetches signs nobody in
  // Telegram Login's way back: /#tgAuthResult=<base64 JSON of the signed fields> ("false" when they said no)
  if (location.hash.startsWith("#tgAuthResult=")) {
    const raw = location.hash.slice(14);
    history.replaceState(null, "", "/");
    let auth = null;
    try { const b = raw.replace(/-/g, "+").replace(/_/g, "/"); auth = JSON.parse(decodeURIComponent(escape(atob(b + "===".slice((b.length + 3) % 4))))); } catch (_) {}
    if (!auth || typeof auth !== "object") $("su-err").textContent = "Telegram sign-in was cancelled. Tap Continue with Telegram to try again.";
    else {
      $("su-wait").hidden = false; $("su-wait").textContent = "Signing you in…";
      postJSON("/api/signup/telegram/login", {auth}).then(() => { location.href = "/"; })
        .catch((e) => { $("su-wait").hidden = true; $("su-err").textContent = e.message; });
    }
  }
  const mailTok = location.hash.startsWith("#mail=") ? location.hash.slice(6) : "";
  if (mailTok) {
    history.replaceState(null, "", "/");
    $("su-wait").hidden = false; $("su-wait").textContent = "Signing you in…";
    postJSON("/api/signup/email/link", {token: mailTok}).then(() => { location.href = "/"; })
      .catch((e) => { $("su-wait").hidden = true; $("su-err").textContent = e.message; });
  }
  // the landing page always reads as plain undertherug.io: section links scroll without adding #how etc., and the
  // address bar drops /login (where sign-out and a wrong code land) and any old #section
  if (location.pathname !== "/" || location.hash) history.replaceState(null, "", "/" + location.search);
  document.querySelectorAll('a[href^="#"]').forEach((a) => a.addEventListener("click", (e) => {
    const t = document.getElementById(a.getAttribute("href").slice(1));
    if (!t) return;
    e.preventDefault();
    t.scrollIntoView({behavior: reduce ? "auto" : "smooth", block: "start"});
    if (t.id === "signin") setTimeout(() => { const f = $("su-email").hidden ? null : $("su-mail"); if (f) f.focus({preventScroll: true}); }, reduce ? 0 : 450);
  }));
  kolWall(D.faces || [], D.kol_count);
  const pts = D.demo || [];
  if (pts.length) {
    const sc = D.showcase;  // a named KOL's own lookup (UTR_SHOWCASE); linked wallets stay anonymous dots
    new WalletMap($("heromap"), pts, {labels: 0, tips: false, hideAddr: true, rMin: 118, rMax: 250,
      keepOut: [[195, 228, 110, 56], [-205, -252, 100, 26]],  // the "A real lookup" card and the legend
      name: sc ? sc.name : "A Top KOL", addr: "",
      avatar: sc && sc.avatar, anon: !!(sc && sc.anon), photo: sc && sc.photo});
    if (sc) {
      const t = $("hm-title"); t.textContent = "";
      t.append(avatar(sc, sc.name), el("span", {}, el("span", {class: "hm-name", text: sc.name}), el("span", {class: "hm-sub", text: "a real lookup"})));
      $("heromap").setAttribute("aria-label", `Wallets strongly linked on-chain to ${sc.name}`);
    }
    $("hm-s").textContent = D.demo_counts.likely; $("hm-p").textContent = D.demo_counts.possible; $("hm-n").textContent = D.demo_counts.n;
  } else $("heromapwrap").hidden = true;
}

// open sign-up on the landing page: Telegram (the alerts bot signs the page in) or a 6-digit code by email
function signUp(opt) {
  const tg = $("su-tg"), mail = $("su-email"), codeF = $("su-code"), err = $("su-err"), wait = $("su-wait");
  tg.hidden = !opt.telegram; mail.hidden = !opt.email; $("su-or").hidden = !(opt.telegram && opt.email);
  if (!opt.telegram && !opt.email) {  // nothing to sign up with here (no bot / no mail server): invite codes only
    $("su-fine").textContent = "Sign-up is paused right now. Try again later."; return;
  }
  const fail = (m) => { err.textContent = m || ""; };
  let poll = null;
  tg.addEventListener("click", async () => {
    fail(); clearInterval(poll);
    if (opt.tg_login) {  // Telegram Login: this same tab goes to Telegram and comes back signed in (#tgAuthResult=)
      tg.disabled = true; location.href = opt.tg_login; return;
    }
    const win = window.open("", "_blank");  // opened in the click, so it isn't blocked; pointed at the bot below
    tg.disabled = true;
    try {
      const st = await postJSON("/api/signup/telegram", {});
      if (win) win.location = st.url; else location.href = st.url;
      wait.hidden = false; wait.textContent = "";
      wait.append(el("span", {class: "live-dot"}), el("span", {text: "Press Start in Telegram. This page signs you in by itself."}),
        el("a", {class: "txs", href: st.url, target: "_blank", rel: "noopener", text: "Open Telegram again"}));
      let n = 0;
      poll = setInterval(async () => {
        if (++n > 300) { clearInterval(poll); wait.hidden = true; tg.disabled = false; return fail("That link expired. Tap Continue with Telegram again."); }
        try {
          const r = await fetch("/api/signup/telegram/poll", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({id: st.id, secret: st.secret})});
          const b = await r.json().catch(() => ({}));
          if (b.status === "ready") {  // done: close the t.me tab this page opened, so only one UnderTheRug tab is left
            clearInterval(poll); try { if (win && !win.closed) win.close(); } catch (_) {}
            location.href = "/";
          }
          else if (b.status !== "pending") { clearInterval(poll); wait.hidden = true; tg.disabled = false; fail(b.error || "That link expired. Tap Continue with Telegram again."); }
        } catch (_) {}
      }, 2000);
    } catch (e) { if (win) win.close(); tg.disabled = false; fail(e.message); }
  });
  let email = "";
  mail.addEventListener("submit", async (e) => {
    e.preventDefault(); fail();
    const v = $("su-mail").value.trim();
    if (!v) { $("su-mail").focus(); return fail("Enter your email."); }
    $("su-send").disabled = true;
    try {
      const st = await postJSON("/api/signup/email", {email: v});
      email = st.email; mail.hidden = true; codeF.hidden = false; wait.hidden = false; wait.textContent = "";
      const other = el("button", {class: "link", type: "button", text: "Use another email"});
      other.addEventListener("click", () => { codeF.hidden = true; wait.hidden = true; mail.hidden = false; fail(); $("su-mail").focus(); });
      wait.append(el("span", {text: `We sent a 6-digit code to ${email}. It works for 10 minutes.`}), other);
      $("su-otp").value = ""; $("su-otp").focus();
    } catch (e2) { fail(e2.message); }
    $("su-send").disabled = false;
  });
  codeF.addEventListener("submit", async (e) => {
    e.preventDefault(); fail();
    $("su-verify").disabled = true;
    try { await postJSON("/api/signup/email/verify", {email, code: $("su-otp").value}); location.href = "/"; }
    catch (e2) { fail(e2.message); $("su-verify").disabled = false; }
  });
  $("su-otp").addEventListener("input", (e) => { const f = e.target; f.value = f.value.replace(/\D/g, "").slice(0, 6); if (f.value.length === 6) codeF.requestSubmit(); });
}

function pageLabel() {
  // owner-only, local: label each ranked wallet linked / not linked / unsure (saved by `utr label`)
  const KIND = {linked: "Linked", not_linked: "Not linked", unsure: "Unsure"};
  const KEY = {y: "linked", n: "not_linked", u: "unsure"};
  const labels = D.labels || {};
  const st = {lk: 0, todo: false, band: "all", focus: 0};
  const lks = D.lookups || [];
  const lab = (t, a) => ((labels[t] || {})[a] || null);
  const total = () => lks.reduce((n, lk) => n + lk.wallets.length, 0);
  const done = () => lks.reduce((n, lk) => n + lk.wallets.filter((w) => lab(lk.target, w.address)).length, 0);
  const tabs = $("lb-tabs");
  lks.forEach((lk, i) => {
    const b = el("button", {type: "button", role: "tab"}, lk.profile && lk.profile.avatar ? avatar(lk.profile, lk.name, "xs") : null,
      el("span", {text: (lk.name || shortA(lk.target))}), el("em", {class: "lb-n"}));
    b.addEventListener("click", () => { st.lk = i; st.focus = 0; draw(); });
    tabs.append(b);
  });
  const bandSeg = $("lb-band");
  for (const [k, t] of [["all", "All"], ["likely", "Strong"], ["possible", "Possible"]]) {
    const b = el("button", {type: "button", "data-b": k, text: t});
    b.addEventListener("click", () => { st.band = k; st.focus = 0; draw(); });
    bandSeg.append(b);
  }
  $("lb-todo").addEventListener("change", (e) => { st.todo = e.target.checked; st.focus = 0; draw(); });
  let shown = [];
  async function save(lk, w, label, note) {
    const prev = lab(lk.target, w.address);
    const body = {target: lk.target, address: w.address, label, note: note != null ? note : (prev && prev.note) || ""};
    const card = document.getElementById("lb-" + w.address);
    try {
      const r = await fetch("/api/label", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
      const b = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(b.error || "HTTP " + r.status);
      labels[lk.target] = labels[lk.target] || {};
      if (b.row) labels[lk.target][w.address] = b.row; else delete labels[lk.target][w.address];
      if (card) paint(card, lk, w);
      counts();
    } catch (e) { if (card) card.querySelector(".lb-err").textContent = "Not saved: " + e.message; }
  }
  function paint(card, lk, w) {
    const l = lab(lk.target, w.address);
    card.dataset.label = l ? l.label : "";
    card.querySelectorAll(".lb-btns button[data-k]").forEach((b) => b.setAttribute("aria-pressed", !!l && b.dataset.k === l.label));
    card.querySelector(".lb-err").textContent = "";
    const note = card.querySelector(".lb-note");  // a note belongs to a label: pick one first
    note.disabled = !l; note.placeholder = l ? "Note (optional)" : "Label it first, then add a note";
  }
  function card(lk, w, i) {
    const p = w.plain || {signals: []}, a = w.activity || {};
    const ev = el("div", {class: "lb-ev"});
    for (const g of p.signals) {
      const sigs = g.sigs || [];
      ev.append(el("div", {class: "lb-sig"}, el("b", {text: g.title}), el("span", {class: g.points < 0 ? "neg" : "pts", text: (g.points > 0 ? "+" : "") + Math.round(g.points)}),
        el("p", {text: g.sentence}), el("span", {class: "lb-txs"}, ...sigs.slice(0, 4).map((x, j) => el("a", {href: txUrl(x), ...ext, title: x, text: j ? "tx " + (j + 1) : "tx 1 ↗"})),
          sigs.length > 4 ? el("span", {class: "muted", text: `+${sigs.length - 4}`}) : null)));
    }
    const facts = [a.label || "unknown", a.days_since_last != null ? "last seen " + ago(a.days_since_last) : null,
      a.volume_sol_recent ? fmtSol(a.volume_sol_recent) + " SOL traded (30 d)" : null, a.balance_usd != null ? "holds " + (a.balance_usd < 1 ? "under $1" : usd(a.balance_usd)) : null].filter(Boolean);
    const btns = el("div", {class: "lb-btns"});
    for (const k of D.label_kinds) {
      const b = el("button", {type: "button", class: "btn sm lb-" + k, "data-k": k, "aria-pressed": "false"}, KIND[k], el("kbd", {text: Object.keys(KEY).find((x) => KEY[x] === k).toUpperCase()}));
      b.addEventListener("click", () => { const l = lab(lk.target, w.address); save(lk, w, l && l.label === k ? null : k); });
      btns.append(b);
    }
    const prev = lab(lk.target, w.address);
    const note = el("input", {class: "field lb-note", placeholder: "Note (optional)", maxlength: 500, value: prev ? prev.note || "" : ""});
    note.addEventListener("change", () => { const l = lab(lk.target, w.address); if (l) save(lk, w, l.label, note.value); });
    note.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === "Escape") note.blur(); e.stopPropagation(); });
    const c = el("article", {class: "lb-card", id: "lb-" + w.address, tabindex: "-1"},
      el("div", {class: "lb-head"}, el("span", {class: "lb-rank", text: "#" + w.rank}),
        el("a", {class: "mono", href: acctUrl(w.address), ...ext, title: w.address, text: w.address}),
        w.kol ? el("span", {class: "kolchip", text: w.kol.name}) : null,
        el("span", {class: "strength " + BANDCLS[w.band]}, BANDTXT[w.band] + " · " + Math.round(w.score), bars(w.band, w.score))),
      el("div", {class: "lb-facts muted", text: facts.join(" · ")}),
      w.truth ? el("div", {class: "lb-truth", text: "Truth file says: " + KIND[w.truth]}) : null,
      w.identity ? el("div", {class: "lb-truth lb-id", text: `Helius: ${w.identity.name || "?"} (${w.identity.category || w.identity.type})` +
        ((w.identity.tags || []).length ? " · " + w.identity.tags.join(", ") : "")}) : null,
      ev, el("div", {class: "lb-foot"}, btns, note), el("div", {class: "err lb-err", role: "alert"}));
    c.addEventListener("click", (e) => { if (e.target.closest("a,button,input")) return; st.focus = i; focusCard(false); });
    paint(c, lk, w);
    return c;
  }
  function counts() {
    [...tabs.children].forEach((b, i) => { const lk = lks[i]; const n = lk.wallets.filter((w) => lab(lk.target, w.address)).length;
      b.querySelector(".lb-n").textContent = ` ${n}/${lk.wallets.length}`; b.setAttribute("aria-selected", i === st.lk); });
    const t = total(), d = done();
    $("lb-count").textContent = `${d} of ${t} labelled`;
    $("lb-prog").style.width = (t ? 100 * d / t : 0) + "%";
  }
  function draw() {
    const lk = lks[st.lk];
    [...bandSeg.children].forEach((b) => b.setAttribute("aria-pressed", b.dataset.b === st.band));
    shown = lk.wallets.filter((w) => (st.band === "all" || w.band === st.band) && !(st.todo && lab(lk.target, w.address)));
    const list = $("lb-list"); list.textContent = "";
    if (!shown.length) list.append(el("div", {class: "empty", text: st.todo ? "Everything here is labelled." : "No wallets in this band."}));
    shown.forEach((w, i) => list.append(card(lk, w, i)));
    counts();
    focusCard(false);
  }
  function focusCard(scroll) {
    st.focus = Math.max(0, Math.min(st.focus, shown.length - 1));
    document.querySelectorAll(".lb-card.on").forEach((c) => c.classList.remove("on"));
    const w = shown[st.focus]; if (!w) return;
    const c = document.getElementById("lb-" + w.address); c.classList.add("on");
    if (scroll) c.scrollIntoView({block: "center", behavior: reduce ? "auto" : "smooth"});
  }
  document.addEventListener("keydown", (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey || e.target.closest("textarea, input:not([type=checkbox])")) return;
    const k = e.key.toLowerCase(), lk = lks[st.lk], w = shown[st.focus];
    if (k === "j" || k === "arrowdown") { e.preventDefault(); st.focus++; focusCard(true); }
    else if (k === "k" || k === "arrowup") { e.preventDefault(); st.focus--; focusCard(true); }
    else if (KEY[k] && w) {
      e.preventDefault();
      save(lk, w, KEY[k]).then(() => { if (!st.todo) { st.focus++; focusCard(true); } else { const keep = st.focus; draw(); st.focus = keep; focusCard(true); } });
    }
    else if (k === "o" && w) window.open(acctUrl(w.address), "_blank", "noopener");
  });
  draw();
}
// controls: a switch (on/off), a stepper (− n +) and pills (pick one). Each has .value and fires "change".
const fire = (n) => n.dispatchEvent(new Event("change"));
function sw(on, label) {
  const b = el("button", {class: "sw", type: "button", role: "switch", "aria-checked": on ? "true" : "false", "aria-label": label});
  Object.defineProperty(b, "value", {get: () => b.getAttribute("aria-checked") === "true"});
  b.addEventListener("click", () => { b.setAttribute("aria-checked", b.value ? "false" : "true"); fire(b); });
  return b;
}
function stepper(val, min, max, label) {
  let v = val;
  const out = el("output", {class: "step-v", text: String(v)});
  const less = el("button", {class: "step-b", type: "button", "aria-label": "Fewer " + label, text: "−"});
  const more = el("button", {class: "step-b", type: "button", "aria-label": "More " + label, text: "+"});
  const box = el("span", {class: "step", role: "group", "aria-label": label}, less, out, more);
  const set = (n) => { v = Math.min(max, Math.max(min, n)); out.textContent = String(v); less.disabled = v <= min; more.disabled = v >= max; };
  less.addEventListener("click", () => { set(v - 1); fire(box); });
  more.addEventListener("click", () => { set(v + 1); fire(box); });
  Object.defineProperty(box, "value", {get: () => v}); set(v);
  return box;
}
// a dollar amount typed freely: "250k", "1.5m", "$2,000,000"; empty or 0 = off. Invalid input goes back to the last value.
const parseUsd = (t) => {
  const m = String(t).trim().toLowerCase().replace(/[$,\s]/g, "").match(/^(\d+(?:\.\d+)?|\.\d+)?([kmb])?$/);
  if (!m || (!m[1] && m[2])) return null;
  return Math.round((m[1] ? +m[1] : 0) * ({k: 1e3, m: 1e6, b: 1e9}[m[2]] || 1));
};
const usdInput = (x) => !x ? "" : x >= 1e9 && x % 1e7 === 0 ? +(x / 1e9).toFixed(2) + "B" : x >= 1e6 && x % 1e4 === 0 ? +(x / 1e6).toFixed(2) + "M"
  : x >= 1e3 && x % 10 === 0 ? +(x / 1e3).toFixed(2) + "k" : String(x);
function amountField(cur, max, label) {
  let v = cur || 0;
  const inp = el("input", {class: "amt-in", type: "text", inputmode: "decimal", placeholder: "Off", spellcheck: "false",
    autocomplete: "off", "aria-label": label, value: usdInput(v)});
  const box = el("span", {class: "amt"}, el("span", {class: "amt-cur", "aria-hidden": "true", text: "$"}), inp);
  inp.addEventListener("change", (e) => {
    const n = parseUsd(inp.value);
    if (n === null || n > max) { e.stopPropagation(); inp.setAttribute("aria-invalid", "true"); inp.title = `A dollar amount up to $${usdInput(max)}, like 250k or 1.5M. Empty = off.`; inp.value = usdInput(v); return; }
    inp.removeAttribute("aria-invalid"); inp.title = ""; inp.value = usdInput(n);
    if (n === v) { e.stopPropagation(); return; }
    v = n;  // the change event carries on to the box's listeners, which read the new value
  });
  inp.addEventListener("keydown", (e) => { if (e.key === "Enter") inp.blur(); });
  Object.defineProperty(box, "value", {get: () => v});
  return box;
}
function pills(vals, cur, fmt, label) {
  let v = vals.includes(cur) ? cur : vals[0];
  const box = el("span", {class: "seg pills", role: "group", "aria-label": label});
  for (const x of vals) {
    const b = el("button", {type: "button", "aria-pressed": x === v ? "true" : "false", text: fmt(x)});
    b.addEventListener("click", () => { if (x === v) return; v = x; box.querySelectorAll("button").forEach((y) => y.setAttribute("aria-pressed", y === b ? "true" : "false")); fire(box); });
    box.append(b);
  }
  Object.defineProperty(box, "value", {get: () => v});
  return box;
}
function pageAlerts() {
  const ago2 = (ts) => { const t = Date.now() / 1000 - ts; return t < 90 ? "just now" : t < 3600 ? Math.round(t / 60) + " min ago" : t < 172800 ? Math.round(t / 3600) + " h ago" : Math.round(t / 86400) + " days ago"; };
  // Telegram. After Connect, the page watches for the link to land and flips to "connected" by itself.
  const box = $("al-tg");
  function drawTg(tg) {
    box.textContent = "";
    if (!tg.configured) { box.append(el("b", {text: "Telegram"}), el("span", {class: "muted", text: " · The bot is coming online soon. Every alert also shows on this page."})); return; }
    if (tg.linked) {
      const off = el("button", {class: "btn ghost sm", type: "button", text: "Disconnect"});
      off.addEventListener("click", async () => { off.disabled = true; try { await postJSON("/api/telegram/unlink"); drawTg({...tg, linked: false}); } catch (e) { off.textContent = e.message; off.disabled = false; } });
      const test = el("button", {class: "btn ghost sm", type: "button", text: "Send a test"});
      const tmsg = el("span", {class: "muted al-tg-msg"});
      test.addEventListener("click", async () => {
        test.disabled = true; tmsg.textContent = "Sending…";
        try { await postJSON("/api/telegram/test"); tmsg.textContent = "Sent. Check your chat with the bot."; }
        catch (e) { tmsg.textContent = e.message; }
        setTimeout(() => { test.disabled = false; }, 5000);
      });
      box.append(el("span", {class: "al-dot"}), el("b", {text: "Telegram connected"}), el("span", {class: "muted", text: " · alerts arrive in your chat with the bot."}),
        el("span", {class: "al-tg-btns"}, test, off), tmsg);
      return;
    }
    const on = el("button", {class: "btn primary sm", type: "button", text: "Connect Telegram"});
    const msg = el("span", {class: "muted al-tg-msg"});
    on.addEventListener("click", async () => {
      on.disabled = true;
      try {
        const out = await postJSON("/api/telegram/link");
        window.open(out.url, "_blank", "noopener");
        msg.textContent = "";
        msg.append("Tap Start in Telegram. This updates by itself. ", el("a", {href: out.url, target: "_blank", rel: "noopener", text: "Open the bot again ↗"}));
        waitForLink(Date.now() + 15 * 60000);
      } catch (e) { msg.textContent = e.message; }
      on.disabled = false;
    });
    box.append(el("b", {text: "Get alerts on Telegram"}), el("span", {class: "muted", text: " · one tap, no phone number shared with us."}), on, msg);
  }
  let tgTimer = null;
  function waitForLink(until) {
    clearTimeout(tgTimer);
    tgTimer = setTimeout(async () => {
      try { const r = await fetch("/api/alerts", {cache: "no-store"}); const d = r.ok ? await r.json() : {};
        if (d.telegram && d.telegram.linked) { drawTg(d.telegram); return; } } catch (_) {}
      if (Date.now() < until) waitForLink(until);
    }, 2000);
  }
  drawTg(D.telegram);
  // add a KOL (new cluster, or into one): the side wallets come from its saved report, on the server
  const lookupLink = (msgEl, e) => { msgEl.textContent = e.message + " ";
    if (e.lookup) msgEl.append(el("a", {href: e.lookup, text: "Look it up →"})); };
  const addKol = async (addr, into, msgEl, auto) => {
    msgEl.textContent = "Adding…";
    try { await postJSON("/api/clusters", into ? {target: addr, into} : {target: addr, auto_add: auto}); location.reload(); }
    catch (e) { lookupLink(msgEl, e); }
  };
  const C = D.clusters || [];
  const full = D.limit != null && C.length >= D.limit;
  const optRow = (title, sub, ctl, tip) => el("div", {class: "opt", title: tip || null},
    el("span", {class: "opt-t"}, el("b", {text: title}), sub ? el("span", {class: "muted", text: sub}) : null), ctl);
  const MEME_TIP = "Launchpad tokens (pump.fun, bonk.fun, Bags...) and anything under 30 days old or $20M market cap. Skips stablecoins, staked SOL and big established tokens.";
  const mcapLabel = (x) => "$" + usdInput(x);
  const MCAP_TIP = "Judged on the market cap the wallets traded at (from their own SOL and token amounts), else the last known figure. A brand-new token with no figure yet still alerts.";
  // the rule settings, shared by the cluster cards and the New cluster popup
  function ruleControls(r) {
    const c = {mw: stepper(r.min_wallets, 1, 5, "wallets"), win: pills([5, 10, 15, 30, 60], r.window_min, (x) => x + "m", "Window in minutes"),
      minSol: pills([0, 0.1, 0.5, 1, 5], r.min_sol, (x) => x ? x + " SOL" : "Any", "Minimum trade"),
      minMcap: amountField(r.min_mcap, 1e9, "Minimum market cap in US dollars"),
      meme: sw(r.meme_only, "Memecoins only"), sells: sw(r.sells, "Sell alerts"), auto: sw(r.auto_add, "Auto-add funded wallets")};
    c.value = () => ({min_wallets: c.mw.value, window_min: c.win.value, min_sol: c.minSol.value, min_mcap: c.minMcap.value, meme_only: c.meme.value, sells: c.sells.value, auto_add: c.auto.value});
    c.rows = () => [optRow("Wallets", "How many have to trade the same token", c.mw), optRow("Within", "Minutes between the first and last trade", c.win),
      optRow("Minimum trade", "Smaller trades are ignored", c.minSol),
      optRow("Minimum market cap", "Skip tokens traded below it. Any amount, like 75k or 1.2M; empty = off", c.minMcap, MCAP_TIP), optRow("Memecoins only", "Launchpad tokens, or under 30 days / $20M", c.meme, MEME_TIP),
      optRow("Sell alerts", "Also alert when they sell together", c.sells), optRow("Auto-add funded wallets", "New wallets its KOLs fund join the cluster", c.auto)];
    c.all = [c.mw, c.win, c.minSol, c.minMcap, c.meme, c.sells, c.auto];
    return c;
  }
  const ruleText = (r) => `${r.min_wallets}+ wallet${r.min_wallets === 1 ? "" : "s"} within ${r.window_min} min` +
    (r.min_sol ? ` · ${r.min_sol}+ SOL` : "") + (r.min_mcap ? ` · ${mcapLabel(r.min_mcap)}+ mcap` : "") + (r.meme_only ? " · memecoins" : " · any token") + (r.sells ? " · buys and sells" : "") + (r.auto_add ? " · auto-add on" : "");
  const advanced = (rows, open) => el("details", {class: "adv", open: open ? true : null}, el("summary", {text: "Advanced"}), el("div", {class: "adv-b"}, ...rows));
  const DEFAULT_RULE = {min_wallets: 2, window_min: 15, min_sol: 0.1, min_mcap: 0, meme_only: true, sells: false, auto_add: true};
  const newBtn = $("al-new-btn");
  if (full) { newBtn.disabled = true; newBtn.title = `You're watching ${D.limit} clusters. Remove one, or add KOLs to an existing cluster.`; }
  newBtn.addEventListener("click", newClusterModal);
  // New cluster popup: name it, pick KOLs / wallets (a KOL with a saved report can bring its strong side wallets); rule under Advanced
  function newClusterModal() {
    const m = openModal("New cluster", {wide: true});
    const name = el("input", {class: "field", placeholder: "Name it, e.g. Whales I follow (optional)", maxlength: 40, "aria-label": "Cluster name"});
    const q = el("input", {class: "field", placeholder: "Add a KOL by name, or paste any wallet address", spellcheck: "false", "aria-label": "Add a KOL or wallet"});
    const qf = el("form", {class: "m-search", role: "search", autocomplete: "off"}, q);
    const qerr = el("div", {class: "err", role: "alert"});
    const list = el("div", {class: "m-picks"});
    const picks = new Map();
    const rule = ruleControls(DEFAULT_RULE), sound = sw(true, "Sound");
    const ruleSum = el("span", {class: "muted m-rule", text: ruleText(DEFAULT_RULE)});
    rule.all.forEach((x) => x.addEventListener("change", () => { ruleSum.textContent = ruleText(rule.value()); }));
    const summary = el("span", {class: "muted"});
    const cancel = el("button", {class: "btn ghost sm", type: "button", text: "Cancel"});
    const create = el("button", {class: "btn primary sm", type: "button", text: "Create cluster", disabled: true});
    function render() {
      list.textContent = "";
      if (!picks.size) list.append(el("div", {class: "m-empty muted", text: "Nothing added yet. Search for a KOL or paste a wallet address above."}));
      let n = 0;
      for (const [a, it] of picks) {
        const p = it.p; n += 1 + (p.report && it.side.value ? p.side : 0);
        const rm = el("button", {class: "al-x", type: "button", "aria-label": `Remove ${p.name || shortA(a)}`, text: "×"});
        rm.addEventListener("click", () => { picks.delete(a); render(); });
        const sub = p.report ? el("span", {class: "m-side"}, it.side, `With their ${p.side} strong side wallet${p.side === 1 ? "" : "s"}`)
          : el("span", {class: "muted"}, "No saved report: watches this wallet only. ", el("a", {href: "/w/" + encodeURIComponent(a), target: "_blank", rel: "noopener", text: "Look it up ↗"}));
        list.append(el("div", {class: "m-pick"}, avatar(p.avatar ? p : {plain: !p.name}, p.name || shortA(a)),
          el("div", {class: "m-pick-t"}, el("b", {text: p.name || shortA(a)}), el("span", {class: "mono muted", text: p.handle ? "@" + p.handle + " · " + shortA(a) : shortA(a)}), sub), rm));
      }
      summary.textContent = picks.size ? `${n} wallet${n === 1 ? "" : "s"} watched` : "";
      create.disabled = !picks.size;
    }
    async function addPick(a) {
      if (picks.has(a)) return;
      if (picks.size >= 10) { qerr.textContent = "A cluster holds up to 10 KOLs or wallets."; return; }
      qerr.textContent = "Adding…";
      try {
        const r = await fetch("/api/clusters/preview?target=" + encodeURIComponent(a), {cache: "no-store"});
        const p = await r.json(); if (!r.ok) throw new Error(p.error || "Couldn't add that wallet.");
        const side = sw(true, "Include side wallets"); side.classList.add("sm"); side.addEventListener("change", render);
        picks.set(a, {p, side}); qerr.textContent = ""; render();
      } catch (e) { qerr.textContent = e.message; }
    }
    wireSearch(qf, q, qerr, {pick: addPick});
    cancel.addEventListener("click", m.close);
    create.addEventListener("click", async () => {
      create.disabled = true; qerr.textContent = "";
      try {
        await postJSON("/api/clusters/create", {name: name.value, items: [...picks].map(([address, it]) => ({address, side: it.side.value})),
          ...rule.value(), sound: sound.value});
        location.reload();
      } catch (e) { qerr.textContent = e.message; create.disabled = false; }
    });
    m.body.append(el("div", {class: "m-label", text: "Name"}), name, el("div", {class: "m-label", text: "KOLs and wallets"}), qf, qerr, list,
      el("div", {class: "m-label", text: "Alerts"}),
      el("div", {class: "opts"}, optRow("Alert rule", null, ruleSum), optRow("Sound", "Play a pop with this cluster's alerts", sound)),
      advanced(rule.rows(), false));
    m.foot.append(summary, cancel, create);
    render();
  }
  // clusters: one card each. Name, KOLs, wallet count, the rule in words and Sound up front; the rest under Advanced
  const cl = $("al-clusters");
  $("al-count").textContent = D.limit ? `${C.length} of ${D.limit}` : `${C.length}`;
  if (!C.length) cl.append(el("div", {class: "empty panel", text: "No clusters yet. Start one with + New cluster, or tap Watch on any results page."}));
  for (const c of C) {
    const rule = ruleControls(c), sound = sw(c.sound, "Sound for " + (c.name || "this cluster"));
    const saved = el("span", {class: "muted al-saved", role: "status"});
    const sumEl = el("span", {class: "al-sum", text: ruleText(c)});
    let timer = null;
    const save = async () => {
      const r = rule.value(); sumEl.textContent = ruleText(r); saved.textContent = "Saving…";
      try { await postJSON("/api/clusters/rule", {id: c.id, ...r, sound: sound.value}); saved.textContent = "Saved";
        AlertBus.muted[sound.value ? "delete" : "add"](c.id); clearTimeout(timer); timer = setTimeout(() => { saved.textContent = ""; }, 1800); }
      catch (e) { saved.textContent = e.message; }
    };
    [...rule.all, sound].forEach((x) => x.addEventListener("change", save));
    sound.addEventListener("change", () => { if (sound.value) AlertBus.pop(); });  // turning it on plays a preview
    const rm = el("button", {class: "btn danger sm al-rm", type: "button", text: "Remove cluster"});
    rm.addEventListener("click", async () => {
      if (!await confirmModal("Remove cluster", `Stop watching ${c.name}? Its alerts are deleted too.`, "Remove cluster")) return;
      try { await postJSON("/api/clusters/delete", {id: c.id}); location.reload(); } catch (e) { saved.textContent = e.message; }
    });
    // the cluster's KOLs: chips (each opens its report; x takes it and its side wallets out)
    const chips = el("div", {class: "al-kols"});
    for (const k of c.kols || []) {
      const chip = el("span", {class: "al-kol"}, el("a", {href: "/w/" + encodeURIComponent(k.address), text: k.label || shortA(k.address)}));
      if ((c.kols || []).length > 1) {
        const x = el("button", {class: "al-x", type: "button", "aria-label": `Remove ${k.label || shortA(k.address)}`, text: "×"});
        x.addEventListener("click", async () => {
          if (!await confirmModal("Remove from cluster", `Remove ${k.label || shortA(k.address)} and their side wallets from ${c.name}?`, "Remove")) return;
          try { await postJSON("/api/clusters/remove_kol", {id: c.id, target: k.address}); location.reload(); } catch (e) { saved.textContent = e.message; }
        });
        chip.append(x);
      }
      chips.append(chip);
    }
    // the cluster's wallets: why each one is in, and a rule-out for any you don't want counted
    const meta = () => `${c.n_members} wallet${c.n_members === 1 ? "" : "s"} watched` + (c.n_auto ? ` · ${c.n_auto} auto-added` : "") +
      (c.n_excluded ? ` · ${c.n_excluded} ruled out` : "");
    const walletsBtn = el("button", {class: "link al-meta al-wbtn", type: "button", "aria-expanded": "false", text: meta()});
    const walletsBox = el("div", {class: "al-wl", hidden: true});
    const wRow = (w, out) => {
      const reason = w.role === "target" ? el("span", {class: "al-tag new", text: "KOL"})
        : w.role === "strong" ? el("span", {class: "al-why"}, "Strong link" + (w.via_name ? " to " + w.via_name : ""),
            w.score != null ? el("b", {class: "al-score", text: String(Math.round(w.score))}) : null)
        : el("span", {class: "al-why", text: "Auto-added" + (w.via_name || w.via ? ", funded by " + (w.via_name || shortA(w.via)) : "")});
      const who = el("a", {class: "al-w" + (w.role === "target" ? " kol" : ""), href: "/w/" + encodeURIComponent(w.address), title: w.address,
        text: w.name || shortA(w.address)});
      const row = el("div", {class: "al-wr" + (out ? " out" : "")}, who, reason);
      if (w.role !== "target") {
        const b = el("button", {class: "link al-wact" + (out ? "" : " rm"), type: "button",
          text: out ? "Restore" : "Rule out", "aria-label": (out ? "Restore " : "Rule out ") + (w.name || shortA(w.address))});
        b.addEventListener("click", async () => {
          b.disabled = true;
          try { await postJSON("/api/clusters/" + (out ? "restore" : "exclude"), {id: c.id, address: w.address});
            c.n_members += out ? 1 : -1; c.n_excluded = (c.n_excluded || 0) + (out ? -1 : 1);
            if (w.role === "auto") c.n_auto += out ? 1 : -1;
            walletsBtn.textContent = meta(); loadWallets(); }
          catch (e) { saved.textContent = e.message; b.disabled = false; }
        });
        row.append(b);
      }
      return row;
    };
    async function loadWallets() {
      try {
        const r = await fetch("/api/clusters/wallets?id=" + c.id, {cache: "no-store"}); const d = await r.json();
        if (!r.ok) throw new Error(d.error || "Couldn't load the wallets.");
        walletsBox.textContent = "";
        walletsBox.append(el("div", {class: "al-wl-h muted", text: "Ruled-out wallets stop counting toward alerts and stay out when the KOL is refreshed or auto-add runs."}));
        d.members.forEach((w) => walletsBox.append(wRow(w, false)));
        if (d.excluded.length) {
          walletsBox.append(el("div", {class: "m-label al-wl-x", text: `Ruled out (${d.excluded.length})`}));
          d.excluded.forEach((w) => walletsBox.append(wRow(w, true)));
        }
      } catch (e) { walletsBox.textContent = e.message; }
    }
    walletsBtn.addEventListener("click", () => {
      const open = walletsBox.hidden; walletsBox.hidden = !open; walletsBtn.setAttribute("aria-expanded", String(open));
      if (open) { walletsBox.textContent = "Loading…"; loadWallets(); }
    });
    const renameBtn = el("button", {class: "link al-ren", type: "button", title: "Rename", "aria-label": `Rename ${c.name}`});
    const pen = mk("svg", {viewBox: "0 0 24 24", width: "15", height: "15", fill: "none", stroke: "currentColor", "stroke-width": "2",
      "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true"}, renameBtn);
    mk("path", {d: "M12 20h9"}, pen); mk("path", {d: "M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"}, pen);
    // rename in place: the name becomes a field; Enter or clicking away saves, Esc cancels, empty = named after its KOLs
    const nameEl = el("b", {class: "al-nm", text: c.name || shortA(c.target)});
    renameBtn.addEventListener("click", () => {
      const input = el("input", {class: "al-nm-in", maxlength: 40, value: c.own_name || "", "aria-label": "Cluster name",
        placeholder: (c.kols || []).map((k) => k.label || shortA(k.address)).join(" + ")});
      let done = false;
      const finish = async (keep) => {
        if (done) return; done = true;
        const v = input.value.trim();
        if (keep && v !== (c.own_name || "")) {
          try { const out = await postJSON("/api/clusters/rename", {id: c.id, name: v});
            c.own_name = out.own_name; c.name = out.name; nameEl.textContent = out.name; }
          catch (e) { saved.textContent = e.message; }
        }
        input.replaceWith(nameEl); renameBtn.hidden = false; renameBtn.focus();
      };
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); finish(true); } else if (e.key === "Escape") { e.stopPropagation(); finish(false); } });
      input.addEventListener("blur", () => finish(true));
      nameEl.replaceWith(input); renameBtn.hidden = true;
      input.focus(); input.select();
    });
    const addForm = el("form", {class: "al-add", role: "search", autocomplete: "off"});
    const addIn = el("input", {class: "field", placeholder: "+ Add a KOL", "aria-label": "Add a KOL to this cluster", spellcheck: "false"});
    addForm.append(addIn);
    chips.append(addForm);
    wireSearch(addForm, addIn, saved, {pick: (a) => addKol(a, c.id, saved)});
    cl.append(el("div", {class: "al-card panel"},
      el("div", {class: "al-card-h"},
        el("div", {class: "al-who"}, el("span", {class: "al-name"}, nameEl, renameBtn),
          walletsBtn),
        el("label", {class: "al-snd"}, el("span", {class: "muted", text: "Sound"}), sound)),
      chips, walletsBox,
      el("div", {class: "al-card-f"}, sumEl, saved, rm),
      advanced(rule.rows(), false)));
  }
  // alerts: drawn now, then kept current by the live alert stream (AlertBus)
  const money = (n) => (n >= 1e9 ? "$" + (n / 1e9).toFixed(1) + "B" : n >= 1e6 ? "$" + (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? "$" + Math.round(n / 1e3) + "k" : "$" + Math.round(n));
  function renderStatus(st, live) {
    $("al-live").textContent = live ? "Live" : "Live trades aren't connected yet";
    if (!st) return;  // admins only: is the pipeline alive?
    const k = st.stats || {}, box = $("al-admin"); box.hidden = false; box.textContent = "";
    const line = (label, val, bad) => el("span", {}, el("b", {text: label + " "}), el("span", {class: bad ? "bad" : null, text: val}));
    box.append(el("span", {class: "kicker", text: "Admin"}),
      line("Webhook", st.webhook_id ? (st.webhook || "set up") : (st.webhook ? "not created: " + st.webhook : "not created yet"), !st.webhook_id),
      line("Last delivery", k.last_delivery ? ago2(k.last_delivery) : "none since the server started", !k.last_delivery),
      line("Since " + (k.since ? ago2(k.since) : "start"), `${k.received || 0} transactions, ${k.buys || 0} buys, ${k.sells || 0} sells, ${k.alerts || 0} alerts`),
      line("Telegram", (st.telegram || "off") + (k.tg_sent || k.tg_failed ? ` · ${k.tg_sent || 0} sent, ${k.tg_failed || 0} failed` : ""),
        (st.telegram && st.telegram !== "connected") || k.tg_failed > 0));
    const dl = st.delays || {};
    if (dl.helius) box.append(line("Delay", `Helius ${dl.helius.median}s median (max ${dl.helius.max}s) · our processing ${Math.round((dl.work || {}).median * 1000 || 0)} ms · queue ${dl.queued || 0}` +
      (AlertBus.transit != null ? ` · to this browser ${AlertBus.transit.toFixed(1)}s` : ""), dl.helius.median > 5));
    const g = st.guard;
    if (g) box.append(line("Guard", `${g.skipped} skipped, ${g.kept} processed today` + (g.dropped ? ` · ${g.dropped} dropped` : "") +
      (g.muted && g.muted.length ? ` · muted until 00:00 UTC: ${g.muted.map((m) => m.wallet.slice(0, 4) + "…" + m.wallet.slice(-4)).join(", ")}` : ""),
      !!(g.dropped || (g.muted && g.muted.length))));
  }
  // an alert counts as changed when it grows or its token details land (name, market cap, age arrive just after it)
  const keyOf = (a) => `${a.id}:${a.last_ts}:${a.wallets.length}:${a.entry_mcap || ""}:${JSON.stringify(a.token || {})}`;
  const xl = (href, text) => el("a", {class: "xl", href, ...ext, text: text + " ↗"});  // one style for every outside link
  function copyBtn(text) {
    const btn = el("button", {class: "xl xl-btn", type: "button", text: "Copy CA"});
    btn.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(text); btn.textContent = "Copied"; } catch (_) { btn.textContent = "Copy failed"; }
      setTimeout(() => { btn.textContent = "Copy CA"; }, 1500);
    });
    return btn;
  }
  function alertEl(a) {
    const cluster = el("span", {class: "al-cl", text: a.cluster_name || shortA(a.target)});
    const lag = a.updated && a.kind !== "new_wallet" ? Math.max(0, a.updated - a.last_ts) : null;  // trade -> alert
    const when = el("span", {class: "al-when muted", title: lag == null ? "" : "How long after the trade landed on-chain this alert fired",
      text: ago2(a.last_ts) + (lag == null ? "" : ` · ${lag < 1 ? "<1" : lag}s after the trade`)});
    const kn = Object.fromEntries((a.kols || []).map((k) => [k.address, k.label || "trader"]));
    const mc = a.mcaps || {};  // the market cap each wallet traded at, when its amounts were known
    const chip = (w) => {
      const c = el("a", {class: "al-w" + (kn[w] ? " kol" : ""), href: acctUrl(w), ...ext, text: kn[w] || shortA(w),
        title: w + (mc[w] ? ` · ${a.kind === "sell" ? "sold" : "bought"} at ~${money(mc[w])} market cap` : "")});
      if (mc[w]) c.append(el("span", {class: "al-wm", text: "@ " + money(mc[w])}));
      return c;
    };
    if (a.kind === "new_wallet") {  // auto-add notice: mint holds the new wallet, wallets[0] the KOL that funded it
      const by = kn[a.wallets[0]] || shortA(a.wallets[0]);
      return el("div", {class: "al-alert al-new", id: "al-" + a.id},
        el("div", {class: "al-top"}, cluster, el("span", {class: "al-tag new", text: "New wallet"}), when),
        el("div", {class: "al-title"}, el("b", {text: `${by} funded a new wallet`})),
        el("div", {class: "al-b", text: `${fmtSol(a.sol)} SOL · added to the cluster, its trades now count toward alerts`}),
        el("div", {class: "al-foot"}, el("span", {class: "al-ws"}, chip(a.mint)), el("span", {class: "al-links"}, xl(acctUrl(a.mint), "Solscan"))));
    }
    const sell = a.kind === "sell", n = a.wallets.length;
    const mins = Math.max(1, Math.round((a.last_ts - a.first_ts) / 60));
    const t = a.token || {};
    const title = t.symbol ? [el("b", {text: "$" + t.symbol}), t.name && t.name !== t.symbol ? el("span", {class: "al-tname", text: t.name}) : null]
      : t.name ? [el("b", {text: t.name})] : [el("b", {class: "mono", text: shortA(a.mint)}), el("span", {class: "al-tname muted", text: "name not published yet"})];
    const now = t.market_cap ? money(t.market_cap) + (a.entry_mcap ? " market cap now" : " market cap") : null;
    const tokFacts = [t.launchpad, now, t.created_time ? "launched " + ago2(t.created_time) : null].filter(Boolean);
    const entry = a.entry_mcap ? el("div", {class: "al-entry", title: "SOL-weighted average of the market caps the wallets traded at, from each trade's own SOL and token amounts"},
      `${sell ? "Sold" : "Bought"} at ~`, el("b", {text: money(a.entry_mcap)}), " market cap") : null;
    return el("div", {class: "al-alert" + (sell ? " al-sell" : ""), id: "al-" + a.id},
      el("div", {class: "al-top"}, cluster, el("span", {class: "al-tag " + (sell ? "sell" : "buy"), text: sell ? "Selling" : "Buying"}), when),
      el("div", {class: "al-title"}, ...title.filter(Boolean)),
      el("div", {class: "al-b", text: `${n} wallet${n === 1 ? "" : "s"} ${sell ? "sold" : "bought"} within ${mins} min · about ${fmtSol(a.sol)} SOL ${sell ? "out" : "in total"}`}),
      entry,
      tokFacts.length ? el("div", {class: "al-tok muted", text: tokFacts.join(" · ")}) : null,
      el("div", {class: "al-foot"}, el("span", {class: "al-ws"}, ...a.wallets.map(chip)),
        el("span", {class: "al-links"}, xl("https://dexscreener.com/solana/" + encodeURIComponent(a.mint), "Chart"),
          xl(SOLSCAN + "token/" + encodeURIComponent(a.mint), "Solscan"), copyBtn(a.mint))));
  }
  let seen = new Set((D.alerts || []).map(keyOf)), unseen = 0;
  const seenIds = new Set((D.alerts || []).map((a) => `${a.id}:${a.wallets.length}`));
  const baseTitle = document.title;
  // paging: 20 a page, newest first. Page 1 follows the live stream; an older page stays put and says when new ones land.
  let page = D.page || 1, pages = D.pages || 1, total = D.total || 0, waiting = 0;
  const pager = $("al-pager"), newbar = $("al-newbar");
  function renderAlerts(A, flash, before) {
    const al = $("al-alerts"); al.textContent = "";
    if (!A.length) { al.append(el("div", {class: "empty", text: C.length ? "No alerts yet. They show here the moment a cluster loads up." : "Alerts for your clusters show here."})); }
    for (const a of A) {
      const node = alertEl(a);
      if (flash && !(before || seen).has(before ? `${a.id}:${a.wallets.length}` : keyOf(a))) node.classList.add("al-fresh");  // new, or grew
      al.append(node);
    }
    renderPager();
  }
  function renderPager() {
    pager.textContent = "";
    const keep = el("span", {class: "muted", text: `Alerts are kept for ${D.keep_days || 14} days`});
    if (pages <= 1) { pager.append(keep); return; }
    const newer = el("button", {class: "btn ghost sm", type: "button", text: "← Newer", disabled: page <= 1});
    const older = el("button", {class: "btn ghost sm", type: "button", text: "Older →", disabled: page >= pages});
    newer.addEventListener("click", () => goPage(page - 1)); older.addEventListener("click", () => goPage(page + 1));
    pager.append(keep, el("span", {class: "al-pg"}, newer, el("span", {class: "al-pg-n", text: `${page} of ${pages}`}), older));
  }
  async function goPage(n) {
    try {
      const r = await fetch("/api/alerts?page=" + n, {cache: "no-store"}); if (!r.ok) return;
      const d = await r.json();
      page = d.page; pages = d.pages; total = d.total;
      if (page === 1) { waiting = 0; newbar.hidden = true; }
      renderAlerts(d.alerts || [], false);
      $("al-alerts-h").scrollIntoView({behavior: reduce ? "auto" : "smooth", block: "start"});
    } catch (_) {}
  }
  newbar.addEventListener("click", () => goPage(1));
  renderStatus(D.status, D.live);
  renderAlerts(D.alerts || [], false);
  if (/^#al-\d+$/.test(location.hash)) {  // arrived from a toast on another page
    const card = document.querySelector(location.hash);
    if (card) { card.scrollIntoView({block: "center"}); card.classList.add("al-fresh"); }
  }
  function apply(d) {  // the live stream always carries page 1
    const A = d.alerts || [];
    const changed = A.filter((a) => !seen.has(keyOf(a)));
    const grown = changed.filter((a) => !seenIds.has(`${a.id}:${a.wallets.length}`));
    renderStatus(d.status, d.live);
    if (!changed.length) return;
    if (page === 1) {
      if (d.pages) { pages = d.pages; total = d.total; }
      renderAlerts(A, grown.length > 0, seenIds);
    } else if (grown.length) {
      waiting += grown.length; newbar.hidden = false;
      newbar.textContent = `${waiting} new alert${waiting === 1 ? "" : "s"} · back to the latest ↑`;
    }
    A.forEach((a) => { seen.add(keyOf(a)); seenIds.add(`${a.id}:${a.wallets.length}`); });
    if (grown.length && !document.hasFocus()) { unseen += grown.length; document.title = `(${unseen}) ${baseTitle}`; }
  }
  // live: the shared alert stream (AlertBus, started for every signed-in page) feeds this list
  AlertBus.on(apply);
  AlertBus.onStatus((on) => $("al-live").classList.toggle("on", on));
  window.addEventListener("focus", () => { unseen = 0; document.title = baseTitle; });
}
function pageLeaderboard() {
  // CabalSpy's leaderboard (fetched and cached by the server); each row opens our page for that wallet
  const P = {"1d": "24 hours", "7d": "7 days", "30d": "30 days"}[D.period] || D.period;
  const money = (n) => { if (n == null) return "–"; const a = Math.abs(n), sg = n < 0 ? "-" : "";
    return sg + "$" + (a >= 1e6 ? (a / 1e6).toFixed(2) + "M" : a >= 1e4 ? Math.round(a / 1e3) + "k" : a >= 1e3 ? (a / 1e3).toFixed(1) + "k" : Math.round(a)); };
  const pct = (n) => (n == null ? "–" : (n > 0 ? "+" : "") + n.toFixed(1) + "%");
  const mins = (t) => (t < 60 ? "just now" : t < 3600 ? Math.round(t / 60) + " min ago" : Math.round(t / 3600) + " h ago");
  document.querySelectorAll("#lbd-period a").forEach((a) => a.setAttribute("aria-pressed", a.dataset.p === D.period));
  const age = D.fetched_at ? mins(Date.now() / 1000 - D.fetched_at) : null;
  const TOP = 100, BY = {pnl: "realized profit", volume: "trading volume", win: "win rate"};
  // one row per trader: wallets with the same X handle add up (profit, volume, trades, wins); each wallet still opens
  // its own report from the trader's row
  const combine = (g) => {
    const sum = (k) => (g.some((r) => r[k] != null) ? g.reduce((s, r) => s + (r[k] || 0), 0) : null);
    const costs = g.map((r) => (r.pnl_usd != null && r.pnl_pct ? r.pnl_usd / (r.pnl_pct / 100) : null));  // what each wallet put in
    const cost = costs.every((c) => c != null && c > 0) ? costs.reduce((a, b) => a + b, 0) : null;
    const wins = sum("wins"), closed = sum("closed"), pnl = sum("pnl_usd");
    return {address: g[0].address, name: traderName(g), handle: g[0].handle, avatar: (g.find((r) => r.avatar) || {}).avatar || null,
      pnl_usd: pnl, pnl_sol: sum("pnl_sol"), volume_usd: sum("volume_usd"), trades: sum("trades"), wins, closed,
      win_rate: closed ? wins / closed * 100 : null, pnl_pct: cost && pnl != null ? pnl / cost * 100 : null, group: g};
  };
  const T = groupByHandle(D.rows).map((g) => (g.length > 1 ? combine(g) : g[0]));
  const open = new Set();
  const sub = (k) => { $("lbd-sub").textContent = D.rows.length ? `Top ${Math.min(TOP, T.length)} of ${T.length} KOL traders (${D.total} wallets) that traded in the last ${P}, by ${BY[k]}.` +
    (age ? ` Updated ${age}.` : "") : ""; };
  if (D.error) $("lbd-err").textContent = D.rows.length ? `Couldn't refresh from CabalSpy just now (${D.error}); showing the last update.` :
    `Couldn't load the leaderboard from CabalSpy (${D.error}). Try again in a bit.`;
  const st = {sort: "pnl"};
  const key = {pnl: (r) => r.pnl_usd, volume: (r) => r.volume_usd, win: (r) => (r.closed >= 5 ? r.win_rate : null)};
  const sorts = [...document.querySelectorAll("#lbd-sort button")];
  sorts.forEach((b) => b.addEventListener("click", () => { st.sort = b.dataset.s; draw(); }));
  const head = el("div", {class: "lbd-row lbd-head", role: "row"}, ...["#", "KOL", "Profit", "Return", "Win rate", "Volume", "Trades", "Side wallets"]
    .map((t, i) => el("span", {role: "columnheader", class: "c" + i, text: t})));
  function row(r, i) {
    if (r.group) return groupRow(r, i);
    const b = r.bands;
    const side = b ? el("span", {class: "lbd-side"}, el("b", {text: String(b.likely || 0)}), " strong") : el("span", {class: "lbd-look", text: "Look up →"});
    const pnlCls = r.pnl_usd == null ? "" : r.pnl_usd >= 0 ? "up" : "down";
    const sub = i == null;  // one wallet of a trader, under the trader's row
    return el("a", {class: "lbd-row" + (sub ? " sub" : ""), role: "row", href: "/w/" + encodeURIComponent(r.address)},
      el("span", {class: "c0 rk", text: sub ? "" : String(i + 1)}),
      el("span", {class: "c1 who"}, sub ? null : avatar(r, r.name || shortA(r.address)),
        el("span", {class: "who-t"}, el("b", {text: sub ? shortA(r.address) : r.name || shortA(r.address)}),
          el("span", {class: "mono muted", text: sub ? (r.name || "") : r.handle ? "@" + r.handle : shortA(r.address)}))),
      el("span", {class: "c2 pnl " + pnlCls}, el("b", {text: money(r.pnl_usd)}),
        el("span", {class: "muted", text: r.pnl_sol == null ? "" : (r.pnl_sol > 0 ? "+" : "") + fmtSol(r.pnl_sol) + " SOL"})),
      el("span", {class: "c3 " + pnlCls, text: pct(r.pnl_pct)}),
      el("span", {class: "c4", text: r.win_rate == null ? "–" : Math.round(r.win_rate) + "%", title: r.closed != null ? `${r.wins} of ${r.closed} closed trades` : ""}),
      el("span", {class: "c5", text: money(r.volume_usd)}),
      el("span", {class: "c6", text: r.trades == null ? "–" : Math.round(r.trades).toLocaleString()}),
      el("span", {class: "c7"}, side));
  }
  function groupRow(r, i) {  // a trader with several wallets: totals; click to list each wallet (and its report)
    const k = r.handle.toLowerCase(), g = [...r.group].sort((a, b) => (key[st.sort](b) ?? -1e18) - (key[st.sort](a) ?? -1e18));
    const pnlCls = r.pnl_usd == null ? "" : r.pnl_usd >= 0 ? "up" : "down";
    const subs = el("div", {class: "lbd-subs", role: "rowgroup", hidden: open.has(k) ? null : true}, ...g.map((w) => row(w, null)));
    const tog = el("span", {class: "lbd-tog", text: open.has(k) ? "Hide wallets ▴" : "Show wallets ▾"});
    const head = el("div", {class: "lbd-row grp", role: "row", tabindex: "0", "aria-expanded": String(open.has(k))},
      el("span", {class: "c0 rk", text: String(i + 1)}),
      el("span", {class: "c1 who"}, avatar(r, r.name),
        el("span", {class: "who-t"}, el("b", {text: r.name}), el("span", {class: "mono muted", text: "@" + r.handle + " · " + g.length + " wallets"}))),
      el("span", {class: "c2 pnl " + pnlCls}, el("b", {text: money(r.pnl_usd)}),
        el("span", {class: "muted", text: r.pnl_sol == null ? "" : (r.pnl_sol > 0 ? "+" : "") + fmtSol(r.pnl_sol) + " SOL"})),
      el("span", {class: "c3 " + pnlCls, text: pct(r.pnl_pct)}),
      el("span", {class: "c4", text: r.win_rate == null ? "–" : Math.round(r.win_rate) + "%", title: r.closed != null ? `${r.wins} of ${r.closed} closed trades, all wallets` : ""}),
      el("span", {class: "c5", text: money(r.volume_usd)}),
      el("span", {class: "c6", text: r.trades == null ? "–" : Math.round(r.trades).toLocaleString()}),
      el("span", {class: "c7"}, tog));
    const flip = () => {
      const on = subs.hidden; subs.hidden = !on; head.setAttribute("aria-expanded", String(on));
      tog.textContent = on ? "Hide wallets ▴" : "Show wallets ▾"; if (on) open.add(k); else open.delete(k);
    };
    head.addEventListener("click", flip);
    head.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(); } });
    return el("div", {class: "lbd-grp"}, head, subs);
  }
  function draw() {
    sorts.forEach((b) => b.setAttribute("aria-pressed", b.dataset.s === st.sort));
    sub(st.sort);
    const rows = [...T].sort((a, b) => (key[st.sort](b) ?? -1e18) - (key[st.sort](a) ?? -1e18)).slice(0, TOP);
    const box = $("lbd-rows"); box.textContent = "";
    if (!rows.length) { box.append(el("div", {class: "empty", text: D.error ? "No data right now." : "No KOL traded in this period."})); return; }
    box.append(head, ...rows.map(row));
    $("lbd-count").textContent = st.sort === "win" ? "Win rate: wallets with 5+ closed trades" : "";
  }
  draw();
}
// --- live alerts on every signed-in page: one stream per tab, a toast for each new alert, and a pop for clusters
// whose sound is on. The Alerts page subscribes to the same stream for its list.
const AlertBus = {
  subs: [], statusSubs: [], es: null, keys: null, muted: new Set(), audio: null, opened: false,
  on(fn) { this.subs.push(fn); },
  onStatus(fn) { this.statusSubs.push(fn); },
  key(a) { return `${a.id}:${a.wallets.length}`; },  // new, or a new wallet joined: the same rule as Telegram
  take(d, announce) {
    this.muted = new Set(d.muted || []);
    const A = d.alerts || [];
    if (this.keys && announce) {
      const fresh = A.filter((a) => !this.keys.has(this.key(a)));
      if (fresh.length) this.announce(fresh);
    }
    this.keys = new Set(A.map((a) => this.key(a)));
    this.subs.forEach((fn) => fn(d));
  },
  async fetchNow(announce) {
    try { const r = await fetch("/api/alerts", {cache: "no-store"}); if (r.ok) this.take(await r.json(), announce); } catch (_) {}
  },
  start() {
    if (this.es || !window.EventSource) return;
    this.wireUnlock();
    this.fetchNow(false);  // what's already there: no toasts for it
    this.es = new EventSource("/api/alerts/stream");
    this.es.addEventListener("alerts", (e) => { try {
      const d = JSON.parse(e.data);
      if (d.sent) this.transit = Math.max(0, Date.now() / 1000 - d.sent);  // server -> this browser (clocks NTP-synced)
      this.take(d, true);
    } catch (_) {} });
    this.es.addEventListener("open", () => {
      if (this.opened) this.fetchNow(true);  // reconnected: catch up on anything missed
      this.opened = true; this.statusSubs.forEach((fn) => fn(true));
    });
    this.es.addEventListener("error", () => this.statusSubs.forEach((fn) => fn(false)));
    setInterval(() => { if (this.es.readyState !== 1) this.fetchNow(true); }, 60000);  // safety net
  },
  announce(fresh) {
    fresh.slice(0, 3).forEach((a) => toast(a));
    if (fresh.some((a) => !this.muted.has(a.cluster_id))) this.pop();
  },
  // Sound. Browsers refuse to play audio until the page has had a click/tap/key press, and that resets on every
  // page load (reloads after creating or renaming a cluster included). So: unlock on the first gesture anywhere,
  // play through Web Audio (one decoded buffer, no media element that can get stuck), and when a sound is missed
  // keep a notice up until the next gesture instead of warning once and going quiet.
  ctx: null, buf: null, loading: null, notice: null,
  soundUrl() { return document.body.dataset.sound || null; },  // a saved standalone report has no sound
  audioInit() {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC || !this.soundUrl()) return null;
    if (!this.ctx) this.ctx = new AC();
    if (!this.buf && !this.loading) {
      this.loading = fetch(this.soundUrl()).then((r) => r.arrayBuffer())
        .then((b) => new Promise((ok, no) => this.ctx.decodeAudioData(b, ok, no)))
        .then((buf) => { this.buf = buf; return buf; })
        .catch(() => { this.loading = null; return null; });  // try again next time
    }
    return this.ctx;
  },
  unlock() {  // runs on every gesture until sound is known to work
    const ctx = this.audioInit();
    if (ctx && ctx.state !== "running") ctx.resume().catch(() => {});
    if (ctx) setTimeout(() => { if (ctx.state === "running") this.clearNotice(); }, 50);
  },
  wireUnlock() {
    const go = () => this.unlock();
    ["pointerdown", "keydown", "touchend"].forEach((t) => document.addEventListener(t, go, {capture: true, passive: true}));
  },
  async pop() {
    if (!this.soundUrl()) return;
    const ctx = this.audioInit();
    if (!ctx) return this.popElement();  // very old browser: plain <audio>
    if (ctx.state !== "running") {
      ctx.resume().catch(() => {});
      await new Promise((r) => setTimeout(r, 150));  // resume() never settles while sound is still blocked
      if (ctx.state !== "running") return this.blocked();
    }
    const buf = this.buf || await this.loading;
    if (!buf) return;
    const src = ctx.createBufferSource(), gain = ctx.createGain();
    gain.gain.value = 0.7; src.buffer = buf; src.connect(gain).connect(ctx.destination); src.start();
    this.clearNotice();
  },
  popElement() {
    try {
      if (!this.audio) { this.audio = new Audio(this.soundUrl()); this.audio.volume = 0.7; }
      this.audio.currentTime = 0;
      const p = this.audio.play();
      if (p && p.catch) p.then(() => this.clearNotice(), () => { this.audio = null; this.blocked(); });
    } catch (_) { this.audio = null; this.blocked(); }
  },
  blocked() {  // stays up until any click/tap on the page, which also turns sound on
    if (this.notice && this.notice.isConnected) return;
    this.notice = toastBox(el("span", {}, el("b", {text: "Alert sound missed. "}), "Your browser mutes this page until you click or tap anywhere on it."), null, true);
    const btn = el("button", {class: "xl xl-btn", type: "button", text: "Turn sound on"});
    btn.addEventListener("click", () => { this.unlock(); this.pop(); });
    this.notice.querySelector(".toast-b").append(" ", btn);
  },
  clearNotice() { if (this.notice) { this.notice.remove(); this.notice = null; } },
};
function toastBox(body, onClick, sticky) {
  let box = document.getElementById("toasts");
  if (!box) { box = el("div", {id: "toasts", class: "toasts", "aria-live": "polite", role: "status"}); document.body.append(box); }
  const x = el("button", {class: "toast-x", type: "button", "aria-label": "Dismiss", text: "×"});
  const t = el("div", {class: "toast"}, el("div", {class: "toast-b"}, body), x);
  const kill = () => { t.classList.add("out"); setTimeout(() => t.remove(), 250); };
  x.addEventListener("click", (e) => { e.stopPropagation(); kill(); });
  if (onClick) { t.classList.add("clickable"); t.addEventListener("click", () => { onClick(); kill(); }); }
  box.prepend(t);
  while (box.children.length > 4) box.lastChild.remove();
  if (!sticky) {
    let timer = setTimeout(kill, 9000);
    t.addEventListener("mouseenter", () => clearTimeout(timer));
    t.addEventListener("mouseleave", () => { timer = setTimeout(kill, 4000); });
  }
  return t;
}
const usdShort = (n) => (n >= 1e9 ? "$" + (n / 1e9).toFixed(1) + "B" : n >= 1e6 ? "$" + (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? "$" + Math.round(n / 1e3) + "k" : "$" + Math.round(n));
function toast(a) {
  const n = a.wallets.length, t = a.token || {};
  const cl = el("span", {class: "al-cl", text: a.cluster_name || shortA(a.target)});
  let tag, line;
  if (a.kind === "new_wallet") {
    tag = el("span", {class: "al-tag new", text: "New wallet"});
    line = el("span", {}, el("b", {text: "Funded a new wallet "}), `${fmtSol(a.sol)} SOL`);
  } else {
    const sell = a.kind === "sell";
    tag = el("span", {class: "al-tag " + (sell ? "sell" : "buy"), text: sell ? "Selling" : "Buying"});
    line = el("span", {}, el("b", {text: t.symbol ? "$" + t.symbol : t.name || shortA(a.mint)}),
      ` · ${n} wallet${n === 1 ? "" : "s"} ${sell ? "sold" : "bought"} · ${fmtSol(a.sol)} SOL` +
      (a.entry_mcap ? ` at ~${usdShort(a.entry_mcap)} mcap` : ""));
  }
  toastBox(el("span", {class: "toast-in"}, el("span", {class: "toast-top"}, cl, tag), line), () => {
    const card = document.getElementById("al-" + a.id);
    if (card) { card.scrollIntoView({behavior: reduce ? "auto" : "smooth", block: "center"}); card.classList.add("al-fresh"); }
    else location.href = "/alerts#al-" + a.id;
  });
}
// the top bar marks where you are: Lookup covers home, lookups and results pages
(() => {
  const p = location.pathname;
  const here = p.startsWith("/leaderboard") ? "/leaderboard" : p.startsWith("/runners") ? "/runners" : p.startsWith("/alerts") ? "/alerts" : (p === "/" || p.startsWith("/w/")) ? "/" : null;
  document.querySelectorAll("a.navlink").forEach((a) => { if (a.getAttribute("href") === here) a.setAttribute("aria-current", "page"); });
})();
// ---------- admin (/admin): activity, testers, new invite codes ----------
function pageAdmin() {
  let A = D;
  const since = (ts) => { if (ts == null) return "never"; const t = Date.now() / 1000 - ts;
    return t < 90 ? "just now" : t < 3600 ? Math.round(t / 60) + " min ago" : t < 86400 ? Math.round(t / 3600) + " h ago" : Math.round(t / 86400) + " d ago"; };
  const stamp = (ts) => new Date(ts * 1000).toLocaleString();
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
  const PENCIL = '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M10.5 2.5l3 3L5 14H2v-3l8.5-8.5z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>';
  function kpis() {
    const S = A.summary, box = $("adm-kpis"); box.textContent = "";
    const tiles = [[S.testers, "active testers"], [S.seen_24h, "on the site, 24 h"], [S.today, "lookups today"], [S.week, "lookups, 7 days"]];
    if (A.alerts_on) tiles.push([S.clusters, "saved clusters"], [S.alerts_24h, "alerts, 24 h"], [S.telegram, "on Telegram"]);
    tiles.push([S.queue, "running or waiting"], [S.waitlist || 0, "on the waitlist"]);
    for (const [n, label] of tiles) box.append(el("div", {class: "kpi"}, el("b", {text: String(n)}), el("span", {text: label})));
    const g = A.alerts_guard, gl = $("adm-guard");   // alerts overload guard (watch.py): today's line
    if (gl && g) {
      const muted = g.muted || [];
      gl.hidden = false;
      gl.textContent = `Alerts webhook today: ${g.kept} processed, ${g.skipped} skipped by the quick pass` +
        (g.dropped ? `, ${g.dropped} dropped (queue full)` : "") + ". " +
        (muted.length ? `Muted for flooding until 00:00 UTC (over ${g.limit} events an hour): ` +
          muted.map((m) => `${m.wallet.slice(0, 4)}…${m.wallet.slice(-4)} (${m.events})`).join(", ") : "No wallet muted for flooding.");
    }
  }
  function bars() {
    const box = $("adm-bars"); box.textContent = "";
    const max = Math.max(1, ...A.daily.map((d) => d.n));
    for (const d of A.daily) {
      const day = new Date(d.day + "T00:00:00Z");
      const label = day.toLocaleDateString(undefined, {month: "short", day: "numeric", timeZone: "UTC"});
      const bar = el("i"); bar.style.height = Math.max(d.n ? 6 : 2, Math.round(d.n / max * 100)) + "%";
      box.append(el("div", {class: "adm-bar", title: `${label}: ${plural(d.n, "lookup")}`},
        el("span", {class: "adm-bar-n", text: d.n ? String(d.n) : ""}), el("span", {class: "adm-bar-c"}, bar),
        el("span", {class: "adm-bar-d", text: String(day.getUTCDate())})));
    }
  }
  function testers() {
    const box = $("adm-testers"); box.textContent = "";
    const T = A.testers;
    $("adm-tcount").textContent = plural(T.filter((t) => !t.disabled).length, "active tester");
    if (!T.length) box.append(el("div", {class: "empty", text: "No testers yet."}));
    for (const t of T) {
      const tags = el("span", {class: "adm-tags"});
      if (t.admin) tags.append(el("span", {class: "al-tag", text: "Admin"}));
      else tags.append(el("span", {class: "al-tag", title: "Plan", text: (A.plans.find((p) => p.key === t.plan) || {name: t.plan}).name}));
      if (t.disabled) tags.append(el("span", {class: "al-tag adm-paused", text: "Paused"}));
      if (t.founding) tags.append(el("span", {class: "al-tag new", title: "Founding tester: Detective free for 3 months", text: "Founding"}));
      if (t.plan_until) {
        const on = t.plan_until > Date.now() / 1000, d = new Date(t.plan_until * 1000).toLocaleDateString(undefined, {month: "short", day: "numeric"});
        tags.append(el("span", {class: "al-tag" + (on ? "" : " adm-paused"), title: on ? `Paid ${t.paid_plan} until ${stamp(t.plan_until)}` : `Paid ${t.paid_plan} ended ${stamp(t.plan_until)}: back on Rookie`,
          text: on ? "Until " + d : "Ended " + d}));
      }
      if (t.source === "file" && !t.admin) tags.append(el("span", {class: "al-tag adm-file", title: "Their code lives in beta.local.toml", text: "File"}));
      if (t.source === "telegram" || t.source === "email") tags.append(el("span", {class: "al-tag", title: t.email || "Signed up with Telegram", text: t.source === "email" ? "Email" : "Telegram"}));
      const initials = t.name.split(/\s+/).slice(0, 2).map((x) => x[0] || "").join("").toUpperCase() || "?";
      const stat = (v, label, title) => el("span", {class: "adm-st", title: title || null}, el("b", {text: v}), el("span", {class: "muted", text: label}));
      const edit = t.admin ? el("span", {class: "adm-act"}) : el("button", {class: "al-ren adm-act", type: "button", "aria-label": "Edit " + t.name, title: "Edit"});
      if (!t.admin) { edit.insertAdjacentHTML("afterbegin", PENCIL); edit.addEventListener("click", () => editModal(t)); }
      box.append(el("div", {class: "adm-row" + (t.disabled ? " off" : "")},
        el("span", {class: "avatar", "aria-hidden": "true", text: initials}),
        el("span", {class: "adm-who"}, el("span", {class: "adm-nm"}, el("b", {text: t.name}), tags),
          el("span", {class: "muted", title: t.seen ? stamp(t.seen) : null, text: "Seen " + since(t.seen) + (t.last_lookup ? " · last lookup " + since(t.last_lookup) : "")})),
        el("span", {class: "adm-sts"},
          stat(t.admin ? `${t.today}` : `${t.today}/${t.daily_lookups}`, "today", t.admin ? "Admins have no daily limit" : `${t.today} of ${t.daily_lookups} lookups used today`),
          stat(String(t.week), "7 days"), stat(String(t.total), "all time"),
          A.alerts_on ? stat(String(t.clusters), t.telegram ? "clusters · TG" : "clusters", t.telegram ? "Telegram linked" : null) : el("span")),
        edit));
    }
  }
  function log() {
    const box = $("adm-log"); box.textContent = "";
    const Q = A.queue;
    $("adm-queue").textContent = Q.length ? "Now: " + Q.map((q) => (q.name || shortA(q.address)) + " (" + q.status + ")").join(", ") : "Queue empty";
    if (!A.log.length) box.append(el("div", {class: "empty", text: "No lookups yet."}));
    for (const r of A.log) {
      box.append(el("a", {class: "adm-ev", href: "/w/" + encodeURIComponent(r.address)},
        el("span", {class: "muted adm-when", title: stamp(r.ts), text: since(r.ts)}),
        el("span", {class: "adm-ev-t"}, el("b", {text: r.who}), ` ${r.what === "lookup" ? "looked up" : r.what} `,
          r.name ? el("b", {text: r.name + " "}) : null, el("span", {class: "mono", title: r.address, text: shortA(r.address)})),
        el("span", {class: "muted", text: "Open →"})));
    }
  }
  let wShow = "waiting";
  document.querySelectorAll("#adm-wseg button").forEach((b) => b.addEventListener("click", () => {
    wShow = b.dataset.w; document.querySelectorAll("#adm-wseg button").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false")); waitlistRows();
  }));
  function waitlistRows() {
    const box = $("adm-wl"); box.textContent = "";
    const W = A.waitlist || [], byRef = Object.fromEntries(W.map((w) => [w.ref, w.x_handle]));
    const waiting = W.filter((w) => w.status === "waiting");
    $("adm-wcount").textContent = `${waiting.length} waiting`;
    const rows = wShow === "waiting" ? waiting : W;
    if (!rows.length) box.append(el("div", {class: "empty", text: wShow === "waiting" ? "Nobody waiting." : "No signups yet."}));
    for (const w of rows) {
      const act = el("span", {class: "adm-wact"});
      if (w.status === "waiting") {
        const inv = el("button", {class: "btn alt sm", type: "button", text: "Invite"});
        inv.addEventListener("click", () => inviteModal(w));
        const rm = el("button", {class: "adm-wrm", type: "button", text: "Remove"});
        rm.addEventListener("click", async () => {
          if (rm.dataset.sure !== "1") { rm.dataset.sure = "1"; rm.textContent = "Sure?"; return; }
          try { await postJSON("/api/admin/waitlist/remove", {id: w.id}); reload(); } catch (e) { rm.textContent = e.message; }
        });
        act.append(inv, rm);
      } else if (w.status === "removed") {
        const back = el("button", {class: "adm-wrm", type: "button", text: "Restore"});
        back.addEventListener("click", async () => { try { await postJSON("/api/admin/waitlist/remove", {id: w.id, restore: true}); reload(); } catch (e) { back.textContent = e.message; } });
        act.append(el("span", {class: "al-tag adm-paused", text: "Removed"}), back);
      } else act.append(el("span", {class: "al-tag", text: "Invited"}), el("span", {class: "muted", text: since(w.invited)}));
      const del = el("button", {class: "adm-wrm", type: "button", text: "Delete"});
      del.addEventListener("click", async () => {
        if (!(await confirmModal(`Delete @${w.x_handle}?`, "Permanently deletes this waitlist entry" + (w.tester ? ", their tester account and everything stored for them (lookups, saved names, clusters, Telegram link)" : "") +
          ". The handle can sign up again. This can't be undone.", "Delete"))) return;
        try { await postJSON("/api/admin/delete", {waitlist_id: w.id}); reload(); } catch (e) { del.textContent = e.message; }
      });
      act.append(del);
      const bits = [w.tg_chat ? "Telegram bot connected ✓" : w.telegram ? "TG @" + w.telegram : null, "joined " + since(w.created), w.referred_by && byRef[w.referred_by] ? "via @" + byRef[w.referred_by] : null].filter(Boolean).join(" · ");
      box.append(el("div", {class: "adm-wrow" + (w.status === "waiting" ? "" : " off")},
        el("span", {class: "adm-wpos", text: w.position ? "#" + w.position : "–"}),
        el("span", {class: "adm-who"},
          el("span", {class: "adm-nm"}, el("a", {href: "https://x.com/" + encodeURIComponent(w.x_handle), ...ext, text: "@" + w.x_handle})),
          el("span", {class: "muted", text: bits}),
          w.wants ? el("span", {class: "adm-wants", title: w.wants, text: "Wants: " + w.wants}) : null),
        el("span", {class: "adm-st", title: "Counted referrals (the friend was invited and tried it) of all who joined with their link"},
          el("b", {text: `${w.counted}/${w.referrals}`}), el("span", {class: "muted", text: "referrals"})),
        act));
    }
  }
  function inviteModal(w) {
    const m = openModal("Invite @" + w.x_handle, {onClose: reload});
    const daily = numField(planDaily("rookie")), plan = planField("rookie", daily);
    const err = el("div", {class: "err", role: "alert"});
    const cancel = el("button", {class: "btn ghost sm", type: "button", text: "Cancel"});
    const go = el("button", {class: "btn primary sm", type: "button", text: "Create invite code"});
    go.addEventListener("click", async () => {
      go.disabled = true; err.textContent = "";
      try { const out = await postJSON("/api/admin/waitlist/invite", {id: w.id, plan: plan.value, daily_lookups: +daily.value}); showCode(m, out.name, out.code, out.delivered); }
      catch (e) { err.textContent = e.message; go.disabled = false; }
    });
    cancel.addEventListener("click", m.close);
    m.body.append(el("p", {class: "modal-text", text: w.tg_chat ? `Makes a tester named @${w.x_handle} and sends the invite to them on Telegram (they connected the bot).`
      : `Makes a tester named @${w.x_handle} and shows their invite code once. Send it to them on X` + (w.telegram ? ` or Telegram (@${w.telegram}).` : ".")}),
      el("div", {class: "m-label", text: "Plan"}), plan, el("div", {class: "m-label", text: "Lookups per day"}), daily, err);
    m.foot.append(cancel, go);
  }
  let pickPoll = null;
  function xPick() {  // today's X pick: one KOL a day, at random, for a post on X by hand
    const X = A.xpick || {}, P = X.pick, box = $("adm-pub"); box.textContent = "";
    $("adm-pinfo").textContent = `${X.candidates || 0} to pick from` + (X.excluded ? ` · ${X.excluded} private wallets kept out` : "") +
      (A.cards && A.cards.cards ? ` · ${A.cards.cards} share cards` : "");
    if (!P) { box.append(el("div", {class: "empty", text: "No KOL to pick: none has a strong link outside your private files."})); return; }
    const act = async (path, btn) => {
      btn.disabled = true;
      try { const out = await postJSON("/api/admin/xpick/" + path, {}); if (out.note) toastBox(el("span", {text: out.note})); await reload(); }
      catch (e) { btn.disabled = false; btn.textContent = e.message; }
    };
    const busy = P.job === "queued" || P.job === "running";
    const state = busy ? el("span", {class: "al-tag adm-file", text: "Refreshing"})
      : P.job === "error" ? el("span", {class: "al-tag adm-paused", text: "Refresh failed"})
      : el("span", {class: "al-tag" + (P.draft ? "" : " adm-file"), text: P.draft ? "Drafted" : "Picked"});
    const age = P.age_hours == null ? "" : P.age_hours < 1 ? "data under 1 h old" : `data ${Math.round(P.age_hours)} h old`;
    const acts = el("span", {class: "adm-wact"}, el("a", {class: "btn alt sm", href: P.url, target: "_blank", rel: "noopener", text: "Open"}));
    if (P.card) acts.append(el("a", {class: "adm-wrm", href: P.card, target: "_blank", rel: "noopener", text: "Card"}));
    const sw = el("button", {class: "adm-wrm", type: "button", text: "Swap"}); sw.addEventListener("click", () => act("swap", sw));
    const rf = el("button", {class: "adm-wrm", type: "button", text: "Refresh", disabled: busy}); rf.addEventListener("click", () => act("refresh", rf));
    const dr = el("button", {class: "btn alt sm", type: "button", text: P.draft ? "Drafted ✓" : "Send X draft", disabled: busy || !!P.draft});
    dr.title = "Writes the thread and sends it to the admin bot with the share card";
    dr.addEventListener("click", () => act("draft", dr));
    acts.append(sw, rf, dr);
    box.append(el("div", {class: "adm-wrow adm-prow"}, state,
      el("span", {class: "adm-who"}, el("span", {class: "adm-nm"}, el("b", {text: P.name})), el("span", {class: "muted", text: age})),
      el("span", {class: "adm-st"}, el("b", {text: `${P.strong}/${P.possible}`}), el("span", {class: "muted", text: "strong/possible"})),
      acts));
    clearTimeout(pickPoll); if (busy) pickPoll = setTimeout(reload, 5000);  // refreshing: check back soon
  }
  // the admin bot: a private Telegram bot for signups, first sign-ins, failed lookups and the daily X pick
  let botWait = null;
  function botPanel() {
    const B = A.bot || {}, box = $("adm-bot"); box.textContent = "";
    const msg = el("span", {class: "muted adm-bot-msg"});
    const head = el("div", {class: "adm-bot-t"}, el("b", {text: "Admin bot"}),
      el("span", {class: "muted", text: "Signups, first sign-ins, failed lookups and the daily X pick, on Telegram. Commands: /stats /waitlist /today."}));
    const btns = el("div", {class: "al-tg-btns"});
    if (!B.configured) {
      box.append(head, el("span", {class: "muted", text: "Not set up: make a second bot with @BotFather and set TELEGRAM_ADMIN_BOT_TOKEN on the server."}));
      return;
    }
    if (B.linked) {
      const test = el("button", {class: "btn alt sm", type: "button", text: "Send a test"});
      test.addEventListener("click", async () => { test.disabled = true; msg.textContent = "";
        try { await postJSON("/api/admin/bot/test", {}); msg.textContent = "Sent. Check Telegram."; } catch (e) { msg.textContent = e.message; }
        test.disabled = false; });
      const off = el("button", {class: "adm-wrm", type: "button", text: "Disconnect"});
      off.addEventListener("click", async () => { try { await postJSON("/api/admin/bot/unlink", {}); reload(); } catch (e) { msg.textContent = e.message; } });
      head.firstChild.textContent = `Admin bot · connected${B.username ? " to @" + B.username : ""}`;
      btns.append(test, off, msg);
    } else {
      const go = el("button", {class: "btn primary sm", type: "button", text: B.username ? `Connect @${B.username}` : "Connect"});
      go.addEventListener("click", async () => {
        msg.textContent = "";
        try {
          const out = await postJSON("/api/admin/bot/link", {});
          window.open(out.url, "_blank", "noopener");
          msg.textContent = "Press Start in Telegram. This updates by itself.";
          clearInterval(botWait); let n = 0;
          botWait = setInterval(async () => { if (++n > 450) return clearInterval(botWait); await reload(); if ((A.bot || {}).linked) clearInterval(botWait); }, 2000);
        } catch (e) { msg.textContent = e.message; }
      });
      btns.append(go, msg);
    }
    box.append(head, btns);
  }
  // where people drop off: each step's bar is relative to the first, with the share of the step before
  function funnel() {
    const F = A.funnel, box = $("adm-funnel"); if (!F) return; box.textContent = "";
    const col = (title, steps) => {
      const top = Math.max(1, steps[0][1]), c = el("section", {class: "panel adm-fun"}, el("b", {class: "adm-fun-t", text: title}));
      steps.forEach(([label, n], i) => {
        const prev = i ? steps[i - 1][1] : null, bar = el("i"); bar.style.width = Math.max(n ? 3 : 0, Math.round(n / top * 100)) + "%";
        c.append(el("div", {class: "adm-fstep"}, el("span", {class: "adm-flabel", text: label}),
          el("span", {class: "adm-fbar"}, bar), el("b", {text: String(n)}),
          el("span", {class: "muted adm-fpct", text: prev ? Math.round(n / prev * 100) + "%" : ""})));
      });
      return c;
    };
    const B = F.signup_by || {}, row = (label, n) => el("div", {class: "adm-fstep"}, el("span", {class: "adm-flabel", text: label}), el("b", {text: String(n || 0)}));
    const how = el("section", {class: "panel adm-fun two"}, el("b", {class: "adm-fun-t", text: "How people sign up"}),
      row("Telegram", B.telegram), row("Email code", B.email), row("New today", B.today));
    // G1: where sign-ups came from: the ?src= tag their browser carried (first tag wins)
    const src = el("section", {class: "panel adm-fun two"}, el("b", {class: "adm-fun-t", text: "Sign-ups by source (?src=)"}));
    for (const r of F.signup_src || []) {
      src.append(el("div", {class: "adm-fstep", title: `${r.signups} signed up, ${r.today} today`},
        el("span", {class: "adm-flabel"}, el("span", {text: r.src || "No tag"}),
          el("span", {class: "muted adm-fsmall", text: ` · ${r.opened} opened · ${r.lookup} looked up · ${r.telegram} Telegram`})),
        el("b", {text: String(r.signups)})));
    }
    if (!(F.signup_src || []).length) src.append(el("span", {class: "muted", text: "No sign-ups yet."}));
    $("adm-fsub").textContent = "% = share of the step before";
    box.append(col("Sign-ups", F.signups || [["Signed up", 0]]), col("Everyone (sign-ups + invited)", F.testers), how, src);
    if ((F.waitlist || [])[0] && F.waitlist[0][1]) box.append(col("Waitlist (closed)", F.waitlist));
  }
  // G1: signed-out views of public /w/ reports (bots left out, one per visitor, report and day)
  function publicViews() {
    const P = A.public_views, box = $("adm-pv"); if (!P || !box) return; box.textContent = "";
    $("adm-pvsub").textContent = `${plural(P.today, "view")} today · ${plural(P.week, "view")} in 7 days`;
    const bars = el("div", {class: "adm-bars"}), max = Math.max(1, ...P.days.map((d) => d.views));
    for (const d of P.days) {
      const day = new Date(d.day + "T00:00:00Z"), b = el("i"); b.style.height = Math.max(d.views ? 6 : 2, Math.round(d.views / max * 100)) + "%";
      bars.append(el("div", {class: "adm-bar", title: `${d.day}: ${plural(d.views, "view")} by ${plural(d.visitors, "visitor")}`},
        el("span", {class: "adm-bar-n", text: d.views ? String(d.views) : ""}), el("span", {class: "adm-bar-c"}, b),
        el("span", {class: "adm-bar-d", text: String(day.getUTCDate())})));
    }
    const top = el("div", {class: "adm-pv-top"}, el("b", {text: "Most viewed, last 30 days"}));
    for (const t of P.top) top.append(el("div", {class: "adm-fstep"},
      el("a", {class: "adm-flabel", href: "/w/" + t.address, text: t.name || shortA(t.address)}), el("b", {text: String(t.views)})));
    if (!P.top.length) top.append(el("span", {class: "muted", text: "No signed-out views yet."}));
    box.append(el("div", {class: "adm-chart-h"}, el("b", {text: "Signed-out report views per day"}), el("span", {class: "muted", text: "last 14 days, UTC · hover for visitors"})), bars, top);
  }
  function apiUsage() {
    const U = A.api, box = $("adm-api"); if (!U) return; box.textContent = "";
    const T = U.today, fmtK = (n) => n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e4 ? Math.round(n / 1e3) + "k" : n.toLocaleString();
    const pct = U.plan_credits ? Math.min(100, U.month_credits / U.plan_credits * 100) : 0;
    const tiles = el("div", {class: "adm-kpis adm-api-k"});
    for (const [n, label] of [[T.helius.toLocaleString(), "Helius calls today"], ["~" + fmtK(T.credits), "Helius credits today"],
      ["~" + fmtK(T.solscan_cu || 0), `Solscan CU today (${T.solscan.toLocaleString()} calls)`], [T.cabalspy.toLocaleString(), "CabalSpy calls today"]])
      tiles.append(el("div", {class: "kpi"}, el("b", {text: n}), el("span", {text: label})));
    const meterBar = el("i"); meterBar.style.width = pct.toFixed(1) + "%";
    if (pct > 80) meterBar.classList.add("hot");
    const month = el("div", {class: "adm-month"}, el("span", {}, el("b", {text: `~${fmtK(U.month_credits)} Helius credits this month`}),
      el("span", {class: "muted", text: U.plan_credits ? ` of ${fmtK(U.plan_credits)} (${pct.toFixed(0)}%)` : ""})), el("span", {class: "adm-mbar"}, meterBar));
    // Solscan: its own numbers (checked hourly) when we have them, else our estimate (100 CU a call)
    const S = U.solscan || {}, L = S.live || null, real = L && L.used != null;
    const used = real ? L.used : (S.month_cu || 0), plan = real && L.remaining != null ? L.used + L.remaining : S.plan_cu;
    const spct = plan ? Math.min(100, used / plan * 100) : 0, sBar = el("i"); sBar.style.width = spct.toFixed(1) + "%";
    if (spct > 80) sBar.classList.add("hot");
    const sNote = real ? ` of ${fmtK(plan)} (${spct.toFixed(0)}%) · ${fmtK(L.remaining)} left · from Solscan ${since(L.fetched_at)}` + (L.error ? " (last check failed)" : "")
      : (plan ? ` of ${fmtK(plan)} (${spct.toFixed(0)}%) · estimated, 100 CU a call` : "");
    const smonth = el("div", {class: "adm-month"}, el("span", {}, el("b", {text: `${real ? "" : "~"}${fmtK(used)} Solscan CU ${real ? "used this cycle" : "this month"}`}),
      el("span", {class: "muted", text: sNote})), el("span", {class: "adm-mbar"}, sBar));
    const bars = el("div", {class: "adm-bars adm-api-bars"}), max = Math.max(1, ...U.days.map((d) => d.credits));
    for (const d of U.days) {
      const day = new Date(d.day + "T00:00:00Z"), b = el("i"); b.style.height = Math.max(d.credits ? 6 : 2, Math.round(d.credits / max * 100)) + "%";
      const kinds = Object.entries(d.kinds || {}).map(([k, n]) => `${k} ${n.toLocaleString()}`).join(", ");
      bars.append(el("div", {class: "adm-bar", title: `${d.day}: ~${d.credits.toLocaleString()} Helius credits (${kinds || "no calls"}); Solscan ${d.solscan} calls (~${(d.solscan_cu || 0).toLocaleString()} CU), CabalSpy ${d.cabalspy}`},
        el("span", {class: "adm-bar-n", text: d.credits ? fmtK(d.credits) : ""}), el("span", {class: "adm-bar-c"}, b),
        el("span", {class: "adm-bar-d", text: String(day.getUTCDate())})));
    }
    $("adm-apisub").textContent = "Helius credits are estimates; Solscan's CU come from Solscan when it answers";
    box.append(tiles, month, smonth, el("div", {class: "adm-chart-h"}, el("b", {text: "Helius credits per day"}), el("span", {class: "muted", text: "last 14 days, UTC · hover for detail"})), bars);
  }
  // scheduled refreshes: when, how the last run went, and Run now
  let nightPoll = null;
  function night() {
    const N = A.nightly, box = $("adm-night"); if (!N) return; box.textContent = "";
    const L = N.last, P = N.progress;
    const head = el("div", {class: "adm-bot-t"}, el("b", {text: "Scheduled refreshes"}),
      el("span", {class: "muted", text: `Every night at ${String(N.hour_utc).padStart(2, "0")}:00 UTC: watched wallets and today's X pick; once a week: KOLs people viewed. ${N.planned} due now.`}));
    const info = el("span", {class: "muted adm-bot-msg"});
    if (P) info.textContent = `Running: ${P.done} of ${P.total} done…`;
    else if (L) info.textContent = `Last run ${since(L.finished)}: ${L.refreshed} of ${L.total} refreshed` + (L.failed && L.failed.length ? `, ${L.failed.length} failed` : "") + `, ${(L.calls || 0).toLocaleString()} API calls.`;
    else info.textContent = "Not run yet.";
    const run = el("button", {class: "btn alt sm", type: "button", text: "Run now", disabled: !!P});
    run.addEventListener("click", async () => { run.disabled = true; try { await postJSON("/api/admin/nightly/run", {}); reload(); } catch (e) { info.textContent = e.message; } });
    box.append(head, el("div", {class: "al-tg-btns"}, info, run));
    clearTimeout(nightPoll); if (P) nightPoll = setTimeout(reload, 5000);
  }
  // X drafts: written at Publish from the frozen report; copied to X by hand, then marked Posted or Skipped
  function xDrafts() {
    const X = A.x, box = $("adm-x"); if (!X) return; box.textContent = "";
    $("adm-xsub").textContent = (X.model ? `Worded by ${X.model}` : "Template wording") + " · checked before you see them · never posted for you"
      + (X.done ? ` · ${X.done} posted or skipped (cleared)` : "");
    if (!X.rows.length) { box.append(el("div", {class: "empty", text: "Nothing waiting. Today's X pick gets a draft thread here and in the admin bot after the nightly run (or Send X draft above)."})); return; }
    for (const d of X.rows) {
      const kol = (d.ref && d.tweets[0] || "").split("\n")[0].replace(/^Today's report: /, "").replace(/\.$/, "");
      const st = {drafted: "Ready to post", failed: "Failed the checker"}[d.status] || d.status;
      const head = el("div", {class: "adm-x-h"}, el("b", {text: kol || "Draft"}),
        el("span", {class: "pill-st st-" + d.status, text: st}), el("span", {class: "muted", text: since(d.created)}));
      const card = el("div", {class: "adm-x-card" + (d.status === "drafted" ? "" : " done")}, head);
      if (d.note) card.append(el("p", {class: "muted adm-x-note", text: d.note}));
      for (const e of d.errors || []) card.append(el("p", {class: "adm-x-err", text: "• " + e}));
      d.tweets.forEach((t, i) => card.append(el("div", {class: "adm-x-post"},
        el("span", {class: "adm-x-n", text: `${i + 1}/${d.tweets.length}`}), el("pre", {text: t}), copyIcon(t, "Copy post " + (i + 1)))));
      const set = async (status) => { try { await postJSON("/api/admin/x/status", {id: d.id, status}); reload(); } catch (_) {} };
      const btns = el("div", {class: "al-tg-btns"});
      if (d.status === "drafted") {
        if (d.intent) btns.append(el("a", {class: "btn alt sm", href: d.intent, target: "_blank", rel: "noopener", text: "Open 1/ on X"}));
        const p = el("button", {class: "btn primary sm", type: "button", text: "Posted"}); p.addEventListener("click", () => set("posted"));
        const k = el("button", {class: "btn ghost sm", type: "button", text: "Skip"}); k.addEventListener("click", () => set("skipped"));
        btns.append(p, k);
      } else {
        const k = el("button", {class: "btn ghost sm", type: "button", text: "Dismiss"}); k.addEventListener("click", () => set("skipped"));
        btns.append(k);
      }
      card.append(btns); box.append(card);
    }
  }
  // daily queues to the admin bot, posted by hand: build-log posts (buildlog/posts.md) and jabs (jabs/posts.md)
  function queuePanel(B, id, title, what, file, url) {
    const box = $(id); if (!B || !box) return; box.textContent = "";
    const head = el("div", {class: "adm-bot-t"}, el("b", {text: title}),
      el("span", {class: "muted", text: `One a day to the admin bot at ${String(B.hour_utc).padStart(2, "0")}:00 UTC${what}. ${B.sent} of ${B.total} sent.`}));
    const info = el("span", {class: "muted adm-bot-msg", text: B.next ? `Next: ${B.next.n ? "#" + B.next.n + " " : ""}${B.next.title}` + (B.last ? ` · last sent ${since(B.last)}` : "") : `Queue empty: add the next one to ${file}.`});
    const go = el("button", {class: "btn alt sm", type: "button", text: "Send next now", disabled: !B.next});
    go.addEventListener("click", async () => { go.disabled = true; try { await postJSON(url, {}); reload(); } catch (e) { info.textContent = e.message; go.disabled = false; } });
    box.append(head, el("div", {class: "al-tg-btns"}, info, go));
  }
  function buildlog() {
    queuePanel(A.buildlog, "adm-bl", "Build log", ", with its image", "buildlog/posts.md", "/api/admin/buildlog/send");
    queuePanel(A.jabs, "adm-jab", "Daily jab", A.jabs && A.jabs.model ? `, then ${A.jabs.model} once the queue is empty` : "",
      "jabs/posts.md", "/api/admin/jab/send");
  }
  function payments() {
    const P = A.payments || {}, box = $("adm-pay"); box.textContent = "";
    if (!P.on) {
      $("adm-paysub").textContent = "off";
      box.append(el("div", {class: "empty", text: "Payments are off: set UTR_PAY_WALLET (the receiving Solana address) and restart."}));
      return;
    }
    $("adm-paysub").textContent = `$${P.month.usd.toFixed(2)} this month (${P.month.paid} paid) · $${P.all.usd.toFixed(2)} all time · to ${shortA(P.wallet)}`;
    const R = P.recent || [];
    if (!R.length && !(P.unmatched || []).length) box.append(el("div", {class: "empty", text: "No payments yet."}));
    for (const o of R) {
      const tag = {paid: ["Paid", "buy"], open: ["Waiting", "new"], expired: ["Quote ran out", "adm-file"], short: ["Underpaid", "adm-paused"],
        late: ["Late", "adm-paused"], cancelled: ["Cancelled", "adm-file"]}[o.status] || [o.status, ""];
      const act = el("span", {class: "adm-pay-act"});
      if (["short", "late", "expired", "cancelled"].includes(o.status)) {
        const b = el("button", {class: "btn ghost sm", type: "button", text: "Credit"});
        b.addEventListener("click", async () => {
          if (!(await confirmModal(`Credit ${o.name}?`, `Gives ${o.name} ${o.plan_name} for ${o.months} month${o.months > 1 ? "s" : ""} as if this payment were complete` +
            (o.note ? ` (${o.note})` : "") + ". Check the wallet first.", "Credit"))) return;
          try { await postJSON("/api/admin/payments/credit", {id: o.id}); reload(); } catch (e) { b.textContent = e.message; }
        });
        act.append(b);
      }
      if (o.signature) act.append(el("a", {class: "txs", href: txUrl(o.signature), ...ext, text: "Tx ↗"}));
      box.append(el("div", {class: "adm-prow"},
        el("span", {class: "adm-who"}, el("span", {class: "adm-nm"}, el("b", {text: o.name}), el("span", {class: "al-tag " + tag[1], text: tag[0]})),
          el("span", {class: "muted", text: `${o.plan_name}, ${o.months} mo · ${since(o.paid || o.created)}` + (o.until && o.status === "paid" ? ` · until ${new Date(o.until * 1000).toLocaleDateString()}` : "") + (o.note ? ` · ${o.note}` : "")})),
        el("span", {class: "adm-st"}, el("b", {text: "$" + o.usd.toFixed(2)}), el("span", {class: "muted mono", text: `${o.received || o.amount} ${o.coin}`})),
        act));
    }
    for (const u of P.unmatched || []) {
      box.append(el("div", {class: "adm-prow"},
        el("span", {class: "adm-who"}, el("span", {class: "adm-nm"}, el("b", {text: "Unmatched"}), el("span", {class: "al-tag adm-paused", text: "No order"})),
          el("span", {class: "muted", text: `From ${shortA(u.payer)} · ${since(u.ts)} · credit the right person's order above if it's theirs`})),
        el("span", {class: "adm-st"}, el("b", {text: u.usdc ? (u.usdc / 1e6).toFixed(6) + " USDC" : (u.lamports / 1e9).toFixed(9) + " SOL"})),
        el("span", {class: "adm-pay-act"}, el("a", {class: "txs", href: txUrl(u.signature), ...ext, text: "Tx ↗"}))));
    }
  }
  function render() { botPanel(); kpis(); bars(); xPick(); night(); xDrafts(); buildlog(); funnel(); publicViews(); payments(); testers(); waitlistRows(); apiUsage(); log(); }
  async function reload() {
    try { const r = await fetch("/api/admin"); if (r.ok) { A = await r.json(); render(); } } catch (_) {}
  }
  // the one-time code view, shared by New tester and New invite code
  function showCode(m, name, code, delivered) {
    m.body.textContent = ""; m.foot.textContent = "";
    if (delivered) m.body.append(el("p", {class: "wl-tg ok", text: "✓ Sent to them on Telegram with a one-tap Sign in button. Nothing else to do."}));
    const msg = `You're invited to the UnderTheRug beta. Sign in at ${location.origin} with this invite code: ${code}`;
    const copy = (text, b, label) => async () => {
      try { await navigator.clipboard.writeText(text); b.textContent = "Copied"; } catch (_) { b.textContent = "Copy failed"; }
      setTimeout(() => { b.textContent = label; }, 1500);
    };
    const c1 = el("button", {class: "btn primary sm", type: "button", text: "Copy code"});
    const c2 = el("button", {class: "btn ghost sm", type: "button", text: "Copy invite message"});
    c1.addEventListener("click", copy(code, c1, "Copy code")); c2.addEventListener("click", copy(msg, c2, "Copy invite message"));
    const done = el("button", {class: "btn ghost sm", type: "button", text: "Done"}); done.addEventListener("click", m.close);
    m.body.append(el("p", {class: "modal-text", text: `${name}'s invite code:`}), el("div", {class: "adm-code mono", text: code}),
      el("div", {class: "adm-copy"}, c1, c2),
      el("p", {class: "muted adm-once", text: "Shown once. Only a hash of it is kept, so if it's lost, make a new code from the tester's edit menu."}));
    m.foot.append(done); setTimeout(() => c1.focus(), 0);
  }
  const numField = (v) => el("input", {class: "field", type: "number", min: 0, max: 100, step: 1, value: String(v), inputmode: "numeric", "aria-label": "Lookups per day"});
  // a plan picker that sets the lookups field to the plan's number when the plan changes (the admin can still type
  // their own); the server stores the plan's own number as "follow the plan"
  const planDaily = (key) => (A.plans.find((p) => p.key === key) || A.plans[0]).daily_lookups;
  function planField(cur, daily) {
    const s = el("select", {class: "field", "aria-label": "Plan"});
    for (const p of A.plans) s.append(el("option", {value: p.key, text: `${p.name} · ${p.daily_lookups}/day, ${p.clusters} clusters`}));
    s.value = cur;
    s.addEventListener("change", () => { daily.value = String(planDaily(s.value)); });
    return s;
  }
  function newModal() {
    const m = openModal("New tester", {onClose: reload});
    const name = el("input", {class: "field", maxlength: 40, placeholder: "Name, e.g. Sam from Discord", "aria-label": "Tester name"});
    const daily = numField(planDaily("rookie")), plan = planField("rookie", daily);
    const err = el("div", {class: "err", role: "alert"});
    const cancel = el("button", {class: "btn ghost sm", type: "button", text: "Cancel"});
    const go = el("button", {class: "btn primary sm", type: "button", text: "Create invite code", disabled: true});
    name.addEventListener("input", () => { go.disabled = !name.value.trim(); });
    const create = async () => {
      if (!name.value.trim()) return;
      go.disabled = true; err.textContent = "";
      try { const out = await postJSON("/api/admin/testers/create", {name: name.value, plan: plan.value, daily_lookups: +daily.value}); showCode(m, name.value.trim(), out.code); }
      catch (e) { err.textContent = e.message; go.disabled = false; }
    };
    name.addEventListener("keydown", (e) => { if (e.key === "Enter") create(); });
    cancel.addEventListener("click", m.close); go.addEventListener("click", create);
    m.body.append(el("div", {class: "m-label", text: "Name"}), name, el("div", {class: "m-label", text: "Plan"}), plan,
      el("div", {class: "m-label", text: "Lookups per day"}), daily, err);
    m.foot.append(cancel, go);
    setTimeout(() => name.focus(), 0);
  }
  function editModal(t) {
    const m = openModal("Edit " + t.name, {onClose: reload});
    const name = el("input", {class: "field", maxlength: 40, value: t.name, "aria-label": "Tester name"});
    const daily = numField(t.daily_lookups), plan = planField(t.plan, daily);
    const active = sw(!t.disabled, "Can sign in");
    const founding = sw(!!t.founding, "Founding tester");
    const err = el("div", {class: "err", role: "alert"});
    const cancel = el("button", {class: "btn ghost sm", type: "button", text: "Cancel"});
    const go = el("button", {class: "btn primary sm", type: "button", text: "Save"});
    const save = async () => {
      go.disabled = true; err.textContent = "";
      try {
        await postJSON("/api/admin/testers/update", {id: t.id, name: name.value, plan: plan.value, daily_lookups: +daily.value, disabled: !active.value});
        if (founding.value !== !!t.founding) await postJSON("/api/admin/testers/founding", {id: t.id, on: founding.value});
        m.close();
      }
      catch (e) { err.textContent = e.message; go.disabled = false; }
    };
    cancel.addEventListener("click", m.close); go.addEventListener("click", save);
    m.body.append(el("div", {class: "m-label", text: "Name"}), name, el("div", {class: "m-label", text: "Plan"}), plan,
      el("div", {class: "m-label", text: "Lookups per day"}), daily,
      el("div", {class: "opt"}, el("span", {class: "opt-t"}, el("b", {text: "Can sign in"}),
        el("span", {class: "muted", text: "Off pauses them: signed out on their next click, their data kept."})), active),
      el("div", {class: "opt"}, el("span", {class: "opt-t"}, el("b", {text: "Founding tester"}),
        el("span", {class: "muted", text: "Detective free for 3 months (given once, on Save), then the normal price if they pay."})), founding));
    if (t.source !== "file") {
      const nc = el("button", {class: "btn ghost sm", type: "button", text: "New invite code"});
      nc.addEventListener("click", async () => {
        if (nc.dataset.sure !== "1") { nc.dataset.sure = "1"; nc.textContent = "Old code stops working. Confirm"; return; }
        nc.disabled = true; err.textContent = "";
        try { const out = await postJSON("/api/admin/testers/code", {id: t.id}); showCode(m, t.name, out.code); }
        catch (e) { err.textContent = e.message; nc.disabled = false; }
      });
      if (t.source === "app") m.body.append(el("div", {class: "adm-nc"}, nc, el("span", {class: "muted", text: "For a lost code. They stay signed in."})));
      const del = el("button", {class: "btn danger sm", type: "button", text: "Delete tester"});
      del.addEventListener("click", async () => {
        if (!(await confirmModal(`Delete ${t.name}?`, "Permanently deletes their account, lookup history, saved wallet names, clusters, " +
          "Telegram link and waitlist entry. They can sign up again. This can't be undone.", "Delete"))) return;
        try { await postJSON("/api/admin/delete", {id: t.id}); m.close(); } catch (e) { err.textContent = e.message; }
      });
      m.body.append(el("div", {class: "adm-nc"}, del, el("span", {class: "muted", text: "Gone for good, with everything stored for them."})));
    }
    m.body.append(err);
    m.foot.append(cancel, go);
  }
  $("adm-new").addEventListener("click", newModal);
  render();
  setInterval(() => { if (!document.hidden && !document.body.classList.contains("modal-open")) reload(); }, 30000);
}

// ---------- QR codes (ISO/IEC 18004: byte mode, error correction M, versions 1-40, best of the 8 masks).
// Our own encoder, no library: returns a square boolean matrix for the text (UTF-8).
const QR = (() => {
  const ECC = [-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28];
  const BLOCKS = [-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49];
  const rawModules = (v) => { let r = (16 * v + 128) * v + 64; if (v >= 2) { const n = Math.floor(v / 7) + 2; r -= (25 * n - 10) * n - 55; if (v >= 7) r -= 36; } return r; };
  const dataCodewords = (v) => Math.floor(rawModules(v) / 8) - ECC[v] * BLOCKS[v];
  const gmul = (x, y) => { let z = 0; for (let i = 7; i >= 0; i--) { z = (z << 1) ^ ((z >>> 7) * 0x11D); z ^= ((y >>> i) & 1) * x; } return z & 0xFF; };
  function divisor(deg) {
    const r = new Array(deg).fill(0); r[deg - 1] = 1; let root = 1;
    for (let i = 0; i < deg; i++) { for (let j = 0; j < deg; j++) { r[j] = gmul(r[j], root); if (j + 1 < deg) r[j] ^= r[j + 1]; } root = gmul(root, 2); }
    return r;
  }
  function remainder(data, div) {
    const r = new Array(div.length).fill(0);
    for (const b of data) { const f = b ^ r.shift(); r.push(0); div.forEach((c, i) => { r[i] ^= gmul(c, f); }); }
    return r;
  }
  function encode(text) {
    const bytes = Array.from(new TextEncoder().encode(text));
    let v = 1;
    for (; v <= 40; v++) if (4 + (v < 10 ? 8 : 16) + 8 * bytes.length <= dataCodewords(v) * 8) break;
    if (v > 40) throw new Error("too long for a QR code");
    const bits = [], put = (val, n) => { for (let i = n - 1; i >= 0; i--) bits.push((val >>> i) & 1); };
    put(4, 4); put(bytes.length, v < 10 ? 8 : 16); bytes.forEach((b) => put(b, 8));
    const cap = dataCodewords(v) * 8;
    put(0, Math.min(4, cap - bits.length)); put(0, (8 - bits.length % 8) % 8);
    for (let p = 0xEC; bits.length < cap; p ^= 0xEC ^ 0x11) put(p, 8);
    const data = []; for (let i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8).join(""), 2));
    // split into blocks, add error correction, interleave
    const nb = BLOCKS[v], el = ECC[v], raw = Math.floor(rawModules(v) / 8), nShort = nb - raw % nb, shortLen = Math.floor(raw / nb);
    const div = divisor(el), blocks = [];
    for (let i = 0, k = 0; i < nb; i++) {
      const d = data.slice(k, k + shortLen - el + (i < nShort ? 0 : 1)); k += d.length;
      const e = remainder(d, div); if (i < nShort) d.push(0); blocks.push(d.concat(e));
    }
    const cw = [];
    for (let i = 0; i < blocks[0].length; i++) blocks.forEach((b, j) => { if (i !== shortLen - el || j >= nShort) cw.push(b[i]); });
    // the grid
    const size = v * 4 + 17, mod = [], fn = [];
    for (let y = 0; y < size; y++) { mod.push(new Array(size).fill(false)); fn.push(new Array(size).fill(false)); }
    const set = (x, y, d) => { mod[y][x] = d; fn[y][x] = true; };
    for (let i = 0; i < size; i++) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
    for (const [cx, cy] of [[3, 3], [size - 4, 3], [3, size - 4]])
      for (let dy = -4; dy <= 4; dy++) for (let dx = -4; dx <= 4; dx++) {
        const x = cx + dx, y = cy + dy, d = Math.max(Math.abs(dx), Math.abs(dy));
        if (x >= 0 && x < size && y >= 0 && y < size) set(x, y, d !== 2 && d !== 4);
      }
    if (v > 1) {
      const n = Math.floor(v / 7) + 2, step = Math.floor((v * 8 + n * 3 + 5) / (n * 4 - 4)) * 2, pos = [6];
      for (let p = size - 7; pos.length < n; p -= step) pos.splice(1, 0, p);
      pos.forEach((a, i) => pos.forEach((b, j) => {
        if ((i === 0 && j === 0) || (i === 0 && j === n - 1) || (i === n - 1 && j === 0)) return;
        for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) set(a + dx, b + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
      }));
    }
    const format = (mask) => {
      const d = mask; let r = d; for (let i = 0; i < 10; i++) r = (r << 1) ^ ((r >>> 9) * 0x537);   // level M = 00
      const b = ((d << 10) | r) ^ 0x5412, bit = (i) => ((b >>> i) & 1) === 1;
      for (let i = 0; i <= 5; i++) set(8, i, bit(i));
      set(8, 7, bit(6)); set(8, 8, bit(7)); set(7, 8, bit(8));
      for (let i = 9; i < 15; i++) set(14 - i, 8, bit(i));
      for (let i = 0; i < 8; i++) set(size - 1 - i, 8, bit(i));
      for (let i = 8; i < 15; i++) set(8, size - 15 + i, bit(i));
      set(8, size - 8, true);
    };
    format(0);
    if (v >= 7) {
      let r = v; for (let i = 0; i < 12; i++) r = (r << 1) ^ ((r >>> 11) * 0x1F25);
      const b = (v << 12) | r;
      for (let i = 0; i < 18; i++) { const d = ((b >>> i) & 1) === 1, a = size - 11 + i % 3, c = Math.floor(i / 3); set(a, c, d); set(c, a, d); }
    }
    for (let right = size - 1, i = 0; right >= 1; right -= 2) {
      if (right === 6) right = 5;
      for (let vert = 0; vert < size; vert++) for (let j = 0; j < 2; j++) {
        const x = right - j, y = ((right + 1) & 2) === 0 ? size - 1 - vert : vert;
        if (!fn[y][x] && i < cw.length * 8) { mod[y][x] = ((cw[i >>> 3] >>> (7 - (i & 7))) & 1) === 1; i++; }
      }
    }
    const MASKS = [(x, y) => (x + y) % 2 === 0, (x, y) => y % 2 === 0, (x) => x % 3 === 0, (x, y) => (x + y) % 3 === 0,
      (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0, (x, y) => x * y % 2 + x * y % 3 === 0,
      (x, y) => (x * y % 2 + x * y % 3) % 2 === 0, (x, y) => ((x + y) % 2 + x * y % 3) % 2 === 0];
    const apply = (m) => { for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (!fn[y][x] && MASKS[m](x, y)) mod[y][x] = !mod[y][x]; };
    const penalty = () => {  // runs of 5+, 2x2 blocks, dark/light balance (finder-like patterns left out)
      let p = 0, dark = 0;
      for (let a = 0; a < size; a++) {
        let rr = 1, rc = 1;
        for (let b = 1; b < size; b++) {
          if (mod[a][b] === mod[a][b - 1]) { rr++; if (rr === 5) p += 3; else if (rr > 5) p++; } else rr = 1;
          if (mod[b][a] === mod[b - 1][a]) { rc++; if (rc === 5) p += 3; else if (rc > 5) p++; } else rc = 1;
        }
      }
      for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
        if (mod[y][x]) dark++;
        if (x && y && mod[y][x] === mod[y - 1][x] && mod[y][x] === mod[y][x - 1] && mod[y][x] === mod[y - 1][x - 1]) p += 3;
      }
      return p + Math.floor(Math.abs(dark * 20 - size * size * 10) / (size * size)) * 10;
    };
    let best = 0, bestP = Infinity;
    for (let m = 0; m < 8; m++) { apply(m); format(m); const pp = penalty(); if (pp < bestP) { best = m; bestP = pp; } apply(m); }
    apply(best); format(best);
    return mod;
  }
  function svg(text, px) {  // dark modules on a white square with the 4-module quiet zone scanners need
    const m = encode(text), n = m.length + 8, s = mk("svg", {viewBox: `0 0 ${n} ${n}`, width: px, height: px, class: "qr", role: "img", "aria-label": "QR code"});
    mk("rect", {width: n, height: n, fill: "#fff"}, s);
    let d = ""; m.forEach((row, y) => row.forEach((on, x) => { if (on) d += `M${x + 4} ${y + 4}h1v1h-1z`; }));
    mk("path", {d, fill: "#000", "shape-rendering": "crispEdges"}, s);
    return s;
  }
  return {encode, svg};
})();

// ---------- Solana browser wallets (Wallet Standard: Phantom, Solflare, Backpack, MetaMask...). No library: the
// page asks each installed wallet to register, then hands it a transaction the server built, to sign and send.
const Wallets = (() => {
  const list = [], subs = [];
  const api = {register(...ws) {
    for (const w of ws) if (!list.includes(w)) list.push(w);
    subs.forEach((f) => f()); return () => {};
  }};
  addEventListener("wallet-standard:register-wallet", (e) => { try { e.detail(api); } catch (_) {} });
  try { dispatchEvent(new CustomEvent("wallet-standard:app-ready", {detail: api})); } catch (_) {}
  const usable = () => list.filter((w) => w.features && w.features["standard:connect"] && w.features["solana:signAndSendTransaction"]
    && (w.chains || []).some((c) => c === "solana:mainnet" || c === "solana:mainnet-beta"));
  return {usable, onChange: (f) => subs.push(f)};
})();
const b64bytes = (b) => Uint8Array.from(atob(b), (c) => c.charCodeAt(0));

// ---------- Plan page: crypto checkout (payments.py). Prices, the open order and its status come from the server.
function pagePlan() {
  let P = D, months = 1, coin = "USDC", poll = null, tick = null;
  const day = (ts) => new Date(ts * 1000).toLocaleDateString(undefined, {month: "short", day: "numeric", year: "numeric"});
  const money = (c) => "$" + (c / 100).toFixed(c % 100 ? 2 : 0);
  const FEAT = {rookie: ["Every scanned report", "1 new lookup a day", "2 watched clusters"],
    detective: ["Daily refreshes, new side wallets as they're funded", "2 new lookups a day", "5 watched clusters, sell alerts"],
    chief: ["Everything in Detective", "10 new lookups a day, front of the queue", "20 watched clusters"]};
  const pay = P.pay || {}, st = pay.state || {};
  const solUsd = pay.sol_usd || null;
  const sol = (c) => { const v = Math.round(c / 100 / solUsd * 1e4) / 1e4; return (v >= 1 ? v.toFixed(2) : v.toFixed(4).replace(/0+$/, "")) + " SOL"; };
  function head() {
    const cur = P.plans.find((p) => p.key === P.plan) || P.plans[0];
    const h = $("pl-h1"); h.textContent = "";
    if (P.admin) h.append("You're an ", el("span", {class: "pl-name", text: "admin"}), ".");
    else h.append("You're on ", el("span", {class: "pl-name pl-" + cur.key, text: cur.name}), ".");
    let sub = P.admin ? "Admins have no limits." : st.until ? `${cur.name} until ${day(st.until)}. Pay again any time to add to it.`
      : P.plan !== "rookie" ? `${cur.name} was given to you, with no end date.` : "Free, for as long as you like. Upgrade for fresher data and more lookups.";
    if (!pay.on && !P.admin) sub += " Paying for a plan opens soon.";
    $("pl-sub").textContent = sub;
  }
  function segs() {
    if (!pay.on || P.admin) return;
    $("pl-tools").hidden = false;
    const mb = $("pl-months"), cb = $("pl-coin"); mb.textContent = ""; cb.textContent = "";
    for (const m of [1, 3, 12]) {
      const off = (pay.discounts || {})[m] || 0;
      const b = el("button", {type: "button", "aria-pressed": String(m === months), "aria-label": `${m} month${m > 1 ? "s" : ""}` + (off ? `, ${off}% off` : "")},
        el("span", {text: m === 1 ? "Monthly" : `${m} months`}), off ? el("span", {class: "pl-save", text: `−${off}%`}) : null);
      b.addEventListener("click", () => { months = m; segs(); cards(); }); mb.append(b);
    }
    for (const c of pay.coins || []) {
      const b = el("button", {type: "button", class: "pl-c-" + c.toLowerCase(), "aria-pressed": String(c === coin)},
        el("i", {class: "pl-dot", "aria-hidden": "true"}), c);
      b.addEventListener("click", () => { coin = c; segs(); cards(); }); cb.append(b);
    }
  }
  function cards() {
    const box = $("pl-cards"); box.textContent = "";
    const inSol = coin === "SOL" && solUsd, off = (pay.discounts || {})[months] || 0;
    const fmt = (c) => (inSol ? sol(c) : money(c));
    for (const p of P.plans) {
      const cents = p.usd ? (((pay.prices || {})[p.key] || {})[months] ?? Math.round(p.cents * months * (100 - off) / 100)) : 0;
      const was = p.was_cents ? Math.round(p.was_cents * months * (100 - off) / 100) : 0;
      const promo = was > cents;
      // in SOL the dollar price (struck launch price included) moves to the line under it
      const price = el("h4", {class: "pl-price"}, promo && !inSol ? el("s", {class: "pl-was", text: money(was)}) : null,
        el("span", {text: p.usd ? fmt(cents) : "$0"}), inSol && p.usd ? el("sup", {class: "pl-ast", text: "*"}) : null,
        p.usd ? el("small", {text: months === 1 ? "/month" : ` for ${months} months`}) : null);
      const bits = !p.usd ? [] : [inSol && promo ? el("s", {class: "pl-was sm", text: money(was)}) : null, [inSol ? money(cents) : "", months > 1 ? `${money(Math.round(cents / months))} a month` : ""].filter(Boolean).join(" · ") || null,
        off ? el("span", {class: "pl-save", text: `save ${off}%`}) : null].filter((x) => x != null);
      const per = bits.length ? el("div", {class: "pl-per"}, ...bits) : null;
      const name = el("div", {class: "n"}, p.name + (p.key === P.plan ? " · yours" : ""), promo ? el("span", {class: "pl-launch", text: "Launch price"}) : null);
      const card = el("div", {class: "s" + (p.key === P.plan ? " pick" : "")}, name, price, per,
        el("ul", {}, ...(FEAT[p.key] || []).map((f) => el("li", {text: f}))));
      if (p.usd && pay.on && !P.admin) {
        const label = p.key === P.plan && st.until ? `Add ${months === 1 ? "a month" : months + " months"}` : `Get ${p.name}`;
        const b = el("button", {class: "btn primary sm pl-buy", type: "button", text: label});
        b.addEventListener("click", () => buy(p.key, b)); card.append(b);
      }
      box.append(card);
    }
    const fn = $("pl-foot");
    fn.hidden = coin !== "SOL" || !pay.on || P.admin;
    fn.textContent = !solUsd ? "No SOL price right now, so prices show in dollars. You can still pick SOL: the amount is quoted when you pick a plan."
      : `* In SOL at today's price (1 SOL ≈ ${money(Math.round(solUsd * 100))}). The SOL amount moves with the SOL price; yours is fixed for 30 minutes when you pick a plan. Plans are priced in dollars.`;
  }
  async function buy(plan, b) {
    $("pl-err").textContent = ""; b.disabled = true;
    try { const out = await postJSON("/api/pay/order/new", {plan, months, coin}); showOrder(out.order); }
    catch (e) { $("pl-err").textContent = e.message; }
    b.disabled = false;
  }
  function copyBtn(text, label) {
    const b = el("button", {class: "btn ghost sm", type: "button", text: label});
    b.addEventListener("click", async () => { const ok = await copyText(text); b.textContent = ok ? "Copied" : "Copy failed"; setTimeout(() => { b.textContent = label; }, 1400); });
    return b;
  }
  function showOrder(o) {
    clearInterval(poll); clearInterval(tick);
    const box = $("pl-order"); box.textContent = ""; box.hidden = !o;
    if (!o) return;
    const what = `${o.plan_name}, ${o.months} month${o.months > 1 ? "s" : ""} · $${o.usd.toFixed(2)}`;
    if (o.status === "paid") {
      box.append(el("h2", {text: "Paid. Thank you!"}), el("p", {text: `${what}. Your plan now runs until ${day(o.until)}.`}),
        el("a", {class: "txs", href: txUrl(o.signature), ...ext, text: "See the transaction on Solscan ↗"}));
      setTimeout(() => location.reload(), 2500);
      return;
    }
    if (o.status !== "open") {
      const why = {short: "The payment was less than the amount asked. We've been told and will sort it out.",
        late: "The payment arrived after the quote ran out. We've been told and will sort it out.",
        expired: "This quote ran out. Pick a plan again for a fresh one (if you already sent the payment, it will still be found).",
        cancelled: "Cancelled."}[o.status] || o.status;
      box.append(el("h2", {text: what}), el("p", {class: "muted", text: why}));
      return;
    }
    const left = el("b", {class: "pl-left"});
    const cancel = el("button", {class: "btn ghost sm", type: "button", text: "Cancel"});
    cancel.addEventListener("click", async () => { try { await postJSON("/api/pay/order/cancel", {id: o.id}); } catch (_) {} showOrder(null); });
    const msg = el("div", {class: "pl-msg", role: "status"});
    const wbox = el("div", {class: "pl-wallets"});
    async function payWith(w, b) {
      msg.className = "pl-msg"; msg.textContent = `Opening ${w.name}…`; b.disabled = true;
      try {
        const {accounts} = await w.features["standard:connect"].connect();
        const acct = (accounts || [])[0];
        if (!acct) throw new Error(`${w.name} didn't share a Solana account.`);
        const out = await postJSON("/api/pay/order/tx", {id: o.id, payer: acct.address});
        msg.textContent = `Approve ${out.amount} ${out.coin} in ${w.name}…`;
        const chain = (w.chains || []).includes("solana:mainnet") ? "solana:mainnet" : "solana:mainnet-beta";
        await w.features["solana:signAndSendTransaction"].signAndSendTransaction({account: acct, chain, transaction: b64bytes(out.tx)});
        msg.className = "pl-msg ok"; msg.textContent = "Sent. Waiting for it to confirm on-chain (a few seconds)…";
      } catch (e) {
        const rejected = /reject|denied|cancel/i.test((e && (e.message || e.name)) || "");
        msg.className = "pl-msg err"; msg.textContent = rejected ? "Cancelled in the wallet. Nothing was sent." : (e.message || "The wallet couldn't send it.");
      }
      b.disabled = false;
    }
    const drawWallets = () => {
      wbox.textContent = "";
      for (const w of Wallets.usable()) {
        const b = el("button", {class: "btn primary pl-wbtn", type: "button"});
        if (w.icon) b.append(el("img", {src: w.icon, alt: "", width: 20, height: 20}));
        b.append(`Pay with ${w.name}`);
        b.addEventListener("click", () => payWith(w, b)); wbox.append(b);
      }
      wbox.hidden = !wbox.childElementCount;
    };
    drawWallets(); Wallets.onChange(drawWallets);
    const byHand = el("details", {class: "pl-hand"}, el("summary", {text: "Paying from an exchange, or typing it in by hand?"}),
      el("p", {class: "muted", text: "Send exactly this amount: the extra digits (under 1¢) are how we know it's you, since a hand-typed payment carries no reference."}),
      el("div", {class: "pl-amt"}, el("b", {class: "mono", text: `${o.amount} ${o.coin}`}), copyBtn(o.amount, "Copy amount")),
      el("div", {class: "m-label", text: "To" + (o.coin === "USDC" ? " (USDC on Solana only)" : "")}),
      el("div", {class: "pl-amt"}, el("span", {class: "mono pl-addr", text: o.wallet}), copyBtn(o.wallet, "Copy address")));
    box.append(el("div", {class: "pl-oh"}, el("h2", {}, `Pay ${o.pay_amount} ${o.coin}`), el("span", {class: "muted"}, "Quote holds for ", left)),
      el("p", {class: "muted", text: `${what}` + (o.coin === "SOL" && o.sol_usd ? ` · SOL at $${o.sol_usd.toFixed(2)}` : "")}),
      wbox, msg,
      el("div", {class: "pl-qr"}, QR.svg(o.url, 196), el("span", {class: "muted"},
        "On your phone? Scan this with Phantom, Solflare or any Solana Pay wallet: the amount is filled in. ",
        el("a", {class: "txs", href: o.url, text: "Open in a wallet app"}))),
      byHand,
      el("div", {class: "pl-go"}, cancel, el("span", {class: "pl-wait"}, el("span", {class: "live-dot"}), "Waiting for the payment…")));
    const t = () => { const s = o.expires - Date.now() / 1000; left.textContent = s > 0 ? clock(s) : "0:00"; };
    t(); tick = setInterval(t, 1000);
    poll = setInterval(async () => {
      try { const r = await fetch("/api/pay/order?id=" + encodeURIComponent(o.id)); if (!r.ok) return;
        const d = await r.json(); if (d.order && d.order.status !== "open") showOrder(d.order); } catch (_) {}
    }, 4000);
  }
  function hist() {
    const box = $("pl-hist"); box.textContent = ""; const H = pay.history || [];
    box.hidden = !H.length;
    for (const o of H) box.append(el("div", {class: "pl-row"},
      el("span", {text: new Date((o.paid || o.created) * 1000).toLocaleDateString()}),
      el("span", {text: `${o.plan_name}, ${o.months} mo`}), el("span", {class: "mono", text: `${o.amount} ${o.coin}`}),
      el("span", {class: o.status === "paid" ? "pl-ok" : "pl-warn", text: o.status === "paid" ? "Paid" : o.status === "short" ? "Underpaid" : "Late"}),
      o.signature ? el("a", {class: "txs", href: txUrl(o.signature), ...ext, text: "Solscan ↗"}) : el("span")));
  }
  head(); segs(); cards(); hist(); showOrder(pay.order);
}

function pageRunnersUser() {
  // What signed-in users see (owner, 2026-12-14): only tokens that scored 80+, each followed for 24 h from that
  // moment: market cap then and now, its best move, a status stamp, the KOLs in. A new 80+ token pops a toast + sound
  // while the page is open. Same live stream as the admin board (the server sends this view only).
  const money = (n) => (n == null ? "–" : usdShort(n));
  const since = (t) => { const s = Math.max(0, Date.now() / 1000 - t); return s < 60 ? "just now" : s < 5400 ? Math.round(s / 60) + " min ago" : s < 172800 ? Math.round(s / 3600) + " h ago" : Math.round(s / 86400) + " days ago"; };
  // stamps (owner, 2026-12-14): live leads only get "Hot" (heating up since the lead); a closed lead is Solved (hit
  // 2x: + its best move) or Lost (where it closed). One that closed up but short of 2x says "No 2x" (never "Lost +20%").
  const pctS = (p) => (p > 0 ? "+" : "") + Number(p).toLocaleString() + "%";
  const stamp = (r) => {
    if (r.open) return r.hot ? ["Hot", " hot"] : null;
    if (r.result === "solved") return [`Solved (${pctS(r.pct)})`, ""];
    if (r.pct != null && r.pct < 0) return [`Lost (${pctS(r.pct)})`, " warn"];
    return [r.pct != null ? `No 2x (${pctS(r.pct)})` : "No 2x", " warn"];
  };
  let seen = null, last = null;
  const pic = (r) => { const sym = (r.symbol || "?").replace(/^\$/, "");
    const i = el("img", {class: "rn-img", alt: "", src: r.img || "", loading: "lazy"});
    i.addEventListener("error", () => { i.replaceWith(el("span", {class: "rn-img init", text: sym.slice(0, 2).toUpperCase()})); }, {once: true});
    return r.img ? i : el("span", {class: "rn-img init", text: sym.slice(0, 2).toUpperCase()}); };
  function card(r, fresh) {
    const sp = stamp(r);
    const xs = (x) => (x == null ? "" : ` (${x >= 10 ? Math.round(x) : x}x)`);
    return el("div", {class: "rn-item rn-call" + (fresh ? " new" : "")},
      el("div", {class: "rn-c"}, pic(r),
        el("span", {class: "rn-tok"}, el("b", {text: "$" + (r.symbol || shortA(r.mint))}),
          el("small", {text: (r.open ? "lead " : "closed · lead ") + since(r.ts)})),
        el("span", {class: "rn-n rn-then"}, el("b", {text: money(r.fdv)}), el("small", {text: "mcap at the lead"})),
        r.open ? el("span", {class: "rn-n"}, el("b", {class: r.x_now >= 1 ? "up" : r.x_now != null ? "down" : "", text: money(r.fdv_now) + xs(r.x_now)}), el("small", {text: "now"}))
          : r.result === "solved" || r.fdv_now == null ? el("span", {class: "rn-n"}, el("b", {class: r.result === "solved" ? "up" : "", text: money(r.peak_fdv) + xs(r.peak_x)}), el("small", {text: "peak mcap"}))
          : el("span", {class: "rn-n"}, el("b", {class: r.x_now >= 1 ? "up" : "down", text: money(r.fdv_now) + xs(r.x_now)}), el("small", {text: "at close"})),
        el("span", {class: "rn-n rn-best"}, el("b", {text: r.peak_x ? r.peak_x + "x" : "–"}), el("small", {text: "best"})),
        el("span", {class: "rn-stamps"}, sp ? el("span", {class: "stamp-tag xs" + sp[1], text: sp[0]}) : null)),
      el("div", {class: "rn-c2 muted"},
        (r.kols || []).length ? el("span", {}, "KOLs in: ", el("b", {text: r.kols.join(", ")})) : null,
        el("span", {class: "rn-links"},
          el("a", {href: "https://dexscreener.com/solana/" + encodeURIComponent(r.mint), ...ext, text: "Chart ↗"}), " · ",
          el("a", {href: SOLSCAN + "token/" + encodeURIComponent(r.mint), ...ext, text: "Solscan ↗"}), " · ", copyIcon(r.mint, "Copy CA"))));
  }
  // No open lead: an "on the case" panel instead of a blank list. A magnifier sweeps a strip of recent lead tickers
  // (still under reduced motion), what Sherlock is watching right now (counts), the last closed case, and two ways
  // to act: Telegram for new leads (the strip above) and Alerts to follow specific KOLs.
  function idle(d, past) {
    const w = d.watching || {}, n = (x) => Number(x || 0).toLocaleString();
    const syms = [...new Set((d.calls || []).map((c) => "$" + (c.symbol || shortA(c.mint))))].slice(0, 12);
    const strip = (cls) => el("div", {class: "rn-strip " + cls}, ...[...syms, ...syms, ...syms].map((x) => el("span", {text: x})));
    const lastCase = past.find((c) => c.result === "solved") || past[0];
    const caseLine = lastCase ? el("div", {class: "rn-idle-case"}, el("span", {class: "muted", text: "Last case closed · "}),
      el("b", {text: "$" + (lastCase.symbol || shortA(lastCase.mint))}), " ",
      (() => { const sp = stamp(lastCase); return sp ? el("span", {class: "stamp-tag xs" + sp[1], text: sp[0]}) : null; })(),
      el("span", {class: "muted", text: " " + since(lastCase.ts)})) : null;
    const acts = el("div", {class: "rn-idle-acts"});
    if (D.alerts) acts.append(el("a", {class: "btn primary sm", href: "/alerts", text: "Track a KOL's wallets"}),
      el("span", {class: "muted", text: "Pick traders on Alerts and get pinged when they or their side wallets buy."}));
    return el("div", {class: "rn-idle"},
      el("div", {class: "rn-scope", "aria-hidden": "true"}, strip("a"), strip("b"), strip("c"), el("span", {class: "rn-glass"})),
      el("div", {class: "rn-idle-txt"},
        el("span", {class: "stamp-tag xs", text: "On the case"}),
        el("h3", {text: "No open leads right now."}),
        el("p", {text: (w.tokens ? `Sherlock is watching ${n(w.tokens)} hot tokens` : "Sherlock is watching every hot token") +
          (w.wallets ? ` and ${n(w.wallets)} KOL wallets.` : " for KOL wallets.") +
          " A lead shows up here the moment KOL money moves in early, and on Telegram if you switch it on."}),
        caseLine, acts));
  }
  function draw(d) {
    if (!d) return;
    last = d;
    $("rn-err").textContent = d.on ? "" : "Sherlock is off right now.";
    if (!d.on) return;
    const C = d.calls || [];
    const fresh = seen ? C.filter((r) => !seen.has(r.mint)) : [];
    seen = new Set(C.map((r) => r.mint));
    const now = C.filter((r) => r.open), past = C.filter((r) => !r.open);
    $("rn-calls").replaceChildren(...(now.length ? now.map((r) => card(r, fresh.includes(r))) : [idle(d, past)]));
    $("rn-past").replaceChildren(...(past.length ? past.map((r) => card(r, false)) : [el("p", {class: "muted rn-empty", text: "None yet."})]));
    for (const r of fresh) {   // a new lead while the page is open: toast + the alert sound
      toastBox(el("span", {class: "toast-in"}, el("span", {class: "toast-top"}, el("span", {class: "al-cl", text: "Sherlock"}),
        el("span", {class: "al-tag buy", text: "New lead"})), el("span", {}, el("b", {text: "$" + (r.symbol || shortA(r.mint))}),
        ` · ${money(r.fdv)} mcap` + ((r.kols || []).length ? ` · ${r.kols.slice(0, 3).join(", ")} in` : ""))),
      () => { const c = document.querySelector(".rn-call"); if (c) c.scrollIntoView({behavior: reduce ? "auto" : "smooth", block: "center"}); });
    }
    if (fresh.length) AlertBus.pop();
  }
  let live = false;
  const state = (on) => { live = on; const s = $("rn-state"); s.textContent = on ? "Live" : "Reconnecting"; s.classList.toggle("warn", !on); };
  setInterval(() => { $("rn-ago").textContent = last && last.updated ? "updated " + since(last.updated) : "waiting for the first scan"; }, 1000);
  // Telegram: a message for each new lead, opt-in. Not connected yet: the alerts bot's Connect flow, then switch on.
  const tgBox = $("rn-tg");
  function drawTg(t) {
    if (!t || !t.configured) { tgBox.hidden = true; return; }
    tgBox.hidden = false;
    tgBox.textContent = "";
    const msg = el("span", {class: "muted rn-tg-msg"});
    if (t.guest) {   // signed out: leads here with a sound while the page is open; Telegram needs an account
      tgBox.append(el("b", {text: "Get new leads on Telegram"}),
        el("span", {class: "muted", text: " · free with an account. Or leave this page open: each new lead pops up here with a sound."}),
        el("a", {class: "btn primary sm", href: "/#signin", text: "Sign up free"}));
      return;
    }
    if (!t.linked) {
      const on = el("button", {class: "btn primary sm", type: "button", text: "Connect Telegram"});
      on.addEventListener("click", async () => {
        on.disabled = true;
        try {
          const out = await postJSON("/api/telegram/link");
          window.open(out.url, "_blank", "noopener");
          msg.textContent = "";
          msg.append("Tap Start in Telegram. This updates by itself. ", el("a", {href: out.url, target: "_blank", rel: "noopener", text: "Open the bot again ↗"}));
          waitForLink(Date.now() + 15 * 60000);
        } catch (e) { msg.textContent = e.message; }
        on.disabled = false;
      });
      tgBox.append(el("b", {text: "Get new leads on Telegram"}), el("span", {class: "muted", text: " · one tap, no phone number shared with us."}), on, msg);
      return;
    }
    const sw = el("button", {class: "btn sm " + (t.on ? "ghost" : "primary"), type: "button", text: t.on ? "Turn off" : "Turn on"});
    sw.addEventListener("click", async () => {
      sw.disabled = true;
      try { drawTg(await postJSON("/api/telegram/sherlock", {on: !t.on})); } catch (e) { msg.textContent = e.message; sw.disabled = false; }
    });
    tgBox.append(el("b", {text: t.on ? "Telegram alerts on" : "Telegram alerts off"}),
      el("span", {class: "muted", text: t.on ? " · each new lead arrives in your chat with the bot." : " · get each new lead in your chat with the bot."}), sw, msg);
  }
  let tgTimer = null;
  function waitForLink(until) {
    clearTimeout(tgTimer);
    tgTimer = setTimeout(async () => {
      try { const r = await fetch("/api/sherlock/telegram", {cache: "no-store"}); const t = r.ok ? await r.json() : {};
        if (t.linked) { drawTg(t.on ? t : await postJSON("/api/telegram/sherlock", {on: true})); return; } } catch (_) {}
      if (Date.now() < until) waitForLink(until);
    }, 2000);
  }
  drawTg(D.telegram);
  AlertBus.wireUnlock();
  draw(D);
  const q = location.search.includes("view=user") ? "?view=user" : "";
  if (window.EventSource) {
    const es = new EventSource("/api/runners/stream" + q);
    es.addEventListener("board", (e) => { state(true); try { draw(JSON.parse(e.data)); } catch (_) { /* wait for the next */ } });
    es.onerror = () => state(false);
  }
  setInterval(() => { if (!live) fetch("/api/runners" + q, {credentials: "same-origin"}).then((r) => (r.ok ? r.json() : null)).then((d) => d && draw(d)).catch(() => {}); }, 30000);
}

function pageRunners() {
  if (D.view === "user") return pageRunnersUser();
  // The daily runner board (admins; users get pageRunnersUser). Live: the server pushes the whole board (SSE /api/runners/stream)
  // after every pass (a full one every 20 s, a quick one seconds after a KOL trade); a 30 s check runs only while
  // the stream is down. Rows show the essentials; a click opens the why (score parts, buys, links).
  const money = (n) => { if (n == null) return "–"; const a = Math.abs(n);
    return "$" + (a >= 1e9 ? (a / 1e9).toFixed(1) + "B" : a >= 1e6 ? (a / 1e6).toFixed(1) + "M" : a >= 1e3 ? Math.round(a / 1e3) + "k" : Math.round(a)); };
  const since = (t) => { const s = Math.max(0, Date.now() / 1000 - t); return s < 60 ? Math.round(s) + "s ago" : s < 5400 ? Math.round(s / 60) + " min ago" : Math.round(s / 3600) + " h ago"; };
  const age = (t) => { if (!t) return ""; const s = Date.now() / 1000 - t; return s < 3600 ? Math.round(s / 60) + "m" : s < 172800 ? Math.round(s / 3600) + "h" : Math.round(s / 86400) + "d"; };
  const PARTS = [["volume", "5m volume"], ["spike", "spike"], ["hidden", "hidden wallets"], ["public", "public KOL buys"], ["buyers", "buyers"], ["mcap_band", "mcap band"], ["penalties", "penalties"]];
  const FLAGS = {thin: "Thin", crashing: "Crashing", bots: "Bot volume", kols_selling: "KOLs selling", exit_warning: "Exit warning",
    concentrated: "Top 10 hold 50%+", wash: "Wash volume"};
  // labels that are the point of the board: stamps next to the token, not warning words
  const STAMPS = {hidden_first: "Hidden first", hidden_only: "Hidden only", exit_warning: "Exit warning", second_wave: "Second wave"};
  const open = new Set();          // rows the admin opened stay open across live updates
  let prev = new Map(), delta = new Map(), fresh = new Set(), last = null;   // score moves since the previous push
  const pic = (r) => { const sym = (r.symbol || "?").replace(/^\$/, "");
    const i = el("img", {class: "rn-img", alt: "", src: r.img || document.body.dataset.avatar || "", loading: "lazy"});
    i.addEventListener("error", () => { i.replaceWith(el("span", {class: "rn-img init", text: sym.slice(0, 2).toUpperCase()})); }, {once: true});
    return r.img ? i : el("span", {class: "rn-img init", text: sym.slice(0, 2).toUpperCase()}); };
  const links = (m) => el("span", {class: "rn-links"},
    el("a", {href: "https://dexscreener.com/solana/" + encodeURIComponent(m), ...ext, text: "Chart ↗"}), " · ",
    el("a", {href: SOLSCAN + "token/" + encodeURIComponent(m), ...ext, text: "Solscan ↗"}), " · ", copyIcon(m, "Copy CA"));
  function why(r) {
    return el("div", {class: "rn-why"},
      el("div", {class: "rn-parts"}, ...PARTS.filter(([k]) => r.parts[k]).map(([k, t]) =>
        el("span", {class: k === "penalties" ? "neg" : ""}, el("b", {text: (r.parts[k] > 0 ? "+" : "") + r.parts[k]}), " " + t))),
      el("div", {class: "rn-facts muted"}, `${r.spike_x}x the hour's pace · ${money(r.liq)} liquidity · ` +
        `${r.buyers_m5 == null ? "–" : r.buyers_m5} buyers in 5m · ${r.chg_h1 == null ? "–" : (r.chg_h1 > 0 ? "+" : "") + Math.round(r.chg_h1) + "%"} in 1h`),
      ...(r.hidden || []).filter((h) => h.side_held || h.side_sold.length).map((h) => el("div", {class: "rn-buy hid" + (h.exit_warning ? " sold" : "")},
        el("b", {text: h.name || shortA(h.trader)}),
        (h.side_held ? ` · ${h.side_held} side wallet${h.side_held > 1 ? "s" : ""} (strongly linked on-chain) hold it, first seen ${since(h.side_first)}` : "") +
        (h.side_sold.length ? ` · ${h.side_sold.length} side wallet${h.side_sold.length > 1 ? "s" : ""} sold in the last hour` : "") +
        (h.public_in ? " · public wallet in" : " · public wallet not in") + (h.hidden_first ? " · hidden wallets were first" : ""))),
      ...r.kols.map((k) => el("div", {class: "rn-buy" + (k.sold_most ? " sold" : "")},
        el("a", {href: txUrl(k.sigs[0]), ...ext, text: k.name || shortA(k.trader)}),
        ` (public) bought ${fmtSol(k.bought)} SOL` + (k.sold ? `, sold ${fmtSol(k.sold)}` : "") + ` · ${since(k.first)}` +
        (k.wallets.length > 1 ? ` · ${k.wallets.length} wallets` : "") + (k.weight !== 1 ? ` · record x${k.weight}` : ""))),
      links(r.mint));
  }
  function row(r, i, hot) {
    const d = delta.get(r.mint);
    const H = r.hidden || [], seen = new Set();
    const names = [];
    for (const h of H) { seen.add(h.trader); names.push((h.name || shortA(h.trader)) + (h.side_held ? ` (${h.side_held} hidden)` : "")); }
    for (const k of r.kols) if (!seen.has(k.trader)) names.push(k.name || shortA(k.trader));
    const isOpen = open.has(r.mint);
    const head = el("button", {class: "rn-r", type: "button", "aria-expanded": String(isOpen)},
      el("span", {class: "rn-rank", text: String(i + 1)}), pic(r),
      el("span", {class: "rn-tok"}, el("b", {text: "$" + (r.symbol || shortA(r.mint))}),
        el("small", {class: "muted", text: [age(r.created) && age(r.created) + " old", ...r.flags.filter((f) => FLAGS[f] && !STAMPS[f]).map((f) => FLAGS[f])].filter(Boolean).join(" · ")})),
      el("span", {class: "rn-stamps"}, ...r.flags.filter((f) => STAMPS[f]).map((f) => el("span", {class: "stamp-tag xs" + (f === "exit_warning" ? " warn" : ""), text: STAMPS[f]}))),
      hot ? el("span", {class: "rn-who", text: names.slice(0, 3).join(", ") + (names.length > 3 ? ` +${names.length - 3}` : "")}) : null,
      el("span", {class: "rn-n"}, el("b", {text: money(r.vol_m5)}), el("small", {text: "5m vol"})),
      el("span", {class: "rn-n rn-mc"}, el("b", {text: money(r.fdv)}), el("small", {text: "mcap"})),
      el("span", {class: "rn-score" + (r.flags.length ? " low" : "")}, el("b", {text: String(Math.round(r.score))}),
        d ? el("small", {class: d > 0 ? "up" : "down", text: (d > 0 ? "▲" : "▼") + Math.abs(d)}) : el("small", {text: "/100"})));
    const box = el("div", {class: "rn-item" + (hot && i === 0 ? " top" : "") + (fresh.has(r.mint) ? " new" : "")}, head, isOpen ? why(r) : null);
    head.addEventListener("click", () => { if (open.has(r.mint)) open.delete(r.mint); else open.add(r.mint); draw(last, true); });
    return box;
  }
  function draw(d, local) {
    if (!d) return;
    last = d;
    $("rn-err").textContent = !d.on ? "The runner board is off on this server (UTR_RUNNERS)." :
      Object.entries(d.errors || {}).map(([k, v]) => `${k}: ${v}`).join(" · ");
    if (!d.on) return;
    const all = [...(d.hot || []), ...(d.volume_only || [])];
    if (!local) {
      delta = new Map(all.filter((r) => prev.has(r.mint)).map((r) => [r.mint, Math.round(r.score) - Math.round(prev.get(r.mint))]));
      fresh = new Set(prev.size ? all.filter((r) => !prev.has(r.mint)).map((r) => r.mint) : []);
      prev = new Map(all.map((r) => [r.mint, r.score]));
    } else fresh = new Set();
    const fill = (id, rows, hot, empty) => $(id).replaceChildren(...(rows.length ? rows.map((x, i) => row(x, i, hot)) : [el("p", {class: "muted rn-empty", text: empty})]));
    fill("rn-hot", d.hot || [], true, "No KOL buys on a hot token right now.");
    fill("rn-vol", d.volume_only || [], false, "Nothing trending above the bar right now.");
    // tokens kept off the board (wash-traded, thin, crashing), biggest 5m volume first, each with its reason
    const F = d.filtered || [];
    if (F.length) $("rn-vol").append(el("details", {class: "rn-more"},
      el("summary", {text: `Filtered out: ${d.filtered_n || F.length} (wash-traded, thin or crashing)` +
        (d.below_bar ? ` · ${d.below_bar} more under the bar (score ${(d.rules || {}).show_score || 35}+ and ${money((d.rules || {}).show_vol_m5 || 150000)} 5m volume)` : "")}),
      ...F.map((x) => el("div", {class: "rn-line"},
        el("b", {text: "$" + (x.symbol || shortA(x.mint))}), el("span", {text: `${money(x.vol_m5)} 5m · ${money(x.fdv)} mcap`}),
        el("span", {class: "muted", text: x.why.join("; ")}), links(x.mint)))));
    const st = d.stats || {}, ru = d.rules || {};
    $("rn-sub").textContent = `Watching ${d.wallets || 0} KOL and side wallets (${d.kol_trades_6h || 0} trades in 6 h). A token is listed at score ${ru.list_score || 50}+; ` +
      `it ran if it hit ${ru.runner_mult || 5}x within ${ru.window_h || 24} h with a ${money(ru.runner_peak_fdv)}+ peak. ` +
      `So far ${st.runners || 0} of ${st.decided || 0} ran (good wallets in ${st.hot_runners || 0}/${st.hot_decided || 0}, volume only ${st.volume_runners || 0}/${st.volume_decided || 0}).`;
    // the 80+ log ("legit potential runners"): each token from the moment it first hit 80, followed for 24 h
    let sb = $("rn-strong");
    if (!sb) { sb = el("div", {id: "rn-strong"}); $("rn-done").before(el("h3", {text: `Scored ${ru.strong_score || 80}+ (last 7 days)`}), sb); }
    const SL = d.strong || [];
    const n2 = (st.strong_2x || 0) + (st.strong_under_2x || 0);
    sb.replaceChildren(el("p", {class: "muted", text: (n2 ? `${st.strong_2x || 0} of ${n2} reached 2x within 24 h (${Math.round(100 * (st.strong_2x || 0) / n2)}%). ` : "") +
        (st.strong_decided ? `${st.strong_runners || 0} of ${st.strong_decided} ran ` +
        `(${Math.round(100 * (st.strong_runners || 0) / st.strong_decided)}%).` : "No 80+ token decided yet.")}),
      ...SL.map((x) => el("div", {class: "rn-line"},
        el("b", {text: "$" + (x.symbol || shortA(x.mint))}), el("span", {class: "muted", text: since(x.ts)}),
        el("span", {text: `score ${Math.round(x.score)} → peak ${Math.round(x.peak_score)} · ${x.mins_80} min at 80+`}),
        el("span", {text: `${money(x.fdv)} → ${money(x.peak_fdv)}` + (x.peak_x ? ` (${x.peak_x}x)` : "")}),
        el("span", {class: "muted", text: (x.kols || []).slice(0, 3).join(", ")}),
        x.two_x === true ? el("span", {class: "stamp-tag xs", text: "2x+"}) : x.two_x === false ? el("span", {class: "stamp-tag xs warn", text: "Under 2x"}) : null,
        el("span", {class: "stamp-tag xs" + (x.runner === 0 ? " warn" : ""), text: x.runner === 1 ? "Ran" : x.lost ? "Lost (-50%)" : x.runner === 0 ? "Didn't run" : "Watching"}))));
    const L = d.listings || [];
    $("rn-done").replaceChildren(...(L.length ? L.map((x) => el("div", {class: "rn-line"},
      el("b", {text: "$" + (x.symbol || shortA(x.mint))}), el("span", {class: "muted", text: since(x.ts)}),
      el("span", {text: `${money(x.fdv)} → ${money(x.peak_fdv)}` + (x.peak_x ? ` (${x.peak_x}x)` : "")}),
      el("span", {class: "stamp-tag xs" + (x.runner === 0 ? " warn" : ""), text: x.runner === 1 ? "Ran" : x.lost ? "Lost (-50%)" : x.runner === 0 ? "Didn't run" : "Watching"}))) :
      [el("p", {class: "muted", text: "No listings yet."})]));
    const R = d.record || [];
    $("rn-rec").replaceChildren(...(R.length ? R.map((x) => el("div", {class: "rn-line"},
      el("b", {text: x.name || shortA(x.trader)}), el("span", {text: `${x.runners} of ${x.tokens} ran`}), el("span", {class: "muted", text: `x${x.weight}`}))) :
      [el("p", {class: "muted", text: "Fills in as listed tokens reach 24 h."})]));
  }
  // live: the stream, a ticking "updated" line, a fallback check only while the stream is down
  let live = false;
  const state = (on) => { live = on; const s = $("rn-state"); s.textContent = on ? "Live" : "Reconnecting"; s.classList.toggle("warn", !on); };
  setInterval(() => { $("rn-ago").textContent = last && last.updated ? "updated " + since(last.updated) : "waiting for the first scan"; }, 1000);
  draw(D);
  if (window.EventSource) {
    const es = new EventSource("/api/runners/stream");
    es.addEventListener("board", (e) => { state(true); try { draw(JSON.parse(e.data)); } catch (_) { /* a bad frame: wait for the next */ } });
    es.onerror = () => state(false);
  }
  setInterval(() => { if (!live) fetch("/api/runners", {credentials: "same-origin"}).then((r) => (r.ok ? r.json() : null)).then((d) => d && draw(d)).catch(() => {}); }, 30000);
}

const PAGES = {plan: pagePlan, missing: pageMissing, kols: pageKols, admin: pageAdmin, alerts: pageAlerts, leaderboard: pageLeaderboard, runners: pageRunners, label: pageLabel, results: pageResults, live: pageLive, home: pageHome, list: pageList, notyet: pageNotYet, landing: pageLanding};
document.body.insertAdjacentHTML("afterbegin", GLYPHS);
document.querySelectorAll("form[data-search]").forEach((f) => wireSearch(f, f.querySelector("input"), null));
const page = document.body.dataset.page;
if (PAGES[page]) PAGES[page]();
if (document.querySelector('a.navlink[href="/alerts"]')) AlertBus.start();  // signed in with alerts on: listen live
window.UTR = {WalletMap, AlertBus, QR};
})();
