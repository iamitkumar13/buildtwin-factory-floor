# BuildTwin Evaluation — Panels Pipeline + Document-Grounded Agent

Solution to "The Factory Floor" exercise: a validation/quantities core over
the precast panel export (Part 1) and a document-grounded agent with RAG,
an explicit orchestration graph, tool use, verification loops, a hard
context budget and durable memory (Part 2).

## Run it (offline, no API keys, one command)

Requires only **Python 3.10+** — no third-party packages, no network.

```
python run_all.py
```

This (in under a minute):
1. runs the Part 1 pipeline → `outputs/validation_report.json`,
   `outputs/normalized_panels.json`, `outputs/quantities.json`
2. runs the test suite (37 tests)
3. runs the full public eval (8 single-turn + 3-turn session) plus 5
   candidate-authored cases → `traces/*.json` and `EVAL_REPORT.md`

Individual steps:

```
python -m src.part1.pipeline        # Part 1 only
python -m unittest discover        # tests only
python -m src.part2.eval.run_eval  # Part 2 eval + traces + report
```

Ask the agent something ad hoc:

```
python -c "from src.part2.agent import Session; \
  print(Session('.').ask('What cover applies to reinforcement?', 'adhoc')['answer'])"
```

## Layout

```
data/                    inputs (panel export, knowledge base) + vector cache
src/part1/               ingest -> validate -> normalize -> compute -> report
  ingest.py              type coercion, metre-export detection, duplicate ids
  validate.py            R3-R7 rule checks (R4 boundary: exactly 100 mm passes)
  quantities.py          areas (union/sum conventions), volume, weight, R10
  fabrication.py         R8 rounding as a separate view; R9 deviations recorded
  pipeline.py            orchestrates, writes the three output files
src/part2/               the agent stack
  corpus.py              clause-level chunking + governance metadata
  retrieval.py           hybrid BM25 + TF-IDF/char-trigram vectors (cached)
  tools.py               Part 1 exposed as tools (LLM never does arithmetic)
  graph.py               plan -> retrieve -> act -> draft -> verify -> answer
                         with a bounded verify->retrieve correction loop
  llm.py                 MockLLM (offline default, documented) / Anthropic opt-in
  memory.py              durable decision store, distinct from chat history
  tokens.py              1,500-token retrieved-context budget, asserted in code
  trace.py               every LLM context + tool call -> traces/
  eval/run_eval.py       eval harness, retrieval metrics, EVAL_REPORT.md
tests/                   unit + integration tests
outputs/, traces/        committed results of a full run
DECISIONS.md             assumptions, contradictions found, weaknesses, next steps
AI-LOG.md                AI usage log
EVAL_REPORT.md           committed eval results and retrieval metrics
```

## Offline LLM strategy (per the brief: mock or cached — this is a MOCK)

The default backend is a **deterministic mock** (`src/part2/llm.py`): it
receives the exact prompts a real model would receive (sectioned context,
tool results, correction feedback) and returns the same strict-JSON schema
a real model would be instructed to return. It extracts values from the
retrieved chunks at runtime — nothing is keyed to the public questions, so
held-out questions from the same families take the same code paths. Swap in
a real model with `BT_LLM=anthropic` + `ANTHROPIC_API_KEY` (identical
graph, prompts, budget, traces).

Embeddings are local and cached (`data/cache/embeddings.json`). An optional
sentence-transformers cache can be built with
`scripts/build_embeddings.py`; the graded run does not need it.

## Where to look for the interesting bits

- **Seeded-defect findings**: `outputs/validation_report.json` (21 defects
  across R1–R10) and the "What is wrong with the inputs" section of
  `DECISIONS.md`.
- **A verification loop firing**: `traces/Q1.json` / `traces/Q6.json` —
  attempt 1 cites the superseded Rev A, the verifier rejects it, retrieval
  re-runs governance-filtered, attempt 2 cites Rev B.
- **Memory beating the context budget**: `traces/T3.json` — the union
  decision from turn 1 is applied via the decision store; the raw turn-1
  text appears in no LLM context.
- **The context budget**: `src/part2/tokens.py` raises; every trace event
  records `retrieved_context_tokens` (max observed: ~400 of 1,500).
