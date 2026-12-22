"""Vágóasztal mentor — M3: kapcsoló (D9), panel, előnézet, bemutató válaszok."""

from __future__ import annotations

import copy as copy_module
import json
import socket

import pytest
from streamlit.testing.v1 import AppTest

from cutting_table_mentor_demo import (
    DEMO_CHOICES,
    DEMO_INVALID,
    MENTOR_MODE_DEMO,
    MENTOR_MODE_ENV,
    MENTOR_MODE_LIVE,
    MENTOR_MODE_OFF,
    demo_answer,
    demo_generate_fn,
    resolve_mentor_mode,
)
from cutting_table_mentor_engine import SESSION_RESULTS_KEY, ask_mentor
from cutting_table_mentor_rules import STATUS_LABELS, default_rule_package
from cutting_table_mentor_ui import preview_html
from sermon_workshop_data import SERMON_WORKSHOP_KEY, get_default_sermon_workshop
from tests.cutting_table_mentor_fixtures import (
    MAIN_IDEA,
    PROBES,
    TARGET_TEXT,
    build_state,
    make_request,
    placeholder_passage,
)
from workspace_data import PROJECT_DATA_KEYS

PACKAGE = default_rule_package()


# --- D9: üzemeltetői kapcsoló ---------------------------------------------------------


@pytest.mark.parametrize(
    ("secrets", "environ", "expected"),
    [
        (None, {}, MENTOR_MODE_OFF),
        ({}, {}, MENTOR_MODE_OFF),
        ({"mentor": {"mode": "demo"}}, {}, MENTOR_MODE_DEMO),
        ({"mentor": {"mode": "DEMO "}}, {}, MENTOR_MODE_DEMO),
        # M4: az élő mód értéke felismert; használni csak hívófüggvénnyel lehet.
        ({"mentor": {"mode": "live"}}, {}, MENTOR_MODE_LIVE),
        ({"mentor": {"mode": "igen"}}, {}, MENTOR_MODE_OFF),
        ({"mentor": "demo"}, {}, MENTOR_MODE_OFF),
        ({"mentor": {"mode": "demo"}}, {MENTOR_MODE_ENV: "off"}, MENTOR_MODE_OFF),
        ({}, {MENTOR_MODE_ENV: "demo"}, MENTOR_MODE_DEMO),
    ],
)
def test_operator_switch_defaults_to_off(secrets, environ, expected):
    assert resolve_mentor_mode(secrets, environ) == expected


def test_broken_secrets_mean_off():
    class Broken(dict):
        def get(self, *_a, **_k):
            raise RuntimeError("nincs titokfájl")

    assert resolve_mentor_mode(Broken(), {}) == MENTOR_MODE_OFF


# --- bemutató válaszadó ------------------------------------------------------------------


@pytest.mark.parametrize("choice", [c for c in DEMO_CHOICES if c != DEMO_INVALID])
@pytest.mark.parametrize("intent", ["observation", "variant"])
def test_demo_answers_pass_the_real_validation(choice, intent):
    state, _cid, refs = build_state()
    request = make_request(state, refs, intent=intent)
    outcome = ask_mentor(PACKAGE, request, demo_generate_fn(request, choice))
    assert outcome.ok, outcome.problems
    assert outcome.answer.status == choice


def test_demo_invalid_choice_shows_technical_message():
    state, _cid, refs = build_state()
    request = make_request(state, refs)
    outcome = ask_mentor(PACKAGE, request, demo_generate_fn(request, DEMO_INVALID))
    assert not outcome.ok and outcome.answer is None and outcome.message


def test_demo_makes_no_network_call(monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("hálózati hívás")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    state, _cid, refs = build_state()
    request = make_request(state, refs)
    for choice in DEMO_CHOICES:
        ask_mentor(PACKAGE, request, demo_generate_fn(request, choice))


def test_demo_answer_uses_request_local_ids():
    state, _cid, refs = build_state()
    answer = demo_answer(make_request(state, refs), "ellenorizendo")
    assert answer["cel"] == "r2" and answer["forrasok"] == ["v1"]


# --- előnézet ------------------------------------------------------------------------------


def test_preview_shows_exactly_what_is_sent():
    state, _cid, refs = build_state(with_probes=True)
    request = make_request(state, refs)
    html = preview_html(request)
    for piece in request.pieces:
        assert piece.text in html
    assert "Helyőrző versszöveg 13." in html and "RÚF 2014" in html
    assert MAIN_IDEA in html
    assert "Nem kerül át" in html
    for name, probe in PROBES.items():
        assert probe.split()[0] not in html, name
    # Belső azonosító és kérésazonosító sem jelenik meg.
    assert "SEGUUID" not in html and ">r2<" not in html


def test_preview_summary_counts_what_is_sent():
    from cutting_table_mentor_ui import _preview_summary

    state, _cid, refs = build_state()
    summary = _preview_summary(make_request(state, refs))
    assert summary.startswith("Ezt kapja meg a mentor")
    assert "3 szövegrész" in summary and "1 vers" in summary and "fő gondolat" in summary
    assert "eredet" not in summary


def test_preview_escapes_user_text():
    state, cid, refs = build_state()
    from cutting_table_data import update_segment

    update_segment(state, cid, refs["target"], text="<script>alert(1)</script> Dávid szól.")
    html = preview_html(make_request(state, refs))
    assert "<script>" not in html and "&lt;script&gt;" in html


# --- a Vágóasztal felülete -----------------------------------------------------------------


def _render() -> None:
    from cutting_table_ui import render_cutting_table_shell

    render_cutting_table_shell()


def _session(**overrides) -> dict:
    state, _cid, refs = build_state(with_probes=True)
    sw = get_default_sermon_workshop()
    sw["sermon_main_idea"] = MAIN_IDEA
    session = {
        **state,
        SERMON_WORKSHOP_KEY: sw,
        "last_igehely": "2Sám 12,1-13",
        "bible_translation": "RÚF 2014",
        "passage_text": placeholder_passage(),
        "passage_text_source": "external_api",
        "passage_text_fetched_reference": "2Sám 12,1-13",
        "ui_mode": "cutting_table",
    }
    session.update(overrides)
    return session


def _app(mode: str | None = "demo", **overrides) -> AppTest:
    at = AppTest.from_function(_render)
    if mode is not None:
        at.secrets["mentor"] = {"mode": mode}
    for key, value in _session(**overrides).items():
        at.session_state[key] = value
    return at.run(timeout=90)


def _button(at: AppTest, key: str):
    return next((b for b in at.button if b.key == key), None)


def _open(at: AppTest) -> AppTest:
    _button(at, "ct_mentor_toggle").click()
    return at.run(timeout=90)


def _html(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown)


def test_switched_off_mentor_leaves_the_cutting_table_unchanged(monkeypatch):
    monkeypatch.delenv(MENTOR_MODE_ENV, raising=False)
    # "live" hívófüggvény nélkül (a shell itt nem kap generate_fn-t) = kikapcsolva.
    for mode in (None, "off", "live"):
        at = _app(mode)
        assert not at.exception
        assert _button(at, "ct_mentor_toggle") is None
        assert "ct_view_row" not in str(at._tree)
        assert "Igehirdetési mentor" not in _html(at)


def test_toggle_is_offered_only_in_the_scenes_view():
    at = _app()
    assert _button(at, "ct_mentor_toggle") is not None
    at.session_state["ct_view"] = "arc"
    at = at.run(timeout=90)
    assert _button(at, "ct_mentor_toggle") is None
    assert "Igehirdetési mentor" not in _html(at)


def test_panel_opens_in_place_with_preview_and_closes():
    at = _open(_app())
    assert not at.exception
    html = _html(at)
    assert "Igehirdetési mentor" in html and "Hű maradtam az igéhez?" in html
    assert "Bemutató" in html
    assert any(s.key.startswith("ct_mentor_target_") for s in at.selectbox)
    assert any(m.key.startswith("ct_mentor_verses_") for m in at.multiselect)
    assert "ct-mentor-preview" in html and "Nem kerül át" in html
    _button(at, "ct_mentor_close").click()
    at = at.run(timeout=90)
    assert "Igehirdetési mentor" not in _html(at)


@pytest.mark.parametrize("choice", ["megtartando", "merlegelendo", "ellenorizendo", "hianyos_forras"])
def test_each_status_is_rendered_from_a_simulated_answer(choice):
    at = _open(_app())
    at.selectbox(key="ct_mentor_demo_choice").set_value(choice)
    at = at.run(timeout=90)
    _button(at, "ct_mentor_ask").click()
    at = at.run(timeout=90)
    assert not at.exception
    html = _html(at)
    assert STATUS_LABELS[choice] in html
    assert SESSION_RESULTS_KEY in at.session_state


def test_technical_failure_is_shown_without_a_status():
    at = _open(_app())
    at.selectbox(key="ct_mentor_demo_choice").set_value(DEMO_INVALID)
    at = at.run(timeout=90)
    _button(at, "ct_mentor_ask").click()
    at = at.run(timeout=90)
    html = _html(at)
    assert "nem volt értelmezhető" in html
    assert not any(label in html for label in STATUS_LABELS.values() if label != "Hiányzó forrás")


def test_asking_does_not_change_project_data():
    at = _open(_app())
    before = {k: copy_module.deepcopy(at.session_state[k]) for k in PROJECT_DATA_KEYS if k in at.session_state}
    _button(at, "ct_mentor_ask").click()
    at = at.run(timeout=90)
    after = {k: copy_module.deepcopy(at.session_state[k]) for k in PROJECT_DATA_KEYS if k in at.session_state}
    assert before == after


def test_missing_bible_text_blocks_locally():
    at = _open(_app(passage_text=""))
    assert _button(at, "ct_mentor_ask").disabled
    assert "Nincs betöltött bibliai szöveg" in _html(at) or "bibliai szöveg" in _html(at)


def test_origin_switch_is_off_by_default_and_visible_in_preview():
    from cutting_table_data import CUTTING_TABLE_KEY, active_working_copy

    state, cid, refs = build_state()
    from cutting_table_data import update_segment

    update_segment(state, cid, refs["target"], origin="inference")
    at = _open(_app(**{CUTTING_TABLE_KEY: state[CUTTING_TABLE_KEY]}))
    first = next(s for s in at.selectbox if s.key.startswith("ct_mentor_target_"))
    first.set_value(refs["target"])
    at = at.run(timeout=90)
    origin = at.checkbox(key=f"ct_mentor_origin_{refs['target']}")
    assert origin.value is False
    assert "Következtetés" not in _preview_text(at)
    origin.check()
    at = at.run(timeout=90)
    assert "Következtetés" in _preview_text(at)
    assert active_working_copy(at.session_state[CUTTING_TABLE_KEY])["id"] == cid


def test_origin_switch_starts_off_for_every_segment():
    from cutting_table_data import CUTTING_TABLE_KEY, update_segment

    state, cid, refs = build_state()
    update_segment(state, cid, refs["target"], origin="inference")
    update_segment(state, cid, refs["next"], origin="biblical")
    at = _open(_app(**{CUTTING_TABLE_KEY: state[CUTTING_TABLE_KEY]}))
    target = next(s for s in at.selectbox if s.key.startswith("ct_mentor_target_"))
    target.set_value(refs["target"])
    at = at.run(timeout=90)
    at.checkbox(key=f"ct_mentor_origin_{refs['target']}").check()
    at = at.run(timeout=90)
    target = next(s for s in at.selectbox if s.key.startswith("ct_mentor_target_"))
    target.set_value(refs["next"])
    at = at.run(timeout=90)
    assert at.checkbox(key=f"ct_mentor_origin_{refs['next']}").value is False


def test_sentence_picker_narrows_the_sent_target():
    from cutting_table_data import CUTTING_TABLE_KEY, update_segment

    state, cid, refs = build_state()
    update_segment(state, cid, refs["previous"], text="Dávid hallgat. Aztán megszólal: vétkeztem.")
    at = _open(_app(**{CUTTING_TABLE_KEY: state[CUTTING_TABLE_KEY]}))
    picker = at.selectbox(key=f"ct_mentor_sentence_{refs['previous']}")
    assert picker.value == -1
    picker.set_value(1)
    at = at.run(timeout=90)
    preview = _preview_text(at)
    assert "Előtte, ugyanebben a részletben" in preview and "Aztán megszólal: vétkeztem." in preview


def _preview_text(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown if "ct-mentor-preview" in str(m.value))


def test_mentor_state_keys_are_cleared_on_project_switch():
    from cutting_table_ui import _UI_KEY_PREFIXES

    for key in ("ct_mentor_open", "ct_mentor_notice", "ct_mentor_results", "ct_mentor_target_x", "ct_mentor_origin_x"):
        assert key.startswith(_UI_KEY_PREFIXES)


def test_answer_text_never_enters_the_project():
    at = _open(_app())
    _button(at, "ct_mentor_ask").click()
    at = at.run(timeout=90)
    project = json.dumps(
        {k: at.session_state[k] for k in PROJECT_DATA_KEYS if k in at.session_state}, ensure_ascii=False, default=str
    )
    assert "Itt az elhangzó szöveg követi az igét" not in project
    assert TARGET_TEXT in project
