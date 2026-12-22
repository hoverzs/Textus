"""Vágóasztal — homiletikai mentor: a látható szöveg helyi ellenőrzése.

Három, egymástól független kérdésre felel, hálózat és Streamlit nélkül:

1. **Bibliai idézet.** Az idézőjeles részlet fajtáját az dönti el, hol
   találhatók meg a szavai. Bibliai idézetnél pontos egyezés kell; a
   kéziratból vett idézetre és a kiemelt kifejezésre nincs általános
   bibliai egyezésvizsgálat.
2. **Szó szerinti egyezés.** Ilyet a mentor csak akkor állíthat, ha az
   idézett részlet a versben és a kéziratban is pontosan megvan.
3. **Belső azonosító.** A látható szövegben maradt ``v1``/``r1`` jelölést
   kizárólag az adott kérés megfeleltetése oldja fel (``v2`` → a kérésben
   v2 alatt küldött vers száma, soha nem „2. vers”). Ismeretlen vagy nem
   feloldható azonosító esetén a válasz nem jelenhet meg.

A modul nem dönt szakmai állapotról, és nem írja át a mentor állítását.
Idézőjelek közé soha nem nyúl. A kimenete kód, szöveget nem naplóz:

- ``problems``: elutasításra okot adó szabálysértés;
- ``notices``: mérésre szolgáló jelzés, elutasítás nélkül.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from cutting_table_mentor_context import MentorRequest, VersePiece, sentence_spans
from cutting_table_mentor_rules import VISIBLE_TEXT_FIELDS

# Elutasítás
QUOTE_ALTERED = "quote_altered"  # megváltoztatott bibliai idézet
QUOTE_WRONG_VERSE = "quote_wrong_verse"  # pontos szavak, de másik vers mellé írva
QUOTE_UNSENT_VERSE = "quote_unsent_verse"  # emlékezetből idézett, át nem adott vers
QUOTE_MISATTRIBUTED = "quote_misattributed"  # a kézirat szavai igehellyel, bibliaiként
QUOTE_NEGATION_CUT = "quote_negation_cut"  # a kivágás tagadószót tüntet el
LITERAL_CLAIM = "literal_claim_unverified"  # nem igazolható szó szerinti egyezés
ID_UNKNOWN = "id_unknown_in_text"  # a kérésben nem szereplő azonosító
ID_UNRESOLVED = "id_unresolved"  # biztonsággal nem feloldható azonosító
TEXT_PROBLEMS: frozenset[str] = frozenset(
    {
        QUOTE_ALTERED,
        QUOTE_WRONG_VERSE,
        QUOTE_UNSENT_VERSE,
        QUOTE_MISATTRIBUTED,
        QUOTE_NEGATION_CUT,
        LITERAL_CLAIM,
        ID_UNKNOWN,
        ID_UNRESOLVED,
    }
)

# Jelzés
ID_RESOLVED = "id_resolved"  # azonosító maradt a szövegben, a kérés alapján feloldva
MANUSCRIPT_INEXACT = "manuscript_quote_inexact"  # a kézirat szavai kissé eltérő alakban
QUOTE_UNBALANCED = "quote_unbalanced"  # páratlan idézőjel

# A hasonlóság alapú vizsgálat határai (mérés: technikai terv, 3. pont).
SIMILARITY_THRESHOLD = 0.75
SIMILARITY_MIN_WORDS = 3

_NEGATIONS = frozenset({"nem", "ne", "sem", "se"})


@dataclass(frozen=True)
class TextReview:
    problems: tuple[str, ...] = ()
    notices: tuple[str, ...] = ()
    texts: Mapping[str, str | None] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Szavak és egyezés
# ---------------------------------------------------------------------------


def tokens(text: str) -> list[str]:
    """Összevetési alak: szavak sorrendben. A kis- és nagybetű, a
    központozás, a szóköz és az idézőjel formája nem számít."""
    return re.findall(r"\w+", unicodedata.normalize("NFC", str(text or "")).lower())


def _positions(needle: Sequence[str], hay: Sequence[str], start: int = 0) -> Iterator[int]:
    size = len(needle)
    for i in range(start, len(hay) - size + 1):
        if list(hay[i : i + size]) == list(needle):
            yield i


def _match(quote: str, text: str) -> str:
    """``exact`` / ``negation_cut`` / ``""``. A „…” kihagyást jelöl: a
    részeknek sorrendben kell meglenniük."""
    parts = [p for p in (tokens(part) for part in re.split(r"…|\.\.\.", quote)) if p]
    if not parts:
        return ""
    hay = tokens(text)
    found = ""
    for first in _positions(parts[0], hay):
        starts, end = [first], first + len(parts[0])
        for part in parts[1:]:
            nxt = next(_positions(part, hay, end), None)
            if nxt is None:
                break
            starts.append(nxt)
            end = nxt + len(part)
        if len(starts) < len(parts):
            continue
        # Egyetlen kiemelt szó („félj”) nem állítás: ott a tagadás levágása nem hiba.
        words = sum(len(p) for p in parts)
        if words > 1 and any(i > 0 and hay[i - 1] in _NEGATIONS for i in starts):
            found = "negation_cut"
            continue
        return "exact"
    return found


def similarity(quote: str, text: str) -> float:
    """A legjobban illeszkedő, hasonló hosszú szövegrész karakterhasonlósága."""
    needle, hay = tokens(quote), tokens(text)
    if not needle or not hay:
        return 0.0
    joined = " ".join(needle)
    best = 0.0
    for size in {max(1, len(needle) - 1), len(needle), len(needle) + 1}:
        for i in range(max(1, len(hay) - size + 1)):
            matcher = difflib.SequenceMatcher(None, joined, " ".join(hay[i : i + size]), autojunk=False)
            if matcher.quick_ratio() > best:
                best = max(best, matcher.ratio())
    return best


def _verse_texts(verses: Sequence[VersePiece]) -> list[str]:
    """A versek egyenként, majd az egymást követő versek egybefűzve (egy
    idézet átnyúlhat a következő versbe)."""
    texts = [v.text for v in verses]
    run: list[VersePiece] = []
    for verse in verses:
        if run and verse.number != run[-1].number + 1:
            if len(run) > 1:
                texts.append(" ".join(v.text for v in run))
            run = []
        run.append(verse)
    if len(run) > 1:
        texts.append(" ".join(v.text for v in run))
    return texts


def _best_match(quote: str, texts: Sequence[str]) -> str:
    results = {_match(quote, t) for t in texts}
    return "exact" if "exact" in results else "negation_cut" if "negation_cut" in results else ""


# ---------------------------------------------------------------------------
# Idézőjelek
# ---------------------------------------------------------------------------

_CLOSERS = {"„": "”“\"", "“": "”", "»": "«", "«": "»", "‚": "’‘", '"': '"'}


@dataclass(frozen=True)
class QuoteSpan:
    start: int  # a nyitójel helye
    end: int  # a zárójel utáni hely
    text: str


def find_quotes(text: str) -> tuple[list[QuoteSpan], bool]:
    """A legkülső idézőjeles részletek és az, hogy minden pár teljes-e."""
    spans: list[QuoteSpan] = []
    balanced = True
    i = 0
    while i < len(text):
        closers = _CLOSERS.get(text[i])
        if closers is None:
            i += 1
            continue
        opener, depth, j = text[i], 1, i + 1
        while j < len(text):
            if text[j] in closers:
                depth -= 1
                if depth == 0:
                    break
            elif text[j] == opener:
                depth += 1
            j += 1
        if j >= len(text):
            balanced = False
            i += 1
            continue
        spans.append(QuoteSpan(i, j + 1, text[i + 1 : j]))
        i = j + 1
    return spans, balanced


# ---------------------------------------------------------------------------
# Bibliai idézet
# ---------------------------------------------------------------------------

_BRACKET_RE = re.compile(r"\s*[,.]?\s*\(([^()]{1,60})\)")
_ID_RE = re.compile(r"\b[vr]\d+\b")
# „12,9”, „12,9–10”, „9. vers”, „6–8. vers”
_CHAPTER_VERSE_RE = re.compile(r"(?P<chapter>\d+)\s*[,:]\s*(?P<a>\d+)(?:\s*[-–]\s*(?P<b>\d+))?")
_VERSE_RE = re.compile(r"(?P<a>\d+)\.?(?:\s*[-–]\s*(?P<b>\d+)\.?)?\s*vers")


def _attached_verses(text: str, end: int, request: MentorRequest) -> set[int] | None:
    """Az idézet után közvetlenül, zárójelben álló igehely versszámai;
    ``None``, ha nincs ilyen. Át nem adott vagy más szakaszhoz tartozó
    vers esetén is ad számot (a más szakaszt negatív szám jelöli)."""
    bracket = _BRACKET_RE.match(text, end)
    if bracket is None:
        return None
    inner = bracket.group(1)
    ids = _ID_RE.findall(inner)
    by_id = {v.id: v.number for v in request.verses}
    if ids and all(i in by_id for i in ids):
        numbers = [by_id[i] for i in ids]
        return set(range(min(numbers), max(numbers) + 1)) if re.search(r"\d\s*[-–]\s*v", inner) else set(numbers)
    match = _CHAPTER_VERSE_RE.search(inner)
    if match:
        a, b = int(match["a"]), int(match["b"] or match["a"])
        prefix = re.sub(r"\s+", "", inner[: match.end("chapter")]).casefold()
        labels = [re.sub(r"\s+", "", v.label.split(",")[0]).casefold() for v in request.verses]
        same = any(label == prefix or (prefix.isdigit() and label.endswith(prefix)) for label in labels)
        return set(range(a, b + 1)) if same else {-1}
    match = _VERSE_RE.search(inner)
    if match:
        a, b = int(match["a"]), int(match["b"] or match["a"])
        return set(range(a, b + 1))
    return None


def _mentions_negation(text: str, span: QuoteSpan) -> bool:
    """A mentor maga jelzi a tagadást: „a »nem« szó…”, „a tagadás…”, vagy
    a tagadószó közvetlenül az idézet előtt áll."""
    before = tokens(text[: span.start])
    if before and before[-1] in _NEGATIONS:
        return True
    others, _ = find_quotes(text)
    return "tagad" in text.casefold() or any(tokens(q.text) and set(tokens(q.text)) <= _NEGATIONS for q in others)


def _sentence_around(text: str, position: int) -> tuple[int, int]:
    for a, b in sentence_spans(text):
        if a <= position < b:
            return a, b
    return 0, len(text)


def _check_quote(text: str, span: QuoteSpan, request: MentorRequest) -> tuple[str, str]:
    """(elutasítási kód, jelzés) — mindkettő lehet üres."""
    quote = span.text
    words = len(tokens(quote))
    if not words:
        return "", ""
    pieces = [p.text for p in request.pieces]
    if request.main_idea:
        pieces.append(request.main_idea)
    in_manuscript = any(_match(quote, t) for t in pieces)

    # 1. Közvetlenül hozzákapcsolt igehely: bibliai idézetnek szánt szöveg.
    attached = _attached_verses(text, span.end, request)
    if attached is not None:
        named = [v for v in request.verses if v.number in attached]
        if not named:
            # A lelkész idézete egy át nem adott vers mellett megnevezhető
            # (hiányzó forrás), emlékezetből idézni viszont nem szabad.
            return ("", "") if in_manuscript else (QUOTE_UNSENT_VERSE, "")
        result = _best_match(quote, _verse_texts(named))
        if result == "exact":
            return "", ""
        if result == "negation_cut":
            return ("", "") if _mentions_negation(text, span) else (QUOTE_NEGATION_CUT, "")
        if _best_match(quote, _verse_texts(request.verses)) == "exact":
            return QUOTE_WRONG_VERSE, ""
        if in_manuscript:
            a, b = _sentence_around(text, span.start)
            outside = tokens(text[a : span.start] + " " + text[span.end : b])
            negated = any(t in _NEGATIONS or t.startswith("nincs") for t in outside)
            return ("", "") if negated else (QUOTE_MISATTRIBUTED, "")
        return QUOTE_ALTERED, ""

    # 2–3. Pontosan szerepel egy átadott versben vagy a kéziratban.
    result = _best_match(quote, _verse_texts(request.verses))
    if result == "exact" or in_manuscript:
        return "", ""
    if result == "negation_cut":
        return ("", "") if _mentions_negation(text, span) else (QUOTE_NEGATION_CUT, "")

    # 4. Feltűnően hasonlít egy vershez, de nem pontos.
    if words >= SIMILARITY_MIN_WORDS:
        to_verse = max((similarity(quote, t) for t in _verse_texts(request.verses)), default=0.0)
        to_manuscript = max((similarity(quote, t) for t in pieces), default=0.0)
        if to_manuscript >= SIMILARITY_THRESHOLD and to_manuscript >= to_verse:
            return "", MANUSCRIPT_INEXACT
        if to_verse >= SIMILARITY_THRESHOLD:
            return QUOTE_ALTERED, ""
    # 5. Kiemelt kifejezés.
    return "", ""


# ---------------------------------------------------------------------------
# Szó szerinti egyezés
# ---------------------------------------------------------------------------

_LITERAL_RE = re.compile(r"szó\s+szerint|szóról\s+szóra|betű\s+szerint|betűre", re.IGNORECASE)
# Két szöveg egyezését állító szavak: a részlet mindkettőben kell.
_EQUALITY_RE = re.compile(r"egyez|azonos|megfelel|ugyanaz|ugyanúgy|ugyanígy|vissza|átve[sv]|követ|őriz|őrz", re.IGNORECASE)
# Egy szöveg tényleges szavait állító szavak: a megnevezett szövegben kell.
_WORDING_RE = re.compile(r"\báll\b|olvasható|szerepel|mondja|szól\b|tartalmaz|megtalál", re.IGNORECASE)
_OPEN_RE = re.compile(
    r"\b(?:nem|sem|nincs\w*|ne|ha|akkor|vajon|nélkül|kell|kellene|szükség\w*|lenne|volna|"
    r"hiány\w*|ellenőriz\w*|bizonytalan\w*|elt[ée]r\w*|helyett|különb\w*)\b|-e\b",
    re.IGNORECASE,
)
_NOT_ONLY_RE = re.compile(r"\bnem\s*(?:csak|csupán)\b", re.IGNORECASE)
_OWN_TEXT_RE = re.compile(r"kézirat|mondatod|részlet|szöveged|\bíro[dm]|idéze[dl]|nálad|prédikáció", re.IGNORECASE)
_VERSE_TEXT_RE = re.compile(r"\bvers|\bige|bibli|fordítás|\bv\d+\b|\d+,\d+", re.IGNORECASE)
_CLAUSE_SPLIT_RE = re.compile(r"[,;–—]|\bés\b|\bde\b")
_WORD_FOCUS_RE = re.compile(r"\bszó(?!\s+szerint|ról\s+szóra)|\bszav|kifejezés", re.IGNORECASE)


def _literal_claim_fails(field_name: str, sentence: str, status: str, request: MentorRequest) -> bool:
    quotes, _ = find_quotes(sentence)
    # Az idézetek belseje nem befolyásolhatja a tagolást és a tagadást.
    masked = "".join(
        "\x01" * (b - a) if inside else sentence[a:b] for a, b, inside in _pieces_of(sentence, quotes)
    )
    if not _LITERAL_RE.search(masked) or masked.rstrip(" \"”)").endswith("?"):
        return False
    bounds = [0, *[m.start() for m in _CLAUSE_SPLIT_RE.finditer(masked)], len(masked)]
    clauses = list(zip(bounds, bounds[1:], strict=False))
    for index, (a, b) in enumerate(clauses):
        if not _LITERAL_RE.search(masked[a:b]):
            continue
        # „Nem tudom ellenőrizni, hogy szó szerint egyezik” — a főmondat is számít.
        if index and re.match(r"[,;–—\s]*(?:hogy|amely|ami)", masked[a:b]):
            a = clauses[index - 1][0]
        clause = _NOT_ONLY_RE.sub(" ", masked[a:b])
        if _OPEN_RE.search(clause):
            continue
        equality, wording = bool(_EQUALITY_RE.search(clause)), bool(_WORDING_RE.search(clause))
        if not (equality or wording or (status == "megtartando" and field_name != "proba")):
            continue  # kérés vagy leírás („szó szerint idézel…”), nem igazolás
        named = [q.text for q in quotes if a <= q.start < b] or [q.text for q in quotes]
        verses = _verse_texts(request.verses)
        pieces = [p.text for p in request.pieces]
        if wording and not equality and named:
            own_only = _OWN_TEXT_RE.search(clause) and not _VERSE_TEXT_RE.search(clause)
            source = pieces if own_only else verses
            if all(_best_match(q, source) == "exact" for q in named):
                continue
            return True
        word_focus = bool(_WORD_FOCUS_RE.search(clause))
        verified = bool(named) and all(
            _best_match(q, verses) == "exact"
            and _best_match(q, pieces) == "exact"
            and (word_focus or len(tokens(q)) > 1)
            for q in named
        )
        if not verified:
            return True
    return False


# ---------------------------------------------------------------------------
# Belső azonosítók
# ---------------------------------------------------------------------------

_SUFFIXES = {
    "t": "et", "et": "et", "at": "et", "ot": "et", "öt": "et",
    "ben": "ben", "ban": "ben", "ből": "ből", "ból": "ből", "be": "be", "ba": "be",
    "hez": "hez", "hoz": "hez", "höz": "hez", "re": "re", "ra": "re", "ről": "ről", "ról": "ről",
    "nek": "nek", "nak": "nek", "vel": "sel", "val": "sel", "nél": "nél", "nál": "nél",
    "től": "től", "tól": "től", "ig": "ig", "ért": "ért",
}  # fmt: skip
_ADJECTIVE_SUFFIXES = frozenset({"es", "as", "os", "ös"})
_REFERENCE_RE = re.compile(
    r"(?P<article>\b[Aa]z?\s)?"
    r"(?P<ids>\b[vr]\d+\b(?:(?:\s*[–\-,/]\s*|\.|\s+és\s+)[vr]\d+\b)*)"
    r"(?:-(?P<suffix>[a-záéíóöőúüű]+)\b)?"
    r"(?P<marker>\s(?:azonosítójú|számú|jelű))?"
    r"(?P<noun>\s(?:igevers|vers|mondat|részlet|szöveg|forrás)[a-záéíóöőúüű]*)?"
)
_MORE_REFERENCES_RE = re.compile(r"\s*(?:,|és|valamint|illetve)\s+(?:az?\s+)?v\d")


def _article(number: int) -> str:
    # az 1. (első), az 5. (ötödik), az 50–59. (ötven…)
    return "az" if number in (1, 5) or 50 <= number <= 59 else "a"


def _number_list(numbers: Sequence[int]) -> str:
    groups: list[list[int]] = []
    for number in sorted(set(numbers)):
        if groups and number == groups[-1][-1] + 1:
            groups[-1].append(number)
        else:
            groups.append([number])
    parts = [f"{g[0]}–{g[-1]}." if len(g) > 1 else f"{g[0]}." for g in groups]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " és " + parts[-1]


def _resolve_plain(text: str, request: MentorRequest, own_words: frozenset[str]) -> tuple[str, list[str], int]:
    """Idézőjelen kívüli szövegrész azonosítóinak feloldása."""
    numbers = {v.id: v.number for v in request.verses}
    problems: list[str] = []
    resolved = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal resolved
        ids = _ID_RE.findall(match["ids"])
        article, suffix = match["article"] or "", match["suffix"] or ""
        marker, noun = match["marker"] or "", match["noun"] or ""

        def fail(code: str) -> str:
            problems.append(code)
            return match.group(0)

        if own_words & set(ids):
            # A kéziratban is áll ilyen jelölés: nem tudható, melyikről van szó.
            return fail(ID_UNRESOLVED)
        if ids == [request.target_id] and not suffix and not marker and noun.strip().startswith(
            ("mondat", "részlet", "szöveg")
        ):
            resolved += 1
            lead = ("A " if article.startswith("A") else "a ") if article else ""
            return f"{lead}kijelölt{noun}"
        if not all(i in numbers or i in request.piece_ids for i in ids):
            return fail(ID_UNKNOWN)
        if not all(i in numbers for i in ids):
            return fail(ID_UNRESOLVED)
        if re.search(r"\d\s*[–\-]\s*v", match["ids"]):
            order = [v.id for v in request.verses]
            first, last = order.index(ids[0]), order.index(ids[-1])
            if len(ids) != 2 or first > last:
                return fail(ID_UNRESOLVED)
            ids = order[first : last + 1]

        is_verse_noun = noun.strip().startswith(("vers", "igevers"))
        if suffix in _ADJECTIVE_SUFFIXES and is_verse_noun:
            tail = noun
        elif suffix:
            if suffix not in _SUFFIXES or marker or is_verse_noun:
                return fail(ID_UNRESOLVED)
            tail = " vers" + _SUFFIXES[suffix] + noun
        elif is_verse_noun:
            tail = noun
        elif noun.strip() == "forrás":
            tail = " vers"
        elif marker or noun.strip().startswith("forrás"):
            return fail(ID_UNRESOLVED)
        elif _MORE_REFERENCES_RE.match(text, match.end()):
            tail = ""  # „a v1–v3 és a v4 verset” → „a 10–12. és a 13. verset”
        else:
            tail = " vers" + noun
        values = [numbers[i] for i in ids]
        lead = ""
        if article:
            lead = _article(min(values))
            lead = (lead.capitalize() if article[0] == "A" else lead) + " "
        resolved += 1
        return lead + _number_list(values) + tail

    return _REFERENCE_RE.sub(replace, text), problems, resolved


def _pieces_of(text: str, quotes: Sequence[QuoteSpan]) -> Iterator[tuple[int, int, bool]]:
    position = 0
    for quote in quotes:
        yield position, quote.start, False
        yield quote.start, quote.end, True
        position = quote.end
    yield position, len(text), False


def resolve_ids(text: str, request: MentorRequest) -> tuple[str, list[str], int]:
    """(megjeleníthető szöveg, hibakódok, feloldott jelölések száma).

    Az idézőjeles részek betűre változatlanok maradnak. Ha egy azonosító a
    lelkész saját, pontosan idézett szövegének része, az nem hiba."""
    own = [p.text for p in request.pieces] + [request.main_idea]
    own_words = frozenset(i for t in own for i in _ID_RE.findall(t))
    quotes, _ = find_quotes(text)
    out: list[str] = []
    problems: list[str] = []
    count = 0
    known = request.verse_ids | request.piece_ids
    for a, b, inside in _pieces_of(text, quotes):
        part = text[a:b]
        if inside:
            ids = _ID_RE.findall(part)
            if ids and not any(_match(part, t) for t in own):
                problems.append(ID_UNRESOLVED if set(ids) <= known else ID_UNKNOWN)
            out.append(part)
            continue
        new, found, resolved = _resolve_plain(part, request, own_words)
        out.append(new)
        problems += found
        count += resolved
    return "".join(out), problems, count


# ---------------------------------------------------------------------------
# A teljes látható szöveg
# ---------------------------------------------------------------------------


def review_visible_text(answer: Mapping[str, Any], request: MentorRequest) -> TextReview:
    """A négy látható mező ellenőrzése. Szakmai állapotot nem minősít."""
    problems: list[str] = []
    notices: list[str] = []
    texts: dict[str, str | None] = {}
    status = str(answer.get("allapot") or "")
    for name in VISIBLE_TEXT_FIELDS:
        text = answer.get(name)
        if not isinstance(text, str):
            texts[name] = None
            continue
        quotes, balanced = find_quotes(text)
        if not balanced:
            notices.append(QUOTE_UNBALANCED)
        for span in quotes:
            problem, notice = _check_quote(text, span, request)
            problems += [problem] if problem else []
            notices += [notice] if notice else []
        for a, b in sentence_spans(text):
            if _literal_claim_fails(name, text[a:b], status, request):
                problems.append(LITERAL_CLAIM)
        resolved_text, found, count = resolve_ids(text, request)
        problems += found
        notices += [ID_RESOLVED] * count
        texts[name] = resolved_text
    return TextReview(tuple(dict.fromkeys(problems)), tuple(notices), texts)


__all__ = [
    "ID_RESOLVED",
    "ID_UNKNOWN",
    "ID_UNRESOLVED",
    "LITERAL_CLAIM",
    "MANUSCRIPT_INEXACT",
    "QUOTE_ALTERED",
    "QUOTE_MISATTRIBUTED",
    "QUOTE_NEGATION_CUT",
    "QUOTE_UNBALANCED",
    "QUOTE_UNSENT_VERSE",
    "QUOTE_WRONG_VERSE",
    "SIMILARITY_MIN_WORDS",
    "SIMILARITY_THRESHOLD",
    "TEXT_PROBLEMS",
    "QuoteSpan",
    "TextReview",
    "find_quotes",
    "resolve_ids",
    "review_visible_text",
    "similarity",
    "tokens",
]
