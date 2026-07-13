"""Durable session memory: a decision store DISTINCT from raw chat history.

Chat history is what was said; the decision store is what was DECIDED.
Only the (small, structured) decision store is injected into later LLM
calls, so a decision made in turn 1 still governs turn 30 even when the
raw text of turn 1 no longer fits the context budget. Persisted to disk as
JSON so a session survives process restarts.
"""
from __future__ import annotations

import json
import os
import re
import time


class DecisionStore:
    def __init__(self, path: str):
        self.path = path
        self.decisions: list[dict] = []
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.decisions = json.load(f).get("decisions", [])

    def record(self, key: str, value, statement: str, turn: int) -> dict:
        decision = {"key": key, "value": value, "statement": statement,
                    "turn": turn, "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        # newest decision for a key wins; older ones are kept as history
        self.decisions.append(decision)
        self._flush()
        return decision

    def get(self, key: str, default=None):
        for d in reversed(self.decisions):
            if d["key"] == key:
                return d["value"]
        return default

    def latest(self) -> dict:
        out = {}
        for d in self.decisions:
            out[d["key"]] = d["value"]
        return out

    def summary(self) -> str:
        """Compact rendering injected into LLM context (counted against the
        budget — it is a few lines, never the raw conversation)."""
        if not self.decisions:
            return "(none)"
        lines = []
        for key, value in self.latest().items():
            lines.append(f"- {key} = {value}")
        return "\n".join(lines)

    def _flush(self) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"decisions": self.decisions}, f, indent=2)


DECISION_PATTERNS = [
    # "net area is computed with the UNION of overlapping openings"
    (re.compile(r"net[\s-]?area.*\bunion\b", re.I | re.S),
     ("net_area_convention", "union")),
    (re.compile(r"net[\s-]?area.*\b(simple[\s-]?sum|sum)\b", re.I | re.S),
     ("net_area_convention", "sum")),
]


def parse_decision(statement: str) -> tuple[str, object] | None:
    """Map a natural-language project decision onto a structured key/value.
    Unrecognized decisions are stored verbatim under a generic key so they
    are still durable and surfaced in later turns."""
    for pattern, kv in DECISION_PATTERNS:
        if pattern.search(statement):
            return kv
    return None
