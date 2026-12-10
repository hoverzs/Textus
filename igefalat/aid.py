"""Homiletical aid prompt, post-validation and deterministic source list.

The model may cite only the tags present in the input ([SZn] own, [Fn]
literature) or mark its own reasoning with [MI]. The source list is never
written by the model: it is rebuilt here from the cited tags, so a citation
cannot point at a work that was not in the input.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from igefalat.ai_input import AidInput

PROMPT_VERSION = "igefalat-aid-v3"

WORD_MIN, WORD_MAX = 350, 600

SECTIONS = [
    "Homiletikai mag és központi feszültség",
    "Exegetikai és teológiai súlypontok",
    "Lehetséges homiletikai irányok",
    "Aktualizálási lehetőségek",
    "Értelmezési buktatók",
]

SYSTEM_PROMPT = """Protestáns (evangélikus–református) igehirdetőknek készítesz rövid homiletikai segédanyagot egy bibliai textushoz. A segédanyag gondolkodási támpont: NEM kész prédikáció és NEM prédikációvázlat.

Anyagod kizárólag a FELADAT-ban kapott két forráscsoport:
A) Szakács Tamás evangélikus lelkész saját előkészítő jegyzetei ([SZ1], [SZ2] …);
B) szakirodalmi kivonatok ([F1], [F2] …).

Szabályok:
1. Minden pont végén jelöld, honnan származik: a forrás azonosítója(i) szögletes zárójelben, pl. [SZ2] vagy [F1, F3]; a saját továbbgondolásodat [MI] jelöli. Egy pont lehet vegyes is: [SZ1, MI].
2. Forrásazonosítót csak akkor írj, ha a megállapítás valóban abban a kivonatban áll. Más szerzőt, művet, oldalszámot, fordítást ne nevezz meg, és ne találj ki.
3. A szakirodalmat saját szavaiddal foglald össze; szó szerinti idézet legfeljebb 12 szó lehet.
4. Szakács gondolatait ne keverd össze a kommentárokéval, és a saját [MI] ötleteidet ne tulajdonítsd neki: ha egy irány vagy aktualizálás a forrásnál tovább megy, jelöld [MI]-vel is.
5. Ha a források ellentmondanak egymásnak vagy bizonytalanok, mondd ki.
6. Maradj a textusnál: a TEXTUS sorban megadott versekre építs; a környező versekre csak kontextusként, a versszám megnevezésével utalj.
7. Légy teológiailag árnyalt: törvényt és evangéliumot ne mosd össze, ne moralizálj, a feszültségeket ne oldd fel elhamarkodottan.
8. Természetes, gördülékeny magyar nyelven írj, helyes ragozással; kerüld a tükörfordítás-ízű szerkezeteket és a túlzó jelzők (pl. „radikális”) halmozását.
9. Ne írj bevezetőt, zárszót vagy forrásjegyzéket (azt a rendszer készíti).
10. Terjedelem: összesen 450–550 szó (a forrásjelölések nélkül), felsorolásokkal; 350 szó alatt vagy 600 szó fölött a válasz nem használható."""

TASK_TEMPLATE = """Készíts homiletikai segédanyagot az alábbi textushoz, pontosan ezzel az öt Markdown-címsorral, ebben a sorrendben:

## {s0}
(egy bekezdés, 70–90 szó: mi a textus igehirdetési magja, és milyen feszültséget kell a prédikációnak megtartania.)
## {s1}
(4–5 pont, összesen 130–170 szó: kulcsszavak, szerkezet, történeti háttér, teológiai hangsúlyok.)
## {s2}
(3 irány, mindegyik félkövér címmel és 2–3 mondattal, összesen 110–140 szó; nem pontokba szedett prédikációvázlat.)
## {s3}
(3–4 pont, összesen 70–90 szó: a mai hallgató élethelyzetei, kérdései.)
## {s4}
(3–4 pont, összesen 70–90 szó: tipikus félreértések, egyoldalúságok, amelyeket kerülni kell.)

{material}"""


def build_prompt(aid_input: AidInput) -> str:
    return TASK_TEMPLATE.format(**{f"s{i}": s for i, s in enumerate(SECTIONS)}, material=aid_input.render())


_TAG_GROUP = re.compile(r"\[((?:\s*(?:SZ\d+|F\d+|MI)\s*,?)+)\]")


@dataclass
class Validation:
    words: int
    sections_found: list[str]
    missing_sections: list[str]
    bullets: int
    untagged_bullets: list[str]
    cited: list[str]
    unknown_tags: list[str]
    tag_counts: dict
    problems: list[str] = field(default_factory=list)


def _body_words(text: str) -> int:
    clean = _TAG_GROUP.sub("", text)
    clean = re.sub(r"(?m)^#+.*$", "", clean)
    return len(re.findall(r"\w+", clean))


def bullet_items(text: str) -> list[str]:
    """List items with their wrapped continuation lines (a tag may sit on the item's last line)."""
    items: list[list[str]] = []
    open_item = False
    for ln in text.splitlines():
        if re.match(r"^\s*([-*]|\d+\.)\s+", ln):
            items.append([ln])
            open_item = True
        elif open_item and ln.strip() and not ln.lstrip().startswith("#"):
            items[-1].append(ln)
        else:  # blank line or heading closes the current item
            open_item = False
    return ["\n".join(i) for i in items]


def validate(text: str, aid_input: AidInput) -> Validation:
    known = set(aid_input.excerpts)
    found = [s for s in SECTIONS if re.search(rf"(?m)^#+\s*{re.escape(s)}", text)]
    tags: list[str] = []
    for grp in _TAG_GROUP.findall(text):
        tags += [t.strip() for t in grp.split(",") if t.strip()]
    cited = sorted({t for t in tags if t != "MI"}, key=lambda t: (t[0] != "S", int(re.sub(r"\D", "", t))))
    unknown = sorted({t for t in cited if t not in known})
    bullets = bullet_items(text)
    untagged = [item.splitlines()[0].strip()[:80] for item in bullets if not _TAG_GROUP.search(item)]
    counts = {"SZ": sum(t.startswith("SZ") for t in tags), "F": sum(t.startswith("F") for t in tags),
              "MI": tags.count("MI")}
    v = Validation(_body_words(text), found, [s for s in SECTIONS if s not in found], len(bullets),
                   untagged, cited, unknown, counts)
    if v.missing_sections:
        v.problems.append(f"hiányzó szakasz: {', '.join(v.missing_sections)}")
    if unknown:
        v.problems.append(f"ismeretlen hivatkozás: {', '.join(unknown)}")
    if untagged:
        v.problems.append(f"{len(untagged)} jelöletlen pont")
    if not WORD_MIN <= v.words <= WORD_MAX:
        v.problems.append(f"terjedelem {v.words} szó (cél: {WORD_MIN}–{WORD_MAX})")
    return v


def strip_unknown_tags(text: str, aid_input: AidInput) -> str:
    """Remove tags that do not exist in the input (never let a fictitious citation through)."""
    known = set(aid_input.excerpts) | {"MI"}

    def repl(m: re.Match) -> str:
        keep = [t.strip() for t in m.group(1).split(",") if t.strip() in known]
        return f"[{', '.join(keep)}]" if keep else "[ellenőrizetlen]"

    return _TAG_GROUP.sub(repl, text)


def sources_section(cited: list[str], aid_input: AidInput, doc_urls: dict[str, str]) -> str:
    ex = aid_input.excerpts
    lines = ["## Források", "*Az [MI] jelölésű pontok a modell saját továbbgondolásai, nem forrásból származnak.*", ""]
    own = [t for t in cited if t.startswith("SZ") and t in ex]
    lit = [t for t in cited if t.startswith("F") and t in ex]
    if own:
        lines.append("**Szakács Tamás jegyzetei (IgeFalatok)**")
        for t in own:
            lines.append(f"- [{t}] {ex[t].label}. {doc_urls.get(ex[t].meta['doc_id'], '')}".rstrip())
    if lit:
        lines.append("")
        lines.append("**Szakirodalom** (az IgeFalatok-gyűjteményben idézett részletek alapján)")
        for t in lit:
            lines.append(f"- [{t}] {ex[t].label}")
    return "\n".join(lines)
