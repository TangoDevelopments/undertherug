"""Owner labels for ranked wallets (`utr label`): "linked", "not_linked" or "unsure", per lookup target.

Stored as JSON (validation/labels.local.json, gitignored) because the hand-written truth TOML keeps comments that a
writer would destroy. `utr validate` merges these labels with the truth file: a label is the owner's latest word,
so it wins over the TOML for that wallet. Labels are ground truth for measuring the scoring (and, later, the AI
judge); nothing here creates or changes a link.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from .addresses import is_valid_address

LABELS = ("linked", "not_linked", "unsure")
DEFAULT_PATH = Path("validation") / "labels.local.json"


class LabelStore:
    def __init__(self, path: str | Path = DEFAULT_PATH):
        self.path = Path(path)
        self._lock = threading.Lock()

    def load(self) -> dict[str, dict[str, dict]]:
        """{target: {wallet: {"label", "note", "ts", "band", "score"}}}; empty when there's no file yet."""
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            return {}
        return data.get("labels", {})

    def get(self, target: str) -> dict[str, dict]:
        return self.load().get(target, {})

    def set(self, target: str, wallet: str, label: str | None, note: str = "", band: str | None = None,
            score: float | None = None) -> dict | None:
        """Save one label (None clears it). band/score record what the tool said when you labelled it."""
        if not (is_valid_address(target) and is_valid_address(wallet)):
            raise ValueError("not a wallet address")
        if label is not None and label not in LABELS:
            raise ValueError(f"label must be one of {', '.join(LABELS)}")
        note = (note or "").strip()[:500]
        with self._lock:
            labels = self.load()
            per = labels.setdefault(target, {})
            if label is None:
                per.pop(wallet, None)
                if not per:
                    labels.pop(target, None)
                row = None
            else:
                row = {"label": label, "note": note, "ts": int(time.time()), "band": band, "score": score}
                per[wallet] = row
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": 1, "labels": labels}, indent=1, sort_keys=True))
            os.replace(tmp, self.path)
        return row


def merge_case(case: dict | None, labels: dict[str, dict]) -> dict:
    """A truth case with labels applied: "linked" adds to linked, "not_linked" to not_linked; a label moves a
    wallet out of the other list. "unsure" removes it from both (not counted)."""
    case = dict(case or {})
    linked = list(case.get("linked", []))
    not_linked = list(case.get("not_linked", []))
    for w, row in labels.items():
        lab = row.get("label")
        linked = [a for a in linked if a != w]
        not_linked = [a for a in not_linked if a != w]
        if lab == "linked":
            linked.append(w)
        elif lab == "not_linked":
            not_linked.append(w)
    case["linked"], case["not_linked"] = linked, not_linked
    return case
