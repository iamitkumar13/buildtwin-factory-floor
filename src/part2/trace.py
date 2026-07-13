"""Trace logging: every LLM call's assembled context and every tool call,
written to traces/ as JSON. Graders read these files."""
from __future__ import annotations

import json
import os
import time


class Trace:
    def __init__(self, question_id: str, question: str):
        self.question_id = question_id
        self.question = question
        self.events: list[dict] = []
        self.started = time.strftime("%Y-%m-%dT%H:%M:%S")

    def _event(self, etype: str, **payload) -> None:
        self.events.append({"seq": len(self.events), "type": etype, **payload})

    def llm_call(self, node: str, prompt: str, retrieved_context: str,
                 retrieved_tokens: int, response: str, backend: str) -> None:
        self._event("llm_call", node=node, backend=backend,
                    retrieved_context=retrieved_context,
                    retrieved_context_tokens=retrieved_tokens,
                    budget_tokens=1500,
                    prompt=prompt, response=response)

    def tool_call(self, name: str, args: dict, result) -> None:
        self._event("tool_call", tool=name, args=args, result=result)

    def verify(self, ok: bool, failures: list, attempt: int) -> None:
        self._event("verify", ok=ok, failures=failures, attempt=attempt)

    def loop(self, reason: str, attempt: int, corrections: list) -> None:
        self._event("loop_back", reason=reason, next_attempt=attempt,
                    corrections=corrections)

    def final(self, answer: str, citations: list, verified: bool) -> None:
        self._event("final_answer", answer=answer, citations=citations,
                    verified=verified)

    def loop_count(self) -> int:
        return sum(1 for e in self.events if e["type"] == "loop_back")

    def write(self, trace_dir: str) -> str:
        os.makedirs(trace_dir, exist_ok=True)
        path = os.path.join(trace_dir, f"{self.question_id}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"question_id": self.question_id,
                       "question": self.question,
                       "started": self.started,
                       "events": self.events}, f, indent=2)
        return path
