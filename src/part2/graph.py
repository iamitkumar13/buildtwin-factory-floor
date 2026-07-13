"""Explicit orchestration graph: plan -> retrieve -> act -> draft -> verify
-> answer, with a bounded verify->retrieve correction loop.

Nodes are named functions; EDGES is the visible edge map. The driver walks
the graph by node name — no mega-prompt, no hidden control flow. The LLM is
called in exactly two nodes (plan, draft); retrieval, tool execution and
verification are deterministic code.

Verification (the loop-engineering requirement):
- every numeric claim in the draft is RE-CHECKED by re-running the named
  tool and comparing values;
- every citation is checked against document governance (precedence doc):
  SUPERSEDED / ARCHIVED sources must not be cited as governing (unless the
  question is explicitly historical), the unrelated-admin decoy is never a
  technical source, and an ACTIVE customer amendment must be cited when the
  question is a clearance question inside the amendment's scope.
On failure the graph loops back to `retrieve` with corrections: retrieval
is re-run with governance filters and the drafter is told what to fix.
Retries are bounded by MAX_ATTEMPTS.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .corpus import (STATUS_ACTIVE, STATUS_ARCHIVED, STATUS_INFORMATIONAL,
                     STATUS_SUPERSEDED)
from .llm import _num
from .tokens import assert_within_budget, pack_chunks
from .trace import Trace

MAX_ATTEMPTS = 3  # initial attempt + 2 bounded retries

EDGES = {
    "plan": ["retrieve"],
    "retrieve": ["act"],
    "act": ["draft"],
    "draft": ["verify"],
    "verify": ["answer", "retrieve"],  # <- correction loop edge
    "answer": [],
}

# intents whose answers are factual claims about the corpus and therefore
# must carry citations
DOC_INTENTS = {"clearance_governing", "clearance_violations", "cover_value",
               "transport", "edge_bar", "grade_mapping", "lifting_anchors"}
CLEARANCE_INTENTS = {"clearance_governing", "clearance_violations"}
NUM = r"([\d,]+(?:\.\d+)?)"


@dataclass
class State:
    question: str
    question_id: str
    trace: Trace
    plan: dict = field(default_factory=dict)
    chunks: list = field(default_factory=list)
    retrieval_notes: str = ""
    tool_results: dict = field(default_factory=dict)
    governing_values: dict = field(default_factory=dict)
    draft: dict = field(default_factory=dict)
    corrections: list = field(default_factory=list)
    attempt: int = 1
    answer: str = ""
    verified: bool = False


class AgentGraph:
    def __init__(self, index, toolbox, llm, memory, documents):
        self.index = index
        self.toolbox = toolbox
        self.tools = toolbox.registry()
        self.llm = llm
        self.memory = memory
        self.docs = {d.doc_id: d for d in documents}
        self.previous_turn: dict | None = None

    # ------------------------------------------------------------------ run
    def run(self, question: str, question_id: str) -> dict:
        state = State(question=question, question_id=question_id,
                      trace=Trace(question_id, question))
        node = "plan"
        while node:
            handler = getattr(self, f"_node_{node}")
            nxt = handler(state)
            assert nxt is None or nxt in EDGES[node], \
                f"illegal edge {node} -> {nxt}"
            node = nxt
        return {"question_id": question_id, "question": question,
                "answer": state.answer,
                "citations": state.draft.get("citations", []),
                "no_answer": state.draft.get("no_answer", False),
                "verified": state.verified,
                "loops": state.trace.loop_count(),
                "trace": state.trace}

    # ----------------------------------------------------------------- plan
    def _node_plan(self, state: State) -> str:
        decisions = self.memory.summary()
        prompt = "\n".join([
            "### TASK: plan",
            "You are the planning node of a document-grounded structural "
            "engineering agent. Classify the question, resolve references "
            "to the previous turn, and return STRICT JSON with keys: "
            "intent, panel_ids, opening_ids, scope, historical, "
            "store_decision, query.",
            "### QUESTION", state.question,
            "### PREVIOUS_TURN", json.dumps(self.previous_turn),
            "### DECISIONS", decisions,
        ])
        # the decision summary is retrieved (from the memory store), so it
        # counts against the per-call retrieved-context budget
        tokens = assert_within_budget(decisions)
        response = self.llm.complete(prompt)
        state.trace.llm_call("plan", prompt, decisions, tokens, response,
                             getattr(self.llm, "name", "?"))
        state.plan = json.loads(response)
        return "retrieve"

    # ------------------------------------------------------------- retrieve
    def _node_retrieve(self, state: State) -> str:
        plan = state.plan
        if plan.get("intent") == "store_decision":
            state.chunks = []
            return "act"

        # out-of-corpus detection: the planner recognized no known intent
        # family AND informative query terms exist nowhere in the corpus
        # -> the topic is not covered -> refusal path (never invent)
        coverage = self.index.coverage(state.question)
        if plan.get("intent") == "general" and \
                len(coverage["unknown_terms"]) >= 2:
            state.retrieval_notes = ("LOW_RELEVANCE: terms not in corpus: "
                                     + ", ".join(coverage["unknown_terms"]))
            state.chunks = []
            return "act"

        exclude_statuses: tuple = ()
        exclude_categories: tuple = ()
        if state.attempt > 1 and not plan.get("historical"):
            # correction loop: governance-filtered retrieval
            exclude_statuses = (STATUS_SUPERSEDED, STATUS_ARCHIVED)
            exclude_categories = (6,)  # unrelated admin decoy

        query = plan.get("query") or state.question
        if state.corrections:
            query += " " + " ".join(state.corrections)
        hits = self.index.search(query, k=8,
                                 exclude_statuses=exclude_statuses,
                                 exclude_categories=exclude_categories)
        state.chunks = pack_chunks([c for c, _ in hits])
        state.retrieval_notes = f"attempt={state.attempt}, " \
                                f"hits={len(state.chunks)}"
        return "act"

    # ------------------------------------------------------------------ act
    def _node_act(self, state: State) -> str:
        intent = state.plan.get("intent")
        panel_ids = state.plan.get("panel_ids") or []
        state.tool_results = {}
        state.governing_values = {}

        def call(name: str, key: str | None = None, **args):
            result = self.tools[name](**args)
            state.tool_results[key or name] = result
            state.trace.tool_call(name, args, result)
            return result

        if intent == "store_decision":
            d = state.plan.get("store_decision") or {}
            turn = len(self.memory.decisions) + 1
            self.memory.record(d.get("key", "decision"), d.get("value"),
                               state.question, turn)
            return "draft"

        if intent in ("clearance_governing", "grade_mapping"):
            for pid in panel_ids:
                call("panel_info", key=f"panel_info:{pid}", panel_id=pid)

        elif intent == "clearance_violations":
            default, perimeter = self._governing_clearances(state)
            args = {"min_clearance_mm": default["value"],
                    "perimeter_min_clearance_mm":
                        perimeter["value"] if perimeter else None}
            if panel_ids:
                args["panel_id"] = panel_ids[0]
            call("clearance_check", **args)

        elif intent == "transport":
            max_width = self._extract(state, r"cargo width[:\s]+" + NUM
                                      + r"\s*mm", category=4)
            study = self._extract(state, r"wider than\s+" + NUM + r"\s*mm",
                                  status=STATUS_ACTIVE)
            state.governing_values["max_width_mm"] = max_width
            state.governing_values["study_width_mm"] = study
            for pid in panel_ids:
                call("transport_check", panel_id=pid,
                     max_width_mm=max_width, study_width_mm=study)

        elif intent == "edge_bar":
            pid = panel_ids[0] if panel_ids else None
            if pid:
                info = call("panel_info", key=f"panel_info:{pid}",
                            panel_id=pid)
                oid = (state.plan.get("opening_ids") or [None])[0]
                if oid is None and info.get("openings"):
                    wanted = ("window" if "window" in state.question.lower()
                              else None)
                    openings = [o for o in info["openings"]
                                if wanted is None or o["type"] == wanted]
                    oid = openings[0]["id"] if openings else None
                direction = ("horizontal" if "horizontal"
                             in state.question.lower() else "vertical")
                dia_m = re.search(r"\bT(\d+)\b", state.question) or \
                    self._search_chunks(state, r"\d\s*x\s*T(\d+)\s+each side")
                dia = _num(dia_m.group(1)) if dia_m else 12.0
                if oid:
                    call("edge_bar_length", panel_id=pid, opening_id=oid,
                         direction=direction, bar_diameter_mm=dia)

        elif intent == "net_area":
            convention = self.memory.get("net_area_convention", "union")
            state.governing_values["net_area_decision_source"] = (
                "session decision store" if
                self.memory.get("net_area_convention") else
                "pipeline default, no stored decision")
            for pid in panel_ids:
                call("net_area", panel_id=pid, convention=convention)

        elif intent == "lifting_anchors":
            for pid in panel_ids:
                call("panel_info", key=f"panel_info:{pid}", panel_id=pid)
                call("quantities", key=f"quantities:{pid}", panel_id=pid)

        return "draft"

    def _governing_clearances(self, state: State) -> tuple[dict, dict | None]:
        """Derive the governing clearance values FROM RETRIEVED DOCUMENTS
        (governance-aware): default from the ACTIVE project spec, perimeter
        override from an ACTIVE amendment. Falls back to spec default 100
        only if retrieval missed the clause, and says so."""
        pat = r"opening edge clearance(?:\s+is)?[:\s]+" + NUM + r"\s*mm"
        default = None
        for c in state.chunks:
            if c.status == STATUS_ACTIVE and c.category == 2:
                m = re.search(pat, c.text, re.I)
                if m:
                    default = {"value": _num(m.group(1)), "doc_id": c.doc_id}
                    break
        perimeter = None
        for c in state.chunks:
            if c.status == STATUS_ACTIVE and c.category == 1 \
                    and "perimeter" in c.text.lower():
                m = re.search(pat, c.text, re.I)
                if m:
                    perimeter = {"value": _num(m.group(1)),
                                 "doc_id": c.doc_id}
                    break
        if default is None:
            default = {"value": 100.0, "doc_id": None}
        state.governing_values["default_clearance"] = default
        if perimeter:
            state.governing_values["perimeter_clearance"] = perimeter
        return default, perimeter

    def _extract(self, state: State, pattern: str, category=None,
                 status=None):
        m = self._search_chunks(state, pattern, category, status)
        return _num(m.group(1)) if m else None

    def _search_chunks(self, state: State, pattern: str, category=None,
                       status=None):
        for c in state.chunks:
            if category is not None and c.category != category:
                continue
            if status is not None and c.status != status:
                continue
            m = re.search(pattern, c.text, re.I)
            if m:
                return m
        return None

    # ---------------------------------------------------------------- draft
    def _node_draft(self, state: State) -> str:
        context = "\n".join(c.render() for c in state.chunks)
        decisions = self.memory.summary()
        retrieved = context + "\n" + decisions
        tokens = assert_within_budget(retrieved)  # HARD budget, raises

        prompt = "\n".join([
            "### TASK: draft",
            "Compose the final answer from CONTEXT and TOOL_RESULTS only. "
            "Never do geometry arithmetic yourself — numbers come from "
            "tools. Return STRICT JSON with keys: answer, citations "
            "(source document ids for every factual claim), numeric_claims "
            "(tool, args, derive, value — each will be re-verified), "
            "no_answer (true when the corpus does not cover the question; "
            "never invent).",
            "### QUESTION", state.question,
            "### PLAN", json.dumps(state.plan),
            "### DECISIONS", decisions,
            "### GOVERNING_VALUES", json.dumps(state.governing_values),
            "### CONTEXT", context,
            "### TOOL_RESULTS", json.dumps(state.tool_results),
            "### RETRIEVAL_NOTES", state.retrieval_notes,
            "### CORRECTIONS", "\n".join(state.corrections) or "(none)",
        ])
        response = self.llm.complete(prompt)
        state.trace.llm_call("draft", prompt, retrieved, tokens, response,
                             getattr(self.llm, "name", "?"))
        state.draft = json.loads(response)
        return "verify"

    # --------------------------------------------------------------- verify
    def _node_verify(self, state: State) -> str:
        failures = []
        draft = state.draft
        plan = state.plan
        intent = plan.get("intent")
        citations = draft.get("citations", [])

        if draft.get("no_answer"):
            if citations:
                failures.append("no_answer=true must not carry citations")
        else:
            if intent in DOC_INTENTS and not citations:
                failures.append("factual answer carries no citation")
            for doc_id in citations:
                doc = self.docs.get(doc_id)
                if doc is None:
                    failures.append(f"citation {doc_id} is not a corpus "
                                    "document (invented source)")
                    continue
                if doc.status == STATUS_SUPERSEDED:
                    failures.append(f"cited SUPERSEDED document {doc_id} as "
                                    "governing; use the current revision")
                if doc.status == STATUS_ARCHIVED and not plan.get("historical"):
                    failures.append(f"cited ARCHIVED document {doc_id} as "
                                    "governing; archived notes are never "
                                    "governing")
                if doc.category == 6 and intent != "general":
                    failures.append(f"cited unrelated admin document "
                                    f"{doc_id} for a technical question")
            # amendment-scope checks for clearance questions: the amendment
            # MUST be cited inside its scope and MUST NOT be cited as
            # governing outside it (00_document_precedence: "Customer
            # amendments apply only within their stated scope")
            if intent == "clearance_governing" and not plan.get("historical"):
                in_scope = self._perimeter_in_scope(state)
                amendment_cited = any("amendment" in c for c in citations)
                if in_scope and not amendment_cited:
                    failures.append("perimeter scope: must cite the active "
                                    "customer amendment (precedence rank 1)")
                if not in_scope and amendment_cited:
                    failures.append("customer amendment cited outside its "
                                    "scope (panel is not a perimeter "
                                    "panel); cite the project specification")

        failures += self._verify_numeric_claims(state)

        ok = not failures
        state.trace.verify(ok, failures, state.attempt)
        if ok:
            state.verified = True
            return "answer"
        if state.attempt >= MAX_ATTEMPTS:
            state.verified = False
            state.corrections += failures
            return "answer"
        state.attempt += 1
        state.corrections = failures
        state.trace.loop("verification failed; retrying with "
                         "governance-filtered context", state.attempt,
                         failures)
        return "retrieve"

    def _perimeter_in_scope(self, state: State) -> bool:
        if state.plan.get("scope") == "perimeter":
            return True
        for key, info in state.tool_results.items():
            if key.startswith("panel_info") and \
                    isinstance(info, dict) and info.get("is_perimeter"):
                return True
        return False

    DERIVATIONS = {
        "violations": lambda res: sorted(
            [[o["panel"], o["opening"]] for o in res["openings"]
             if o.get("evaluable") and not o.get("compliant")]),
        "first_weight": lambda res: res["panels"][0]["weight_kg"],
    }

    def _apply_derivation(self, derive, result):
        """`derive` is a derivation name, or a dict carrying parameters —
        e.g. an opening filter, so a claim scoped to one opening is
        re-verified with the same scope."""
        if isinstance(derive, dict):
            if derive.get("kind") == "violations":
                openings = result["openings"]
                only = derive.get("only")
                if only:
                    openings = [o for o in openings
                                if o.get("opening") in only]
                return sorted([[o["panel"], o["opening"]] for o in openings
                               if o.get("evaluable")
                               and not o.get("compliant")])
            raise ValueError(f"unknown derivation {derive}")
        return self.DERIVATIONS[derive](result)

    def _verify_numeric_claims(self, state: State) -> list[str]:
        failures = []
        for claim in state.draft.get("numeric_claims", []):
            tool = self.tools.get(claim.get("tool"))
            if tool is None:
                failures.append(f"claim names unknown tool {claim.get('tool')}")
                continue
            result = tool(**claim.get("args", {}))
            state.trace.tool_call(claim["tool"], claim.get("args", {}),
                                  result)
            derive = claim.get("derive")
            if derive:
                actual = self._apply_derivation(derive, result)
                if actual != claim["value"]:
                    failures.append(
                        f"numeric claim mismatch ({claim['tool']}/{derive}):"
                        f" claimed {claim['value']}, tool says {actual}")
            else:
                for k, v in claim.get("value", {}).items():
                    actual = result.get(k)
                    same = (abs(actual - v) < 1e-6
                            if isinstance(v, (int, float))
                            and isinstance(actual, (int, float))
                            else actual == v)
                    if not same:
                        failures.append(
                            f"numeric claim mismatch ({claim['tool']}.{k}): "
                            f"claimed {v}, tool says {actual}")
        return failures

    # --------------------------------------------------------------- answer
    def _node_answer(self, state: State) -> None:
        draft = state.draft
        text = draft.get("answer", "")
        if draft.get("citations"):
            text += "\nSources: " + ", ".join(draft["citations"])
        if not state.verified:
            text += ("\n[UNVERIFIED: verification failed after "
                     f"{MAX_ATTEMPTS} attempts: "
                     + "; ".join(state.corrections) + "]")
        state.answer = text
        state.trace.final(text, draft.get("citations", []), state.verified)
        self.previous_turn = {"question": state.question,
                              "intent": state.plan.get("intent"),
                              "panel_ids": state.plan.get("panel_ids", [])}
        return None
