"""Vágóasztal — helyi ötletmotor a képszerű igehirdetéshez.

Tiszta Python: nincs MI-hívás, hálózat, fájlírás és Streamlit. A módszerek,
a példák és a szólista az `idea_library/` TOML-fájljaiban vannak; ez a modul
megkeresi, melyik módszer mire támaszkodhat az adott igeszakaszban, és a
talált helyre szabva adja vissza az ötletet.

Az ötlet mindig három részből áll:
- kapaszkodó: egy konkrét hely az igéből vagy a lelkész saját anyagából;
- tanács: a módszer néhány mondatban, a talált helyre szabva; önmagában is
  használható;
- példa: a Textus saját, elképzelt mintapéldája, de csak akkor, ha a témája
  valóban egyezik a találattal.

Elsőként a versek közötti kapcsolatokat keresi (`cutting_table_relations`),
az egyes szavak csak utánuk következnek. A motor nem értelmezi az igét: az
ötlet kiindulópont, a döntés a lelkészé.
"""

from __future__ import annotations

import re
import tomllib
import unicodedata
import zlib
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import cutting_table_draft as draft
import cutting_table_relations as relations

LIBRARY_DIR = Path(__file__).with_name("idea_library")
BOOK_SOURCE = "Jolyon P. Mitchell: Képszerű beszéd"
OWN_SOURCE = "A Textus saját módszere"

MAX_IDEAS = 14
MIN_IDEAS = 5
PER_METHOD = 2
# Ha az igéből kevés kapaszkodó adódik (vagy nincs betöltött szöveg).
GENERAL_METHODS = ("altalanos", "altalanos_nezopont", "altalanos_keret")
LONG_SENTENCE_WORDS = 28
# Ennél kevesebb látható dolog versenként: nem erőltetünk képet a szakaszra.
FEW_VISIBLE = 0.2

_CONCRETE = ("targy", "erintes", "hang", "mozdulat")
_PEOPLE = ("szereplo", "nev")

# Alappontszám: mennyire hálás kiindulópont a módszer, ha van mire épülnie.
# A versek közötti kapcsolatok megelőzik az egyetlen szóra épülő ötleteket.
_BASE: dict[str, int] = {
    "elmarado": 48,
    "fogalom": 52,
    "sajat_hasonlat": 52,
    "lanc": 44,
    "gondolat_ellentet": 47,
    "refren": 41,
    "szo_es_hatas": 41,
    "valtozo": 40,
    "odafordulas": 40,
    "felsorolas": 39,
    "kerdessor": 39,
    "ellentetpar": 38,
    "hiany": 37,
    "targy_utja": 35,
    "hasonlat": 33,
    "nezopont": 30,
    "reszlet": 28,
    "erintes": 28,
    "kimerevites": 29,
    "hallhato": 28,
    "ellentet": 28,
    "felismeres": 27,
    "kerdes": 26,
    "lathato": 26,
    "motivum": 25,
    "felszolitas": 25,
    "parhuzam": 15,
    "megszolitas": 10,
}


# ---------------------------------------------------------------------------
# Adatok
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Verse:
    """Egy vers; ``label`` = „20. vers” vagy több fejezetnél „45,3”."""

    number: int
    label: str
    text: str


@dataclass(frozen=True)
class IdeaContext:
    """Minden, amiből ötlet születhet. Minden mező elhagyható."""

    reference: str = ""
    book: str = ""  # a Textus könyvkódja, pl. LUK
    chapter: int = 0
    verses: tuple[Verse, ...] = ()
    main_idea: str = ""
    insights: tuple[str, ...] = ()
    thought: str = ""  # a kiválasztott kártya gondolata
    spoken: str = ""  # a kiválasztott kártya elmondandó szövege
    card_verses: frozenset[int] = frozenset()
    card_images: tuple[str, ...] = ()  # a kártyához elfogadott képek
    images: tuple[str, ...] = ()  # a többi elfogadott kép
    directions: tuple[str, ...] = ()  # a vázlat illusztrációs iránya


@dataclass(frozen=True)
class Idea:
    id: str
    method: str
    title: str
    anchor_kind: str  # „Az igéből”, „A gondolatodból” …
    anchor: str
    place: str
    advice: str
    example: str  # üres, ha nincs valóban odaillő mintapélda
    example_kind: str
    source: str
    from_book: bool
    quoted: bool = True  # a kapaszkodó szó szerinti részlet (idézőjelbe kerül)
    card: str = ""  # a módszerkártya azonosítója
    detail: str = ""  # kapcsolatnál a másik szó szerinti részlet
    related: bool = False  # a kártyára írt szöveghez kapcsolódik
    own: bool = False  # a lelkész szövegére épül: annak változásával érvényét vesztheti
    word: str = ""  # a szó, amelyre a módszer mutat
    situation: str = ""  # a módszeren belüli helyzet, amelyhez a tanács igazodik
    imagined: bool = False  # a tanács bibliai jelenetbe képzel bele valamit


@dataclass(frozen=True)
class _Word:
    surface: str
    verse: int  # a versek sorszáma a szakaszban
    index: int  # hányadik szó a versben
    category: str
    lemma: str


@dataclass
class _Hit:
    method: str
    score: float
    anchor: str = ""
    place: str = ""
    word: str = ""
    other: str = ""
    kind: str = "Az igéből"
    tags: frozenset[str] = field(default_factory=frozenset)
    key: str = ""
    # Kapcsolatnál a két szó szerinti részlet és a két hely („a 20. versben”).
    first: str = ""
    second: str = ""
    where: tuple[str, str] = ("", "")
    situation: str = ""  # a módszer `helyzet` tanácsai közül ez illik ide
    turn: int = 0  # a tanács hányadik változata szóljon


# ---------------------------------------------------------------------------
# Szólista
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")


def _load(name: str) -> dict[str, Any]:
    with (LIBRARY_DIR / name).open("rb") as handle:
        return tomllib.load(handle)


@dataclass(frozen=True)
class _Pattern:
    exact: frozenset[str]
    prefixes: tuple[str, ...]
    not_exact: frozenset[str]
    not_prefixes: tuple[str, ...]

    def matches(self, word: str) -> bool:
        if word in self.not_exact or (self.not_prefixes and word.startswith(self.not_prefixes)):
            return False
        return word in self.exact or bool(self.prefixes) and word.startswith(self.prefixes)


def _pattern(spec: str, *, fold: bool) -> _Pattern:
    parts = [p.casefold() if fold else p for p in spec.split()]
    yes = [p for p in parts if not p.startswith("-")]
    no = [p[1:] for p in parts if p.startswith("-")]
    return _Pattern(
        frozenset(p for p in yes if not p.endswith("*")),
        tuple(p[:-1] for p in yes if p.endswith("*")),
        frozenset(p for p in no if not p.endswith("*")),
        tuple(p[:-1] for p in no if p.endswith("*")),
    )


@lru_cache(maxsize=1)
def lexicon() -> dict[str, dict[str, _Pattern]]:
    raw = _load("szolista.toml")
    return {
        category: {lemma: _pattern(spec, fold=category != "nev") for lemma, spec in entries.items()}
        for category, entries in raw.items()
        if category not in ("suly", "latszik", "ellentet")
    }


@lru_cache(maxsize=1)
def _shown_by() -> dict[str, tuple[str, ...]]:
    return {theme: tuple(names.split()) for theme, names in _load("szolista.toml")["latszik"].items()}


@lru_cache(maxsize=1)
def _opposites() -> tuple[relations.OppositeSides, ...]:
    pairs = _load("szolista.toml")["ellentet"]["parok"]
    return tuple((_pattern(a, fold=True).matches, _pattern(b, fold=True).matches) for a, b in pairs)


@lru_cache(maxsize=1)
def _weights() -> dict[str, int]:
    raw = _load("szolista.toml")["suly"]
    return {w: 5 for w in raw["erős"].split()} | {w: -7 for w in raw["gyenge"].split()}


@lru_cache(maxsize=1)
def method_cards() -> dict[str, dict[str, Any]]:
    """A módszerkártyák: a helyi ötletek és az MI-segéd közös alapja."""
    return _load("modszerkartyak.toml")


@lru_cache(maxsize=1)
def methods() -> dict[str, dict[str, Any]]:
    """A helyi ötletek szövege; a forrás és az oldalszám a kártyáról jön."""
    out = {}
    for name, entry in _load("modszerek.toml").items():
        if isinstance(entry, dict):
            card = method_cards()[entry["kartya"]]
            out[name] = {**entry, "forras": card["forras"], "oldal": card.get("oldal", "")}
    return out


@lru_cache(maxsize=1)
def passage_ideas() -> tuple[dict[str, Any], ...]:
    return tuple(_load("modszerek.toml")["igehely"])


@lru_cache(maxsize=1)
def examples() -> dict[str, tuple[dict[str, Any], ...]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in _load("peldak.toml")["pelda"]:
        grouped.setdefault(item["modszer"], []).append(item)
    return {k: tuple(v) for k, v in grouped.items()}


@lru_cache(maxsize=8192)
def _classify(surface: str) -> tuple[tuple[str, str], ...]:
    """(kategória, szótári alak) párok egy szóalakhoz."""
    folded = surface.casefold()
    found = []
    for category, entries in lexicon().items():
        word = surface if category == "nev" else folded
        found += [(category, lemma) for lemma, pattern in entries.items() if pattern.matches(word)]
    return tuple(found)


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(unicodedata.normalize("NFC", text or ""))


def lemmas(text: str) -> Counter[str]:
    """A szövegben felismert szótári alakok (minden kategória)."""
    return Counter(lemma for token in _tokens(text) for _category, lemma in _classify(token))


# ---------------------------------------------------------------------------
# Versek
# ---------------------------------------------------------------------------

_VERSE_LINE_RE = re.compile(r"^(\d{1,3})(?:\.\s*|\s+)?(\D.*)$")
_CHAPTER_RE = re.compile(r"(\d+)\s*[,:]\s*\d")


# A szakasz elejére tapadt perikópacím: „A gazdag ifjú Amikor útnak indult…”
# Írásjel nélkül nagybetűs kötőszó vagy névelő csak új mondat elején állhat.
_HEADING_RE = re.compile(
    r"^[^.!?;:,„”]{4,90}? (?=(?:A|Az|És|De|Ő|Ők|Ekkor|Azután|Ezután|Miután|Amikor|Mikor|Mit|Titeket|Ezért|Mert|Ha"
    r"|Akkor|Most|Egy|Íme|Volt|Történt|Abban|Azon|Azokban|Ezek|Így|Nem|Ne) )"
)


def split_verses(passage_text: str, reference: str = "") -> tuple[Verse, ...]:
    """Versszámozott sorok. Ha a számozás újrakezdődik, új fejezet indul.
    Számozás nélküli szövegnél a sorok hely nélkül, sorrendben jönnek."""
    rows: list[tuple[int, str]] = []
    plain: list[str] = []
    for raw in unicodedata.normalize("NFC", passage_text or "").split("\n"):
        line = raw.strip()
        if not line:
            continue
        match = _VERSE_LINE_RE.match(line)
        if match:
            rows.append((int(match.group(1)), match.group(2).strip()))
        else:
            plain.append(line)
    if rows:
        rows[0] = (rows[0][0], _HEADING_RE.sub("", rows[0][1], count=1))
    if not rows:
        return tuple(Verse(0, "", text) for text in plain)
    several = any(b[0] <= a[0] for a, b in zip(rows, rows[1:]))
    start = _CHAPTER_RE.search(reference or "")
    chapter = int(start.group(1)) if start else 0
    out: list[Verse] = []
    previous = 0
    for number, text in rows:
        if out and number <= previous:
            chapter += 1 if chapter else 0
        previous = number
        label = f"{chapter},{number}" if several and chapter else f"{number}. vers"
        out.append(Verse(number, label, text))
    return tuple(out)


# A zsoltár felirata („A karmesternek: … kezdetű ének dallamára. Dávid zsoltára.”)
# nem része a zsoltárnak: nem lehet belőle kép, hang vagy szereplő.
_SUPERSCRIPTION_RE = re.compile(
    r"\b(?:karmesternek|éneklőmesternek|zsoltára|zsoltáréneke|tanítókölteménye|bizonyságtétele|Zarándokének|Zsoltárének"
    r"|Emlékeztetőül|templomszentelési ének|Hálaadó zsoltár|[Gg]rádicsok éneke|[Hh]angszerre|dallamára|szombatnapra)\b"
    r"|\b(?:Dávid|ember|emberének) (?:imádsága|éneke|dicsérete)\b|\b(?:Dávidé|Salamoné|Ászáfé|fiaié|Zsoltár|Ének)$"
    r"|^(?:Ének )?(?:magas|[Mm]ély) hangra$|^Dávidé\b|^A szeretet éneke$|\babból az időből, (?:a?mikor)\b"
)


def _without_superscription(verses: tuple[Verse, ...]) -> tuple[Verse, ...]:
    """Csak az ötletkereséshez: a versek száma, sorrendje és jele marad."""
    out: list[Verse] = []
    for verse in verses:
        goes_on = verse.number == 2 and bool(out) and out[-1].number == 1 and not out[-1].text
        if verse.number == 1 or goes_on:
            pieces = list(re.finditer(r"[^.!?]+(?:[.!?]+[”»\"]?|$)", verse.text))[:6]
            marked = [n for n, p in enumerate(pieces) if _SUPERSCRIPTION_RE.search(p.group(0).strip(" .!?”»\""))]
            # Az első felirati mondat előtt legfeljebb egy szakaszcím állhat.
            if marked and marked[0] <= 1:
                verse = replace(verse, text=verse.text[pieces[marked[-1]].end() :].strip())
        out.append(verse)
    return tuple(out)


# ---------------------------------------------------------------------------
# Találatok az igében
# ---------------------------------------------------------------------------

# Erőszakos mozdulathoz nem illenek a gondoskodó érintés példái.
_HARSH_RE = re.compile(r"\b(?:kés|kést|késsel|kard|öl[jnt]|megöl|levág|leszúr|ostor|korbács|üt[öné]|megüt|arcul|keresztre|megkövez)", re.I)
_GOD_RE = re.compile(r"\b(?:Isten|Úr|Uram|Krisztus|Jézus|Lélek|Atya)")
_SPEECH_RE = re.compile(
    r"\b(?:mondta|mondták|szólt|szóltak|felelte|felelt|válaszolt\w*|kérdezt\w*|megkérdezt\w*|így szólt|kiáltott\w*)\b"
)
_TURN_RE = re.compile(r"(?:^|(?<=[.!?;:„”»] )|(?<=, ))(?:[Dd]e|[Mm]égis|[Mm]égsem|[Aa]zonban|[Áá]m)\b[^.!?;]*")
_NOT_BUT_RE = re.compile(r"\b[Nn]em(?:csak)?\b[^.!?;:„”]{2,90}?,\s*hanem\b[^.!?;:,„”]{2,70}")
_SIMILE_RE = re.compile(
    r"\b(?:olyan\w*[^.!?;]{0,40}?\bmint\b|mint (?:a|az|egy|aki|akik|amikor)\b|hasonló\b|hasonlít\w*\b"
    r"|[Éé]n vagyok az? )[^.!?;„”]*"
)
_QUESTION_RE = re.compile(r"[^.!?:„”»«]+\?")
_PAST_ENDINGS = ("t", "ta", "te", "tak", "tek", "ták", "ték", "tam", "tem")


def _clip(text: str, limit: int = 12) -> str:
    words = text.strip(" ,;:–-„”\"'").split()
    return " ".join(words[:limit]) + (" …" if len(words) > limit else "")


def _snippet(text: str, surface: str, around: int = 4) -> str:
    """Néhány szó a találat körül, a mondat határain belül."""
    position = re.search(rf"\b{re.escape(surface)}\b", text)
    if position is None:
        return _clip(text, 9)
    start = max((text.rfind(mark, 0, position.start()) for mark in ".!?;:„”"), default=-1) + 1
    ends = [i for i in (text.find(mark, position.end()) for mark in ".!?;:„”") if i >= 0]
    sentence = text[start : min(ends) if ends else len(text)]
    offset = position.start() - start
    before, after = sentence[:offset].split(), sentence[offset:].split()
    left, right = before[-around:], after[: around + 1]
    return (
        ("… " if len(before) > around else "")
        + " ".join(left + right).strip(" ,;:–-")
        + (" …" if len(after) > around + 1 else "")
    )


def _reference(text: str) -> str:
    """„22,1–14” = „22, 1-14”"""
    return re.sub(r"[\s.]", "", text).replace("–", "-").replace("—", "-")


def _with_article(word: str) -> str:
    if word[:1].isupper():
        return word
    return ("az " if word[:1].casefold() in "aáeéiíoóöőuúüű" else "a ") + word


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " és " + items[-1]


def _places(labels: list[str]) -> str:
    """„3. vers”, „3. vers” → „3. és 7. vers”; több fejezetnél „44,3 és 45,1”."""
    labels = [label for label in labels if label]
    if not labels:
        return ""
    if len(labels) > 1 and all(label.endswith(" vers") for label in labels):
        return _join([label.removesuffix(" vers") for label in labels]) + " vers"
    return _join(labels)


def _in_verse(label: str) -> str:
    """„20. vers” → „a 20. versben”; „45,3” → „a 45,3 versben”."""
    if not label:
        return ""
    number = label.removesuffix(". vers")
    article = "az" if number.startswith("5") or re.match(r"1(?:,|$)", number) else "a"
    return f"{article} {number}. versben" if label.endswith(" vers") else f"{article} {number} versben"


_NUMBERS = dict(zip(range(3, 11), "három négy öt hat hét nyolc kilenc tíz".split()))


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


_UNNAMED = frozenset({"apa", "anya", "gyermek", "testvér", "asszony", "férfi", "jövevény", "özvegy"})
# Isten követe és az arctalan ellenség nem jó belehelyezkedési pont.
_NOT_A_VIEWPOINT = frozenset({"angyal", "ellenség"})


class _Reader:
    """Egy igeszakasz és a lelkész anyaga, egyszer végigolvasva."""

    def __init__(self, ctx: IdeaContext) -> None:
        if ctx.book.upper() == "PSA":
            ctx = replace(ctx, verses=_without_superscription(ctx.verses))
        self.ctx = ctx
        self.words: list[_Word] = [
            _Word(token, v, i, category, lemma)
            for v, verse in enumerate(ctx.verses)
            for i, token in enumerate(_tokens(verse.text))
            for category, lemma in _classify(token)
        ]
        self.card = lemmas(f"{ctx.thought} {ctx.spoken}")
        self.own = lemmas(" ".join((ctx.main_idea, *ctx.insights)))
        self.themes = Counter(w.lemma for w in self.words if w.category == "tema")
        moves = sum(1 for w in self.words if w.category in ("mozdulat", "erintes") and self._past(w))
        speech = sum(len(_SPEECH_RE.findall(v.text)) for v in ctx.verses)
        self.narrative = moves + speech >= 3 or (moves >= 1 and speech >= 1)
        self.hits: list[_Hit] = []

    @staticmethod
    def _past(word: _Word) -> bool:
        return word.surface.casefold().endswith(_PAST_ENDINGS)

    # --- pontozás ---

    def _boost(self, *found: str, verse: int | None = None) -> float:
        score = float(sum(_weights().get(lemma, 0) for lemma in found))
        score += 12 * any(self.card.get(lemma) for lemma in found)
        score += 5 * any(self.own.get(lemma) for lemma in found)
        if verse is not None and self.ctx.verses[verse].number in self.ctx.card_verses:
            score += 15
        return score

    def _add(self, method: str, bonus: float, **values: Any) -> None:
        self.hits.append(_Hit(method, _BASE[method] + bonus, **values))

    def _word_hit(self, method: str, word: _Word, bonus: float = 0.0) -> None:
        verse = self.ctx.verses[word.verse]
        self._add(
            method,
            bonus + self._boost(word.lemma, verse=word.verse),
            anchor=_snippet(verse.text, word.surface),
            place=verse.label,
            word=word.surface.casefold(),
            tags=frozenset({word.lemma}),
            key=f"{verse.label}:{word.lemma}",
        )

    # --- kapcsolatok az igén belül ---

    # Istenhez forduló beszéd csak imádságos könyvben biztosan az.
    _PRAYER_BOOKS = frozenset({"PSA", "LAM"})

    def connections(self) -> None:
        texts = [v.text for v in self.ctx.verses]

        def thing(word: str) -> str:
            return next((lemma for category, lemma in _classify(word) if category == "targy"), "")

        found = [
            *relations.echoes(texts),
            *relations.chains(texts),
            *relations.object_paths(texts, thing),
            *relations.opposites(texts, _opposites()),
            *relations.question_series(texts),
            *relations.enumerations(texts),
            *relations.word_then_effect(texts),
            *relations.absences(texts),
        ]
        if self.ctx.book.upper() in self._PRAYER_BOOKS:
            found += relations.turn_to_prayer(texts)
        for relation in found:
            self._relation(relation)

    def _relation(self, relation: relations.Relation) -> None:
        verses = [self.ctx.verses[i] for i in relation.verses]
        first, second, kind = relation.first, relation.second, relation.kind
        tags = lemmas(f"{first} {second}")
        score = 12.0 * any(self.card.get(lemma) for lemma in tags) + 5.0 * any(self.own.get(lemma) for lemma in tags)
        score += 15.0 * any(v.number in self.ctx.card_verses for v in verses)
        anchor, word, situation = first, relation.word, ""
        if kind == "elmarado":
            anchor = second
        elif kind == "lanc":
            anchor = first.replace(", ", " · ")
            score += 2.0 * (int(word) - relations.MIN_CHAIN)
            situation, first, second = self._started(relation.verses[0], first, second)
        elif kind == "refren":
            if draft.already_returns(self.ctx.spoken, first):
                situation = "kesz"
            elif relation.frame:
                situation = "keret"
            elif relation.intros:
                first, second = relation.intros
                situation = "azonos_bevezetes" if first.casefold() == second.casefold() else "bevezetes"
        elif kind == "targy_utja":
            # „csónak” a szótárban, „hajóban” az igében: az ige szava látszódjék.
            seen = next((t for t in _tokens(f"{first} {second}") if ("targy", word) in _classify(t)), word)
            shown = word if seen.casefold()[:2] == word[:2] else seen.casefold()
            anchor = f"{_capital(shown)}: {len(verses)} versben tér vissza"
            score += _weights().get(word, 0)
            word = shown
        elif kind == "ellentetpar":
            anchor = f"{first} – {second}"
            score += 3.0 * (len(verses) == 1)
        elif kind == "odafordulas":
            anchor = second
        if word.isdigit():
            word = _NUMBERS.get(int(word), word)
        self._add(
            kind,
            score,
            anchor=anchor,
            place=_places([v.label for v in verses[:4]]),
            word=word,
            first=first,
            second=second,
            where=(_in_verse(verses[0].label) or "előbb", _in_verse(verses[-1].label) or "később"),
            tags=frozenset(tags),
            key=f"{kind}:{verses[0].label}:{(relation.word if kind == 'targy_utja' else relation.first)[:24]}",
            situation=situation,
        )

    def _started(self, verse: int, first: str = "", second: str = "") -> tuple[str, str, str]:
        """Ha a lelkész szövege már ennek a versnek a mozzanatairól szól: melyiknél
        tart, és mi következik utána az igében."""
        found = draft.progress(self.ctx.spoken, self.ctx.verses[verse].text)
        return ("folytatas", *found) if found else ("", first, second)

    # --- a lelkész gondolata és az ige között ---

    def thought_and_scripture(self) -> None:
        ctx = self.ctx
        themes = [lemma for t in _tokens(ctx.thought) for category, lemma in _classify(t) if category == "tema"]
        for theme in dict.fromkeys(themes):
            shown = _shown_by().get(theme, ())
            candidates = [w for w in self.words if w.category in _CONCRETE and w.lemma in shown]
            if not candidates:
                continue
            word = max(
                candidates,
                key=lambda w: (ctx.verses[w.verse].number in ctx.card_verses, -shown.index(w.lemma), -w.verse),
            )
            verse = ctx.verses[word.verse]
            self._add(
                "fogalom",
                5.0 * (verse.number in ctx.card_verses),
                anchor=_snippet(verse.text, word.surface),
                place=verse.label,
                word=theme,
                other=word.surface.casefold(),
                tags=frozenset({word.lemma}),
                key=f"{theme}:{word.lemma}",
            )
            break
        simile = _SIMILE_RE.search(ctx.thought) or _SIMILE_RE.search(ctx.spoken)
        if simile and not re.match(r"mint a (?:többi|régi|mai)", simile.group(0)):
            self._add("sajat_hasonlat", 0.0, anchor=_clip(simile.group(0), 14), kind="A gondolatodból", key="sajat_hasonlat")
        turn = _NOT_BUT_RE.search(ctx.thought) or re.search(r"[^.!?]*,\s*(?:de|mégis|mégsem)\b[^.!?]*", ctx.thought)
        if turn and ctx.verses:
            self._add("gondolat_ellentet", 0.0, anchor=_clip(turn.group(0), 16), kind="A gondolatodból", key="fordulat")

    # --- egyetlen szóra vagy mondatra épülő módszerek ---

    def words_in_scene(self) -> None:
        seen: set[tuple[str, str]] = set()
        frozen: set[int] = set()
        for word in self.words:
            method = {"targy": "reszlet", "hang": "hallhato", "erintes": "erintes"}.get(word.category)
            if method and (method, word.lemma) not in seen:
                seen.add((method, word.lemma))
                verse_words = _tokens(self.ctx.verses[word.verse].text)
                compared = "mint" in verse_words[max(0, word.index - 3) : word.index]
                harsh = method == "erintes" and _HARSH_RE.search(self.ctx.verses[word.verse].text)
                # A szél mozgat is, nem csak hallatszik: a kimondott hang előbbre való.
                if not harsh:
                    self._word_hit(method, word, -12.0 if compared or word.lemma == "szél" else 0.0)
            still = word.category == "mozdulat" or word.lemma in ("megérintés", "ölelés", "csók", "kenet")
            if still and self.narrative and self._past(word):
                if ("kimerevites", word.lemma) not in seen:
                    seen.add(("kimerevites", word.lemma))
                    self._word_hit("kimerevites", word)
                    if word.verse not in frozen:  # egy vershez egyszer elég
                        frozen.add(word.verse)
                        hit = self.hits[-1]
                        hit.situation, hit.first, hit.second = self._started(word.verse)

    def viewpoint(self) -> None:
        people = [w for w in self.words if w.category in _PEOPLE and not self._only_mentioned(w)]
        if self.ctx.book.upper() == "JHN" and any(w.lemma == "anya" for w in people):
            # János nem nevezi meg Jézus anyját: a Jn 19,25 két Máriája más asszony,
            # az „Asszony” megszólítás pedig őt magát jelöli.
            people = [w for w in people if w.lemma not in ("Mária", "asszony")]
        if any(w.category == "nev" for w in people):
            # „Mária”, „anya” és „asszony” lehet ugyanaz az ember: ahol név is
            # van, a neveknél és a jól elkülönülő szerepeknél maradunk.
            people = [w for w in people if w.lemma not in _UNNAMED]
        order = list(dict.fromkeys(w.lemma for w in people))
        if len(order) < 2 or not self.narrative:
            return
        counts = Counter(w.lemma for w in people)
        if sum(name not in _NOT_A_VIEWPOINT for name in order) < 2:
            return
        # Akiről ritkábban esik szó; azonos számnál a később megjelenő.
        ranked = sorted(
            order,
            key=lambda n: (n in _NOT_A_VIEWPOINT, -12 * bool(self.card.get(n)) + counts[n], -order.index(n)),
        )
        shown = ", ".join(order[:5]) + (" …" if len(order) > 5 else "")
        for step, lemma in enumerate([n for n in ranked if n not in _NOT_A_VIEWPOINT][:2]):
            first = next(w for w in people if w.lemma == lemma)
            verse = self.ctx.verses[first.verse]
            self._add(
                "nezopont",
                min(len(order), 4) - 6 * step + self._boost(lemma, verse=first.verse),
                anchor=f"A szakasz szereplői: {shown}",
                place=verse.label,
                word=_with_article(lemma),
                tags=frozenset({lemma}),
                key=lemma,
            )

    def _only_mentioned(self, word: _Word) -> bool:
        """„Ábrahám Istene”, „Dávid városa”: név, de nem szereplő."""
        if word.category != "nev":
            return False
        text = self.ctx.verses[word.verse].text
        if re.search(r"\bIsten[eé]", text) and word.lemma in ("Ábrahám", "Izsák", "Jákób"):
            return True
        return bool(re.search(rf"\b{re.escape(word.surface)} (?:fi[aá]|háza|házá|város|földj|trónj|törzs|nemzets|magv|utód)", text))

    def motifs(self) -> None:
        places: dict[str, list[int]] = {}
        category: dict[str, str] = {}
        for word in self.words:
            if word.category in (*_CONCRETE, "tema"):
                spots = places.setdefault(word.lemma, [])
                category.setdefault(word.lemma, word.category)
                if word.verse not in spots:
                    spots.append(word.verse)
        followed = {lemma for h in self.hits if h.method == "targy_utja" for lemma in h.key.split(":")[2:]}
        for lemma, spots in places.items():
            if lemma in followed:
                continue  # a tárgy útja többet mond, mint a puszta ismétlődés
            if len(spots) < (3 if category[lemma] == "tema" else 2):
                continue
            where = _places([self.ctx.verses[v].label for v in spots[:4]])
            self._add(
                "motivum",
                min(2 * len(spots), 10) + self._boost(lemma) / 2,
                anchor=f"{lemma[:1].upper()}{lemma[1:]}: {len(spots)} versben tér vissza",
                place=where,
                word=f"„{lemma}”",
                tags=frozenset({lemma}),
                key=lemma,
            )

    def visible_and_invisible(self) -> None:
        things = [w for w in self.words if w.category in ("targy", "erintes") and _weights().get(w.lemma, 0) >= 0]
        themes = [w for w in self.words if w.category == "tema" and _weights().get(w.lemma, 0) >= 0]
        used: set[str] = set()
        pairs = sorted(
            ((abs(a.verse - b.verse), a, b) for a in things for b in themes if abs(a.verse - b.verse) <= 2),
            key=lambda p: (p[0] * 3 - self._boost(p[1].lemma, p[2].lemma), p[1].verse),
        )
        for distance, thing, theme in pairs:
            if thing.lemma in used or theme.lemma in used:
                continue
            used |= {thing.lemma, theme.lemma}
            verse = self.ctx.verses[thing.verse]
            other = self.ctx.verses[theme.verse]
            labels = [self.ctx.verses[v].label for v in sorted({thing.verse, theme.verse})]
            self._add(
                "lathato",
                self._boost(thing.lemma, theme.lemma, verse=thing.verse) - 3 * distance,
                anchor=f"Látható: {thing.lemma} · Láthatatlan: {theme.lemma}",
                place=_places(labels),
                word=thing.lemma,
                other=theme.lemma,
                tags=frozenset({thing.lemma, theme.lemma}),
                key=f"{thing.lemma}:{theme.lemma}",
            )
            if len(used) >= 4:
                break

    def parallels(self) -> None:
        scores: Counter[str] = Counter()
        theme_names = lexicon()["tema"]
        for name in theme_names:
            weight = min(self.themes.get(name, 0), 5) + 8 * bool(self.card.get(name)) + 4 * bool(self.own.get(name))
            if weight:
                scores[name] = weight + (_weights().get(name, 0) // 2)
        for name, weight in scores.most_common(3):
            word = next((w for w in self.words if w.lemma == name), None)
            kind, anchor, place = "Az igéből", "", ""
            for label, text in (
                ("A gondolatodból", f"{self.ctx.thought} {self.ctx.spoken}"),
                ("A fő gondolatodból", self.ctx.main_idea),
                ("Jóváhagyott felismerésedből", " ".join(self.ctx.insights)),
            ):
                surface = next((t for t in _tokens(text) if ("tema", name) in _classify(t)), "")
                if surface:
                    kind, anchor = label, _snippet(text, surface)
                    break
            else:
                if word is None:
                    continue
                verse = self.ctx.verses[word.verse]
                anchor, place = _snippet(verse.text, word.surface), verse.label
            self._add(
                "parhuzam",
                float(weight),
                anchor=anchor,
                place=place,
                word=name,
                kind=kind,
                tags=frozenset({name}),
                key=name,
            )

    def _sentence_hits(self, method: str, pattern: re.Pattern[str], limit: int = 12) -> Iterable[tuple[int, str]]:
        for index, verse in enumerate(self.ctx.verses):
            for match in pattern.finditer(verse.text):
                text = match.group(0).strip()
                if len(text.split()) >= 3:
                    yield index, _clip(text, limit)

    def sentence_shapes(self) -> None:
        for index, text in self._sentence_hits("felismeres", _TURN_RE):
            divine = bool(_GOD_RE.search(text))
            if index == 0 or not (divine or text[:1].isupper() or text[:1] in "mMáÁ"):
                continue
            self._shape("felismeres", index, text, 7.0 if divine else -4.0)
        for index, text in self._sentence_hits("ellentet", _NOT_BUT_RE, 16):
            self._shape("ellentet", index, text, 0.0)
        for index, text in self._sentence_hits("kerdes", _QUESTION_RE, 14):
            self._shape("kerdes", index, text, 0.0 if text.endswith("…") else 2.0)
        for index, verse in enumerate(self.ctx.verses):
            for match in _SIMILE_RE.finditer(verse.text):
                before = verse.text[: match.start()].rstrip(" ,").split()
                last = before[-1].casefold() if before else ""
                # „jobb, mint…”, „nem más, mint…”: összehasonlítás, nem kép.
                if match.group(0).startswith("mint") and (last.endswith(("bb", "bbak", "bbek", "bban")) or last == "más"):
                    continue
                if re.match(r"mint a (?:többi|régi|mai)", match.group(0)):
                    continue
                start = max(verse.text.rfind(mark, 0, match.start()) for mark in ".!?;:„”") + 1
                lead = verse.text[start : match.start()].split()[-4:]
                self._shape("hasonlat", index, _clip(" ".join(lead) + " " + match.group(0), 14), 0.0)

    def _shape(self, method: str, index: int, text: str, bonus: float) -> None:
        verse = self.ctx.verses[index]
        found = lemmas(text)
        extra = 4.0 if any(_weights().get(lemma, 0) > 0 for lemma in found) else 0.0
        extra += 8.0 * any(self.card.get(lemma) for lemma in found)
        if verse.number in self.ctx.card_verses:
            extra += 15.0
        self._add(
            method, bonus + extra, anchor=text, place=verse.label, tags=frozenset(found), key=f"{verse.label}:{text[:24]}"
        )

    def requests(self) -> None:
        if self.narrative:
            return  # Ott a felszólítás egy szereplőnek szól, nem a hallgatónak.
        for index, verse in enumerate(self.ctx.verses):
            tokens = _tokens(verse.text)
            # A tiltást („ne tiszteld”) nem fordítjuk felszólításba.
            word = next(
                (
                    t
                    for i, t in enumerate(tokens)
                    if _is_request(t) and not {"ne", "se", "sem"} & {w.casefold() for w in tokens[max(0, i - 2) : i]}
                ),
                "",
            )
            if word:
                self._add(
                    "felszolitas",
                    self._boost(*(lemma for _c, lemma in _classify(word)), verse=index),
                    anchor=_snippet(verse.text, word, 5),
                    place=verse.label,
                    word=word.casefold(),
                    tags=frozenset(lemmas(verse.text)),
                    key=verse.label,
                )

    _ADDRESS = frozenset("neked nektek hozzád hozzátok értetek benneteket titeket tiéd tiétek".split())

    def address(self) -> None:
        for verse in self.ctx.verses:
            word = next((t for t in _tokens(verse.text) if t.casefold() in self._ADDRESS), "")
            if word:
                self._add(
                    "megszolitas",
                    0.0,
                    anchor=_snippet(verse.text, word),
                    place=verse.label,
                    word=word.casefold(),
                    key=verse.label,
                )
                return

    def own_material(self) -> None:
        ctx = self.ctx
        for score, image in [(54, i) for i in ctx.card_images[:2]] + [(33, i) for i in ctx.images[:3]]:
            self.hits.append(
                _Hit("sajat_kep", score, _clip(image, 16), kind="Elfogadott képed", tags=frozenset(lemmas(image)), key=image[:40])
            )
        for direction in ctx.directions[:1]:
            self.hits.append(
                _Hit("vazlat_irany", 31, _clip(direction, 18), kind="A vázlatodból", tags=frozenset(lemmas(direction)), key=direction[:40])
            )
        for method, words in (("vetites", _PROJECTED), ("jelzo", _FEELING)):
            surface = next((t for t in _tokens(ctx.spoken) if t.casefold().startswith(words)), "")
            if surface:
                self.hits.append(
                    _Hit(
                        method,
                        52,
                        _snippet(ctx.spoken, surface),
                        word=surface.casefold(),
                        kind="A szövegedből",
                        tags=_ANY,
                        key=surface,
                    )
                )
        twice = draft.doubled(ctx.spoken)
        if twice:
            self.hits.append(
                _Hit("szunet", 53, _clip(twice, 16), kind="A szövegedből", tags=_ANY, key="kettozes", situation="kettozes")
            )
        question = draft.closing_question(ctx.spoken)
        if question:
            self.hits.append(
                _Hit("kerdes", 34, _clip(question, 16), kind="A szövegedből", tags=_ANY, key="sajat", situation="sajat")
            )
        longest = max(re.split(r"[.!?…\n]+", ctx.spoken or ""), key=lambda s: len(s.split()), default="")
        count = len(longest.split())
        if count >= LONG_SENTENCE_WORDS:
            self.hits.append(_Hit("szunet", 50, _clip(longest, 10), word=str(count), kind="A szövegedből", tags=_ANY, key="hossz"))

    def read(self) -> list[_Hit]:
        self.connections()
        self.thought_and_scripture()
        self.words_in_scene()
        self.viewpoint()
        self.motifs()
        self.visible_and_invisible()
        self.parallels()
        self.sentence_shapes()
        self.requests()
        self.address()
        self.own_material()
        self._take_turns()
        return self.hits

    @property
    def few_images(self) -> bool:
        """Nem jelenet, nincs saját hasonlata, és alig van benne látható dolog:
        levélrészlet, tanítás, nemzetségtábla."""
        if self.narrative or not self.ctx.verses or any(h.method == "hasonlat" for h in self.hits):
            return False
        visible = {w.lemma for w in self.words if w.category in _CONCRETE}
        return len(visible) < FEW_VISIBLE * len(self.ctx.verses)

    def without_forced_images(self) -> list[_Hit]:
        """Kép helyett a gondolat tétje, hallgatója és megmaradó mondata; az
        egyszer említett fogalomhoz itt nem kérünk hétköznapi párhuzamot."""
        kept = [
            h
            for h in self.hits
            if h.method != "lathato"
            and not (h.method == "parhuzam" and self.themes.get(h.key, 0) < 2 and not self.card.get(h.key) and not self.own.get(h.key))
        ]
        turn = zlib.crc32(_reference(self.ctx.reference).encode("utf-8"))
        return kept + [
            _Hit(method, score, kind="", tags=_ANY, key=f"keves_kep:{method}", situation="keves_kep", turn=turn)
            for method, score in zip(GENERAL_METHODS, (50, 38, 34))
        ]

    def _take_turns(self) -> None:
        """Egy módszer két ötlete ne ugyanazzal a tanáccsal szóljon. A lelkész
        szövegétől nem függ: a látható tanács írás közben nem cserélődik."""
        passage = _reference(self.ctx.reference)
        met: Counter[str] = Counter()
        themes = list(lexicon()["tema"])
        for hit in self.hits:
            # A párhuzamok sora a kártyától is függ, ezért ott a téma dönt.
            order = themes.index(hit.key) if hit.method == "parhuzam" else met[hit.method]
            hit.turn = zlib.crc32(f"{passage}{hit.method}".encode("utf-8")) + order
            met[hit.method] += 1


# A lelkész saját szövegére vagy az indulásra szóló módszer példája a fogást
# mutatja be, ezért bármely témához illik.
_ANY = frozenset({"általános"})

_REQUEST_RE = re.compile(
    r"(?:jatok|jetek|ss[ae]tok|ssetek|ssátok|ssétek|zzatok|zzetek|zzátok|zzétek|tsátok|tsétek"
    r"|gyatok|gyetek|gyétek|zzál|zzél|gyél|zz)$"
)
_REQUESTS = frozenset("menj kelj légy szeresd tiszteld félj higgy kövess jöjjetek örülj".split())
_NOT_REQUESTS = frozenset("fejetek fejeteket napjatok távozzatok távozzál".split())


def _is_request(token: str) -> bool:
    word = token.casefold()
    return word in _REQUESTS or (bool(_REQUEST_RE.search(word)) and word not in _NOT_REQUESTS)


_PROJECTED = ("kivetít", "vetít", "vászn", "dián", "képernyő")
_FEELING = (
    "megható",
    "meghatóan",
    "gyönyörű",
    "csodálatos",
    "szívszorító",
    "szeretetteljes",
    "megrendítő",
    "fájdalmas",
    "szomorú",
    "elképesztő",
)


# ---------------------------------------------------------------------------
# Kiválasztás
# ---------------------------------------------------------------------------


def _passage_specific(ctx: IdeaContext) -> list[Idea]:
    """Kidolgozott ötlet, ha minden kulcsvers betöltve és egyezik."""
    texts = {v.number: {t.casefold() for t in _tokens(v.text)} for v in ctx.verses}
    out = []
    for item in passage_ideas():
        if ctx.book.upper() != item["konyv"] or ctx.chapter != item["fejezet"]:
            continue
        if not all(set(cue.split()) <= texts.get(int(n), set()) for n, cue in item["jelszavak"].items()):
            continue
        method = methods()[item["modszer"]]
        out.append(
            Idea(
                id=f"igehely:{item['id']}",
                method=item["modszer"],
                title=item["cim"],
                anchor_kind="Az igéből",
                anchor="Ehhez az igeszakaszhoz kidolgozott ötlet",
                place=item["hely"],
                advice=item["tanacs"],
                example=item["pelda"],
                example_kind=item["jelleg"],
                source=_source(method),
                from_book=method["forras"] == "konyv",
                quoted=False,
                card=method["kartya"],
            )
        )
    return out


def _source(method: Mapping[str, Any]) -> str:
    return f"{BOOK_SOURCE}, {method['oldal']}" if method["forras"] == "konyv" else OWN_SOURCE


def _pick_example(hit: _Hit, themes: list[str], used: set[str], seed: int) -> dict[str, Any] | None:
    """Mintapélda csak akkor, ha minden témája ott van a találatban vagy a
    szakasz fő témái között, és legalább egy magában a találatban."""
    allowed = hit.tags | set(themes[:3])
    fitting: dict[int, list[dict[str, Any]]] = {}
    for item in examples().get(hit.method, ()):
        tags = set(item["temak"]) or _ANY
        if item["szoveg"] not in used and tags & hit.tags and tags <= allowed:
            fitting.setdefault(len(tags & hit.tags), []).append(item)
    if not fitting:
        return None
    best = fitting[max(fitting)]
    return best[seed % len(best)]


def _choose(ranked: list[_Hit], per_method: int = PER_METHOD, at_least: int = MIN_IDEAS) -> list[_Hit]:
    """Módszerenként egy, majd még egy találat; ugyanaz a hely és szó csak
    egyszer. Ha kevés a módszer, a legjobb maradékok is jöhetnek."""
    chosen: list[_Hit] = []
    keys: set[str] = set()
    for allowed in range(1, per_method + 1):
        for hit in ranked:
            if hit.key not in keys and sum(h.method == hit.method for h in chosen) < allowed:
                chosen.append(hit)
                keys.add(hit.key)
    for hit in ranked:
        if len(chosen) >= at_least:
            break
        if hit.key not in keys:
            chosen.append(hit)
            keys.add(hit.key)
    return chosen[:MAX_IDEAS]


_COMMON_STEMS = frozenset("isten jézus krisz ember minde akkor amiko azért ezért hogya lehet nekün nekem ahogy olyan ilyen".split())


def _content_stems(text: str) -> set[str]:
    words = (t.casefold() for t in _tokens(text))
    return {w[:5] for w in words if len(w) >= 5 and not w.startswith("szeretné")} - _COMMON_STEMS


# Ezek a helyzetek a lelkész mostani szövegéből következnek.
_FROM_THE_DRAFT = frozenset({"folytatas", "kesz", "kettozes", "sajat"})


def _relate(hits: list[_Hit], reader: _Reader) -> set[int]:
    """Mely találatok kapcsolódnak ahhoz, amit a lelkész a kártyára írt:
    ugyanaz a dolog, mozdulat vagy fogalom, vagy közös tartalmi szó."""
    written = _content_stems(f"{reader.ctx.thought} {reader.ctx.spoken}")
    started = {h.place for h in hits if h.method == "lanc" and h.situation == "folytatas"}
    out = set()
    for hit in hits:
        if hit.situation in _FROM_THE_DRAFT and hit.kind == "Az igéből":
            # Ha a mozdulatsor már folytatható, a kimerevítés ne előzze meg.
            hit.score += 10 * (hit.method != "kimerevites" or hit.place not in started)
            out.add(id(hit))
        elif hit.kind in ("A gondolatodból", "A szövegedből") or hit.method == "fogalom" or any(reader.card.get(t) for t in hit.tags):
            out.add(id(hit))
        elif written & _content_stems(f"{hit.anchor} {hit.first} {hit.second}"):
            hit.score += 10
            out.add(id(hit))
    return out


def suggest(ctx: IdeaContext) -> tuple[Idea, ...]:
    """Az ötletek a megjelenítés sorrendjében. Azonos bemenetre azonos sor;
    egymás után mindig más módszer következik, amíg van miből választani."""
    reader = _Reader(ctx)
    ideas = _passage_specific(ctx)
    seed = zlib.crc32((_reference(ctx.reference) + ctx.thought).encode("utf-8"))
    hits = reader.read()
    few_images = reader.few_images
    if few_images:
        hits = reader.without_forced_images()
    related = _relate(hits, reader)
    ideas = [replace(i, related=any(reader.card.get(t) for t in lemmas(f"{i.advice} {i.example}"))) for i in ideas]
    for hit in hits:
        # Közel azonos pontszámnál igeszakaszonként más módszer kerüljön előre.
        hit.score += (zlib.crc32(hit.method.encode("utf-8")) ^ seed) % 7
    ranked = sorted(hits, key=lambda h: -h.score)
    chosen = _choose(ranked, per_method=1, at_least=0) if few_images else _choose(ranked)
    themes = [name for name, _n in (reader.themes + reader.card + reader.card + reader.own).most_common(6)]
    used = {idea.example for idea in ideas}
    for hit in chosen:
        idea = _build(hit, _pick_example(hit, themes, used, seed))
        ideas.append(replace(idea, related=id(hit) in related))
        used.add(idea.example)
    for method in GENERAL_METHODS[: max(0, len(GENERAL_METHODS) - len(ideas))]:
        hit = _Hit(method, 0, kind="", tags=_ANY, key="általános")
        ideas.append(_build(hit, _pick_example(hit, themes, used, seed)))
        used.add(ideas[-1].example)
    return tuple(ideas)


# Ezek a módszerek a lelkész bármely mostani mondatával tovább dolgozhatnak.
_FOLLOWS_THE_TEXT = frozenset({"gondolat_ellentet", "jelzo", "parhuzam", "sajat_hasonlat", "szunet", "vetites"})


def current_version(idea: Idea, ideas: tuple[Idea, ...], ctx: IdeaContext) -> Idea | None:
    """A látható ötlet úgy, ahogyan a kártya mostani szövegére érvényes.

    A lelkész mondatára épülő ötlet szerkesztés után is a képernyőn marad.
    Ami belőle már törölt szövegre épül, az itt kimarad; ``None``, ha a
    módszernek nincs többé mire támaszkodnia."""
    listed = next((i for i in ideas if i.id == idea.id), None)
    if listed or not idea.own:
        return listed or idea
    hits = [h for h in _Reader(ctx).read() if h.method == idea.method]
    hit = next((h for h in hits if f"{h.method}:{h.key}" == idea.id), None)
    if hit is None and idea.method == "fogalom":
        # Az ige részlete megmaradt, csak a tanácsban idézett szó veszett el.
        return replace(idea, advice="") if ctx.thought.strip() or ctx.spoken.strip() else None
    if hit is None and idea.method in _FOLLOWS_THE_TEXT:
        own = [h for h in hits if h.kind not in ("Az igéből", "")]
        hit = max(own, key=lambda h: h.score, default=None)
    return replace(_build(hit, None), id=idea.id) if hit else None


def told_again(variant: str, ctx: IdeaContext, idea: Idea) -> list[str]:
    """A kártya mondatai, amelyeket a javasolt változat újra elmond (``draft.retold``)."""
    verses = [v.text for v in ctx.verses]
    index = next((n for n, v in enumerate(ctx.verses) if v.label and v.label == idea.place), None)
    return draft.retold(variant, ctx.spoken, verses, index)


# Ezeknél a kapaszkodó a motor saját összefoglalása, nem idézet.
_DESCRIBED = frozenset({"nezopont", "motivum", "lathato", "lanc", "targy_utja", "ellentetpar", "kerdessor"})


_WITH_DETAIL = frozenset({"elmarado", "valtozo", "targy_utja", "szo_es_hatas", "odafordulas"})


def _advice(method: Mapping[str, Any], hit: _Hit) -> tuple[str, bool]:
    """(a tanács szövege, bibliai jelenetbe képzel-e bele valamit)"""
    special = method.get("szavak", {})
    entry = next((text for lemma, text in special.items() if lemma in hit.tags), method["tanacs"])
    if hit.situation:
        entry = method["helyzet"][hit.situation]["tanacs"]
    if isinstance(entry, list):
        entry = entry[hit.turn % len(entry)]
    text, imagined = (entry["szoveg"], entry["elkepzelt"]) if isinstance(entry, dict) else (entry, False)
    values = {
        "szo": hit.word,
        "Szo": _capital(hit.word),
        "masik": hit.other,
        "elso": hit.first,
        "masodik": hit.second,
        "hely1": hit.where[0],
        "Hely1": _capital(hit.where[0]),
        "hely2": hit.where[1],
        "Hely2": _capital(hit.where[1]),
    }
    # Egy menetben: a beillesztett bibliai szöveg nem lehet újra helyőrző.
    return re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), text), imagined


def _build(hit: _Hit, example: Mapping[str, Any] | None) -> Idea:
    method = methods()[hit.method]
    advice, imagined = _advice(method, hit)
    return Idea(
        id=f"{hit.method}:{hit.key}",
        method=hit.method,
        title=method["helyzet"][hit.situation].get("cim", method["cim"]) if hit.situation else method["cim"],
        anchor_kind=hit.kind,
        anchor=hit.anchor,
        place=hit.place,
        advice=advice,
        example=example["szoveg"] if example else "",
        example_kind="Elképzelt mai példa" if example else "",
        source=_source(method),
        from_book=method["forras"] == "konyv",
        quoted=hit.method not in _DESCRIBED,
        card=method["kartya"],
        detail=" / ".join(t for t in (hit.first, hit.second) if t and t != hit.anchor and hit.method in _WITH_DETAIL),
        own=hit.kind not in ("Az igéből", "") or hit.method == "fogalom" or hit.situation in _FROM_THE_DRAFT,
        word=hit.word,
        situation=hit.situation,
        imagined=imagined,
    )


__all__ = [
    "BOOK_SOURCE",
    "Idea",
    "IdeaContext",
    "OWN_SOURCE",
    "Verse",
    "current_version",
    "examples",
    "lemmas",
    "lexicon",
    "method_cards",
    "methods",
    "passage_ideas",
    "split_verses",
    "suggest",
]
