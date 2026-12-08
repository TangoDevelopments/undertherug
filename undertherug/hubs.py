"""Known-hub registry (CEX, DEX programs, Jito tips, bridges). Loaded from data/hubs.toml."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

SYSTEM_PROGRAM = "11111111111111111111111111111111"


@dataclass
class HubRegistry:
    accounts: dict[str, tuple[str, str]] = field(default_factory=dict)  # addr -> (category, label)
    programs: dict[str, tuple[str, str]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path | None = None, extra: dict[str, str] | None = None) -> "HubRegistry":
        if path is None:
            raw = tomllib.loads(resources.files("undertherug").joinpath("data/hubs.toml").read_text())
        else:
            raw = tomllib.loads(Path(path).read_text())
        reg = cls()
        for cat, entries in raw.get("accounts", {}).items():
            for addr, label in entries.items():
                reg.accounts[addr] = (cat, label)
        for cat, entries in raw.get("programs", {}).items():
            for addr, label in entries.items():
                reg.programs[addr] = (cat, label)
        for addr, label in (extra or {}).items():
            reg.accounts[addr] = ("custom", label)
        return reg

    def label(self, address: str) -> str | None:
        hit = self.accounts.get(address) or self.programs.get(address)
        return hit[1] if hit else None

    def is_hub(self, address: str) -> bool:
        return address in self.accounts or address in self.programs

    FEE_SINK_CATEGORIES = frozenset({"jito_tip", "protocol_fee"})

    def is_fee_sink(self, address: str) -> bool:
        """Tip/fee accounts: pure noise for linking, dropped before they become nodes."""
        hit = self.accounts.get(address)
        return bool(hit and hit[0] in self.FEE_SINK_CATEGORIES)

    @property
    def dex_programs(self) -> set[str]:
        return {a for a, (cat, _) in self.programs.items() if cat == "dex"}

    def trade_programs_in(self, programs) -> set[str]:
        return set(programs) & self.dex_programs
