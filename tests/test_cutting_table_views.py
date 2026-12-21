"""Vágóasztal — kártyanavigáció és a négy nézet (2. és 2.5. fázis)."""

from __future__ import annotations

import copy as copy_module

from streamlit.testing.v1 import AppTest

from cutting_table_data import (
    CUTTING_TABLE_KEY,
    MAX_SCENES,
    active_working_copy,
    normalize_cutting_table,
    scenes_for_unit,
    segments_for_scene,
)
from sermon_workshop_data import SERMON_WORKSHOP_KEY, get_default_sermon_workshop
from workspace_data import PROJECT_DATA_KEYS, project_content_fingerprint


def _render() -> None:
    from cutting_table_ui import render_cutting_table_shell

    render_cutting_table_shell()


def _sw() -> dict:
    sw = get_default_sermon_workshop()
    for key, text in {
        "entry": "Mindenki jól látja mások vétkét.",
        "starting_point": "Nátán egy szegény ember bárányáról mesél.",
        "first_shift": "Dávid haragra gerjed és ítél.",
        "reinterpretation": "Te vagy az az ember!",
        "arrival": "Az Úr elvette a vétkedet.",
    }.items():
        sw["arc"][key]["text"] = text
    return sw


def _app_with_copy() -> AppTest:
    at = AppTest.from_function(_render)
    at.session_state["last_igehely"] = "2Sám 12,1-13"
    at.session_state["passage_text"] = "Az Úr elküldte Nátánt Dávidhoz."
    at.session_state["ui_mode"] = "cutting_table"
    at.session_state[SERMON_WORKSHOP_KEY] = _sw()
    at.run(timeout=60)
    at.button(key="ct_create_copy").click().run(timeout=60)
    assert not at.exception
    return at


def _copy(at: AppTest) -> dict:
    return active_working_copy(normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY]))


def _markdown(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown)


def _view(at: AppTest, view: str) -> AppTest:
    at.session_state["ct_view"] = view
    return at.run(timeout=60)


def _add_scene(at: AppTest, unit_id: str) -> str:
    before = {s["id"] for s in _copy(at)["scenes"]}
    at.button(key=f"ct_scene_add_{unit_id}").click().run(timeout=60)
    assert not at.exception
    (new_id,) = {s["id"] for s in _copy(at)["scenes"]} - before
    return new_id


def _fingerprint(at: AppTest) -> str:
    state = {k: copy_module.deepcopy(at.session_state[k]) for k in PROJECT_DATA_KEYS if k in at.session_state}
    return project_content_fingerprint(state)


def test_views_switch_without_writing_and_board_shows_whole_sermon():
    at = _app_with_copy()
    units = _copy(at)["units"]
    assert len(units) == 5
    cards = [b for b in at.button if str(b.key or "").startswith("ct_card_")]
    assert len(cards) == 5
    fingerprint = _fingerprint(at)
    for view in ("arc", "grid", "rehearsal", "scenes"):
        _view(at, view)
        assert not at.exception, view
    assert _fingerprint(at) == fingerprint


def test_scene_text_saved_on_change_and_survives_view_switch():
    at = _app_with_copy()
    unit_id = _copy(at)["units"][3]["id"]
    at.session_state["ct_unit_pick"] = unit_id
    at.run(timeout=60)
    scene_id = _add_scene(at, unit_id)
    segment_id = segments_for_scene(_copy(at), scene_id)[0]["id"]
    at.text_input(key=f"ct_scene_title_{scene_id}").input("Nátán megszólítása").run(timeout=60)
    at.text_area(key=f"ct_seg_text_{segment_id}").input("Te vagy az az ember!").run(timeout=60)
    assert segments_for_scene(_copy(at), scene_id)[0]["text"] == "Te vagy az az ember!"

    _view(at, "arc")
    assert "Nátán megszólítása" in _markdown(at)
    _view(at, "scenes")
    assert at.text_area(key=f"ct_seg_text_{segment_id}").value == "Te vagy az az ember!"


def test_turn_mark_from_arc_view_shows_on_scene_card_and_both_marks_allowed():
    at = _app_with_copy()
    unit_id = _copy(at)["units"][3]["id"]
    at.session_state["ct_unit_pick"] = unit_id
    at.run(timeout=60)
    scene_id = _add_scene(at, unit_id)
    segment_id = segments_for_scene(_copy(at), scene_id)[0]["id"]
    at.text_area(key=f"ct_seg_text_{segment_id}").input("Te vagy az az ember!").run(timeout=60)

    _view(at, "arc")
    at.checkbox(key=f"ct_arc_turn_{segment_id}").check().run(timeout=60)
    at.checkbox(key=f"ct_arc_gospel_{segment_id}").check().run(timeout=60)
    segment = segments_for_scene(_copy(at), scene_id)[0]
    assert segment["turn"] and segment["gospel"]
    md = _markdown(at)
    assert "ct-arc-pin turn" in md and "ct-arc-pin gospel" in md

    _view(at, "scenes")
    assert at.checkbox(key=f"ct_seg_turn_{segment_id}").value is True
    row = next(m for m in at.markdown if "ct-chip turn" in str(m.value) and "ct-chip gospel" in str(m.value))
    assert row is not None


def test_motif_edited_on_scene_card_appears_in_grid_and_back():
    at = _app_with_copy()
    unit_id = _copy(at)["units"][1]["id"]

    _view(at, "grid")
    at.text_input(key="ct_new_motif_name").input("bárány")
    next(b for b in at.button if b.label == "Felvétel").click().run(timeout=60)
    assert not at.exception
    motif_id = _copy(at)["motifs"][0]["id"]

    _view(at, "scenes")
    at.session_state["ct_unit_pick"] = unit_id
    at.run(timeout=60)
    scene_id = _add_scene(at, unit_id)
    at.button(key=f"ct_scene_motif_add_{scene_id}").click().run(timeout=60)
    occurrence = _copy(at)["occurrences"][0]
    assert occurrence["scene_id"] == scene_id and occurrence["motif_id"] == motif_id
    at.text_area(key=f"ct_occ_meaning_{occurrence['id']}").input("egy kívülálló sérelme").run(timeout=60)

    _view(at, "grid")
    assert "egy kívülálló sérelme" in _markdown(at)
    # A szerkesztő a kiemelt motívumhoz nyílik
    assert f"ct_occ_meaning_{occurrence['id']}" not in [t.key for t in at.text_area]
    at.session_state["_ct_grid_motif"] = motif_id
    at.run(timeout=60)
    at.text_area(key=f"ct_occ_meaning_{occurrence['id']}").input("Dávid saját bűne").run(timeout=60)

    _view(at, "scenes")
    assert at.text_area(key=f"ct_occ_meaning_{occurrence['id']}").value == "Dávid saját bűne"


def test_no_image_rehearsal_is_transient_and_notes_are_separate():
    at = _app_with_copy()
    unit_id = _copy(at)["units"][0]["id"]
    at.session_state["ct_unit_pick"] = unit_id
    at.run(timeout=60)
    scene_id = _add_scene(at, unit_id)
    segment_id = segments_for_scene(_copy(at), scene_id)[0]["id"]
    at.text_area(key=f"ct_seg_text_{segment_id}").input("Egy autós a tükörben.").run(timeout=60)
    at.checkbox(key=f"ct_seg_is_image_{segment_id}").check().run(timeout=60)
    at.button(key=f"ct_seg_add_{scene_id}").click().run(timeout=60)
    second = segments_for_scene(_copy(at), scene_id)[1]["id"]
    at.text_area(key=f"ct_seg_text_{second}").input("Dávid Uriás után is ítélkezik.").run(timeout=60)

    _view(at, "rehearsal")
    assert "autós" in _markdown(at)
    before = copy_module.deepcopy(at.session_state[CUTTING_TABLE_KEY])
    at.toggle(key="ct_rehearsal_no_image").set_value(True).run(timeout=60)
    md = _markdown(at)
    assert "autós" not in md and "Uriás után" in md
    assert at.session_state[CUTTING_TABLE_KEY] == before

    at.text_area(key="ct_rehearsal_heard").input("Az önámítás maradt meg.").run(timeout=60)
    at.button(key="ct_rehearsal_save").click().run(timeout=60)
    rehearsal = _copy(at)["rehearsals"][0]
    assert rehearsal["listener_feedback"] == "Az önámítás maradt meg."
    assert rehearsal["own_impression"] == ""
    assert rehearsal["scope"] == "full"


def test_nothing_is_required_empty_scene_and_empty_views_render():
    at = _app_with_copy()
    unit_id = _copy(at)["units"][0]["id"]
    at.session_state["ct_unit_pick"] = unit_id
    at.run(timeout=60)
    _add_scene(at, unit_id)
    _view(at, "arc")
    assert "még üres" in _markdown(at)
    for view in ("grid", "rehearsal"):
        _view(at, view)
        assert not at.exception
        assert not at.error


def test_scene_cap_disables_add_with_explanation():
    at = _app_with_copy()
    table = at.session_state[CUTTING_TABLE_KEY]
    copy = active_working_copy(table)
    unit_id = copy["units"][0]["id"]
    copy["scenes"].extend(
        {"id": f"s{i}", "unit_id": unit_id, "title": "", "perspective": "", "sensory_detail": "", "note": ""}
        for i in range(MAX_SCENES)
    )
    at.session_state[CUTTING_TABLE_KEY] = table
    at.session_state["ct_unit_pick"] = unit_id
    at.run(timeout=60)
    button = at.button(key=f"ct_scene_add_{unit_id}")
    assert button.disabled
    assert len(scenes_for_unit(_copy(at), unit_id)) == MAX_SCENES
    assert any("mentési korlátjához" in str(m.value) for m in at.markdown)


def test_deleting_scene_with_text_needs_confirmation():
    at = _app_with_copy()
    unit_id = _copy(at)["units"][0]["id"]
    at.session_state["ct_unit_pick"] = unit_id
    at.run(timeout=60)
    scene_id = _add_scene(at, unit_id)
    segment_id = segments_for_scene(_copy(at), scene_id)[0]["id"]
    at.text_area(key=f"ct_seg_text_{segment_id}").input("Fontos mondat.").run(timeout=60)
    at.button(key=f"ct_del_{scene_id}").click().run(timeout=60)
    assert len(_copy(at)["scenes"]) == 1
    at.button(key=f"ct_del_no_{scene_id}").click().run(timeout=60)
    assert len(_copy(at)["scenes"]) == 1
    at.button(key=f"ct_del_{scene_id}").click().run(timeout=60)
    at.button(key=f"ct_del_yes_{scene_id}").click().run(timeout=60)
    assert _copy(at)["scenes"] == []


def test_background_material_is_read_only_and_not_copied():
    at = AppTest.from_function(_render)
    at.session_state["last_igehely"] = "2Sám 12,1-13"
    at.session_state["passage_text"] = "Az Úr elküldte Nátánt Dávidhoz."
    at.session_state["ui_mode"] = "cutting_table"
    at.session_state[SERMON_WORKSHOP_KEY] = _sw()
    at.session_state["text_workshop"] = {
        "text_main_idea": "Isten szava leleplez és megbocsát.",
        "approved_insights": [{"id": "i1", "content": "A példázat Dávidot a saját ítéletével szembesíti."}],
    }
    at.run(timeout=60)
    at.button(key="ct_create_copy").click().run(timeout=60)
    md = _markdown(at)
    assert "Isten szava leleplez és megbocsát." in md
    assert "A példázat Dávidot" in md
    table_json = str(at.session_state[CUTTING_TABLE_KEY])
    assert "leleplez" not in table_json and "A példázat Dávidot" not in table_json


def _app_with_image_segment() -> AppTest:
    at = _app_with_copy()
    unit_id = _copy(at)["units"][0]["id"]
    at.session_state["ct_unit_pick"] = unit_id
    at.run(timeout=60)
    scene_id = _add_scene(at, unit_id)
    segment_id = segments_for_scene(_copy(at), scene_id)[0]["id"]
    at.text_area(key=f"ct_seg_text_{segment_id}").input("Egy autós a tükörben.").run(timeout=60)
    at.checkbox(key=f"ct_seg_is_image_{segment_id}").check().run(timeout=60)
    return at


def test_no_image_mode_resets_when_leaving_rehearsal():
    at = _app_with_image_segment()
    _view(at, "rehearsal")
    at.toggle(key="ct_rehearsal_no_image").set_value(True).run(timeout=60)
    assert "autós" not in _markdown(at)
    _view(at, "arc")
    _view(at, "rehearsal")
    assert at.toggle(key="ct_rehearsal_no_image").value is False
    assert "autós" in _markdown(at)


def test_unsaved_rehearsal_draft_survives_view_switch_and_clears_after_save():
    at = _app_with_image_segment()
    _view(at, "rehearsal")
    at.text_area(key="ct_rehearsal_own").input("A kép túl hosszú.").run(timeout=60)
    _view(at, "scenes")
    _view(at, "rehearsal")
    assert at.text_area(key="ct_rehearsal_own").value == "A kép túl hosszú."
    assert _copy(at)["rehearsals"] == []
    at.button(key="ct_rehearsal_save").click().run(timeout=60)
    assert _copy(at)["rehearsals"][0]["own_impression"] == "A kép túl hosszú."
    assert at.text_area(key="ct_rehearsal_own").value == ""


def test_card_click_selects_unit_opens_scenes_and_marks_selection_accessibly():
    at = _app_with_copy()
    units = _copy(at)["units"]
    _view(at, "grid")
    target = units[3]["id"]
    at.button(key=f"ct_card_{target}").click().run(timeout=60)
    assert not at.exception
    assert at.session_state["ct_view"] == "scenes"
    assert at.session_state["ct_unit_pick"] == target
    selected = at.button(key=f"ct_card_{target}")
    assert selected.proto.type == "primary" and "Kiválasztva" in selected.label
    others = [at.button(key=f"ct_card_{u['id']}") for u in units if u["id"] != target]
    assert all("Kiválasztva" not in b.label and b.proto.type != "primary" for b in others)
    # A régi, ismétlődő vázlatpont-választó nincs többé
    assert not [p for p in at.get("button_group") if "Vázlatpont" in str(getattr(p, "label", ""))]
    assert any(f"ct_scene_add_{target}" == b.key for b in at.button)


def test_unit_details_main_motif_by_id_follows_rename():
    at = _app_with_copy()
    unit_id = _copy(at)["units"][1]["id"]
    _view(at, "grid")
    at.text_input(key="ct_new_motif_name").input("bárány")
    next(b for b in at.button if b.label == "Felvétel").click().run(timeout=60)
    motif_id = _copy(at)["motifs"][0]["id"]
    at.session_state["ct_unit_pick"] = unit_id
    _view(at, "scenes")
    at.text_input(key=f"ct_unit_passage_{unit_id}").input("2Sám 12,1–4").run(timeout=60)
    at.text_area(key=f"ct_unit_key_sentence_{unit_id}").input("Egyetlen bárány.").run(timeout=60)
    at.selectbox(key=f"ct_unit_main_motif_id_{unit_id}").set_value(motif_id).run(timeout=60)
    unit = _copy(at)["units"][1]
    assert (unit["passage"], unit["key_sentence"], unit["main_motif_id"]) == ("2Sám 12,1–4", "Egyetlen bárány.", motif_id)
    assert "◆ bárány" in _markdown(at)

    at.session_state["_ct_grid_motif"] = motif_id
    _view(at, "grid")
    at.text_input(key=f"ct_motif_name_{motif_id}").input("kisbárány").run(timeout=60)
    assert _copy(at)["units"][1]["main_motif_id"] == motif_id
    assert "◆ kisbárány" in _markdown(at)
    at.toggle(key="ct_card_details").set_value(False).run(timeout=60)
    md = _markdown(at)
    assert "◆ kisbárány" not in md and "Egyetlen bárány." not in md


def test_tension_and_role_are_optional_and_curve_is_opt_in():
    at = _app_with_copy()
    unit_id = _copy(at)["units"][0]["id"]
    at.session_state["ct_unit_pick"] = unit_id
    at.run(timeout=60)
    first = _add_scene(at, unit_id)
    second = _add_scene(at, unit_id)
    _view(at, "arc")
    assert 'class="ct-curve"' not in _markdown(at)
    at.toggle(key="ct_show_curve").set_value(True).run(timeout=60)
    md = _markdown(at)
    assert 'class="ct-curve"' in md and md.count('class="ct-curve-unset"') == 2
    assert "Még egy jelenetnek sincs feszültségértéke" in md
    at.button_group(key=f"ct_arc_tension_{first}").set_value(4).run(timeout=60)
    at.selectbox(key=f"ct_arc_role_{first}").set_value("custom").run(timeout=60)
    at.text_input(key=f"ct_arc_role_custom_{first}").input("Csend").run(timeout=60)
    scene = next(s for s in _copy(at)["scenes"] if s["id"] == first)
    assert (scene["tension"], scene["role"], scene["role_custom"]) == (4, "custom", "Csend")
    md = _markdown(at)
    assert md.count('class="ct-curve-pt"') == 1 and md.count('class="ct-curve-unset"') == 1
    assert "1 / 2 jelenetnek" in md and "Csend" in md
    # A görbe nézetváltás után is bekapcsolva marad, a jelenetkártyán is ugyanaz az adat
    _view(at, "scenes")
    assert at.button_group(key=f"ct_scene_tension_{first}").value == 4
    _view(at, "arc")
    assert at.toggle(key="ct_show_curve").value is True
    # A kijelölés megszüntetését (újbóli érintés → None) az AppTest nem tudja
    # szimulálni; az adatréteg None-t megadatlanként (0) tárol, lásd
    # test_tension_and_role_are_optional_and_validated. Böngészőben ellenőrizve.
    assert next(s for s in _copy(at)["scenes"] if s["id"] == second)["role"] == ""


def _app_with_two_images() -> tuple[AppTest, str, str]:
    at = _app_with_image_segment()
    copy = _copy(at)
    scene_id = copy["scenes"][0]["id"]
    first = segments_for_scene(copy, scene_id)[0]["id"]
    at.button(key=f"ct_seg_add_{scene_id}").click().run(timeout=60)
    second = segments_for_scene(_copy(at), scene_id)[1]["id"]
    at.text_area(key=f"ct_seg_text_{second}").input("Egy anya a bölcsőnél.").run(timeout=60)
    at.checkbox(key=f"ct_seg_is_image_{second}").check().run(timeout=60)
    at.button(key=f"ct_seg_add_{scene_id}").click().run(timeout=60)
    third = segments_for_scene(_copy(at), scene_id)[2]["id"]
    at.text_area(key=f"ct_seg_text_{third}").input("Dávid ítél.").run(timeout=60)
    return at, first, second


def test_global_and_individual_image_hiding_stay_consistent_and_transient():
    at, first, second = _app_with_two_images()
    _view(at, "rehearsal")
    before = copy_module.deepcopy(at.session_state[CUTTING_TABLE_KEY])
    fingerprint = _fingerprint(at)

    at.checkbox(key=f"ct_hide_{first}").check().run(timeout=60)
    md = _markdown(at)
    assert "autós" not in md and "bölcsőnél" in md
    assert at.toggle(key="ct_rehearsal_no_image").value is False

    at.checkbox(key=f"ct_hide_{second}").check().run(timeout=60)
    assert at.toggle(key="ct_rehearsal_no_image").value is True
    md = _markdown(at)
    assert "autós" not in md and "bölcsőnél" not in md and "Dávid ítél." in md

    at.toggle(key="ct_rehearsal_no_image").set_value(False).run(timeout=60)
    md = _markdown(at)
    assert "autós" in md and "bölcsőnél" in md
    assert at.checkbox(key=f"ct_hide_{first}").value is False

    at.toggle(key="ct_rehearsal_no_image").set_value(True).run(timeout=60)
    assert at.checkbox(key=f"ct_hide_{first}").value is True
    assert at.checkbox(key=f"ct_hide_{second}").value is True

    assert at.session_state[CUTTING_TABLE_KEY] == before
    assert _fingerprint(at) == fingerprint

    _view(at, "scenes")
    _view(at, "rehearsal")
    assert at.toggle(key="ct_rehearsal_no_image").value is False
    assert "autós" in _markdown(at)


def test_reader_dialog_opens_without_changing_data():
    at, first, _second = _app_with_two_images()
    _view(at, "rehearsal")
    at.checkbox(key=f"ct_hide_{first}").check().run(timeout=60)
    before = copy_module.deepcopy(at.session_state[CUTTING_TABLE_KEY])
    at.button(key="ct_reader_open").click().run(timeout=60)
    assert not at.exception
    readings = [str(m.value) for m in at.markdown if str(m.value).startswith('<article class="ct-reading')]
    readings = [r for r in readings if "is-focus" in r]
    assert readings and "autós" not in readings[0] and "bölcsőnél" in readings[0]
    assert "size-l" in readings[0]
    assert at.session_state[CUTTING_TABLE_KEY] == before


def test_view_switch_has_icons_and_mobile_two_by_two_grid():
    from cutting_table_style import CUTTING_TABLE_CSS

    at = _app_with_copy()
    switch = at.button_group(key="ct_view")
    # Az ikon külön mezőbe kerül; a felirat és az érték változatlan.
    options = {o.content: o.content_icon for o in switch.proto.options}
    assert options == {
        "Jelenetek": ":material/movie:",
        "Történetív": ":material/timeline:",
        "Képrács": ":material/grid_view:",
        "Halláspróba": ":material/hearing:",
    }
    mobile = CUTTING_TABLE_CSS.split("@media (max-width:640px)")[1]
    assert ".st-key-ct_view_switch" in mobile and "grid-template-columns:repeat(2,minmax(0,1fr))" in mobile
    assert ".st-key-ct_strip{flex-wrap:nowrap" in mobile and ".ct-strip-hint{display:block;}" in mobile
