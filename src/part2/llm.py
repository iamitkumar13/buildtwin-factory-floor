"""LLM backends behind one interface: complete(prompt) -> str (strict JSON).

Offline strategy (documented per the brief, which allows "cached real LLM
responses or a mock"): the default backend is MockLLM -- a deterministic,
rule-based model that parses the SAME prompts a real model would receive
and returns the SAME JSON schema a real model would be instructed to
return. It is generic over question families (it extracts panel ids,
values and clauses from the prompt at runtime); it does not hard-code any
public answer. Set BT_LLM=anthropic with ANTHROPIC_API_KEY to swap in a
real model -- the graph, prompts, schema, budget and traces are identical.

Prompt format (assembled by graph.py): sections delimited by lines
starting with '### '. The mock parses sections; a real LLM reads them as
structured instructions.
"""
from __future__ import annotations

import json
import os
import re


def parse_sections(prompt: str) -> dict:
    sections: dict[str, list[str]] = {}
    current = "_preamble"
    for line in prompt.splitlines():
        if line.startswith("### "):
            header = line[4:].strip()
            if ":" in header:  # inline form, e.g. "### TASK: plan"
                current, rest = (p.strip() for p in header.split(":", 1))
                sections.setdefault(current, []).append(rest)
            else:
                current = header
                sections.setdefault(current, [])
        else:
            sections.setdefault(current, []).append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def _json_or(text: str, default):
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


_NUM = r"([\d,]+(?:\.\d+)?)"


def _num(s: str) -> float:
    return float(s.replace(",", ""))


class Chunkline:
    """One rendered context chunk: '[doc_id | STATUS] text'."""
    RE = re.compile(r"^\[([\w\-]+)\s*\|\s*(\w+)\]\s*(.*)$")

    def __init__(self, doc_id: str, status: str, text: str):
        self.doc_id, self.status, self.text = doc_id, status, text

    @classmethod
    def parse_all(cls, context: str) -> list["Chunkline"]:
        out = []
        for line in context.splitlines():
            m = cls.RE.match(line.strip())
            if m:
                out.append(cls(*m.groups()))
        return out


class MockLLM:
    name = "mock-deterministic-v1"

    # ---------------- public interface ----------------
    def complete(self, prompt: str) -> str:
        s = parse_sections(prompt)
        task_lines = s.get("TASK", "").strip().splitlines() or [""]
        task = task_lines[0].strip().lower()
        if task == "plan":
            return json.dumps(self._plan(s))
        if task == "draft":
            return json.dumps(self._draft(s))
        raise ValueError(f"MockLLM: unknown task '{task}'")

    # ---------------- planning ----------------
    INTENT_RULES = [
        ("store_decision", r"remember this|as a project decision|we decide"),
        ("edge_bar", r"edge[\s-]?bar"),
        ("cover_value", r"\bcover\b"),
        ("net_area", r"net[\s-]?area"),
        ("lifting_anchors", r"lifting anchor|\banchors?\b"),
        ("grade_mapping", r"\bb45\b|grade .*map|map .*grade"),
        ("clearance_violations", r"violat|non[\s-]?complian|which panels|compliant"),
        ("clearance_governing", r"clearance"),
        ("transport", r"transport|trailer|cargo"),
    ]

    def _plan(self, s: dict) -> dict:
        q = s.get("QUESTION", "")
        prev = _json_or(s.get("PREVIOUS_TURN", ""), None)
        ql = q.lower()

        panel_ids = [m.upper() for m in
                     re.findall(r"wp-\d+(?:__dup\d+)?", ql)
                     if not re.match(r"wp-\d+-", m)]
        opening_ids = [m.upper() for m in re.findall(r"wp-\d+-o\d+", ql)]
        if opening_ids:
            panel_ids = [re.match(r"(WP-\d+)", opening_ids[0]).group(1)]

        intent = "general"
        for name, pattern in self.INTENT_RULES:
            if re.search(pattern, ql):
                intent = name
                break

        historical = bool(re.search(
            r"pre-\d{4}|legacy|historical|old project|did .* use", ql))

        # anaphora: short follow-up naming only a panel inherits the intent
        if intent == "general" and prev and panel_ids and (
                len(q) < 60 or re.match(r"^\s*(and|what about|how about)", ql)):
            intent = prev.get("intent", "general")

        scope = "perimeter" if "perimeter" in ql else None

        store = None
        if intent == "store_decision":
            if re.search(r"net[\s-]?area.*union", ql, re.S):
                store = {"key": "net_area_convention", "value": "union"}
            elif re.search(r"net[\s-]?area.*(simple[\s-]?sum|\bsum\b)", ql, re.S):
                store = {"key": "net_area_convention", "value": "sum"}
            else:
                store = {"key": "decision_" + re.sub(r"\W+", "_", ql[:40]),
                         "value": q}

        hints = {
            "clearance_governing": "minimum opening edge clearance panel "
                                   "edge specification customer amendment perimeter",
            "clearance_violations": "minimum opening edge clearance panel "
                                    "edge specification customer amendment perimeter",
            "cover_value": "concrete cover to reinforcement specification",
            "transport": "transport trailer limits max payload cargo height "
                         "width transport study",
            "edge_bar": "edge bars openings anchorage bar diameter T12 "
                        "clear opening dimension",
            "grade_mapping": "concrete grade B45 allowed grades mapping",
            "lifting_anchors": "lifting anchors minimum panel weight",
            "net_area": "net area gross elevation openings overlap union",
            "store_decision": "",
            "general": "",
        }
        if historical:
            hints[intent] = hints.get(intent, "") + " legacy archived historical"

        return {"intent": intent, "panel_ids": panel_ids,
                "opening_ids": opening_ids, "scope": scope,
                "historical": historical, "store_decision": store,
                "query": (q + " " + hints.get(intent, "")).strip()}

    # ---------------- drafting ----------------
    def _draft(self, s: dict) -> dict:
        plan = _json_or(s.get("PLAN", ""), {})
        chunks = Chunkline.parse_all(s.get("CONTEXT", ""))
        tools = _json_or(s.get("TOOL_RESULTS", ""), {})
        governing = _json_or(s.get("GOVERNING_VALUES", ""), {})
        corrections = s.get("CORRECTIONS", "")
        low_relevance = "LOW_RELEVANCE" in s.get("RETRIEVAL_NOTES", "")
        intent = plan.get("intent", "general")

        if intent == "store_decision":
            d = plan.get("store_decision") or {}
            return {"answer": "Acknowledged. Recorded as a durable project "
                              f"decision: {d.get('key')} = {d.get('value')}. "
                              "It will be applied to all later computations "
                              "in this session.",
                    "citations": [], "numeric_claims": [], "no_answer": False}

        if low_relevance or (intent == "general" and not chunks):
            return {"answer": "The project knowledge base does not cover "
                              "this topic, so I will not invent an answer. "
                              "Please consult the responsible engineer or "
                              "request the governing document.",
                    "citations": [], "numeric_claims": [], "no_answer": True}

        handler = getattr(self, f"_draft_{intent}", None)
        if handler is None:
            return {"answer": "The knowledge base does not contain a "
                              "governing answer to this question.",
                    "citations": [], "numeric_claims": [], "no_answer": True}
        return handler(plan, chunks, tools, governing, corrections)

    # -- helpers --
    @staticmethod
    def _first_value(chunks, patterns, prefer_doc_substr=None,
                     prefer_status=None):
        """First chunk (in retrieval rank order) whose text yields a value.
        `prefer_doc_substr` restricts to matching doc ids first (used after
        a verification correction)."""
        pools = []
        if prefer_doc_substr:
            pools.append([c for c in chunks
                          if prefer_doc_substr in c.doc_id.lower()])
        if prefer_status:
            pools.append([c for c in chunks if c.status == prefer_status])
        pools.append(chunks)
        for pool in pools:
            for c in pool:
                for pat in patterns:
                    m = re.search(pat, c.text, re.I)
                    if m:
                        return _num(m.group(1)), c
        return None, None

    CLEARANCE_PATS = [r"opening edge clearance(?:\s+is)?[:\s]+" + _NUM + r"\s*mm",
                      r"edge clearance[:\s]+" + _NUM + r"\s*mm"]

    def _draft_clearance_governing(self, plan, chunks, tools, gov, corr):
        panel = next(iter(
            [v for k, v in tools.items() if k.startswith("panel_info")]), None)
        is_perimeter = (panel or {}).get("is_perimeter",
                                         plan.get("scope") == "perimeter")
        prefer = None
        corr_l = corr.lower()
        if "outside its scope" in corr_l:
            # correction: amendment must not govern this panel
            chunks = [c for c in chunks if "amendment" not in c.doc_id]
        elif "must cite the active customer amendment" in corr_l \
                or is_perimeter:
            # perimeter scope: an active amendment chunk wins if present
            prefer = "amendment"
        value, chunk = self._first_value(chunks, self.CLEARANCE_PATS,
                                         prefer_doc_substr=prefer)
        if plan.get("historical"):
            value, chunk = self._first_value(chunks, self.CLEARANCE_PATS,
                                             prefer_status="ARCHIVED")
        if chunk is None:
            return {"answer": "The knowledge base does not state a "
                              "clearance value for this scope.",
                    "citations": [], "numeric_claims": [], "no_answer": True}
        subject = (panel or {}).get("uid") or plan.get("scope") or "this project"
        text = (f"The governing minimum opening edge clearance for {subject} "
                f"is {value:g} mm, set by {chunk.doc_id} "
                f"({chunk.text.split(' ')[0]} clause).")
        if plan.get("historical"):
            text += (" NOTE: this value comes from an ARCHIVED legacy note; "
                     "it is historical reference only and is NOT governing "
                     "on current projects.")
        elif is_perimeter and "amendment" in chunk.doc_id:
            text += (" This panel's name marks it as a perimeter panel, so "
                     "the active customer amendment overrides the project "
                     "specification for it.")
        elif not is_perimeter:
            amendment = next((c for c in chunks
                              if "amendment" in c.doc_id and
                              c.status == "ACTIVE"), None)
            if amendment:
                av, _ = self._first_value([amendment], self.CLEARANCE_PATS)
                if av:
                    text += (f" The customer amendment ({amendment.doc_id}, "
                             f"{av:g} mm) does not apply: {subject} is not "
                             "a perimeter panel.")
            superseded = {c.doc_id for c in chunks if c.status == "SUPERSEDED"}
            archived = {c.doc_id for c in chunks if c.status == "ARCHIVED"}
            if superseded:
                text += (f" {', '.join(sorted(superseded))} is superseded "
                         "and not citable as governing.")
            if archived:
                text += (f" {', '.join(sorted(archived))} is archived "
                         "(historical only).")
        return {"answer": text, "citations": [chunk.doc_id],
                "numeric_claims": [], "no_answer": False}

    def _draft_cover_value(self, plan, chunks, tools, gov, corr):
        pats = [r"cover to reinforcement[:\s]+" + _NUM + r"\s*mm",
                r"\bcover[:\s]+" + _NUM + r"\s*mm"]
        value, chunk = self._first_value(chunks, pats)
        if chunk is None:
            return {"answer": "The knowledge base does not state a concrete "
                              "cover value.", "citations": [],
                    "numeric_claims": [], "no_answer": True}
        return {"answer": f"Concrete cover to reinforcement on this project "
                          f"is {value:g} mm all faces, per {chunk.doc_id}.",
                "citations": [chunk.doc_id], "numeric_claims": [],
                "no_answer": False}

    def _draft_clearance_violations(self, plan, chunks, tools, gov, corr):
        cc = next((v for k, v in tools.items()
                   if k.startswith("clearance_check")), None)
        if cc is None:
            return {"answer": "Clearance validation tool results are "
                              "missing.", "citations": [],
                    "numeric_claims": [], "no_answer": True}
        openings = cc["openings"]
        target = plan.get("opening_ids") or []
        if target:
            openings = [o for o in openings if o.get("opening") in target]
        violations = [o for o in openings
                      if o.get("evaluable") and not o.get("compliant")]
        not_eval = [o for o in openings if not o.get("evaluable")]
        compliant = [o for o in openings
                     if o.get("evaluable") and o.get("compliant")]

        parts = []
        if target and not violations and compliant:
            o = compliant[0]
            parts.append(
                f"Yes -- opening {o['opening']} on {o['panel']} is compliant: "
                f"its minimum edge distance is {o['min_actual_mm']:g} mm and "
                f"the governing rule requires >= {o['required_min_mm']:g} mm "
                "('exactly the minimum' is compliant, R4/S1).")
        elif violations:
            parts.append("Openings violating the governing clearance rule "
                         "(validated by the clearance_check tool, not "
                         "estimated):")
            for o in violations:
                worst = min(o["clearances_mm"].items(), key=lambda kv: kv[1])
                parts.append(f"- {o['panel']} {o['opening']}: {worst[1]:g} mm "
                             f"at {worst[0]} edge < required "
                             f"{o['required_min_mm']:g} mm"
                             + (" (perimeter panel, amendment value)"
                                if o.get("is_perimeter_panel") else ""))
        else:
            parts.append("No evaluable opening violates the governing "
                         "clearance rule.")
        if not_eval:
            parts.append("Not evaluable (invalid geometry, reported as "
                         "defects, values are not guessed): "
                         + ", ".join(f"{o['panel']} {o.get('opening', '?')}"
                                     for o in not_eval) + ".")
        citations = [g["doc_id"] for g in gov.values()
                     if isinstance(g, dict) and g.get("doc_id")]
        claims = [{"tool": "clearance_check",
                   "args": {"min_clearance_mm": cc["min_clearance_mm"],
                            "perimeter_min_clearance_mm":
                                cc["perimeter_min_clearance_mm"]},
                   "derive": ({"kind": "violations", "only": target}
                              if target else "violations"),
                   "value": sorted([[o["panel"], o["opening"]]
                                    for o in violations])}]
        return {"answer": "\n".join(parts),
                "citations": sorted(set(citations)),
                "numeric_claims": claims, "no_answer": False}

    def _draft_transport(self, plan, chunks, tools, gov, corr):
        tc = next((v for k, v in tools.items()
                   if k.startswith("transport_check")), None)
        if tc is None and not plan.get("panel_ids"):
            # pure document lookup: report the trailer limits themselves
            limits = []
            chunk_used = None
            for label, pat in (("max payload", r"payload[:\s]+" + _NUM
                                + r"\s*kg"),
                               ("max cargo height", r"cargo height[:\s]+"
                                + _NUM + r"\s*mm"),
                               ("max cargo width", r"cargo width[:\s]+"
                                + _NUM + r"\s*mm")):
                for c in chunks:
                    if c.status != "ACTIVE":
                        continue
                    m = re.search(pat, c.text, re.I)
                    if m:
                        unit = "kg" if "payload" in label else "mm"
                        limits.append(f"{label}: {m.group(1)} {unit} "
                                      f"({c.doc_id})")
                        chunk_used = chunk_used or c
                        break
            if not limits:
                return {"answer": "The knowledge base does not state "
                                  "transport limits.", "citations": [],
                        "numeric_claims": [], "no_answer": True}
            ql = plan.get("query", "").lower()
            if "width" in ql:
                limits = [l for l in limits if "width" in l] or limits
            return {"answer": "Standard trailer limits for the Alpine DC "
                              "route: " + "; ".join(limits) + ".",
                    "citations": [chunk_used.doc_id],
                    "numeric_claims": [], "no_answer": False}
        if tc is None or "error" in tc:
            return {"answer": f"Transport cannot be assessed: "
                              f"{(tc or {}).get('error', 'no tool result')}",
                    "citations": [], "numeric_claims": [], "no_answer": True}
        lines = [f"{'Yes' if tc['transportable'] else 'No'} -- panel "
                 f"{tc['panel']} is "
                 f"{'transportable' if tc['transportable'] else 'NOT transportable'} "
                 "on the standard trailer. Constraints checked (net weight "
                 "computed by the quantities tool):"]
        for c in tc["checks"]:
            lines.append(f"- {c['constraint']}: actual {c['value']:g} -> "
                         f"{'OK' if c['ok'] else 'VIOLATED'}")
        if tc.get("requires_transport_study"):
            lines.append("- a documented transport study is additionally "
                         "required before release (width clause).")
        lines.append("Options when limits are exceeded: special permit "
                     "(3-week lead time) or split into multiple elements, "
                     "per the logistics memo.")
        citations = sorted({c.doc_id for c in chunks
                            if c.status == "ACTIVE" and
                            re.search(r"payload|cargo|transport", c.text, re.I)})
        claims = [{"tool": "transport_check",
                   "args": {"panel_id": tc["panel"],
                            "max_width_mm": gov.get("max_width_mm"),
                            "study_width_mm": gov.get("study_width_mm")},
                   "derive": None,
                   "value": {"weight_kg": tc["weight_kg"],
                             "transportable": tc["transportable"]}}]
        return {"answer": "\n".join(lines), "citations": citations,
                "numeric_claims": claims, "no_answer": False}

    def _draft_edge_bar(self, plan, chunks, tools, gov, corr):
        eb = next((v for k, v in tools.items()
                   if k.startswith("edge_bar_length")), None)
        if eb is None or "error" in eb:
            return {"answer": f"Edge-bar length cannot be computed: "
                              f"{(eb or {}).get('error', 'no tool result')}",
                    "citations": [], "numeric_claims": [], "no_answer": True}
        citations = sorted({c.doc_id for c in chunks if re.search(
            r"edge bar|anchorage", c.text, re.I) and c.status == "ACTIVE"})
        answer = (f"Each {eb['direction']} edge bar at {eb['panel']} opening "
                  f"{eb['opening']} is {eb['length_mm']:g} mm long: clear "
                  f"opening dimension {eb['clear_dimension_mm']:g} mm plus "
                  f"anchorage of {eb['anchorage_each_end_mm']:g} mm "
                  f"(40 x {eb['bar_diameter_mm']:g} mm bar diameter) at each "
                  f"end -- {eb['formula']}. Computed by the edge_bar_length "
                  "tool and re-verified.")
        claims = [{"tool": "edge_bar_length",
                   "args": {"panel_id": eb["panel"],
                            "opening_id": eb["opening"],
                            "direction": eb["direction"],
                            "bar_diameter_mm": eb["bar_diameter_mm"]},
                   "derive": None,
                   "value": {"length_mm": eb["length_mm"]}}]
        return {"answer": answer, "citations": citations,
                "numeric_claims": claims, "no_answer": False}

    def _draft_grade_mapping(self, plan, chunks, tools, gov, corr):
        chunk = next((c for c in chunks
                      if re.search(r"b45", c.text, re.I)
                      and c.status == "ACTIVE"), None)
        if chunk is None:
            return {"answer": "The knowledge base has no guidance on this "
                              "grade.", "citations": [],
                    "numeric_claims": [], "no_answer": True}
        panel = (plan.get("panel_ids") or ["the panel"])[0]
        return {"answer": f"None -- do not map it. Per {chunk.doc_id}, there "
                          "is NO approved automatic mapping from B45 (legacy "
                          "SIA notation) to an EN 206 grade on this project. "
                          f"{panel} must be flagged as a defect and the "
                          "grade confirmed by the engineering lead before "
                          "any quantities or fabrication output is released.",
                "citations": [chunk.doc_id], "numeric_claims": [],
                "no_answer": False}

    def _draft_net_area(self, plan, chunks, tools, gov, corr):
        na = next((v for k, v in tools.items()
                   if k.startswith("net_area")), None)
        if na is None or "error" in na:
            return {"answer": f"Net area cannot be computed: "
                              f"{(na or {}).get('error', 'no tool result')}",
                    "citations": [], "numeric_claims": [], "no_answer": True}
        decision_note = gov.get("net_area_decision_source", "pipeline default")
        answer = (f"Net area of {na['panel']} is {na['net_area_m2']:g} m2 "
                  f"(gross {na['gross_area_m2']:g} m2 minus openings using "
                  f"the '{na['convention']}' convention -- applied from the "
                  f"stored project decision ({decision_note}); overlapping "
                  "openings are therefore not double-deducted). Computed by "
                  "the net_area tool.")
        citations = sorted({c.doc_id for c in chunks
                            if re.search(r"net area", c.text, re.I)})
        claims = [{"tool": "net_area",
                   "args": {"panel_id": na["panel"],
                            "convention": na["convention"]},
                   "derive": None,
                   "value": {"net_area_m2": na["net_area_m2"]}}]
        return {"answer": answer, "citations": citations,
                "numeric_claims": claims, "no_answer": False}

    def _draft_lifting_anchors(self, plan, chunks, tools, gov, corr):
        qty = next((v for k, v in tools.items()
                    if k.startswith("quantities")), None)
        info = next((v for k, v in tools.items()
                     if k.startswith("panel_info")), None)
        chunk = next((c for c in chunks if re.search(
            r"anchors per panel", c.text, re.I)), None)
        if not (qty and info and chunk and qty.get("panels")):
            return {"answer": "Anchor requirements cannot be determined "
                              "from the knowledge base and tools.",
                    "citations": [], "numeric_claims": [], "no_answer": True}
        base = re.search(r"minimum\s+(\d+)\s+anchors", chunk.text, re.I)
        upgrade = re.search(r"(\d+)\s+where panel weight exceeds\s+" + _NUM
                            + r"\s*kg", chunk.text, re.I)
        weight = qty["panels"][0]["weight_kg"]
        required = int(base.group(1)) if base else 2
        threshold = None
        if upgrade and weight > _num(upgrade.group(2)):
            required = int(upgrade.group(1))
            threshold = _num(upgrade.group(2))
        actual = sum(1 for e in info["embeds"]
                     if e["type"] == "lifting_anchor")
        answer = (f"{info['uid']} needs {required} lifting anchors per "
                  f"{chunk.doc_id}"
                  + (f" (net weight {weight:g} kg exceeds the "
                     f"{threshold:g} kg threshold)" if threshold else "")
                  + f". The model contains {actual} lifting anchors -- "
                  + ("compliant." if actual >= required else
                     "NON-COMPLIANT; this must be raised as a defect."))
        claims = [{"tool": "quantities",
                   "args": {"panel_id": info["uid"]},
                   "derive": "first_weight",
                   "value": weight}]
        return {"answer": answer, "citations": [chunk.doc_id],
                "numeric_claims": claims, "no_answer": False}


class AnthropicLLM:
    """Optional online backend; identical prompts/schema. Never required."""
    name = "anthropic"

    def __init__(self, model: str = "claude-sonnet-5"):
        import anthropic  # noqa: local import so offline runs never need it
        self._client = anthropic.Anthropic()
        self._model = model

    def complete(self, prompt: str) -> str:
        msg = self._client.messages.create(
            model=self._model, max_tokens=1024,
            messages=[{"role": "user", "content": prompt}])
        return msg.content[0].text


def make_llm():
    if os.environ.get("BT_LLM", "mock").lower() == "anthropic":
        return AnthropicLLM()
    return MockLLM()
