"""Data-source interface. Anything that can page a wallet's parsed history newest-first fits."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..models import Tx


class SourceError(RuntimeError):
    pass


@runtime_checkable
class DataSource(Protocol):
    name: str

    def get_transactions(self, address: str, *, before: str | None = None, limit: int = 100) -> list[Tx]:
        """One API call. Return up to `limit` txs involving `address`, newest first,
        strictly older than signature `before` (if given). Fewer than `limit` means end of history."""
        ...

    def get_transfers(self, address: str, *, before: str | None = None, limit: int = 100) -> tuple[list[Tx], str | None]:
        """One API call. Plain transfers only (no swaps), newest first, older than `before`.
        Returns (txs, cursor): pass `cursor` as `before` for the next call; cursor None = end of history.
        A page may be short or empty while history continues (the server scans a window per call)."""
        ...
