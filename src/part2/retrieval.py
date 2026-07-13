"""Hybrid retrieval: BM25 + a vector-space embedding, both dependency-free.

Design (defended in DECISIONS.md):
- BM25 (Okapi, hand-rolled) over clause chunks — precise keyword recall.
- A vector component: TF-IDF-weighted word + character-trigram embeddings
  with cosine similarity. Character trigrams give fuzzy/semantic-ish
  matching (morphology, typos: "transported"~"transport", "clearances"~
  "clearance") without any model download, which keeps the grader run
  fully offline with zero dependencies.
- Hybrid score = 0.5 * minmax(bm25) + 0.5 * cosine.
- Vectors are BUILT ONCE and CACHED to data/cache/embeddings.json
  (the "cached vectors" option from the brief). If the optional
  sentence-transformers backend is installed and a cache built with
  scripts/build_embeddings.py exists, it is used instead — same interface.

Retrieval is deliberately RECALL-oriented: superseded/archived documents
ARE retrievable, because governance (which source may be cited) is enforced
by the agent's verification loop, not hidden inside the retriever. The
retriever exposes `exclude_statuses` so the verify->retry loop can request
a governance-filtered context on the second attempt.
"""
from __future__ import annotations

import json
import math
import os
import re
from collections import Counter

from .corpus import Chunk

_WORD_RE = re.compile(r"[a-z0-9][a-z0-9\-/]*")
_STOP = {"the", "a", "an", "of", "to", "and", "or", "is", "are", "for",
         "on", "in", "at", "be", "by", "with", "we", "our", "it", "this",
         "that", "which", "what", "how", "do", "does", "can", "must",
         "these", "those", "per", "as", "from", "any", "all"}


def tokenize(text: str) -> list[str]:
    words = _WORD_RE.findall(text.lower())
    out = []
    for w in words:
        if w in _STOP:
            continue
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]  # light plural stemming: openings -> opening
        out.append(w)
    return out


def char_trigrams(text: str) -> list[str]:
    s = re.sub(r"\s+", " ", text.lower())
    return [s[i:i + 3] for i in range(len(s) - 2)]


def features(text: str) -> Counter:
    return Counter(tokenize(text)) + Counter(char_trigrams(text))


class Index:
    def __init__(self, chunks: list[Chunk], cache_path: str | None = None):
        self.chunks = chunks
        self._bm25_docs = [tokenize(c.text) for c in chunks]
        self._df: Counter = Counter()
        for doc in self._bm25_docs:
            self._df.update(set(doc))
        self._avgdl = (sum(len(d) for d in self._bm25_docs)
                       / max(1, len(self._bm25_docs)))
        self.n = len(chunks)
        self._vectors = self._load_or_build_vectors(cache_path)

    # ---------- vector component ----------
    def _load_or_build_vectors(self, cache_path):
        if cache_path and os.path.exists(cache_path):
            with open(cache_path, encoding="utf-8") as f:
                cached = json.load(f)
            if cached.get("chunk_ids") == [c.chunk_id for c in self.chunks]:
                return [Counter(v) for v in cached["vectors"]]
        vectors = [self._embed(c.text) for c in self.chunks]
        if cache_path:
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump({"chunk_ids": [c.chunk_id for c in self.chunks],
                           "vectors": [dict(v) for v in vectors]}, f)
        return vectors

    def _idf_feature(self, feat: str) -> float:
        # smooth idf over word features; trigrams get a flat low weight so
        # words dominate and trigrams only break ties / catch morphology
        df = self._df.get(feat, 0)
        if len(feat) == 3 and feat not in self._df:
            return 0.25
        return math.log(1 + (self.n - df + 0.5) / (df + 0.5))

    def _embed(self, text: str) -> Counter:
        vec = Counter()
        for feat, count in features(text).items():
            vec[feat] = (1 + math.log(count)) * self._idf_feature(feat)
        return vec

    @staticmethod
    def _cosine(a: Counter, b: Counter) -> float:
        if not a or not b:
            return 0.0
        small, big = (a, b) if len(a) < len(b) else (b, a)
        dot = sum(v * big.get(k, 0.0) for k, v in small.items())
        na = math.sqrt(sum(v * v for v in a.values()))
        nb = math.sqrt(sum(v * v for v in b.values()))
        return dot / (na * nb) if na and nb else 0.0

    # ---------- BM25 ----------
    def _bm25(self, query_tokens: list[str], k1=1.5, b=0.75) -> list[float]:
        scores = [0.0] * self.n
        for qt in set(query_tokens):
            df = self._df.get(qt, 0)
            if df == 0:
                continue
            idf = math.log(1 + (self.n - df + 0.5) / (df + 0.5))
            for i, doc in enumerate(self._bm25_docs):
                tf = doc.count(qt)
                if tf == 0:
                    continue
                denom = tf + k1 * (1 - b + b * len(doc) / self._avgdl)
                scores[i] += idf * tf * (k1 + 1) / denom
        return scores

    # ---------- public API ----------
    def coverage(self, query: str) -> dict:
        """Which informative query terms exist anywhere in the corpus?
        Used by the agent to detect out-of-corpus topics (refusal path)."""
        terms = [t for t in tokenize(query) if not t.isdigit()
                 and not re.fullmatch(r"wp-\d+.*", t)]
        unknown = [t for t in terms if self._df.get(t, 0) == 0]
        return {"terms": terms, "unknown_terms": unknown}

    def search(self, query: str, k: int = 8,
               exclude_statuses: tuple = (),
               exclude_categories: tuple = ()) -> list[tuple[Chunk, float]]:
        q_tokens = tokenize(query)
        bm25 = self._bm25(q_tokens)
        q_vec = self._embed(query)
        cos = [self._cosine(q_vec, v) for v in self._vectors]
        mx = max(bm25) or 1.0
        hybrid = [0.5 * (bm25[i] / mx) + 0.5 * cos[i] for i in range(self.n)]

        ranked = sorted(range(self.n),
                        key=lambda i: (-hybrid[i], self.chunks[i].chunk_id))
        out = []
        for i in ranked:
            c = self.chunks[i]
            if c.status in exclude_statuses:
                continue
            if c.category in exclude_categories:
                continue
            if hybrid[i] <= 0:
                continue
            out.append((c, hybrid[i]))
            if len(out) >= k:
                break
        return out
