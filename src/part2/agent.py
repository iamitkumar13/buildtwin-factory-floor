"""Session wrapper: wires corpus, index, tools, LLM, memory and graph
together and writes one trace file per question."""
from __future__ import annotations

import os

from .corpus import all_chunks, load_corpus
from .graph import AgentGraph
from .llm import make_llm
from .memory import DecisionStore
from .retrieval import Index
from .tools import ToolBox


class Session:
    def __init__(self, root: str, session_id: str = "session",
                 trace_dir: str | None = None, llm=None):
        self.root = root
        kb_dir = os.path.join(root, "data", "kb")
        dataset = os.path.join(root, "data", "bt_eval_dataset_panels.json")
        cache = os.path.join(root, "data", "cache", "embeddings.json")
        self.documents = load_corpus(kb_dir)
        self.index = Index(all_chunks(self.documents), cache_path=cache)
        self.toolbox = ToolBox(dataset)
        self.trace_dir = trace_dir or os.path.join(root, "traces")
        self.memory = DecisionStore(
            os.path.join(self.trace_dir, f"{session_id}_memory.json"))
        self.graph = AgentGraph(self.index, self.toolbox, llm or make_llm(),
                                self.memory, self.documents)
        self.history: list[dict] = []  # raw chat history: kept, NOT injected

    def ask(self, question: str, question_id: str) -> dict:
        result = self.graph.run(question, question_id)
        self.history.append({"question": question,
                             "answer": result["answer"]})
        result["trace_path"] = result["trace"].write(self.trace_dir)
        return result
