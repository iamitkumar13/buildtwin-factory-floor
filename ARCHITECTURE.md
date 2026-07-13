# ARCHITECTURE — files, flows, and every node explained

This document maps the whole project: what each file does, how data flows
through Part 1 and Part 2, what every graph node is responsible for, and a
fishbone view of the dataset defects. Diagrams are in Mermaid (rendered by
GitHub/GitLab/VS Code) with ASCII fallbacks.

---

## 1. Repository file map

```
buildtwin-eval/
│
├── run_all.py                  ONE COMMAND: pipeline -> tests -> agent eval
│
├── data/
│   ├── bt_eval_dataset_panels.json   raw panel export (deliberately dirty)
│   ├── kb/*.md                       14-document knowledge base
│   ├── kb/eval_questions.json        public eval cases
│   └── cache/embeddings.json         retriever vector cache (auto-built)
│
├── src/part1/                  ── VALIDATION & QUANTITIES CORE ──
│   ├── models.py               Panel / Opening / Embed / Defect / Provenance
│   ├── ingest.py               load, coerce types, metre fix, duplicate ids
│   ├── geometry.py             rect math: overlap, clip, union, clearances
│   ├── validate.py             rules R3–R7
│   ├── quantities.py           areas, volume, weight, R10 transport
│   ├── fabrication.py          R8 rounding view + R9 deviation records
│   └── pipeline.py             orchestrates; writes the 3 output files
│
├── src/part2/                  ── DOCUMENT-GROUNDED AGENT ──
│   ├── corpus.py               load KB, clause chunking, governance metadata
│   ├── retrieval.py            hybrid BM25 + TF-IDF/trigram vectors (cached)
│   ├── tools.py                Part 1 wrapped as 7 agent tools
│   ├── tokens.py               1,500-token budget: estimate, pack, RAISE
│   ├── memory.py               durable decision store (≠ chat history)
│   ├── trace.py                logs every LLM context + tool call to traces/
│   ├── llm.py                  MockLLM (offline default) / AnthropicLLM
│   ├── graph.py                the 6-node state machine + verify loop
│   ├── agent.py                Session: wires everything, one trace per Q
│   └── eval/
│       ├── run_eval.py         harness: checks, retrieval metrics, report
│       └── custom_questions.json     5 candidate-authored cases (C1–C5)
│
├── tests/                      37 tests (units, rules, boundaries, agent)
├── outputs/                    committed Part 1 results
├── traces/                     committed Part 2 run traces
├── EVAL_REPORT.md              committed eval results + retrieval metrics
├── DECISIONS.md                findings, contradictions, weaknesses
└── AI-LOG.md                   AI usage disclosure
```

---

## 2. Part 1 — pipeline flow

```mermaid
flowchart LR
    A[bt_eval_dataset_panels.json] --> B[ingest.py<br/>load_raw + ingest]
    B -->|panels + R1/R2 defects| C[validate.py<br/>validate_all R3–R7]
    C --> D[pipeline.assign_status<br/>ok / degraded / rejected]
    D --> E[quantities.py<br/>compute_all + R10]
    D --> F[fabrication.py<br/>fabrication_view R8/R9]
    E --> G[outputs/quantities.json]
    C --> H[outputs/validation_report.json]
    E --> H
    F --> H
    D --> I[outputs/normalized_panels.json]
    F --> I
```

ASCII fallback:

```
 raw JSON ──> INGEST ──> VALIDATE ──> ASSIGN STATUS ──> COMPUTE ──> REPORT
              R1,R2      R3..R7       ok/degraded/      R10 qty     3 json
              coerce,    bounds,      rejected          + R8/R9     files
              metres,    overlap,                       fab view
              dups       clearance,
                         embeds,
                         grades
```

**Key invariant:** no step ever aborts on a bad panel; every step returns
`(records, defects)` and the run continues. Repairs (coercion, metre
conversion) are always paired with a `Provenance` entry and a reported
defect — nothing is silent.

### Part 1 function reference

| File | Function | Functionality |
|---|---|---|
| models.py | `Defect` | one finding: panel, entity, rule, severity, message, details |
| models.py | `Provenance` | one recorded change: field, before, after, reason (R9 audit trail) |
| models.py | `Panel.missing_required()` | which of width/height/thickness/grade are absent (drives R5) |
| models.py | `Panel.is_perimeter()` | name contains "perimeter" → CA-07 scope |
| ingest.py | `_coerce_number()` | numeric passthrough; strings coerced (flagged); junk → None |
| ingest.py | `load_raw()` | read the export JSON |
| ingest.py | `ingest()` | build Panels; coerce fields (R1); detect metre export (all core dims < 100 → ×1000, FB-15); disambiguate duplicate ids (R2, keep BOTH) |
| geometry.py | `intersection_area()` | overlap area of two rects; touching edges = 0 |
| geometry.py | `rects_overlap()` | boolean wrapper over intersection_area |
| geometry.py | `clip_to_panel()` | part of an out-of-bounds opening physically inside the panel |
| geometry.py | `union_area()` | exact union via coordinate compression (grid cells whose center is covered) |
| geometry.py | `point_in_rect()` | embed-in-opening test; boundary counts as inside |
| geometry.py | `edge_clearances()` | distances of an opening to all four panel edges |
| validate.py | `check_openings_bounds()` | R3a: opening fully inside outline |
| validate.py | `check_openings_overlap()` | R3b: pairwise opening overlap |
| validate.py | `check_clearance()` | R4: min edge distance ≥ 100 (exactly 100 passes); invalid geometry → "not evaluable", never a fake number |
| validate.py | `check_missing_fields()` | R5: missing required field → no quantities, never guess |
| validate.py | `check_embeds()` | R6: embed inside any opening |
| validate.py | `check_grade()` | R7: grade ∈ allowed list; B45 → flag + escalate, no auto-map |
| validate.py | `validate_panel()/validate_all()` | run all checks for one/all panels |
| quantities.py | `opening_rects_clipped()` | valid opening rects clipped to the outline |
| quantities.py | `net_area_m2()` | gross − openings; convention "union" (default) or "sum" |
| quantities.py | `compute_panel_quantities()` | gross/net area, volume, weight, R10 transport verdict + S3a study flag; None if R5 |
| quantities.py | `compute_all()` | all panels; emits R5-skip and R10 defects |
| fabrication.py | `round5()` | nearest 5 mm, ties up, deterministic |
| fabrication.py | `fabrication_view()` | R8-rounded copy; every deviation from model → R9 info defect (model values untouched) |
| pipeline.py | `assign_status()` | rejected (R5) / degraded (errors or repairs) / ok |
| pipeline.py | `run()` | full pipeline; writes the three output files |
| pipeline.py | `main()` | CLI entry: `python -m src.part1.pipeline` |

---

## 3. Part 2 — the agent graph, node by node

```mermaid
flowchart TD
    Q([question]) --> PLAN
    PLAN[plan<br/>LLM call #1: intent, panel ids,<br/>scope, historical, query] --> RET
    RET[retrieve<br/>hybrid search k=8 -> budget pack;<br/>attempt 2+: governance filters;<br/>out-of-corpus -> refusal path] --> ACT
    ACT[act<br/>intent -> tool calls;<br/>governing values extracted<br/>from retrieved clauses] --> DRAFT
    DRAFT[draft<br/>LLM call #2: answer + citations +<br/>numeric_claims JSON<br/>BUDGET ASSERTED HERE] --> VER
    VER{verify<br/>re-run every numeric claim;<br/>governance-check every citation}
    VER -- ok --> ANS[answer<br/>finalize, sources line,<br/>update previous_turn, trace]
    VER -- "fail, attempt < 3" --> LOOP[loop_back<br/>corrections recorded] --> RET
    VER -- "fail, attempt = 3" --> ANS2[answer marked UNVERIFIED]
    MEM[(memory.py<br/>decision store)] -. summary injected .-> PLAN
    MEM -. convention read .-> ACT
    TOOLS[(tools.py<br/>Part 1 as 7 tools)] <--> ACT
    TOOLS <--> VER
    TRACE[(trace.py)] -. every LLM context + tool call .-> PLAN & RET & ACT & DRAFT & VER & ANS
```

ASCII fallback:

```
            ┌────────────────────── loop (bounded, max 2 retries) ─────────┐
            │                                                              │
question ─> PLAN ─> RETRIEVE ─> ACT ─> DRAFT ─> VERIFY ──ok──> ANSWER      │
            LLM#1   BM25+vec    tools  LLM#2    code   └─fail──────────────┘
              ▲       │           ▲              │  re-runs tools,
   decision   │       │ budget    │              │  checks citation
   store ─────┴───────┘ ≤1500     └── tools.py ──┘  governance
   (memory)             asserted
```

### Node responsibilities (graph.py)

| Node | LLM? | Input | Output / responsibility |
|---|---|---|---|
| **plan** (`_node_plan`) | yes (#1) | question + previous-turn summary + decision-store summary | JSON plan: `intent` (question family), `panel_ids`, `opening_ids`, `scope` (perimeter?), `historical` flag, `store_decision`, retrieval `query`. Resolves anaphora ("And for WP-109?") from `previous_turn`. |
| **retrieve** (`_node_retrieve`) | no | plan.query, attempt number | k=8 hybrid search → `pack_chunks` under the 1,500-token budget. Attempt ≥2 (correction loop): excludes SUPERSEDED/ARCHIVED docs and the admin decoy. Refusal gate: intent unknown AND ≥2 informative query terms absent from corpus → `LOW_RELEVANCE`, empty context. |
| **act** (`_node_act`) | no | intent + chunks + memory | Maps intent → tool calls. Governing values (100 mm default / 150 mm perimeter, trailer width, study width, bar diameter, anchorage factor) are extracted **from the retrieved clauses**, not hard-coded — then passed as tool arguments. `store_decision` intent writes to the memory store here. Every call traced. |
| **draft** (`_node_draft`) | yes (#2) | question + plan + context + tool results + corrections | `assert_within_budget(context+decisions)` — the hard raise. LLM returns strict JSON: `answer`, `citations` (doc ids), `numeric_claims` (tool+args+value, each re-verifiable), `no_answer`. |
| **verify** (`_node_verify`) | no | draft + corpus governance + tools | (1) re-runs every numeric claim's tool and compares (scoped derivations supported); (2) citation governance: SUPERSEDED/ARCHIVED never governing (unless `historical`), admin decoy never a technical source, amendment must be cited inside its scope and must NOT govern outside it; (3) refusals must be citation-free; (4) doc-intents must cite. Fail + attempt<3 → corrections recorded, edge back to retrieve. |
| **answer** (`_node_answer`) | no | verified draft | Final text + "Sources:" line (+ `[UNVERIFIED …]` tag if retries exhausted); writes `final_answer` trace event; stores `previous_turn` for anaphora. |

### Part 2 function reference

| File | Function/Class | Functionality |
|---|---|---|
| corpus.py | `_parse_status()` | header → ACTIVE / SUPERSEDED / ARCHIVED / INFORMATIONAL |
| corpus.py | `_parse_category()` | precedence rank: 1 amendment … 5 legacy, 6 admin decoy |
| corpus.py | `_chunk_document()` | clause-level chunks (S1., EB4., CA-07.1, bullets) |
| corpus.py | `load_corpus()/all_chunks()` | parse all 14 docs into tagged chunks |
| retrieval.py | `tokenize()` | lowercase words, stopwords out, light plural stemming |
| retrieval.py | `Index._bm25()` | hand-rolled Okapi BM25 over chunk tokens |
| retrieval.py | `Index._embed()/_cosine()` | TF-IDF word + char-trigram vectors, cosine |
| retrieval.py | `Index.search()` | hybrid 0.5·bm25 + 0.5·cosine, deterministic tie-break, status/category filters |
| retrieval.py | `Index.coverage()` | which informative query terms exist nowhere in the corpus (refusal signal) |
| tokens.py | `estimate_tokens()` | ~4 chars/token, rounds up (safe side) |
| tokens.py | `assert_within_budget()` | RAISES `ContextBudgetExceeded` over 1,500 |
| tokens.py | `pack_chunks()` | greedy rank-order packing under the budget |
| tools.py | `ToolBox.validate_panels` | full Part 1 defect list (filterable by rule) |
| tools.py | `ToolBox.panel_info` | dims, grade, perimeter flag, openings, embeds |
| tools.py | `ToolBox.quantities` | per-panel areas/volume/weight, convention param |
| tools.py | `ToolBox.clearance_check` | per-opening clearances; configurable minimum + perimeter override; invalid geometry → not evaluable |
| tools.py | `ToolBox.transport_check` | R10 + optional route-width + study-width constraints, itemized checks |
| tools.py | `ToolBox.net_area` | gross/net for one panel under a named convention |
| tools.py | `ToolBox.edge_bar_length` | clear dimension + 2 × (factor × bar Ø), with formula string |
| memory.py | `DecisionStore.record/get/summary` | durable key/value decisions + compact summary for prompts |
| memory.py | `parse_decision()` | NL decision → structured key/value (union/sum) |
| trace.py | `Trace.llm_call/tool_call/verify/loop/final` | typed events; `write()` → traces/QID.json |
| llm.py | `parse_sections()` | split `### SECTION` prompts |
| llm.py | `MockLLM._plan()` | deterministic intent/entity/anaphora planner |
| llm.py | `MockLLM._draft_*()` | per-family drafters: extract values from chunks + tool results, emit citations + claims |
| llm.py | `AnthropicLLM` | optional real backend, identical interface |
| graph.py | `AgentGraph.run()` | walks nodes by name; asserts edges are legal |
| graph.py | `_governing_clearances()` | governance-aware value extraction for the validator args |
| graph.py | `_verify_numeric_claims()/_apply_derivation()` | claim re-execution incl. scoped derivations |
| agent.py | `Session.ask()` | run graph, append history, write trace |
| eval/run_eval.py | `run_suite()/run_check()` | behavioral checks per case (contains/cites/refusal/verified) |
| eval/run_eval.py | `retrieval_metrics()` | recall@k + MRR from the first draft context |
| eval/run_eval.py | `render_report()` | EVAL_REPORT.md generation |

---

## 4. Fishbone (Ishikawa) — why panels arrive broken, and which rule catches it

Head of the fish = **"unsignable export"** (a panel a structural engineer
cannot sign). Bones = defect cause categories seen in this dataset; each
leaf names the panel that exhibits it and the rule that catches it.

```
   UNITS & TYPES                 IDENTITY                    GEOMETRY
        \                            \                           \
         \ metre export (WP-104,R1)   \ duplicate id from         \ opening out of bounds
          \ string number              \ merged sources            \  (WP-102-O1, WP-107-O1: R3)
           \  (WP-107 height, R1)       \ (WP-102 x2, R2)           \ overlapping openings (WP-103, R3)
            \                            \                           \ clearance < min (WP-108-O2, R4)
             \                            \                           \ exact-100 boundary (WP-108-O1: pass)
              ─────────────────────────────────────────────────────────────►  UNSIGNABLE
             /                            /                           /        EXPORT
            / missing thickness          / B45 legacy grade          / embed inside opening
           /  (WP-106, R5)              /  (WP-110, R7)             /  (WP-103-E1, R6)
          / never guess values         / no auto-map,              / overweight / oversize
         /                            /  escalate                 /  (WP-109, R10 + S3a study)
        /                            /                           / rounding vs traceability
   COMPLETENESS                 MATERIALS                       /  (WP-110, R8/R9)
                                                          PHYSICS & FABRICATION
```

Reading it: every bone is an upstream failure mode (authoring tool,
version drift, merged models, legacy data); the pipeline's job is that no
bone reaches the head silently — each is either repaired **with recorded
provenance** or reported as a defect, and quantities are only produced for
panels whose numbers can be trusted.

---

## 5. End-to-end data flow (both parts + eval)

```mermaid
flowchart LR
    subgraph inputs
        DS[panel export json]
        KB[kb/*.md]
        EQ[eval_questions.json]
    end
    subgraph part1
        P1[pipeline.run]
    end
    subgraph part2
        TB[ToolBox]
        IX[Index]
        GR[AgentGraph]
        MM[(DecisionStore)]
    end
    subgraph deliverables
        O1[outputs/*.json]
        TR[traces/*.json]
        ER[EVAL_REPORT.md]
    end
    DS --> P1 --> O1
    DS --> TB
    KB --> IX
    TB --> GR
    IX --> GR
    MM <--> GR
    EQ --> EV[eval/run_eval] --> GR
    GR --> TR
    EV --> ER
```

Sequence for one question (what a grader sees in a trace file):

```
1. llm_call  node=plan     (retrieved ctx = decision summary only)
2. tool_call panel_info / clearance_check / ...        (act)
3. llm_call  node=draft    (retrieved ctx = packed chunks + decisions, ≤1500)
4. tool_call <re-runs>                                  (verify)
5. verify    ok=false, failures=[...]        ┐ only when the
6. loop_back corrections=[...]               │ correction loop
7. llm_call  node=draft (attempt 2, filtered)┘ fires (Q1, Q6, T2)
8. verify    ok=true
9. final_answer + citations + verified flag
```

---

## 6. Where the brief's six Part-2 properties live

| Property | Where |
|---|---|
| Retrieval (RAG) | `retrieval.py` (hybrid, cached vectors), `corpus.py` (chunking) |
| Orchestration graph | `graph.py` — `EDGES` map, named `_node_*` functions |
| Tool use | `tools.py` + `act` node; LLM never does arithmetic |
| Loop engineering | `verify` node + `verify→retrieve` edge; fires in traces Q1/Q6/T2 |
| Context engineering | `tokens.py` — budget asserted with a raise; per-event token counts in traces |
| Memory | `memory.py` decision store; T3 passes with turn-1 text absent from all prompts |
