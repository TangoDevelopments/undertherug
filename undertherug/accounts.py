"""Is a looked-up address a wallet at all?

People paste token accounts (Solscan's holder lists, some wallet apps show them), token mints, pools and
programs. Those never send or receive in their own name, so a lookup finds nothing (live, 2026-12-10:
EYSN…, a Ce2g…pump token account, 500 txs, 0 candidates). One RPC getAccountInfo (jsonParsed) before a
lookup is charged tells them apart; a token account names the wallet that owns it, which is what to look up.

`not_a_wallet` decides from that answer alone (no API calls) and returns None for anything that may be a
wallet: no account (an empty wallet), System-owned, or an on-curve account owned by some other program
(rare; better a lookup than a wrong refusal). Any failure upstream also means "go ahead".
"""
from __future__ import annotations

from .addresses import is_on_curve

SYSTEM_PROGRAM = "11111111111111111111111111111111"
TOKEN_PROGRAMS = {"TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"}


def short(a: str) -> str:
    return f"{a[:4]}…{a[-4:]}" if len(a) > 10 else a


def not_a_wallet(address: str, info: dict | None, symbol: str | None = None) -> dict | None:
    """None, or {kind, error, owner?, mint?, symbol?} for an address that is not a wallet. `info` is getAccountInfo's
    `value` (jsonParsed). `owner` is set only when it's a wallet the user can look up instead."""
    if not isinstance(info, dict):
        return None
    prog = info.get("owner")
    data = info.get("data") if isinstance(info.get("data"), dict) else {}
    parsed = data.get("parsed") if isinstance(data.get("parsed"), dict) else {}
    pinfo = parsed.get("info") if isinstance(parsed.get("info"), dict) else {}
    if prog == SYSTEM_PROGRAM:
        return None
    if prog in TOKEN_PROGRAMS and parsed.get("type") == "account":
        owner, mint = str(pinfo.get("owner") or ""), str(pinfo.get("mint") or "")
        what = f"${symbol}" if symbol else short(mint) if mint else "one token"
        out = {"kind": "token_account", "mint": mint or None, "symbol": symbol}
        if owner and is_on_curve(owner):
            out["owner"] = owner
            out["error"] = (f"This is a token account, not a wallet: it holds {what} for the wallet "
                            f"{short(owner)}. Look that up instead?")
        else:
            out["error"] = (f"This is a token account, not a wallet: it holds {what} for a program account "
                            "(likely a liquidity pool), so there is no wallet behind it to look up.")
        return out
    if prog in TOKEN_PROGRAMS and parsed.get("type") == "mint":
        return {"kind": "token_mint", "mint": address,
                "error": "This is a token's mint address, not a wallet. Paste a wallet address instead."}
    if info.get("executable"):
        return {"kind": "program", "error": "This is a program, not a wallet. Paste a wallet address instead."}
    if not is_on_curve(address):
        return {"kind": "program_account",
                "error": "This is a program account (a pool, vault or app account), not a wallet: no one holds a "
                         "key to it. Paste a wallet address instead."}
    return None
