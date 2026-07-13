"""Rule validation R3-R7. R1/R2 defects are produced at ingest; R8/R9 at the
fabrication step; R10 with quantities. Validation never mutates a panel and
never aborts: every panel is checked for everything that is checkable."""
from __future__ import annotations

from itertools import combinations

from . import geometry as g
from .models import Defect, Panel, SEV_ERROR

MIN_EDGE_CLEARANCE_MM = 100.0  # R4: "exactly 100 mm is compliant" -> >=


def _opening_rect(o) -> g.Rect:
    return (o.x, o.y, o.w, o.h)


def opening_in_bounds(o, panel: Panel) -> bool:
    return (o.x >= 0 and o.y >= 0
            and o.x + o.w <= panel.width and o.y + o.h <= panel.height)


def check_openings_bounds(panel: Panel) -> list[Defect]:
    """R3a: openings fully inside the panel outline."""
    defects = []
    if panel.width is None or panel.height is None:
        return defects  # cannot evaluate; R5 reports the missing field
    for o in panel.openings:
        if not g.rect_valid(_opening_rect(o)):
            defects.append(Defect(panel.uid, o.id, "R3", SEV_ERROR,
                "opening has non-positive size", {"w": o.w, "h": o.h}))
            continue
        if not opening_in_bounds(o, panel):
            defects.append(Defect(panel.uid, o.id, "R3", SEV_ERROR,
                "opening extends outside the panel outline",
                {"opening": {"x": o.x, "y": o.y, "w": o.w, "h": o.h},
                 "panel": {"width": panel.width, "height": panel.height}}))
    return defects


def check_openings_overlap(panel: Panel) -> list[Defect]:
    """R3b: openings must not overlap each other (touching edges allowed)."""
    defects = []
    for a, b in combinations(panel.openings, 2):
        area = g.intersection_area(_opening_rect(a), _opening_rect(b))
        if area > 0:
            defects.append(Defect(panel.uid, f"{a.id}+{b.id}", "R3", SEV_ERROR,
                f"openings {a.id} and {b.id} overlap",
                {"overlap_area_mm2": area}))
    return defects


def check_clearance(panel: Panel,
                    min_clearance_mm: float = MIN_EDGE_CLEARANCE_MM
                    ) -> list[Defect]:
    """R4: no opening edge closer than `min_clearance_mm` to a panel edge.
    An out-of-bounds opening is NOT evaluable for clearance — it already has
    an R3 defect and its clearance is reported as not evaluable rather than
    producing a misleading negative number."""
    defects = []
    if panel.width is None or panel.height is None:
        return defects
    for o in panel.openings:
        if not g.rect_valid(_opening_rect(o)):
            continue
        if not opening_in_bounds(o, panel):
            defects.append(Defect(panel.uid, o.id, "R4", SEV_ERROR,
                "clearance not evaluable: opening geometry is invalid "
                "(outside panel outline, see R3)", {"evaluable": False}))
            continue
        clear = g.edge_clearances(_opening_rect(o), panel.width, panel.height)
        bad = {side: dist for side, dist in clear.items()
               if dist < min_clearance_mm}
        if bad:
            defects.append(Defect(panel.uid, o.id, "R4", SEV_ERROR,
                f"opening closer than {min_clearance_mm:g} mm to panel edge "
                f"({', '.join(f'{s}={d:g}mm' for s, d in bad.items())})",
                {"clearances_mm": clear, "min_required_mm": min_clearance_mm,
                 "evaluable": True}))
    return defects


def check_missing_fields(panel: Panel) -> list[Defect]:
    """R5: a panel missing width/height/thickness/concrete_grade cannot
    produce quantities. We never guess."""
    missing = panel.missing_required()
    if not missing:
        return []
    return [Defect(panel.uid, None, "R5", SEV_ERROR,
        f"required field(s) missing: {', '.join(missing)}. Quantities are "
        "not computed for this panel; values are never guessed.",
        {"missing": missing})]


def check_embeds(panel: Panel) -> list[Defect]:
    """R6: embeds must not lie inside an opening (boundary counts as inside)."""
    defects = []
    for e in panel.embeds:
        for o in panel.openings:
            if g.point_in_rect(e.x, e.y, _opening_rect(o)):
                defects.append(Defect(panel.uid, e.id, "R6", SEV_ERROR,
                    f"embed {e.id} ({e.type}) lies inside opening {o.id}",
                    {"embed": {"x": e.x, "y": e.y}, "opening_id": o.id}))
    return defects


def check_grade(panel: Panel, allowed: list[str]) -> list[Defect]:
    """R7: grade must be in the project's allowed list. No auto-mapping of
    legacy notations (e.g. B45): flag and escalate (Materials Note MN-11)."""
    if panel.concrete_grade is None:
        return []  # covered by R5
    if panel.concrete_grade in allowed:
        return []
    return [Defect(panel.uid, None, "R7", SEV_ERROR,
        f"concrete grade '{panel.concrete_grade}' is not an allowed project "
        f"grade {allowed}. No automatic mapping exists; must be confirmed "
        "by the engineering lead.",
        {"grade": panel.concrete_grade, "allowed": allowed})]


def validate_panel(panel: Panel, allowed_grades: list[str],
                   min_clearance_mm: float = MIN_EDGE_CLEARANCE_MM
                   ) -> list[Defect]:
    defects = []
    defects += check_missing_fields(panel)
    defects += check_openings_bounds(panel)
    defects += check_openings_overlap(panel)
    defects += check_clearance(panel, min_clearance_mm)
    defects += check_embeds(panel)
    defects += check_grade(panel, allowed_grades)
    return defects


def validate_all(panels: list[Panel], allowed_grades: list[str],
                 min_clearance_mm: float = MIN_EDGE_CLEARANCE_MM
                 ) -> list[Defect]:
    out: list[Defect] = []
    for p in panels:
        out += validate_panel(p, allowed_grades, min_clearance_mm)
    return out
