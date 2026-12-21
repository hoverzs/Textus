"""Vágóasztal — szerkesztő adatműveletek, korlátok, motívumút (2. fázis)."""

from __future__ import annotations

import copy as copy_module
import itertools
import json

import pytest

from cutting_table_data import (
    CUTTING_TABLE_KEY,
    MAX_MOTIFS,
    MAX_SCENES,
    MAX_SEGMENT_CHARS,
    MAX_SEGMENTS,
    CuttingTableLimitError,
    active_working_copy,
    add_motif,
    add_occurrence,
    add_rehearsal,
    add_scene,
    add_segment,
    create_working_copy,
    delete_motif,
    delete_scene,
    delete_segment,
    motif_track,
    move_scene,
    move_segment,
    move_unit,
    normalize_cutting_table,
    ordered_segments,
    rename_unit,
    scenes_for_unit,
    segments_for_scene,
    storage_usage,
    update_occurrence,
    update_scene,
    update_segment,
)
from cutting_table_style import (
    arc_bar_html,
    grid_html,
    reading_html,
    storyboard_html,
    timeline_html,
)
from workspace_data import sanitize_project_data_report


def _ids(prefix: str):
    counter = itertools.count(1)
    return lambda: f"{prefix}{next(counter)}"


def _state(n_units: int = 3, titles: list[str] | None = None) -> tuple[dict, str]:
    titles = titles or [f"Pont {i}" for i in range(1, n_units + 1)]
    state: dict = {}
    create_working_copy(
        state,
        model="seven_point",
        layer="points",
        fingerprint="fp",
        reference="2Sám 12,1-13",
        units=[{"source_key": f"k{i}", "title": t, "text": f"szöveg {i}"} for i, t in enumerate(titles)],
        id_factory=_ids("c"),
    )
    copy = active_working_copy(state[CUTTING_TABLE_KEY])
    return state, copy["id"]


def _copy(state: dict) -> dict:
    return active_working_copy(state[CUTTING_TABLE_KEY])


def _unit_ids(state: dict) -> list[str]:
    return [u["id"] for u in _copy(state)["units"]]


# --- jelenetek és részletek ---------------------------------------------------


def test_add_scene_creates_one_empty_segment_and_keeps_unit_order():
    state, cid = _state()
    u1, u2, _u3 = _unit_ids(state)
    s_b = add_scene(state, cid, u2, title="B", id_factory=_ids("b"))
    s_a = add_scene(state, cid, u1, title="A", id_factory=_ids("a"))
    s_a2 = add_scene(state, cid, u1, title="A2", id_factory=_ids("x"))
    copy = _copy(state)
    assert [s["id"] for s in scenes_for_unit(copy, u1)] == [s_a, s_a2]
    assert [scene["id"] for _u, scene, _g in ordered_segments(copy)] == [s_a, s_a2, s_b]
    assert len(segments_for_scene(copy, s_a)) == 1
    assert segments_for_scene(copy, s_a)[0]["text"] == ""
    assert segments_for_scene(copy, s_a)[0]["include"] is True


def test_scene_optional_fields_round_trip_through_normalize():
    state, cid = _state()
    sid = add_scene(state, cid, _unit_ids(state)[0])
    update_scene(state, cid, sid, perspective="Nátán", sensory_detail="a bárány a kebelén", note="csak nekem")
    again = normalize_cutting_table(copy_module.deepcopy(state[CUTTING_TABLE_KEY]))
    scene = again["copies"][0]["scenes"][0]
    assert (scene["perspective"], scene["sensory_detail"], scene["note"]) == (
        "Nátán",
        "a bárány a kebelén",
        "csak nekem",
    )


def test_update_rejects_unknown_fields_and_bad_origin():
    state, cid = _state()
    sid = add_scene(state, cid, _unit_ids(state)[0])
    gid = segments_for_scene(_copy(state), sid)[0]["id"]
    with pytest.raises(ValueError):
        update_scene(state, cid, sid, unit_id="masik")
    with pytest.raises(ValueError):
        update_segment(state, cid, gid, scene_id="masik")
    with pytest.raises(ValueError):
        update_segment(state, cid, gid, origin="kitalalt")
    update_segment(state, cid, gid, origin="imagined", is_image=1, turn=True)
    segment = segments_for_scene(_copy(state), sid)[0]
    assert segment["origin"] == "imagined" and segment["is_image"] is True and segment["turn"] is True


def test_same_segment_can_be_turn_and_gospel():
    state, cid = _state()
    sid = add_scene(state, cid, _unit_ids(state)[0])
    gid = segments_for_scene(_copy(state), sid)[0]["id"]
    update_segment(state, cid, gid, text="Te vagy az az ember.", turn=True, gospel=True)
    segment = segments_for_scene(_copy(state), sid)[0]
    assert segment["turn"] and segment["gospel"]
    html = arc_bar_html(_copy(state))
    assert "Fordulat" in html and "Örömhír" in html


def test_moves_stay_within_their_group():
    state, cid = _state()
    u1, u2, u3 = _unit_ids(state)
    a = add_scene(state, cid, u1, title="a")
    b = add_scene(state, cid, u2, title="b")
    c = add_scene(state, cid, u1, title="c")
    assert move_scene(state, cid, c, -1) is True
    assert [s["title"] for s in scenes_for_unit(_copy(state), u1)] == ["c", "a"]
    # b az egyetlen jelenet a 2. pontban: nem cserél a szomszéd pont jelenetével
    assert move_scene(state, cid, b, -1) is False
    assert move_scene(state, cid, b, 1) is False
    g2 = add_segment(state, cid, a, text="második")
    first = segments_for_scene(_copy(state), a)[0]["id"]
    assert move_segment(state, cid, g2, -1) is True
    assert [g["id"] for g in segments_for_scene(_copy(state), a)] == [g2, first]
    assert move_unit(state, cid, u3, -1) is True
    assert _unit_ids(state) == [u1, u3, u2]


def test_duplicate_titles_rename_and_reorder_by_id():
    state, cid = _state(titles=["Ugyanaz", "Ugyanaz", "Ugyanaz"])
    u1, u2, u3 = _unit_ids(state)
    rename_unit(state, cid, u2, "Középső")
    move_unit(state, cid, u2, 1)
    copy = _copy(state)
    assert [u["id"] for u in copy["units"]] == [u1, u3, u2]
    assert [u["working_title"] for u in copy["units"]] == ["Ugyanaz", "Ugyanaz", "Középső"]
    again = normalize_cutting_table(json.loads(json.dumps(state[CUTTING_TABLE_KEY])))
    assert [u["id"] for u in again["copies"][0]["units"]] == [u1, u3, u2]


def test_delete_scene_keeps_motif_notes_on_the_unit():
    state, cid = _state()
    u1 = _unit_ids(state)[0]
    sid = add_scene(state, cid, u1)
    mid = add_motif(state, cid, "bárány")
    oid = add_occurrence(state, cid, mid, u1, scene_id=sid)
    update_occurrence(state, cid, oid, appearance="a szegény bárányát elveszik", meaning="Dávid kívülről ítél")
    delete_scene(state, cid, sid)
    copy = _copy(state)
    assert copy["scenes"] == [] and copy["segments"] == []
    assert copy["occurrences"][0]["scene_id"] == ""
    assert copy["occurrences"][0]["meaning"] == "Dávid kívülről ítél"


def test_occurrence_scene_must_belong_to_unit():
    state, cid = _state()
    u1, u2, _ = _unit_ids(state)
    sid = add_scene(state, cid, u1)
    mid = add_motif(state, cid, "ágy")
    with pytest.raises(ValueError):
        add_occurrence(state, cid, mid, u2, scene_id=sid)
    oid = add_occurrence(state, cid, mid, u2)
    with pytest.raises(ValueError):
        update_occurrence(state, cid, oid, scene_id=sid)


def test_delete_motif_removes_its_occurrences_only():
    state, cid = _state()
    u1 = _unit_ids(state)[0]
    m1 = add_motif(state, cid, "bárány")
    m2 = add_motif(state, cid, "ágy")
    add_occurrence(state, cid, m1, u1)
    keep = add_occurrence(state, cid, m2, u1)
    delete_motif(state, cid, m1)
    copy = _copy(state)
    assert [m["id"] for m in copy["motifs"]] == [m2]
    assert [o["id"] for o in copy["occurrences"]] == [keep]


def test_empty_motif_name_and_empty_rehearsal_rejected():
    state, cid = _state()
    with pytest.raises(ValueError):
        add_motif(state, cid, "   ")
    with pytest.raises(ValueError):
        add_rehearsal(state, cid, scope="full")
    rid = add_rehearsal(state, cid, scope="full", listener_feedback="A gazdag ember önzése maradt meg.")
    assert _copy(state)["rehearsals"][0]["id"] == rid
    assert _copy(state)["rehearsals"][0]["own_impression"] == ""


# --- korlátok: nincs csendes vágás -------------------------------------------------


def test_text_over_limit_is_rejected_not_truncated():
    state, cid = _state()
    sid = add_scene(state, cid, _unit_ids(state)[0])
    gid = segments_for_scene(_copy(state), sid)[0]["id"]
    update_segment(state, cid, gid, text="eredeti")
    with pytest.raises(CuttingTableLimitError):
        update_segment(state, cid, gid, text="x" * (MAX_SEGMENT_CHARS + 1))
    assert segments_for_scene(_copy(state), sid)[0]["text"] == "eredeti"


def test_scene_cap_blocks_new_scene_without_touching_existing():
    state, cid = _state()
    u1 = _unit_ids(state)[0]
    copy = _copy(state)
    copy["scenes"].extend(
        {"id": f"s{i}", "unit_id": u1, "title": f"{i}", "perspective": "", "sensory_detail": "", "note": ""}
        for i in range(MAX_SCENES)
    )
    before = copy_module.deepcopy(state[CUTTING_TABLE_KEY])
    with pytest.raises(CuttingTableLimitError):
        add_scene(state, cid, u1)
    assert state[CUTTING_TABLE_KEY] == before


def test_segment_cap_blocks_scene_and_segment_creation_atomically():
    state, cid = _state()
    u1 = _unit_ids(state)[0]
    sid = add_scene(state, cid, u1)
    copy = _copy(state)
    while len(copy["segments"]) < MAX_SEGMENTS:
        add_segment(state, cid, sid)
        copy = _copy(state)
    scenes_before = len(copy["scenes"])
    with pytest.raises(CuttingTableLimitError):
        add_scene(state, cid, u1)
    with pytest.raises(CuttingTableLimitError):
        add_segment(state, cid, sid)
    assert len(_copy(state)["scenes"]) == scenes_before
    assert len(_copy(state)["segments"]) == MAX_SEGMENTS


def test_motif_cap():
    state, cid = _state()
    for i in range(MAX_MOTIFS):
        add_motif(state, cid, f"m{i}")
    with pytest.raises(CuttingTableLimitError):
        add_motif(state, cid, "egy túl sok")


def test_full_copy_survives_project_save_sanitizer_intact():
    """A korlátig töltött munkapéldány a projektmentés szűrőjén vágás nélkül megy át."""
    state, cid = _state(n_units=12)
    units = _unit_ids(state)
    for i in range(MAX_SCENES):
        add_scene(state, cid, units[i % len(units)], title=f"Jelenet {i}")
    copy = _copy(state)
    sid = copy["scenes"][0]["id"]
    while len(_copy(state)["segments"]) < MAX_SEGMENTS:
        add_segment(state, cid, sid, text="x" * 50)
    for gid in [g["id"] for g in _copy(state)["segments"]][:3]:
        update_segment(state, cid, gid, text="y" * MAX_SEGMENT_CHARS, private_note="titkos jegyzet")
    for i in range(MAX_MOTIFS):
        add_motif(state, cid, f"motívum {i}")
    data = {CUTTING_TABLE_KEY: copy_module.deepcopy(state[CUTTING_TABLE_KEY])}
    report = sanitize_project_data_report(data)
    cleaned = report.data
    assert cleaned[CUTTING_TABLE_KEY] == data[CUTTING_TABLE_KEY]
    usage = {row["key"]: row for row in storage_usage(state[CUTTING_TABLE_KEY], _copy(state))}
    assert usage["segments"]["used"] == MAX_SEGMENTS
    assert usage["bytes"]["used"] > 0


# --- három nézet, egy adat ------------------------------------------------------


def _nathan_state() -> tuple[dict, str]:
    state, cid = _state(titles=["Vakfolt", "A bárány", "Dávid ítélete", "Te vagy az az ember", "Bocsánat"])
    u = _unit_ids(state)
    s1 = add_scene(state, cid, u[0], title="Mások vétke élesen látszik")
    g1 = segments_for_scene(_copy(state), s1)[0]["id"]
    update_segment(state, cid, g1, text="Egy autós a tükörben csak a többiek hibáit látja.", is_image=True)
    add_segment(state, cid, s1, text="Dávid Uriás halála után is királyként ítélkezik.")
    s4 = add_scene(state, cid, u[3], title="Nátán megszólítása")
    g4 = segments_for_scene(_copy(state), s4)[0]["id"]
    update_segment(state, cid, g4, text="Te vagy az az ember!", turn=True)
    s5 = add_scene(state, cid, u[4], title="Bocsánat")
    g5 = segments_for_scene(_copy(state), s5)[0]["id"]
    update_segment(state, cid, g5, text="Az Úr elvette a vétkedet, nem halsz meg.", gospel=True)
    mid = add_motif(state, cid, "bárány")
    o1 = add_occurrence(state, cid, mid, u[1])
    update_occurrence(state, cid, o1, appearance="a szegény egyetlen báránya", meaning="egy kívülálló sérelme")
    o2 = add_occurrence(state, cid, mid, u[3], scene_id=s4)
    update_occurrence(state, cid, o2, appearance="Batséba és Uriás", meaning="Dávid saját bűne")
    return state, cid


def test_motif_track_marks_first_return_and_shift():
    state, _cid = _nathan_state()
    copy = _copy(state)
    track = motif_track(copy, copy["motifs"][0]["id"])
    marks = [entry["marks"] for entry in track]
    assert marks[0] == []
    assert marks[1] == ["first"]
    assert marks[2] == []
    assert marks[3] == ["return", "shift"]
    assert marks[4] == []


def test_views_read_the_same_records():
    state, _cid = _nathan_state()
    copy = _copy(state)
    grid = grid_html(copy)
    assert "Nátán megszólítása:" in grid and "Dávid saját bűne" in grid
    timeline = timeline_html(copy)
    assert "Te vagy az az ember!" in timeline and "Fordulat" in timeline and "Örömhír" in timeline
    board = storyboard_html(copy)
    assert board.count("ct-board-unit") == 5
    assert "ct-chip turn" in board and "ct-chip gospel" in board


def test_rehearsal_without_images_hides_only_image_segments_and_keeps_data():
    state, _cid = _nathan_state()
    before = copy_module.deepcopy(state[CUTTING_TABLE_KEY])
    copy = _copy(state)
    full, words_full, hidden_full = reading_html(copy)
    bare, words_bare, hidden = reading_html(copy, hide_images=True)
    assert "autós" in full and "autós" not in bare
    assert hidden == 1 and hidden_full == 0 and words_bare < words_full
    # Uriás-mondat a példázat nélkül is áll
    assert "Uriás halála után" in bare
    # Halláspróbán nincs munkacím és belső jegyzet
    assert "Vakfolt" not in full and "Mások vétke" not in full
    assert state[CUTTING_TABLE_KEY] == before


def test_reading_view_escapes_user_text():
    state, cid = _state()
    sid = add_scene(state, cid, _unit_ids(state)[0])
    gid = segments_for_scene(_copy(state), sid)[0]["id"]
    update_segment(state, cid, gid, text="<script>alert(1)</script>")
    html, _w, _h = reading_html(_copy(state))
    assert "<script>" not in html and "&lt;script&gt;" in html
    update_scene(state, cid, sid, title='"><img src=x>')
    assert "<img" not in storyboard_html(_copy(state))


def test_ordered_segments_follow_unit_then_scene_order():
    state, cid = _state()
    u1, u2, _ = _unit_ids(state)
    b = add_scene(state, cid, u2, title="b")
    a = add_scene(state, cid, u1, title="a")
    move_unit(state, cid, u2, -1)
    order = [scene["id"] for _u, scene, _g in ordered_segments(_copy(state))]
    assert order == [b, a]


def test_delete_segment():
    state, cid = _state()
    sid = add_scene(state, cid, _unit_ids(state)[0])
    gid = add_segment(state, cid, sid, text="kettő")
    delete_segment(state, cid, gid)
    assert len(segments_for_scene(_copy(state), sid)) == 1
