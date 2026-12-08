"""A dropped connection, a reset or a read timeout from a data provider is retried like a 5xx (offline: urlopen
is faked). Before this, one `RemoteDisconnected` on a busy wallet's hundreds of calls failed the whole lookup."""
import http.client
import io
import json

import pytest

from undertherug.config import HeliusConfig, SolscanConfig
from undertherug.sources import helius, solscan
from undertherug.sources.base import SourceError


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_urlopen(failures):
    calls = []

    def urlopen(req, timeout=None):
        calls.append(req.full_url)
        if failures:
            raise failures.pop(0)
        return Resp(json.dumps({"ok": True}).encode())
    return urlopen, calls


@pytest.mark.parametrize("err", [http.client.RemoteDisconnected("Remote end closed connection without response"),
                                 ConnectionResetError(54, "Connection reset by peer"), TimeoutError("The read operation timed out"),
                                 http.client.IncompleteRead(b"")])
def test_helius_retries_network_blips(monkeypatch, err):
    urlopen, calls = fake_urlopen([err, err])
    monkeypatch.setattr(helius.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(helius.time, "sleep", lambda s: None)
    src = helius.HeliusSource(HeliusConfig(api_key="secret-key-123", max_rps=0))
    assert src._get_json("https://api.helius.xyz/v0/addresses/x/transactions?api-key=secret-key-123") == {"ok": True}
    assert len(calls) == 3


def test_helius_gives_up_with_a_clear_message_and_no_key(monkeypatch):
    urlopen, calls = fake_urlopen([http.client.RemoteDisconnected("Remote end closed connection without response")] * 10)
    monkeypatch.setattr(helius.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(helius.time, "sleep", lambda s: None)
    src = helius.HeliusSource(HeliusConfig(api_key="secret-key-123", max_rps=0), max_retries=2)
    with pytest.raises(SourceError) as e:
        src._get_json("https://api.helius.xyz/v0/addresses/x/transactions?api-key=secret-key-123")
    assert "network error on history page" in str(e.value) and "RemoteDisconnected" in str(e.value)
    assert "secret-key-123" not in str(e.value) and len(calls) == 3


def test_solscan_retries_network_blips(monkeypatch):
    urlopen, calls = fake_urlopen([http.client.RemoteDisconnected("closed"), TimeoutError()])
    monkeypatch.setattr(solscan.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(solscan.time, "sleep", lambda s: None)
    src = solscan.SolscanSource(SolscanConfig(api_key="k"))
    assert src._get_json("https://pro-api.solscan.io/v2.0/account/transfer") == {"ok": True} and len(calls) == 3


def test_solscan_usage_is_parsed_and_checked(monkeypatch):
    from undertherug.config import SolscanConfig
    from undertherug.sources.solscan import SolscanSource
    src = SolscanSource(SolscanConfig(api_key="k"), max_retries=0)
    seen = []
    monkeypatch.setattr(src, "_get_json", lambda url: seen.append(url) or {"success": True, "data": {
        "usage_cus": 1234500, "remaining_cus": 18765500, "total_cu_24h": "4500", "total_requests_24h": 45,
        "last_cu_reset_date": "2026-12-01T00:00:00Z", "renew_date": "2026-12-01", "end_date": None}})
    u = src.usage()
    assert seen == ["https://pro-api.solscan.io/v2.0/monitor/usage"]
    assert u == {"used": 1234500, "remaining": 18765500, "total_24h": 4500, "requests_24h": 45,
                 "reset": "2026-12-01T00:00:00Z", "renew": "2026-12-01", "end": None}
    monkeypatch.setattr(src, "_get_json", lambda url: {"success": True, "data": {"usage_cus": "lots", "remaining_cus": -5}})
    assert src.usage()["used"] is None and src.usage()["remaining"] is None
