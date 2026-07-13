"""Quantities (gross/net area, volume, weight) and the R10 transport check.

Net-area conventions (glossary 09: the project has NOT standardized union vs
simple-sum where openings overlap — the convention used must be recorded):
- "union"  (pipeline default): deduct the union of opening areas. Physically
  correct — overlapping void concrete is only absent once.
- "sum": deduct the simple sum of opening areas (double-deducts overlaps).
Both are exposed; every quantities record carries the convention it used.

Out-of-bounds openings are clipped to the panel outline for area purposes:
only the void that physically lies in the panel removes concrete. This is a
documented convention, not a silent repair — the R3 defect still stands and
the panel is degraded.
"""
from __future__ import annotations

from typing import Optional

from . import geometry as g
from .models import Defect, Panel, SEV_ERROR

TRANSPORT_MAX_WEIGHT_KG = 12000.0
TRANSPORT_MAX_HEIGHT_MM = 3600.0
# Rev B S3a: panels wider than 9,000 mm additionally need a transport study.
TRANSPORT_STUDY_WIDTH_MM = 9000.0

NET_AREA_CONVENTIONS = ("union", "sum")


def opening_rects_clipped(panel: Panel) -> list[g.Rect]:
    rects = []
    for o in panel.openings:
        r = (o.x, o.y, o.w, o.h)
        if not g.rect_valid(r):
            continue
        clipped = g.clip_to_panel(r, panel.width, panel.height)
        if clipped is not None:
            rects.append(clipped)
    return rects


def net_area_m2(panel: Panel, convention: str = "union") -> float:
    if convention not in NET_AREA_CONVENTIONS:
        raise ValueError(f"unknown net-area convention: {convention}")
    gross_mm2 = panel.width * panel.height
    rects = opening_rects_clipped(panel)
    if convention == "union":
        deduct = g.union_area(rects)
    else:
        deduct = sum(w * h for _, _, w, h in rects)
    return (gross_mm2 - deduct) / 1e6


def compute_panel_quantities(panel: Panel, density_kg_m3: float,
                             convention: str = "union") -> Optional[dict]:
    """Returns the quantities record, or None if the panel cannot produce
    quantities (R5). Never guesses missing values."""
    if panel.missing_required():
        return None
    gross_m2 = (panel.width * panel.height) / 1e6
    net_m2 = net_area_m2(panel, convention)
    volume_m3 = net_m2 * (panel.thickness / 1000.0)
    weight_kg = volume_m3 * density_kg_m3

    transport_ok = (weight_kg <= TRANSPORT_MAX_WEIGHT_KG
                    and panel.height <= TRANSPORT_MAX_HEIGHT_MM)
    reasons = []
    if weight_kg > TRANSPORT_MAX_WEIGHT_KG:
        reasons.append(f"weight {weight_kg:.1f} kg > "
                       f"{TRANSPORT_MAX_WEIGHT_KG:g} kg limit")
    if panel.height > TRANSPORT_MAX_HEIGHT_MM:
        reasons.append(f"height {panel.height:g} mm > "
                       f"{TRANSPORT_MAX_HEIGHT_MM:g} mm limit")

    return {
        "panel_uid": panel.uid,
        "source_id": panel.source_id,
        "name": panel.name,
        "status": panel.status,
        "gross_area_m2": round(gross_m2, 6),
        "net_area_m2": round(net_m2, 6),
        "net_area_convention": convention,
        "volume_m3": round(volume_m3, 6),
        "weight_kg": round(weight_kg, 2),
        "transport": {
            "transportable": transport_ok,
            "reasons": reasons,
            "weight_kg": round(weight_kg, 2),
            "height_mm": panel.height,
            "width_mm": panel.width,
            # Not part of the R10 verdict, but a project-spec flag the
            # agent layer needs (Rev B S3a). Emitted so downstream
            # consumers cannot miss it.
            "requires_transport_study_gt_9000mm_width":
                panel.width > TRANSPORT_STUDY_WIDTH_MM,
        },
    }


def compute_all(panels: list[Panel], density_kg_m3: float,
                convention: str = "union"
                ) -> tuple[list[dict], list[Defect]]:
    """Quantities for every computable panel + R10 defects for the rest."""
    records, defects = [], []
    for p in panels:
        rec = compute_panel_quantities(p, density_kg_m3, convention)
        if rec is None:
            defects.append(Defect(p.uid, None, "R5", SEV_ERROR,
                "quantities skipped: required fields missing "
                f"({', '.join(p.missing_required())})",
                {"missing": p.missing_required()}))
            continue
        if not rec["transport"]["transportable"]:
            defects.append(Defect(p.uid, None, "R10", SEV_ERROR,
                "panel is not transportable: "
                + "; ".join(rec["transport"]["reasons"]),
                rec["transport"]))
        records.append(rec)
    return records, defects
