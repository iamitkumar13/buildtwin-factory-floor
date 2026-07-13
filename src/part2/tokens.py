"""Token accounting and the hard retrieved-context budget.

The budget from the brief: at most 1,500 tokens of retrieved context per
LLM call, asserted in code. Without a provider tokenizer we use the
standard ~4 chars/token estimate, which over-counts English prose slightly
(i.e. errs on the safe side). The assertion is a real raise, not a log line.
"""
from __future__ import annotations

import math

RETRIEVED_CONTEXT_BUDGET_TOKENS = 1500


class ContextBudgetExceeded(RuntimeError):
    pass


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


def assert_within_budget(retrieved_text: str,
                         budget: int = RETRIEVED_CONTEXT_BUDGET_TOKENS) -> int:
    n = estimate_tokens(retrieved_text)
    if n > budget:
        raise ContextBudgetExceeded(
            f"retrieved context is {n} tokens, budget is {budget}")
    return n


def pack_chunks(chunks: list, budget: int = RETRIEVED_CONTEXT_BUDGET_TOKENS,
                render=lambda c: c.render()) -> list:
    """Greedy pack in rank order until the budget is full. Returns the kept
    chunks; the total is asserted again by the caller before the LLM call."""
    kept, used = [], 0
    for c in chunks:
        t = estimate_tokens(render(c))
        if used + t > budget:
            continue  # skip this chunk, try the next (smaller) one
        kept.append(c)
        used += t
    return kept
