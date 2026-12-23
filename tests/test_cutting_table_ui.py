"""Vágóasztal — főfül, mellékhatásmentes belépés, munkapéldány (1. fázis)."""

from __future__ import annotations

import copy
import inspect
import re
from pathlib import Path

from streamlit.testing.v1 import AppTest

from cutting_table_data import CUTTING_TABLE_KEY, normalize_cutting_table
from sermon_workshop_data import SERMON_WORKSHOP_KEY, get_default_sermon_workshop
from workspace_data import PROJECT_DATA_KEYS, project_content_fingerprint

ROOT = Path(__file__).resolve().parents[1]


def _render() -> None:
    from cutting_table_ui import render_cutting_table_shell

    render_cutting_table_shell()


def _app(sw: dict | None = None, **extra) -> AppTest:
    at = AppTest.from_function(_render)
    at.session_state["last_igehely"] = "Mk 2,1-12"
    at.session_state["passage_text"] = "Négyen hoztak hozzá egy béna embert."
    at.session_state["ui_mode"] = "cutting_table"
    if sw is not None:
        at.session_state[SERMON_WORKSHOP_KEY] = sw
    for key, value in extra.items():
        at.session_state[key] = value
    return at.run(timeout=60)


def _get(at: AppTest, key: str, default=None):
    return at.session_state[key] if key in at.session_state else default


def _project_state(at: AppTest) -> dict:
    return {key: copy.deepcopy(at.session_state[key]) for key in PROJECT_DATA_KEYS if key in at.session_state}


def _texts(at: AppTest) -> str:
    parts = [str(m.value) for m in at.markdown]
    parts += [str(c.value) for c in at.caption]
    parts += [str(e.label) for e in at.expander]
    return "\n".join(parts)


def _seven_sw(**arc_texts: str) -> dict:
    sw = get_default_sermon_workshop()
    for key, text in arc_texts.items():
        sw["arc"][key]["text"] = text
    return sw


def _movement(key: str, title: str, claim: str) -> dict:
    return {
        "key": key,
        "title": title,
        "function": "",
        "main_claim": claim,
        "development": [],
        "exegetical_support": [],
        "original_language_support": [],
        "historical_theological_support": [],
        "illustration_direction": "",
        "application_direction": "",
        "transition_to_next": "",
    }


# --- regisztráció ---------------------------------------------------------------


def test_shell_takes_only_the_optional_mentor_generate_fn():
    """M4: a shell egyetlen, opcionális, csak kulcsszóval adható hívófüggvényt
    kap, kizárólag a mentor élő módjához."""
    from cutting_table_ui import render_cutting_table_shell

    params = inspect.signature(render_cutting_table_shell).parameters
    assert list(params) == ["mentor_generate_fn"]
    param = params["mentor_generate_fn"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY and param.default is None


def test_app_registers_mode_in_order_and_keeps_direct_path():
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'options=["workshop", "sermon_workshop", CUTTING_TABLE_MODE, WRITING_DESK_MODE]' in src
    allowed = re.search(r'if st\.session_state\.get\("ui_mode"\) not in \((.*?)\):', src, re.S)
    assert allowed and "CUTTING_TABLE_MODE" in allowed.group(1)
    assert "CUTTING_TABLE_MODE: CUTTING_TABLE_LABEL" in src
    assert "render_cutting_table_shell(mentor_generate_fn=generate_text)" in src
    # Az Igehirdetési műhely közvetlen átadása érintetlen.
    assert "render_writing_desk_shell(generate_fn=generate_text)" in src


def test_app_resets_cutting_table_on_load_import_and_new_work():
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    for func in ("_apply_project_data_to_session", "deserialize_workspace", "_clear_workspace_content"):
        body = re.search(rf"def {func}\(.*?\n(?=def )", src, re.S)
        assert body, func
        assert "CUTTING_TABLE_KEY" in body.group(0), func
        assert "begin_cutting_table_resync" in body.group(0), func


# --- belépés ------------------------------------------------------------------


def test_intro_text_is_shown():
    at = _app()
    assert not at.exception
    assert "Ezt a lépést nyugodtan kihagyhatod" in _texts(at)


def test_without_outline_starts_with_an_empty_card_and_writes_nothing():
    at = _app(_seven_sw())
    assert not at.exception
    assert [b.key for b in at.button if str(b.key).startswith("ct_card_") and b.key != "ct_card_add"]
    assert "Vázlat és korábbi változatok" not in _texts(at)
    assert CUTTING_TABLE_KEY not in at.session_state


def test_pending_proposal_is_left_to_the_original_workshop():
    sw = _seven_sw()
    sw["developed_outline_candidate"] = {
        "outline": {"movements": [_movement("entry", "Cím", "Állítás")]},
        "reference": "Mk 2,1-12",
        "context_hash": "h",
        "generated_at": "",
    }
    at = _app(sw)
    before = copy.deepcopy(at.session_state[SERMON_WORKSHOP_KEY])
    assert "döntésre váró javaslat" in _texts(at)
    at.run(timeout=60)
    assert at.session_state[SERMON_WORKSHOP_KEY] == before
    assert at.session_state[SERMON_WORKSHOP_KEY]["developed_outline_candidate"] is not None


def test_opening_and_reopening_does_not_change_project_fingerprint():
    sw = _seven_sw(entry="Négyen viszik az ágyat.", arrival="Viszi az ágyát.")
    at = _app(sw)
    before = project_content_fingerprint(_project_state(at))
    at.run(timeout=60)
    assert project_content_fingerprint(_project_state(at)) == before
    assert CUTTING_TABLE_KEY not in at.session_state


# --- munkapéldány ---------------------------------------------------------------


def _first_edit(at: AppTest, text: str = "Elkezdtem.") -> dict:
    unit_id = at.session_state["_ct_draft"]["copy"]["units"][0]["id"]
    at.text_area(key=f"ct_say_{unit_id}").input(text).run(timeout=60)
    assert not at.exception
    return normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])


def test_single_layer_needs_no_choice_and_cards_keep_source_intact():
    at = _app(_seven_sw(entry="Négyen viszik az ágyat.", arrival="Viszi az ágyát."))
    assert not [r for r in at.radio if r.key == "ct_new_copy_layer"]
    source_before = copy.deepcopy(at.session_state[SERMON_WORKSHOP_KEY])
    (working,) = _first_edit(at)["copies"]
    assert [u["working_title"] for u in working["units"]] == ["Belépés", "Megérkezés"]
    assert working["source"]["layer"] == "points"
    assert at.session_state[SERMON_WORKSHOP_KEY] == source_before


def test_two_layers_default_to_developed_and_allow_points():
    sw = _seven_sw(entry="Négyen viszik az ágyat.")
    sw["developed_outline"] = {
        "structure_mode": "",
        "structure_note": "",
        "movements": [_movement("a", "Az ágy", "Mások viszik"), _movement("b", "A szó", "Megbocsáttattak")],
    }
    at = _app(sw)
    assert at.session_state["_ct_draft"]["copy"]["source"]["layer"] == "developed"
    radio = at.radio(key="ct_new_copy_layer")
    assert radio.value == "developed"
    radio.set_value("points").run(timeout=60)
    at.button(key="ct_create_new_copy").click().run(timeout=60)
    (working,) = normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])["copies"]
    assert working["source"]["layer"] == "points"
    assert len(working["units"]) == 1


def test_source_change_is_flagged_and_old_copy_is_kept():
    at = _app(_seven_sw(entry="Négyen viszik az ágyat."))
    (first,) = _first_edit(at)["copies"]
    changed = copy.deepcopy(at.session_state[SERMON_WORKSHOP_KEY])
    changed["arc"]["entry"]["text"] = "Négyen hozzák a tetőn át."
    at.session_state[SERMON_WORKSHOP_KEY] = changed
    at.run(timeout=60)
    assert "A vázlatod azóta változott" in _texts(at)
    assert normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])["copies"] == [first]
    assert first["source"]["units"][0]["text"] == "Négyen viszik az ágyat."

    at.button(key="ct_create_new_copy").click().run(timeout=60)
    table = normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])
    assert len(table["copies"]) == 2 and table["copies"][0] == first
    assert table["active_copy_id"] == table["copies"][1]["id"]
    assert "A vázlatod azóta változott" not in _texts(at)

    at.selectbox(key="ct_active_copy").set_value(first["id"]).run(timeout=60)
    assert normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])["active_copy_id"] == first["id"]
    assert "A vázlatod azóta változott" in _texts(at)


def test_resync_clears_previous_project_ui_state():
    sw = _seven_sw(entry="Egy.")
    sw["developed_outline"] = {"movements": [_movement("a", "A", "Állítás")]}
    at = _app(sw)
    at.radio(key="ct_new_copy_layer").set_value("points").run(timeout=60)
    at.button(key="ct_idea_next").click().run(timeout=60)
    old_draft = at.session_state["_ct_draft"]["copy"]["id"]
    assert len(at.session_state["_ct_ideas"]["seen"]) == 2
    at.session_state["_ct_ui_resync"] = True
    at.run(timeout=60)
    assert at.radio(key="ct_new_copy_layer").value == "developed"
    assert at.session_state["_ct_draft"]["copy"]["id"] != old_draft
    assert len(at.session_state["_ct_ideas"]["seen"]) == 1
    assert "_ct_ui_resync" not in at.session_state
