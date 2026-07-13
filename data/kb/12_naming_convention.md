# Modeling Note — Panel Naming Convention
Revision: 1.1 · Status: ACTIVE

Pattern: "Wall Panel W-<series>-<nn> (<qualifier>)".
- Series A: internal core walls, Level 0.
- Series B: internal partition walls.
- Series C: external walls; perimeter panels carry the qualifier
  "perimeter" in the name and fall under customer amendment CA-07.
- Series D: shaft walls.
IDs (WP-xxx) are assigned by the ingestion pipeline and must be unique per
project; names come from the source model and may repeat across sources.
