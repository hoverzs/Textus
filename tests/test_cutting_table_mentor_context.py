"""Vágóasztal mentor — M1: kontextusépítés, fehérlista, előellenőrzés, lenyomat."""

from __future__ import annotations

import copy as copy_module
import dataclasses
import json

import pytest

from cutting_table_data import update_segment, update_unit
from cutting_table_mentor_context import (
    BIBLE_NOTES,
    MANUAL_TEXT_TRANSLATION_LABEL,
    SOURCE_TYPE_USER_OVERRIDE,
    STALENESS_CURRENT,
    STALENESS_STALE,
    STALENESS_TEXT_CHANGED,
    WHOLE_PASSAGE_MAX_VERSES,
    bible_input_from_snapshot,
    compare_stamp,
    count_words,
    parse_numbered_verses,
    split_sentences,
)
from cutting_table_mentor_engine import build_prompt, build_system_bundle
from cutting_table_mentor_rules import default_rule_package
from tests.cutting_table_mentor_fixtures import (
    MAIN_IDEA,
    NEXT_TEXT,
    PREVIOUS_TEXT,
    PROBES,
    TARGET_TEXT,
    build_sermon,
    build_state,
    current_copy,
    make_request,
    placeholder_passage,
    ruf_bible,
)

VIEWS = ("scenes", "arc", "grid", "rehearsal")


def _prompt(request) -> str:
    module, question = default_rule_package().for_view(request.view)
    return build_prompt(question, request, module)


def _prompt_and_bundle(request) -> str:
    package = default_rule_package()
    module, _question = package.for_view(request.view)
    return _prompt(request) + "\n" + build_system_bundle(package, module, request)


def _view_request(state, refs, view, **opts):
    if view == "grid":
        opts.setdefault("motif_id", refs["motif"])
    return make_request(state, refs, view=view, **opts)


# --- a négy nézet ---------------------------------------------------------------


def test_scenes_view_sends_the_selected_outline_point():
    state, _cid, refs = build_state()
    request = make_request(state, refs)
    assert request.ok, request.block
    assert [(p.id, p.place, p.text) for p in request.pieces] == [
        ("r1", "1. vázlatpont, 1. jelenet", PREVIOUS_TEXT),
        ("r2", "1. vázlatpont, 1. jelenet", TARGET_TEXT),
        ("r3", "1. vázlatpont, 1. jelenet", NEXT_TEXT),
    ]
    # A teljes betöltött szakasz átmegy, külön versválasztás nélkül.
    assert [v.number for v in request.verses] == list(range(1, 14))
    assert request.translation_label == "RÚF 2014"
    assert request.author_lines == (
        f"Az igehirdetés fő gondolata: {MAIN_IDEA}",
        "1. vázlatpont igehelye: 2Sám 12,13",
    )


def test_scenes_view_does_not_send_the_other_outline_points_or_marks():
    state, _cid, refs = build_sermon()
    text = _prompt(make_request(state, refs))
    assert "belülről nyílik" not in text
    assert "Fordulat" not in text and "feszültsége" not in text and "motívum" not in text


def test_arc_view_sends_the_whole_sermon_with_the_authors_marks():
    state, _cid, refs = build_sermon()
    request = _view_request(state, refs, "arc")
    assert [p.place for p in request.pieces] == [
        "1. vázlatpont, 1. jelenet",
        "1. vázlatpont, 1. jelenet",
        "1. vázlatpont, 1. jelenet",
        "2. vázlatpont, 1. jelenet; a lelkész jelölése: Fordulat",
        "2. vázlatpont, 1. jelenet; a lelkész jelölése: Örömhír",
    ]
    assert request.notes == (
        "1. vázlatpont igehelye: 2Sám 12,13",
        "1. vázlatpont, 1. jelenet szerepe: Feszültségteremtés, feszültsége: 4/5",
        "2. vázlatpont, 1. jelenet szerepe: Hazaérkezés",
    )


def test_grid_view_sends_one_motif_with_places_and_marks():
    state, _cid, refs = build_sermon()
    request = _view_request(state, refs, "grid")
    assert request.notes[:3] == (
        "A vizsgált motívum: kapu",
        "Előfordulás: 1. vázlatpont, 1. jelenet · Megjelenik",
        "Előfordulás: 2. vázlatpont, 1. jelenet · Elmélyül",
    )
    assert len(request.pieces) == 5


def test_rehearsal_view_sends_exactly_the_visible_text():
    from cutting_table_style import reading_html

    state, _cid, refs = build_sermon()
    copy = current_copy(state)
    for hidden, scene in ((frozenset(), ""), (frozenset({refs["image2"]}), ""), (frozenset({refs["next"]}), refs["scene"])):
        request = _view_request(state, refs, "rehearsal", hidden_ids=hidden, scene_id=scene)
        html, words, _hidden = reading_html(copy, scene_id=scene, hidden_ids=hidden)
        assert [f"<p>{p.text}</p>" in html for p in request.pieces] == [True] * html.count("<p>")
        assert sum(len(p.text.split()) for p in request.pieces) == words
    # Az elrejtett kép sehonnan sem jut vissza, a szerzői adatok sem mennek.
    request = _view_request(state, refs, "rehearsal", hidden_ids=frozenset({refs["image2"]}))
    sent = _prompt(request)
    assert "belülről nyílik" not in sent
    assert request.author_lines == () and MAIN_IDEA not in sent and "Fordulat" not in sent


@pytest.mark.parametrize("view", VIEWS)
def test_only_the_current_views_guidance_is_sent(view):
    state, _cid, refs = build_sermon()
    package = default_rule_package()
    text = _prompt_and_bundle(_view_request(state, refs, view))
    headings = {v: package.for_view(v)[1].guidance.splitlines()[0] for v in VIEWS}
    assert len(set(headings.values())) == 4
    assert [v for v in VIEWS if headings[v] in text] == [view]
    assert "BIBLIAI HŰSÉG — minden nézetben" in text  # a hűség mindenhol ott van


@pytest.mark.parametrize("view", VIEWS)
def test_acceptance_cases_are_never_sent(view):
    state, _cid, refs = build_sermon()
    package = default_rule_package()
    text = _prompt_and_bundle(_view_request(state, refs, view))
    for case in package.for_view(view)[0].cases:
        assert case.input not in text and case.expected not in text


def test_hedging_words_are_kept_verbatim():
    state, _cid, refs = build_state()
    request = make_request(state, refs)
    assert "talán" in TARGET_TEXT and TARGET_TEXT in [p.text for p in request.pieces]


@pytest.mark.parametrize("view", VIEWS)
def test_internal_ids_never_leave_the_machine(view):
    state, cid, refs = build_sermon()
    text = _prompt_and_bundle(_view_request(state, refs, view))
    assert "UUID" not in text
    for internal in (cid, *refs.values()):
        assert internal not in text


def test_building_does_not_modify_the_working_copy():
    state, _cid, refs = build_state(with_probes=True)
    before = copy_module.deepcopy(state)
    request = make_request(state, refs, view="arc")
    _prompt_and_bundle(request)
    assert state == before


# --- adatvédelem ---------------------------------------------------------------


@pytest.mark.parametrize("view", VIEWS)
def test_private_and_unlisted_fields_never_reach_the_request(view):
    state, _cid, refs = build_state(with_probes=True)
    request = _view_request(state, refs, view)
    assert request.ok
    text = _prompt(request) + json.dumps(dataclasses.asdict(request), ensure_ascii=False)
    for name, probe in PROBES.items():
        assert probe.split()[0] not in text, name
    assert "Elképzelt részlet" not in text  # az eredetjelölés sem megy ki


def test_source_note_only_selects_verses_locally():
    state, cid, refs = build_state(unit_passage="")
    update_segment(state, cid, refs["target"], source_note="Zsolt 119,7 Kovács-féle beszélgetés")
    update_segment(state, cid, refs["next"], source_note="Zsolt 119,9")
    long = ruf_bible(reference="Zsolt 119", fetched_reference="Zsolt 119", passage_text=placeholder_passage(60))
    request = make_request(state, refs, bible=long)
    assert [v.number for v in request.verses] == [9]
    assert "Kovács" not in _prompt_and_bundle(request)


def test_main_idea_is_optional_data():
    state, _cid, refs = build_state()
    request = make_request(state, refs, main_idea="")
    assert request.main_idea == "" and "fő gondolata" not in _prompt(request)


def test_excluded_and_empty_segments_are_not_sent():
    state, cid, refs = build_state()
    update_segment(state, cid, refs["previous"], include=False)
    update_segment(state, cid, refs["next"], text="  ")
    request = make_request(state, refs)
    assert [(p.id, p.text) for p in request.pieces] == [("r1", TARGET_TEXT)]


# --- szövegsegédek --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A 12. versben Nátán szól. Dávid felel.", ["A 12. versben Nátán szól.", "Dávid felel."]),
        ("Lásd pl. Dávid esetét. Ez más.", ["Lásd pl. Dávid esetét.", "Ez más."]),
        ("Kérdez: „Ki az?” Dávid felel.", ["Kérdez: „Ki az?”", "Dávid felel."]),
        ("egyetlen mondat írásjel nélkül", ["egyetlen mondat írásjel nélkül"]),
    ],
)
def test_sentence_splitting_is_tolerant(text, expected):
    assert split_sentences(text) == expected


def test_word_count_ignores_punctuation_only_tokens():
    assert count_words("Dávid — a király, 12,13 alapján !") == 5


# --- bibliai szöveg ---------------------------------------------------------------


def test_long_passage_sends_only_the_referenced_verses():
    state, _cid, refs = build_state(unit_passage="Zsolt 119,33-35")
    size = WHOLE_PASSAGE_MAX_VERSES + 1
    long = ruf_bible(reference="Zsolt 119", fetched_reference="Zsolt 119", passage_text=placeholder_passage(size))
    assert [v.number for v in make_request(state, refs, bible=long).verses] == [33, 34, 35]


def test_unit_passage_outside_loaded_text_is_reported_locally():
    state, _cid, refs = build_state(unit_passage="2Sám 12,14-15")
    request = make_request(state, refs)
    assert request.missing_references == ("2Sám 12,14", "2Sám 12,15")
    assert len(request.verses) == 13


def test_manual_text_is_not_labelled_as_ruf():
    state, _cid, refs = build_state()
    bible = ruf_bible(source_type=SOURCE_TYPE_USER_OVERRIDE, fetched_reference="Mk 2,1-12")
    request = make_request(state, refs, bible=bible)
    assert request.ok and request.verses  # kézi szövegnél nincs igehely-egyeztetés
    assert request.is_manual_text
    assert request.translation_label == MANUAL_TEXT_TRANSLATION_LABEL
    assert "RÚF" not in _prompt(request)


@pytest.mark.parametrize(
    ("bible_overrides", "code"),
    [
        ({"passage_text": "   "}, "no_bible_text"),
        ({"fetched_reference": "Mk 2,1-12"}, "reference_mismatch"),
        ({"reference": "2Sám 12,26-13,5", "fetched_reference": "2Sám 12,26-13,5"}, "multi_chapter"),
        ({"passage_text": "1. Egy.\n2. Kettő.\n1. Újra egy."}, "multi_chapter"),
        ({"passage_text": "Szöveg versszámok nélkül.\nMásodik sor."}, "no_numbered_verses"),
        (
            {"reference": "Zsolt 119", "fetched_reference": "Zsolt 119", "passage_text": placeholder_passage(60)},
            "no_verses_selected",
        ),
    ],
)
def test_without_usable_bible_text_the_mentor_still_answers_the_view(bible_overrides, code):
    state, _cid, refs = build_state(unit_passage="")
    request = make_request(state, refs, bible=ruf_bible(**bible_overrides))
    assert request.ok and request.verses == ()
    assert request.bible_note == BIBLE_NOTES[code]
    text = _prompt_and_bundle(request)
    assert "nem került át vers" in text and "bibliai állítást ne tegyél" in text
    assert "Szöveg versszámok nélkül" not in text


@pytest.mark.parametrize(
    ("view", "opts", "code"),
    [
        ("scenes", {"unit_id": "NINCS"}, "unit_empty"),
        ("arc", {}, "sermon_empty"),
        ("grid", {"motif_id": ""}, "motif_missing"),
        ("rehearsal", {}, "rehearsal_empty"),
        ("konyha", {}, "module_unavailable"),
    ],
)
def test_nothing_to_read_blocks_the_request_locally(view, opts, code):
    state, cid, refs = build_state()
    for key in ("previous", "target", "next"):
        update_segment(state, cid, refs[key], text="")
    request = make_request(state, refs, view=view, **opts)
    assert request.block.code == code and request.block.message


def test_motif_without_spoken_text_is_blocked():
    state, cid, refs = build_sermon()
    for key in ("previous", "target", "next", "image2", "last"):
        update_segment(state, cid, refs[key], text="")
    assert _view_request(state, refs, "grid").block.code == "motif_empty"


def test_unknown_intent_is_blocked():
    state, _cid, refs = build_state()
    assert make_request(state, refs, intent="rewrite_everything").block.code == "intent_unknown"


def test_oversized_context_is_blocked_not_clipped():
    state, _cid, refs = build_state()
    package = default_rule_package()
    small = dataclasses.replace(package.module("mentor"), max_context_chars=500)
    package = dataclasses.replace(package, modules={"mentor": small})
    assert make_request(state, refs, package=package).block.code == "too_large"


def test_verse_parser_matches_the_bible_text_ui():
    from bible_text_ui import SOURCE_TYPE_USER_OVERRIDE as UI_OVERRIDE
    from bible_text_ui import parse_passage_text_blocks

    assert SOURCE_TYPE_USER_OVERRIDE == UI_OVERRIDE
    sample = "Szakaszcím\n1. Első vers.\n2 Második vers.\n3.Harmadik vers.\n\n10.  Tizedik vers."
    expected = [(int(n), body) for n, body in parse_passage_text_blocks(sample) if n is not None]
    assert parse_numbered_verses(sample) == expected


def test_bible_input_from_snapshot_reads_only_the_needed_keys():
    snapshot = {
        "passage": "2Sám 12,1-13",
        "bible_translation": "RÚF 2014",
        "passage_text": "1. A.\r\n2. B.",
        "passage_text_source": "user_override",
        "passage_text_fetched_reference": "",
        "passage_text_source_url": "https://example.invalid",
    }
    bible = bible_input_from_snapshot(snapshot)
    assert bible.passage_text == "1. A.\n2. B."
    assert bible.is_manual
    assert "example" not in json.dumps(dataclasses.asdict(bible))


# --- lenyomat és elavulás (06 · E16) ------------------------------------------------


def test_staleness_rules():
    state, cid, refs = build_state()
    stamp = make_request(state, refs).stamp()
    assert compare_stamp(stamp, make_request(state, refs)) == STALENESS_CURRENT
    # Fordítás- vagy forrásváltás: a régi válasz nem jelenhet meg (E16).
    assert compare_stamp(stamp, make_request(state, refs, bible=ruf_bible(translation="Károli"))) == STALENESS_STALE
    shorter = ruf_bible(passage_text=placeholder_passage(12))
    assert compare_stamp(stamp, make_request(state, refs, bible=shorter)) == STALENESS_STALE
    # Másik nézet vagy vázlatpont válasza sem jelenhet meg.
    assert compare_stamp(stamp, make_request(state, refs, view="arc")) == STALENESS_STALE
    # A szöveg vagy a szerzői adat szerkesztése: korábbi változathoz tartozik.
    update_unit(state, cid, refs["unit"], passage="2Sám 12,7")
    assert compare_stamp(stamp, make_request(state, refs)) == STALENESS_TEXT_CHANGED
    # Más munkapéldány vagy hiányzó tárolt adat.
    assert compare_stamp(dict(stamp, copy_id="MASIK"), make_request(state, refs)) == STALENESS_STALE
    assert compare_stamp(None, make_request(state, refs)) == STALENESS_STALE


def test_hiding_an_image_drops_the_previous_rehearsal_answer():
    state, _cid, refs = build_sermon()
    stamp = _view_request(state, refs, "rehearsal").stamp()
    hidden = _view_request(state, refs, "rehearsal", hidden_ids=frozenset({refs["image2"]}))
    assert compare_stamp(stamp, hidden) == STALENESS_STALE


def test_stamp_contains_no_text():
    state, _cid, refs = build_state()
    stamp = make_request(state, refs).stamp()
    dumped = json.dumps(stamp, ensure_ascii=False)
    assert "Dávid" not in dumped and MAIN_IDEA not in dumped
    assert current_copy(state)["id"] == stamp["copy_id"]
