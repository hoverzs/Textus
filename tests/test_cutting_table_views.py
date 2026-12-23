"""Vágóasztal — kártyák, a három nézet és az első módosításkor mentés."""

from __future__ import annotations

import copy as copy_module

from streamlit.testing.v1 import AppTest

from cutting_table_data import (
    CUTTING_TABLE_KEY,
    MAX_UNITS,
    active_working_copy,
    normalize_cutting_table,
    unit_segments,
    unit_thought,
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


def _app_with_outline() -> AppTest:
    at = AppTest.from_function(_render)
    at.session_state["last_igehely"] = "2Sám 12,1-13"
    at.session_state["passage_text"] = "Az Úr elküldte Nátánt Dávidhoz."
    at.session_state["ui_mode"] = "cutting_table"
    at.session_state[SERMON_WORKSHOP_KEY] = _sw()
    at.run(timeout=60)
    assert not at.exception
    return at


def _copy(at: AppTest) -> dict:
    """A most látható munkapéldány: a mentett, vagy a még el nem mentett."""
    if CUTTING_TABLE_KEY in at.session_state:
        copy = active_working_copy(normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY]))
        if copy:
            return copy
    return at.session_state["_ct_draft"]["copy"]


def _markdown(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown)


def _view(at: AppTest, view: str) -> AppTest:
    at.session_state["ct_view"] = view
    at.run(timeout=60)
    assert not at.exception, view
    return at


def _pick(at: AppTest, index: int) -> str:
    unit_id = _copy(at)["units"][index]["id"]
    at.button(key=f"ct_card_{unit_id}").click().run(timeout=60)
    return unit_id


def _say(at: AppTest, unit_id: str, text: str) -> None:
    at.text_area(key=f"ct_say_{unit_id}").input(text).run(timeout=60)
    assert not at.exception


def _fingerprint(at: AppTest) -> str:
    state = {k: copy_module.deepcopy(at.session_state[k]) for k in PROJECT_DATA_KEYS if k in at.session_state}
    return project_content_fingerprint(state)


def _add_motif(at: AppTest, name: str) -> str:
    _view(at, "arc")
    at.text_input(key="ct_new_motif_name").input(name)
    next(b for b in at.button if b.label == "Motívum felvétele").click().run(timeout=60)
    assert not at.exception
    return _copy(at)["motifs"][-1]["id"]


# --- megnyitás és első módosítás ------------------------------------------------


def test_views_switch_without_writing_and_strip_shows_whole_sermon():
    at = _app_with_outline()
    assert len([b for b in at.button if str(b.key or "").startswith("ct_card_") and b.key != "ct_card_add"]) == 5
    fingerprint = _fingerprint(at)
    for view in ("arc", "rehearsal", "scenes"):
        _view(at, view)
        assert not at.error
    assert _fingerprint(at) == fingerprint and CUTTING_TABLE_KEY not in at.session_state


def test_first_edit_stores_the_same_cards_that_were_shown():
    at = _app_with_outline()
    shown = [u["id"] for u in _copy(at)["units"]]
    _say(at, shown[0], "Más hibáját messziről látjuk.")
    assert CUTTING_TABLE_KEY in at.session_state
    assert [u["id"] for u in _copy(at)["units"]] == shown


def test_works_without_any_outline_from_an_empty_card():
    at = AppTest.from_function(_render)
    at.session_state["ui_mode"] = "cutting_table"
    at.run(timeout=60)
    assert not at.exception
    (unit,) = _copy(at)["units"]
    at.text_area(key=f"ct_thought_{unit['id']}").input("Isten előbb lép.").run(timeout=60)
    copy = _copy(at)
    assert unit_thought(copy, copy["units"][0]) == "Isten előbb lép."
    at.button(key="ct_card_add").click().run(timeout=60)
    assert len(_copy(at)["units"]) == 2 and at.session_state["ct_unit_pick"] == _copy(at)["units"][1]["id"]


# --- szerkesztés ------------------------------------------------------------------


def test_spoken_text_is_saved_on_change_and_survives_view_switch():
    at = _app_with_outline()
    unit_id = _pick(at, 3)
    _say(at, unit_id, "Te vagy az az ember!")
    assert [g["text"] for g in unit_segments(_copy(at), unit_id)] == ["Te vagy az az ember!"]
    _view(at, "arc")
    assert "Te vagy az az ember!" in _markdown(at)
    _view(at, "scenes")
    assert at.text_area(key=f"ct_say_{unit_id}").value == "Te vagy az az ember!"


def test_thought_edit_keeps_the_original_and_can_be_restored():
    at = _app_with_outline()
    unit_id = _pick(at, 0)
    at.text_area(key=f"ct_thought_{unit_id}").input("Átírtam.").run(timeout=60)
    assert unit_thought(_copy(at), _copy(at)["units"][0]) == "Átírtam."
    assert at.session_state[SERMON_WORKSHOP_KEY]["arc"]["entry"]["text"] == "Mindenki jól látja mások vétkét."
    assert "Eredeti vázlatszöveg" in _markdown(at)
    at.button(key=f"ct_original_{unit_id}").click().run(timeout=60)
    assert unit_thought(_copy(at), _copy(at)["units"][0]) == "Mindenki jól látja mások vétkét."
    assert at.text_area(key=f"ct_thought_{unit_id}").value == "Mindenki jól látja mások vétkét."


def test_card_with_text_is_deleted_after_confirmation_and_can_be_undone():
    at = _app_with_outline()
    unit_id = _pick(at, 1)
    _say(at, unit_id, "Fontos mondat.")
    before = _copy(at)
    at.button(key=f"ct_del_{unit_id}").click().run(timeout=60)
    assert len(_copy(at)["units"]) == 5
    at.button(key=f"ct_del_no_{unit_id}").click().run(timeout=60)
    assert len(_copy(at)["units"]) == 5
    at.button(key=f"ct_del_{unit_id}").click().run(timeout=60)
    at.button(key=f"ct_del_yes_{unit_id}").click().run(timeout=60)
    assert unit_id not in [u["id"] for u in _copy(at)["units"]] and "Fontos mondat." not in str(_copy(at)["segments"])
    at.button(key="ct_undo").click().run(timeout=60)
    restored = _copy(at)
    assert restored["units"] == before["units"] and restored["segments"] == before["segments"]


def test_card_click_selects_and_marks_selection_accessibly():
    at = _app_with_outline()
    units = _copy(at)["units"]
    _view(at, "arc")
    target = _pick(at, 3)
    assert at.session_state["ct_view"] == "scenes" and at.session_state["ct_unit_pick"] == target
    selected = at.button(key=f"ct_card_{target}")
    assert selected.proto.type == "primary" and "Kiválasztva" in selected.label
    others = [at.button(key=f"ct_card_{u['id']}") for u in units if u["id"] != target]
    assert all("Kiválasztva" not in b.label and b.proto.type != "primary" for b in others)
    assert at.text_area(key=f"ct_say_{target}") is not None


def test_card_cap_disables_add_with_explanation():
    at = _app_with_outline()
    _say(at, _pick(at, 0), "Egy.")
    table = at.session_state[CUTTING_TABLE_KEY]
    copy = active_working_copy(table)
    template = copy["units"][0]
    copy["units"].extend({**template, "id": f"u{i}"} for i in range(MAX_UNITS - len(copy["units"])))
    at.session_state[CUTTING_TABLE_KEY] = table
    at.run(timeout=60)
    assert at.button(key="ct_card_add").disabled and at.button(key="ct_card_add").help
    assert any("kártya 40 / 40" in str(m.value) for m in at.markdown)


def test_unit_details_are_saved_and_shown_in_the_overview():
    at = _app_with_outline()
    unit_id = _pick(at, 1)
    at.text_input(key=f"ct_unit_passage_{unit_id}").input("2Sám 12,1–4").run(timeout=60)
    at.text_input(key=f"ct_unit_working_title_{unit_id}").input("A bárány").run(timeout=60)
    unit = _copy(at)["units"][1]
    assert (unit["passage"], unit["working_title"]) == ("2Sám 12,1–4", "A bárány")
    _view(at, "arc")
    assert "2Sám 12,1–4" in _markdown(at) and "A bárány" in at.button(key=f"ct_card_{unit_id}").label


def test_background_material_is_read_only_and_not_copied():
    at = _app_with_outline()
    at.session_state["text_workshop"] = {
        "text_main_idea": "Isten szava leleplez és megbocsát.",
        "approved_insights": [{"id": "i1", "content": "A példázat Dávidot a saját ítéletével szembesíti."}],
    }
    at.run(timeout=60)
    md = _markdown(at)
    assert "Isten szava leleplez és megbocsát." in md and "A példázat Dávidot" in md
    _say(at, _pick(at, 0), "Egy.")
    table_json = str(at.session_state[CUTTING_TABLE_KEY])
    assert "leleplez" not in table_json and "A példázat Dávidot" not in table_json


# --- áttekintés -------------------------------------------------------------------


def test_turn_mark_from_overview_shows_on_the_card_and_both_marks_allowed():
    at = _app_with_outline()
    unit_id = _pick(at, 3)
    _say(at, unit_id, "Te vagy az az ember!")
    _view(at, "arc")
    at.checkbox(key=f"ct_arc_turn_{unit_id}").check().run(timeout=60)
    at.checkbox(key=f"ct_arc_gospel_{unit_id}").check().run(timeout=60)
    (segment,) = unit_segments(_copy(at), unit_id)
    assert segment["turn"] and segment["gospel"] and segment["text"] == "Te vagy az az ember!"
    md = _markdown(at)
    assert "ct-arc-pin turn" in md and "ct-arc-pin gospel" in md
    _view(at, "scenes")
    assert at.checkbox(key=f"ct_mark_turn_{unit_id}").value is True


def test_motif_is_placed_on_cards_and_follows_rename():
    at = _app_with_outline()
    unit_id = _copy(at)["units"][1]["id"]
    motif_id = _add_motif(at, "bárány")
    at.button_group(key=f"ct_motif_cards_{motif_id}").set_value([unit_id]).run(timeout=60)
    (occurrence,) = _copy(at)["occurrences"]
    assert (occurrence["unit_id"], occurrence["motif_id"]) == (unit_id, motif_id)
    at.text_input(key=f"ct_occ_meaning_{occurrence['id']}").input("Dávid saját bűne").run(timeout=60)
    assert _copy(at)["occurrences"][0]["meaning"] == "Dávid saját bűne"
    at.session_state["_ct_grid_motif"] = ""  # kiemelés nélkül az összes motívum útja látszik
    at.run(timeout=60)
    assert "Dávid saját bűne" in _markdown(at)
    at.session_state["_ct_grid_motif"] = motif_id
    at.run(timeout=60)
    at.text_input(key=f"ct_motif_name_{motif_id}").input("kisbárány").run(timeout=60)
    assert _copy(at)["motifs"][0]["id"] == motif_id and "kisbárány" in _markdown(at)


def test_dramaturgy_is_optional_and_curve_appears_from_two_values():
    at = _app_with_outline()
    first, second = (u["id"] for u in _copy(at)["units"][:2])
    _say(at, _pick(at, 0), "Egy.")
    _view(at, "arc")
    assert 'class="ct-curve"' not in _markdown(at)
    at.button_group(key=f"ct_arc_tension_{first}").set_value(4).run(timeout=60)
    assert 'class="ct-curve"' not in _markdown(at)
    at.button_group(key=f"ct_arc_tension_{second}").set_value(2).run(timeout=60)
    assert 'class="ct-curve"' in _markdown(at)
    at.selectbox(key=f"ct_arc_role_{first}").set_value("custom").run(timeout=60)
    at.text_input(key=f"ct_arc_role_custom_{first}").input("Csend").run(timeout=60)
    scene = next(s for s in _copy(at)["scenes"] if s["unit_id"] == first)
    assert (scene["tension"], scene["role"], scene["role_custom"]) == (4, "custom", "Csend")
    # A kijelölés megszüntetését az AppTest nem tudja szimulálni; az adatréteg
    # None-t megadatlanként (0) tárol: test_tension_and_role_are_optional_and_validated.


def test_nothing_is_required_empty_overview_explains_itself():
    at = _app_with_outline()
    _view(at, "arc")
    assert "Amint megírsz egy-egy kártyát" in _markdown(at)
    _view(at, "rehearsal")
    assert not at.error


# --- halláspróba --------------------------------------------------------------------


def _app_with_images(count: int = 1) -> tuple[AppTest, list[str]]:
    texts = ["Egy autós a tükörben.", "Egy anya a bölcsőnél."][:count]
    at = _app_with_outline()
    unit_ids = [u["id"] for u in _copy(at)["units"]]
    for unit_id, text in zip(unit_ids, texts):
        at.button(key=f"ct_card_{unit_id}").click().run(timeout=60)
        _say(at, unit_id, text)
        at.checkbox(key=f"ct_mark_is_image_{unit_id}").check().run(timeout=60)
    at.button(key=f"ct_card_{unit_ids[count]}").click().run(timeout=60)
    _say(at, unit_ids[count], "Dávid ítél.")
    return at, [unit_segments(_copy(at), u)[0]["id"] for u in unit_ids[:count]]


def test_no_image_rehearsal_is_transient_and_notes_are_saved():
    at, _ids = _app_with_images()
    _view(at, "rehearsal")
    assert "autós" in _markdown(at)
    before = copy_module.deepcopy(at.session_state[CUTTING_TABLE_KEY])
    at.toggle(key="ct_rehearsal_no_image").set_value(True).run(timeout=60)
    md = _markdown(at)
    assert "autós" not in md and "Dávid ítél." in md
    assert at.session_state[CUTTING_TABLE_KEY] == before
    at.text_area(key="ct_rehearsal_own").input("Az önámítás maradt meg.").run(timeout=60)
    at.button(key="ct_rehearsal_save").click().run(timeout=60)
    (rehearsal,) = _copy(at)["rehearsals"]
    assert (rehearsal["own_impression"], rehearsal["scope"]) == ("Az önámítás maradt meg.", "full")


def test_no_image_mode_resets_when_leaving_rehearsal():
    at, _ids = _app_with_images()
    _view(at, "rehearsal")
    at.toggle(key="ct_rehearsal_no_image").set_value(True).run(timeout=60)
    assert "autós" not in _markdown(at)
    _view(at, "arc")
    _view(at, "rehearsal")
    assert at.toggle(key="ct_rehearsal_no_image").value is False
    assert "autós" in _markdown(at)


def test_unsaved_rehearsal_draft_survives_view_switch_and_clears_after_save():
    at, _ids = _app_with_images()
    _view(at, "rehearsal")
    at.text_area(key="ct_rehearsal_own").input("A kép túl hosszú.").run(timeout=60)
    _view(at, "scenes")
    _view(at, "rehearsal")
    assert at.text_area(key="ct_rehearsal_own").value == "A kép túl hosszú."
    assert _copy(at)["rehearsals"] == []
    at.button(key="ct_rehearsal_save").click().run(timeout=60)
    assert _copy(at)["rehearsals"][0]["own_impression"] == "A kép túl hosszú."
    assert at.text_area(key="ct_rehearsal_own").value == ""


def test_global_and_individual_image_hiding_stay_consistent_and_transient():
    at, (first, second) = _app_with_images(2)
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


def test_reader_dialog_opens_without_changing_data():
    at, (first, _second) = _app_with_images(2)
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


def test_view_switch_has_three_views_with_icons_and_fits_on_mobile():
    from cutting_table_style import CUTTING_TABLE_CSS

    at = _app_with_outline()
    options = {o.content: o.content_icon for o in at.button_group(key="ct_view").proto.options}
    assert options == {
        "Szerkesztés": ":material/edit:",
        "Áttekintés": ":material/timeline:",
        "Halláspróba": ":material/hearing:",
    }
    mobile = CUTTING_TABLE_CSS.split("@media (max-width:640px)")[1]
    assert ".st-key-ct_view_switch" in mobile and "grid-template-columns:repeat(3,minmax(0,1fr))" in mobile
    assert ".st-key-ct_strip{flex-wrap:nowrap" in mobile
