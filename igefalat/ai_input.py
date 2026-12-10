"""Compact, source-tagged AI input for one textus group.

Only selected units travel to the model, never whole documents:
* Szakács's own units (``origin='own'``), trimmed per kind, tagged ``SZn``;
* the most relevant third-party commentary paragraphs, at most one excerpt per
  source work, tagged ``Fn``. ``blocked`` (Magassy) and ``needs_review`` units
  and Bible-translation texts are never sent.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field

from igefalat.retrieval import TextusGroup, _verse_set, _doc_spans

OWN_BUDGET_WORDS = 1900
SOURCE_BUDGET_WORDS = 1500
MAX_SOURCES = 8
PER_SOURCE_WORDS = 220
MAX_ENGLISH_SOURCES = 1

OWN_KIND_ORDER = ["outline", "outline_notes", "introduction", "other_thoughts", "archive", "letter_intro"]
OWN_KIND_LABEL = {
    "outline": "vázlatkísérlet", "outline_notes": "magyarázat a vázlathoz", "introduction": "bevezető gondolatok",
    "other_thoughts": "egyéb gondolatok", "archive": "korábbi igehirdetés / előkészítő (archívum)",
    "letter_intro": "kísérőlevél",
}
OWN_KIND_SHARE = {"outline": 0.12, "outline_notes": 0.45, "introduction": 0.12, "other_thoughts": 0.15,
                  "archive": 0.2, "letter_intro": 0.1}
_STOP = set("""akkor amely amelyek amikor annak anélkül azonban azért azzal csak egész egyik ezért ebben
ennek erre hogy hanem hiszen illetve inkább itt kell lehet mert meg mely mint mintegy minden most nagyon
nekünk nincs pedig persze sincs szerint talán tehát vagy valami vannak volt voltak éppen őket által""".split())


@dataclass
class Excerpt:
    tag: str
    kind: str
    label: str
    text: str
    words: int
    meta: dict = field(default_factory=dict)


@dataclass
class AidInput:
    group: TextusGroup
    reference_label: str
    own: list[Excerpt]
    sources: list[Excerpt]

    @property
    def excerpts(self) -> dict[str, Excerpt]:
        return {e.tag: e for e in self.own + self.sources}

    def render(self) -> str:
        lines = [f"TEXTUS: {self.reference_label} ({self.group.reference_core})", "",
                 "A) SZAKÁCS TAMÁS SAJÁT ANYAGAI"]
        for e in self.own:
            lines += [f"[{e.tag}] {e.label}", e.text, ""]
        lines.append("B) SZAKIRODALMI KIVONATOK (rövidített, belső feldolgozásra)")
        for e in self.sources:
            lines += [f"[{e.tag}] {e.label}", e.text, ""]
        return "\n".join(lines).strip()

    def stats(self) -> dict:
        return {
            "documents": len(self.group.documents), "dropped_limitalt": len(self.group.dropped),
            "own_excerpts": len(self.own), "own_words": sum(e.words for e in self.own),
            "source_excerpts": len(self.sources), "source_words": sum(e.words for e in self.sources),
            "input_chars": len(self.render()),
        }


def _words(text: str) -> int:
    return len(re.findall(r"\w+", text))


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n+", text) if p.strip()]


def _trim(paragraphs: list[str], budget: int) -> str:
    out, used = [], 0
    for p in paragraphs:
        n = _words(p)
        if used + n > budget:
            if not out and budget > 40:  # first paragraph longer than the budget: cut at word level
                out.append(" ".join(p.split()[:budget]) + " …")
            elif out:
                out.append("…")
            break
        out.append(p)
        used += n
    return "\n".join(out)


def _keywords(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-záéíóöőúüű]{5,}", text.lower()) if w not in _STOP}


def _verse_hits(paragraph: str, chapters: set[int], verses: set[tuple[int, int]]) -> int:
    hits = 0
    for c, v1, v2 in re.findall(r"\b(\d{1,3})\s?[,:]\s?(\d{1,3})(?:\s?[-–]\s?(\d{1,3}))?", paragraph):
        c, v1 = int(c), int(v1)
        rng = range(v1, int(v2) + 1) if v2 else [v1]
        if c in chapters and any((c, v) in verses for v in rng):
            hits += 1
    m = re.match(r"^(\d{1,3})\.?\s", paragraph)  # 'v. 16. ...' style verse heads
    if m and any(v == int(m.group(1)) for _, v in verses):
        hits += 1
    return hits


def _doc_label(doc: dict) -> str:
    bits = [f"„{doc['title']}”" if doc.get("title") else doc["reference_raw"]]
    if doc.get("occasion"):
        bits.append(doc["occasion"])
    if doc.get("sent_date"):
        bits.append(doc["sent_date"][:4])
    return ", ".join(bits)


def build_input(conn: sqlite3.Connection, group: TextusGroup) -> AidInput:
    docs = group.documents
    doc_by_id = {d["doc_id"]: d for d in docs}
    spans = _doc_spans(conn, [docs[0]["doc_id"]])[docs[0]["doc_id"]]
    verses = _verse_set(spans)
    chapters = {c for c, _ in verses}

    # ---- own material: budget split across documents, best (longest) first
    own: list[Excerpt] = []
    per_doc = [OWN_BUDGET_WORDS] if len(docs) == 1 else \
        [int(OWN_BUDGET_WORDS * 0.4)] + [int(OWN_BUDGET_WORDS * 0.6 / (len(docs) - 1))] * (len(docs) - 1)
    for doc, budget in zip(docs, per_doc):
        units = conn.execute(
            "SELECT kind, text, words FROM units WHERE doc_id = ? AND origin = 'own' "
            "AND rights = 'permission_granted' ORDER BY seq", (doc["doc_id"],)).fetchall()
        by_kind: dict[str, list[str]] = {}
        for kind, text, _ in units:
            by_kind.setdefault(kind, []).append(text)
        substantive = any(k in by_kind for k in ("outline_notes", "introduction", "other_thoughts", "archive"))
        present = [k for k in OWN_KIND_ORDER if k in by_kind and (k != "letter_intro" or not substantive)]
        share_total = sum(OWN_KIND_SHARE[k] for k in present) or 1
        for kind in present:
            kind_budget = max(60, int(budget * OWN_KIND_SHARE[kind] / share_total))
            if kind == "outline":
                kind_budget = max(kind_budget, 150)
            text = _trim([p for t in by_kind[kind] for p in _paragraphs(t)], kind_budget)
            if _words(text) < 8:
                continue
            own.append(Excerpt("", kind, f"Szakács Tamás, {_doc_label(doc)} – {OWN_KIND_LABEL[kind]}", text,
                               _words(text), {"doc_id": doc["doc_id"]}))

    # ---- third-party: score paragraphs, keep the best unit per source work
    focus = _keywords(" ".join(e.text for e in own if e.kind in ("outline", "outline_notes")))
    marks = ",".join("?" * len(docs))
    candidates: dict[str, tuple[float, Excerpt]] = {}
    for doc_id, kind, key, label, author, work, publisher, text in conn.execute(
            f"SELECT doc_id, kind, source_key, source_label, source_author, source_work, source_publisher, text "
            f"FROM units WHERE doc_id IN ({marks}) AND origin = 'third_party' AND rights = 'metadata_only' "
            f"AND kind IN ('commentary', 'third_party_sermon', 'colleague_material')", list(doc_by_id)):
        paras = [p for p in _paragraphs(text) if _words(p) >= 12]
        if not paras:
            continue
        scored = []
        for i, p in enumerate(paras):
            s = 2.0 * _verse_hits(p, chapters, verses) + 0.25 * min(len(_keywords(p) & focus), 8) + (0.3 if i == 0 else 0)
            scored.append((s, i, p))
        best = sorted(scored, key=lambda x: (-x[0], x[1]))
        chosen, used = [], 0
        for s, i, p in best:
            n = _words(p)
            if used + n > PER_SOURCE_WORDS and chosen:
                continue
            chosen.append((i, p if n <= PER_SOURCE_WORDS else " ".join(p.split()[:PER_SOURCE_WORDS]) + " …"))
            used += min(n, PER_SOURCE_WORDS)
            if used >= PER_SOURCE_WORDS * 0.8:
                break
        excerpt_text = "\n".join(p for _, p in sorted(chosen))
        score = sum(s for s, _, _ in best[:3])
        nice = f"{author}: {work}" if author else (work or label)
        if publisher:
            nice += f" ({publisher})"
        ex = Excerpt("", kind, nice, excerpt_text, _words(excerpt_text),
                     {"source_key": key, "source_label": label, "doc_id": doc_id})
        if key not in candidates or score > candidates[key][0]:
            candidates[key] = (score, ex)
    sources, used, english = [], 0, 0
    for score, ex in sorted(candidates.values(), key=lambda x: -x[0]):
        is_english = ex.meta["source_key"].startswith("[")
        if is_english and english >= MAX_ENGLISH_SOURCES:
            continue
        if len(sources) >= MAX_SOURCES or used + ex.words > SOURCE_BUDGET_WORDS:
            continue
        sources.append(ex)
        used += ex.words
        english += is_english
    for n, e in enumerate(own, 1):
        e.tag = f"SZ{n}"
    for n, e in enumerate(sources, 1):
        e.tag = f"F{n}"
    ref_label = docs[0]["reference_raw"].rstrip(".")
    return AidInput(group, ref_label, own, sources)
