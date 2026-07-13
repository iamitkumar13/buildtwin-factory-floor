"""Fabrication view: R8 (round every dimension to the nearest 5 mm) vs
R9 (every output dimension must exactly match the source model).

These two rules conflict by design. Resolution (DECISIONS.md):
- normalized_panels.json keeps MODEL dimensions untouched (R9 holds there);
- fabrication dimensions are a separate derived view with R8 applied;
- every fabrication value that deviates from the model is recorded as an
  R9 'info' traceability defect — a deviation record, not a violation.
Shape-code standard CS-R-07 supports this split: "BBS rounding is a
fabrication convention and does not modify model dimensions."
"""
from __future__ import annotations

import math

from .models import Defect, Panel, SEV_INFO


def round5(value: float) -> float:
    """Nearest 5 mm; .5 boundaries round up, deterministically."""
    return math.floor(value / 5.0 + 0.5) * 5.0


def fabrication_view(panel: Panel) -> tuple[dict, list[Defect]]:
    defects: list[Defect] = []
    view: dict = {"panel_uid": panel.uid}

    def emit(field: str, value, entity_id=None):
        if value is None:
            view[field] = None
            return
        r = round5(float(value))
        view[field] = r
        if r != value:
            defects.append(Defect(panel.uid, entity_id, "R9", SEV_INFO,
                f"fabrication dimension deviates from source model: "
                f"{field} {value:g} -> {r:g} (R8 rounding)",
                {"field": field, "model_value": value,
                 "fabrication_value": r, "cause": "R8"}))

    emit("width", panel.width)
    emit("height", panel.height)
    emit("thickness", panel.thickness)
    view["openings"] = []
    for o in panel.openings:
        rec = {"id": o.id}
        for k in ("x", "y", "w", "h"):
            v = getattr(o, k)
            r = round5(v)
            rec[k] = r
            if r != v:
                defects.append(Defect(panel.uid, o.id, "R9", SEV_INFO,
                    f"fabrication dimension deviates from source model: "
                    f"{o.id}.{k} {v:g} -> {r:g} (R8 rounding)",
                    {"field": f"{o.id}.{k}", "model_value": v,
                     "fabrication_value": r, "cause": "R8"}))
        view["openings"].append(rec)
    return view, defects
