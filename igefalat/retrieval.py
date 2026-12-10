"""Textus-based lookup over the local IgeFalatok database.

A *textus group* is the set of documents whose core pericope is the same or
nearly the same (verse-set Jaccard >= ``MERGE_JACCARD``). Inside a group a
``limitált`` re-save is dropped when its full sibling (same title) is present,
and ``Textus-SWORD`` documents (Bible texts + English PD notes only) are kept
apart from the aid documents.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from igefalat import DB_PATH
from igefalat.references import WHOLE_CHAPTER_END, parse_reference
from textus_kb.canonical_reference import CanonicalReference

MERGE_JACCARD = 0.8


def connect_ro(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _verse_set(spans) -> set[tuple[int, int]]:
    """(chapter, verse) set of spans; cross-chapter spans use an upper bound of 200 verses."""
    out: set[tuple[int, int]] = set()
    for sc, sv, ec, ev in spans:
        for c in range(sc, ec + 1):
            first = sv if c == sc else 1
            last = ev if c == ec else 200
            last = min(last, 200) if last == WHOLE_CHAPTER_END else last
            out.update((c, v) for v in range(first, last + 1))
    return out


def _query_spans(query: str) -> tuple[str, list[tuple[int, int, int, int]]]:
    try:
        ref = parse_reference(query)
        return ref.book_id, [(r.start_chapter, r.start_verse, r.end_chapter, r.end_verse) for r in ref.core]
    except Exception:
        r = CanonicalReference.parse(query)
        return r.book_id, [(r.start_chapter, r.start_verse, r.end_chapter, r.end_verse)]


@dataclass
class TextusGroup:
    book_id: str
    reference_core: str
    documents: list[dict]  # aid documents, best first
    dropped: list[dict] = field(default_factory=list)  # limitált duplicates
    sword: list[dict] = field(default_factory=list)  # Textus-SWORD companions
    overlap: float = 1.0

    @property
    def doc_ids(self) -> list[str]:
        return [d["doc_id"] for d in self.documents]


def _doc_spans(conn: sqlite3.Connection, doc_ids: list[str]) -> dict[str, list[tuple]]:
    out: dict[str, list[tuple]] = {d: [] for d in doc_ids}
    marks = ",".join("?" * len(doc_ids))
    for r in conn.execute(
        f"SELECT doc_id, start_chapter, start_verse, end_chapter, end_verse FROM passages "
        f"WHERE reading = 'core' AND doc_id IN ({marks}) ORDER BY doc_id, seq", doc_ids):
        out[r[0]].append(tuple(r[1:]))
    return out


def _partition(docs: list[dict]) -> TextusGroup:
    sword = [d for d in docs if "Textus-SWORD" in (d["variant"] or "")]
    rest = [d for d in docs if d not in sword]
    full_titles = {(d["title"] or "").strip() for d in rest if "limitált" not in (d["variant"] or "")}
    dropped = [d for d in rest if "limitált" in (d["variant"] or "") and (d["title"] or "").strip() in full_titles]
    kept = [d for d in rest if d not in dropped]
    kept.sort(key=lambda d: (-(d["words_own"] or 0), d["doc_key"]))
    head = kept[0] if kept else (sword[0] if sword else docs[0])
    return TextusGroup(head["book_id"], head["reference_core"], kept, dropped, sword)


def find_textus(query: str, conn: sqlite3.Connection | None = None) -> list[TextusGroup]:
    """Groups overlapping the query, best overlap first."""
    own_conn = conn is None
    conn = conn or connect_ro()
    try:
        book_id, spans = _query_spans(query)
        qset = _verse_set(spans)
        rows = [dict(r) for r in conn.execute(
            "SELECT doc_id, doc_key, reference_raw, reference_core, reference_full, book_id, title, occasion, "
            "variant, sent_date, words_own, source_url, status FROM documents "
            "WHERE book_id = ? AND status != 'error'", (book_id,))]
        if not rows:
            return []
        spans_by_doc = _doc_spans(conn, [r["doc_id"] for r in rows])
        scored = []
        for r in rows:
            dset = _verse_set(spans_by_doc[r["doc_id"]])
            inter = len(qset & dset)
            if inter:
                r["_set"] = dset
                r["_overlap"] = inter / len(qset | dset)
                scored.append(r)
        groups = cluster(scored)
        for g in groups:
            g.overlap = max(d["_overlap"] for d in g.documents + g.sword + g.dropped)
        return sorted(groups, key=lambda g: -g.overlap)
    finally:
        if own_conn:
            conn.close()


def cluster(docs: list[dict]) -> list[TextusGroup]:
    """Union-find on verse-set Jaccard >= MERGE_JACCARD (docs need a ``_set``)."""
    parent = list(range(len(docs)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(docs)):
        for j in range(i + 1, len(docs)):
            a, b = docs[i]["_set"], docs[j]["_set"]
            if docs[i]["book_id"] == docs[j]["book_id"] and len(a & b) / len(a | b) >= MERGE_JACCARD:
                parent[root(i)] = root(j)
    buckets: dict[int, list[dict]] = {}
    for i, d in enumerate(docs):
        buckets.setdefault(root(i), []).append(d)
    return [_partition(b) for b in buckets.values()]


def all_groups(conn: sqlite3.Connection | None = None) -> list[TextusGroup]:
    own_conn = conn is None
    conn = conn or connect_ro()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT doc_id, doc_key, reference_raw, reference_core, reference_full, book_id, title, occasion, "
            "variant, sent_date, words_own, source_url, status FROM documents WHERE status != 'error'")]
        spans = _doc_spans(conn, [r["doc_id"] for r in rows])
        by_book: dict[str, list[dict]] = {}
        for r in rows:
            r["_set"] = _verse_set(spans[r["doc_id"]])
            by_book.setdefault(r["book_id"], []).append(r)
        return [g for docs in by_book.values() for g in cluster(docs)]
    finally:
        if own_conn:
            conn.close()
