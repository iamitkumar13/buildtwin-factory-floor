"""Part 2: retrieval, budget enforcement, verification loop, refusal,
memory isolation. Uses a throwaway trace dir per test class."""
import os
import shutil
import tempfile
import unittest

from src.part2.agent import Session
from src.part2.corpus import all_chunks, load_corpus
from src.part2.retrieval import Index
from src.part2.tokens import (ContextBudgetExceeded, assert_within_budget,
                              pack_chunks)

from .helpers import ROOT


def new_session(tmp, sid="t"):
    return Session(ROOT, session_id=sid, trace_dir=tmp)


class TestRetrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = load_corpus(os.path.join(ROOT, "data", "kb"))
        cls.index = Index(all_chunks(cls.docs))

    def test_cover_query_surfaces_both_spec_revisions(self):
        docs = {c.doc_id for c, _ in
                self.index.search("concrete cover to reinforcement", k=8)}
        self.assertIn("02_project_spec_rev_B", docs)
        self.assertIn("01_project_spec_rev_A", docs,
                      "retrieval is recall-oriented; governance is "
                      "enforced by the verify loop, not the retriever")

    def test_exclude_superseded_filter(self):
        docs = {c.doc_id for c, _ in
                self.index.search("concrete cover to reinforcement", k=8,
                                  exclude_statuses=("SUPERSEDED",))}
        self.assertNotIn("01_project_spec_rev_A", docs)

    def test_out_of_corpus_terms_detected(self):
        cov = self.index.coverage("What is the fire rating requirement?")
        self.assertIn("fire", cov["unknown_terms"])
        self.assertIn("rating", cov["unknown_terms"])


class TestBudget(unittest.TestCase):
    def test_budget_assertion_raises(self):
        with self.assertRaises(ContextBudgetExceeded):
            assert_within_budget("x" * (1501 * 4))
        self.assertEqual(assert_within_budget("abcd" * 100), 100)

    def test_pack_chunks_respects_budget(self):
        class C:
            def __init__(self, n):
                self.text = "y" * n

            def render(self):
                return self.text
        kept = pack_chunks([C(4000), C(4000), C(4000)], budget=1500)
        total = sum(len(c.render()) for c in kept) / 4
        self.assertLessEqual(total, 1500)
        self.assertEqual(len(kept), 1)


class TestAgentBehaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_verification_loop_fires_and_corrects_supersession(self):
        s = new_session(self.tmp, "loop")
        r = s.ask("What concrete cover applies to reinforcement?", "q_cover")
        self.assertTrue(r["verified"])
        self.assertGreaterEqual(r["loops"], 1,
                                "verify->retrieve loop must fire")
        self.assertIn("30 mm", r["answer"])
        self.assertIn("02_project_spec_rev_B", r["citations"])

    def test_refusal_on_out_of_corpus_topic(self):
        s = new_session(self.tmp, "refusal")
        r = s.ask("What is the acoustic insulation class for these panels?",
                  "q_acoustic")
        self.assertTrue(r["no_answer"])
        self.assertEqual(r["citations"], [])

    def test_numbers_come_from_tools_and_verify(self):
        s = new_session(self.tmp, "tools")
        r = s.ask("Per the edge-bar standard, how long is each vertical "
                  "edge bar at WP-101's window?", "q_bar")
        self.assertIn("1960", r["answer"])
        tool_calls = [e for e in r["trace"].events
                      if e["type"] == "tool_call"
                      and e["tool"] == "edge_bar_length"]
        self.assertGreaterEqual(len(tool_calls), 2,
                                "draft-input call plus verify re-run")

    def test_memory_decision_survives_without_raw_history(self):
        s = new_session(self.tmp, "memory")
        s.ask("For this project we decide: net area is computed with the "
              "UNION of overlapping openings, not the simple sum. "
              "Remember this as a project decision.", "m1")
        s.ask("What cover applies to reinforcement?", "m2")  # filler turn
        r = s.ask("Given our net-area decision, what is the net area of "
                  "WP-103?", "m3")
        self.assertIn("7.86", r["answer"])
        self.assertIn("union", r["answer"])
        for e in r["trace"].events:
            if e["type"] == "llm_call":
                self.assertNotIn("Remember this", e["prompt"],
                                 "raw turn-1 text must not be injected")
                self.assertLessEqual(e["retrieved_context_tokens"], 1500)

    def test_anaphora_resolved_from_previous_turn(self):
        s = new_session(self.tmp, "anaphora")
        s.ask("What is the governing minimum opening edge clearance for "
              "panel WP-101, and which document sets it?", "a1")
        r = s.ask("And for WP-109?", "a2")
        self.assertIn("150 mm", r["answer"])
        self.assertIn("03_customer_amendment_CA07", r["citations"])


if __name__ == "__main__":
    unittest.main()
