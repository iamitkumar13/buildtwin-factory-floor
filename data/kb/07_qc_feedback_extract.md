# QC Feedback Tracker — Extract, W-A Series Review
Updated: 2026-06-20 · Status: INFORMATIONAL

FB-09: Duplicate panel IDs found in merged exports (two sources kept their
own numbering). Ingestion must detect and report; never silently keep one.
FB-12: Electrical boxes found INSIDE openings on W-A series panels. Root
cause upstream (model authoring). Validator must flag embeds inside openings.
FB-15: One upstream tool exports metres instead of millimetres after a
version update. Plausibility checks required at ingestion.
