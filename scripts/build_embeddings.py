"""OPTIONAL: build a sentence-transformers embedding cache for the retriever.

The graded run does NOT need this — the default retriever uses a
dependency-free BM25 + TF-IDF/char-trigram hybrid with its own on-disk
cache. If you want dense semantic vectors instead, run:

    pip install sentence-transformers
    python scripts/build_embeddings.py

and set BT_EMBEDDINGS=st when running. Documented as a trade-off in
DECISIONS.md: we chose the zero-dependency default so a reviewer can run
everything offline in under five minutes with no downloads.
"""
import json
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(
    os.path.abspath(__file__)), ".."))
sys.path.insert(0, ROOT)

from src.part2.corpus import all_chunks, load_corpus  # noqa: E402


def main() -> None:
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError:
        raise SystemExit("sentence-transformers is not installed; the "
                         "default retriever does not need it. See docstring.")
    chunks = all_chunks(load_corpus(os.path.join(ROOT, "data", "kb")))
    model = SentenceTransformer("all-MiniLM-L6-v2")
    vectors = model.encode([c.text for c in chunks]).tolist()
    out = os.path.join(ROOT, "data", "cache", "st_embeddings.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"model": "all-MiniLM-L6-v2",
                   "chunk_ids": [c.chunk_id for c in chunks],
                   "vectors": vectors}, f)
    print(f"cached {len(vectors)} vectors -> {out}")


if __name__ == "__main__":
    main()
