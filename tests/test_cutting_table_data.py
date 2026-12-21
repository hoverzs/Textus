"""Vágóasztal — tartós adatmodell és projektmentés (1. fázis)."""

from __future__ import annotations

import copy
import json
from datetime import datetime

import pytest

from cutting_table_data import (
    CUTTING_TABLE_KEY,
    MAX_COPIES,
    MAX_UNITS,
    active_working_copy,
    create_working_copy,
    cutting_table_has_content,
    ensure_cutting_table_state,
    get_default_cutting_table,
    normalize_cutting_table,
    set_active_working_copy,
)
from workspace_data import (
    PROJECT_DATA_KEYS,
    PROJECT_NESTED_KEYS,
    build_project_data,
    build_workspace_payload,
    project_content_fingerprint,
    sanitize_project_data_report,
    sanitize_workspace_import_bytes,
)


def _ids(prefix: str = "id"):
    counter = iter(range(1, 10_000))
    return lambda: f"{prefix}-{next(counter)}"


def _units(n: int = 3) -> list[dict[str, str]]:
    return [
        {"source_key": f"k{i}", "title": f"Pont {i}", "text": f"Szöveg {i}"}
        for i in range(1, n + 1)
    ]


def _make_copy(state: dict, **overrides) -> dict:
    kwargs = dict(
        model="simple",
        layer="points",
        fingerprint="fp-1",
        reference="Mk 2,1-12",
        units=_units(),
        now=datetime(2026, 12, 21, 9, 30),
        id_factory=_ids(),
    )
    kwargs.update(overrides)
    return create_working_copy(state, **kwargs)


def _full_copy_state() -> dict:
    """Minden 2. fázisos lista kitöltve — a mentés ne dobjon el semmit."""
    state: dict = {}
    created = _make_copy(state)
    unit_id = created["units"][0]["id"]
    created["scenes"] = [{"id": "s1", "unit_id": unit_id, "title": "Az ágy"}]
    created["segments"] = [
        {
            "id": "g1",
            "scene_id": "s1",
            "text": "Négyen viszik az ágyat.",
            "include": True,
            "is_image": True,
            "origin": "biblical",
            "source_note": "Mk 2,3",
            "private_note": "Belső jegyzet",
            "turn": True,
            "gospel": True,
        }
    ]
    created["motifs"] = [{"id": "m1", "name": "Ágy"}]
    created["occurrences"] = [
        {
            "id": "o1",
            "motif_id": "m1",
            "unit_id": unit_id,
            "scene_id": "s1",
            "appearance": "Mások viszik",
            "meaning": "Teher",
        }
    ]
    created["rehearsals"] = [
        {
            "id": "r1",
            "created_at": "2026-12-21T10:00:00",
            "scope": "full",
            "scene_id": "",
            "own_impression": "Lassú",
            "listener_feedback": "Az ágy maradt meg",
        }
    ]
    return state


# --- alapérték és normalizálás ------------------------------------------------


def test_default_is_deterministic_and_normalize_none_matches_it():
    assert get_default_cutting_table() == get_default_cutting_table()
    assert normalize_cutting_table(None) == get_default_cutting_table()
    assert normalize_cutting_table("szemét") == get_default_cutting_table()
    assert not cutting_table_has_content(None)


def test_normalize_is_idempotent_on_full_copy():
    state = _full_copy_state()
    once = normalize_cutting_table(state[CUTTING_TABLE_KEY])
    assert normalize_cutting_table(copy.deepcopy(once)) == once


def test_missing_and_duplicate_ids_are_repaired_deterministically():
    raw = {
        "copies": [
            {
                "id": "c1",
                "units": [
                    {"id": "", "working_title": "A"},
                    {"id": "u", "working_title": "B"},
                    {"id": "u", "working_title": "C"},
                ],
            }
        ]
    }
    first = normalize_cutting_table(raw)
    second = normalize_cutting_table(copy.deepcopy(raw))
    ids = [u["id"] for u in first["copies"][0]["units"]]
    assert len(set(ids)) == 3
    assert first == second


def test_unknown_origin_and_bad_types_fall_back_safely():
    raw = {
        "copies": [
            {
                "id": "c1",
                "segments": [{"id": "g", "origin": "kitalált", "include": "igen", "turn": 1}],
            }
        ]
    }
    segment = normalize_cutting_table(raw)["copies"][0]["segments"][0]
    assert segment["origin"] == ""
    assert segment["include"] is True
    assert segment["turn"] is False


def test_active_copy_falls_back_to_last_existing_copy():
    raw = {"active_copy_id": "nincs", "copies": [{"id": "a"}, {"id": "b"}]}
    assert normalize_cutting_table(raw)["active_copy_id"] == "b"


# --- munkapéldány ---------------------------------------------------------------


def test_create_copy_keeps_source_readonly_and_mints_own_ids():
    state: dict = {}
    units = _units()
    before = copy.deepcopy(units)
    created = _make_copy(state, units=units)
    assert units == before
    assert created["source"]["units"] == before
    assert [u["working_title"] for u in created["units"]] == ["Pont 1", "Pont 2", "Pont 3"]
    assert all(u["id"].startswith("id-") for u in created["units"])
    assert active_working_copy(state[CUTTING_TABLE_KEY])["id"] == created["id"]
    assert cutting_table_has_content(state[CUTTING_TABLE_KEY])


def test_new_copy_keeps_previous_and_active_can_switch_back():
    state: dict = {}
    first = _make_copy(state)
    second = _make_copy(state, fingerprint="fp-2", id_factory=_ids("x"))
    table = state[CUTTING_TABLE_KEY]
    assert [c["id"] for c in table["copies"]] == [first["id"], second["id"]]
    set_active_working_copy(state, first["id"])
    assert active_working_copy(state[CUTTING_TABLE_KEY])["id"] == first["id"]
    with pytest.raises(ValueError):
        set_active_working_copy(state, "nincs-ilyen")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"units": []},
        {"model": "ismeretlen"},
        {"layer": "ismeretlen"},
        {"units": _units(MAX_UNITS + 1)},
    ],
)
def test_create_copy_rejects_invalid_input_without_writing(kwargs):
    state: dict = {}
    with pytest.raises(ValueError):
        _make_copy(state, **kwargs)
    assert not cutting_table_has_content(state.get(CUTTING_TABLE_KEY))


def test_copy_limit_is_enforced_visibly():
    state: dict = {}
    for _ in range(MAX_COPIES):
        _make_copy(state, id_factory=None)
    with pytest.raises(ValueError):
        _make_copy(state, id_factory=None)
    assert len(state[CUTTING_TABLE_KEY]["copies"]) == MAX_COPIES


# --- projektmentés, export, ujjlenyomat ------------------------------------


def test_key_is_registered_as_project_nested_key():
    assert CUTTING_TABLE_KEY in PROJECT_NESTED_KEYS
    assert CUTTING_TABLE_KEY in PROJECT_DATA_KEYS


def test_old_project_without_key_has_stable_fingerprint():
    old_state = {"last_igehely": "Jn 3,16", "overview": "Áttekintés"}
    before = project_content_fingerprint(old_state)
    ensure_cutting_table_state(old_state)
    assert project_content_fingerprint(old_state) == before


def test_creating_a_copy_changes_fingerprint():
    state: dict = {"last_igehely": "Jn 3,16"}
    before = project_content_fingerprint(state)
    _make_copy(state)
    assert project_content_fingerprint(state) != before


def test_full_copy_survives_project_save_without_dropped_fields():
    state = _full_copy_state()
    data = build_project_data(state, version="test")
    report = sanitize_project_data_report(json.loads(json.dumps(data)))
    assert report.dropped_keys == []
    assert report.truncated_fields == []
    assert report.data[CUTTING_TABLE_KEY] == normalize_cutting_table(state[CUTTING_TABLE_KEY])


def test_old_project_data_gets_empty_default_on_load():
    report = sanitize_project_data_report({"last_igehely": "Jn 3,16"})
    assert report.data[CUTTING_TABLE_KEY] == get_default_cutting_table()


def test_workspace_json_export_round_trips_cutting_table():
    state = _full_copy_state()
    payload = build_workspace_payload(version="test", state=state)
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    report = sanitize_workspace_import_bytes(raw)
    assert not report.rejected
    assert report.data[CUTTING_TABLE_KEY] == normalize_cutting_table(state[CUTTING_TABLE_KEY])
