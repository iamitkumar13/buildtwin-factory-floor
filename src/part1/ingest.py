"""Ingest: load the raw export, coerce types, detect unit problems and
duplicate ids. Everything that changes a value is recorded (R1, R2, R9).

Unit plausibility (documented in DECISIONS.md): the project declares mm.
A precast wall panel with every dimension below 100 "mm" is physically
implausible (a 3.6 mm wide wall); QC feedback FB-15 confirms one upstream
tool exports metres. If ALL of a panel's core dimensions are < 100 we treat
the panel as metre-exported and convert the whole panel (dims, openings,
embeds) by x1000, recording each conversion. We never convert single fields
in isolation — a mixed-unit panel would be a defect, not a repair.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from .models import (Defect, Embed, Opening, Panel, Provenance, SEV_ERROR,
                     SEV_WARNING)

METRIC_IMPLAUSIBLE_BELOW_MM = 100.0  # no real panel dimension is under 100 mm


def _coerce_number(value: Any) -> tuple[Optional[float], bool]:
    """Return (number, was_coerced). Strings like "2600" are coerced;
    anything non-numeric returns (None, False)."""
    if isinstance(value, bool):
        return None, False
    if isinstance(value, (int, float)):
        return float(value), False
    if isinstance(value, str):
        try:
            return float(value.strip()), True
        except ValueError:
            return None, False
    return None, False


def load_raw(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def ingest(raw: dict) -> tuple[dict, list[Panel], list[Defect]]:
    """Returns (project_header, panels, defects)."""
    project = raw.get("project", {})
    defects: list[Defect] = []
    panels: list[Panel] = []
    seen_ids: dict[str, int] = {}

    for raw_panel in raw.get("panels", []):
        source_id = str(raw_panel.get("id", "<missing-id>"))
        # R2 duplicate ids: keep BOTH panels (QC FB-09: "never silently keep
        # one"), disambiguate the internal key, report an error on both.
        seen_ids[source_id] = seen_ids.get(source_id, 0) + 1
        occurrence = seen_ids[source_id]
        uid = source_id if occurrence == 1 else f"{source_id}__dup{occurrence}"

        panel = Panel(uid=uid, source_id=source_id,
                      name=raw_panel.get("name", ""))
        if occurrence > 1:
            panel.provenance.append(Provenance(
                field="uid", before=source_id, after=uid,
                reason="R2: duplicate source id disambiguated; source id preserved"))

        # --- scalar fields, with type coercion (R1) ---
        for fname in ("width", "height", "thickness"):
            if fname not in raw_panel:
                continue  # genuinely missing -> handled by R5 in validate
            value, coerced = _coerce_number(raw_panel[fname])
            if value is None:
                defects.append(Defect(uid, None, "R1", SEV_ERROR,
                    f"{fname} is non-numeric and could not be coerced",
                    {"raw_value": raw_panel[fname]}))
                continue
            if coerced:
                panel.provenance.append(Provenance(
                    field=fname, before=raw_panel[fname], after=value,
                    reason="R1: string-typed number coerced to numeric"))
                defects.append(Defect(uid, None, "R1", SEV_WARNING,
                    f"{fname} was exported as a string and was coerced",
                    {"raw_value": raw_panel[fname], "coerced_value": value}))
            setattr(panel, fname, value)

        grade = raw_panel.get("concrete_grade")
        panel.concrete_grade = str(grade) if grade is not None else None

        # --- openings and embeds ---
        for raw_o in raw_panel.get("openings", []):
            vals = {}
            for k in ("x", "y", "w", "h"):
                v, coerced = _coerce_number(raw_o.get(k))
                if v is None:
                    defects.append(Defect(uid, raw_o.get("id"), "R1", SEV_ERROR,
                        f"opening field {k} missing or non-numeric",
                        {"raw": raw_o}))
                if coerced:
                    defects.append(Defect(uid, raw_o.get("id"), "R1", SEV_WARNING,
                        f"opening field {k} coerced from string",
                        {"raw_value": raw_o.get(k)}))
                    panel.provenance.append(Provenance(
                        field=f"{raw_o.get('id')}.{k}", before=raw_o.get(k),
                        after=v, reason="R1: string-typed number coerced"))
                vals[k] = v
            if all(vals[k] is not None for k in ("x", "y", "w", "h")):
                panel.openings.append(Opening(id=str(raw_o.get("id")),
                                              type=str(raw_o.get("type", "")),
                                              **vals))

        for raw_e in raw_panel.get("embeds", []):
            ex, _ = _coerce_number(raw_e.get("x"))
            ey, _ = _coerce_number(raw_e.get("y"))
            if ex is None or ey is None:
                defects.append(Defect(uid, raw_e.get("id"), "R1", SEV_ERROR,
                    "embed coordinates missing or non-numeric", {"raw": raw_e}))
                continue
            panel.embeds.append(Embed(id=str(raw_e.get("id")),
                                      type=str(raw_e.get("type", "")),
                                      x=ex, y=ey))

        # --- unit plausibility (R1 / FB-15): metre-exported panel ---
        core = [d for d in (panel.width, panel.height, panel.thickness)
                if d is not None]
        if core and all(d < METRIC_IMPLAUSIBLE_BELOW_MM for d in core):
            factor = 1000.0
            for fname in ("width", "height", "thickness"):
                v = getattr(panel, fname)
                if v is not None:
                    setattr(panel, fname, v * factor)
                    panel.provenance.append(Provenance(
                        field=fname, before=v, after=v * factor,
                        reason="R1: panel dimensions implausible for mm; "
                               "converted from metres (FB-15 pattern)"))
            for o in panel.openings:
                for k in ("x", "y", "w", "h"):
                    v = getattr(o, k)
                    setattr(o, k, v * factor)
                    panel.provenance.append(Provenance(
                        field=f"{o.id}.{k}", before=v, after=v * factor,
                        reason="R1: converted with parent panel (metres->mm)"))
            for e in panel.embeds:
                for k in ("x", "y"):
                    v = getattr(e, k)
                    setattr(e, k, v * factor)
                    panel.provenance.append(Provenance(
                        field=f"{e.id}.{k}", before=v, after=v * factor,
                        reason="R1: converted with parent panel (metres->mm)"))
            defects.append(Defect(uid, None, "R1", SEV_WARNING,
                "panel dimensions were implausible for mm; interpreted as "
                "metres and converted (x1000). Conversion recorded, not silent.",
                {"converted_fields": ["width", "height", "thickness",
                                      "openings.*", "embeds.*"]}))

        panels.append(panel)

    # R2 defects are emitted once per duplicated id, naming every occurrence.
    for sid, count in seen_ids.items():
        if count > 1:
            uids = [p.uid for p in panels if p.source_id == sid]
            names = [p.name for p in panels if p.source_id == sid]
            for u in uids:
                defects.append(Defect(u, None, "R2", SEV_ERROR,
                    f"panel id {sid} appears {count} times in the export "
                    f"(names: {names}). All occurrences kept and "
                    f"disambiguated; resolution requires the source models.",
                    {"source_id": sid, "occurrences": uids,
                     "note": "embed ids of the duplicate suggest it may have "
                             "been intended as a different panel id, but "
                             "renaming would be a guess (R5 spirit): escalate."}))

    return project, panels, defects
