# DECISIONS

## 1. What is wrong with the inputs (found before being told)

### Panel dataset (`bt_eval_dataset_panels.json`)

| # | Where | Issue | Decision |
|---|---|---|---|
| 1 | WP-104 | All dimensions ~1000x too small (3.6 "mm" wide wall) — metre export, matching QC feedback FB-15 | Converted x1000 **as a whole panel** with per-field provenance and a reported R1 warning. Never converted single fields in isolation: a mixed-unit panel would be a defect, not a repair. Detection rule: every core dimension < 100 mm. |
| 2 | 2nd WP-102 (name W-B-02) | Duplicate panel id from merged sources (QC FB-09) | Both kept and processed; internal uid `WP-102__dup2`; R2 error on **both** occurrences ("never silently keep one"). Its embed ids (WP-105-*) hint it was meant to be WP-105, but renaming would be a guess — flagged for escalation instead. |
| 3 | WP-106 | `thickness` missing | R5: validated geometrically, but **no quantities** — values are never guessed. Status `rejected`. |
| 4 | WP-107 | `height` exported as string "2600" | Coerced with provenance + R1 warning. |
| 5 | WP-107-O1 | Opening at y = −50, outside the panel | R3 error. Clearance reported **not evaluable** (a negative "clearance" number would be misleading). Area contribution clipped to the panel for quantities; panel degraded. |
| 6 | WP-102-O1 | Opening extends 200 mm past the right panel edge (x+w = 3200 > 3000) | Same treatment as #5. |
| 7 | WP-103 | Openings O1/O2 overlap (300x700 mm) | R3 error. Also the reason net-area convention matters — see §3. |
| 8 | WP-103-E1 | Electrical box embed inside both openings (QC FB-12 pattern) | R6 error (one defect per containing opening). Boundary counts as inside — an embed cast on an opening edge is still a physical clash. |
| 9 | WP-108-O2 | Vent only 60 mm from the top edge | R4 violation. |
| 10 | WP-108-O1 | Window at exactly 100 mm from the left edge | **Compliant** — the brief says exactly 100 mm passes; implemented as `>=` and pinned by a boundary test. |
| 11 | WP-109 | 12.5 m "perimeter mega-panel": net weight 24,193.75 kg > 12,000; width > 9,000 mm (Rev B S3a study clause); width > 3,000 mm route limit (TM-26-02); door sill at exactly 150 mm (the CA-07 perimeter boundary case) | R10 not transportable (weight). Transport-study and route-width constraints surfaced by the agent tool layer with citations. Door: compliant at exactly 150 under CA-07. |
| 12 | WP-110 | Grade "B45" (legacy SIA notation) | R7 error, **no auto-mapping** (MN-11 forbids it): flag + escalate to engineering lead. Quantities still computed (density is project-wide, grade-independent), status degraded. |
| 13 | WP-110 | Off-grid dimensions (3201, 997, 901, 1207, 993) | Exercises the R8/R9 conflict — see §2. |

Run `python -m src.part1.pipeline` — 21 defects, all panels processed, none aborts the run.

### Knowledge base

- Rev A is superseded by Rev B (cover 25 → 30 mm; new S3a study clause).
- CA-07 overrides clearance to 150 mm **only** for perimeter panels.
- LDN-2019-3 is archived (75 mm / 20 mm / 10 t values must never govern).
- `10_travel_policy` is the keyword-rich decoy ("clearance", "perimeter",
  "weight", "height" in an admin sense). Tagged category "unrelated admin";
  the verifier rejects it as a technical source. Covered by custom
  adversarial case C1.
- The glossary itself says the union-vs-sum net-area convention is **not
  standardized** — which is why it is a recordable project decision
  (multi-turn session) and a per-record `net_area_convention` field.

## 2. Where two rules interact badly (the honesty clause)

**R8 vs R9** — R8: round every fabrication dimension to the nearest 5 mm.
R9: every output dimension must exactly match the source model, deviations
recorded. Rounding 3201 → 3200 *is* a deviation, so a naive reading makes
every off-grid panel self-contradictory.

Decision: model space and fabrication space are separate outputs.
`normalized_panels.json` keeps source dimensions exact (R9 holds).
A `fabrication_view` carries the R8-rounded values, and **every** rounding
is recorded as an R9 `info` traceability record in the validation report
(5 on WP-110). CS-R-07 supports the split: "BBS rounding is a fabrication
convention and does not modify model dimensions." Rounding mode: nearest 5,
ties up, deterministic (`round5`).

**R3/R4** — an out-of-bounds opening has no meaningful edge clearance.
Decision: R3 fires; R4 reports "not evaluable" instead of a fake number.
The agent (public Q3) reports those panels as not evaluable, not guessed.

**R5 vs "process all panels"** — rejected-for-quantities panels are still
geometrically validated; they are only excluded from `quantities.json`,
with an explicit `skipped_panels` entry.

## 3. Definitions I had to choose (and defend)

- **Net area** = gross − **union** of opening areas, clipped to the panel
  outline (default). Physically, overlapping voids remove concrete once,
  and void outside the panel removes nothing. "Sum" is implemented too;
  every quantities record and the tool API carry the convention used, per
  the glossary's instruction to record it. The multi-turn session decision
  selects the convention at runtime.
- **Embed "inside" an opening** includes the boundary.
- **Opening overlap** excludes mere edge-touching (intersection area > 0).
- **Transport verdict (R10)** is strictly weight+height. The Rev B S3a
  study flag and the TM-26-02 width limit are *additional* findings
  surfaced with their sources — folding them silently into the R10 verdict
  would change a specified rule.
- **Duplicate handling**: keep + disambiguate + error, never drop, never
  rename by inference.

## 4. Part 2 architecture decisions

- **Graph**: hand-rolled explicit state machine (`graph.py`), nodes
  `plan → retrieve → act → draft → verify → answer`, edge map in `EDGES`,
  `verify → retrieve` is the bounded correction loop (max 2 retries).
  LangGraph would add a dependency without adding behavior at this size.
- **Retrieval is recall-oriented; governance lives in verification.**
  Superseded/archived docs are retrievable on attempt 1 by design. The
  verifier rejects governing citations of superseded/archived/admin docs
  and out-of-scope amendment citations, then retrieval re-runs with
  governance filters. This is what makes the loop fire on real questions
  (committed traces Q1, Q6, T2) rather than in a contrived demo.
- **Chunking**: clause-level (S1., EB4., CA-07.1, bullets), each chunk
  tagged with its document's status + precedence category. Atomic facts
  keep the 1,500-token budget comfortable (observed max ≈ 400).
- **Budget**: `tokens.py` raises `ContextBudgetExceeded`; every trace event
  records the retrieved-token count. The memory summary counts against the
  budget too (it is retrieved state).
- **Memory**: a decision store (key/value + provenance + turn), persisted
  to disk, injected as a compact summary — never the raw history. Turn-3 of
  the public session passes with turn-1's text absent from every prompt
  (asserted in the eval harness and a test).
- **Tools**: the LLM never does arithmetic. Numeric claims name the tool +
  args that produced them; the verifier re-runs the tool and compares
  (scoped derivations included, e.g. per-opening violation lists).
- **Refusal**: planner finds no known intent family AND ≥2 informative
  query terms absent from the corpus → explicit "not covered" answer with
  zero citations (verifier enforces citation-free refusals).

## 5. Offline LLM and embeddings (trade-off, stated plainly)

The graded run uses a **deterministic mock LLM** (allowed by the brief;
documented in README). It consumes the same sectioned prompts and returns
the same JSON schema a real model would; extraction is generic per question
*family*, so held-out variants take the same code paths. The risk I accept:
the mock's language understanding is regex-shallow, so paraphrases outside
the family patterns will land in the refusal path rather than a wrong
answer — the conservative failure mode.

The embedding component is a hand-rolled TF-IDF word + character-trigram
vector space with cosine similarity, cached to disk. It is not a neural
semantic model; on this 14-document clause-chunked corpus it achieves
recall@k = 1.00 / MRR 0.80 on the labeled cases, and hybrid BM25 carries
exact terminology. `scripts/build_embeddings.py` can build a MiniLM cache
where downloads are permitted; the interface is unchanged.

## 6. What I did NOT do / weakest points

- No real-LLM cached transcript committed (mock only). Next step: record
  one `BT_LLM=anthropic` run and commit the response cache alongside.
- The mock planner's intent table is the main generalization bottleneck
  (e.g. a clearance question phrased without any family keyword falls to
  refusal). A real LLM in the plan/draft nodes removes this class of
  limitation with zero graph changes.
- Retrieval-metric labels are minimal governing sources chosen by me;
  a second annotator would strengthen them.
- Edge-bar reasoning covers EB1/40d (bar length). EB2–EB6 (spacing,
  shared groups under 300 mm — WP-108's 280 mm gap would trigger EB4 —
  corner bars, INFEASIBLE escalation) are validated nowhere; I'd build
  a `bar_layout` tool next.
- The union-area sweep is O(n²) per panel — fine for ≤3 openings, wrong
  tool for a facade model.
- No CLI/REPL for the agent beyond a one-liner; no schema validation of
  the input JSON (malformed-but-parseable exports are handled, malformed
  JSON is not).

## 7. With one more day

1. Commit a cached real-LLM run (Anthropic) and diff its behavior against
   the mock on the public set.
2. `bar_layout` tool implementing EB2–EB6 including the EB4/EB2
   INFEASIBLE escalation, plus a BBS emitter using CS-R-07 shape codes
   (cut lengths rounded UP to 5 mm — note it differs from R8's
   nearest-5).
3. MiniLM embedding cache committed + retrieval A/B against the lexical
   hybrid in EVAL_REPORT.
4. Property-based tests (hypothesis) for geometry: clearance/overlap/union
   under random rectangles.
5. A `--strict` pipeline mode where any `error` defect fails CI, for the
   production ingestion path.
