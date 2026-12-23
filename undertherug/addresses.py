"""Solana address sanity checks (base58, 32-byte public key)."""
from __future__ import annotations

from functools import lru_cache

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_IDX = {c: i for i, c in enumerate(B58)}


def b58decode(s: str) -> bytes:
    n = 0
    for c in s:
        if c not in _IDX:
            raise ValueError(f"invalid base58 character {c!r}")
        n = n * 58 + _IDX[c]
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    pad = len(s) - len(s.lstrip("1"))
    return b"\x00" * pad + raw


def b58encode(b: bytes) -> str:
    n = int.from_bytes(b, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = B58[r] + out
    pad = len(b) - len(b.lstrip(b"\x00"))
    return "1" * pad + out


def is_valid_address(s: str) -> bool:
    try:
        return 32 <= len(s) <= 44 and len(b58decode(s)) == 32
    except ValueError:
        return False


# ed25519 (Curve25519 in Edwards form): a keypair wallet's address is a point on the curve. Program-derived
# addresses (PDAs: pool and vault authorities, position and program accounts) are chosen to be OFF the curve,
# so no private key exists for them: they cannot be anyone's side wallet. Live (2026-12-04): 0 of 114 confirmed
# side wallets are off-curve; a PancakeSwap lookup had 21 of 28 candidates off-curve (liquidity pools).
_P = 2 ** 255 - 19
_D = (-121665 * pow(121666, _P - 2, _P)) % _P


@lru_cache(maxsize=65536)  # every page view re-scores reports: answer each address once per process
def is_on_curve(s: str) -> bool:
    """True when `s` decodes to a valid ed25519 point (a keypair address); False for PDAs and junk."""
    try:
        b = b58decode(s)
    except ValueError:
        return False
    if len(b) != 32:
        return False
    n = int.from_bytes(b, "little")
    sign, y = n >> 255, n & ((1 << 255) - 1)
    if y >= _P:
        return False
    y2 = y * y % _P
    u, v = (y2 - 1) % _P, (_D * y2 + 1) % _P
    if u == 0:
        return sign == 0
    # x^2 = u/v must be a square mod p; u/v and u*v are squares together (one exponentiation, no inverse)
    return pow(u * v % _P, (_P - 1) // 2, _P) == 1
