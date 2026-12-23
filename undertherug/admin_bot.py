"""The admin bot: a second Telegram bot, only for the site's admins (TELEGRAM_ADMIN_BOT_TOKEN, separate from the
testers' alerts bot). An admin links a chat from /admin (a one-time /start code); the bot then sends what an admin
should know as it happens, and answers a few commands:

- messages: a waitlist signup (with Invite / Remove buttons: Invite sends the invite through the alerts bot when
  they connected it, else shows the code here to send by hand), an invited tester's first sign-in, a failed
  lookup, and the daily X pick's draft with its share card (xdrafts.py: tap to copy, then Posted / Skip; nothing is
  posted to X by the bot)
- commands: /stats, /waitlist, /today, /help, /stop (unlink this chat)

Anyone else who finds the bot gets one line saying it's private. Messages are queued and sent from a background
thread, so a slow Telegram never slows a page. Stdlib only.
"""
from __future__ import annotations

import html
import queue
import secrets
import sqlite3
import threading
import time
from pathlib import Path

LINK_TTL_S = 3600


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=False)


class AdminBot:
    def __init__(self, telegram, db_path: str | Path, site_url: str = "https://undertherug.io", clock=time.time,
                 log=None):
        self.tg, self.site_url, self.clock = telegram, site_url.rstrip("/"), clock
        self.log = log or (lambda s: None)
        self.app = None                      # BetaApp, for the commands (set by attach)
        self._db = sqlite3.connect(str(db_path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute("CREATE TABLE IF NOT EXISTS admin_chat (chat_id INTEGER PRIMARY KEY, invite TEXT NOT NULL, "
                             "linked INTEGER NOT NULL)")
            self._db.execute("CREATE TABLE IF NOT EXISTS admin_link (code TEXT PRIMARY KEY, invite TEXT NOT NULL, "
                             "created INTEGER NOT NULL)")
        self._out: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self.status = "starting"
        self.sent = self.failed = 0

    def attach(self, app) -> "AdminBot":
        self.app = app
        return self

    # --- linking (from /admin)

    def link_url(self, invite_id: str) -> str:
        code = secrets.token_urlsafe(12).replace("-", "").replace("_", "")[:16]
        with self._lock, self._db:
            self._db.execute("DELETE FROM admin_link WHERE created < ?", (int(self.clock()) - LINK_TTL_S,))
            self._db.execute("INSERT INTO admin_link (code, invite, created) VALUES (?,?,?)", (code, invite_id, int(self.clock())))
        return f"https://t.me/{self.tg.username}?start={code}"

    def chats(self, invite_id: str | None = None) -> list[int]:
        with self._lock:
            q = "SELECT chat_id FROM admin_chat" + (" WHERE invite=?" if invite_id else "")
            return [c for (c,) in self._db.execute(q, (invite_id,) if invite_id else ())]

    def unlink(self, invite_id: str | None = None, chat_id: int | None = None) -> None:
        with self._lock, self._db:
            if invite_id is not None:
                self._db.execute("DELETE FROM admin_chat WHERE invite=?", (invite_id,))
            if chat_id is not None:
                self._db.execute("DELETE FROM admin_chat WHERE chat_id=?", (chat_id,))

    def _redeem(self, code: str, chat_id: int) -> str | None:
        with self._lock, self._db:
            r = self._db.execute("SELECT invite, created FROM admin_link WHERE code=?", (code,)).fetchone()
            if r is None or self.clock() - r[1] > LINK_TTL_S:
                return None
            self._db.execute("DELETE FROM admin_link WHERE code=?", (code,))
            self._db.execute("INSERT OR REPLACE INTO admin_chat (chat_id, invite, linked) VALUES (?,?,?)",
                             (chat_id, r[0], int(self.clock())))
            return r[0]

    def _is_admin_chat(self, chat_id: int) -> bool:
        with self._lock:
            r = self._db.execute("SELECT invite FROM admin_chat WHERE chat_id=?", (chat_id,)).fetchone()
        if r is None:
            return False
        inv = self.app.invites.by_id(r[0]) if self.app is not None else None
        if self.app is not None and (inv is None or not inv.admin):  # no longer an admin: forget the chat
            self.unlink(chat_id=chat_id)
            return False
        return True

    # --- sending

    def notify(self, text: str, buttons: list[tuple[str, str]] = (), photo: bytes | None = None) -> None:
        """Queue an HTML message (or a photo with an HTML caption) for every linked admin chat (returns at once)."""
        for c in self.chats():
            self._out.put((c, text, list(buttons), photo))

    def _send(self, chat_id: int, text: str, buttons=(), photo: bytes | None = None) -> bool:
        try:
            if photo:
                self.tg.send_photo(chat_id, photo, caption=text, buttons=buttons, html=True, filename="card.png")
            else:
                self.tg.send(chat_id, text, buttons=buttons, html=True)
            self.sent += 1
            return True
        except Exception as e:  # noqa: BLE001 - a failed message must not stop the bot
            self.failed += 1
            self.log(f"admin bot: send failed: {str(e)[:160]}")
            return False

    def send_test(self, invite_id: str) -> str | None:
        chats = self.chats(invite_id)
        if not chats:
            return "Connect the admin bot first."
        ok = [self._send(c, "✅ <b>Admin bot test</b>\nThis chat gets your admin messages from UnderTheRug.") for c in chats]
        return None if any(ok) else "Telegram didn't take the message. Try again in a minute."

    # --- messages the app sends

    def waitlist_signup(self, w: dict, status: dict, referrer: str | None) -> None:
        lines = [f"🆕 <b>Waitlist</b> · <a href=\"https://x.com/{esc(w['x_handle'])}\">@{esc(w['x_handle'])}</a>",
                 f"#{status.get('position')} of {status.get('waiting')} waiting"
                 + (f" · via @{esc(referrer)}" if referrer else "")]
        if w.get("telegram"):
            lines.append(f"Telegram: @{esc(w['telegram'])}")
        if w.get("wants"):
            lines.append(f"Wants: <i>{esc(w['wants'])}</i>")
        self.notify("\n".join(lines), [("✅ Invite", f"cb:inv:{w['id']}"), ("🗑 Remove", f"cb:rm:{w['id']}"),
                                        ("👥 Waitlist", f"{self.site_url}/admin")])

    def new_signup(self, name: str, how: str, today: int) -> None:
        self.notify(f"🆕 <b>Sign-up</b> · {esc(name)} via {esc(how)} (Rookie)\n{today} new account{'' if today == 1 else 's'} today",
                    [("👥 Users", f"{self.site_url}/admin")])

    def signup_cap(self, n: int) -> None:
        self.notify(f"🚧 <b>Sign-ups full for today</b>: {n} new accounts hit the daily cap (UTR_SIGNUPS_PER_DAY). "
                    "New people see \"try again tomorrow\"; existing users still sign in.", [("📊 Admin", f"{self.site_url}/admin")])

    def waitlist_connected(self, w: dict) -> None:
        self.notify(f"📲 <b>@{esc(w['x_handle'])}</b> connected Telegram: Invite will reach them there automatically.",
                    [("✅ Invite", f"cb:inv:{w['id']}"), ("🗑 Remove", f"cb:rm:{w['id']}")])

    def usage_summary(self, day: dict, month_credits: int, plan_credits: int, solscan: dict | None = None) -> None:
        pct = f" ({month_credits / plan_credits:.0%} of {plan_credits / 1e6:.0f}M)" if plan_credits else ""
        S = solscan or {}
        L = S.get("live") or {}
        if L.get("used") is not None and S.get("plan_cu"):
            ss = f"Solscan this cycle: {L['used']:,} CU used, {L.get('remaining') or 0:,} left ({L['used'] / S['plan_cu']:.0%} of {S['plan_cu'] / 1e6:.0f}M)"
        elif S.get("plan_cu"):
            ss = f"Solscan this month: ~{S.get('month_cu', 0):,} CU of {S['plan_cu'] / 1e6:.0f}M"
        else:
            ss = ""
        self.notify(f"📊 <b>API usage {esc(day['day'])}</b>\n"
                    f"Helius: {day['helius']:,} calls, ~{day['credits']:,} credits\n"
                    f"Solscan: {day['solscan']:,} calls, ~{day.get('solscan_cu', day['solscan'] * 100):,} CU · "
                    f"CabalSpy: {day['cabalspy']:,} calls\n"
                    f"Helius this month: ~{month_credits:,} credits{pct}" + (f"\n{ss}" if ss else ""),
                    [("Open admin", f"{self.site_url}/admin")])

    def solscan_low(self, live: dict, plan_cu: int) -> None:
        self.notify(f"🚨 <b>Solscan CU running low</b>: {live.get('remaining') or 0:,} of {plan_cu:,} left"
                    + (f" (last reset {esc(live['reset'])})" if live.get("reset") else "")
                    + ". Lookups of busy traders need Solscan for the year scan.",
                    [("Open admin", f"{self.site_url}/admin")])

    def usage_spike(self, today: dict, avg: float) -> None:
        self.notify(f"🚨 <b>Helius usage spike</b>: ~{today['credits']:,} credits so far today "
                    f"({today['helius']:,} calls), vs ~{avg:,.0f} a day last week. Check /admin.",
                    [("Open admin", f"{self.site_url}/admin")])

    def nightly_summary(self, st: dict) -> None:
        failed = st.get("failed") or []
        lines = [f"🌙 <b>Nightly refresh</b>: {st.get('refreshed', 0)} of {st.get('total', 0)} refreshed"
                 f" in {round((st.get('seconds') or 0) / 60)} min, {st.get('calls', 0):,} API calls"]
        for f in failed[:5]:
            lines.append(f"⚠️ {esc(f.get('name') or f['address'])}: <code>{esc((f.get('error') or '')[:120])}</code>")
        self.notify("\n".join(lines))

    def payment(self, o: dict) -> None:
        """A paid order (payments.py), or one an admin credited by hand."""
        m = o["months"]
        lines = [f"💰 <b>Payment</b> · {esc(o['name'])}: {esc(o['plan_name'])}, {m} month{'s' if m > 1 else ''}"
                 + (" (credited by hand)" if o.get("manual") else ""),
                 f"${o['usd']:,.2f} as {esc(o['received'] or o['amount'])} {esc(o['coin'])}"
                 + (f" (SOL at ${o['sol_usd']:,.2f})" if o.get("sol_usd") else ""),
                 f"Plan now ends {time.strftime('%b %-d, %Y', time.gmtime(o['until']))}" if o.get("until") else ""]
        buttons = [("🔗 Transaction", f"https://solscan.io/tx/{o['signature']}")] if o.get("signature") else []
        self.notify("\n".join(x for x in lines if x), buttons + [("👥 Admin", f"{self.site_url}/admin")])

    def payment_problem(self, o: dict) -> None:
        why = {"short": "underpaid", "late": "paid after the quote ran out"}.get(o["status"], o["status"])
        self.notify(f"⚠️ <b>Payment needs a look</b> · {esc(o['name'])}: {esc(o['plan_name'])} {o['months']} mo, {why}"
                    + (f"\n{esc(o['note'])}" if o.get("note") else "")
                    + "\nNot credited. Credit it on /admin if it's fine.",
                    ([("🔗 Transaction", f"https://solscan.io/tx/{o['signature']}")] if o.get("signature") else [])
                    + [("👥 Admin", f"{self.site_url}/admin")])

    def payment_unmatched(self, d: dict) -> None:
        got = " + ".join(x for x in ((f"{d['usdc']} USDC" if d["usdc"] != "0" else ""), (f"{d['sol']} SOL" if d["sol"] != "0" else "")) if x)
        self.notify(f"❓ <b>Unmatched payment</b>: {esc(got)} reached the payment wallet with no open order's reference "
                    "or exact amount. If someone paid by hand, credit their order on /admin.",
                    [("🔗 Transaction", f"https://solscan.io/tx/{d['signature']}"), ("👥 Admin", f"{self.site_url}/admin")])

    def receipt_undelivered(self, r: dict) -> None:
        self.notify(f"📭 <b>No receipt sent</b> · {esc(r['name'])} paid ({esc(r['plan'])}, {r['months']} mo) but has no email "
                    "and no Telegram chat with the alerts bot. Their receipt is on /plan.", [("👥 Admin", f"{self.site_url}/admin")])

    def first_signin(self, name: str) -> None:
        self.notify(f"✅ <b>{esc(name)}</b> signed in for the first time.")

    def alerts_flood(self, m: dict) -> None:
        """Overload guard (watch.py): a watched wallet flooded the alerts webhook and is muted until 00:00 UTC."""
        where = ", ".join(esc(c) for c in m.get("clusters") or []) or "no cluster"
        self.notify(f"🔇 <b>Alerts: wallet muted for flooding</b>\n<code>{esc(m['wallet'])}</code>\n"
                    f"{m['events']} webhook events this hour (limit {m['limit']}). Off the webhook until 00:00 UTC.\n"
                    f"Clusters: {where}")

    def runner_strong(self, st: dict) -> None:
        """Runner board (runners.py): a token reached 80+ for the first time today ("legit potential runner")."""
        r = st.get("row") or {}
        money = lambda n: "–" if n is None else (f"${n / 1e6:.1f}M" if n >= 1e6 else f"${n / 1e3:.0f}k" if n >= 1e3 else f"${n:.0f}")
        who = ", ".join(esc(k) for k in __import__("json").loads(st.get("kols") or "[]")[:5]) or "none"
        parts = " · ".join(f"{k} {v:+g}" for k, v in (r.get("parts") or {}).items() if v)
        mint = st["mint"]
        self.notify(f"🚀 <b>80+ on the runner board</b> · ${esc(st.get('symbol') or mint[:6])} scored <b>{st['first_score']:.0f}</b>\n"
                    f"<code>{esc(mint)}</code>\n{money(r.get('vol_m5'))} 5m volume · {money(st.get('first_fdv'))} mcap\n"
                    f"KOL wallets: {who}\n{esc(parts)}\nFollowed 24 h: a runner if it hits 5x and a $1M+ peak.",
                    [("📈 Chart", f"https://dexscreener.com/solana/{mint}"), ("🏁 Board", f"{self.site_url}/runners")])

    def lookup_failed(self, who: str, error: str, refresh: bool) -> None:
        self.notify(f"⚠️ <b>{'Refresh' if refresh else 'Lookup'} failed</b> · {esc(who)}\n<code>{esc(error[:300])}</code>")

    def x_draft(self, d: dict, card: bytes | None = None) -> None:
        """The daily X pick's draft: a header (with the report's share card, to attach to the post), then one message
        per post (tap to copy), the last with Open on X / Posted / Skip. A draft that failed the checker comes with
        the reasons and no post buttons."""
        name = esc((d.get("facts") or {}).get("kol", {}).get("name") or "?")
        if d["status"] == "failed":
            self.notify(f"⚠️ <b>X draft failed the checker</b> · {name}\n" +
                        "\n".join(f"• {esc(e)}" for e in d["errors"][:6]) + "\nWrite this one by hand.",
                        [("Open admin", f"{self.site_url}/admin")])
            return
        n = len(d["tweets"])
        head = (f"✍️ <b>X draft</b> · Today's pick, {name} ({n} post{'s' if n != 1 else ''})\n"
                "Tap a post to copy it. Post them as a thread: each one a reply to the one before."
                + (f"\n<i>{esc(d['note'])}</i>" if d.get("note") else "")
                + (f"\nWorded by {esc(d['model'])}." if d.get("model") else "")
                + ("\nThe link shows this card on X; save it to attach it yourself." if card else ""))
        self.notify(head, photo=card)
        for i in range(n):
            self.notify(self._x_post_text(d, i), self._x_buttons(d) if i == n - 1 else [])

    def lead_3x(self, d: dict, card: bytes | None, mint: str) -> None:
        """A Sherlock lead reached 3x (leadpost.py): the card with the post under it (tap to copy), Open on X, Chart,
        Posted / Skip. A draft that failed the checker comes with the reasons and no post buttons."""
        f = d.get("facts") or {}
        chart = ("📈 Chart", f"https://dexscreener.com/solana/{mint}")
        if d["status"] == "failed":
            self.notify(f"⚠️ <b>Sherlock 3x draft failed the checker</b> · {esc(f.get('symbol') or '?')}\n" +
                        "\n".join(f"• {esc(e)}" for e in d["errors"][:6]) + "\nWrite this one by hand.", [chart])
            return
        from .xdrafts import intent_url
        cap = (f"🔎 <b>Sherlock lead at {esc(f.get('x'))}</b> · {esc(f.get('symbol'))}\n"
               + ("Save the card to attach it, then " if card else "") + "tap the text to copy it.\n\n"
               f"<pre>{esc(d['tweets'][0])}</pre>")
        self.notify(cap, [("✍️ Open on X", intent_url(d["tweets"][0])), chart, ("✅ Posted", f"cb:xp:{d['id']}"),
                          ("⏭ Skip", f"cb:xs:{d['id']}")], photo=card)

    @staticmethod
    def _x_post_text(d: dict, i: int) -> str:
        return f"<b>{i + 1}/{len(d['tweets'])}</b>\n<pre>{esc(d['tweets'][i])}</pre>"

    def _x_buttons(self, d: dict) -> list[tuple[str, str]]:
        from .xdrafts import intent_url
        if d["status"] in ("posted", "skipped"):
            return [("↩️ Undo", f"cb:xu:{d['id']}")]
        return [("✍️ Open 1/ on X", intent_url(d["tweets"][0])), ("✅ Posted", f"cb:xp:{d['id']}"),
                ("⏭ Skip", f"cb:xs:{d['id']}")]

    def _x_callback(self, kind: str, did: str, cid, mid, cb) -> None:
        st = {"xp": "posted", "xs": "skipped", "xu": "drafted"}[kind]
        code, out = self.app.x_set_status({"id": did, "status": st})
        if code != 200:
            self._answer(cb, out.get("error") or "Couldn't update.")
            return
        d = self.app.xdrafts.get(int(did))
        self._answer(cb, {"posted": "Marked posted", "skipped": "Skipped", "drafted": "Back to drafted"}[st])
        note = {"posted": "\n\n✅ <b>Posted</b>", "skipped": "\n\n⏭ <b>Skipped</b>", "drafted": ""}[d["status"]]
        try:
            self.tg.edit(cid, mid, self._x_post_text(d, len(d["tweets"]) - 1) + note, buttons=self._x_buttons(d))
        except Exception:  # noqa: BLE001
            pass

    def buildlog(self, p: dict, png: bytes | None, left: int) -> None:
        """A build-log post: the image with the text under it (tap to copy), Open on X and Next one now."""
        from .xdrafts import intent_url
        cap = (f"📣 <b>Build log #{p['n']}</b> · {esc(p['title'])}\n"
               + ("Save the image to attach it, then " if png else "") + "tap the text to copy it.\n\n"
               f"<pre>{esc(p['text'])}</pre>\n\n"
               + (f"{left} more in the queue, one a day." if left else "That was the last one in the queue."))
        self.notify(cap, [("✍️ Open on X", intent_url(p["text"])), ("⏭ Next one now", "cb:bl:next")], photo=png)

    def jab(self, p: dict, left: int) -> None:
        """Today's jab (jabs.py): the text to copy, Open on X and Next one now."""
        from .xdrafts import intent_url
        head = f"😈 <b>Today's jab</b>" + (f" #{p['n']}" if p.get("n") else "") + f" · {esc(p['title'])}\n"
        cap = (head + "Tap the text to copy it.\n\n"
               f"<pre>{esc(p['text'])}</pre>\n\n"
               + (f"{left} more in the queue, one a day." if left else
                  "Model-written: read it before posting." if p.get("n") is None else
                  "That was the last one in the queue."))
        self.notify(cap, [("✍️ Open on X", intent_url(p["text"])), ("⏭ Next one now", "cb:jb:next")])

    # --- commands

    def _stats(self) -> str:
        d = self.app.admin_data()
        S = d["summary"]
        return ("📊 <b>UnderTheRug</b>\n"
                f"Users: {S['testers']} active, {S['seen_24h']} on the site in 24 h\n"
                f"Lookups: {S['today']} today, {S['week']} in 7 days, {S['queue']} running or waiting\n"
                f"Sign-ups: {S.get('signups_today', 0)} today, {S.get('signups', 0)} in all"
                + (f" · waitlist: {S['waitlist']} still waiting" if S.get("waitlist") else "") + "\n"
                + (f"Clusters: {S['clusters']} · alerts in 24 h: {S['alerts_24h']} · on Telegram: {S['telegram']}\n"
                   if d.get("alerts_on") else "")
                + (lambda U: f"API today: Helius {U['today']['helius']:,} calls (~{U['today']['credits']:,} credits), "
                   f"Solscan {U['today']['solscan']:,} (~{U['today']['solscan_cu']:,} CU), CabalSpy {U['today']['cabalspy']:,}\n"
                   f"Helius this month: ~{U['month_credits']:,} credits"
                   + (f"\nSolscan CU left: {U['solscan']['live']['remaining']:,} of {U['solscan']['plan_cu']:,}"
                      if (U['solscan'].get('live') or {}).get('remaining') is not None else
                      f"\nSolscan this month: ~{U['solscan']['month_cu']:,} CU of {U['solscan']['plan_cu']:,}"))(d["api"]))

    def _waitlist(self) -> str:
        rows = [w for w in self.app.usage.waitlist() if w["status"] == "waiting"][:8]
        if not rows:
            return "Nobody is waiting."
        out = ["👥 <b>Waitlist</b> (top of the line)"]
        for w in rows:
            out.append(f"#{w['position']} @{esc(w['x_handle'])}" + (f" · {w['counted']} referrals" if w["counted"] else "")
                       + (f" · wants <i>{esc(w['wants'][:60])}</i>" if w.get("wants") else ""))
        return "\n".join(out)

    def _today(self) -> str:
        X = self.app.xpick_admin()
        P = X.get("pick")
        if not P:
            return f"📰 No KOL to pick today. {X['candidates']} to pick from."
        state = ("refreshing" if P.get("job") in ("queued", "running") else "refresh failed" if P.get("job") == "error"
                 else "drafted" if P.get("draft") else "not drafted yet")
        return (f"📰 <b>Today's X pick</b> ({P['day']}): {esc(P['name'])} · {P['strong']} strong, {P['possible']} possible"
                f" · {state}\n{self.site_url}{P['url']}")

    HELP = ("Admin commands:\n/stats: the numbers at a glance\n/waitlist: the top of the line\n"
            "/today: today's X pick\n/buildlog: the next build-log post now\n/jab: the next jab now\n/stop: stop sending to this chat")

    def handle_callback(self, cq: dict) -> None:
        """A button under a waitlist message: Invite or Remove, then the message says what happened."""
        msg = cq.get("message") or {}
        cid, mid, cb = (msg.get("chat") or {}).get("id"), msg.get("message_id"), cq.get("id")
        if not self._is_admin_chat(cid):
            self._answer(cb, "Not allowed.")
            return
        kind, _, wid = str(cq.get("data") or "").partition(":")
        base = msg.get("text") or ""
        if kind in ("bl", "jb"):
            code, out = (self.app.buildlog_send if kind == "bl" else self.app.jab_send)()
            self._answer(cb, "On its way" if code == 200 else out.get("error"))
            return
        if kind in ("xp", "xs", "xu"):
            try:
                self._x_callback(kind, wid, cid, mid, cb)
            except Exception as e:  # noqa: BLE001
                self.log(f"admin bot: button failed: {str(e)[:160]}")
                self._answer(cb, "That didn't work. Check the server log.")
            return
        try:
            if kind == "inv":
                code, out = self.app.admin_invite({"id": wid})
                if code != 200:
                    self._answer(cb, out.get("error") or "Couldn't invite.")
                    return
                note = ("✅ <b>Invited</b> · sent to them on Telegram with a sign-in button." if out.get("delivered") else
                        f"✅ <b>Invited</b> · they didn't connect Telegram: send them this code on X:\n<code>{esc(out['code'])}</code>")
                self._answer(cb, "Invited")
            elif kind == "rm":
                code, out = self.app.admin_waitlist_remove({"id": wid})
                if code != 200:
                    self._answer(cb, out.get("error") or "Couldn't remove.")
                    return
                note = "🗑 <b>Removed</b> from the waitlist."
                self._answer(cb, "Removed")
            else:
                self._answer(cb)
                return
        except Exception as e:  # noqa: BLE001
            self.log(f"admin bot: button failed: {str(e)[:160]}")
            self._answer(cb, "That didn't work. Check the server log.")
            return
        try:
            self.tg.edit(cid, mid, esc(base) + "\n\n" + note, buttons=[("👥 Waitlist", f"{self.site_url}/admin")])
        except Exception:  # noqa: BLE001 - the message stays as it was; send the outcome instead
            self._send(cid, note)

    def _answer(self, cb, text: str | None = None) -> None:
        try:
            self.tg.answer_callback(cb, text)
        except Exception:  # noqa: BLE001
            pass

    def handle_update(self, u: dict) -> None:
        if u.get("callback_query"):
            self.handle_callback(u["callback_query"])
            return
        m = u.get("message") or {}
        chat = m.get("chat") or {}
        if chat.get("type") != "private":
            return
        cid, text = chat.get("id"), (m.get("text") or "").strip()
        if text.startswith("/start"):
            code = text[6:].strip()
            if code:
                inv = self._redeem(code, cid)
                if inv is not None:
                    self._send(cid, "✅ <b>Connected.</b> Admin messages from UnderTheRug will arrive here.\n\n" + esc(self.HELP))
                    return
                if not self._is_admin_chat(cid):
                    self._send(cid, "That link has expired. Open /admin on the site and connect the bot again.")
                    return
        if not self._is_admin_chat(cid):
            self._send(cid, "This bot is private.")
            return
        cmd = text.split()[0].split("@")[0].lower() if text else ""
        answers = {"/stats": self._stats, "/waitlist": self._waitlist, "/today": self._today,
                   "/buildlog": lambda: (lambda r: "📣 Sending the next build-log post." if r[0] == 200 else r[1]["error"])(
                       self.app.buildlog_send()),
                   "/jab": lambda: (lambda r: "😈 Sending the next jab." if r[0] == 200 else r[1]["error"])(
                       self.app.jab_send())}
        if cmd == "/stop":
            self.unlink(chat_id=cid)
            self._send(cid, "Stopped. Connect again from /admin on the site.")
        elif cmd in answers:
            try:
                self._send(cid, answers[cmd]())
            except Exception as e:  # noqa: BLE001
                self.log(f"admin bot: {cmd} failed: {str(e)[:160]}")
                self._send(cid, "That didn't work. Check the server log.")
        else:
            self._send(cid, esc(self.HELP))

    # --- threads

    def start(self) -> "AdminBot":
        threading.Thread(target=self._sender, name="utr-admin-bot-send", daemon=True).start()
        threading.Thread(target=self._poll, name="utr-admin-bot", daemon=True).start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _sender(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._out.get(timeout=1)
            except queue.Empty:
                continue
            self._send(*item)

    def _poll(self) -> None:
        offset = 0
        while not self._stop.is_set():
            try:
                if self.tg.username is None:
                    self.log(f"admin bot @{self.tg.me()} is polling for messages")
                    self.tg.drop_webhook()
                for u in self.tg.updates(offset, ("message", "callback_query")):
                    offset = max(offset, int(u.get("update_id", 0)) + 1)
                    self.handle_update(u)
                self.status = "connected"
            except Exception as e:  # noqa: BLE001
                if self.status != str(e)[:200]:
                    self.log(f"admin bot error (retrying): {str(e)[:200]}")
                self.status = str(e)[:200]
                self._stop.wait(10)
