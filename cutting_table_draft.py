"""Vágóasztal — mi van már benne a lelkész saját szövegében.

Tiszta Python, MI és hálózat nélkül. Csak azt mondja meg, ami a szövegből
szó szerint látszik: egy rész kétszer szerepel, kérdéssel zárul, vagy egy
ismert vers melyik mozzanatára utal. Nem minősít, nem töröl és nem ír át semmit.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from cutting_table_relations import Step
from cutting_table_relations import steps as relations_steps

_WORD_RE = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_SENTENCE_RE = re.compile(r"[^.!?…\n]+[.!?…]*[”»\"]*")

MIN_DOUBLED_WORDS = 8  # rövidebb visszatérő mondat a beszéd ritmusa is lehet
MIN_ECHO_WORDS = 4


def words(text: str) -> list[str]:
    return [m.group(0).casefold() for m in _WORD_RE.finditer(text or "")]


def sentences(text: str) -> list[str]:
    return [m.group(0).strip() for m in _SENTENCE_RE.finditer(text or "") if words(m.group(0))]


# ---------------------------------------------------------------------------
# Ismétlés
# ---------------------------------------------------------------------------


def doubled(text: str) -> str:
    """A leghosszabb rész, amely szó szerint pontosan kétszer áll a szövegben.

    A rövid visszatérő mondat és a háromszor elhangzó fordulat nem ide
    tartozik: azok jellemzően szándékos ismétlések."""
    found = sentences(text)
    keys = [tuple(words(s)) for s in found]
    best: tuple[int, str] = (0, "")
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            size = 0
            while i + size < j and j + size < len(keys) and keys[i + size] == keys[j + size]:
                size += 1
            block = keys[i : i + size]
            count = sum(map(len, block))
            if count >= MIN_DOUBLED_WORDS and count > best[0] and all(keys.count(k) == 2 for k in block):
                best = (count, " ".join(found[i : i + size]))
    return best[1]


def _count_run(run: Sequence[str], hay: Sequence[str]) -> int:
    return sum(list(hay[n : n + len(run)]) == list(run) for n in range(len(hay) - len(run) + 1))


def already_returns(text: str, phrase: str) -> bool:
    """A szövegben legalább kétszer elhangzik az ige visszatérő mondata."""
    if doubled(text):
        return False  # lehet, hogy csak egy egész rész került be kétszer
    wanted, hay = words(phrase), words(text)
    size = min(MIN_ECHO_WORDS, len(wanted))
    if size < 3:
        return False
    return any(_count_run(wanted[n : n + size], hay) >= 2 for n in range(len(wanted) - size + 1))


# ---------------------------------------------------------------------------
# Záró kérdés
# ---------------------------------------------------------------------------


def closing_question(text: str) -> str:
    """A szöveg utolsó mondata, ha kérdés, és nem egy korábbi mondat visszatérése."""
    found = sentences(text)
    if not found or not found[-1].rstrip("”»\"").endswith("?"):
        return ""
    last, before = words(found[-1]), words(" ".join(found[:-1]))
    if any(_count_run(last[n : n + MIN_ECHO_WORDS], before) for n in range(len(last) - MIN_ECHO_WORDS + 1)):
        return ""
    return found[-1]


# ---------------------------------------------------------------------------
# Hol tart a szöveg egy ismert vers mozzanataiban
# ---------------------------------------------------------------------------

_PREFIX_RE = re.compile(r"^(meg|el|fel|föl|le|ki|be|oda|vissza|össze|elébe|elé|rá)(?=\w{3})")
_IRREGULAR = tuple(
    (name, re.compile(pattern))
    for name, pattern in (
        ("vesz", r"ve(?:sz(?:i|ik|nek)?|tt(?:e|ek|ék)?|nni)"),
        ("tesz", r"te(?:sz(?:i|ik|nek)?|tt(?:e|ek|ék)?|nni)"),
        ("visz", r"vi(?:sz(?:i|ik|nek)?|tt(?:e|ek|ék)?|nni)"),
        ("megy", r"megy|men(?:nek|ni|t|tek)"),
        ("jön", r"jön(?:nek|ni)?|jött(?:ek)?"),
        ("ad", r"ad(?:ja|ják|nak|ni|ott|ta|ták|tak)?"),
    )
)
_NOT = frozenset({"nem", "sem", "ne", "se"})
_SMALL = frozenset("a az és s de hogy is nem se sem mint egy ezt azt őt ő aki ami amely amikor már csak még majd ott itt volt van".split())
MIN_SHARED_WORDS = 2


def _root(word: str) -> tuple[str, str]:
    match = _PREFIX_RE.match(word)
    prefix = match.group(1) if match else ""
    stem = word[len(prefix) :]
    return ("fel" if prefix == "föl" else prefix), next((name for name, p in _IRREGULAR if p.fullmatch(stem)), stem)


def _same_word(a: str, b: str) -> bool:
    """Ugyanaz a szó más raggal: „felemeli” és „felemelte”, „korsó” és „korsót”."""
    (prefix_a, stem_a), (prefix_b, stem_b) = _root(a), _root(b)
    if prefix_a.removeprefix("meg") != prefix_b.removeprefix("meg"):
        return False  # „kilépett” és „odalépett” két külön mozzanat
    size = 4 if min(len(stem_a), len(stem_b)) > 5 else 3
    return stem_a == stem_b or min(len(stem_a), len(stem_b)) >= 3 and stem_a[:size] == stem_b[:size]


def _heard(text: str, verse: str) -> tuple[list[Step], dict[int, int]]:
    """A vers mozzanatai, és melyik hangzik fel a szövegben (mozzanat → a mondat
    sorszáma). A mozzanat igéje kell hozzá, és összesen legalább két közös szó."""
    steps, where, shared = relations_steps(verse), {}, 0
    rows = [[w for w in words(s) if w not in _SMALL] for s in sentences(text)]
    for number, step in enumerate(steps):
        # A nagybetűs szó név: attól, hogy elhangzik, még nem hangzott el a mozzanat.
        content = {w for w in words(" ".join(t for t in step.phrase.split() if t[:1].islower()))} | {step.action.casefold()}
        hits = [(n, w) for w in content - _SMALL for n, row in enumerate(rows) if any(_same_word(w, said) for said in row)]
        shared_action = [n for n, w in hits if w == step.action.casefold()]
        if shared_action:
            where[number] = min(shared_action)
            shared += len({w for _n, w in hits})
    return steps, where if shared >= MIN_SHARED_WORDS else {}


def progress(text: str, verse: str) -> tuple[str, str] | None:
    """(a vers utolsó mozzanata, amelyre a szöveg utal, és ami az igében utána
    jön), szó szerint. Csak az ige sorrendjéről állít valamit, a lelkész
    szövegéről nem: ezért nem kell eldöntenie, ki, mikor és milyen sorrendben."""
    steps, where = _heard(text, verse)
    last = max(where, default=len(steps))
    return (steps[last].phrase, steps[last + 1].phrase) if last + 1 < len(steps) else None


def retold(variant: str, text: str, verses: Sequence[str], index: int | None) -> list[str]:
    """A kártya azon mondatai, amelyeket a javasolt változat újra elmond.

    Két jel számít: szó szerint ismételt szavak, vagy a választott vers ugyanazon
    mozzanata. Az ige szó szerinti visszatérése nem újrakezdés."""
    own, said = sentences(text), words(variant)
    scripture = [words(v) for v in verses]
    again: set[int] = set()
    for number, sentence in enumerate(own):
        row = words(sentence)
        runs = [row[n : n + MIN_ECHO_WORDS] for n in range(len(row) - MIN_ECHO_WORDS + 1)]
        if any(_count_run(run, said) and not any(_count_run(run, v) for v in scripture) for run in runs):
            again.add(number)
    if index is not None:
        before, now = _heard(text, verses[index])[1], _heard(variant, verses[index])[1]
        again |= {place for step, place in before.items() if step in now}
    if again:  # a rövid mondat magában kevés jel, a többi mellett már számít
        again |= {n for n, s in enumerate(own) if len(words(s)) > 1 and _count_run(words(s), said)}
    return list(dict.fromkeys(own[n] for n in sorted(again)))


__all__ = [
    "already_returns",
    "closing_question",
    "doubled",
    "progress",
    "retold",
    "sentences",
    "words",
]
