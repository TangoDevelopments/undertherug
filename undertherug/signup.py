"""Open sign-up (no invite needed): a free Rookie account by Telegram (the alerts bot) or by a one-time email code.

- Telegram: the landing page asks for a one-time link (t.me/<alerts bot>?start=su_<id>); pressing Start in Telegram
  creates the account (or finds the one that Telegram account already has), links the chat for alerts, and the page,
  which polls with a secret only it holds, gets the session cookie. One account per Telegram account.
- Email: a 6-digit code (10 minutes, 5 tries, only its hash is stored) sent over SMTP (UTR_SMTP_* env vars);
  entering it creates the account or signs in to the one that email already has.
- Abuse limits: SIGNUPS_PER_IP_DAY new accounts per client IP per UTC day (the IP is kept only as a keyed hash),
  and a site-wide cap per UTC day (UTR_SIGNUPS_PER_DAY, default 200; 0 closes sign-up). Signing in to an existing
  account is never capped (only throttled like invite codes).
No passwords anywhere. Stdlib only.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import smtplib
import ssl
import sys
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

SIGNUPS_PER_IP_DAY = 3
SIGNUPS_PER_DAY = 200          # UTR_SIGNUPS_PER_DAY overrides
CODE_TTL_S = 600               # an email code works for 10 minutes
CODE_TRIES = 5                 # wrong guesses before the code is dropped
SENDS_PER_EMAIL_H = 3          # codes sent to one address per hour
SENDS_PER_IP_H = 6             # codes sent from one client per hour
TG_LINK_TTL_S = 600            # a Telegram sign-up link lasts 10 minutes

_EMAIL = re.compile(r"[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}")


def daily_cap() -> int:
    try:
        return max(int(os.environ.get("UTR_SIGNUPS_PER_DAY", SIGNUPS_PER_DAY)), 0)
    except ValueError:
        return SIGNUPS_PER_DAY


def clean_email(v) -> str | None:
    """A lower-cased email address, or None if it doesn't look like one."""
    s = str(v or "").strip().lower()
    return s if len(s) <= 254 and _EMAIL.fullmatch(s) and ".." not in s else None


def ip_key(secret: bytes, client: str) -> str:
    """The client IP as a keyed hash: enough to count sign-ups per IP, useless to anyone without the secret."""
    return hmac.new(secret, b"ip:" + client.encode(), hashlib.sha256).hexdigest()[:20]


# --- G1: where sign-ups come from (?src=) and signed-out report views

SRC_COOKIE = "utr_src"         # the ?src= tag, kept in the browser until sign-up (first tag wins)
SRC_DAYS = 30
_SRC = re.compile(r"[a-z0-9][a-z0-9_-]{0,23}")
# user agents that are not people: crawlers, link-preview fetchers, scripts, monitors, headless browsers
_BOT_UA = re.compile(r"bot|crawl|spider|slurp|preview|facebookexternalhit|embedly|vkshare|whatsapp|skype|bitly|"
                     r"curl|wget|python|httpx|aiohttp|requests|go-http|java/|okhttp|libwww|node-fetch|axios|undici|"
                     r"scrapy|headless|phantomjs|lighthouse|pagespeed|monitor|uptime|pingdom|checker|validator|"
                     r"feed|fetcher|archive|ia_archiver", re.I)


def clean_src(v) -> str | None:
    """A ?src= tag as stored: lower-case letters, digits, - and _, at most 24 characters; anything else is None."""
    s = str(v or "").strip().lower()
    return s if _SRC.fullmatch(s) else None


def src_from_cookie(raw: str | None) -> str | None:
    for part in (raw or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == SRC_COOKIE and v:
            return clean_src(v)
    return None


def src_cookie(src: str, secure: bool) -> str:
    return (f"{SRC_COOKIE}={src}; Path=/; Max-Age={SRC_DAYS * 86400}; HttpOnly; SameSite=Lax"
            + ("; Secure" if secure else ""))


def is_bot(ua: str | None) -> bool:
    """True for obvious non-people (no user agent, or one naming a crawler, preview fetcher or script)."""
    ua = (ua or "").strip()
    return len(ua) < 10 or "mozilla/" not in ua.lower() or bool(_BOT_UA.search(ua))


def visitor_key(secret: bytes, client: str, day: str) -> str:
    """One visitor for one UTC day: a keyed hash of the IP salted with the day, so rows can't be joined across days
    and the IP can't be read back without the secret."""
    return hmac.new(secret, f"pv:{day}:{client}".encode(), hashlib.sha256).hexdigest()[:16]


def link_hash(secret: bytes, token: str) -> str:
    return hmac.new(secret, f"link:{token}".encode(), hashlib.sha256).hexdigest()


def code_hash(secret: bytes, email: str, code: str) -> str:
    return hmac.new(secret, f"otp:{email}:{code}".encode(), hashlib.sha256).hexdigest()


class SmtpMailer:
    """Sends mail over SMTP (plain text, plus an HTML version when given): port 465 = TLS from the start, anything else = STARTTLS."""

    def __init__(self, host: str, port: int, user: str | None, password: str | None, sender: str, timeout: float = 15):
        self.host, self.port, self.user, self.password, self.sender, self.timeout = host, port, user, password, sender, timeout

    def send(self, to: str, subject: str, text: str, html: str | None = None) -> None:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.sender, to, subject
        msg["Date"] = formatdate(localtime=False)  # without Date / Message-ID, mail providers lean towards spam
        msg["Message-ID"] = make_msgid(domain=self.sender.rsplit("@", 1)[-1].strip("> ") or None)
        msg.set_content(text)
        if html:
            msg.add_alternative(html, subtype="html")  # text first, HTML preferred by mail apps that show it
        ctx = ssl.create_default_context()
        if self.port == 465:
            s = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout, context=ctx)
        else:
            s = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
            s.starttls(context=ctx)
        with s:
            if self.user:
                s.login(self.user, self.password or "")
            s.send_message(msg)


def mailer_from_env() -> SmtpMailer | None:
    """UTR_SMTP_HOST, UTR_SMTP_PORT (587), UTR_SMTP_USER, UTR_SMTP_PASSWORD, UTR_MAIL_FROM; None (email sign-up off)
    without a host and a sender."""
    host, sender = os.environ.get("UTR_SMTP_HOST", "").strip(), os.environ.get("UTR_MAIL_FROM", "").strip()
    if not host or not sender:
        return None
    try:
        port = int(os.environ.get("UTR_SMTP_PORT") or 587)
    except ValueError:
        port = 587
    return SmtpMailer(host, port, os.environ.get("UTR_SMTP_USER", "").strip() or None,
                      os.environ.get("UTR_SMTP_PASSWORD") or None, sender)


def code_email(code: str, site: str, token: str | None = None) -> tuple[str, str, str]:
    """(subject, plain text, HTML) for a sign-in code, with a one-time sign-in button when a token is given. The HTML uses tables and inline styles only (what Gmail,
    Outlook and Apple Mail all render), the site's dark purple look, the logo from the site, and no tracking."""
    from html import escape
    host = escape(site.split("://")[-1].strip("/"))
    url = f"https://{host}"
    link = f"{url}/#mail={escape(token)}" if token else None
    text = (f"Your UnderTheRug sign-in code is {code}\n\nEnter it on {host} within 10 minutes"
            + (f", or sign in with this link:\n{link}\n\n" if link else ". ")
            + "If you didn't ask for it, ignore this email: nobody can sign in without the code.\n")
    digits = (f'<td style="background:#1c1530;border:1px solid #4b2a85;border-radius:12px;padding:14px 12px 14px 24px;'
              f'font:700 34px/1 SFMono-Regular,Menlo,Consolas,monospace;letter-spacing:12px;color:#ffffff;">{escape(code)}</td>')
    button = (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
              f'<td bgcolor="#9945ff" style="background:#9945ff;border-radius:12px;">'
              f'<a href="{link}" style="display:inline-block;padding:13px 22px;font:700 15px -apple-system,BlinkMacSystemFont,'
              f"'Segoe UI',Helvetica,Arial,sans-serif;color:#ffffff;text-decoration:none;\">Sign in to UnderTheRug &rarr;</a>"
              f'</td></tr></table>') if link else ""
    font = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"
    html = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta name="color-scheme" content="dark"><meta name="supported-color-schemes" content="dark"><title>{escape(code)}</title></head>
<body style="margin:0;padding:0;background:#07080a;">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">Your code: {escape(code)}. It works for 10 minutes.</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#07080a" style="background:#07080a;">
<tr><td align="center" style="padding:40px 16px;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:480px;">
    <tr><td style="padding:0 4px 22px;">
      <a href="{url}" style="text-decoration:none;font:800 22px {font};color:#eeeff1;letter-spacing:-.02em;">
        <img src="{url}/static/brand/app-icon-192.png" width="28" height="28" alt="" style="vertical-align:-7px;border-radius:7px;margin-right:8px;border:0;">under<span style="color:#9945ff;">the</span>rug</a>
    </td></tr>
    <tr><td bgcolor="#101216" style="background:#101216;border:1px solid #23252d;border-radius:18px;padding:34px 30px 30px;">
      <div style="font:600 12px SFMono-Regular,Menlo,Consolas,monospace;letter-spacing:.14em;text-transform:uppercase;color:#b98bff;">Sign-in code</div>
      <h1 style="margin:10px 0 8px;font:800 26px/1.2 {font};color:#eeeff1;letter-spacing:-.02em;">Here's your code.</h1>
      <p style="margin:0 0 24px;font:400 15px/1.55 {font};color:#b7bbc4;">Enter it on {host}{" or tap the button below" if link else ""}. It works for 10 minutes.</p>
      <!-- one cell, so the code copies as 6 digits in every mail app -->
      <table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 26px;"><tr>{digits}</tr></table>
      {button}
      <p style="margin:26px 0 0;padding-top:20px;border-top:1px solid #23252d;font:400 13px/1.55 {font};color:#828793;">
        {"The button works once, for 10 minutes, like the code. " if link else ""}Didn't ask for this? Ignore this email: nobody can sign in without the code.</p>
    </td></tr>
    <tr><td style="padding:22px 4px 0;font:400 12px/1.6 {font};color:#555a64;">
      See the wallets a trader doesn't show you.<br>
      <a href="{url}" style="color:#828793;text-decoration:none;">{host}</a> &middot; on-chain evidence, not proof of ownership.</td></tr>
  </table>
</td></tr></table></body></html>"""
    return f"{code} is your UnderTheRug code", text, html


def log(line: str) -> None:
    """One line to the service log (journalctl): sends and failures, never the code or the full address."""
    print("sign-up: " + line, file=sys.stderr, flush=True)


def masked(email: str) -> str:
    user, _, dom = email.partition("@")
    return f"{user[:2]}…@{dom}"


# --- Telegram Login (oauth.telegram.org): the same tab goes to Telegram and comes back signed by it.
# https://core.telegram.org/widgets/login#checking-authorization

TG_LOGIN_MAX_AGE_S = 3600   # an approval older than this is refused (and each one works once)


def tg_login_url(bot_token: str, site_url: str) -> str | None:
    """Where "Continue with Telegram" sends the tab: Telegram's login page for our bot, back to the site after.
    request_access=write lets the bot message them (their alerts), as pressing Start would."""
    import urllib.parse
    bot_id = (bot_token or "").split(":", 1)[0]
    if not bot_id.isdigit():
        return None
    origin = site_url.rstrip("/")
    return "https://oauth.telegram.org/auth?" + urllib.parse.urlencode(
        {"bot_id": bot_id, "origin": origin, "request_access": "write", "return_to": origin + "/"})


def tg_login_check(data: dict, bot_token: str, now: float) -> dict | None:
    """The Telegram user if `data` (id, first_name, ..., auth_date, hash) is signed by Telegram for our bot and
    fresh; else None. The key is SHA-256 of the bot token; the message is the other fields, sorted, key=value, one
    per line."""
    import hashlib
    import hmac
    if not isinstance(data, dict) or not bot_token:
        return None
    fields = {str(k): str(v) for k, v in data.items() if k != "hash" and v is not None and str(v) != ""}
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    want = hmac.new(hashlib.sha256(bot_token.encode()).digest(), check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want, str(data.get("hash") or "")):
        return None
    try:
        age = now - int(fields.get("auth_date", "0"))
        uid = int(fields.get("id", "0"))
    except ValueError:
        return None
    if uid <= 0 or not (-60 <= age <= TG_LOGIN_MAX_AGE_S):
        return None
    return {"id": uid, "first_name": fields.get("first_name"), "last_name": fields.get("last_name"),
            "username": fields.get("username"), "hash": data["hash"]}
