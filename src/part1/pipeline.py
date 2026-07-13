"""ingest -> validate -> normalize -> compute -> report.

Entry point:  python -m src.part1.pipeline  (or via run_all.py)
Writes outputs/validation_report.json, normalized_panels.json, quantities.json.
One bad panel never aborts the run: every step collects defects and moves on.
"""
from __future__ import annotations

import json
import os

from . import fabrication, quantities, validate
from .ingest import ingest, load_raw
from .models import Defect, Panel, SEV_ERROR, SEV_WARNING


def assign_status(panels: list[Panel], defects: list[Defect]) -> None:
    """rejected: cannot produce quantities (R5).
    degraded: carries error-severity defects or recorded repairs.
    ok: clean."""
    by_panel: dict[str, list[Defect]] = {}
    for d in defects:
        by_panel.setdefault(d.panel_id, []).append(d)
    for p in panels:
        own = by_panel.get(p.uid, [])
        if p.missing_required():
            p.status = "rejected"
        elif any(d.severity in (SEV_ERROR, SEV_WARNING) for d in own) \
                or p.provenance:
            p.status = "degraded"
        else:
            p.status = "ok"


def run(dataset_path: str, out_dir: str,
        net_area_convention: str = "union") -> dict:
    raw = load_raw(dataset_path)
    project, panels, defects = ingest(raw)

    allowed = project.get("allowed_concrete_grades", [])
    density = float(project.get("concrete_density_kg_m3", 2500))

    defects += validate.validate_all(panels, allowed)
    assign_status(panels, defects)

    qty_records, qty_defects = quantities.compute_all(
        panels, density, net_area_convention)
    defects += qty_defects

    fab_views = []
    for p in panels:
        view, fab_defects = fabrication.fabrication_view(p)
        fab_views.append(view)
        defects += fab_defects

    # statuses may change once quantity/transport defects exist
    assign_status(panels, defects)
    for rec in qty_records:
        rec["status"] = next(p.status for p in panels
                             if p.uid == rec["panel_uid"])

    os.makedirs(out_dir, exist_ok=True)
    validation_report = {
        "project": project.get("code"),
        "defect_count": len(defects),
        "defects": [d.to_dict() for d in defects],
    }
    normalized = {
        "project": project,
        "net_area_convention": net_area_convention,
        "panels": [p.to_dict() for p in panels],
        "fabrication_view": fab_views,
        "note": "Model dimensions are unmodified source values (R9). "
                "R8 rounding lives only in fabrication_view; deviations "
                "are recorded as R9 info defects in the validation report.",
    }
    quantities_out = {
        "project": project.get("code"),
        "density_kg_m3": density,
        "net_area_convention": net_area_convention,
        "panels": qty_records,
        "skipped_panels": [
            {"panel_uid": p.uid, "reason": f"R5: missing "
             f"{', '.join(p.missing_required())}"}
            for p in panels if p.missing_required()],
    }

    for fname, payload in (("validation_report.json", validation_report),
                           ("normalized_panels.json", normalized),
                           ("quantities.json", quantities_out)):
        with open(os.path.join(out_dir, fname), "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)

    return {"project": project, "panels": panels, "defects": defects,
            "quantities": qty_records}


def main() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.normpath(os.path.join(here, "..", ".."))
    result = run(os.path.join(root, "data", "bt_eval_dataset_panels.json"),
                 os.path.join(root, "outputs"))
    print(f"panels: {len(result['panels'])}, "
          f"defects: {len(result['defects'])}, "
          f"quantities computed: {len(result['quantities'])}")
    by_rule: dict[str, int] = {}
    for d in result["defects"]:
        by_rule[d.rule] = by_rule.get(d.rule, 0) + 1
    print("defects by rule:", dict(sorted(by_rule.items())))


if __name__ == "__main__":
    main()
