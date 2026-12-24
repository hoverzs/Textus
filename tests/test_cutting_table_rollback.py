"""Visszaállás a 2026-12-23-án élesített változatra: a hosszú munkapéldány sem veszít szöveget.

Az a változat a `source.units` listát mentéskor 40 elemnél levágja. A
`_released_version_saves` ezt a szabályt rögzíti, a projektmentés valódi
szűrőjével együtt.
"""

from __future__ import annotations

import json

import pytest

import cutting_table_data as data
from cutting_table_data import (
    CUTTING_TABLE_KEY,
    MAX_SEGMENT_CHARS,
    MAX_UNITS,
    active_working_copy,
    add_unit,
    append_source_units,
    create_working_copy,
    delete_unit,
    draft_working_copy,
    normalize_cutting_table,
    original_source_units,
    original_text,
    restore_working_copy,
    set_unit_thought,
    store_working_copy,
    unit_thought,
)
from workspace_data import build_project_data, project_content_fingerprint, sanitize_project_data

RELEASED_MAX_UNITS = 40


def _outline(n: int, text: str = "Eredeti") -> list[dict[str, str]]:
    return [{"source_key": f"k{i}", "title": f"Pont {i}", "text": f"{text} {i}"} for i in range(n)]


def _copy(state: dict) -> dict:
    copy = active_working_copy(state[CUTTING_TABLE_KEY])
    assert copy is not None
    return copy


def _work(points: int, edited: int, own: int = 0, *, text: str = "Saját „szöveg”\nsorral") -> dict:
    state: dict = {}
    cid = create_working_copy(
        state, model="simple", layer="points", fingerprint="fp", reference="Mk 2", units=_outline(points)
    )["id"]
    for unit in _copy(state)["units"][points - max(0, points + own - MAX_UNITS) :]:
        delete_unit(state, cid, unit["id"])
    for n in range(own):
        set_unit_thought(state, cid, add_unit(state, cid), f"Kártya {n}. {text}"[:MAX_SEGMENT_CHARS])
    for n, unit in enumerate(_copy(state)["units"][:edited]):
        set_unit_thought(state, cid, unit["id"], f"{n}. {text}"[:MAX_SEGMENT_CHARS])
    return state


def _visible(state: dict) -> tuple:
    copy = _copy(state)
    return (
        [(u["id"], unit_thought(copy, u), original_text(copy, u)) for u in copy["units"]],
        original_source_units(copy["source"]),
    )


def _released_version_saves(state: dict) -> dict:
    project = json.loads(json.dumps(build_project_data(state), ensure_ascii=False))
    table = sanitize_project_data(project)[CUTTING_TABLE_KEY]
    for copy in table["copies"]:
        units = [{key: str(u.get(key) or "") for key in ("source_key", "title", "text")} for u in copy["source"]["units"]]
        assert all(len(u["text"]) <= 100_000 for u in units)
        copy["source"]["units"] = units[:RELEASED_MAX_UNITS]
    return {CUTTING_TABLE_KEY: normalize_cutting_table(json.loads(json.dumps(table)))}


CASES = (
    (21, 21, 0),  # a legkisebb vázlat, amelynél a hiba előjött
    (30, 15, 0),
    (40, 1, 0),
    (40, 40, 0),
    (40, 30, 10),  # törölt vázlatkártyák helyén saját kártyák
)


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("text", ("Saját „szöveg”\nsorral", "ő\n\"" * MAX_SEGMENT_CHARS))
def test_long_work_survives_a_save_by_the_released_version(case, text):
    state = _work(*case, text=text)
    before = _visible(state)
    assert _visible(_released_version_saves(state)) == before
    assert _visible(_released_version_saves(_released_version_saves(state))) == before


def test_editing_goes_on_after_the_round_trip():
    state = _released_version_saves(_work(40, 40))
    copy = _copy(state)
    first, second, last = (copy["units"][i]["id"] for i in (0, 1, -1))
    set_unit_thought(state, copy["id"], last, "Újraírva")
    set_unit_thought(state, copy["id"], second, "Eredeti 1")  # vissza az eredetire
    delete_unit(state, copy["id"], first)
    state = _released_version_saves(state)
    after = _copy(state)
    assert len(after["units"]) == 39 and unit_thought(after, after["units"][-1]) == "Újraírva"
    assert unit_thought(after, after["units"][0]) == original_text(after, after["units"][0]) == "Eredeti 1"
    assert unit_thought(after, after["units"][1]).startswith("2. Saját")
    assert original_source_units(after["source"]) == _outline(40)


def test_undo_brings_back_every_thought():
    state = _work(40, 40)
    snapshot, before = json.loads(json.dumps(_copy(state))), _visible(state)
    delete_unit(state, snapshot["id"], snapshot["units"][5]["id"])
    assert restore_working_copy(state, snapshot) and _visible(state) == before


def test_outline_added_to_many_own_cards_survives():
    state: dict = {}
    draft = draft_working_copy()
    store_working_copy(state, draft)
    for _ in range(9):
        add_unit(state, draft["id"])
    for n, unit in enumerate(_copy(state)["units"]):
        set_unit_thought(state, draft["id"], unit["id"], f"Saját {n}")
    append_source_units(state, draft["id"], model="simple", layer="points", fingerprint="fp", units=_outline(30))
    for n, unit in enumerate(_copy(state)["units"][10:]):
        set_unit_thought(state, draft["id"], unit["id"], f"Átírt {n}")
    before = _visible(state)
    assert len(before[0]) == 40 and _visible(_released_version_saves(state)) == before


def test_long_outline_texts_stay_below_the_text_limit_of_the_save():
    state: dict = {}
    copy = create_working_copy(
        state, model="simple", layer="points", fingerprint="fp", reference="", units=_outline(40, "Hosszú szöveg. " * 1500)
    )
    set_unit_thought(state, copy["id"], copy["units"][0]["id"], "Röviden")
    before = _visible(state)
    assert _visible(_released_version_saves(state)) == before


def test_ordinary_work_is_stored_as_before():
    state = _work(20, 20)
    keys = [u["source_key"] for u in _copy(state)["source"]["units"]]
    assert len(keys) == 40 and not any(k.startswith(data.PACKED_PREFIX) for k in keys)


def test_stored_form_is_stable():
    state = _work(40, 40)
    table = state[CUTTING_TABLE_KEY]
    assert len(_copy(state)["source"]["units"]) <= RELEASED_MAX_UNITS
    assert normalize_cutting_table(table) == table == normalize_cutting_table(json.loads(json.dumps(table)))
    assert project_content_fingerprint(state) == project_content_fingerprint(_released_version_saves(state))


@pytest.mark.parametrize("text", ("", "{", "[]", "[1, 2]", "{}", "[" * 5000))
def test_unreadable_package_is_kept_and_harmless(text):
    broken = {"source_key": "packed:1", "title": "x", "text": text}
    source = data.normalize_source_snapshot({"model": "simple", "units": [*_outline(2), broken]})
    assert source["units"] == [*_outline(2), broken]
