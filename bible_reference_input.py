"""Tűrő igehely-bemenet: a felhasználó által nem „előírásszerűen” beírt textus egységesítése.

Egyetlen, függőség nélküli függvény (`normalize_reference_input`), amelyet a
bibliai hivatkozás-értelmezők az értelmezés ELŐTT hívnak
(`ruf_bible_service.parse_bible_reference`, `biblical_passage_refs.passage_span`,
`textus_kb.canonical_reference.CanonicalReference.parse`). A felhasználó által
beírt szöveget sehol nem írja át: csak az értelmezés kap egységes alakot.

Kezelt eltérések (példák → eredmény):
- kis/nagybetű, pont a rövidítés után, szóközök: „lk. 6, 36 - 42” → „lk 6,36-42”
- nagykötőjel, gondolatjel: „Lk 6,36–42” → „Lk 6,36-42”
- könyvsorszám ponttal vagy római számmal: „1. Kor 13”, „I. Kor 13”, „II Kor 5” → „1Kor 13”, „2Kor 5”
- versrész-betű: „Mt 5,1-12a” → „Mt 5,1-12”
- fejezet és vers szóközzel: „Lk 6 39” → „Lk 6,39”
- záró írásjel: „Lk 6,36-42.” → „Lk 6,36-42”
- töltelékszavak: „Lukács evangéliuma 6,39”, „Rómaiakhoz írt levél 8,28”
- más felekezeti / gyakori rövidítések: Rm, Jk, 1Thessz, 1Tesz, 1Mózes, Iz, Óz, Szof, MTörv …
"""

from __future__ import annotations

import re
import unicodedata

_DASHES = re.compile(r"[‐-―−]")
_FILLER = {"ev", "evang", "evangelium", "evangeliuma", "szerinti", "irt", "level", "levele", "konyv", "konyve"}
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5"}

# Összevont (ékezet, pont, szóköz nélküli, kisbetűs) könyvnév → mindkét értelmező által ismert rövidítés.
_BOOK_ALIASES: dict[str, str] = {
    "rm": "Róm", "romaiakhoz": "Róm",
    "jk": "Jak",
    "iz": "Ézs", "izajas": "Ézs",
    "oz": "Hós", "ozeas": "Hós",
    "szof": "Zof", "szofonias": "Zof",
    "mtorv": "5Móz",
    "siral": "JSir",
    "galatakhoz": "Gal", "efezusiakhoz": "Ef", "filippiekhez": "Fil", "kolosseiakhoz": "Kol",
    "zsidokhoz": "Zsid", "tituszhoz": "Tit", "filemonhoz": "Filem",
}
for _n in ("1", "2"):
    for _form in ("thessz", "tessz", "tesz", "thesz", "thesszalonikaiakhoz", "tesszalonikaiakhoz"):
        _BOOK_ALIASES[f"{_n}{_form}"] = f"{_n}Thess"
    _BOOK_ALIASES[f"{_n}korinthusiakhoz"] = f"{_n}Kor"
    _BOOK_ALIASES[f"{_n}timoteushoz"] = f"{_n}Tim"
for _n in ("1", "2", "3", "4", "5"):
    _BOOK_ALIASES[f"{_n}mozes"] = f"{_n}Móz"

_HEAD = re.compile(
    r"^(?P<num>[1-5]\s*\.?\s*|(?:III|II|IV|I|V)(?:\s*\.\s*|\s+))?"
    r"(?P<name>[^\W\d_][^\d]*?)\s*(?P<rest>\d.*)?$",
    re.IGNORECASE,
)


def _fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).casefold()


def normalize_reference_input(text: str | None) -> str:
    """Egységes alakú igehely-szöveg az értelmezőknek; ismeretlen alakot változatlanul hagy."""
    raw = unicodedata.normalize("NFC", str(text or ""))
    raw = _DASHES.sub("-", raw)
    raw = re.sub(r"\s+", " ", raw).strip().rstrip(".;,").strip()
    m = _HEAD.match(raw)
    if not m:
        return raw
    num = re.sub(r"[\s.]", "", m.group("num") or "")
    num = _ROMAN.get(num.casefold(), num)
    tokens = [t for t in re.split(r"[\s.]+", m.group("name")) if t]
    kept = [t for t in tokens if _fold(t) not in _FILLER] or tokens
    name = "".join(kept)
    book = _BOOK_ALIASES.get(_fold(f"{num}{name}"), f"{num}{name}")
    rest = (m.group("rest") or "").strip()
    if rest:
        rest = re.sub(r"\s*([,:\-])\s*", r"\1", rest)
        rest = re.sub(r"(\d)[a-d](?=$|[^\w])", r"\1", rest)
        rest = re.sub(r"^(\d+)\s+(\d+)", r"\1,\2", rest)
    return f"{book} {rest}".strip()


__all__ = ["normalize_reference_input"]
