"""Normalized, source-independent data model. Every adapter maps into these types."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property

LAMPORTS_PER_SOL = 1_000_000_000
WSOL_MINT = "So11111111111111111111111111111111111111112"


def sol(lamports: int) -> float:
    return lamports / LAMPORTS_PER_SOL


@dataclass(frozen=True)
class NativeTransfer:
    src: str
    dst: str
    lamports: int


@dataclass(frozen=True)
class TokenTransfer:
    """Owner-level token movement. src/dst are OWNER wallets, not token accounts."""
    src: str
    dst: str
    mint: str
    amount: float
    src_token_account: str | None = None
    dst_token_account: str | None = None


@dataclass(frozen=True)
class Tx:
    signature: str
    slot: int
    ts: int  # unix seconds
    fee_payer: str
    type: str  # source-provided classification, e.g. "TRANSFER", "SWAP"; "UNKNOWN" if absent
    source: str  # e.g. "SYSTEM_PROGRAM", "JUPITER"
    failed: bool
    programs: frozenset[str]  # every program id invoked, incl. inner instructions
    native: tuple[NativeTransfer, ...]
    tokens: tuple[TokenTransfer, ...]
    token_accounts: frozenset[str]  # token-account addresses seen in this tx (not wallets)

    @cached_property
    def swap_shaped(self) -> bool:
        """Some owner both sends and receives in this tx, across two or more assets (SOL == wSOL).
        Catches swaps through routers/programs we have no label for. Transfers into token
        accounts (wraps, ATA rent) are ignored so they don't look like an asset leg."""
        sent: dict[str, set[str]] = {}
        got: dict[str, set[str]] = {}
        for n in self.native:
            if n.src in self.token_accounts or n.dst in self.token_accounts or n.src == n.dst:
                continue
            sent.setdefault(n.src, set()).add("SOL")
            got.setdefault(n.dst, set()).add("SOL")
        for t in self.tokens:
            if not t.src or not t.dst or t.src == t.dst:
                continue
            a = "SOL" if t.mint == WSOL_MINT else t.mint
            sent.setdefault(t.src, set()).add(a)
            got.setdefault(t.dst, set()).add(a)
        # >= 2 distinct assets moved by one owner who both sends and receives. Multi-hop routes
        # (USDC -> wSOL -> token) send AND receive the intermediate asset, so "received something
        # it didn't send" is not enough.
        return any(len(out | got[o]) >= 2 for o, out in sent.items() if o in got)

    def counterparties(self, wallet: str) -> set[str]:
        out: set[str] = set()
        for t in self.native:
            if t.src == wallet:
                out.add(t.dst)
            elif t.dst == wallet:
                out.add(t.src)
        for t in self.tokens:
            if t.src == wallet:
                out.add(t.dst)
            elif t.dst == wallet:
                out.add(t.src)
        out.discard(wallet)
        out.discard("")
        return out - self.token_accounts


@dataclass
class History:
    address: str
    txs: list[Tx]  # newest first
    complete: bool  # True only if we reached the wallet's very first transaction
    stop_reason: str  # "exhausted" | "window" | "max_txs" | "budget" | "degree_cap"
    api_calls: int = 0

    @property
    def oldest(self) -> Tx | None:
        return self.txs[-1] if self.txs else None


@dataclass(frozen=True)
class SolMove:
    """A SOL transfer that survived filtering and may be a funding link."""
    src: str
    dst: str
    lamports: int
    ts: int
    slot: int
    signature: str
    fee_payer: str = ""


@dataclass(frozen=True)
class TokenMove:
    src: str  # owner wallets
    dst: str
    mint: str
    amount: float
    ts: int
    slot: int
    signature: str
    signed_by_wallet: bool  # the wallet we scanned paid the fee (i.e. initiated it)
    fee_payer: str = ""


@dataclass
class FilterStats:
    counts: dict[str, int] = field(default_factory=dict)

    def bump(self, reason: str) -> None:
        self.counts[reason] = self.counts.get(reason, 0) + 1
