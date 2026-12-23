"""Vágóasztal → Íróasztal átadás: tiszta szöveg, védett kézirat, visszaállítás."""

from __future__ import annotations

import copy as copy_module
import io
import json

import pytest
from docx import Document
from streamlit.testing.v1 import AppTest

import cutting_table_handoff as handoff
import writing_desk_ui
from cutting_table_data import (
    CUTTING_TABLE_KEY,
    active_working_copy,
    add_motif,
    add_occurrence,
    add_rehearsal,
    add_scene,
    add_segment,
    create_working_copy,
    move_scene,
    move_unit,
    normalize_cutting_table,
    segments_for_scene,
    update_scene,
    update_segment,
    update_unit,
)
from workspace_data import EXCLUDED_SESSION_KEYS, build_project_data, sanitize_project_data
from writing_desk_data import (
    WRITING_DESK_KEY,
    draft_visible_text,
    set_writing_desk_draft,
    writing_desk_draft_content,
)
from writing_desk_docx import build_writing_desk_docx_bytes

SPOKEN = ["Négyen jönnek az utcán.", "A ház tele van.", "Leül a küszöbre.", "Kelj fel és járj!"]


def _build(state) -> dict:
    """Két kitöltött és egy üres vázlatpont, minden belső mezőben TITOK jelzéssel."""
    copy = create_working_copy(
        state,
        model="simple",
        layer="points",
        fingerprint="f",
        reference="Mk 2,1-12",
        units=[{"source_key": k, "title": f"TITOK {k}", "text": f"TITOK forrás {k}"} for k in "abc"],
    )
    cid = copy["id"]
    first, second, _empty = [u["id"] for u in copy["units"]]
    update_unit(state, cid, first, key_sentence="TITOK kulcsmondat", passage="TITOK igehely")
    texts = iter(SPOKEN)
    for unit_id, count in ((first, 2), (second, 1), (second, 1)):
        scene_id = add_scene(state, cid, unit_id)
        update_scene(state, cid, scene_id, title="TITOK jelenet", note="TITOK jegyzet", sensory_detail="TITOK")
        while len(segments_for_scene(_active(state), scene_id)) < count:
            add_segment(state, cid, scene_id)
        for segment in segments_for_scene(_active(state), scene_id):
            update_segment(
                state,
                cid,
                segment["id"],
                text=next(texts),
                is_image=True,
                turn=True,
                gospel=True,
                source_note="TITOK forrás",
                private_note="TITOK magán",
            )
    motif_id = add_motif(state, cid, "TITOK motívum")
    add_occurrence(state, cid, motif_id=motif_id, unit_id=first)
    add_rehearsal(state, cid, scope="full", own_impression="TITOK benyomás", listener_feedback="TITOK")
    state["_ct_mentor_answer"] = "TITOK mentorválasz"
    return _active(state)


def _active(state) -> dict:
    return active_working_copy(normalize_cutting_table(state[CUTTING_TABLE_KEY]))


def _desk(state) -> str:
    return writing_desk_draft_content(state[WRITING_DESK_KEY]) if WRITING_DESK_KEY in state else ""


def _lines(html: str) -> list[str]:
    return [line for line in draft_visible_text(html).split("\n") if line.strip()]


@pytest.fixture()
def state(monkeypatch):
    import streamlit as st

    session: dict = {}
    monkeypatch.setattr(st, "session_state", session)
    monkeypatch.setattr(st, "toast", lambda *a, **k: None)
    monkeypatch.setattr(writing_desk_ui.st, "session_state", session)
    return session


# --- a szöveg ---------------------------------------------------------------


def test_only_spoken_text_in_order_with_blank_line_between_scenes(state):
    result = handoff.spoken_manuscript(_build(state))
    a, b, c, d = SPOKEN
    assert result.html == f"<p>{a}</p><p>{b}</p><p><br></p><p>{c}</p><p><br></p><p>{d}</p>"
    assert result.empty_units == 1


def test_reordering_changes_the_manuscript(state):
    copy = _build(state)
    second = copy["units"][1]["id"]
    scene = [s for s in copy["scenes"] if s["unit_id"] == second][1]["id"]
    move_scene(state, copy["id"], scene, -1)
    move_unit(state, copy["id"], second, -1)
    a, b, c, d = SPOKEN
    assert _lines(handoff.spoken_manuscript(_active(state)).html) == [d, c, a, b]


def test_special_characters_and_inner_line_breaks_survive(state):
    copy = _build(state)
    text = "Ő < mi & ti\nmásodik sor\n\nÚj <b>bekezdés</b>"
    update_segment(state, copy["id"], copy["segments"][0]["id"], text=text)
    handoff.request_handoff()
    assert _lines(_desk(state))[:3] == ["Ő < mi & ti", "második sor", "Új <b>bekezdés</b>"]


# --- átadás, védelem -------------------------------------------------------------


def test_empty_desk_gets_the_text_at_once_and_copy_is_untouched(state):
    _build(state)
    before = copy_module.deepcopy(state[CUTTING_TABLE_KEY])
    handoff.request_handoff()
    assert _lines(_desk(state)) == SPOKEN
    assert state["ui_mode"] == "writing_desk"
    assert state[CUTTING_TABLE_KEY] == before
    assert writing_desk_ui.WRITING_DESK_REPLACED_DRAFT_KEY not in state


def test_existing_draft_is_only_asked_about_and_cancel_keeps_it(state):
    copy = _build(state)
    set_writing_desk_draft(state, "<p>Régi kézirat.</p>")
    handoff.request_handoff()
    assert state[handoff.HANDOFF_CONFIRM_KEY] == copy["id"]
    assert _desk(state) == "<p>Régi kézirat.</p>"
    assert "ui_mode" not in state
    handoff.cancel_handoff()
    assert handoff.HANDOFF_CONFIRM_KEY not in state
    assert _desk(state) == "<p>Régi kézirat.</p>"


@pytest.mark.parametrize("old", ["<p>Régi <strong>kézirat</strong>.</p>", "Régi kézirat."])
def test_append_keeps_the_old_text_first(state, old):
    _build(state)
    set_writing_desk_draft(state, old)
    handoff.append_handoff()
    assert _lines(_desk(state)) == ["Régi kézirat.", *SPOKEN]
    assert ("<strong>" in _desk(state)) == ("<strong>" in old)
    assert writing_desk_ui.WRITING_DESK_REPLACED_DRAFT_KEY not in state


@pytest.mark.parametrize("finish", [handoff.append_handoff, handoff.replace_handoff])
def test_same_text_again_makes_no_duplicate_and_asks_nothing(state, finish):
    _build(state)
    set_writing_desk_draft(state, "<p>Régi kézirat.</p>")
    finish()
    before = _desk(state)
    state["ui_mode"] = "cutting_table"
    handoff.request_handoff()
    assert _desk(state) == before
    assert handoff.HANDOFF_CONFIRM_KEY not in state
    assert state["ui_mode"] == "writing_desk"


def test_changed_text_or_order_is_not_taken_for_the_same(state):
    copy = _build(state)
    handoff.request_handoff()
    move_scene(state, copy["id"], [s for s in copy["scenes"]][2]["id"], -1)
    handoff.request_handoff()
    assert state[handoff.HANDOFF_CONFIRM_KEY] == copy["id"]


# --- visszaállítás ------------------------------------------------------------


def test_replaced_draft_comes_back_in_one_step_and_nothing_is_lost(state):
    _build(state)
    set_writing_desk_draft(state, "<p>Régi <em>kézirat</em>.</p>")
    handoff.replace_handoff()
    assert _lines(_desk(state)) == SPOKEN
    new = _desk(state)
    writing_desk_ui.consume_writing_desk_draft_resync_flag()
    writing_desk_ui.restore_replaced_writing_desk_draft()
    assert _desk(state) == "<p>Régi <em>kézirat</em>.</p>"
    writing_desk_ui.consume_writing_desk_draft_resync_flag()
    writing_desk_ui.restore_replaced_writing_desk_draft()
    assert _desk(state) == new


def test_append_after_replace_keeps_the_restorable_draft(state):
    copy = _build(state)
    set_writing_desk_draft(state, "<p>Régi kézirat.</p>")
    handoff.replace_handoff()
    update_segment(state, copy["id"], copy["segments"][0]["id"], text="Más kezdés.")
    handoff.append_handoff()
    writing_desk_ui.restore_replaced_writing_desk_draft()
    assert _desk(state) == "<p>Régi kézirat.</p>"


def test_project_change_drops_the_restorable_draft_and_it_is_never_saved(state):
    _build(state)
    set_writing_desk_draft(state, "<p>Régi kézirat.</p>")
    handoff.replace_handoff()
    assert "Régi kézirat" not in json.dumps(build_project_data(state), ensure_ascii=False)
    assert writing_desk_ui.WRITING_DESK_REPLACED_DRAFT_KEY in EXCLUDED_SESSION_KEYS
    writing_desk_ui.begin_writing_desk_draft_resync()  # betöltés / import / új munka
    assert writing_desk_ui.WRITING_DESK_REPLACED_DRAFT_KEY not in state


def test_stale_editor_state_cannot_write_back_over_the_handoff(state):
    _build(state)
    set_writing_desk_draft(state, "<p>Régi kézirat.</p>")
    handoff.replace_handoff()
    state[writing_desk_ui.WRITING_DESK_DRAFT_WIDGET_KEY] = {"html": "<p>Régi kézirat.</p>"}
    writing_desk_ui.flush_writing_desk_draft_from_widget()
    assert _lines(_desk(state)) == SPOKEN


# --- mentés, visszatöltés, DOCX ------------------------------------------------


def test_save_load_and_docx_keep_the_text(state):
    _build(state)
    handoff.request_handoff()
    saved = json.loads(json.dumps(build_project_data(state), ensure_ascii=False))
    loaded = sanitize_project_data(saved)
    assert _desk(loaded) == _desk(state)
    assert normalize_cutting_table(loaded[CUTTING_TABLE_KEY]) == normalize_cutting_table(state[CUTTING_TABLE_KEY])
    document = Document(io.BytesIO(build_writing_desk_docx_bytes(_desk(loaded))))
    assert [p.text for p in document.paragraphs if p.text.strip()] == SPOKEN


# --- felület ------------------------------------------------------------------


def _render() -> None:
    import streamlit as st

    from cutting_table_ui import render_cutting_table_shell
    from writing_desk_ui import render_writing_desk_shell

    if st.session_state.get("ui_mode") == "writing_desk":
        render_writing_desk_shell()
    else:
        render_cutting_table_shell()


def _app(draft: str = "") -> AppTest:
    seed: dict = {}
    _build(seed)
    at = AppTest.from_function(_render)
    at.session_state["last_igehely"] = "Mk 2,1-12"
    at.session_state["ui_mode"] = "cutting_table"
    at.session_state[CUTTING_TABLE_KEY] = seed[CUTTING_TABLE_KEY]
    if draft:
        set_writing_desk_draft(seed, draft)
        at.session_state[WRITING_DESK_KEY] = seed[WRITING_DESK_KEY]
    at.run(timeout=60)
    assert not at.exception
    return at


def _keys(at: AppTest) -> set[str]:
    return {b.key for b in at.button}


def test_ui_button_is_in_every_view_and_names_the_empty_point():
    at = _app()
    for view in ("scenes", "arc", "grid", "rehearsal"):
        at.session_state["ct_view"] = view
        at.run(timeout=60)
        assert not at.exception
        assert "ct_handoff_start" in _keys(at)
    assert any("1 vázlatpontnak még nincs" in c.value for c in at.caption)


def test_ui_rehearsal_hiding_does_not_affect_the_handoff():
    at = _app()
    at.session_state["ct_view"] = "rehearsal"
    at.run(timeout=60)
    at.toggle(key="ct_rehearsal_no_image").set_value(True).run(timeout=60)
    assert SPOKEN[0] not in "\n".join(m.value for m in at.markdown)
    at.button(key="ct_handoff_start").click().run(timeout=60)
    assert not at.exception
    assert _lines(_desk(at.session_state)) == SPOKEN


def test_ui_replace_then_restore():
    at = _app("<p>Régi kézirat.</p>")
    at.button(key="ct_handoff_start").click().run(timeout=60)
    assert {"ct_handoff_append", "ct_handoff_replace", "ct_handoff_cancel"} <= _keys(at)
    assert "ct_handoff_start" not in _keys(at)
    assert _desk(at.session_state) == "<p>Régi kézirat.</p>"
    at.button(key="ct_handoff_replace").click().run(timeout=60)
    assert not at.exception
    assert _lines(_desk(at.session_state)) == SPOKEN
    at.button(key="writing_desk_restore_draft").click().run(timeout=60)
    assert not at.exception
    assert _desk(at.session_state) == "<p>Régi kézirat.</p>"


def test_ui_without_spoken_text_the_button_is_disabled():
    at = AppTest.from_function(_render)
    seed: dict = {}
    create_working_copy(
        seed,
        model="simple",
        layer="points",
        fingerprint="f",
        reference="Mk 2",
        units=[{"source_key": "a", "title": "Cím", "text": "Vázlat"}],
    )
    at.session_state["ui_mode"] = "cutting_table"
    at.session_state[CUTTING_TABLE_KEY] = seed[CUTTING_TABLE_KEY]
    at.run(timeout=60)
    assert at.button(key="ct_handoff_start").disabled
    assert not any("ezek kimaradnak" in c.value or "ez kimarad" in c.value for c in at.caption)
