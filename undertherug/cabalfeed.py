"""CabalSpy KOL signals for the runner board, under a hard credit cap.

CabalSpy fires an *entry* signal when enough tracked KOL wallets buy the same token and an *exit* signal when enough
of them have sold (wss://stream.cabalspy.xyz, stream "signal"). The board turns those into public KOL buys and sells,
so it sees KOL group buys live without watching any wallet itself (watching ~80 KOL wallets on the Helius webhook
flooded the e2-small twice on 2026-12-10).

Billing (docs.cabalspy.xyz/pricing): REST request 10 credits, WebSocket event 1, signal / call event 20. We count every
call ourselves in a persisted meter (`CreditMeter`, a small JSON file); `X-Credits-Charged` is used when a REST answer
carries it. Once the meter reaches `CREDIT_CAP` the feed closes its connection and makes no more calls until the owner
raises the cap (the constant, or the file's `cap`).

Stdlib only: a minimal WebSocket client (RFC 6455, text frames, ping/pong, close) over ssl sockets. The API key comes
from CABALSPY_API_KEY (env only), sent as an Authorization header, never in a URL we log.
"""
from __future__ import annotations

import base64
import json
import os
import socket
import ssl
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CREDIT_CAP = 5_000                  # owner's rule: this work stops at 5,000 CabalSpy credits in total
COST = {"rest": 10, "signal": 20, "call": 20, "event": 1}
STREAM_HOST = "stream.cabalspy.xyz"
API = "https://api.cabalspy.xyz/v1"
UA = "undertherug/0.1"
METER_FILE = "cabalfeed_meter.local.txt"   # JSON; gitignored (*.local.txt)


class CapReached(Exception):
    pass


class CabalError(Exception):
    pass


# --- the credit meter

class CreditMeter:
    """{"cap": int, "spent": int, "by_kind": {kind: credits}, "events": {kind: count}, "log": [...]} on disk. Thread-safe.
    `cap` in the file can only lower the module constant's cap or match a raise the owner wrote there."""

    def __init__(self, path: str | Path = METER_FILE, cap: int | None = None):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.data = {"cap": CREDIT_CAP, "spent": 0, "by_kind": {}, "events": {}}
        if self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text()))
            except (OSError, ValueError):
                pass
        if cap is not None:
            self.data["cap"] = cap

    @property
    def cap(self) -> int:
        return int(self.data.get("cap") or CREDIT_CAP)

    @property
    def spent(self) -> int:
        return int(self.data.get("spent") or 0)

    def left(self) -> int:
        return max(0, self.cap - self.spent)

    def can(self, cost: int) -> bool:
        return self.spent + cost <= self.cap

    def charge(self, kind: str, credits: int | None = None) -> int:
        """Counts one event of `kind`; returns the credits left."""
        c = COST.get(kind, 1) if credits is None else int(credits)
        with self._lock:
            d = self.data
            d["spent"] = self.spent + c
            d.setdefault("by_kind", {})[kind] = d["by_kind"].get(kind, 0) + c
            d.setdefault("events", {})[kind] = d["events"].get(kind, 0) + 1
            self._save()
            return self.left()

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1))
        tmp.replace(self.path)


# --- REST (10 credits a call)

def rest_get(path: str, params: dict, meter: CreditMeter, api_key: str | None = None, timeout: float = 30) -> dict:
    key = api_key or os.environ.get("CABALSPY_API_KEY", "")
    if not key:
        raise CabalError("no CABALSPY_API_KEY")
    if not meter.can(COST["rest"]):
        raise CapReached(f"CabalSpy credit cap reached ({meter.spent}/{meter.cap})")
    url = f"{API}/{path.lstrip('/')}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json",
                                               "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            charged = r.headers.get("X-Credits-Charged")
            body = json.loads(r.read(20_000_000))
    except urllib.error.HTTPError as e:
        meter.charge("rest")      # assume billed; a refused call is cheap to overcount
        raise CabalError(f"CabalSpy answered {e.code}: {e.read(300)!r}") from None
    meter.charge("rest", int(charged) if charged and charged.isdigit() else None)
    return body


# --- a minimal WebSocket client

class WebSocket:
    def __init__(self, host: str, path: str = "/", headers: dict | None = None, timeout: float = 30):
        raw = socket.create_connection((host, 443), timeout=timeout)
        self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        key = base64.b64encode(os.urandom(16)).decode()
        lines = [f"GET {path} HTTP/1.1", f"Host: {host}", "Upgrade: websocket", "Connection: Upgrade",
                 f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13", f"User-Agent: {UA}"]
        lines += [f"{k}: {v}" for k, v in (headers or {}).items()]
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise CabalError("stream closed during the handshake")
            head += chunk
        head, self._buf = head.split(b"\r\n\r\n", 1)
        status = head.split(b"\r\n", 1)[0].decode("latin-1")
        if " 101 " not in status + " ":
            raise CabalError(f"stream handshake refused: {status[:100]}")
        self._send_lock = threading.Lock()
        self.closed = False

    def _read(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("stream closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", n)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self._send_lock:
            self.sock.sendall(head + mask + body)

    def send_json(self, obj) -> None:
        self._send_frame(0x1, json.dumps(obj).encode())

    def recv(self) -> str | None:
        """The next text message (pings answered here). None once the server closes."""
        parts: list[bytes] = []
        while True:
            b0, b1 = self._read(2)
            fin, op, n = b0 & 0x80, b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            mask = self._read(4) if b1 & 0x80 else None
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if op == 0x9:
                self._send_frame(0xA, data)
                continue
            if op == 0xA:
                continue
            if op == 0x8:
                self.closed = True
                code = struct.unpack("!H", data[:2])[0] if len(data) >= 2 else 0
                raise ConnectionError(f"stream closed by server ({code} {data[2:200].decode('utf-8', 'replace')})")
            parts.append(data)
            if fin:
                return b"".join(parts).decode("utf-8", "replace")

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            try:
                self._send_frame(0x8, struct.pack("!H", 1000))
            except OSError:
                pass
        try:
            self.sock.close()
        except OSError:
            pass


# --- the signal stream

def subscribe_msg(min_buy: float = 0.0, entry_at=(3,), exit_at=(1,), **extra) -> dict:
    kol = {"entry_at": list(entry_at), "exit_at": list(exit_at)}
    if min_buy:
        kol["min_buy"] = min_buy
    return {"op": "subscribe", "stream": "signal", "blockchain": "solana", "token": "*", "kol": kol, **extra}


def connect(api_key: str | None = None) -> WebSocket:
    key = api_key or os.environ.get("CABALSPY_API_KEY", "")
    if not key:
        raise CabalError("no CABALSPY_API_KEY")
    return WebSocket(STREAM_HOST, "/", {"Authorization": f"Bearer {key}"})


def run_stream(sub: dict, meter: CreditMeter, on_signal, *, on_other=None, stop: threading.Event | None = None,
               connect_fn=connect, log=None) -> str:
    """One connection: subscribe, then hand each signal event to `on_signal(msg)` after charging it. Closes before the
    meter would pass its cap (one signal = 20 credits). Returns why it ended: "cap", "stop" or the error."""
    log = log or (lambda m: print(f"cabalfeed: {m}", file=sys.stderr, flush=True))
    if not meter.can(COST["signal"]):
        return "cap"
    ws = connect_fn()
    try:
        ws.send_json(sub)
        while not (stop and stop.is_set()):
            try:
                raw = ws.recv()
            except socket.timeout:
                ws.send_json({"op": "ping"})      # quiet stream: keep it alive (a pong may be billed as 1)
                continue
            try:
                msg = json.loads(raw)
            except (TypeError, ValueError):
                continue
            ev = msg.get("event") if isinstance(msg, dict) else None
            if ev in ("signal", "call"):
                meter.charge(ev)
                on_signal(msg)
            else:
                meter.charge("event")             # tx events, welcome / subscribed / pong: 1 each (counted to be safe)
                if on_other:
                    on_other(msg)
            if not meter.can(COST["signal"]):     # the next message could be a 20-credit signal
                log(f"credit cap reached ({meter.spent}/{meter.cap}): disconnecting")
                return "cap"
        return "stop"
    except (OSError, ConnectionError, CabalError) as e:
        return f"error: {e}"
    finally:
        ws.close()
