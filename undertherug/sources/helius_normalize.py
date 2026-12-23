"""Map Helius Enhanced Transactions JSON into the normalized Tx model.

Reference shape (verify against current Helius docs):
  {signature, slot, timestamp, type, source, fee, feePayer, transactionError,
   nativeTransfers: [{fromUserAccount, toUserAccount, amount}],
   tokenTransfers:  [{fromUserAccount, toUserAccount, fromTokenAccount, toTokenAccount, tokenAmount, mint}],
   accountData:     [{account, nativeBalanceChange, tokenBalanceChanges: [{userAccount, tokenAccount, mint, rawTokenAmount}]}],
   instructions:    [{programId, accounts, data, innerInstructions: [{programId, ...}]}]}
"""
from __future__ import annotations

from ..models import NativeTransfer, TokenTransfer, Tx


def normalize_helius_tx(raw: dict) -> Tx:
    programs: set[str] = set()
    for ix in raw.get("instructions") or []:
        if ix.get("programId"):
            programs.add(ix["programId"])
        for inner in ix.get("innerInstructions") or []:
            if inner.get("programId"):
                programs.add(inner["programId"])

    token_accounts: set[str] = set()
    for ad in raw.get("accountData") or []:
        for tbc in ad.get("tokenBalanceChanges") or []:
            if tbc.get("tokenAccount"):
                token_accounts.add(tbc["tokenAccount"])

    tokens = []
    for t in raw.get("tokenTransfers") or []:
        for k in ("fromTokenAccount", "toTokenAccount"):
            if t.get(k):
                token_accounts.add(t[k])
        tokens.append(
            TokenTransfer(
                src=t.get("fromUserAccount") or "",
                dst=t.get("toUserAccount") or "",
                mint=t.get("mint") or "",
                amount=float(t.get("tokenAmount") or 0),
                src_token_account=t.get("fromTokenAccount"),
                dst_token_account=t.get("toTokenAccount"),
            )
        )

    native = tuple(
        NativeTransfer(src=n.get("fromUserAccount") or "", dst=n.get("toUserAccount") or "", lamports=int(n.get("amount") or 0))
        for n in raw.get("nativeTransfers") or []
    )
    # A wallet that is also listed as a token account owner must not be dropped as a token account.
    owners = {t.src for t in tokens} | {t.dst for t in tokens}
    for ad in raw.get("accountData") or []:
        for tbc in ad.get("tokenBalanceChanges") or []:
            if tbc.get("userAccount"):
                owners.add(tbc["userAccount"])
    token_accounts -= owners

    return Tx(
        signature=raw["signature"],
        slot=int(raw.get("slot") or 0),
        ts=int(raw.get("timestamp") or 0),
        fee_payer=raw.get("feePayer") or "",
        type=raw.get("type") or "UNKNOWN",
        source=raw.get("source") or "UNKNOWN",
        failed=bool(raw.get("transactionError")),
        programs=frozenset(programs),
        native=native,
        tokens=tuple(tokens),
        token_accounts=frozenset(token_accounts),
    )
