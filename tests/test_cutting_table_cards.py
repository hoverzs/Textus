"""Vágóasztal — kártyák adatrétege: saját gondolat, visszavonás, visszaállíthatóság."""

from __future__ import annotations

import copy as copy_module
import json

import pytest

from cutting_table_data import (
    CUTTING_TABLE_KEY,
    MAX_SEGMENT_CHARS,
    active_working_copy,
    add_motif,
    add_rehearsal,
    add_unit,
    append_source_units,
    create_working_copy,
    delete_unit,
    draft_working_copy,
    normalize_cutting_table,
    original_text,
    restore_working_copy,
    set_motif_units,
    set_unit_thought,
    store_working_copy,
    unit_segments,
    unit_thought,
    update_occurrence,
    update_unit_scene,
    update_unit_segment,
)

UNITS = [{"source_key": f"k{i}", "title": f"Pont {i}", "text": f"Eredeti {i}"} for i in (1, 2)]


def _state() -> tuple[dict, str]:
    state: dict = {}
    copy = create_working_copy(state, model="simple", layer="points", fingerprint="fp", reference="Mk 2", units=UNITS)
    return state, copy["id"]


def _copy(state: dict) -> dict:
    return active_working_copy(normalize_cutting_table(state[CUTTING_TABLE_KEY]))


def test_draft_writes_nothing_and_is_stored_with_the_same_ids():
    state: dict = {}
    draft = draft_working_copy(model="simple", layer="points", fingerprint="fp", reference="Mk 2", units=UNITS)
    assert state == {} and [u["working_title"] for u in draft["units"]] == ["Pont 1", "Pont 2"]
    store_working_copy(state, draft)
    assert [u["id"] for u in _copy(state)["units"]] == [u["id"] for u in draft["units"]]


def test_draft_without_outline_has_one_empty_card():
    draft = draft_working_copy()
    (unit,) = draft["units"]
    assert unit_thought(draft, unit) == "" and original_text(draft, unit) == ""


def test_thought_is_separate_from_the_original_and_survives_a_save():
    state, cid = _state()
    unit_id = _copy(state)["units"][0]["id"]
    set_unit_thought(state, cid, unit_id, "Saját szavaimmal")
    state = json.loads(json.dumps(state))
    copy = _copy(state)
    assert unit_thought(copy, copy["units"][0]) == "Saját szavaimmal"
    assert original_text(copy, copy["units"][0]) == "Eredeti 1"
    set_unit_thought(state, cid, unit_id, "Eredeti 1")
    assert [u["source_key"] for u in _copy(state)["source"]["units"]] == ["k1", "k2"]


def test_empty_thought_is_kept_instead_of_falling_back_to_the_original():
    state, cid = _state()
    set_unit_thought(state, cid, _copy(state)["units"][0]["id"], "")
    copy = _copy(state)
    assert unit_thought(copy, copy["units"][0]) == ""


def test_too_long_text_is_refused_without_leaving_an_empty_segment():
    state, cid = _state()
    unit_id = _copy(state)["units"][0]["id"]
    with pytest.raises(ValueError):
        update_unit_segment(state, cid, unit_id, text="a" * (MAX_SEGMENT_CHARS + 1))
    assert unit_segments(_copy(state), unit_id) == []


def test_deleting_a_card_can_be_undone_completely():
    state, cid = _state()
    unit_id = _copy(state)["units"][0]["id"]
    set_unit_thought(state, cid, unit_id, "Gondolat")
    update_unit_segment(state, cid, unit_id, text="Kimondott mondat")
    motif = add_motif(state, cid, "ajtó")
    set_motif_units(state, cid, motif, [unit_id])
    before = copy_module.deepcopy(_copy(state))
    delete_unit(state, cid, unit_id)
    after = _copy(state)
    assert len(after["units"]) == 1 and not after["segments"] and not after["occurrences"]
    assert restore_working_copy(state, before)
    assert _copy(state) == before


def test_last_card_cannot_be_deleted():
    state: dict = {}
    draft = draft_working_copy()
    store_working_copy(state, draft)
    with pytest.raises(ValueError):
        delete_unit(state, draft["id"], draft["units"][0]["id"])


def test_outline_is_appended_after_own_cards():
    state: dict = {}
    draft = draft_working_copy()
    store_working_copy(state, draft)
    set_unit_thought(state, draft["id"], draft["units"][0]["id"], "Előbb volt meg")
    append_source_units(state, draft["id"], model="simple", layer="points", fingerprint="fp", units=UNITS)
    copy = _copy(state)
    assert [unit_thought(copy, u) for u in copy["units"]] == ["Előbb volt meg", "Eredeti 1", "Eredeti 2"]


def test_motif_cards_keep_notes_where_the_motif_stays():
    state, cid = _state()
    first, second = (u["id"] for u in _copy(state)["units"])
    motif = add_motif(state, cid, "ajtó")
    set_motif_units(state, cid, motif, [first])
    update_occurrence(state, cid, _copy(state)["occurrences"][0]["id"], meaning="kívül maradtunk")
    set_motif_units(state, cid, motif, [first, second])
    notes = {o["unit_id"]: o["meaning"] for o in _copy(state)["occurrences"]}
    assert notes == {first: "kívül maradtunk", second: ""}


# --- visszaállíthatóság --------------------------------------------------------------

# A 2026-12-23-án élesített változat (PR 28) mezői. Az a változat minden
# ismeretlen mezőt eldob: ha itt új mező jelenik meg, egy visszaállítás után
# az első mentés adatot veszítene.
RELEASED_FIELDS = {
    "source": {"model", "layer", "fingerprint", "reference", "units"},
    "source_units": {"source_key", "title", "text"},
    "units": {"id", "source_key", "working_title", "passage", "key_sentence", "main_motif_id"},
    "scenes": {"id", "unit_id", "title", "perspective", "sensory_detail", "note", "tension", "role", "role_custom"},
    "segments": {"id", "scene_id", "text", "origin", "source_note", "private_note", "turn", "gospel", "is_image", "include"},
    "motifs": {"id", "name"},
    "occurrences": {"id", "motif_id", "unit_id", "scene_id", "appearance", "meaning", "development"},
    "rehearsals": {"id", "scope", "scene_id", "listener_feedback", "own_impression", "created_at"},
}


def test_no_new_stored_field_so_a_rollback_loses_nothing():
    state, cid = _state()
    first = _copy(state)["units"][0]["id"]
    set_unit_thought(state, cid, first, "Gondolat")
    own = add_unit(state, cid)
    set_unit_thought(state, cid, own, "Saját kártya")
    update_unit_segment(state, cid, first, text="Mondat", is_image=True)
    update_unit_scene(state, cid, first, note="jegyzet", tension=3)
    set_motif_units(state, cid, add_motif(state, cid, "ajtó"), [first])
    add_rehearsal(state, cid, scope="full", own_impression="Hosszú.")
    copy = _copy(state)
    assert set(copy) == {"id", "created_at", "source", "units", "scenes", "segments", "motifs", "occurrences", "rehearsals"}
    assert set(copy["source"]) == RELEASED_FIELDS["source"]
    for record in copy["source"]["units"]:
        assert set(record) == RELEASED_FIELDS["source_units"]
    for kind in ("units", "scenes", "segments", "motifs", "occurrences", "rehearsals"):
        assert copy[kind], kind
        for record in copy[kind]:
            assert set(record) == RELEASED_FIELDS[kind], kind
