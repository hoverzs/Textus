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
    card_html,
    curve_html,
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
    before = normalize_cutting_table(copy_module.deepcopy(state[CUTTING_TABLE_KEY]))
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


def test_motif_track_marks_only_appearance_and_return_automatically():
    state, cid = _nathan_state()
    copy = _copy(state)
    track = motif_track(copy, copy["motifs"][0]["id"])
    marks = [entry["marks"] for entry in track]
    # A két előfordulás jelentése szövegesen eltér, mégsem lesz automatikus
    # „új jelentés”: tartalmi minősítést csak a felhasználó ad.
    assert marks == [[], ["first"], [], ["return"], []]
    assert all(entry["developments"] == [] for entry in track)
    occurrence_id = track[3]["occurrences"][0]["id"]
    update_occurrence(state, cid, occurrence_id, development="reinterpreted")
    track = motif_track(_copy(state), _copy(state)["motifs"][0]["id"])
    assert track[3]["developments"] == ["reinterpreted"]
    assert track[3]["marks"] == ["return"]
    with pytest.raises(ValueError):
        update_occurrence(state, cid, occurrence_id, development="shift")


def test_new_fields_default_empty_and_old_data_loads():
    old = {
        "schema_version": 1,
        "active_copy_id": "c1",
        "copies": [{
            "id": "c1",
            "units": [{"id": "u1", "source_key": "k", "working_title": "A"}],
            "scenes": [{"id": "s1", "unit_id": "u1", "title": "J"}],
            "motifs": [{"id": "m1", "name": "bárány"}],
            "occurrences": [{"id": "o1", "motif_id": "m1", "unit_id": "u1", "scene_id": "s1"}],
        }],
    }
    copy = normalize_cutting_table(old)["copies"][0]
    assert copy["units"][0] | {} == {
        "id": "u1", "source_key": "k", "working_title": "A",
        "passage": "", "key_sentence": "", "main_motif_id": "",
    }
    scene = copy["scenes"][0]
    assert (scene["tension"], scene["role"], scene["role_custom"]) == (0, "", "")
    assert copy["occurrences"][0]["development"] == ""
    # determinisztikus: kétszeri normalizálás ugyanazt adja
    assert normalize_cutting_table(normalize_cutting_table(old)) == normalize_cutting_table(old)


def test_tension_and_role_are_optional_and_validated():
    state, cid = _state()
    sid = add_scene(state, cid, _unit_ids(state)[0])
    update_scene(state, cid, sid, tension=4, role="recognition")
    update_scene(state, cid, sid, tension=None)
    scene = _copy(state)["scenes"][0]
    assert scene["tension"] == 0 and scene["role"] == "recognition"
    for bad in (6, -1, True, "3", 2.5):
        with pytest.raises(ValueError):
            update_scene(state, cid, sid, tension=bad)
    with pytest.raises(ValueError):
        update_scene(state, cid, sid, role="ismeretlen")
    update_scene(state, cid, sid, role="custom", role_custom="  Csend  ")
    from cutting_table_data import scene_role_label
    assert scene_role_label(_copy(state)["scenes"][0]) == "Csend"
    update_scene(state, cid, sid, role_custom="")
    assert scene_role_label(_copy(state)["scenes"][0]) == "Egyéni"
    # garbage a tárolt adatban -> megadatlan
    raw = copy_module.deepcopy(state[CUTTING_TABLE_KEY])
    raw["copies"][0]["scenes"][0].update(tension=9, role="xyz")
    scene = normalize_cutting_table(raw)["copies"][0]["scenes"][0]
    assert (scene["tension"], scene["role"]) == (0, "")


def test_main_motif_by_id_follows_rename_and_clears_on_delete():
    state, cid = _state()
    u1 = _unit_ids(state)[0]
    mid = add_motif(state, cid, "bárány")
    from cutting_table_data import rename_motif, update_unit
    update_unit(state, cid, u1, main_motif_id=mid, passage="2Sám 12,1-4", key_sentence="Egyetlen bárány.")
    rename_motif(state, cid, mid, "kisbárány")
    copy = _copy(state)
    unit = copy["units"][0]
    assert unit["main_motif_id"] == mid
    assert {m["id"]: m["name"] for m in copy["motifs"]}[unit["main_motif_id"]] == "kisbárány"
    with pytest.raises(ValueError):
        update_unit(state, cid, u1, main_motif_id="nincs-ilyen")
    delete_motif(state, cid, mid)
    assert _copy(state)["units"][0]["main_motif_id"] == ""
    # árva hivatkozás betöltéskor is törlődik
    raw = copy_module.deepcopy(state[CUTTING_TABLE_KEY])
    raw["copies"][0]["units"][0]["main_motif_id"] = "torolt"
    assert normalize_cutting_table(raw)["copies"][0]["units"][0]["main_motif_id"] == ""


def test_views_read_the_same_records():
    state, _cid = _nathan_state()
    copy = _copy(state)
    grid = grid_html(copy)
    assert "Nátán megszólítása:" in grid and "Dávid saját bűne" in grid
    timeline = timeline_html(copy)
    assert "Te vagy az az ember!" in timeline and "Fordulat" in timeline and "Örömhír" in timeline
    cards = [card_html(copy, unit, details=True, current=False) for unit in copy["units"]]
    assert len(cards) == 5
    assert any("ct-chip turn" in c for c in cards) and any("ct-chip gospel" in c for c in cards)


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
    copy = _copy(state)
    update_unit_fields = {"passage": "<b>x</b>", "key_sentence": '"><img src=x>'}
    from cutting_table_data import update_unit

    update_unit(state, cid, copy["units"][0]["id"], **update_unit_fields)
    copy = _copy(state)
    card = card_html(copy, copy["units"][0], details=True, current=False)
    assert "<img" not in card and "<b>" not in card
    assert "<img" not in timeline_html(copy) and "<img" not in curve_html(copy)[0]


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


def test_card_shows_optional_details_only_when_enabled():
    state, cid = _nathan_state()
    from cutting_table_data import update_unit

    copy = _copy(state)
    index = next(i for i, u in enumerate(copy["units"]) if scenes_for_unit(copy, u["id"]))
    mid = copy["motifs"][0]["id"]
    update_unit(
        state, cid, copy["units"][index]["id"],
        passage="2Sám 12,1–4", key_sentence="Egyetlen bárány.", main_motif_id=mid,
    )
    copy = _copy(state)
    unit = copy["units"][index]
    full = card_html(copy, unit, details=True, current=False)
    assert "2Sám 12,1–4" in full and "Egyetlen bárány." in full and "ct-chip motif" in full
    assert "jelenet" in full and "perc" in full
    bare = card_html(copy, unit, details=False, current=False)
    assert "2Sám 12,1–4" not in bare and "Egyetlen bárány." not in bare and "ct-chip motif" not in bare
    # Állapotjelzés részletek nélkül is marad
    assert "jelenet" in bare


def _tension_state():
    state, cid = _state()
    u1, u2, u3 = _unit_ids(state)
    scenes = [add_scene(state, cid, u, title=t) for u, t in ((u1, "a"), (u1, "b"), (u2, "c"), (u3, "d"))]
    for sid in scenes:
        gid = segments_for_scene(_copy(state), sid)[0]["id"]
        update_segment(state, cid, gid, text="egy két három négy öt hat")
    return state, cid, scenes


def test_curve_draws_only_set_tensions_and_never_drops_to_zero():
    state, cid, (a, b, c, d) = _tension_state()
    html, set_count, total = curve_html(_copy(state))
    assert (set_count, total) == (0, 4)
    assert "ct-curve-pt" not in html and html.count("ct-curve-unset") == 4
    update_scene(state, cid, a, tension=2, role="question")
    update_scene(state, cid, b, tension=4)
    update_scene(state, cid, d, tension=5, role="custom", role_custom="Csend")
    html, set_count, total = curve_html(_copy(state))
    assert (set_count, total) == (3, 4)
    assert html.count('class="ct-curve-pt"') == 3
    assert html.count("ct-curve-unset") == 1
    # a–b folytonos vonal, b–d között megadatlan c: csak pontozott összekötés
    assert html.count('stroke-dasharray="2 5"') == 1
    assert html.count('stroke="var(--tx-accent)" stroke-width="2.5"') == 1
    # a hiányzó érték nem kerül a skála aljára (1-es szint = 100%)
    assert "top:100.00%" not in html
    assert "Kérdésfelvetés" in html and "Csend" in html


def test_curve_points_share_the_arc_axis():
    from cutting_table_style import arc_layout

    state, cid, scenes = _tension_state()
    layout = arc_layout(_copy(state))
    xs = [layout["scene_x"][sid] for sid in scenes]
    assert xs == sorted(xs)
    for row in layout["units"]:
        for sid in scenes:
            unit_id = next(s["unit_id"] for s in _copy(state)["scenes"] if s["id"] == sid)
            if unit_id == row["unit"]["id"]:
                assert row["start"] <= layout["scene_x"][sid] <= row["start"] + row["width"]


def test_grid_focus_highlights_one_motif_and_shows_manual_developments():
    state, cid = _nathan_state()
    copy = _copy(state)
    mid = copy["motifs"][0]["id"]
    plain = grid_html(copy)
    assert "has-focus" not in plain and "is-focus" not in plain
    assert "Megjelenik" in plain and "Visszatér" in plain
    assert "új jelentés" not in plain and "Átértelmeződik" not in plain
    occurrence = [o for o in copy["occurrences"] if o["motif_id"] == mid][-1]
    update_occurrence(state, cid, occurrence["id"], development="reinterpreted")
    focused = grid_html(_copy(state), focus_motif_id=mid)
    assert "ct-grid has-focus" in focused and focused.count('<tr class="is-focus">') == 1
    assert "Átértelmeződik" in focused and 'class="ct-path is-focus"' in focused
    # ismeretlen azonosító: nincs kiemelés
    assert "has-focus" not in grid_html(_copy(state), focus_motif_id="nincs")


def test_reading_hides_only_listed_image_segments():
    state, _cid = _nathan_state()
    copy = _copy(state)
    image_ids = [g["id"] for _u, _s, g in ordered_segments(copy) if g.get("is_image")]
    plain_ids = [g["id"] for _u, _s, g in ordered_segments(copy) if not g.get("is_image")]
    html, _w, hidden = reading_html(copy, hidden_ids=image_ids[:1] + plain_ids[:1])
    assert hidden == 1
    assert "autós" not in html
    # nem képi részlet nem rejthető el
    first_plain = next(g for _u, _s, g in ordered_segments(copy) if g["id"] == plain_ids[0])
    assert first_plain["text"].split()[0] in html
    big, _w, _h = reading_html(copy, size="xl", focus=True)
    assert "size-xl" in big and "is-focus" in big
