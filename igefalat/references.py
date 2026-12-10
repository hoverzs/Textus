"""Hungarian pericope references as used in IgeFalatok file names.

Examples: ``1Móz 1,1-4.(5-)26-31;2,1-4a.``, ``Rm 9,(14-)15-16(-18).``,
``1Jn 2,1-2[-6].``, ``1Móz 12,1-4a[b].``, ``Jób 14``.

Two readings are produced:
* **core**  – bracketed optional parts dropped (``(5-)26-31`` -> ``26-31``)
* **full**  – optional parts included (``(5-)26-31`` -> ``5-31``)

Each reading is a list of contiguous spans; book resolution and validation
reuse ``textus_kb.canonical_reference`` so canonical strings match the rest
of Textus (e.g. ``Gen.1.26-31``). Verse part letters (4a, 21b) are kept in
``partial`` but spans are verse-granular.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from textus_kb.canonical_reference import (
    CanonicalReference,
    CanonicalReferenceError,
    _build,
    _resolve_book_token,
)
from textus_kb.books import OSIS_BY_ID

# Abbreviations used in the collection that Textus does not know yet.
BOOK_ALIASES = {"Rm": "Róm", "Jk": "Jak", "1Thessz": "1Thess", "2Thessz": "2Thess"}
WHOLE_CHAPTER_END = 999  # sentinel verse for whole-chapter references


@dataclass
class ParsedReference:
    raw: str
    book_id: str
    core: list[CanonicalReference]
    full: list[CanonicalReference]
    whole_chapter: bool = False
    partial_verses: bool = False
    has_optional: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def envelope(self) -> CanonicalReference:
        spans = self.full or self.core
        first, last = spans[0], max(spans, key=lambda r: (r.end_chapter, r.end_verse))
        return _build(self.book_id, first.start_chapter, first.start_verse, last.end_chapter, last.end_verse)

    def label(self, which: str = "core") -> str:
        return ";".join(r.canonical_string() for r in (self.core if which == "core" else self.full))


def _resolve_book(token: str) -> str:
    return _resolve_book_token(BOOK_ALIASES.get(token, token))


_INNERMOST = re.compile(r"[\(\[\{][^\(\)\[\]\{\}]*[\)\]\}]")


def _strip_optional(spec: str) -> str:
    """Core reading: drop (possibly nested) bracketed optional parts."""
    out = spec
    while _INNERMOST.search(out):
        out = _INNERMOST.sub("", out)
    out = re.sub(r"[\(\)\[\]\{\}]", "", out)
    out = re.sub(r"-(?=[.;]|$)", "", out)  # dangling '-' left by '1-2[-6]'
    out = re.sub(r"(?<=[,.;])-", "", out)  # dangling '-' left by '(5-)'
    out = re.sub(r"\.{2,}", ".", out).strip(". ")
    return out


def _include_optional(spec: str) -> str:
    out = re.sub(r"[\(\)\[\]\{\}]", "", spec)
    out = re.sub(r"\.-", "-", out)  # '12.[-18.]19' -> '12-18.19'
    return re.sub(r"-{2,}", "-", out).strip(". ")


def _collapse_chain(item: str) -> str:
    """``14-15-16-18`` -> ``14-18``; ``12,31-13,1-13`` -> ``12,31-13,13``;
    ``4-10a-b`` -> ``4-10b`` (chains appear once optional parts are included)."""
    parts = item.split("-")
    if len(parts) <= 2:
        return item
    end_chapter = None
    for part in parts[1:]:
        if "," in part:
            end_chapter = part.split(",")[0]
    final = parts[-1]
    if re.fullmatch(r"[a-e]+", final):
        final = re.sub(r"[a-e]+$", "", parts[-2].split(",")[-1]) + final
    if "," not in final and end_chapter:
        final = f"{end_chapter},{final}"
    return parts[0] + "-" + final


_ITEM = re.compile(r"^(?:(\d+),)?(\d+)([a-e]*)(?:-(?:(\d+),)?(\d+)([a-e]*))?$")


def _parse_spec(book_id: str, spec: str) -> tuple[list[tuple[int, int, int, int]], bool, bool]:
    """Parse ``1,1-4.26-31;2,1-4a`` style text into (c1, v1, c2, v2) spans."""
    single = OSIS_BY_ID[book_id].single_chapter
    spans: list[tuple[int, int, int, int]] = []
    partial = False
    whole = False
    spec = spec.replace("–", "-").replace("—", "-").replace(" ", "")
    spec = re.sub(r"(\d)[a-e]+(?=[a-e]*\d)", r"\1", spec)  # '4ab' style leftovers
    spec = re.sub(r"kk?$", "", spec)
    for group in filter(None, spec.split(";")):
        group = group.strip(".")
        if re.fullmatch(r"\d+", group) and not single:
            c = int(group)
            spans.append((c, 1, c, WHOLE_CHAPTER_END))
            whole = True
            continue
        if re.fullmatch(r"\d+-\d+", group) and not single and "," not in group:
            c1, c2 = map(int, group.split("-"))
            spans.append((c1, 1, c2, WHOLE_CHAPTER_END))
            whole = True
            continue
        chapter = 1 if single else None
        if single and "," in group:
            group = group.split(",", 1)[1] if group.split(",", 1)[0] == "1" else group
        for item in filter(None, group.split(".")):
            item = _collapse_chain(item)
            m = _ITEM.match(item)
            if not m:
                raise CanonicalReferenceError(f"Cannot parse verse item {item!r}")
            c1, v1, s1, c2, v2, s2 = m.groups()
            if c1:
                chapter = int(c1)
            if chapter is None:
                raise CanonicalReferenceError(f"Missing chapter before {item!r}")
            start_c, start_v = chapter, int(v1)
            if c2:
                chapter = int(c2)
            end_c, end_v = chapter, int(v2) if v2 else int(v1)
            partial = partial or bool(s1 or s2)
            spans.append((start_c, start_v, end_c, end_v))
    return _merge(spans), partial, whole


def _merge(spans: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    spans = sorted(set(spans))
    out: list[list[int]] = []
    for s in spans:
        if out and (s[0], s[1]) <= (out[-1][2], out[-1][3] + 1):
            if (s[2], s[3]) > (out[-1][2], out[-1][3]):
                out[-1][2], out[-1][3] = s[2], s[3]
        else:
            out.append(list(s))
    return [tuple(x) for x in out]


def parse_reference(raw: str) -> ParsedReference:
    text = raw.strip().rstrip(".").strip()
    m = re.match(r"^(\d?\s?[^\d\s,]+)\s*(.+)$", text)
    if not m:
        raise CanonicalReferenceError(f"No book/spec in {raw!r}")
    book_id = _resolve_book(m.group(1).replace(" ", ""))
    spec = m.group(2)
    has_optional = bool(re.search(r"[\(\[\{]", spec))
    core_spans, partial, whole = _parse_spec(book_id, _strip_optional(spec))
    full_spans, _, _ = _parse_spec(book_id, _include_optional(spec)) if has_optional else (core_spans, 0, 0)
    to_refs = lambda spans: [_build(book_id, *s) for s in spans]  # noqa: E731
    return ParsedReference(
        raw=raw,
        book_id=book_id,
        core=to_refs(core_spans),
        full=to_refs(full_spans),
        whole_chapter=whole,
        partial_verses=partial,
        has_optional=has_optional,
    )
