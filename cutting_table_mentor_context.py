"""Vágóasztal — homiletikai mentor: a kérés összeállítása, csak olvasva.

A kontextusépítő a munkapéldányból és a projekt bibliai szövegéből
állítja össze, mi mehet egy mentorkérésbe. Tiszta Python: nem használ
Streamlitet, nem hív MI-t, nem ír a munkapéldányba vagy a munkamenetbe.

Adatvédelmi alapelv: a kérésbe kerülő értékeket a kód **mezőnként, név
szerint** olvassa ki (``FIELD_CATALOG``), és csak akkor, ha a választott
kérdés ``fields`` listája engedi. Soha nem másol át szótárt egészben, így
egy későbbi új mező sem kerülhet ki véletlenül. A ``source_note`` mezőt
kizárólag helyben, igehely-értelmezésre használja (versek előválasztása);
a szövege nem kerül a kérésbe.

Közös működés (minden modulnak ugyanaz):
- rövid, kérésen belüli azonosítók: ``r1…`` (elhangzó szöveg), ``v1…``
  (versek); a belső UUID-k nem mennek ki;
- helyi előellenőrzés: ha a kérés nem küldhető, ``MentorBlock`` jön
  vissza egy rövid magyar üzenettel, és a motor nem hív modellt;
- lenyomatok a válasz elavulásának megítéléséhez.

Hatókörönként külön építő van (``_SCOPE_BUILDERS``). Egy új szakmai modul
új hatókörrel bővítheti ezt a táblát; a közös logika nem változik.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Mapping

from cutting_table_data import SEGMENT_ORIGIN_LABELS, segments_for_scene
from cutting_table_mentor_rules import (
    INTENT_OBSERVATION,
    MentorModule,
    MentorQuestion,
    RulePackage,
)
from ruf_bible_service import ParsedReference, parse_bible_reference

# ---------------------------------------------------------------------------
# Állandók
# ---------------------------------------------------------------------------

# A bible_text_ui-val egyező értékek (paritásteszt őrzi). Itt nem importáljuk
# a felületi modult, hogy a kontextusépítő Streamlit nélkül is fusson.
SOURCE_TYPE_USER_OVERRIDE = "user_override"
_VERSE_LINE_RE = re.compile(r"^(\d{1,3})(?:\.\s*|\s+)?(\D.*)$")

MANUAL_TEXT_TRANSLATION_LABEL = "kézi beillesztés, fordítás megnevezése nélkül"

# D3: a szomszédos részlet alapból akkor kerül be, ha legfeljebb ennyi szó.
NEIGHBOR_DEFAULT_MAX_WORDS = 80
# Ha nincs igehely szerinti előválasztás, ekkora szakasz egészében
# előválasztható.
WHOLE_PASSAGE_PRESELECT_MAX_VERSES = 20

ROLE_PREVIOUS = "previous_segment"
ROLE_BEFORE = "target_before"
ROLE_TARGET = "target"
ROLE_AFTER = "target_after"
ROLE_NEXT = "next_segment"

ROLE_LABELS: dict[str, str] = {
    ROLE_PREVIOUS: "előző részlet, ugyanabban a jelenetben",
    ROLE_BEFORE: "a célrészlet előtti szöveg ugyanabban a részletben",
    ROLE_TARGET: "célrészlet",
    ROLE_AFTER: "a célrészlet utáni szöveg ugyanabban a részletben",
    ROLE_NEXT: "következő részlet, ugyanabban a jelenetben",
}

STALENESS_CURRENT = "current"
STALENESS_TEXT_CHANGED = "text_changed"
STALENESS_STALE = "stale"

# Helyi üzenetek (hívás nélkül).
BLOCK_MESSAGES: dict[str, str] = {
    "module_unavailable": "A mentor ezen része most nem érhető el.",
    "question_unknown": "Ez a kérdés ebben a nézetben nem érhető el.",
    "target_missing": "A kiválasztott részlet már nem található. Válassz másikat.",
    "target_excluded": "Ez a részlet nincs a beszédbe szánva, ezért a mentor nem vizsgálja.",
    "target_empty": "Ebben a részletben még nincs elmondható szöveg. Írj bele, vagy válassz másik részletet.",
    "sentence_invalid": "A kiválasztott mondat már nem található. Válaszd ki újra.",
    "intent_unknown": "Ez a kérés ennél a kérdésnél nem választható.",
    "no_bible_text": "Ehhez a kérdéshez bibliai szöveg kell. Töltsd be vagy add meg a szakaszt a Textusműhelyben.",
    "reference_mismatch": (
        "A betöltött bibliai szöveg más igehelyhez tartozik, mint a projekt igehelye. "
        "Töltsd be újra a Textusműhelyben."
    ),
    "multi_chapter": (
        "Több fejezetre kiterjedő szakaszt a mentor egyelőre nem tud versenként azonosítani. "
        "Szűkítsd a szakaszt egy fejezetre."
    ),
    "no_numbered_verses": (
        "A bibliai szövegben nincsenek versszámok, ezért a mentor nem tud versekre hivatkozni. "
        "Töltsd be a szakaszt versszámokkal."
    ),
    "no_verses_selected": "Válassz legalább egy verset, amellyel a mentor összevetheti a részletet.",
    "too_large": (
        "A kijelölt anyag túl hosszú egy kérdéshez. Válassz ki egy mondatot, "
        "vagy kapcsold ki a szövegkörnyezetet."
    ),
}

_CHAPTER_RANGE_RE = re.compile(r"\d+\s*[,:]\s*\d+\s*[-–—]\s*\d+\s*[,:]\s*\d+")


# ---------------------------------------------------------------------------
# Szövegsegédek (a motor is ezeket használja)
# ---------------------------------------------------------------------------


def count_words(text: Any) -> int:
    """Szóköz szerinti szavak; a csak írásjelből álló elem nem számít,
    az igehely („12,13”) egy szó."""
    return sum(1 for token in str(text or "").split() if any(ch.isalnum() for ch in token))


_SENTENCE_END_RE = re.compile(r"[.!?…]+[”\"»’')\]]*\s+(?=[„\"«(\[]?[A-ZÁÉÍÓÖŐÚÜŰ])")
_NO_SPLIT_ABBREVIATIONS = frozenset(
    {"pl", "stb", "ill", "vö", "ún", "kb", "ld", "lásd", "uo", "ford", "sz", "vers", "fej", "dr", "id"}
)


def sentence_spans(text: str) -> list[tuple[int, int]]:
    """Mondathatárok tűrő felismerése: a mondat a ``.``, ``!``, ``?`` vagy
    ``…`` után, szóköz és nagybetű előtt ér véget. Számjegy és ismert
    rövidítés után nem vág (pl. „12. vers”, „pl. Dávid”)."""
    spans: list[tuple[int, int]] = []
    start = 0
    for match in _SENTENCE_END_RE.finditer(text):
        punct_pos = match.start()
        before = text[start:punct_pos]
        last_token = before.split()[-1] if before.split() else ""
        if last_token.isdigit() or last_token.casefold() in _NO_SPLIT_ABBREVIATIONS:
            continue
        end = match.end()
        if text[start:end].strip():
            spans.append((start, end))
        start = end
    if text[start:].strip():
        spans.append((start, len(text)))
    return spans


def split_sentences(text: str) -> list[str]:
    return [text[a:b].strip() for a, b in sentence_spans(text)]


def count_sentences(text: Any) -> int:
    return len(split_sentences(str(text or "").strip()))


def _fingerprint(payload: Any) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


# ---------------------------------------------------------------------------
# Bemenetek
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BibleInput:
    """A projekt bibliai szövege — a ``bible_text_ui.get_bible_text_snapshot``
    kimenetének a mentorhoz szükséges része."""

    reference: str = ""
    translation: str = ""
    passage_text: str = ""
    source_type: str = ""
    fetched_reference: str = ""

    @property
    def is_manual(self) -> bool:
        return self.source_type == SOURCE_TYPE_USER_OVERRIDE and bool(self.passage_text.strip())


def bible_input_from_snapshot(snapshot: Mapping[str, Any] | None) -> BibleInput:
    snap = snapshot if isinstance(snapshot, Mapping) else {}
    return BibleInput(
        reference=str(snap.get("passage") or "").strip(),
        translation=str(snap.get("bible_translation") or "").strip(),
        passage_text=str(snap.get("passage_text") or "").replace("\r\n", "\n").replace("\r", "\n"),
        source_type=str(snap.get("passage_text_source") or "").strip(),
        fetched_reference=str(snap.get("passage_text_fetched_reference") or "").strip(),
    )


@dataclass(frozen=True)
class RequestOptions:
    """A lelkész előnézetbeli választásai. ``None`` = az alapértelmezés."""

    question_id: str
    intent: str = INTENT_OBSERVATION
    sentence_index: int | None = None
    include_previous: bool | None = None
    include_next: bool | None = None
    include_main_idea: bool = True
    verse_numbers: tuple[int, ...] | None = None
    # D5: az eredet kategóriája csak külön bekapcsolásra megy ki (alapból nem).
    include_origin: bool = False


# ---------------------------------------------------------------------------
# Kimenet
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MentorBlock:
    code: str
    message: str


@dataclass(frozen=True)
class TextPiece:
    id: str
    role: str
    text: str
    segment_id: str  # belső, nem megy ki
    origin_label: str = ""


@dataclass(frozen=True)
class VersePiece:
    id: str
    number: int
    label: str
    text: str


@dataclass(frozen=True)
class VerseOption:
    number: int
    label: str
    selected: bool


@dataclass(frozen=True)
class NeighborInfo:
    available: bool = False
    words: int = 0
    default_included: bool = False
    included: bool = False


@dataclass(frozen=True)
class MentorRequest:
    module_id: str
    question_id: str
    view: str
    rules_version: str
    intent: str
    copy_id: str
    target_segment_id: str
    block: MentorBlock | None = None
    target_id: str = ""
    pieces: tuple[TextPiece, ...] = ()
    verses: tuple[VersePiece, ...] = ()
    verse_options: tuple[VerseOption, ...] = ()
    missing_preselected: tuple[str, ...] = ()
    translation_label: str = ""
    is_manual_text: bool = False
    passage_reference: str = ""
    unit_passage: str = ""
    main_idea: str = ""
    main_idea_available: bool = False
    origin_available: bool = False
    origin_included: bool = False
    sentences: tuple[str, ...] = ()
    sentence_index: int | None = None
    previous: NeighborInfo = field(default_factory=NeighborInfo)
    next: NeighborInfo = field(default_factory=NeighborInfo)
    text_fingerprint: str = ""
    source_fingerprint: str = ""
    request_fingerprint: str = ""
    context_chars: int = 0

    @property
    def ok(self) -> bool:
        return self.block is None

    @property
    def piece_ids(self) -> frozenset[str]:
        return frozenset(p.id for p in self.pieces)

    @property
    def verse_ids(self) -> frozenset[str]:
        return frozenset(v.id for v in self.verses)

    @property
    def sent_word_count(self) -> int:
        """Az előnézet „Kb. N szó” sorához."""
        total = sum(count_words(p.text) for p in self.pieces)
        total += sum(count_words(v.text) for v in self.verses)
        return total + count_words(self.main_idea) + count_words(self.unit_passage)

    def stamp(self) -> dict[str, str]:
        """A válasz mellé tárolandó azonosítók — szöveg nélkül."""
        return {
            "copy_id": self.copy_id,
            "target_segment_id": self.target_segment_id,
            "module_id": self.module_id,
            "question_id": self.question_id,
            "rules_version": self.rules_version,
            "text_fingerprint": self.text_fingerprint,
            "source_fingerprint": self.source_fingerprint,
            "request_fingerprint": self.request_fingerprint,
        }


def compare_stamp(stored: Mapping[str, Any] | None, current: MentorRequest) -> str:
    """A tárolt válasz viszonya a jelenlegi állapothoz (megjelenítéskor).

    - ``stale``: más munkapéldány, részlet, kérdés, szabályverzió, forrás,
      fordítás vagy versválasztás → a régi válasz nem jelenik meg;
    - ``text_changed``: csak a vizsgált szöveg vagy a szövegkörnyezet
      változott → „korábbi változathoz tartozik”;
    - ``current``: egyezik.
    """
    if not isinstance(stored, Mapping):
        return STALENESS_STALE
    for key in ("copy_id", "target_segment_id", "module_id", "question_id", "rules_version", "source_fingerprint"):
        if stored.get(key) != getattr(current, key):
            return STALENESS_STALE
    if stored.get("text_fingerprint") != current.text_fingerprint:
        return STALENESS_TEXT_CHANGED
    return STALENESS_CURRENT


# ---------------------------------------------------------------------------
# Bibliai szöveg
# ---------------------------------------------------------------------------


def parse_numbered_verses(passage_text: str) -> list[tuple[int, str]]:
    """Versszámos sorok (szám, szöveg); a versszám nélküli sor kimarad."""
    out: list[tuple[int, str]] = []
    for raw_line in str(passage_text or "").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        match = _VERSE_LINE_RE.match(line)
        if match:
            body = match.group(2).strip()
            if body:
                out.append((int(match.group(1)), body))
    return out


def _try_parse(reference: str) -> ParsedReference | None:
    text = (reference or "").strip()
    if not text:
        return None
    try:
        return parse_bible_reference(text)
    except ValueError:
        return None


def _refs_equivalent(a: str, b: str) -> bool:
    if a == b:
        return True
    pa, pb = _try_parse(a), _try_parse(b)
    if pa is not None and pb is not None:
        return pa.normalized_reference == pb.normalized_reference
    return a.casefold() == b.casefold()


def _verse_label(parsed: ParsedReference | None, number: int) -> str:
    if parsed is None:
        return f"{number}. vers"
    if parsed.book.single_chapter:
        return f"{parsed.book.abbr} {number}"
    return f"{parsed.book.abbr} {parsed.chapter},{number}"


@dataclass(frozen=True)
class _BibleState:
    block: str = ""
    parsed: ParsedReference | None = None
    verses: tuple[tuple[int, str], ...] = ()


def _inspect_bible(bible: BibleInput) -> _BibleState:
    if not bible.passage_text.strip():
        return _BibleState(block="no_bible_text")
    if (
        not bible.is_manual
        and bible.reference
        and bible.fetched_reference
        and not _refs_equivalent(bible.reference, bible.fetched_reference)
    ):
        return _BibleState(block="reference_mismatch")
    if _CHAPTER_RANGE_RE.search(bible.reference or ""):
        return _BibleState(block="multi_chapter")
    verses = parse_numbered_verses(bible.passage_text)
    if not verses:
        return _BibleState(block="no_numbered_verses")
    numbers = [n for n, _ in verses]
    if len(set(numbers)) != len(numbers):
        # Ismétlődő versszám: több fejezet szövege fejezetjelölés nélkül.
        return _BibleState(block="multi_chapter")
    return _BibleState(parsed=_try_parse(bible.reference), verses=tuple(verses))


def _range_from_reference(
    reference: str, passage: ParsedReference | None, available: set[int]
) -> tuple[set[int], tuple[str, ...]] | None:
    """Egy igehely-hivatkozásból a betöltött szakasz versei. ``None``, ha a
    hivatkozás nem értelmezhető. A visszaadott hiánylista csak normalizált
    igehelyeket tartalmaz, a forrásszöveg többi részét nem."""
    parsed = _try_parse(reference)
    if parsed is None or passage is None:
        return None
    if parsed.book.abbr != passage.book.abbr or parsed.chapter != passage.chapter:
        return set(), (parsed.normalized_reference,)
    if parsed.verse_start is None:
        return set(available), ()
    end = parsed.verse_end if parsed.verse_end is not None else parsed.verse_start
    wanted = set(range(parsed.verse_start, min(end, parsed.verse_start + 200) + 1))
    missing = tuple(_verse_label(passage, n) for n in sorted(wanted - available))
    return wanted & available, missing


def _preselect(
    candidates: tuple[str, ...], passage: ParsedReference | None, available: set[int]
) -> tuple[set[int], tuple[str, ...]]:
    missing: list[str] = []
    for candidate in candidates:
        result = _range_from_reference(candidate, passage, available)
        if result is None:
            continue
        numbers, miss = result
        missing.extend(miss)
        if numbers:
            return numbers, tuple(missing)
    if len(available) <= WHOLE_PASSAGE_PRESELECT_MAX_VERSES:
        return set(available), tuple(missing)
    return set(), tuple(missing)


# ---------------------------------------------------------------------------
# Munkapéldány — mezőnkénti, név szerinti olvasás
# ---------------------------------------------------------------------------


def _find(items: Any, item_id: str) -> Mapping[str, Any] | None:
    if not isinstance(items, list):
        return None
    return next((i for i in items if isinstance(i, Mapping) and i.get("id") == item_id), None)


def _segment_text(segment: Mapping[str, Any] | None) -> str:
    if not isinstance(segment, Mapping):
        return ""
    return str(segment.get("text") or "").strip()


def _segment_included(segment: Mapping[str, Any]) -> bool:
    return segment.get("include", True) is not False


def _origin_label(segment: Mapping[str, Any], question: MentorQuestion) -> str:
    """Az eredet kategóriájának címkéje, ha a kérdés engedi (a küldést a
    ``RequestOptions.include_origin`` dönti el). A szabad szöveges forráshely
    és a megjegyzések sosem kerülnek ide."""
    if not question.allows("segment.origin"):
        return ""
    return SEGMENT_ORIGIN_LABELS.get(str(segment.get("origin") or ""), "")


@dataclass(frozen=True)
class ScopeInput:
    copy: Mapping[str, Any]
    target_id: str
    bible: BibleInput
    main_idea: str


@dataclass(frozen=True)
class ScopeResult:
    block: str = ""
    pieces: tuple[TextPiece, ...] = ()
    target_piece_id: str = ""
    sentences: tuple[str, ...] = ()
    sentence_index: int | None = None
    previous: NeighborInfo = field(default_factory=NeighborInfo)
    next: NeighborInfo = field(default_factory=NeighborInfo)
    unit_passage: str = ""
    reference_candidates: tuple[str, ...] = ()  # helyben, versek előválasztására
    origin_available: bool = False
    origin_included: bool = False


def _neighbor(
    segment: Mapping[str, Any] | None, override: bool | None, allowed: bool
) -> tuple[NeighborInfo, str]:
    text = _segment_text(segment)
    if not allowed or segment is None or not text or not _segment_included(segment):
        return NeighborInfo(), ""
    words = count_words(text)
    default = words <= NEIGHBOR_DEFAULT_MAX_WORDS
    included = default if override is None else bool(override)
    return NeighborInfo(available=True, words=words, default_included=default, included=included), text


def _build_segment_scope(question: MentorQuestion, options: RequestOptions, data: ScopeInput) -> ScopeResult:
    """Hatókör: egy részlet (D1), szükség szerint egy mondatára szűkítve,
    a közvetlen szomszédaival ugyanabban a jelenetben (D3)."""
    segment = _find(data.copy.get("segments"), data.target_id)
    if segment is None:
        return ScopeResult(block="target_missing")
    if not _segment_included(segment):
        return ScopeResult(block="target_excluded")
    text = _segment_text(segment)
    if not text:
        return ScopeResult(block="target_empty")

    scene = _find(data.copy.get("scenes"), str(segment.get("scene_id") or ""))
    unit = _find(data.copy.get("units"), str(scene.get("unit_id") or "")) if scene else None
    siblings = segments_for_scene(data.copy, str(segment.get("scene_id") or "")) if scene else [segment]
    position = next((i for i, s in enumerate(siblings) if s.get("id") == data.target_id), 0)
    prev_seg = siblings[position - 1] if position > 0 else None
    next_seg = siblings[position + 1] if position + 1 < len(siblings) else None

    allow_neighbors = question.allows("segment.neighbors")
    prev_info, prev_text = _neighbor(prev_seg, options.include_previous, allow_neighbors)
    next_info, next_text = _neighbor(next_seg, options.include_next, allow_neighbors)

    spans = sentence_spans(text)
    sentences = tuple(text[a:b].strip() for a, b in spans)
    sentence_index = options.sentence_index if len(sentences) > 1 else None
    if sentence_index is not None and not 0 <= sentence_index < len(sentences):
        return ScopeResult(block="sentence_invalid", sentences=sentences)

    seg_id = str(segment.get("id"))
    origin = _origin_label(segment, question)
    raw: list[tuple[str, str, str, str]] = []  # (szerep, szöveg, belső id, eredet)
    if prev_info.included and prev_seg is not None:
        raw.append((ROLE_PREVIOUS, prev_text, str(prev_seg.get("id")), _origin_label(prev_seg, question)))
    if sentence_index is None:
        raw.append((ROLE_TARGET, text, seg_id, origin))
    else:
        a, b = spans[sentence_index]
        before, target, after = text[:a].strip(), text[a:b].strip(), text[b:].strip()
        if before:
            raw.append((ROLE_BEFORE, before, seg_id, origin))
        raw.append((ROLE_TARGET, target, seg_id, origin))
        if after:
            raw.append((ROLE_AFTER, after, seg_id, origin))
    if next_info.included and next_seg is not None:
        raw.append((ROLE_NEXT, next_text, str(next_seg.get("id")), _origin_label(next_seg, question)))

    origin_available = any(orig for *_rest, orig in raw)
    origin_included = origin_available and options.include_origin
    pieces = tuple(
        TextPiece(
            id=f"r{i}",
            role=role,
            text=piece_text,
            segment_id=sid,
            origin_label=orig if origin_included else "",
        )
        for i, (role, piece_text, sid, orig) in enumerate(raw, start=1)
    )
    target_piece = next(p for p in pieces if p.role == ROLE_TARGET)

    unit_passage = str(unit.get("passage") or "").strip() if isinstance(unit, Mapping) else ""
    candidates: list[str] = []
    note = str(segment.get("source_note") or "").strip()
    if note:
        candidates.append(note)
    if unit_passage:
        candidates.append(unit_passage)
    return ScopeResult(
        pieces=pieces,
        target_piece_id=target_piece.id,
        sentences=sentences,
        sentence_index=sentence_index,
        previous=prev_info,
        next=next_info,
        unit_passage=unit_passage if question.allows("unit.passage") else "",
        reference_candidates=tuple(candidates),
        origin_available=origin_available,
        origin_included=origin_included,
    )


ScopeBuilder = Callable[[MentorQuestion, RequestOptions, ScopeInput], ScopeResult]

_SCOPE_BUILDERS: dict[str, ScopeBuilder] = {
    "segment": _build_segment_scope,
}


def scope_builders() -> Mapping[str, ScopeBuilder]:
    return dict(_SCOPE_BUILDERS)


# ---------------------------------------------------------------------------
# A kérés összeállítása
# ---------------------------------------------------------------------------


def _blocked(base: MentorRequest, code: str) -> MentorRequest:
    return replace(base, block=MentorBlock(code, BLOCK_MESSAGES[code]))


def build_request(
    package: RulePackage,
    *,
    module_id: str,
    view: str,
    options: RequestOptions,
    copy: Mapping[str, Any],
    target_id: str,
    bible: BibleInput,
    main_idea: str = "",
) -> MentorRequest:
    """A mentorkérés összeállítása helyi előellenőrzéssel.

    Mindig ``MentorRequest``-et ad; ha nem küldhető, a ``block`` mező
    mondja meg, miért (az előnézet ennek ellenére a lehető legtöbbet
    mutatja). A munkapéldányt nem módosítja.
    """
    module: MentorModule | None = package.module(module_id)
    copy_id = str(copy.get("id") or "") if isinstance(copy, Mapping) else ""
    base = MentorRequest(
        module_id=module_id,
        question_id=options.question_id,
        view=view,
        rules_version=package.rules_version(module) if module else "",
        intent=options.intent,
        copy_id=copy_id,
        target_segment_id=target_id,
    )
    if module is None or not isinstance(copy, Mapping):
        return _blocked(base, "module_unavailable")
    question = module.question(options.question_id)
    if question is None or view not in question.views:
        return _blocked(base, "question_unknown")
    if options.intent not in question.intents:
        return _blocked(base, "intent_unknown")

    builder = _SCOPE_BUILDERS.get(question.scope)
    if builder is None:
        return _blocked(base, "module_unavailable")
    scope = builder(question, options, ScopeInput(copy=copy, target_id=target_id, bible=bible, main_idea=main_idea))
    base = replace(
        base,
        sentences=scope.sentences,
        sentence_index=scope.sentence_index,
        previous=scope.previous,
        next=scope.next,
        origin_available=scope.origin_available,
        origin_included=scope.origin_included,
    )
    if scope.block:
        return _blocked(base, scope.block)

    main_idea_text = str(main_idea or "").strip() if question.allows("sermon.main_idea") else ""
    request = replace(
        base,
        pieces=scope.pieces,
        target_id=scope.target_piece_id,
        unit_passage=scope.unit_passage,
        main_idea_available=bool(main_idea_text),
        main_idea=main_idea_text if options.include_main_idea else "",
    )

    # Bibliai szöveg
    if question.allows("bible.verses") and question.bible != "none":
        state = _inspect_bible(bible)
        translation = MANUAL_TEXT_TRANSLATION_LABEL if bible.is_manual else (bible.translation or "")
        request = replace(
            request,
            translation_label=translation,
            is_manual_text=bible.is_manual,
            passage_reference=bible.reference,
        )
        if state.block:
            if question.bible == "required":
                return _finish(_blocked(request, state.block))
        else:
            available = {n for n, _ in state.verses}
            if options.verse_numbers is None:
                selected, missing = _preselect(scope.reference_candidates, state.parsed, available)
            else:
                selected, missing = set(options.verse_numbers) & available, ()
            ordered = [(n, t) for n, t in state.verses if n in selected]
            verses = tuple(
                VersePiece(id=f"v{i}", number=n, label=_verse_label(state.parsed, n), text=t)
                for i, (n, t) in enumerate(ordered, start=1)
            )
            request = replace(
                request,
                verses=verses,
                verse_options=tuple(
                    VerseOption(number=n, label=_verse_label(state.parsed, n), selected=n in selected)
                    for n, _ in state.verses
                ),
                missing_preselected=missing,
            )
            if question.bible == "required" and not verses:
                return _finish(_blocked(request, "no_verses_selected"))

    request = _finish(request)
    if request.context_chars > module.max_context_chars:
        return _blocked(request, "too_large")
    return request


def _finish(request: MentorRequest) -> MentorRequest:
    """Lenyomatok és méret — a tényleges kérésanyagból."""
    text_payload = {
        "target_segment_id": request.target_segment_id,
        "sentence_index": request.sentence_index,
        "pieces": [[p.role, p.text, p.origin_label] for p in request.pieces],
        "main_idea": request.main_idea,
        "unit_passage": request.unit_passage,
    }
    source_payload = {
        "module_id": request.module_id,
        "question_id": request.question_id,
        "rules_version": request.rules_version,
        "translation": request.translation_label,
        "manual": request.is_manual_text,
        "reference": request.passage_reference,
        "verses": [[v.label, v.text] for v in request.verses],
    }
    text_fp = _fingerprint(text_payload)
    source_fp = _fingerprint(source_payload)
    request_fp = _fingerprint(
        {"copy_id": request.copy_id, "text": text_fp, "source": source_fp, "intent": request.intent}
    )
    chars = sum(len(p.text) for p in request.pieces) + sum(len(v.text) + len(v.label) for v in request.verses)
    chars += len(request.main_idea) + len(request.unit_passage)
    return replace(
        request,
        text_fingerprint=text_fp,
        source_fingerprint=source_fp,
        request_fingerprint=request_fp,
        context_chars=chars,
    )


__all__ = [
    "BLOCK_MESSAGES",
    "BibleInput",
    "MANUAL_TEXT_TRANSLATION_LABEL",
    "MentorBlock",
    "MentorRequest",
    "NEIGHBOR_DEFAULT_MAX_WORDS",
    "NeighborInfo",
    "ROLE_AFTER",
    "ROLE_BEFORE",
    "ROLE_LABELS",
    "ROLE_NEXT",
    "ROLE_PREVIOUS",
    "ROLE_TARGET",
    "RequestOptions",
    "SOURCE_TYPE_USER_OVERRIDE",
    "STALENESS_CURRENT",
    "STALENESS_STALE",
    "STALENESS_TEXT_CHANGED",
    "TextPiece",
    "VerseOption",
    "VersePiece",
    "WHOLE_PASSAGE_PRESELECT_MAX_VERSES",
    "bible_input_from_snapshot",
    "build_request",
    "compare_stamp",
    "count_sentences",
    "count_words",
    "parse_numbered_verses",
    "scope_builders",
    "sentence_spans",
    "split_sentences",
]
