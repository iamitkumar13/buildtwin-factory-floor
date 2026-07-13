"""Core data model for the panel pipeline.

Design notes:
- Panels are kept as plain dataclasses; every mutation performed by the
  pipeline is recorded as a Provenance entry so the output is auditable (R9).
- A Defect never aborts the run; it is collected and reported (brief: "one
  bad panel must never abort the run").
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional

SEV_ERROR = "error"      # rule violated; affects panel status
SEV_WARNING = "warning"  # recoverable issue, fixed with recorded provenance
SEV_INFO = "info"        # traceability record (e.g. fabrication rounding)

REQUIRED_FIELDS = ("width", "height", "thickness", "concrete_grade")


@dataclass
class Defect:
    panel_id: str
    entity_id: Optional[str]
    rule: str
    severity: str
    message: str
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Provenance:
    """One recorded change: field `field` went from `before` to `after`."""
    field: str
    before: Any
    after: Any
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Opening:
    id: str
    type: str
    x: float
    y: float
    w: float
    h: float


@dataclass
class Embed:
    id: str
    type: str
    x: float
    y: float


@dataclass
class Panel:
    # `uid` is the pipeline-internal unique key; `source_id` is the id as it
    # appeared in the export. They differ only for duplicate-id panels (R2).
    uid: str
    source_id: str
    name: str
    width: Optional[float] = None
    height: Optional[float] = None
    thickness: Optional[float] = None
    concrete_grade: Optional[str] = None
    openings: list[Opening] = field(default_factory=list)
    embeds: list[Embed] = field(default_factory=list)
    provenance: list[Provenance] = field(default_factory=list)
    # ok        -> clean panel
    # degraded  -> usable after recorded repairs, or carries rule violations
    # rejected  -> quantities cannot be produced (missing required field, R5)
    status: str = "ok"

    def missing_required(self) -> list[str]:
        return [f for f in REQUIRED_FIELDS if getattr(self, f) is None]

    def is_perimeter(self) -> bool:
        return "perimeter" in (self.name or "").lower()

    def to_dict(self) -> dict:
        return {
            "uid": self.uid,
            "source_id": self.source_id,
            "name": self.name,
            "width": self.width,
            "height": self.height,
            "thickness": self.thickness,
            "concrete_grade": self.concrete_grade,
            "openings": [asdict(o) for o in self.openings],
            "embeds": [asdict(e) for e in self.embeds],
            "status": self.status,
            "provenance": [p.to_dict() for p in self.provenance],
        }
