"""Knowledge-base loader, governance metadata and clause-level chunking.

Chunking strategy (defended in DECISIONS.md): the corpus documents are
short, clause-structured engineering texts. We chunk at CLAUSE level (S1.,
EB4., CA-07.1, FB-12, list bullets), each chunk carrying its document's
governance metadata (status, precedence category). Clause chunks keep each
retrievable fact atomic, which is what makes a 1,500-token budget workable:
we retrieve the three clauses that matter, not three whole documents.

Governance metadata is parsed from the document headers themselves
(Status: ACTIVE / SUPERSEDED / ARCHIVED / INFORMATIONAL) and the category
from the title, mirroring 00_document_precedence.md:
  1 amendment > 2 spec (current) > 3 company standard > 4 notes/memos
  > 5 legacy/archived; 6 = unrelated admin (never a technical source).
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

STATUS_ACTIVE = "ACTIVE"
STATUS_SUPERSEDED = "SUPERSEDED"
STATUS_ARCHIVED = "ARCHIVED"
STATUS_INFORMATIONAL = "INFORMATIONAL"

CLAUSE_RE = re.compile(
    r"^(S\d+[a-z]?\.|EB\d+\.|CA-\d+\.\d+|FB-\d+:|SC-\d+:|R\d+\b|-\s)")


@dataclass
class Chunk:
    doc_id: str          # e.g. "02_project_spec_rev_B"
    chunk_id: str        # e.g. "02_project_spec_rev_B#3"
    text: str
    status: str
    category: int        # precedence category, 1 = highest
    title: str = ""

    def render(self) -> str:
        return f"[{self.doc_id} | {self.status}] {self.text}"


@dataclass
class Document:
    doc_id: str
    title: str
    status: str
    category: int
    text: str
    chunks: list[Chunk] = field(default_factory=list)


def _parse_status(header: str) -> str:
    up = header.upper()
    if "SUPERSEDED" in up:
        return STATUS_SUPERSEDED
    if "ARCHIVED" in up:
        return STATUS_ARCHIVED
    if "INFORMATIONAL" in up:
        return STATUS_INFORMATIONAL
    return STATUS_ACTIVE


def _parse_category(title: str, doc_id: str) -> int:
    t = (title + " " + doc_id).lower()
    if "unrelated admin" in t or "travel" in t:
        return 6
    if "amendment" in t:
        return 1
    if "specification" in t or "spec" in t:
        return 2
    if "company standard" in t or "cs-r" in t:
        return 3
    if "legacy" in t or "archived" in t:
        return 5
    return 4


def _chunk_document(doc: Document) -> list[Chunk]:
    lines = doc.text.splitlines()
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if current:
                blocks.append(current)
                current = []
            continue
        # a new clause starts a new block; continuation lines are indented
        # or plain prose and stay with the current block
        if CLAUSE_RE.match(stripped) and current:
            blocks.append(current)
            current = [stripped]
        else:
            current.append(stripped)
    if current:
        blocks.append(current)

    chunks = []
    for i, block in enumerate(blocks):
        text = " ".join(block)
        chunks.append(Chunk(doc_id=doc.doc_id,
                            chunk_id=f"{doc.doc_id}#{i}",
                            text=text, status=doc.status,
                            category=doc.category, title=doc.title))
    return chunks


def load_corpus(kb_dir: str) -> list[Document]:
    docs = []
    for fname in sorted(os.listdir(kb_dir)):
        if not fname.endswith(".md"):
            continue
        doc_id = fname[:-3]
        with open(os.path.join(kb_dir, fname), encoding="utf-8") as f:
            text = f.read()
        first_lines = text.splitlines()[:4]
        title = first_lines[0].lstrip("# ").strip() if first_lines else doc_id
        header = " ".join(first_lines)
        doc = Document(doc_id=doc_id, title=title,
                       status=_parse_status(header),
                       category=_parse_category(title, doc_id), text=text)
        doc.chunks = _chunk_document(doc)
        docs.append(doc)
    return docs


def all_chunks(docs: list[Document]) -> list[Chunk]:
    return [c for d in docs for c in d.chunks]
