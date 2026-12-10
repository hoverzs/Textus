"""Passage lookup over the IgeFalatok homiletical-aid artifact (read-only, no AI).

``find_aids("Lk 15,11–32")`` returns the aids whose own textus matches the
query: exact span matches first, then overlapping textuses ranked by how much
of the two spans coincide. Every match carries the aid's original textus
label so the UI can show which passage the aid was written for.

The loaded index is cached per (path, mtime, size): one SQLite read per
process, refreshed automatically when the artifact file is replaced.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path

from textus_kb.books import RUF_TO_OSIS

OPEN_END = 999  # "whole chapter" / unknown end verse
_MAX_OVERLAPS = 5


@dataclass(frozen=True)
class Span:
    book_id: str
    start: tuple[int, int]
    end: tuple[int, int]

    def verses(self) -> int:
        """Approximate verse count (chapters weighted as 1000 verses apart)."""
        return _pos(self.end) - _pos(self.start) + 1


@dataclass(frozen=True)
class AidSource:
    tag: str
    source_type: str  # own | literature
    label: str
    source_url: str | None


@dataclass(frozen=True)
class AidRecord:
    aid_id: str
    reference_label: str
    status: str
    markdown: str
    spans: tuple[Span, ...]
    sources: tuple[AidSource, ...] = field(default=())
    warnings: tuple[str, ...] = field(default=())

    @property
    def body(self) -> str:
        """Aid text without the generated title line and source list."""
        text = self.markdown.split("\n## Források", 1)[0]
        return re.sub(r"\A#\s[^\n]*\n+", "", text).strip()

    @property
    def sources_markdown(self) -> str:
        parts = self.markdown.split("\n## Források", 1)
        return parts[1].split("\n", 1)[1].strip() if len(parts) == 2 and "\n" in parts[1] else ""


@dataclass(frozen=True)
class AidMatch:
    aid: AidRecord
    kind: str  # exact | overlap
    score: float


def _pos(cv: tuple[int, int]) -> int:
    return cv[0] * 1000 + cv[1]


def parse_query(passage: str | None) -> Span | None:
    """Hungarian user reference -> span (tolerant input: ld. `bible_reference_input`)."""
    raw = re.sub(r"[\[\]()]", "", str(passage or "")).strip()  # optional-verse brackets: 1Kor 1,[26-]27-31
    if not raw:
        return None
    try:
        from biblical_passage_refs import passage_span

        span = passage_span(raw)
    except Exception:  # noqa: BLE001 - unparsable input is simply "no query"
        return None
    if span is None:
        return None
    book_id = RUF_TO_OSIS.get(span.book_code.upper())
    if not book_id:
        return None
    return Span(book_id, (span.start_chapter, span.start_verse), (span.end_chapter, span.end_verse))


def _overlap_score(a: Span, b: Span) -> float:
    if a.book_id != b.book_id:
        return 0.0
    lo, hi = max(_pos(a.start), _pos(b.start)), min(_pos(a.end), _pos(b.end))
    if lo > hi:
        return 0.0
    inter = hi - lo + 1
    return inter / (a.verses() + b.verses() - inter)


def _is_exact(a: Span, b: Span) -> bool:
    """Same span; a whole-chapter query is exact only for a whole-chapter aid of that chapter."""
    return a.book_id == b.book_id and a.start == b.start and a.end == b.end


class IgefalatRepository:
    def __init__(self, records: list[AidRecord]):
        self.records = records
        self._by_book: dict[str, list[AidRecord]] = {}
        for rec in records:
            for book in {s.book_id for s in rec.spans}:
                self._by_book.setdefault(book, []).append(rec)

    @classmethod
    def load(cls, path: Path) -> IgefalatRepository:
        conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
        try:
            spans: dict[str, list[Span]] = {}
            for aid_id, book, sc, sv, ec, ev in conn.execute(
                    "SELECT aid_id, book_id, start_chapter, start_verse, end_chapter, end_verse "
                    "FROM aid_passages ORDER BY aid_id, seq"):
                spans.setdefault(aid_id, []).append(Span(book, (sc, sv or 1), (ec or sc, ev or OPEN_END)))
            sources: dict[str, list[AidSource]] = {}
            for aid_id, tag, stype, label, url in conn.execute(
                    "SELECT aid_id, tag, source_type, label, source_url FROM aid_sources ORDER BY aid_id, tag"):
                sources.setdefault(aid_id, []).append(AidSource(tag, stype, label, url))
            records = [
                AidRecord(aid_id, label, status, markdown, tuple(spans.get(aid_id, ())),
                          tuple(sources.get(aid_id, ())), tuple(json.loads(warnings or "[]")))
                for aid_id, label, status, markdown, warnings in conn.execute(
                    "SELECT aid_id, reference_label, status, markdown, warnings FROM aids "
                    "WHERE status IN ('ok', 'flagged') AND markdown IS NOT NULL ORDER BY aid_id")
            ]
        finally:
            conn.close()
        return cls(records)

    def find(self, passage: str | None, *, max_overlaps: int = _MAX_OVERLAPS) -> list[AidMatch]:
        query = parse_query(passage)
        if query is None:
            return []
        exact, overlap = [], []
        for rec in self._by_book.get(query.book_id, []):
            if any(_is_exact(query, s) for s in rec.spans):
                exact.append(AidMatch(rec, "exact", 1.0))
                continue
            score = max((_overlap_score(query, s) for s in rec.spans), default=0.0)
            if score > 0:
                overlap.append(AidMatch(rec, "overlap", round(score, 4)))
        key = lambda m: (-m.score, m.aid.spans[0].start if m.aid.spans else (0, 0), m.aid.aid_id)  # noqa: E731
        return sorted(exact, key=key) + sorted(overlap, key=key)[:max_overlaps]


_CACHE: dict[tuple, IgefalatRepository] = {}
_LOCK = threading.Lock()


def get_repository(path: str | Path) -> IgefalatRepository:
    p = Path(path)
    st = p.stat()
    key = (str(p.resolve()), st.st_mtime_ns, st.st_size)
    with _LOCK:
        repo = _CACHE.get(key)
        if repo is None:
            _CACHE.clear()
            repo = _CACHE[key] = IgefalatRepository.load(p)
        return repo


def find_aids(passage: str | None, path: str | Path) -> list[AidMatch]:
    return get_repository(path).find(passage)


__all__ = ["AidMatch", "AidRecord", "AidSource", "IgefalatRepository", "Span", "find_aids", "get_repository",
           "parse_query"]
