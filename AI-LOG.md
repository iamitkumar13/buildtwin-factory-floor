# AI-LOG

## Tools used

- **Claude Code (Claude Fable 5, CLI agent)** — used heavily, end to end:
  exploring the inputs, drafting the architecture, implementing modules,
  running/debugging the pipeline and eval loop, and drafting documentation
  (including first drafts of DECISIONS.md and this file), all under my
  direction and review in an interactive session.

## Where AI helped

- **Input forensics**: enumerated the seeded dataset defects on a first
  pass (metre export, duplicate id, missing thickness, string-typed height,
  negative-y opening, out-of-bounds opening, overlapping openings, embed
  inside opening, exact-100 boundary, B45 grade, overweight mega-panel) and
  cross-referenced them against the QC feedback doc before any code existed.
- **Hand-verified arithmetic**: computed expected quantities by hand
  (WP-101 net 7.76 m² / 3,880 kg; WP-103 union 7.86 vs sum 7.65; WP-109
  24,193.75 kg) which became the pinned test values.
- **Boilerplate velocity**: dataclasses, JSON plumbing, trace logging,
  eval-report rendering, unittest scaffolding.
- **Design pressure-testing**: the split between recall-oriented retrieval
  and governance-in-verification (which makes the correction loop fire on
  real questions) came out of iterating on "how does the loop fire
  honestly, not as a demo".

## Where AI failed / needed correction during the session

- First version of the out-of-corpus refusal check was too aggressive: it
  refused 4 of 8 public questions because ordinary words ("vertical",
  "cite", "map") don't appear in the tiny corpus. Fixed by gating the
  check on the planner also failing to classify an intent family.
- First version of the clearance drafter cited the customer amendment for
  a NON-perimeter panel (query hints made the amendment rank first). The
  verifier had no out-of-scope rule, so it passed wrongly. Fixed with a
  scope check in the verifier + correction handling in the drafter.
- A scoped numeric claim (single-opening compliance) was re-verified
  unscoped, so verification failed on a true answer (C5). Fixed with
  parameterized derivations.
- Prompt-section parsing bugs (inline `### TASK: plan` headers) crashed
  the first smoke test — mock LLM and prompt format were developed
  against each other and needed two iterations.
- `shutil.rmtree` on the traces directory dies under OneDrive's directory
  locks on Windows; replaced with per-file cleanup.

## Three most consequential prompts

1. *"Go through this folder and tell me what is inside"* → escalated into a
   full forensic read of the dataset, corpus and brief; the defect list it
   produced became the backbone of DECISIONS.md §1 and the test plan.
2. *"Retrieval should stay recall-oriented and let the verification node
   enforce precedence — make the loop fire on the real public questions,
   not a contrived example"* → produced the verify→retrieve loop design
   with governance-filtered retries (committed traces Q1/Q6/T2).
3. *"The assignment requires a working project a reviewer can run offline
   in five minutes with no API keys — zero dependencies, one command"* →
   drove the stdlib-only constraint, the mock-LLM strategy, the hand-rolled
   BM25/TF-IDF hybrid with a disk cache, and `run_all.py`.

## Verification of AI output

Everything AI-written was executed and checked in-session: 37 tests
(including hand-computed expected values), the 16-case eval suite with
behavioral checks, committed traces, and manual inspection of all three
Part 1 output files against the hand-derived defect list.
