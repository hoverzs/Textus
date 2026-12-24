"""Vágóasztal — a helyi motor a lelkész szövegében és az ige szerkezetében.

Minden szöveg kitalált, nem bibliafordításból való. A felismerés
szerkesztési segítség: nem minősít.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import cutting_table_draft as draft
import cutting_table_ideas as engine
import cutting_table_relations as relations
from cutting_table_ideas import IdeaContext, split_verses, suggest

HARBOUR = """3 Márk egész éjjel a parton várt.
4 Reggel a révész kilépett a kunyhóból, felemelte a lámpást, odalépett a csónakhoz, és eloldotta a kötelet.
5 Azután ezt kérdezte: Ki jön velem?"""
WELL = """11 Naomi a kúthoz ment, letette a korsót, megmosta az arcát, és leült a kőre.
12 A lánya hallgatott."""
SONG = """1 Esti ének A karmesternek: „A kék korsó” kezdetű ének dallamára. Dávid zsoltára.
2 Milyen jó hozzád hazatérni, Uram, minden este!
3 A hegyek fölött kialszik a fény.
4 A pásztor számba veszi a juhokat.
5 Milyen jó hozzád hazatérni, Uram!"""


def _ideas(text: str, spoken: str = "", *, book: str = "MRK", chapter: int = 7, thought: str = ""):
    return suggest(
        IdeaContext(reference="Próba", book=book, chapter=chapter, verses=split_verses(text), spoken=spoken, thought=thought)
    )


def _in_situation(ideas, situation: str, method: str = ""):
    return [i for i in ideas if i.situation == situation and method in ("", i.method)]


# --- ismétlés -----------------------------------------------------------------------


def test_a_whole_part_that_stands_twice_is_shown_and_left_to_the_author():
    part = "A révész felemeli a lámpást, és a sötétbe néz. Senki sem felel neki."
    (idea,) = _in_situation(_ideas(HARBOUR, f"{part}\n\nValami közben.\n\n{part}"), "kettozes")
    assert idea.title == "Kétszer áll a szövegedben" and idea.anchor.startswith("A révész felemeli")
    assert "Ha szándékosan ismétled, hagyd meg" in idea.advice and idea.own
    assert "172–175" in idea.source  # az élőbeszéd kártyájáé, nem új módszer


@pytest.mark.parametrize(
    "text",
    [
        "Nem vagy egyedül. Amikor sötét van, akkor sem. Nem vagy egyedül.",
        "Reggel így szólok: maradj velem, Uram. Este is így szólok: maradj velem, Uram.",
        "Aki vár, ne féljen a hosszú éjszakától sem. Aki sír, ne féljen a hosszú éjszakától sem.",
        # háromszor: refrén
        " ".join(["A kapu nyitva van, és nem zárja be senki."] * 3),
        "Egyszer elindult. Azután megállt.",
        "",
    ],
)
def test_deliberate_repetition_is_not_called_a_doubling(text):
    assert draft.doubled(text) == ""


def test_the_returning_sentence_of_the_passage_is_recognised_in_the_draft():
    text = "2 Meddig vársz még, kedves szívem, a kapuban?\n3 Eső esett.\n4 Meddig vársz még, kedves szívem, a kapuban?"
    twice = "Reggel ezt kérdem: meddig vársz még, kedves szívem? Este is ezt: meddig vársz még, kedves szívem?"
    (done,) = _in_situation(_ideas(text, twice), "kesz")
    assert done.method == "refren" and "már hallható" in done.advice and done.related
    once = "Reggel ezt kérdem: meddig vársz még, kedves szívem?"
    assert not _in_situation(_ideas(text, once), "kesz")
    # Ha egy egész bekezdés került be kétszer, az még nem megvalósított refrén.
    copied = f"{once} Azután csak nézem az utcát.\n\n{once} Azután csak nézem az utcát."
    assert not _in_situation(_ideas(text, copied), "kesz") and _in_situation(_ideas(text, copied), "kettozes")


# --- záró kérdés ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Eloldja a kötelet. Miért indul el éppen most?",  # feleletet vár
        "De mit jelent ez annak, aki a parton maradt?",  # folytatni kell
        "Ezt is elé vihetem?",  # nyitva maradhat
    ],
)
def test_the_advice_fits_both_an_open_question_and_one_that_needs_an_answer(text):
    (idea,) = _in_situation(_ideas(HARBOUR, text), "sajat")
    assert idea.method == "kerdes" and idea.title == "A szöveged kérdése" and text.endswith(idea.anchor)
    assert "hagyj időt" in idea.advice and "a következő mondat legyen az" in idea.advice
    assert idea.anchor_kind == "A szövegedből"


def test_a_question_that_is_already_answered_or_repeated_is_left_alone():
    assert draft.closing_question("Miért indul el? Mert várják.") == ""
    assert draft.closing_question("Reggel: meddig vársz még, szívem? Este: meddig vársz még, szívem?") == ""


def test_the_own_question_does_not_come_before_the_connections_of_the_passage():
    ideas = _ideas(HARBOUR, "Mit jelent ez ma nekünk?")
    assert ideas[0].anchor_kind == "Az igéből"


# --- folytatás ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("passage", "spoken", "place", "told", "next_step"),
    [
        (HARBOUR, "A révész kilép a kunyhóból, és felemeli a lámpást.", "4. vers", "felemelte a lámpást", "odalépett a csónakhoz"),
        (HARBOUR, "Reggel van. A révész felemeli a lámpást.", "4. vers", "felemelte a lámpást", "odalépett a csónakhoz"),
        # más sorrend, más szereplő, mai jelenet: az ige sorrendje akkor is ez
        (HARBOUR, "A révész felemeli a lámpást, és kilép a kunyhóból.", "4. vers", "felemelte a lámpást", "odalépett a csónakhoz"),
        (HARBOUR, "Ma reggel egy asszony felemelte a lámpást.", "4. vers", "felemelte a lámpást", "odalépett a csónakhoz"),
        (WELL, "Naomi leteszi a korsót, és megmossa az arcát.", "11. vers", "megmosta az arcát", "leült a kőre"),
        # ugyanaz más versszámmal: a szabály nem kötődik a példához
        (WELL.replace("11 ", "27 ").replace("12 ", "28 "), "Leteszi a korsót, és megmossa az arcát.", "27. vers", "megmosta az arcát", "leült a kőre"),
    ],
)
def test_the_next_moment_is_shown_from_the_verse_of_the_idea(passage, spoken, place, told, next_step):
    found = _in_situation(_ideas(passage, spoken), "folytatas")
    assert found and {i.place for i in found} == {place}
    for idea in found:
        assert idea.advice.startswith("Az igében") and f"„{told}” után ez következik: „{next_step}”" in idea.advice
        assert idea.related and idea.own
        # Csak az igéről állít valamit, arról nem, hogy a lelkész mit mondott már el.
        assert "mondtad" not in idea.advice and "Eddig" not in idea.advice


@pytest.mark.parametrize(
    "spoken",
    [
        "Mindnyájan várunk valakire a parton.",  # elvont
        "Valaki odalépett hozzám.",  # egyetlen közös szó kevés
        "Letette a lámpást.",  # ellentétes mozdulat
        "A révész felkel.",
        "Lépni kell, akkor is, ha félünk.",
        "A révész odalép a csónakhoz, és eloldja a kötelet.",  # a versben nincs több mozzanat
        "",
    ],
)
def test_the_general_advice_stays_when_there_is_nothing_to_continue(spoken):
    ideas = _ideas(HARBOUR, spoken)
    assert not _in_situation(ideas, "folytatas")
    assert next(i for i in ideas if i.method == "lanc").advice.startswith("Négy mozzanat")


def test_the_same_movement_in_another_verse_is_not_mixed_in():
    text = f"{WELL}\n13 Este Naomi felemelte a korsót, hazament, leült az asztalhoz, és kenyeret tört."
    (chain,) = [i for i in _in_situation(_ideas(text, "Naomi leteszi a korsót, és megmossa az arcát."), "folytatas", "lanc") if i.place == "11. vers"]
    assert "leült a kőre" in chain.advice and "kenyeret" not in chain.advice


def test_spoken_words_of_the_passage_are_not_steps():
    verse = "Anna kinyitotta az ajtót, letette a kosarat, és így szólt: Testvérem küldött ide. Kenyeret hozott neked."
    assert [s.phrase.casefold() for s in relations.steps(verse)] == ["anna kinyitotta az ajtót", "letette a kosarat"]
    assert [s.phrase.casefold() for s in relations.steps("Bement a házba, és látta, hogy üres.")] == ["bement a házba"]


def test_continuation_follows_the_text_as_it_is_edited():
    first = _in_situation(_ideas(WELL, "Naomi leteszi a korsót, és megmossa az arcát."), "folytatas")[0]
    later = {i.id: i for i in _ideas(WELL, "")}[first.id]
    assert later.situation == "" and not later.own and "után ez következik" not in later.advice


# --- a javasolt változat újrakezdi-e a kártyát ------------------------------------------


def _again(variant: str, spoken: str, passage: str = HARBOUR, place: str = "4. vers") -> list[str]:
    ctx = IdeaContext(reference="Próba", book="MRK", chapter=7, verses=split_verses(passage), spoken=spoken)
    return engine.told_again(variant, ctx, next(i for i in suggest(ctx) if i.place == place))


CARD = "Csend van. A révész kilép a kunyhóból, és felemeli a lámpást."


@pytest.mark.parametrize(
    ("variant", "again"),
    [
        ("A révész kilépett a kunyhóból. Felemelte a lámpást, odalépett a csónakhoz.", [CARD[11:]]),
        ("Csend van. A révész felemeli a lámpást, és elindul a csónakhoz.", ["Csend van.", CARD[11:]]),
        ("Hallgatsz. Csak a révész kilép a kunyhóból, és nézi a vizet.", [CARD[11:]]),
        # folytatások
        ("Odalép a csónakhoz, és eloldja a kötelet.", []),
        ("Most a csónakhoz lép. A kötél a vízbe hullik.", []),
        ("Ki jön velem?", []),
        # Más szereplővel is ugyanaz a mozzanat: a jelzés kérdés, nem ítélet.
        ("Márk felemeli a lámpást.", [CARD[11:]]),
    ],
)
def test_a_variant_that_starts_the_card_again_is_noticed(variant, again):
    assert _again(variant, CARD) == again


def test_the_returning_words_of_the_passage_are_not_a_restart():
    text = "2 Meddig vársz még, kedves szívem, a kapuban?\n3 Eső esett.\n4 Meddig vársz még, kedves szívem, a kapuban?"
    ctx = IdeaContext(reference="Próba", book="MRK", chapter=7, verses=split_verses(text), spoken="Reggel ezt kérdem: meddig vársz még, kedves szívem?")
    idea = next(i for i in suggest(ctx) if i.method == "refren")
    assert engine.told_again("Este újra: „Meddig vársz még, kedves szívem?”", ctx, idea) == []
    assert engine.told_again("Reggel ezt kérdem: meddig vársz még? És este?", ctx, idea) != []


# --- szövegszerkezet --------------------------------------------------------------------


def test_the_superscription_gives_no_idea_but_the_verses_stay():
    verses = split_verses(SONG)
    ctx = IdeaContext(reference="Zsolt 200,1–5", book="PSA", chapter=200, verses=verses)
    shown = " ".join(f"{i.anchor} {i.advice} {i.detail}" for i in suggest(ctx))
    assert not any(word in shown for word in ("karmester", "korsó", "dallam", "Dávid", "1. vers"))
    assert ctx.verses is verses and "karmesternek" in verses[0].text
    kept = engine._without_superscription(verses)
    assert [(v.number, v.label) for v in kept] == [(v.number, v.label) for v in verses] and kept[1:] == verses[1:]


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("1 A jó gazda Dávid zsoltára. A kapuban állok, és várok.", ["A kapuban állok, és várok."]),
        ("1 Ne aggódj! Dávidé. A kapuban állok.", ["A kapuban állok."]),
        ("1 A karmesternek: Dávid zsoltára,\n2 abból az időből, amikor a hegyekben járt.\n3 Uram, figyelj rám!", ["", "", "Uram, figyelj rám!"]),
        ("1 A kapuban állok, és várok.\n2 Dávid éneke messze hallatszik.", ["A kapuban állok, és várok.", "Dávid éneke messze hallatszik."]),
        ("3 A karmesternek adom a hárfát.", ["A karmesternek adom a hárfát."]),
    ],
)
def test_only_the_superscription_is_skipped(text, left):
    assert [v.text for v in engine._without_superscription(split_verses(text))] == left


def test_other_books_are_read_in_full():
    assert any("korsó" in f"{i.anchor} {i.advice}" for i in _ideas(SONG, book="MRK"))


def test_a_frame_is_not_mistaken_for_a_missing_ending():
    refrains = [i for i in _ideas(SONG, book="PSA") if i.method in ("refren", "elmarado")]
    assert [(i.method, i.situation, i.place) for i in refrains] == [("refren", "keret", "2. és 5. vers")]
    # Rövid részletben, vagy ha a zárómondat mást is mond, marad a régi megfigyelés.
    inner = relations.echoes(["Milyen jó hozzád hazatérni, Uram, minden este!", "Csend van.", "Milyen jó hozzád hazatérni, Uram!"])
    assert not any(r.frame for r in inner)


def test_the_refrain_shows_who_says_it_only_when_the_text_tells():
    verses = [
        "A szomszédok ezt kérdezték: Hol marad a te segítőd?",
        "Eső esett.",
        "Este Anna így szólt magában: Hol marad a te segítőd?",
    ]
    (refrain,) = relations.echoes(verses)
    assert refrain.intros == ("A szomszédok ezt kérdezték", "Este Anna így szólt magában")
    text = "\n".join(f"{n} {v}" for n, v in enumerate(verses, start=6))
    (idea,) = _in_situation(_ideas(text), "bevezetes")
    assert "A 6. versben" in idea.advice and "a 8. versben" in idea.advice and "Este Anna így szólt magában" in idea.advice
    (bare,) = relations.echoes(["Hol marad a te segítőd?", "Eső esett.", verses[2]])
    assert bare.intros is None


# --- keretek ------------------------------------------------------------------------------


def test_situations_belong_to_existing_methods_and_every_one_can_be_filled():
    assert len(engine.methods()) == 36 and len(engine.method_cards()) == 14
    names = {name for method in engine.methods().values() for name in method.get("helyzet", {})}
    assert engine._FROM_THE_DRAFT <= names
    texts = (HARBOUR, WELL, SONG)
    drafts = ("Naomi leteszi a korsót, és megmossa az arcát.", "Uram, te látsz engem.", "Miért indul el?", "")
    for text in texts:
        for spoken in drafts:
            for idea in _ideas(text, spoken, book="PSA" if text is SONG else "MRK"):
                assert "{" not in idea.advice and "„”" not in idea.advice, idea


def test_the_advice_never_grades_the_text():
    for method in engine.methods().values():
        for entry in method.get("helyzet", {}).values():
            assert not any(word in str(entry["tanacs"]).casefold() for word in ("tökéletes", "hibás", "gyenge", "remek", "kész a szöveg"))


def test_the_draft_reader_needs_no_network_ai_or_interface():
    tree = ast.parse(Path(draft.__file__).read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }
    assert imported == {"__future__", "re", "collections.abc", "cutting_table_relations"}
