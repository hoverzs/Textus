"""Vágóasztal — homiletikai mentor: a kérés összeállítása, csak olvasva.

A kontextusépítő a munkapéldányból és a projekt bibliai szövegéből
állítja össze, mi mehet egy mentorkérésbe. Tiszta Python: nem használ
Streamlitet, nem hív MI-t, nem ír a munkapéldányba vagy a munkamenetbe.

Adatvédelmi alapelv: a kérésbe kerülő értékeket a kód **mezőnként, név
szerint** olvassa ki (``FIELD_CATALOG``), és csak akkor, ha az aktuális
nézet ``fields`` listája engedi. Soha nem másol át szótárt egészben, így
egy későbbi új mező sem kerülhet ki véletlenül. A ``source_note`` mezőt
kizárólag helyben, igehely-értelmezésre használja (hosszú szakasznál a
versek kiválasztása); a szövege nem kerül a kérésbe.

Közös működés (minden modulnak ugyanaz):
- rövid, kérésen belüli azonosítók: ``r1…`` (elhangzó szöveg), ``v1…``
  (versek); a belső UUID-k nem mennek ki;
- helyi előellenőrzés: ha a kérés nem küldhető, ``MentorBlock`` jön
  vissza egy rövid magyar üzenettel, és a motor nem hív modellt;
- lenyomatok a válasz elavulásának megítéléséhez.

Az előnézet ugyanabból az adatból készül, mint a prompt: a részletek
``place`` címkéje, az ``author_lines`` sorai és a versek szó szerint
azok, amelyek kimennek.

Nézetenként egy hatókör van (``_SCOPE_BUILDERS``): egy vázlatpont, a
teljes beszéd, egy motívum útja, vagy a Halláspróba látható szövege.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from typing import Any, Callable, Mapping

from cutting_table_data import (
    MOTIF_DEVELOPMENT_LABELS,
    TENSION_LEVELS,
    motif_track,
    ordered_segments,
    scene_role_label,
    scenes_for_unit,
)
from cutting_table_mentor_rules import (
    INTENT_OBSERVATION,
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

# Eddig a betöltött szakasz egészében átmegy; hosszabbnál csak a
# vázlatpontok és részletek igehelye szerinti versek.
WHOLE_PASSAGE_MAX_VERSES = 40

VIEW_REHEARSAL = "rehearsal"

STALENESS_CURRENT = "current"
STALENESS_TEXT_CHANGED = "text_changed"
STALENESS_STALE = "stale"

# Helyi üzenetek (hívás nélkül).
BLOCK_MESSAGES: dict[str, str] = {
    "module_unavailable": "A mentor ebben a nézetben most nem érhető el.",
    "intent_unknown": "Ez a kérés itt nem választható.",
    "unit_empty": "Ezen a kártyán még nincs elmondható szöveg. Írj az „Ahogyan elmondanám” mezőbe, és utána kérdezheted a mentort.",
    "sermon_empty": "Még nincs elmondható szöveg. Írj legalább egy kártyán az „Ahogyan elmondanám” mezőbe.",
    "motif_missing": "Emelj ki egy motívumot az Áttekintésben, és a mentor annak az útját nézi meg.",
    "motif_empty": "Ennek a motívumnak az előfordulásainál még nincs elmondható szöveg.",
    "rehearsal_empty": (
        "Ebben a próbában most nincs felolvasható szöveg. Mutass meg egy elrejtett részt, vagy válassz másik kártyát."
    ),
    "too_large": "Ez a szöveg egyszerre túl hosszú a mentornak. Nézd meg kártyánként a Szerkesztés nézetben.",
}
# Bibliai szöveg nélkül is kérdezhető a mentor; a lelkész ezt látja mellette.
BIBLE_NOTES: dict[str, str] = {
    "no_bible_text": "Nincs betöltött bibliai szöveg.",
    "reference_mismatch": "A betöltött bibliai szöveg más igehelyhez tartozik, mint a projekt igehelye.",
    "multi_chapter": "A több fejezetre kiterjedő szakaszt a mentor még nem tudja versenként azonosítani.",
    "no_numbered_verses": "A betöltött bibliai szövegben nincsenek versszámok.",
    "no_verses_selected": (
        "A betöltött szakasz hosszú. Adj meg igehelyet a kártya további beállításainál, és a mentor azokat a verseket kapja meg."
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
class MentorSubject:
    """Mi van most a lelkész előtt. A felület a nézet meglévő állapotából
    tölti ki; a mentornak saját választója nincs."""

    unit_id: str = ""  # Jelenetek: a kártyasoron kijelölt vázlatpont
    motif_id: str = ""  # Képrács: a kiemelt motívum
    scene_id: str = ""  # Halláspróba: a próbált jelenet, üres = az egész beszéd
    hidden_ids: frozenset[str] = frozenset()  # Halláspróba: elrejtett képi részletek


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
    place: str  # helymegjelölés és jelölés; pontosan így megy ki és így látszik
    text: str


@dataclass(frozen=True)
class VersePiece:
    id: str
    number: int
    label: str
    text: str


@dataclass(frozen=True)
class MentorRequest:
    module_id: str
    question_id: str
    view: str
    rules_version: str
    intent: str
    copy_id: str
    subject_id: str  # belső: melyik nézet, melyik vázlatpont, motívum vagy jelenet
    block: MentorBlock | None = None
    pieces: tuple[TextPiece, ...] = ()
    main_idea: str = ""
    notes: tuple[str, ...] = ()  # további szerzői adatok, kész sorokban
    verses: tuple[VersePiece, ...] = ()
    bible_note: str = ""  # miért nincs bibliai szöveg (helyi üzenet)
    missing_references: tuple[str, ...] = ()
    translation_label: str = ""
    is_manual_text: bool = False
    passage_reference: str = ""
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
    def author_lines(self) -> tuple[str, ...]:
        """A szerzői adatok sorai: a prompt és az előnézet közös forrása."""
        idea = (f"Az igehirdetés fő gondolata: {self.main_idea}",) if self.main_idea else ()
        return idea + self.notes

    @property
    def bible_heading(self) -> str:
        return f"{self.passage_reference or 'Igehely megadása nélkül'} · {self.translation_label}"

    @property
    def sent_word_count(self) -> int:
        """Az előnézet „kb. N szó” részéhez."""
        texts = [p.text for p in self.pieces] + [v.text for v in self.verses] + list(self.author_lines)
        return sum(count_words(t) for t in texts)

    def stamp(self) -> dict[str, str]:
        """A válasz mellé tárolandó azonosítók — szöveg nélkül."""
        return {
            "copy_id": self.copy_id,
            "subject_id": self.subject_id,
            "module_id": self.module_id,
            "question_id": self.question_id,
            "rules_version": self.rules_version,
            "text_fingerprint": self.text_fingerprint,
            "source_fingerprint": self.source_fingerprint,
            "request_fingerprint": self.request_fingerprint,
        }


def compare_stamp(stored: Mapping[str, Any] | None, current: MentorRequest) -> str:
    """A tárolt válasz viszonya a jelenlegi állapothoz (megjelenítéskor).

    - ``stale``: más munkapéldány, nézet, tárgy, szabályverzió, forrás,
      fordítás vagy versek → a régi válasz nem jelenik meg. A Halláspróbában
      a látható szöveg bármely változása is ide tartozik, hogy elrejtett
      részlet ne jöhessen vissza egy korábbi válaszból;
    - ``text_changed``: csak a vizsgált szöveg vagy a szerzői adat
      változott → „korábbi változathoz tartozik”;
    - ``current``: egyezik.
    """
    if not isinstance(stored, Mapping):
        return STALENESS_STALE
    for key in ("copy_id", "subject_id", "module_id", "question_id", "rules_version", "source_fingerprint"):
        if stored.get(key) != getattr(current, key):
            return STALENESS_STALE
    if stored.get("text_fingerprint") != current.text_fingerprint:
        return STALENESS_STALE if current.view == VIEW_REHEARSAL else STALENESS_TEXT_CHANGED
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


def passage_belongs_to_reference(bible: BibleInput) -> bool:
    """Hamis, ha a betöltött szöveg egy korábbi igehelyhez tartozik."""
    return bool(
        bible.is_manual
        or not bible.reference
        or not bible.fetched_reference
        or _refs_equivalent(bible.reference, bible.fetched_reference)
    )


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
    if not passage_belongs_to_reference(bible):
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


def _select_verses(
    candidates: tuple[str, ...], passage: ParsedReference | None, available: set[int]
) -> tuple[set[int], tuple[str, ...]]:
    """(átadandó versek, a betöltött szakaszból hiányzó igehelyek)."""
    referenced: set[int] = set()
    missing: list[str] = []
    for candidate in dict.fromkeys(candidates):
        result = _range_from_reference(candidate, passage, available)
        if result is not None:
            referenced |= result[0]
            missing.extend(result[1])
    chosen = set(available) if len(available) <= WHOLE_PASSAGE_MAX_VERSES else referenced
    return chosen, tuple(dict.fromkeys(missing))


# ---------------------------------------------------------------------------
# Munkapéldány — mezőnkénti, név szerinti olvasás
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Row:
    """Egy elhangzó részlet a helyével együtt (belső, nem megy ki)."""

    unit: Mapping[str, Any]
    scene: Mapping[str, Any]
    segment: Mapping[str, Any]
    place: str


@dataclass(frozen=True)
class ScopeResult:
    subject: str = ""
    block: str = ""
    pieces: tuple[tuple[str, str], ...] = ()  # (hely és jelölés, szöveg)
    notes: tuple[str, ...] = ()
    reference_candidates: tuple[str, ...] = ()  # helyben, versek kiválasztására


def _positions(copy: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """Belső azonosító → „2. vázlatpont”, illetve „2. vázlatpont, 1. jelenet”."""
    units: dict[str, str] = {}
    scenes: dict[str, str] = {}
    for u, unit in enumerate(copy.get("units", []), start=1):
        units[unit["id"]] = f"{u}. vázlatpont"
        for s, scene in enumerate(scenes_for_unit(copy, unit["id"]), start=1):
            scenes[scene["id"]] = f"{u}. vázlatpont, {s}. jelenet"
    return units, scenes


def _spoken_rows(copy: Mapping[str, Any]) -> list[_Row]:
    """Az elmondásra szánt, nem üres részletek a beszéd sorrendjében."""
    _units, scenes = _positions(copy)
    return [
        _Row(unit, scene, segment, scenes[scene["id"]])
        for unit, scene, segment in ordered_segments(copy)
        if str(segment.get("text") or "").strip() and segment.get("include", True) is not False
    ]


def _text(row: _Row) -> str:
    return str(row.segment.get("text") or "").strip()


def _passage_notes(rows: list[_Row], copy: Mapping[str, Any], question: MentorQuestion) -> list[str]:
    if not question.allows("unit.passage"):
        return []
    labels, _scenes = _positions(copy)
    out: dict[str, str] = {}
    for row in rows:
        passage = str(row.unit.get("passage") or "").strip()
        if passage:
            out[row.unit["id"]] = f"{labels[row.unit['id']]} igehelye: {passage}"
    return list(out.values())


def _candidates(rows: list[_Row]) -> tuple[str, ...]:
    """Igehelyek a versek kiválasztásához. Csak helyben: a forráshely
    szövege innen nem kerül a kérésbe."""
    values = [str(row.unit.get("passage") or "") for row in rows]
    values += [str(row.segment.get("source_note") or "") for row in rows]
    return tuple(v.strip() for v in values if v.strip())


def _result(subject: str, rows: list[_Row], notes: list[str], places: Mapping[str, str] | None = None) -> ScopeResult:
    places = places or {}
    return ScopeResult(
        subject=subject,
        pieces=tuple((places.get(row.segment["id"], row.place), _text(row)) for row in rows),
        notes=tuple(notes),
        reference_candidates=_candidates(rows),
    )


def _build_unit_scope(question: MentorQuestion, subject: MentorSubject, copy: Mapping[str, Any]) -> ScopeResult:
    """Jelenetek: a kijelölt vázlatpont teljes elmondandó szövege."""
    rows = [row for row in _spoken_rows(copy) if row.unit["id"] == subject.unit_id]
    if not rows:
        return ScopeResult(subject=subject.unit_id, block="unit_empty")
    return _result(subject.unit_id, rows, _passage_notes(rows, copy, question))


def _build_sermon_scope(question: MentorQuestion, subject: MentorSubject, copy: Mapping[str, Any]) -> ScopeResult:
    """Történetív: a teljes elmondandó szöveg a szerzői jelölésekkel."""
    rows = _spoken_rows(copy)
    if not rows:
        return ScopeResult(block="sermon_empty")
    places: dict[str, str] = {}
    scene_notes: dict[str, str] = {}
    for row in rows:
        marks = [label for key, label in (("turn", "Fordulat"), ("gospel", "Örömhír")) if row.segment.get(key)]
        if marks and question.allows("segment.marks"):
            places[row.segment["id"]] = f"{row.place}; a lelkész jelölése: {', '.join(marks)}"
        parts = []
        role = scene_role_label(row.scene) if question.allows("scene.role") else ""
        if role:
            parts.append(f"szerepe: {role}")
        if question.allows("scene.tension") and row.scene.get("tension") in TENSION_LEVELS:
            parts.append(f"feszültsége: {row.scene['tension']}/{TENSION_LEVELS[-1]}")
        if parts:
            scene_notes[row.scene["id"]] = f"{row.place} {', '.join(parts)}"
    notes = _passage_notes(rows, copy, question) + list(scene_notes.values())
    return _result("", rows, notes, places)


def _build_motif_scope(question: MentorQuestion, subject: MentorSubject, copy: Mapping[str, Any]) -> ScopeResult:
    """Képrács: egy motívum előfordulásai. A megjelenés és a jelentés
    szabad szövege nem megy ki, csak a hely és a jelölés."""
    motif = next((m for m in copy.get("motifs", []) if m.get("id") == subject.motif_id), None)
    if motif is None:
        return ScopeResult(block="motif_missing")
    units, scenes = _positions(copy)
    marks_labels = {"first": "Megjelenik", "return": "Visszatér"}
    whole_units: set[str] = set()
    single_scenes: set[str] = set()
    notes = [f"A vizsgált motívum: {str(motif.get('name') or '').strip()}"]
    for step in motif_track(copy, motif["id"]):
        marks = [marks_labels[m] for m in step["marks"]]
        for occurrence in step["occurrences"]:
            scene_id = str(occurrence.get("scene_id") or "")
            if scene_id in scenes:
                single_scenes.add(scene_id)
                place = scenes[scene_id]
            else:
                whole_units.add(step["unit"]["id"])
                place = units[step["unit"]["id"]]
            development = MOTIF_DEVELOPMENT_LABELS.get(str(occurrence.get("development") or ""))
            labels = marks + ([development] if development else [])
            notes.append(f"Előfordulás: {place}" + (f" · {', '.join(labels)}" if labels else ""))
            marks = []  # az automatikus jelzés a vázlatpont első előfordulásáé
    rows = [
        row
        for row in _spoken_rows(copy)
        if row.scene["id"] in single_scenes or row.unit["id"] in whole_units
    ]
    if not rows:
        return ScopeResult(subject=motif["id"], block="motif_empty")
    return _result(motif["id"], rows, notes + _passage_notes(rows, copy, question))


def _build_rehearsal_scope(question: MentorQuestion, subject: MentorSubject, copy: Mapping[str, Any]) -> ScopeResult:
    """Halláspróba: pontosan az, ami az olvasónézetben most látszik
    (``reading_html``; az egyezést teszt őrzi)."""
    _units, scenes = _positions(copy)
    rows = [
        _Row(unit, scene, segment, scenes[scene["id"]])
        for unit, scene, segment in ordered_segments(copy)
        if (not subject.scene_id or scene["id"] == subject.scene_id)
        and str(segment.get("text") or "").strip()
        and not (segment.get("is_image") and segment["id"] in subject.hidden_ids)
    ]
    if not rows:
        return ScopeResult(subject=subject.scene_id, block="rehearsal_empty")
    return _result(subject.scene_id, rows, [])


ScopeBuilder = Callable[[MentorQuestion, MentorSubject, Mapping[str, Any]], ScopeResult]

_SCOPE_BUILDERS: dict[str, ScopeBuilder] = {
    "unit": _build_unit_scope,
    "sermon": _build_sermon_scope,
    "motif": _build_motif_scope,
    "rehearsal": _build_rehearsal_scope,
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
    view: str,
    subject: MentorSubject,
    copy: Mapping[str, Any],
    bible: BibleInput,
    main_idea: str = "",
    intent: str = INTENT_OBSERVATION,
) -> MentorRequest:
    """A mentorkérés összeállítása helyi előellenőrzéssel.

    Mindig ``MentorRequest``-et ad; ha nem küldhető, a ``block`` mező
    mondja meg, miért. A munkapéldányt nem módosítja. Hiányzó bibliai
    szöveg nem akadály: ilyenkor a mentor a nézet szempontjánál marad.
    """
    found = package.for_view(view)
    module, question = found if found else (None, None)
    base = MentorRequest(
        module_id=module.id if module else "",
        question_id=question.id if question else "",
        view=view,
        rules_version=package.rules_version(module) if module else "",
        intent=intent,
        copy_id=str(copy.get("id") or "") if isinstance(copy, Mapping) else "",
        subject_id=view,
    )
    builder = _SCOPE_BUILDERS.get(question.scope) if question else None
    if module is None or question is None or builder is None or not isinstance(copy, Mapping):
        return _blocked(base, "module_unavailable")
    if intent not in question.intents:
        return _blocked(base, "intent_unknown")

    scope = builder(question, subject, copy)
    base = replace(base, subject_id=f"{view}:{scope.subject}")
    if scope.block:
        return _blocked(base, scope.block)
    request = replace(
        base,
        pieces=tuple(TextPiece(f"r{i}", place, text) for i, (place, text) in enumerate(scope.pieces, start=1)),
        notes=scope.notes,
        main_idea=str(main_idea or "").strip() if question.allows("sermon.main_idea") else "",
    )
    request = _finish(_with_bible(request, bible, scope.reference_candidates))
    if request.context_chars > module.max_context_chars:
        return _blocked(request, "too_large")
    return request


def _with_bible(request: MentorRequest, bible: BibleInput, candidates: tuple[str, ...]) -> MentorRequest:
    state = _inspect_bible(bible)
    if state.block:
        return replace(request, bible_note=BIBLE_NOTES[state.block])
    selected, missing = _select_verses(candidates, state.parsed, {n for n, _ in state.verses})
    if not selected:
        return replace(request, bible_note=BIBLE_NOTES["no_verses_selected"], missing_references=missing)
    chosen = [(n, t) for n, t in state.verses if n in selected]
    return replace(
        request,
        verses=tuple(
            VersePiece(id=f"v{i}", number=n, label=_verse_label(state.parsed, n), text=t)
            for i, (n, t) in enumerate(chosen, start=1)
        ),
        missing_references=missing,
        translation_label=MANUAL_TEXT_TRANSLATION_LABEL
        if bible.is_manual
        else (bible.translation or "fordítás megnevezése nélkül"),
        is_manual_text=bible.is_manual,
        passage_reference=bible.reference,
    )


def with_bible_and_stamp(request: MentorRequest, bible: BibleInput, candidates: tuple[str, ...]) -> MentorRequest:
    """Versek és lenyomatok egy máshol összeállított kéréshez (MI-segéd).

    Itt az azonosító maga a versszám („v33” a 33. vers): egy kérésben egy
    fejezet állhat, így egyértelmű, és nem téveszthető össze a sorszámmal."""
    request = _with_bible(request, bible, candidates)
    return _finish(replace(request, verses=tuple(replace(v, id=f"v{v.number}") for v in request.verses)))


def _finish(request: MentorRequest) -> MentorRequest:
    """Lenyomatok és méret — a tényleges kérésanyagból."""
    text_payload = {
        "subject_id": request.subject_id,
        "pieces": [[p.place, p.text] for p in request.pieces],
        "author_lines": list(request.author_lines),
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
    chars = sum(len(p.place) + len(p.text) for p in request.pieces)
    chars += sum(len(v.label) + len(v.text) for v in request.verses)
    chars += sum(len(line) for line in request.author_lines)
    return replace(
        request,
        text_fingerprint=text_fp,
        source_fingerprint=source_fp,
        request_fingerprint=request_fp,
        context_chars=chars,
    )


__all__ = [
    "BIBLE_NOTES",
    "BLOCK_MESSAGES",
    "BibleInput",
    "MANUAL_TEXT_TRANSLATION_LABEL",
    "MentorBlock",
    "MentorRequest",
    "MentorSubject",
    "SOURCE_TYPE_USER_OVERRIDE",
    "STALENESS_CURRENT",
    "STALENESS_STALE",
    "STALENESS_TEXT_CHANGED",
    "TextPiece",
    "VersePiece",
    "WHOLE_PASSAGE_MAX_VERSES",
    "bible_input_from_snapshot",
    "build_request",
    "compare_stamp",
    "count_sentences",
    "count_words",
    "parse_numbered_verses",
    "scope_builders",
    "sentence_spans",
    "split_sentences",
    "with_bible_and_stamp",
]
