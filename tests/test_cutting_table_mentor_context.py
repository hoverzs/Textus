"""Vágóasztal mentor — M1: kontextusépítés, fehérlista, előellenőrzés, lenyomat."""

from __future__ import annotations

import copy as copy_module
import dataclasses
import json

import pytest

from cutting_table_data import update_segment
from cutting_table_mentor_context import (
    MANUAL_TEXT_TRANSLATION_LABEL,
    ROLE_AFTER,
    ROLE_BEFORE,
    ROLE_NEXT,
    ROLE_PREVIOUS,
    ROLE_TARGET,
    SOURCE_TYPE_USER_OVERRIDE,
    STALENESS_CURRENT,
    STALENESS_STALE,
    STALENESS_TEXT_CHANGED,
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
    build_state,
    current_copy,
    make_request,
    placeholder_passage,
    ruf_bible,
)


def _prompt_and_bundle(request) -> str:
    package = default_rule_package()
    module = package.module("fidelity")
    question = module.question("scripture_fidelity")
    return build_prompt(question, request, module) + "\n" + build_system_bundle(package, module, request)


# --- alapeset -----------------------------------------------------------------


def test_default_request_has_target_neighbors_and_preselected_verse():
    state, _cid, refs = build_state()
    request = make_request(state, refs)
    assert request.ok, request.block
    assert [(p.id, p.role, p.text) for p in request.pieces] == [
        ("r1", ROLE_PREVIOUS, PREVIOUS_TEXT),
        ("r2", ROLE_TARGET, TARGET_TEXT),
        ("r3", ROLE_NEXT, NEXT_TEXT),
    ]
    assert request.target_id == "r2"
    # D3: a rövid szomszédok alapból bekerülnek, kikapcsolhatók.
    assert request.previous.available and request.previous.default_included and request.previous.included
    # A vázlatpont igehelye (2Sám 12,13) szerint előválasztva.
    assert [(v.id, v.label) for v in request.verses] == [("v1", "2Sám 12,13")]
    assert request.translation_label == "RÚF 2014"
    # D4: a fő gondolat alapból bent van.
    assert request.main_idea == MAIN_IDEA
    assert request.unit_passage == "2Sám 12,13"


def test_hedging_words_are_kept_verbatim():
    state, _cid, refs = build_state()
    request = make_request(state, refs)
    target = next(p for p in request.pieces if p.role == ROLE_TARGET)
    assert "talán" in target.text
    assert target.text == TARGET_TEXT


def test_internal_ids_never_leave_the_machine():
    state, cid, refs = build_state()
    text = _prompt_and_bundle(make_request(state, refs))
    for internal in ("SEGUUID", "SCENEUUID", "COPYUUID", cid, refs["target"], refs["unit"]):
        assert internal not in text


def test_building_does_not_modify_the_working_copy():
    state, _cid, refs = build_state(with_probes=True)
    before = copy_module.deepcopy(state)
    request = make_request(state, refs, sentence_index=0)
    _prompt_and_bundle(request)
    assert state == before


# --- adatvédelem ---------------------------------------------------------------


def test_private_and_unlisted_fields_never_reach_the_request():
    state, _cid, refs = build_state(with_probes=True)
    request = make_request(state, refs)
    assert request.ok
    text = _prompt_and_bundle(request)
    dumped = json.dumps(dataclasses.asdict(request), ensure_ascii=False)
    for name, probe in PROBES.items():
        assert probe.split()[0] not in text, name
        assert probe.split()[0] not in dumped, name


def test_source_note_is_used_only_locally_for_verse_preselection():
    state, cid, refs = build_state(unit_passage="")
    update_segment(state, cid, refs["target"], source_note="2Sám 12,7")
    request = make_request(state, refs)
    assert [v.label for v in request.verses] == ["2Sám 12,7"]
    # A jegyzet maga nem megy ki: egyedi szöveggel ellenőrizve.
    update_segment(state, cid, refs["target"], source_note="2Sám 12,7 Kovács-féle beszélgetés")
    request = make_request(state, refs)
    assert "Kovács" not in _prompt_and_bundle(request)


def test_origin_category_is_sent_only_when_switched_on_d5():
    state, cid, refs = build_state(with_probes=True)
    update_segment(state, cid, refs["target"], origin="inference")
    request = make_request(state, refs)
    assert request.origin_available and not request.origin_included
    assert all(p.origin_label == "" for p in request.pieces)
    assert "eredete a lelkész jelölése szerint" not in _prompt_and_bundle(request)

    switched = make_request(state, refs, include_origin=True)
    assert switched.origin_included
    target = next(p for p in switched.pieces if p.role == ROLE_TARGET)
    assert target.origin_label == "Következtetés"
    text = _prompt_and_bundle(switched)
    assert "Következtetés" in text
    # A szabad szöveges forráshely és a megjegyzés ekkor sem megy ki.
    for name in ("source_note", "private_note"):
        assert PROBES[name].split()[0] not in text
    # Az eredet bekapcsolása a küldött anyag része: a lenyomat változik.
    assert switched.text_fingerprint != request.text_fingerprint


def test_origin_toggle_is_offered_only_when_a_sent_piece_has_origin():
    state, _cid, refs = build_state()
    request = make_request(state, refs, include_origin=True)
    assert not request.origin_available and not request.origin_included


def test_module_without_origin_field_never_sends_it():
    state, cid, refs = build_state()
    update_segment(state, cid, refs["target"], origin="inference")
    package = default_rule_package()
    module = package.module("fidelity")
    question = module.question("scripture_fidelity")
    narrowed_q = dataclasses.replace(question, fields=question.fields - {"segment.origin"})
    narrowed = dataclasses.replace(package, modules={"fidelity": dataclasses.replace(module, questions=(narrowed_q,))})
    request = make_request(state, refs, package=narrowed, include_origin=True)
    assert not request.origin_available
    assert all(p.origin_label == "" for p in request.pieces)


def test_main_idea_can_be_switched_off_and_key_sentence_is_never_sent():
    state, _cid, refs = build_state(with_probes=True)
    request = make_request(state, refs, include_main_idea=False)
    assert request.main_idea == ""
    assert request.main_idea_available
    assert MAIN_IDEA not in _prompt_and_bundle(request)
    assert PROBES["key_sentence"] not in _prompt_and_bundle(request)


# --- szomszédok és mondatválasztás ----------------------------------------------


def test_long_neighbor_is_offered_but_not_included_by_default():
    state, cid, refs = build_state()
    update_segment(state, cid, refs["previous"], text=" ".join(["szó"] * 81))
    request = make_request(state, refs)
    assert request.previous.available and not request.previous.default_included
    assert [p.role for p in request.pieces] == [ROLE_TARGET, ROLE_NEXT]
    forced = make_request(state, refs, include_previous=True)
    assert [p.role for p in forced.pieces] == [ROLE_PREVIOUS, ROLE_TARGET, ROLE_NEXT]


def test_neighbors_can_be_switched_off():
    state, _cid, refs = build_state()
    request = make_request(state, refs, include_previous=False, include_next=False)
    assert [(p.id, p.role) for p in request.pieces] == [("r1", ROLE_TARGET)]
    assert request.target_id == "r1"


def test_excluded_neighbor_is_not_available():
    state, cid, refs = build_state()
    update_segment(state, cid, refs["previous"], include=False)
    request = make_request(state, refs)
    assert not request.previous.available
    assert PREVIOUS_TEXT not in _prompt_and_bundle(request)


def test_sentence_picker_narrows_the_target_and_keeps_the_rest_as_context():
    state, cid, refs = build_state()
    text = "Dávid hallgat. Aztán megszólal: vétkeztem. Nátán felel neki."
    update_segment(state, cid, refs["target"], text=text)
    request = make_request(state, refs, sentence_index=1, include_previous=False, include_next=False)
    assert request.sentences == ("Dávid hallgat.", "Aztán megszólal: vétkeztem.", "Nátán felel neki.")
    assert [(p.role, p.text) for p in request.pieces] == [
        (ROLE_BEFORE, "Dávid hallgat."),
        (ROLE_TARGET, "Aztán megszólal: vétkeztem."),
        (ROLE_AFTER, "Nátán felel neki."),
    ]
    assert request.target_id == "r2"
    invalid = make_request(state, refs, sentence_index=7)
    assert invalid.block.code == "sentence_invalid"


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


def test_explicit_verse_selection_overrides_preselection():
    state, _cid, refs = build_state()
    request = make_request(state, refs, verse_numbers=(13, 7, 99))
    assert [(v.id, v.number) for v in request.verses] == [("v1", 7), ("v2", 13)]
    assert sum(o.selected for o in request.verse_options) == 2


def test_unit_passage_outside_loaded_text_is_reported_locally():
    state, _cid, refs = build_state(unit_passage="2Sám 12,14-15")
    request = make_request(state, refs)
    assert request.missing_preselected == ("2Sám 12,14", "2Sám 12,15")
    # A 13 versből álló szakasz egészében előválasztható.
    assert len(request.verses) == 13


def test_long_passage_without_reference_needs_manual_selection():
    state, _cid, refs = build_state(unit_passage="")
    bible = ruf_bible(reference="Zsolt 119", fetched_reference="Zsolt 119", passage_text=placeholder_passage(40))
    request = make_request(state, refs, bible=bible)
    assert request.block.code == "no_verses_selected"
    assert len(request.verse_options) == 40


def test_manual_text_is_not_labelled_as_ruf():
    state, _cid, refs = build_state()
    bible = ruf_bible(source_type=SOURCE_TYPE_USER_OVERRIDE, fetched_reference="Mk 2,1-12")
    request = make_request(state, refs, bible=bible)
    assert request.ok  # kézi szövegnél nincs igehely-egyeztetés
    assert request.is_manual_text
    assert request.translation_label == MANUAL_TEXT_TRANSLATION_LABEL
    assert "RÚF" not in build_prompt(
        default_rule_package().module("fidelity").question("scripture_fidelity"),
        request,
        default_rule_package().module("fidelity"),
    )


@pytest.mark.parametrize(
    ("bible_overrides", "code"),
    [
        ({"passage_text": "   "}, "no_bible_text"),
        ({"fetched_reference": "Mk 2,1-12"}, "reference_mismatch"),
        ({"reference": "2Sám 12,26-13,5", "fetched_reference": "2Sám 12,26-13,5"}, "multi_chapter"),
        ({"passage_text": "1. Egy.\n2. Kettő.\n1. Újra egy."}, "multi_chapter"),
        ({"passage_text": "Szöveg versszámok nélkül.\nMásodik sor."}, "no_numbered_verses"),
    ],
)
def test_bible_problems_block_the_request_locally(bible_overrides, code):
    state, _cid, refs = build_state()
    request = make_request(state, refs, bible=ruf_bible(**bible_overrides))
    assert not request.ok
    assert request.block.code == code
    assert request.block.message


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda state, cid, refs: update_segment(state, cid, refs["target"], text="   "), "target_empty"),
        (lambda state, cid, refs: update_segment(state, cid, refs["target"], include=False), "target_excluded"),
        (lambda state, cid, refs: refs.update(target="NINCS_ILYEN"), "target_missing"),
    ],
)
def test_target_problems_block_the_request_locally(mutate, code):
    state, cid, refs = build_state()
    mutate(state, cid, refs)
    request = make_request(state, refs)
    assert request.block.code == code


def test_unknown_question_view_and_intent_are_blocked():
    state, _cid, refs = build_state()
    assert make_request(state, refs, question_id="nincs").block.code == "question_unknown"
    assert make_request(state, refs, intent="rewrite_everything").block.code == "intent_unknown"


def test_oversized_context_is_blocked_not_clipped():
    state, _cid, refs = build_state()
    package = default_rule_package()
    small = dataclasses.replace(package.module("fidelity"), max_context_chars=500)
    package = dataclasses.replace(package, modules={"fidelity": small})
    request = make_request(state, refs, package=package, verse_numbers=tuple(range(1, 14)))
    assert request.block.code == "too_large"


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
    first = make_request(state, refs)
    stamp = first.stamp()
    assert compare_stamp(stamp, make_request(state, refs)) == STALENESS_CURRENT
    # A szándék változása nem teszi elavulttá a megfigyelést.
    assert compare_stamp(stamp, make_request(state, refs, intent="variant")) == STALENESS_CURRENT
    # Fordítás- vagy forrásváltás: a régi válasz nem jelenhet meg (E16).
    assert compare_stamp(stamp, make_request(state, refs, bible=ruf_bible(translation="Károli"))) == STALENESS_STALE
    assert compare_stamp(stamp, make_request(state, refs, verse_numbers=(12,))) == STALENESS_STALE
    # A szöveg szerkesztése: korábbi változathoz tartozik.
    update_segment(state, cid, refs["target"], text=TARGET_TEXT + " Ez új.")
    assert compare_stamp(stamp, make_request(state, refs)) == STALENESS_TEXT_CHANGED
    # Más munkapéldány vagy hiányzó tárolt adat.
    other = dict(stamp, copy_id="MASIK")
    assert compare_stamp(other, make_request(state, refs)) == STALENESS_STALE
    assert compare_stamp(None, make_request(state, refs)) == STALENESS_STALE


def test_stamp_contains_no_text():
    state, _cid, refs = build_state()
    stamp = make_request(state, refs).stamp()
    dumped = json.dumps(stamp, ensure_ascii=False)
    assert "Dávid" not in dumped and MAIN_IDEA not in dumped
    assert current_copy(state)["id"] == stamp["copy_id"]
