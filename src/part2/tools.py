"""Part 1 pipeline exposed as agent tools. The LLM never does geometry
arithmetic — it orchestrates these tools, and the verification node re-runs
them to check the draft's numeric claims.

Every tool returns plain JSON-serializable data and is registered in TOOLS
so the graph can call tools by name from the planner's output.
"""
from __future__ import annotations

from ..part1 import quantities as q1
from ..part1 import validate as v1
from ..part1.geometry import edge_clearances, rect_valid
from ..part1.ingest import ingest, load_raw
from ..part1.pipeline import assign_status
from ..part1.validate import validate_all


class ToolBox:
    def __init__(self, dataset_path: str):
        raw = load_raw(dataset_path)
        self.project, self.panels, self.defects = ingest(raw)
        self.allowed_grades = self.project.get("allowed_concrete_grades", [])
        self.density = float(self.project.get("concrete_density_kg_m3", 2500))
        self.defects += validate_all(self.panels, self.allowed_grades)
        assign_status(self.panels, self.defects)

    # ---------- lookup helpers ----------
    def _panel(self, panel_id: str):
        for p in self.panels:
            if p.uid == panel_id or p.source_id == panel_id:
                return p
        return None

    # ---------- tools ----------
    def validate_panels(self, rule: str | None = None) -> dict:
        """All defects from the Part 1 validator, optionally filtered by rule."""
        defects = [d.to_dict() for d in self.defects
                   if rule is None or d.rule == rule]
        return {"defect_count": len(defects), "defects": defects}

    def panel_info(self, panel_id: str) -> dict:
        p = self._panel(panel_id)
        if p is None:
            return {"error": f"unknown panel id {panel_id}"}
        return {"uid": p.uid, "source_id": p.source_id, "name": p.name,
                "width_mm": p.width, "height_mm": p.height,
                "thickness_mm": p.thickness,
                "concrete_grade": p.concrete_grade,
                "is_perimeter": p.is_perimeter(), "status": p.status,
                "openings": [{"id": o.id, "type": o.type, "x": o.x,
                              "y": o.y, "w": o.w, "h": o.h}
                             for o in p.openings],
                "embeds": [{"id": e.id, "type": e.type, "x": e.x, "y": e.y}
                           for e in p.embeds]}

    def quantities(self, convention: str = "union",
                   panel_id: str | None = None) -> dict:
        records, _ = q1.compute_all(self.panels, self.density, convention)
        if panel_id is not None:
            records = [r for r in records
                       if r["panel_uid"] == panel_id
                       or r["source_id"] == panel_id]
            if not records:
                p = self._panel(panel_id)
                if p is not None and p.missing_required():
                    return {"error": f"panel {panel_id} cannot produce "
                            f"quantities: missing "
                            f"{', '.join(p.missing_required())} (R5)"}
                return {"error": f"unknown panel id {panel_id}"}
        return {"net_area_convention": convention, "panels": records}

    def clearance_check(self, min_clearance_mm: float = 100.0,
                        perimeter_min_clearance_mm: float | None = None,
                        panel_id: str | None = None) -> dict:
        """Per-opening clearance report with a configurable minimum and an
        optional stricter minimum for perimeter panels (CA-07 scope).
        Invalid-geometry openings come back as not evaluable, never as a
        guessed number."""
        results = []
        for p in self.panels:
            if panel_id is not None and \
                    panel_id not in (p.uid, p.source_id):
                continue
            if p.width is None or p.height is None:
                results.append({"panel": p.uid, "evaluable": False,
                                "reason": "panel dimensions missing (R5)"})
                continue
            required = min_clearance_mm
            if perimeter_min_clearance_mm is not None and p.is_perimeter():
                required = perimeter_min_clearance_mm
            for o in p.openings:
                rec = {"panel": p.uid, "panel_name": p.name,
                       "opening": o.id,
                       "is_perimeter_panel": p.is_perimeter(),
                       "required_min_mm": required}
                if not rect_valid((o.x, o.y, o.w, o.h)) or \
                        not v1.opening_in_bounds(o, p):
                    rec.update(evaluable=False, compliant=None,
                               reason="opening geometry invalid "
                                      "(outside panel outline, R3)")
                else:
                    clear = edge_clearances((o.x, o.y, o.w, o.h),
                                            p.width, p.height)
                    worst = min(clear.values())
                    rec.update(evaluable=True,
                               clearances_mm=clear,
                               min_actual_mm=worst,
                               compliant=worst >= required)
                results.append(rec)
        return {"min_clearance_mm": min_clearance_mm,
                "perimeter_min_clearance_mm": perimeter_min_clearance_mm,
                "openings": results}

    def transport_check(self, panel_id: str,
                        max_weight_kg: float = 12000.0,
                        max_height_mm: float = 3600.0,
                        max_width_mm: float | None = None,
                        study_width_mm: float | None = 9000.0) -> dict:
        """R10 verdict plus the optional route-width and transport-study
        constraints the knowledge base adds (TM-26-02, Rev B S3a)."""
        p = self._panel(panel_id)
        if p is None:
            return {"error": f"unknown panel id {panel_id}"}
        if p.missing_required():
            return {"error": f"panel {panel_id} cannot be checked: missing "
                    f"{', '.join(p.missing_required())} (R5)"}
        rec = q1.compute_panel_quantities(p, self.density)
        checks = [{"constraint": f"weight <= {max_weight_kg:g} kg",
                   "value": rec["weight_kg"],
                   "ok": rec["weight_kg"] <= max_weight_kg},
                  {"constraint": f"height <= {max_height_mm:g} mm",
                   "value": p.height, "ok": p.height <= max_height_mm}]
        if max_width_mm is not None:
            checks.append({"constraint": f"width <= {max_width_mm:g} mm",
                           "value": p.width, "ok": p.width <= max_width_mm})
        study = None
        if study_width_mm is not None:
            study = p.width > study_width_mm
            checks.append({"constraint": f"width > {study_width_mm:g} mm "
                           "requires documented transport study",
                           "value": p.width, "ok": not study})
        return {"panel": p.uid, "weight_kg": rec["weight_kg"],
                "height_mm": p.height, "width_mm": p.width,
                "checks": checks,
                "transportable": all(c["ok"] for c in checks),
                "requires_transport_study": study}

    def net_area(self, panel_id: str, convention: str = "union") -> dict:
        p = self._panel(panel_id)
        if p is None:
            return {"error": f"unknown panel id {panel_id}"}
        if p.missing_required() and (p.width is None or p.height is None):
            return {"error": f"panel {panel_id}: dimensions missing (R5)"}
        gross = p.width * p.height / 1e6
        net = q1.net_area_m2(p, convention)
        return {"panel": p.uid, "convention": convention,
                "gross_area_m2": round(gross, 6),
                "net_area_m2": round(net, 6),
                "openings_deducted": len(p.openings)}

    def edge_bar_length(self, panel_id: str, opening_id: str,
                        direction: str = "vertical",
                        bar_diameter_mm: float = 12.0,
                        anchorage_factor: float = 40.0) -> dict:
        """CS-R-04 EB1: bar runs the clear opening dimension plus anchorage
        of `anchorage_factor` x bar diameter at EACH end (glossary "40d").
        Vertical bars run the opening height; horizontal bars the width."""
        p = self._panel(panel_id)
        if p is None:
            return {"error": f"unknown panel id {panel_id}"}
        opening = next((o for o in p.openings if o.id == opening_id), None)
        if opening is None:
            return {"error": f"unknown opening {opening_id} on {panel_id}"}
        clear = opening.h if direction == "vertical" else opening.w
        anchorage = anchorage_factor * bar_diameter_mm
        length = clear + 2 * anchorage
        return {"panel": p.uid, "opening": opening_id,
                "direction": direction,
                "clear_dimension_mm": clear,
                "bar_diameter_mm": bar_diameter_mm,
                "anchorage_each_end_mm": anchorage,
                "formula": f"{clear:g} + 2 x ({anchorage_factor:g} x "
                           f"{bar_diameter_mm:g}) = {length:g} mm",
                "length_mm": length}

    def registry(self) -> dict:
        return {
            "validate_panels": self.validate_panels,
            "panel_info": self.panel_info,
            "quantities": self.quantities,
            "clearance_check": self.clearance_check,
            "transport_check": self.transport_check,
            "net_area": self.net_area,
            "edge_bar_length": self.edge_bar_length,
        }
