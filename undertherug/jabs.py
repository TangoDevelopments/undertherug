"""Daily jabs for @UnderTheRugIO: one trolly post a day to the admin bot, posted by hand (nothing is posted to X).

The queue is `jabs/posts.md` (shipped with the code), in the build-log format (`buildlog.posts`): `## #N title`
sections with the post as a `>` quote, no image. Jabs poke at the practice (bundles, side wallets, fresh-wallet
funding, exit liquidity), never at a person. Which were sent is kept in the usage DB (kv `jab:sent`).

Model later (opt-in, owner 2026-12-04): once the queue is empty, and only with UTR_JAB_MODEL + ANTHROPIC_API_KEY
set, `model_jab` writes one new jab in the voice of the queue's posts. It must pass `check` (one retry with the
errors) or nothing is sent. No news source yet: current-events jokes need one (`topic` is the hook for it).
Stdlib only.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import buildlog
from .xdrafts import B58_FULL, BRAND, HANDLE, MAX_LEN, URL, banned_words, tweet_len

DIR = Path(__file__).with_name("jabs")
NEVER = ("ai judge", "judge", "same person", "same guy", "same wallet owner")   # beyond x_banned.txt
SITE = re.compile(r"^(?:https?://)?undertherug\.io/?$", re.I)


def posts(path: Path | None = None) -> list[dict]:
    """[{n, title, text, image: None}], in number order."""
    return buildlog.posts(path or DIR / "posts.md")


def check(text: str, banned: list[str] | None = None) -> list[str]:
    """Everything wrong with one jab ([] = it may go to the owner)."""
    if not isinstance(text, str) or not text.strip():
        return ["The jab is empty."]
    errs = []
    banned = banned_words() if banned is None else banned
    if tweet_len(text) > MAX_LEN:
        errs.append(f"It is {tweet_len(text)} characters (max {MAX_LEN}).")
    plain = BRAND.sub(" ", text).lower()
    for w in list(banned) + list(NEVER):
        if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", plain):
            errs.append(f"It uses a banned word: \"{w}\".")
    if B58_FULL.search(text):
        errs.append("It has a full-length address.")
    for h in HANDLE.findall(text):
        if h.lower() != "@undertherugio":
            errs.append(f"It names an account: {h}")
    for u in URL.findall(text):
        if not SITE.match(u.rstrip(".,;:!?)")):
            errs.append(f"It links somewhere other than undertherug.io: {u}")
    return errs


STYLE = """You write one short, trolly post for @UnderTheRugIO, a Solana tool that finds wallets strongly linked
on-chain to a trader. Poke fun at the practice: bundled launches, hidden side wallets, fresh wallets funded from a
main one, exit liquidity. Dry, specific, funny.
Rules:
- Never name or hint at a real trader, token, project, account or wallet. No @handles, no addresses.
- No accusations (rug, scam, insider, exposed, caught). Never say or imply who owns a wallet ("same person", "alt").
- No buy/sell calls, no price talk, no hype words (moon, pump, ape, 100x).
- Never mention AI, models or a judge.
- At most 260 characters. At most one emoji. Optional link: undertherug.io (nothing else).
Answer with JSON only: {"text": "the post"}."""


def model_jab(key: str, model: str, examples: list[str] = (), errors: list[str] = (), topic: str | None = None,
              timeout: float = 60) -> str:
    """One model call (Anthropic Messages API, urllib). Raises on any failure; the caller sends nothing."""
    user = "Approved posts (match the voice, write a NEW joke):\n---\n" + "\n---\n".join(examples[-12:])
    if topic:
        user += "\n\nToday's topic (from the news; still no names): " + topic
    if errors:
        user += "\n\nYour last post was rejected for:\n- " + "\n- ".join(errors) + "\nFix all of them."
    body = json.dumps({"model": model, "max_tokens": 400, "system": STYLE,
                       "messages": [{"role": "user", "content": user}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, method="POST", headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read())
    text = "".join(b.get("text", "") for b in out.get("content") or [] if b.get("type") == "text")
    m = re.search(r"\{.*\}", text, re.S)
    jab = json.loads(m.group(0)).get("text") if m else None
    if not isinstance(jab, str):
        raise ValueError("the model didn't answer with {\"text\": ...}")
    return jab.strip()


def write_model_jab(key: str, model: str, examples: list[str], call=None) -> tuple[str | None, list[str]]:
    """(jab, []) when the model's post passes the checker (one retry with the errors), else (None, errors)."""
    call = call or model_jab
    errs: list[str] = []
    for _ in range(2):
        try:
            jab = call(key, model, examples, errs)
        except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
            return None, [f"The model call failed ({str(e)[:120]})."]
        errs = check(jab)
        if not errs:
            return jab, []
    return None, errs
