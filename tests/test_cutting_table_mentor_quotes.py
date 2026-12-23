"""Vágóasztal mentor — idézetek, szó szerinti egyezés, belső azonosítók.

A versek saját, kitalált mondatok, nem valódi fordítás. A 2Sám 12 csak
igehelyként szerepel.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from cutting_table_mentor_config import DEFAULT_MODEL, resolve_mentor_config
from cutting_table_mentor_context import MentorRequest, TextPiece, VersePiece
from cutting_table_mentor_engine import (
    INACCURATE_TEXT_MESSAGE,
    OUTCOME_INVALID,
    TECHNICAL_MESSAGES,
    ask_mentor,
    build_system_bundle,
)
from cutting_table_mentor_quotes import (
    ID_RESOLVED,
    ID_UNKNOWN,
    ID_UNRESOLVED,
    LITERAL_CLAIM,
    MANUSCRIPT_INEXACT,
    QUOTE_ALTERED,
    QUOTE_MISATTRIBUTED,
    QUOTE_NEGATION_CUT,
    QUOTE_UNBALANCED,
    QUOTE_UNSENT_VERSE,
    QUOTE_WRONG_VERSE,
    review_visible_text,
)
from cutting_table_mentor_rules import default_rule_package
from tests.cutting_table_mentor_fixtures import FakeGenerate, response

PACKAGE = default_rule_package()

VERSES = {
    1: "A pásztor elindult a völgybe, és magával vitte a legkisebb bárányt.",
    5: "Nem felejtem el a hangodat, mondta neki az öreg kapus.",
    12: "Őt magát pedig bezárattad, és a kulcsot a folyóba dobtad.",
    13: "A kapus így felelt: Hogyan szólhat ez így? Magukban tanakodtak a kapunál állók.",
}
MANUSCRIPT = (
    "A pásztornak volt vakfoltja. Hogy szólhat így ez az ember? "
    "A kapus elengedte a fiút, mehet békével. Én a v2 jelű padnál ültem."
)


def _request(manuscript: str = MANUSCRIPT, verses: dict[int, str] | None = None) -> MentorRequest:
    chosen = VERSES if verses is None else verses
    return MentorRequest(
        module_id="mentor",
        question_id="scenes",
        view="scenes",
        rules_version="t",
        intent="observation",
        copy_id="c",
        subject_id="scenes:u",
        pieces=(TextPiece("r1", "1. jelenet", "Előző mondat."), TextPiece("r2", "1. jelenet", manuscript)),
        verses=tuple(
            VersePiece(f"v{i}", n, f"2Sám 12,{n}", text) for i, (n, text) in enumerate(chosen.items(), start=1)
        ),
        translation_label="Próba",
        passage_reference="2Sám 12,1-13",
    )


PLAIN = MANUSCRIPT.replace(" Én a v2 jelű padnál ültem.", "")


def _review(text: str, *, field: str = "megfigyeles", status: str = "ellenorizendo", request: MentorRequest | None = None):
    return review_visible_text({"allapot": status, "cel": "r2", field: text}, request or _request(PLAIN))


# --- megváltoztatott és rosszul társított idézet -------------------------------------


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("A vers a felelősségét állítja: „ő maga pedig bezárattad”.", QUOTE_ALTERED),
        ("Itt ez áll: „a kulcsot a tóba dobtad”.", QUOTE_ALTERED),
        ("Itt ez áll: „magával vitte a bárányt”.", QUOTE_ALTERED),
        ("„Őt magát pedig bezárattad” (2Sám 12,1)", QUOTE_WRONG_VERSE),
        ("„Őt magát pedig bezárattad” (1. vers)", QUOTE_WRONG_VERSE),
        ("„Az ajtó tárva maradt” (2Sám 12,20)", QUOTE_UNSENT_VERSE),
        ("Az ige ezt mondja: „mehet békével” (2Sám 12,12).", QUOTE_MISATTRIBUTED),
        ("Az öreg ezt ígéri: „felejtem el a hangodat”.", QUOTE_NEGATION_CUT),
        ("„Magukban tanakodtak… felejtem el a hangodat”", None),
        ("„A pásztor elindult… magával vitte a legkisebb bárányt” (2Sám 12,1)", None),
    ],
)
def test_bible_quotes_must_be_exact(text, code):
    assert _review(text).problems == ((code,) if code else ())


# --- ellenpróbák: ezeket TILOS elutasítani ------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # pontos bibliai idézet, eltérő írásmóddal
        "„őt magát pedig BEZÁRATTAD” (2Sám 12,12)",
        "»Hogyan szólhat ez így?« (v4)",
        '"Magukban tanakodtak" (13. vers)',
        "Az öreg azt mondja, hogy „nem felejtem el a hangodat”.",
        "Az öreg azt mondja, hogy nem „felejtem el a hangodat”, hanem ennél többet.",
        "A „nem” szó dönt: nélküle „felejtem el a hangodat” maradna.",
        "A „felejtem” ige a hangsúlyos.",
        # két egymást követő versen átnyúló idézet
        "„a kulcsot a folyóba dobtad. A kapus így felelt” (12–13. vers)",
        # a kézirat szavai, akkor is, ha egy vershez hasonlítanak
        "A „Hogy szólhat így ez az ember?” mondatot te mondod ki.",
        "A „vakfolt” kép felmenti a pásztort.",
        "A 12. verssel szemben a mondatod ezt állítja: „mehet békével”.",
        "A „mehet békével” (2Sám 12,12) kifejezés nem szerepel a versben.",
        "A „mehet békével” (2Sám 12,20) idézethez a 20. versre is szükség van.",
        # kiemelt kifejezés, saját megfogalmazás
        "A „kiérdemelt kegyelem” gondolata többlet.",
        "Tedd elé: „Úgy képzelem, hogy a kapus hallgatott.”",
        "A „talán” szó jelzi az olvasatodat.",
        "A pásztor útja a „hazatérés” képét idézi.",
    ],
)
def test_legitimate_quotes_are_not_rejected(text):
    assert _review(text).problems == ()


def test_inexact_manuscript_quote_is_only_a_notice():
    review = _review("A „Hogy szólhat így az ember?” kérdés a tiéd.")
    assert review.problems == () and review.notices == (MANUSCRIPT_INEXACT,)


def test_unbalanced_quote_is_only_a_notice():
    review = _review("A „talán szó jelzi az olvasatodat.")
    assert review.problems == () and QUOTE_UNBALANCED in review.notices


# --- szó szerinti egyezés --------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "A felidézett mondat („Hogyan szólhat ez így?”) szó szerint megegyezik a 13. vers fordításával.",
        "A két mondat szó szerint megegyezik.",
        "A mondatod szó szerint egyezik a verssel, és nem tesz hozzá semmit.",
        "Ez nemcsak tartalmilag, hanem szó szerint is egyezik.",
        "A mondatod szó szerint szerepel a 13. versben.",
        "A „mehet békével” szó szerint szerepel a 12. versben.",
    ],
)
def test_unverified_literal_claims_are_rejected(text):
    assert _review(text).problems == (LITERAL_CLAIM,)


@pytest.mark.parametrize(
    "text",
    [
        "A fordítás szó szerinti alakját a megadott szövegből nem tudom ellenőrizni.",
        "Nem tudom eldönteni, hogy szó szerint egyezik.",
        "A szó szerinti egyezéshez a 20. versre van szükség.",
        "Tartalmilag hű, de nem szó szerint egyezik.",
        "Szó szerint idézel, de csak a 13. verset látom.",
        "A 13. vers szó szerint ezt mondja: „Hogyan szólhat ez így?”",
        "Szó szerint megegyezik a két szöveg?",
        "A mondat pontosan tükrözi az események sorrendjét.",
        "Híven adja vissza a kapus kérdését.",
    ],
)
def test_open_or_content_statements_are_not_literal_claims(text):
    assert _review(text).problems == ()


def test_literal_claim_passes_when_both_texts_contain_the_quote():
    request = _request("Most kimondom: Hogyan szólhat ez így?")
    text = "A „Hogyan szólhat ez így?” kérdés szó szerint megegyezik a 13. verssel."
    assert _review(text, request=request, status="megtartando").problems == ()


# --- belső azonosítók ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        # v2 az 5. vers, nem a „2. vers”
        ("A v2 vers ezt ígéri.", "Az 5. vers ezt ígéri."),
        ("A kapus szól (v2, v4).", "A kapus szól (5. és 13. vers)."),
        ("Olvasd el a v3–v4-ben, mi történt.", "Olvasd el a 12–13. versben, mi történt."),
        ("Olvasd fel a v2-t és a v1-et.", "Olvasd fel az 5. verset és az 1. verset."),
        ("Olvasd fel a v1-v2 és a v4 verseket.", "Olvasd fel az 1. és 5. és a 13. verseket."),
        ("Olvasd fel az r2 mondatot.", "Olvasd fel a vizsgált mondatot."),
        ("A 13. versben a kapus felel.", "A 13. versben a kapus felel."),
    ],
)
def test_ids_are_resolved_only_by_the_mapping_of_the_request(text, shown):
    review = _review(text)
    assert review.problems == ()
    assert review.texts["megfigyeles"] == shown
    assert (ID_RESOLVED in review.notices) == (text != shown)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Halljuk a leleplezést (v7.v9) a kijelentés előtt?", ID_UNKNOWN),
        ("A v7 vers szerint.", ID_UNKNOWN),
        ("Az r1–r2 részletben.", ID_UNRESOLVED),
        ("Az r1 számú részlet.", ID_UNRESOLVED),
        ("Az r9 részletben.", ID_UNKNOWN),
        ("Az r1 és a kapus, meg az r1 és v2 együtt.", ID_UNRESOLVED),
        ("A v2-vé alakul.", ID_UNRESOLVED),
        ("A „v2 vers” a döntő.", ID_UNRESOLVED),
    ],
)
def test_unknown_or_unresolvable_ids_are_rejected(text, code):
    assert code in _review(text).problems


def _sermon(*texts: str) -> MentorRequest:
    """Több vázlatpont egy kérésben, mint a Történetívben és a Képrácsban."""
    base = _request(PLAIN)
    places = ("1. vázlatpont, 1. jelenet", "2. vázlatpont, 1. jelenet; a lelkész jelölése: Fordulat", "3. vázlatpont, 2. jelenet")
    texts = texts or ("Az első kép.", "A második kép.", "A harmadik kép.")
    return replace(base, pieces=tuple(TextPiece(f"r{i}", p, t) for i, (p, t) in enumerate(zip(places, texts, strict=False), 1)))


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("Az r1 részletben felvetett kérdés.", "A részletben (1. vázlatpont, 1. jelenet) felvetett kérdés."),
        ("A kép (r1) a végén (r3) tér vissza.", "A kép (1. vázlatpont, 1. jelenet) a végén (3. vázlatpont, 2. jelenet) tér vissza."),
        ("Figyelj az r3-ra.", "Figyelj a részletre (3. vázlatpont, 2. jelenet)."),
        # A lelkész jelölése nem része a helynek.
        ("Ugyanaz a kép (r1, r2).", "Ugyanaz a kép (1. vázlatpont, 1. jelenet; 2. vázlatpont, 1. jelenet)."),
    ],
)
def test_compared_pieces_are_named_by_their_place(text, shown):
    review = review_visible_text({"allapot": "megtartando", "cel": "r3", "megfigyeles": text}, _sermon())
    assert review.problems == () and review.texts["megfigyeles"] == shown


def test_pieces_of_the_same_scene_stay_distinguishable():
    shown = _review("Az r1-ben még nem tudjuk.").texts["megfigyeles"]
    assert shown == "A részletben (1. jelenet, 1. részlet) még nem tudjuk."


def _own_claim(text: str, request: MentorRequest, **extra):
    answer = {"allapot": "merlegelendo", "cel": "r2", "forrasok": [], "megfigyeles": text, **extra}
    return review_visible_text(answer, request).problems


def test_comparing_two_places_of_the_sermon_is_not_a_bible_claim():
    request = _sermon("A pad a kapunál áll.", "Este is a kapunál áll.", "Vége.")
    text = "A pad képe szó szerint megegyezik a két mondatban, csak az időpont más."
    assert _own_claim(text, request) == ()
    # Ha idéz, az idézet mindkét helyen álljon ott.
    assert _own_claim("A „kapunál áll” szó szerint azonos a két mondatban.", request) == ()
    assert _own_claim("A „kapunál ül” szó szerint azonos a két mondatban.", request) == (LITERAL_CLAIM,)
    # Bibliai vonatkozással, egyetlen részletnél vagy „két szöveg” mellett marad a szigor.
    assert _own_claim(text, request, forrasok=["v1"]) == (LITERAL_CLAIM,)
    assert _own_claim(text, request, allapot="ellenorizendo") == (LITERAL_CLAIM,)
    assert _own_claim("A két szöveg szó szerint megegyezik.", request) == (LITERAL_CLAIM,)
    assert _own_claim(text, replace(request, pieces=request.pieces[:1])) == (LITERAL_CLAIM,)


def test_reordered_short_bible_quote_is_altered():
    assert _review("Az igében szereplő „tanakodtak magukban” a döntő.").problems == (QUOTE_ALTERED,)
    assert _review("Az igében szereplő „magukban tanakodtak” a döntő.").problems == ()
    own = _request("A kapunál tanakodtak magukban.")
    assert _review("A te „tanakodtak magukban” fordulatod él.", request=own).problems == ()


def test_author_quote_stays_untouched_even_with_an_id_like_word():
    request = _request()
    quoted = _review("Az „a v2 jelű padnál ültem” személyes kép.", request=request)
    assert quoted.problems == () and "„a v2 jelű padnál ültem”" in quoted.texts["megfigyeles"]
    # Idézőjelen kívül nem dönthető el, a padról vagy a versről van-e szó.
    assert _review("A v2 itt fontos.", request=request).problems == (ID_UNRESOLVED,)


def test_quotes_are_never_modified():
    text = "A „Hogy szólhat így ez az ember?” és a „vakfolt” a tiéd, a v4 vers másé."
    shown = _review(text).texts["megfigyeles"]
    assert shown == "A „Hogy szólhat így ez az ember?” és a „vakfolt” a tiéd, a 13. vers másé."


# --- a motorban ------------------------------------------------------------------------------------


def _ask(**overrides):
    return ask_mentor(PACKAGE, _request(PLAIN), FakeGenerate(response(forrasok=["v4"], kerdes=None, proba=None, **overrides)))


def test_engine_shows_references_and_keeps_structured_sources():
    outcome = _ask(megfigyeles="A v4 versben a kapus kérdez.")
    assert outcome.ok and outcome.notices == (ID_RESOLVED,)
    assert outcome.answer.observation == "A 13. versben a kapus kérdez."
    assert [(s.id, s.label) for s in outcome.answer.sources] == [("v4", "2Sám 12,13")]


def test_engine_rejects_inaccurate_quotes_with_their_own_message():
    outcome = _ask(megfigyeles="Itt ez áll: „ő maga pedig bezárattad”.")
    assert outcome.kind == OUTCOME_INVALID and outcome.answer is None and outcome.calls == 1
    assert outcome.problems == (QUOTE_ALTERED,) and outcome.message == INACCURATE_TEXT_MESSAGE
    mixed = _ask(megfigyeles="Itt ez áll: „ő maga pedig bezárattad”.", allapot="mukodik")
    assert mixed.message == TECHNICAL_MESSAGES[OUTCOME_INVALID]


def test_p03_technical_and_homiletical_faults_are_separate():
    """Az ismeretlen azonosító technikai hiba. Az állapot megválasztása
    szakmai kérdés: a helyi ellenőrzés nem bírálja felül és nem sorolja át."""
    technical = _ask(allapot="megtartando", megfigyeles="A megfeleltetés jó (v7.v9).")
    assert technical.problems == (ID_UNKNOWN,)
    homiletical = _ask(allapot="megtartando", megfigyeles="A megfeleltetés jó (13. vers).")
    assert homiletical.ok and homiletical.answer.status == "megtartando"


def test_d7_stays_strict_without_reclassification():
    outcome = ask_mentor(PACKAGE, _request(PLAIN), FakeGenerate(response(forrasok=[])))
    assert outcome.kind == OUTCOME_INVALID and "sources_required" in outcome.problems


# --- szabálycsomag és modell ---------------------------------------------------------------------------


def test_supplements_reach_the_model_but_samples_do_not():
    bundle = build_system_bundle(PACKAGE, PACKAGE.module("mentor"), _request(PLAIN))
    assert "mint egy kolléga" in bundle and "BIZONYOSSÁG ÉS ÁLLAPOT" in bundle
    assert "nevezd meg a hiányzó fordítást" in bundle and "az ellenőrizendő fordítást" not in bundle
    for local_only in ("Betsabé", "Most már tudjuk", "megsejtem", "Megtartanám a", "P03", "Károli"):
        assert local_only not in bundle


def test_mentor_default_model_is_the_chosen_one_and_stays_off():
    config = resolve_mentor_config(None, {})
    assert DEFAULT_MODEL == config.model == "gemini-3.6-flash"
    assert config.model_known and config.mode == "off"
