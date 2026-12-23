"""Measure the per-token approach: KOL trades only on the board's hot tokens (5 m volume spikes), under the credit cap.

    zsh -ic '.venv/bin/python scripts/cabalspy_hot_measure.py --minutes 60 --budget 1000 --out FILE.jsonl'

Every REFRESH_S: Jupiter's top lists (free); hot = 5 m volume >= runners.SHOW_MIN_VOL_M5, not major, no wash signs.
A token turning hot gets one REST /tokens/transactions?mint= (10 credits: every KOL trade in it so far), then a tx
stream subscription filtered to its mint (1 credit a trade); it is unsubscribed GRACE_S after leaving the hot set.
Logs every message and REST answer to --out. Stops at --minutes, --budget (this run) or the global cap.
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from undertherug import cabalfeed as c, runners as R  # noqa: E402

REFRESH_S = 60
GRACE_S = 600


def hot_mints(market, now: int, min_vol: float = R.SHOW_MIN_VOL_M5) -> dict[str, dict]:
    """Like the board: 5 m volume bar, memecoins under $50M (caught-early runners like Punch stay), no wash signs."""
    out = {}
    for m in market.jupiter():
        if ((m.get("vol_m5") or 0) < min_vol or m["mint"] in R.EXCLUDED or m.get("not_meme")
                or (m.get("fdv") or 0) > R.MAJOR_ANY_FDV or R.wash_signs(m)):
            continue
        out[m["mint"]] = {"symbol": m.get("symbol"), "vol_m5": m.get("vol_m5"), "fdv": m.get("fdv")}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=60)
    ap.add_argument("--budget", type=int, default=1000)
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-rest", action="store_true")
    ap.add_argument("--min-vol", type=float, default=R.SHOW_MIN_VOL_M5)
    a = ap.parse_args()
    meter = c.CreditMeter()
    orig_cap, start = meter.cap, meter.spent
    meter.data["cap"] = min(orig_cap, start + a.budget)
    end = time.time() + a.minutes * 60
    out = open(a.out, "a")
    lock = threading.Lock()

    def log(kind, obj):
        with lock:
            out.write(json.dumps({"t": time.time(), "kind": kind, "obj": obj}) + "\n")
            out.flush()

    stop = threading.Event()
    ws = c.connect()
    ws.sock.settimeout(30)

    def reader():
        while not stop.is_set():
            try:
                raw = ws.recv()
            except socket.timeout:
                try:
                    ws.send_json({"op": "ping"})
                except OSError:
                    break
                continue
            except (OSError, ConnectionError) as e:
                log("ws_error", str(e))
                break
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            meter.charge("signal" if msg.get("event") in ("signal", "call") else "event")
            log("ws", msg)
            if not meter.can(c.COST["signal"]):
                log("cap", meter.spent)
                break
        stop.set()

    threading.Thread(target=reader, daemon=True).start()
    market = R.HttpMarket()
    subs: dict[str, int] = {}          # mint -> last seen hot
    seen: set[str] = set()
    while not stop.is_set() and time.time() < end:
        now = int(time.time())
        try:
            hot = hot_mints(market, now, a.min_vol)
        except Exception as e:  # noqa: BLE001
            log("jup_error", str(e)[:200])
            hot = {}
        log("hot", hot)
        for mint, info in hot.items():
            if mint not in seen and not a.no_rest and meter.can(c.COST["rest"] + c.COST["signal"]):
                seen.add(mint)
                try:
                    body = c.rest_get("tokens/transactions", {"blockchain": "solana", "mint": mint, "type": "kol",
                                                              "limit": 100}, meter)
                    d = body.get("data") or {}
                    log("rest", {"mint": mint, "symbol": info["symbol"], "n": len(d.get("transactions") or []),
                                 "pagination": d.get("pagination"), "body": body})
                except (c.CabalError, c.CapReached) as e:
                    log("rest_error", {"mint": mint, "err": str(e)[:300]})
            seen.add(mint)
            if mint not in subs:
                ws.send_json({"op": "subscribe", "stream": "tx", "blockchain": "solana", "type": "kol", "token": mint})
                log("sub", {"mint": mint, "symbol": info["symbol"], "n_subs": len(subs) + 1})
            subs[mint] = now
        for mint, last in list(subs.items()):
            if now - last > GRACE_S:
                ws.send_json({"op": "unsubscribe", "stream": "tx", "blockchain": "solana", "type": "kol", "token": mint})
                log("unsub", {"mint": mint})
                del subs[mint]
        log("meter", {"spent_run": meter.spent - start, "subs": len(subs), "seen": len(seen)})
        stop.wait(REFRESH_S)
    stop.set()
    ws.close()
    meter.data["cap"] = orig_cap
    meter._save()
    print(json.dumps({"spent_this_run": meter.spent - start, "tokens_seen": len(seen), "meter": meter.data}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
