"""Vágóasztal — kapcsolatok az igeszakaszon belül.

Tiszta Python, MI és hálózat nélkül. Nem szavakat keres, hanem azt, ami a
versek KÖZÖTT vagy egy mondat szerkezetében történik: egy megismételt
mondat, amelynek elmarad a vége; egymásra következő mozdulatok; egy tárgy,
amellyel mindig más történik; ellentétpár; kérdéssor; kimondott szó és ami
utána lesz.

Amit ad, az megfigyelés a szövegről, nem értelmezés: hogy MIÉRT marad el
egy félmondat vagy mit jelent az ellentét, arról nem állít semmit.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

_TOKEN_RE = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_SENTENCE_RE = re.compile(r"[^.!?]+[.!?]*[”»\"]?")
_CLAUSE_SPLIT_RE = re.compile(r"[,;:]| és ")

MIN_ECHO_WORDS = 4
MAX_MISSING_WORDS = 10
MIN_CHAIN = 4
CHAIN_CLAUSE_WORDS = 7
MIN_QUESTIONS = 3
MIN_LIST = 5


@dataclass(frozen=True)
class Relation:
    """``first``/``second``: szó szerinti részletek; ``verses``: a versek
    sorszáma a szakaszban (nem versszám)."""

    kind: str
    verses: tuple[int, ...]
    first: str
    second: str = ""
    word: str = ""
    frame: bool = False  # a szakasz ugyanezzel kezdődik és végződik
    intros: tuple[str, str] | None = None  # ami a két elhangzást bevezeti


@dataclass(frozen=True)
class Step:
    """Egy mozzanat: az igealak és a tagmondata, szó szerint."""

    action: str
    phrase: str


@dataclass(frozen=True)
class _Token:
    text: str
    start: int
    end: int

    @property
    def folded(self) -> str:
        return self.text.casefold()


def _tokens(text: str) -> list[_Token]:
    return [_Token(m.group(0), m.start(), m.end()) for m in _TOKEN_RE.finditer(text)]


def _short(text: str, limit: int = 12) -> str:
    words = text.strip(" ,;:.!–-„”\"'").split()
    return " ".join(words[:limit]) + (" …" if len(words) > limit else "")


# Az elbeszélés kötőszövete önmagában nem visszatérő mondat.
_FILLER_RE = re.compile(
    r"(?:amely|akik|amik|azonban|pedig|ezután|azután|amikor|mindnyáj|mondt|mondj|szólt|felel|válaszol|kérdez)", re.IGNORECASE
)


def _worth_echoing(run: list[_Token], text: str) -> bool:
    if sum(len(t.text) > 4 and not _FILLER_RE.match(t.text) for t in run) >= 2:
        return True
    colon = text.find(":", run[0].start, run[-1].end)
    return colon >= 0 and sum(t.start > colon for t in run) >= 2


def _core(text: str) -> str:
    """A közös részből a kimondott mondat: a bevezetés („így felelt:”) és a
    végén lógó névelő vagy kötőszó nélkül."""
    head, colon, spoken = text.partition(":")
    if colon and len(_tokens(spoken)) >= 2:
        text = spoken
    text = _first_sentence(text)
    return re.sub(r"(?:[\s,;]+(?:a|az|és|hogy|de|mert|egy))+$", "", text.strip(" ,;"))


def _first_sentence(text: str) -> str:
    """Az első teljes mondat, ha az már elég hosszú."""
    end = re.search(r"[.!?]", text)
    return text[: end.start() + (end.group(0) == "?")] if end and len(_tokens(text[: end.start()])) >= MIN_ECHO_WORDS else text


def _tail(text: str, position: int) -> str:
    """Ami a megadott hely után a mondat végéig következik."""
    end = re.search(r"[.!?;:]", text[position:])
    return text[position : position + end.start()] if end else text[position:]


# ---------------------------------------------------------------------------
# Megismételt mondat
# ---------------------------------------------------------------------------


def _longest_run(a: list[_Token], b: list[_Token]) -> tuple[int, int, int]:
    best = (0, 0, 0)
    previous = [0] * (len(b) + 1)
    for i, left in enumerate(a, start=1):
        row = [0] * (len(b) + 1)
        for j, right in enumerate(b, start=1):
            if left.folded == right.folded:
                row[j] = previous[j - 1] + 1
                if row[j] > best[0]:
                    best = (row[j], i - row[j], j - row[j])
        previous = row
    return best


_SAID_RE = re.compile(r"(?:mond|szól|felel|kérdez|kiált|válaszol|hirdet|énekel)\w*", re.IGNORECASE)


def _introduction(verse: str, spoken: str) -> str:
    """A kimondott szavak előtti bevezetés („ezt mondogatják nekem”), ha van."""
    wanted = [t.folded for t in _tokens(spoken)][:3]
    row = _tokens(verse)
    start = next((t.start for n, t in enumerate(row) if [x.folded for x in row[n : n + len(wanted)]] == wanted), -1)
    before = re.search(r"([^.!?;:„”]+):\s*[„»\"]?\s*$", verse[:start]) if start > 0 else None
    if before is None:
        return ""
    text = before.group(1).strip()
    clause = text.rsplit(",", 1)[-1].strip()
    text = clause if len(text.split()) > 8 and _SAID_RE.search(clause) else text
    text = re.sub(r"^(?:mert|és|de|hogy)\s+", "", text)
    return text if _SAID_RE.search(text) and 2 <= len(text.split()) <= 12 else ""


def _refrain(verses: Sequence[str], i: int, j: int, common: str) -> Relation:
    first = _core(common)
    intros = (_introduction(verses[i], first), _introduction(verses[j], first))
    return Relation("refren", (i, j), _short(first), intros=intros if all(intros) else None)


def echoes(verses: Sequence[str]) -> list[Relation]:
    """Elmaradó vagy megváltozó folytatás, illetve visszatérő mondat."""
    filled = [n for n, v in enumerate(verses) if v.strip()]
    frames: set[tuple[int, int]] = set()
    words = [_tokens(v) for v in verses]
    found: list[tuple[int, int, str, str, str]] = []  # (i, j, közös, folytatás i-ben, folytatás j-ben)
    for i in range(len(verses)):
        for j in range(i + 1, len(verses)):
            size, x, y = _longest_run(words[i], words[j])
            if size < MIN_ECHO_WORDS or not _worth_echoing(words[i][x : x + size], verses[i]):
                continue
            end = words[i][x + size - 1].end
            common = verses[i][words[i][x].start : end + verses[i].startswith("?", end)]
            # Ugyanaz a mondat nyitja és zárja a szakaszt, és van közte más is.
            if (i, j) == (filled[0], filled[-1]) and len(filled) >= 4 and x == 0 and y + size == len(words[j]):
                frames.add((i, j))
            found.append(
                (
                    i,
                    j,
                    common,
                    _tail(verses[i], words[i][x + size - 1].end),
                    _tail(verses[j], words[j][y + size - 1].end),
                )
            )
    out: list[Relation] = []
    # Három vagy több versben ugyanúgy kezdődő fordulat: refrén.
    openings: dict[tuple[str, ...], list[int]] = {}
    for i, j, common, *_rest in found:
        key = tuple(t.folded for t in _tokens(common)[:3])
        spots = openings.setdefault(key, [])
        spots += [n for n in (i, j) if n not in spots]
    refrains = {key: sorted(spots) for key, spots in openings.items() if len(spots) >= 3}
    # Ugyanazoknak a verseknek egy refrénje elég: a legtöbb helyen visszatérő.
    refrains = {
        key: spots
        for key, spots in refrains.items()
        if not any(other != key and set(spots) < set(wider) for other, wider in refrains.items())
    }
    in_refrain = {frozenset((i, j)) for spots in refrains.values() for i in spots for j in spots if i < j}
    for key, spots in refrains.items():
        sample = next(c for i, j, c, *_r in found if tuple(t.folded for t in _tokens(c)[:3]) == key)
        out.append(Relation("refren", tuple(spots), _short(_core(sample))))

    settled: set[int] = set()  # második előfordulás, amelyről már van biztosabb megfigyelés
    later: list[Relation] = []
    for i, j, common, tail_i, tail_j in found:
        if frozenset((i, j)) in in_refrain:
            continue
        count_i, count_j = len(_tokens(tail_i)), len(_tokens(tail_j))
        if (i, j) in frames:
            out.append(Relation("refren", (i, j), _short(_core(common)), frame=True))
            settled.add(j)
        elif 3 <= count_i <= MAX_MISSING_WORDS and not count_j and len(_tokens(common)) > MIN_ECHO_WORDS:
            out.append(Relation("elmarado", (i, j), _short(tail_i), _short(common)))
            settled.add(j)
        elif count_i and not count_j or not count_i and not count_j or _tokens_equal(tail_i, tail_j) or len(_tokens(common)) >= 8:
            out.append(_refrain(verses, i, j, common))
            settled.add(j)
        elif count_i and count_j:
            later.append(
                Relation(
                    "valtozo", (i, j), _short(f"{common}{tail_i}", 16), _short(f"{common}{tail_j}", 16), _short(common, 6)
                )
            )
    out += [r for r in later if r.verses[1] not in settled]
    return out


def _tokens_equal(a: str, b: str) -> bool:
    return [t.folded for t in _tokens(a)] == [t.folded for t in _tokens(b)]


# ---------------------------------------------------------------------------
# Egymásra következő mozdulatok
# ---------------------------------------------------------------------------

# Múlt idejű, harmadik személyű igealak végződései; a végén a hangrend és a
# rövid tagmondat zárja ki a legtöbb mellékfogást, a maradékot a lista.
_PAST_RE = re.compile(r"(?:[oeö]tt|[aáeéiíoóöőuúüűlnrjsztd]t[ae]|[lnrjsz]t|[aeoö]d[to]tt)$")
_PAST_PLURAL_RE = re.compile(r"t(?:ak|ek|ák|ék)$")
_NOT_ACTION = frozenset(
    "alatt fölött felett között előtt mellett mögött miatt iránt szerint helyett együtt itt ott amott mindent ezt azt mit "
    "amit akit kit őt fiát szent test élet part kert hét öt rejtett szeretett választott megfeszített halott volt lett "
    "voltak lettek tehát hiszen miért mert most majd mint nektek oldalt egyet magát házát kezét lábát fejét szemét "
    "szívét nevét ruháját rajta rajtuk mondott hitte hittek tiszta sátánt istent részt kificamodott meggyógyult "
    "öltöztetett egymást amint hite oltárt rézoltárt halált".split()
)
_SPEECH_ACTION_RE = re.compile(
    # beszéd, gondolat és állapot: nem látható mozdulat
    r"(?:meghalt|feltámad|elveszett|megtalál|történt|született|maradt|mondt|szólt|szólít|felelt|válaszolt|kérdezt|kiáltott|hirdet|parancsolt|beszélt|tanított|gondolt|tudt|akart|kezdt|kezdett)"
)


_NOT_PAST_RE = re.compile(r"(?:[aáeéio]t[eo]k|[^k]ért|[áé]st)$")  # „megszegitek”, „bűnökért”, „áldást”
_LEAD_RE = re.compile(r"^(?:(?:és|s|de|majd|azután|aztán|ezután|amikor|mikor|miután|akkor|ekkor)\s+)+", re.I)


def _is_past(word: str) -> bool:
    if len(word) < 3 or word in _NOT_ACTION or _NOT_PAST_RE.search(word):
        return False
    return bool(_PAST_RE.search(word) or _PAST_PLURAL_RE.search(word))


# Mellékmondat: nem a cselekménysor következő lépése.
_SIDE_CLAUSE_RE = re.compile(
    r"^(?:(?:és|de|hanem)\s+)?(?:hogy|mert|ha|míg|amíg|mint|valahányszor|ahogy\w*|ahol|ahová|ahonnan|aki\w*|ami(?!kor)\w*|amely\w*)\b", re.I
)


def _action(clause: str, first: bool = True) -> str:
    """``first``: a tagmondat a mondat elején áll, ott a nagybetű nem név."""
    words = _tokens(clause)
    if not 1 <= len(words) <= CHAIN_CLAUSE_WORDS or _SIDE_CLAUSE_RE.match(clause.strip()):
        return ""
    for token in reversed(words):
        word = token.folded
        if token.text[:1].isupper() and not (first and token is words[0]):
            continue  # tulajdonnév tárgyesetben: „Pált”
        if len(word) >= 4 and _is_past(word) and not _SPEECH_ACTION_RE.search(word):
            return token.text
    return ""


def _phrase(clause: str, action: str) -> str:
    """A tagmondat szó szerint, kötőszó nélkül: „elébe futott”, „nem felelt”.
    Az ige magában elhagyná a tagadást és azt, hová tart a mozdulat."""
    text = _LEAD_RE.sub("", clause.strip(" .!?…–-„”»«\"'"))
    return text[:1].lower() + text[1:] if text.startswith(action) else text


def steps(verse: str) -> list[Step]:
    """Egy vers minden mozzanata, sorrendben. A kettőspont után álló beszéd nem
    számít, és a puszta „látta” sem: a folytatása a mellékmondatban van."""
    out = []
    for sentence in _SENTENCE_RE.findall(re.sub(r"„[^”]*”?", " ", verse).split(":", 1)[0]):
        for position, clause in enumerate(_CLAUSE_SPLIT_RE.split(sentence)):
            word = _action(clause, first=position == 0)
            if word and not re.fullmatch(r"(?:meg)?lát(?:ta|ták|ott)", _phrase(clause, word)):
                out.append(Step(word, _phrase(clause, word)))
    return out


def chains(verses: Sequence[str]) -> list[Relation]:
    out = []
    for index, verse in enumerate(verses):
        best: list[tuple[str, str]] = []  # (igealak, tagmondat)
        for sentence in _SENTENCE_RE.findall(verse):
            if ":" in sentence:
                sentence = sentence.split(":", 1)[0]
            run: list[tuple[str, str]] = []
            for position, clause in enumerate(_CLAUSE_SPLIT_RE.split(sentence)):
                word = _action(clause, first=position == 0)
                if not word:
                    continue
                # Egyes és többes szám váltása: már más cselekszik.
                if run and bool(_PAST_PLURAL_RE.search(run[-1][0])) != bool(_PAST_PLURAL_RE.search(word)):
                    run = []
                run.append((word, _phrase(clause, word)))
                if len({w for w, _p in run}) > len({w for w, _p in best}):
                    best = list(run)
        if len(best) >= MIN_CHAIN:
            out.append(Relation("lanc", (index,), ", ".join([p for _w, p in best[:6]] + ["…"] * (len(best) > 6)), word=str(len(best))))
    return out


# ---------------------------------------------------------------------------
# Egy tárgy útja
# ---------------------------------------------------------------------------


def _clause_around(verse: str, start: int, end: int) -> str:
    left = max((m.end() for m in re.finditer(r"[,;:.!?„”»«]| és ", verse[:start])), default=0)
    right = re.search(r"[,;:.!?„”»«]| és ", verse[end:])
    return verse[left : end + right.start()] if right else verse[left:]


def object_paths(verses: Sequence[str], thing: Callable[[str], str]) -> list[Relation]:
    """``thing``: a szó szótári alakja, ha megmutatható tárgy; különben üres."""
    places: dict[str, list[tuple[int, str]]] = {}
    for index, verse in enumerate(verses):
        for token in _tokens(verse):
            lemma = thing(token.text)
            if lemma:
                clause = _clause_around(verse, token.start, token.end).strip()
                clause = _short(re.sub(r"^(?:hogy|minthogy|mert|akik|aki)\s+", "", clause), 9)
                if len(_tokens(clause)) >= 3 and "háza nép" not in clause:
                    places.setdefault(lemma, []).append((index, clause))
    out = []
    for lemma, spots in places.items():
        first = spots[0]
        last = next((s for s in reversed(spots) if s[0] != first[0]), None)
        if last is None or not any(_is_past(t.folded) for t in _tokens(last[1])):
            continue
        # Csak akkor „út”, ha valóban más hangzik el róla.
        a = {t.folded[:5] for t in _tokens(first[1])}
        b = {t.folded[:5] for t in _tokens(last[1])}
        if len(a & b) >= min(len(a), len(b)):
            continue
        out.append(Relation("targy_utja", tuple(dict.fromkeys(i for i, _c in spots)), first[1], last[1], lemma))
    return out


# ---------------------------------------------------------------------------
# Ellentétpár
# ---------------------------------------------------------------------------

OppositeSides = tuple[Callable[[str], bool], Callable[[str], bool]]


def opposites(verses: Sequence[str], pairs: Iterable[OppositeSides], *, reach: int = 6) -> list[Relation]:
    words = [_tokens(v) for v in verses]
    out = []
    for left, right in pairs:
        a = [(i, t) for i, row in enumerate(words) for t in row if left(t.folded)]
        b = [(i, t) for i, row in enumerate(words) for t in row if right(t.folded)]
        near = sorted(
            ((abs(i - j), min(i, j), i, j, x, y) for i, x in a for j, y in b if abs(i - j) <= reach),
            key=lambda n: (n[0], n[1], n[4].start),
        )
        if not near:
            continue
        _d, _m, i, j, x, y = near[0]
        if (j, y.start) < (i, x.start):
            i, j, x, y = j, i, y, x
        out.append(Relation("ellentetpar", tuple(dict.fromkeys((i, j))), x.folded, y.folded))
    return out


# ---------------------------------------------------------------------------
# Kérdéssor, felsorolás, kimondott szó, hiány
# ---------------------------------------------------------------------------

_QUESTION_RE = re.compile(r"[^.!?:„”»«]+\?")


def _question_start(text: str) -> str:
    words = text.strip().split()
    return " ".join(words[:5]).rstrip("?,") + ("…?" if len(words) > 5 else "?")


def question_series(verses: Sequence[str]) -> list[Relation]:
    asked = [(i, m.group(0)) for i, v in enumerate(verses) for m in _QUESTION_RE.finditer(v)]
    best: list[tuple[int, str]] = []
    run: list[tuple[int, str]] = []
    for item in asked:
        run = [*run, item] if run and item[0] - run[-1][0] <= 2 else [item]
        if len(run) > len(best):
            best = run
    if len(best) < MIN_QUESTIONS:
        return []
    shown = " · ".join(_question_start(text) for _i, text in best[:3])
    return [Relation("kerdessor", tuple(dict.fromkeys(i for i, _t in best)), shown, word=str(len(best)))]


def enumerations(verses: Sequence[str]) -> list[Relation]:
    out = []
    for word in ("sem", "vagy"):
        spots = [i for i, v in enumerate(verses) for t in _tokens(v) if t.folded == word]
        for start in range(len(spots) - MIN_LIST + 1):
            if spots[start + MIN_LIST - 1] - spots[start] <= 1:
                verse = verses[spots[start]]
                at = next(t.start for t in _tokens(verse) if t.folded == word)
                count = sum(1 for i in spots if spots[start] <= i <= spots[start] + 1)
                out.append(
                    Relation(
                        "felsorolas",
                        tuple(sorted({i for i in spots if spots[start] <= i <= spots[start] + 1})),
                        _short(verse[at:], 9),
                        word=str(count),
                    )
                )
                break
    return out


_SPOKEN_THEN_RE = re.compile(
    r"(?:mondta|szólt|parancsol\w*|kiáltott\w*)[^:!?.]{0,60}:\s*(?P<szo>[^:!?.]{2,110})!\s*[”»\"]?\s*"
    r"(?P<lett>(?:És|Erre|Azonnal|Ekkor|Akkor|Az pedig|Ő pedig)\b[^.!?;:]{4,110})"
)


def word_then_effect(verses: Sequence[str]) -> list[Relation]:
    out = []
    for index, verse in enumerate(verses):
        match = _SPOKEN_THEN_RE.search(verse)
        if match and not re.search(r"\b(?:mondt|szólt|felelt|kérdezt)", match["lett"]):
            out.append(Relation("szo_es_hatas", (index,), _short(match["szo"], 11), _short(match["lett"], 10)))
    return out


_ABSENCE_RE = re.compile(
    r"[^.!?;:,]*\b(?:senki (?:sem|nem) \w+(?:t|ta|te|ták|ték|tak|tek)|nem volt (?:hely|számukra)\w*|egy szót sem|nem szólt\w*|nem felelt\w*|nem válaszolt\w*"
    r"|hallgatott\w*|hallgattak|nem találtak|nem láttak)\b[^.!?;:,]*"
)


def absences(verses: Sequence[str]) -> list[Relation]:
    out = []
    for index, verse in enumerate(verses):
        match = _ABSENCE_RE.search(verse)
        if match and len(_tokens(match.group(0))) >= 2:
            out.append(Relation("hiany", (index,), _short(match.group(0), 12)))
    return out


_YOU_RE = re.compile(r"\b(?:[Tt]e|[Tt]éged|[Hh]ozzád|[Bb]enned|[Vv]eled|[Nn]eked|[Tt]őled|[Tt]ebenned|[Tt]ehozzád)\b")
_HE_RE = re.compile(r"\b(?:ÚR|Isten)\b")


def turn_to_prayer(verses: Sequence[str]) -> list[Relation]:
    """Zsoltárban, siralomban: az Istenről szóló beszéd Istenhez fordul."""
    for index, verse in enumerate(verses):
        match = _YOU_RE.search(verse)
        if match is None:
            continue
        before = next((i for i in range(index - 1, -1, -1) if _HE_RE.search(verses[i])), None)
        if before is None:
            return []
        name = _HE_RE.search(verses[before])
        start = max((verses[before].rfind(mark, 0, name.start()) for mark in ".!?;:"), default=-1) + 1
        begin = max((verse.rfind(mark, 0, match.start()) for mark in ".!?;:,"), default=-1) + 1
        return [Relation("odafordulas", (before, index), _short(verses[before][start:], 8), _short(re.sub(r"^\s*(?:mert|hogy|és)\s+", "", verse[begin:]), 7))]
    return []


__all__ = [
    "Relation",
    "Step",
    "absences",
    "chains",
    "echoes",
    "enumerations",
    "object_paths",
    "opposites",
    "question_series",
    "steps",
    "turn_to_prayer",
    "word_then_effect",
]
