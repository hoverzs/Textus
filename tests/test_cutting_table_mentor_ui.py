"""Vágóasztal mentor — M3: kapcsoló (D9), panel, előnézet, bemutató válaszok."""

from __future__ import annotations

import copy as copy_module
import html as html_module
import json
import re
import socket

import pytest
from streamlit.testing.v1 import AppTest

from cutting_table_mentor_demo import (
    DEMO_CHOICES,
    DEMO_DEFAULT,
    DEMO_INVALID,
    MENTOR_MODE_DEMO,
    MENTOR_MODE_ENV,
    MENTOR_MODE_LIVE,
    MENTOR_MODE_OFF,
    demo_answer,
    demo_generate_fn,
    resolve_mentor_mode,
)
from cutting_table_mentor_engine import SESSION_RESULTS_KEY, ask_mentor, build_prompt
from cutting_table_mentor_rules import STATUS_LABELS, default_rule_package
from cutting_table_mentor_ui import DEMO_KEY, preview_html
from sermon_workshop_data import SERMON_WORKSHOP_KEY, get_default_sermon_workshop
from tests.cutting_table_mentor_fixtures import (
    MAIN_IDEA,
    PROBES,
    TARGET_TEXT,
    build_sermon,
    build_state,
    make_request,
    placeholder_passage,
    ruf_bible,
)
from workspace_data import PROJECT_DATA_KEYS

PACKAGE = default_rule_package()
VIEWS = ("scenes", "arc", "grid", "rehearsal")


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


@pytest.mark.parametrize("view", VIEWS)
def test_default_demo_answer_is_a_view_remark_without_a_verse(view):
    state, _cid, refs = build_sermon()
    request = make_request(state, refs, view=view, **({"motif_id": refs["motif"]} if view == "grid" else {}))
    answer = demo_answer(request, DEMO_DEFAULT)
    assert answer["cel"] in request.piece_ids and answer["forrasok"] == []
    assert ask_mentor(PACKAGE, request, demo_generate_fn(request, DEMO_DEFAULT)).ok


# --- előnézet ------------------------------------------------------------------------------


def _sent_data_lines(request) -> list[str]:
    """A promptban ténylegesen kimenő adatsorok, a kérésen belüli jelek nélkül."""
    module, question = PACKAGE.for_view(request.view)
    prompt = build_prompt(question, request, module)
    lines: list[str] = []
    for block in re.findall(r"--- ADAT KEZDETE ---\n(.*?)\n--- ADAT VÉGE ---", prompt, re.S):
        for line in block.split("\n"):
            line = re.sub(r"^r\d+ \((.*?)\): ", r"\1", line)
            lines.append(re.sub(r"^v\d+ = (.*?): ", r"\1", line))
    return lines


def _preview_data_lines(request) -> list[str]:
    html = preview_html(request).split('<div class="ct-mentor-never">')[0]
    html = re.sub(r'<div class="ct-mentor-h">.*?</div>', "", html)
    return [html_module.unescape(re.sub(r"<[^>]+>", "", row)) for row in html.split("</div>") if re.sub(r"<[^>]+>", "", row)]


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("with_bible", [True, False])
def test_preview_is_exactly_the_sent_data(view, with_bible):
    state, _cid, refs = build_sermon()
    opts = {"motif_id": refs["motif"]} if view == "grid" else {}
    if view == "rehearsal":
        opts = {"hidden_ids": frozenset({refs["image2"]})}
    bible = None if with_bible else ruf_bible(passage_text="")
    request = make_request(state, refs, view=view, bible=bible, **opts)
    sent = _sent_data_lines(request)
    assert len(sent) == len(request.pieces) + len(request.author_lines) + len(request.verses) + bool(request.verses)
    assert _preview_data_lines(request) == sent


def test_preview_lists_what_is_never_sent_and_hides_probes():
    state, _cid, refs = build_state(with_probes=True)
    html = preview_html(make_request(state, refs))
    assert "Nem kerül át" in html
    for name, probe in PROBES.items():
        assert probe.split()[0] not in html, name
    assert "SEGUUID" not in html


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
    state, _cid, _refs = build_state(with_probes=True)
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


@pytest.fixture(autouse=True)
def _local_developer(monkeypatch):
    """A bemutató a fejlesztő saját gépén fut (szigorú loopback)."""
    import cutting_table_mentor_access

    monkeypatch.setattr(cutting_table_mentor_access, "is_local_developer", lambda: True)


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
        assert "Homiletikai mentor" not in _html(at)


def test_demo_is_hidden_from_visitors_of_a_public_host(monkeypatch):
    import cutting_table_mentor_access

    monkeypatch.setattr(cutting_table_mentor_access, "is_local_developer", lambda: False)
    at = _app("demo", **{"ct_mentor_open": True})
    assert not at.exception and _button(at, "ct_mentor_toggle") is None and _button(at, "ct_mentor_ask") is None


@pytest.mark.parametrize("view", VIEWS)
def test_same_single_button_and_panel_in_every_view(view):
    state, _cid, _refs = build_sermon()
    at = _app(**state)
    at.session_state["ct_view"] = view
    at = at.run(timeout=90)
    at = _open(at)
    assert not at.exception
    html = _html(at)
    assert html.count('class="ct-mentor-title"') == 1 and "Homiletikai mentor" in html
    assert "ct-mentor-preview" in html and "Bibliai szöveg: 2Sám 12,1–13 (RÚF 2014)." in html
    # Nincs választó, kapcsoló vagy egyéb beállítás: két gomb és az előnézet.
    controls = [
        str(w.key)
        for kind in ("selectbox", "multiselect", "checkbox", "toggle", "radio", "text_input", "text_area", "button")
        for w in at.get(kind)
        if str(w.key or "").startswith("ct_mentor")
    ]
    assert sorted(controls) == ["ct_mentor_ask", "ct_mentor_close", "ct_mentor_toggle_open"]
    _button(at, "ct_mentor_ask").click()
    at = at.run(timeout=90)
    assert not at.exception
    assert _html(at).count('class="ct-mentor-answer') == 1
    # A válasz a saját nézetéhez tartozik.
    other = "arc" if view != "arc" else "scenes"
    at.session_state["ct_view"] = other
    at = at.run(timeout=90)
    assert 'class="ct-mentor-title"' in _html(at) and 'class="ct-mentor-answer' not in _html(at)


@pytest.mark.parametrize(
    ("view", "expected"),
    [
        ("scenes", "Most az 1. vázlatpont szövegét nézi."),
        ("arc", "Most a teljes beszéd ívét nézi."),
        ("grid", "Most a „kapu” motívum útját nézi."),
        ("rehearsal", "Most a próba látható szövegét nézi."),
    ],
)
def test_panel_says_what_it_reads(view, expected):
    state, _cid, _refs = build_sermon()
    at = _app(**state)
    at.session_state["ct_view"] = view
    at = _open(at.run(timeout=90))
    assert expected in _html(at)


def test_hidden_image_disappears_from_the_rehearsal_preview():
    state, _cid, refs = build_sermon()
    at = _app(**state)
    at.session_state["ct_view"] = "rehearsal"
    at = _open(at.run(timeout=90))
    assert "belülről nyílik" in _preview_text(at)
    at.checkbox(key=f"ct_hide_{refs['image2']}").check()
    at = at.run(timeout=90)
    assert "belülről nyílik" not in _preview_text(at) and "kopogni" in _preview_text(at)


def test_rehearsal_scene_choice_is_followed():
    state, _cid, refs = build_sermon()
    at = _app(**state)
    at.session_state["ct_view"] = "rehearsal"
    at = _open(at.run(timeout=90))
    at.radio(key="ct_rehearsal_scope").set_value("scene")
    at = at.run(timeout=90)
    assert "2. vázlatpont" not in _preview_text(at)
    at.selectbox(key="ct_rehearsal_scene").set_value(refs["scene2"])
    at = at.run(timeout=90)
    assert "1. vázlatpont" not in _preview_text(at) and "belülről nyílik" in _preview_text(at)
    assert "a 2. vázlatpont 1. jelenetét nézi" in _html(at)


def test_grid_without_focus_asks_for_a_motif():
    from cutting_table_data import add_motif

    state, cid, refs = build_sermon()
    add_motif(state, cid, name="kulcs")
    at = _app(**state)
    at.session_state["ct_view"] = "grid"
    at = _open(at.run(timeout=90))
    assert "Emelj ki egy motívumot" in _html(at) and _button(at, "ct_mentor_ask") is None
    at.session_state["_ct_grid_motif"] = refs["motif"]
    at = at.run(timeout=90)
    assert "„kapu” motívum útját" in _html(at)


def test_panel_closes():
    at = _open(_app())
    _button(at, "ct_mentor_close").click()
    assert "Homiletikai mentor" not in _html(at.run(timeout=90))


@pytest.mark.parametrize("choice", ["megtartando", "merlegelendo", "ellenorizendo", "hianyos_forras"])
def test_each_status_is_rendered_from_a_simulated_answer(choice):
    at = _open(_app(**{DEMO_KEY: choice}))
    _button(at, "ct_mentor_ask").click()
    at = at.run(timeout=90)
    assert not at.exception
    html = _html(at)
    assert STATUS_LABELS[choice] in html
    assert ('ct-mentor-meta">Forrás:' in html) == (choice in ("megtartando", "ellenorizendo"))
    assert SESSION_RESULTS_KEY in at.session_state


def test_technical_failure_is_shown_without_a_status():
    at = _open(_app(**{DEMO_KEY: DEMO_INVALID}))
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


def test_missing_bible_text_is_named_but_does_not_block():
    at = _open(_app(passage_text=""))
    assert _button(at, "ct_mentor_ask") is not None
    assert "Nincs betöltött bibliai szöveg. A szöveghűséget most nem tudja megnézni." in _html(at)


def _preview_text(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown if "ct-mentor-preview" in str(m.value))


def test_mentor_state_keys_are_cleared_on_project_switch():
    from cutting_table_ui import _UI_KEY_PREFIXES

    for key in ("ct_mentor_open", "ct_mentor_notice", "ct_mentor_results"):
        assert key.startswith(_UI_KEY_PREFIXES)


def test_answer_text_never_enters_the_project():
    at = _open(_app())
    _button(at, "ct_mentor_ask").click()
    at = at.run(timeout=90)
    project = json.dumps(
        {k: at.session_state[k] for k in PROJECT_DATA_KEYS if k in at.session_state}, ensure_ascii=False, default=str
    )
    assert "A Jelenetekben azt figyelem" in _html(at) and "A Jelenetekben azt figyelem" not in project
    assert TARGET_TEXT in project
