"""Vágóasztal mentor — M4: élő MI-kapcsolat technikai feltételei, hálózat nélkül.

Minden teszt hálózati zár mögött fut (``_no_network``): a ``generate_text``
HTTP-hívását helyettesítő ``requests.post`` ál-válaszokat ad, a valódi
socket-kapcsolat pedig hibát dob. Valódi MI-hívás nincs.
"""

from __future__ import annotations

import json
import socket
import tomllib
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests
from streamlit.testing.v1 import AppTest

from cutting_table_mentor_config import (
    DEFAULT_DAILY_LIMIT_SHARED_KEY,
    DEFAULT_MODEL,
    MENTOR_MODE_DEMO,
    MENTOR_MODE_ENV,
    MENTOR_MODE_LIVE,
    MENTOR_MODE_OFF,
    MENTOR_MODEL_ENV,
    MentorConfig,
    daily_limit_for,
    profile_for,
    resolve_mentor_config,
    thinking_config_for,
)
from cutting_table_mentor_engine import (
    OUTCOME_BUSY,
    OUTCOME_ERROR,
    OUTCOME_NO_KEY,
    OUTCOME_OK,
    OUTCOME_PROVIDER,
    OUTCOME_TIMEOUT,
    OUTCOME_TRUNCATED,
    OUTCOME_WAIT,
    TECHNICAL_MESSAGES,
    MentorCallError,
    ask_mentor,
)
from cutting_table_mentor_live import (
    MAX_USAGE_RECORDS,
    STATUS_TO_OUTCOME,
    USAGE_LOG_KEY,
    LiveMentorCaller,
    MentorUsage,
    record_usage,
    usage_from_sink,
)
from cutting_table_mentor_rules import STATUS_LABELS, default_rule_package
from cutting_table_mentor_ui import usage_html
from sermon_workshop_data import SERMON_WORKSHOP_KEY, get_default_sermon_workshop
from tests.cutting_table_mentor_fixtures import (
    MAIN_IDEA,
    TARGET_TEXT,
    build_state,
    make_request,
    placeholder_passage,
    response,
)

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = default_rule_package()
MODULE = PACKAGE.module("mentor")
LIVE = MentorConfig(mode=MENTOR_MODE_LIVE, model="gemini-2.5-flash", timeout_s=45)


_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _is_loopback(address) -> bool:
    host = address[0] if isinstance(address, tuple) and address else address
    return str(host) in _LOOPBACK


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """Külső hálózat tiltva. A helyi visszacsatolás (Windows asyncio
    socketpair, Streamlit AppTest) engedett: az nem hagyja el a gépet."""
    real_connect = socket.socket.connect
    real_create = socket.create_connection

    def guarded_connect(self, address):
        if not _is_loopback(address):
            raise AssertionError(f"hálózati hívás a tesztben: {address!r}")
        return real_connect(self, address)

    def guarded_create(address, *args, **kwargs):
        if not _is_loopback(address):
            raise AssertionError(f"hálózati hívás a tesztben: {address!r}")
        return real_create(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", guarded_create)
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.delenv(MENTOR_MODE_ENV, raising=False)
    monkeypatch.delenv(MENTOR_MODEL_ENV, raising=False)


# ---------------------------------------------------------------------------
# D8–D10: beállítások
# ---------------------------------------------------------------------------


def test_defaults_are_off_with_the_configurable_model_and_limit():
    config = resolve_mentor_config(None, {})
    assert config.mode == MENTOR_MODE_OFF
    assert config.model == DEFAULT_MODEL and config.model_known
    assert config.timeout_s == 45 and config.show_usage is False
    assert config.daily_limit_shared_key == DEFAULT_DAILY_LIMIT_SHARED_KEY == 15
    assert not config.live_ready


def test_production_template_keeps_the_mentor_switched_off():
    """A titoksablonban a [mentor] szakasz csak megjegyzés: élesben kikapcsolva."""
    data = tomllib.loads((ROOT / ".streamlit" / "secrets.toml.example").read_text(encoding="utf-8"))
    assert "mentor" not in data
    assert resolve_mentor_config(data, {}).mode == MENTOR_MODE_OFF
    assert '# mode = "off"' in (ROOT / ".streamlit" / "secrets.toml.example").read_text(encoding="utf-8")


def test_secrets_set_mode_model_timeout_limit_and_usage_line():
    secrets = {
        "mentor": {
            "mode": "live",
            "model": "gemini-3-flash-preview",
            "timeout_s": 30,
            "daily_limit_shared_key": 20,
            "show_usage": True,
        }
    }
    config = resolve_mentor_config(secrets, {})
    assert (config.mode, config.model, config.timeout_s) == (MENTOR_MODE_LIVE, "gemini-3-flash-preview", 30)
    assert config.daily_limit_shared_key == 20 and config.show_usage and config.live_ready
    assert config.problems == ()


def test_environment_wins_for_mode_and_model():
    """Az M5 összehasonlító méréshez a modell környezeti változóval váltható."""
    secrets = {"mentor": {"mode": "live", "model": "gemini-2.5-flash"}}
    env = {MENTOR_MODE_ENV: "demo", MENTOR_MODEL_ENV: "gemini-2.5-flash-lite"}
    config = resolve_mentor_config(secrets, env)
    assert config.mode == MENTOR_MODE_DEMO and config.model == "gemini-2.5-flash-lite"


def test_unknown_model_is_never_live_ready():
    config = resolve_mentor_config({"mentor": {"mode": "live", "model": "valami-modell"}}, {})
    assert config.mode == MENTOR_MODE_LIVE and not config.model_known and not config.live_ready
    assert "unknown_model" in config.problems


@pytest.mark.parametrize(
    ("raw", "expected", "problem"),
    [
        ("nem szám", 45, "bad:timeout_s"),
        (True, 45, "bad:timeout_s"),
        (500, 120, "out_of_range:timeout_s"),
        (2, 10, "out_of_range:timeout_s"),
        ("60", 60, None),
    ],
)
def test_timeout_is_validated_and_bounded(raw, expected, problem):
    config = resolve_mentor_config({"mentor": {"timeout_s": raw}}, {})
    assert config.timeout_s == expected
    assert (problem in config.problems) if problem else config.problems == ()


def test_broken_secrets_mean_off():
    class Broken(dict):
        def get(self, *_a, **_k):
            raise RuntimeError("nincs titokfájl")

    assert resolve_mentor_config(Broken(), {}).mode == MENTOR_MODE_OFF


def test_daily_limit_applies_only_to_the_shared_key_d10():
    config = resolve_mentor_config({"mentor": {"daily_limit_shared_key": 15}}, {})
    assert daily_limit_for(config, using_own_key=False) == 15
    assert daily_limit_for(config, using_own_key=True) is None
    assert daily_limit_for(MentorConfig(daily_limit_shared_key=3), using_own_key=False) == 3


# ---------------------------------------------------------------------------
# Gondolkodási keret a modellnek megfelelően
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("model", "budget", "expected"),
    [
        ("gemini-2.5-flash", 1024, {"thinkingBudget": 1024}),
        ("gemini-2.5-flash", 0, {"thinkingBudget": 0}),
        ("gemini-2.5-flash", 99999, {"thinkingBudget": 24576}),
        ("gemini-2.5-flash-lite", 100, {"thinkingBudget": 512}),
        ("gemini-2.5-flash-lite", 0, {"thinkingBudget": 0}),
        ("gemini-2.5-pro", 0, {"thinkingBudget": 128}),  # a Pro nem kapcsolható ki
        ("gemini-2.5-pro", 1024, {"thinkingBudget": 1024}),
        ("gemini-3-flash-preview", 1024, {"thinkingLevel": "low"}),
        ("gemini-3-flash-preview", 0, {"thinkingLevel": "minimal"}),
        ("gemini-3-flash-preview", 4096, {"thinkingLevel": "high"}),
        ("gemini-3-pro-preview", 0, {"thinkingLevel": "low"}),  # nincs minimal
        ("gemini-3.1-pro-preview", 1024, {"thinkingLevel": "low"}),
        ("models/gemini-2.5-flash", 1024, {"thinkingBudget": 1024}),
    ],
)
def test_thinking_config_matches_the_model_family(model, budget, expected):
    assert thinking_config_for(model, budget) == expected


def test_thinking_budget_and_level_are_never_sent_together():
    for model in ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro", "gemini-3-flash-preview"):
        for budget in (0, 512, 1024, 4096):
            config = thinking_config_for(model, budget)
            assert len(config) == 1 and set(config) <= {"thinkingBudget", "thinkingLevel"}


def test_unknown_model_gets_no_thinking_config():
    assert profile_for("gpt-valami") is None and thinking_config_for("gpt-valami", 1024) is None


def test_every_model_id_of_the_app_has_a_profile():
    """A mentor modellje bármelyik, az alkalmazásban már használt Gemini-modell lehet."""
    import re

    src = (ROOT / "app.py").read_text(encoding="utf-8")
    ids = set(re.findall(r'^(?:LOCKED_MODEL|GEMINI_MODEL_[A-Z0-9_]+) = "(gemini-[^"]+)"', src, re.M))
    assert {"gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-3-flash-preview"} <= ids
    for model in ids:
        assert profile_for(model) is not None, model


def test_module_budget_fits_its_output_cap():
    """A 2.5-ös családnál a gondolkodás a maxOutputTokens keretből fogy."""
    assert 0 < MODULE.thinking_budget < MODULE.max_output_tokens


# ---------------------------------------------------------------------------
# app.generate_text — új, alapértelmezésben hatástalan paraméterek
# ---------------------------------------------------------------------------


class _Resp:
    def __init__(self, status: int = 200, body: dict | None = None, headers: dict | None = None):
        self.status_code = status
        self._body = body if body is not None else {}
        self.headers = headers or {}

    def json(self):
        return self._body

    @property
    def text(self) -> str:
        return json.dumps(self._body)


def ok_body(text: str, *, finish: str = "STOP", usage: dict | None = None) -> dict:
    return {
        "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": finish}],
        "usageMetadata": usage
        if usage is not None
        else {"promptTokenCount": 1500, "candidatesTokenCount": 120, "thoughtsTokenCount": 300, "totalTokenCount": 1920},
        "modelVersion": "gemini-2.5-flash-001",
    }


ERROR_503 = _Resp(503, {"error": {"code": 503, "message": "overloaded", "status": "UNAVAILABLE"}})
ERROR_429 = _Resp(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})


@contextmanager
def patched_app(replies, *, session: dict | None = None, api_key: str = "test-key", cooldown: float = 0.0):
    import app as app_mod

    posts: list[tuple[str, dict]] = []
    queue = list(replies)

    def fake_post(url, **kwargs):
        posts.append((url, kwargs))
        reply = queue.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply

    with patch.object(app_mod, "st") as st_mock, patch.object(
        app_mod.requests, "post", side_effect=fake_post
    ), patch.object(app_mod, "_resolve_api_key", return_value=api_key), patch.object(
        app_mod, "_cooldown_remaining", return_value=cooldown
    ), patch.object(app_mod, "_debug_log_append", MagicMock()), patch.object(
        app_mod, "track_event", MagicMock()
    ), patch.object(app_mod, "_time", MagicMock(wraps=app_mod._time)) as clock:
        # Csak az alkalmazás saját várakozását számoljuk, más szálakét nem.
        clock.sleep = sleep = MagicMock()
        st_mock.session_state = {
            "temperature": 0.3,
            "enable_cache": True,
            "_call_cache": {},
            "_last_api_call_ts": 0,
            "_debug_log": [],
            **(session or {}),
        }
        yield app_mod, posts, sleep


def _payload(posts, index: int = 0) -> dict:
    return posts[index][1]["json"]


def test_build_payload_adds_thinking_config_only_when_given():
    import app as app_mod

    with patch.object(app_mod, "st") as st_mock:
        st_mock.session_state = {"temperature": 0.3}
        plain = app_mod._build_payload("próba", False, "gemini-2.5-flash")
        thought = app_mod._build_payload(
            "próba", False, "gemini-2.5-flash", thinking_config={"thinkingBudget": 1024}
        )
    assert "thinkingConfig" not in plain["generationConfig"]
    assert thought["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 1024}


def test_default_call_is_unchanged_and_still_retries():
    """Meglévő hívók: nincs thinkingConfig, a fül szerinti modell, 5xx-re ismétlés."""
    with patched_app([ERROR_503, _Resp(200, ok_body("kész válasz."))]) as (app_mod, posts, sleep):
        text = app_mod.generate_text("próba", tab_label="Teológia", use_cache=False)
    assert text == "kész válasz."
    assert len(posts) == 2 and sleep.call_count == 1
    assert "/models/gemini-2.5-flash:generateContent" in posts[0][0]
    assert "thinkingConfig" not in _payload(posts)["generationConfig"]


def test_new_parameters_default_to_no_effect():
    import inspect

    import app as app_mod

    params = inspect.signature(app_mod.generate_text).parameters
    expected = {"model_override": None, "thinking_config": None, "allow_retries": True, "usage_sink": None}
    for name, default in expected.items():
        assert params[name].kind is inspect.Parameter.KEYWORD_ONLY
        assert params[name].default == default


@pytest.mark.parametrize(
    ("reply", "status"),
    [
        (ERROR_503, "server_error"),
        (ERROR_429, "rate_limited"),
        (requests.exceptions.Timeout("lassú"), "timeout"),
    ],
)
def test_allow_retries_false_makes_exactly_one_attempt(reply, status):
    sink: dict = {}
    with patched_app([reply]) as (app_mod, posts, sleep):
        text = app_mod.generate_text("próba", tab_label="Teológia", allow_retries=False, usage_sink=sink)
    assert len(posts) == 1 and sleep.call_count == 0
    assert text.startswith("⚠️")
    assert sink["status"] == status and sink["attempts"] == 1


def test_model_override_beats_the_tab_and_the_own_key_choice():
    session = {"using_builtin_key": False, "api_key": "saját", "user_model_choice": "gemini-3.1-pro-preview"}
    with patched_app([_Resp(200, ok_body("ok.")), _Resp(200, ok_body("ok."))], session=session) as (app_mod, posts, _s):
        app_mod.generate_text("próba", tab_label="Teológia", use_cache=False)
        app_mod.generate_text("próba", tab_label="Teológia", use_cache=False, model_override="gemini-3-flash-preview")
    assert "/models/gemini-3.1-pro-preview:" in posts[0][0]  # a saját kulcsos választás érintetlen
    assert "/models/gemini-3-flash-preview:" in posts[1][0]


def test_usage_sink_records_token_counts_without_text():
    sink: dict = {}
    with patched_app([_Resp(200, ok_body("titkos válaszszöveg."))]) as (app_mod, _posts, _s):
        app_mod.generate_text("titkos prompt", tab_label="Teológia", use_cache=False, usage_sink=sink)
    assert sink["status"] == "ok" and sink["finish_reason"] == "STOP" and sink["http_status"] == 200
    assert sink["usage"] == {
        "promptTokenCount": 1500,
        "candidatesTokenCount": 120,
        "thoughtsTokenCount": 300,
        "totalTokenCount": 1920,
    }
    assert sink["model"] == "gemini-2.5-flash" and sink["model_version"] == "gemini-2.5-flash-001"
    assert "titkos" not in json.dumps(sink, ensure_ascii=False)


def test_usage_sink_marks_incomplete_cooldown_and_missing_key():
    sink: dict = {}
    marker = "⚠️ [jelölő]"
    with patched_app([_Resp(200, ok_body('{"a": 1', finish="MAX_TOKENS"))]) as (app_mod, _p, _s):
        out = app_mod.generate_text(
            "próba", tab_label="Teológia", use_cache=False, incomplete_response_message=marker, usage_sink=sink
        )
    assert out == marker and sink["status"] == "incomplete" and sink["finish_reason"] == "MAX_TOKENS"

    sink = {}
    with patched_app([], cooldown=5.0) as (app_mod, posts, _s):
        app_mod.generate_text("próba", tab_label="Teológia", use_cache=False, usage_sink=sink)
    assert sink["status"] == "cooldown" and posts == []

    sink = {}
    with patched_app([], api_key="") as (app_mod, posts, _s):
        app_mod.generate_text("próba", tab_label="Teológia", usage_sink=sink)
    assert sink["status"] == "missing_key" and posts == []


def test_cache_key_material_changes_only_when_thinking_is_given():
    import app as app_mod

    extras: list[str] = []
    real_hash = app_mod._hash_prompt

    def capture(prompt, extra=""):
        extras.append(str(extra))
        return real_hash(prompt, extra=extra)

    replies = [_Resp(200, ok_body("ok.")) for _ in range(2)]
    with patched_app(replies) as (app_mod, _posts, _s), patch.object(app_mod, "_hash_prompt", side_effect=capture):
        app_mod.generate_text("próba", tab_label="Teológia")
        app_mod.generate_text("próba", tab_label="Teológia", thinking_config={"thinkingBudget": 1024})
    material = [e for e in extras if "gemini" in e]
    assert "|th=" not in material[0]
    assert material[1].endswith('|th={"thinkingBudget": 1024}')
    assert material[1].startswith(material[0])


# ---------------------------------------------------------------------------
# Élő illesztő
# ---------------------------------------------------------------------------


def test_caller_forces_model_thinking_no_retry_no_cache_and_timeout():
    seen: dict = {}

    def fake(prompt, **kwargs):
        seen.update(kwargs)
        kwargs["usage_sink"].update(status="ok")
        return "{}"

    caller = LiveMentorCaller(fake, LIVE, log=None)
    caller(
        "p",
        thinking_budget=1024,
        model_override="más",
        allow_retries=True,
        use_cache=True,
        timeout_s=999,
        tab_label="Vágóasztal mentor",
    )
    assert seen["model_override"] == "gemini-2.5-flash"
    assert seen["thinking_config"] == {"thinkingBudget": 1024}
    assert seen["allow_retries"] is False and seen["use_cache"] is False
    assert seen["timeout_s"] == 45 and seen["tab_label"] == "Vágóasztal mentor"
    assert "thinking_budget" not in seen


def test_caller_with_unknown_model_does_not_call():
    fake = MagicMock()
    caller = LiveMentorCaller(fake, MentorConfig(mode=MENTOR_MODE_LIVE, model="valami"), log=None)
    with pytest.raises(MentorCallError) as info:
        caller("p", thinking_budget=1024)
    assert info.value.kind == OUTCOME_PROVIDER and not fake.called


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        ("incomplete", OUTCOME_TRUNCATED),
        ("timeout", OUTCOME_TIMEOUT),
        ("cooldown", OUTCOME_WAIT),
        ("rate_limited", OUTCOME_BUSY),
        ("server_error", OUTCOME_BUSY),
        ("missing_key", OUTCOME_NO_KEY),
        ("auth_error", OUTCOME_PROVIDER),
        ("blocked", OUTCOME_PROVIDER),
        ("valami_új", OUTCOME_PROVIDER),
    ],
)
def test_technical_status_becomes_a_fixed_message(status, kind):
    state, _cid, refs = build_state()
    request = make_request(state, refs)

    def fake(prompt, **kwargs):
        kwargs["usage_sink"].update(status=status)
        return "⚠️ belső hibaszöveg, amit a felület nem mutat"

    caller = LiveMentorCaller(fake, LIVE, log=None)
    outcome = ask_mentor(PACKAGE, request, caller)
    assert outcome.kind == kind and outcome.message == TECHNICAL_MESSAGES[kind]
    assert "belső" not in outcome.message and outcome.calls == 1 and caller.calls == 1
    assert caller.last_usage.status == status
    assert set(STATUS_TO_OUTCOME.values()) <= set(TECHNICAL_MESSAGES)


def test_exception_in_the_call_is_measured_and_becomes_an_error():
    state, _cid, refs = build_state()

    def fake(prompt, **kwargs):
        kwargs["usage_sink"].update(attempts=1)
        raise RuntimeError("váratlan")

    caller = LiveMentorCaller(fake, LIVE, log=None)
    outcome = ask_mentor(PACKAGE, make_request(state, refs), caller)
    assert outcome.kind == OUTCOME_ERROR and caller.last_usage is not None


def test_usage_log_line_contains_numbers_only():
    lines: list[str] = []
    state, _cid, refs = build_state()
    request = make_request(state, refs)

    def fake(prompt, **kwargs):
        assert TARGET_TEXT in prompt
        kwargs["usage_sink"].update(
            status="ok",
            model="gemini-2.5-flash",
            attempts=1,
            latency_ms=2300,
            finish_reason="STOP",
            usage={"promptTokenCount": 1500, "candidatesTokenCount": 120, "thoughtsTokenCount": 300, "totalTokenCount": 1920},
        )
        return json.dumps(response(), ensure_ascii=False)

    caller = LiveMentorCaller(fake, LIVE, log=lines.append)
    assert ask_mentor(PACKAGE, request, caller).ok
    assert len(lines) == 1 and lines[0].startswith("[MENTOR USAGE]")
    assert "in=1500 out=120 thoughts=300 total=1920" in lines[0]
    for word in TARGET_TEXT.split() + MAIN_IDEA.split():
        if len(word) > 4:
            assert word not in lines[0]
    usage = caller.last_usage
    assert usage.billed_output_tokens == 420 and usage.thinking == "keret: 1024 token"


def test_usage_records_are_capped_and_cleared_with_the_project():
    from cutting_table_ui import _UI_KEY_PREFIXES

    state: dict = {}
    for i in range(MAX_USAGE_RECORDS + 5):
        record_usage(state, usage_from_sink({"status": "ok", "attempts": 1}, model=f"m{i}", thinking="-"))
    assert len(state[USAGE_LOG_KEY]) == MAX_USAGE_RECORDS
    assert state[USAGE_LOG_KEY][-1]["model"] == f"m{MAX_USAGE_RECORDS + 4}"
    assert USAGE_LOG_KEY.startswith(tuple(_UI_KEY_PREFIXES))


def test_usage_html_is_escaped_and_formatted():
    record = MentorUsage(
        model="gemini-2.5-flash", status="ok", thinking="keret: 1024 token",
        prompt_tokens=12345, output_tokens=120, thoughts_tokens=300, total_tokens=12765, latency_ms=2300,
    ).as_dict()
    html = usage_html(record)
    assert "gemini-2.5-flash" in html and "be 12 345" in html and "2,3 mp" in html
    assert "<script>" not in usage_html({**record, "model": "<script>"})


# ---------------------------------------------------------------------------
# Végponttól végpontig: motor → illesztő → valódi generate_text → ál-HTTP
# ---------------------------------------------------------------------------


def _mentor_reply() -> _Resp:
    return _Resp(200, ok_body(json.dumps(response(), ensure_ascii=False)))


def test_full_path_sends_one_request_with_the_model_and_thinking_config():
    state, _cid, refs = build_state()
    request = make_request(state, refs)
    with patched_app([_mentor_reply()]) as (app_mod, posts, sleep):
        caller = LiveMentorCaller(app_mod.generate_text, LIVE, log=None)
        outcome = ask_mentor(PACKAGE, request, caller)
    assert outcome.kind == OUTCOME_OK, outcome.problems
    assert len(posts) == 1 and sleep.call_count == 0
    url, kwargs = posts[0]
    assert "/models/gemini-2.5-flash:generateContent" in url
    assert kwargs["timeout"] == 45
    cfg = kwargs["json"]["generationConfig"]
    assert cfg["thinkingConfig"] == {"thinkingBudget": MODULE.thinking_budget}
    assert cfg["maxOutputTokens"] == MODULE.max_output_tokens
    assert cfg["temperature"] == MODULE.temperature
    assert cfg["responseMimeType"] == "application/json" and "responseSchema" in cfg
    assert caller.last_usage.prompt_tokens == 1500 and caller.last_usage.thoughts_tokens == 300


def test_full_path_with_a_level_model_sends_thinking_level():
    state, _cid, refs = build_state()
    config = MentorConfig(mode=MENTOR_MODE_LIVE, model="gemini-3-flash-preview")
    with patched_app([_mentor_reply()]) as (app_mod, posts, _s):
        outcome = ask_mentor(PACKAGE, make_request(state, refs), LiveMentorCaller(app_mod.generate_text, config, log=None))
    assert outcome.ok
    assert "/models/gemini-3-flash-preview:" in posts[0][0]
    assert _payload(posts)["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}


@pytest.mark.parametrize(
    ("reply", "kind"),
    [
        (ERROR_503, OUTCOME_BUSY),
        (ERROR_429, OUTCOME_BUSY),
        (requests.exceptions.Timeout("lassú"), OUTCOME_TIMEOUT),
        (_Resp(200, ok_body('{"allapot": "megtar', finish="MAX_TOKENS")), OUTCOME_TRUNCATED),
    ],
)
def test_full_path_failures_are_not_retried(reply, kind):
    state, _cid, refs = build_state()
    with patched_app([reply]) as (app_mod, posts, sleep):
        outcome = ask_mentor(PACKAGE, make_request(state, refs), LiveMentorCaller(app_mod.generate_text, LIVE, log=None))
    assert outcome.kind == kind and outcome.answer is None
    assert len(posts) == 1 and sleep.call_count == 0


def test_invalid_answer_is_not_served_from_cache_on_retry():
    """Érvénytelen válasz után az újrakérdezés valódi új kérés (nincs cache)."""
    state, _cid, refs = build_state()
    request = make_request(state, refs)
    bad = _Resp(200, ok_body(json.dumps(response(cel="r9"), ensure_ascii=False)))
    with patched_app([bad, _mentor_reply()]) as (app_mod, posts, _s):
        first = ask_mentor(PACKAGE, request, LiveMentorCaller(app_mod.generate_text, LIVE, log=None))
        second = ask_mentor(PACKAGE, request, LiveMentorCaller(app_mod.generate_text, LIVE, log=None))
    assert not first.ok and second.ok and len(posts) == 2


def test_other_ai_features_keep_their_retry_and_cache():
    """A meglévő hívások (paraméterek nélkül) továbbra is cache-elnek."""
    with patched_app([_Resp(200, ok_body("első."))]) as (app_mod, posts, _s):
        a = app_mod.generate_text("ugyanaz", tab_label="Teológia")
        b = app_mod.generate_text("ugyanaz", tab_label="Teológia")
    assert a == b == "első." and len(posts) == 1


# ---------------------------------------------------------------------------
# Felület élő módban (ál-generate_text, hálózat nélkül)
# ---------------------------------------------------------------------------


def _render_live() -> None:
    import json as _json
    import re as _re

    import streamlit as st

    from cutting_table_ui import render_cutting_table_shell

    def fake_generate_text(prompt, enable_google_search=False, *, usage_sink=None, **kwargs):
        calls = st.session_state.setdefault("_test_live_calls", [])
        calls.append(
            {
                "model_override": kwargs.get("model_override"),
                "thinking_config": kwargs.get("thinking_config"),
                "allow_retries": kwargs.get("allow_retries"),
                "use_cache": kwargs.get("use_cache"),
                "timeout_s": kwargs.get("timeout_s"),
            }
        )
        status = st.session_state.get("_test_live_status", "ok")
        if usage_sink is not None:
            usage_sink.update(
                status=status,
                model=kwargs.get("model_override"),
                attempts=1,
                latency_ms=2300,
                http_status=200,
                finish_reason="STOP",
                usage={"promptTokenCount": 1500, "candidatesTokenCount": 120, "thoughtsTokenCount": 300, "totalTokenCount": 1920},
            )
        if status != "ok":
            return "⚠️ hiba"
        target = _re.search(r"^(r\d+) \(", prompt, _re.M).group(1)
        verse = _re.search(r"\b(v\d+) = ", prompt).group(1)
        return _json.dumps(
            {
                "allapot": "megtartando",
                "cel": target,
                "forrasok": [verse],
                "megfigyeles": "A részlet a vers állítását mondja el, és nem tesz hozzá újat.",
                "kerdes": None,
                "proba": None,
                "valtozat": None,
            },
            ensure_ascii=False,
        )

    render_cutting_table_shell(mentor_generate_fn=fake_generate_text)


@pytest.fixture(autouse=True)
def _signed_in_user(monkeypatch):
    """Van bejelentkezett felhasználó; a napi keretet külön tesztek nézik."""
    import cutting_table_mentor_access as access

    monkeypatch.setattr(access, "is_signed_in", lambda: True)
    monkeypatch.setattr(access, "reserve_daily_call", lambda limit: None)


def _live_app(mentor: dict | None, **overrides) -> AppTest:
    state, _cid, _refs = build_state(with_probes=True)
    sw = get_default_sermon_workshop()
    sw["sermon_main_idea"] = MAIN_IDEA
    at = AppTest.from_function(_render_live)
    if mentor is not None:
        at.secrets["mentor"] = mentor
    session = {
        **state,
        SERMON_WORKSHOP_KEY: sw,
        "last_igehely": "2Sám 12,1-13",
        "bible_translation": "RÚF 2014",
        "passage_text": placeholder_passage(),
        "passage_text_source": "external_api",
        "passage_text_fetched_reference": "2Sám 12,1-13",
        "ui_mode": "cutting_table",
        **overrides,
    }
    for key, value in session.items():
        at.session_state[key] = value
    return at.run(timeout=90)


def _button(at: AppTest, key: str):
    return next((b for b in at.button if b.key == key), None)


def _html(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown)


def _calls(at: AppTest) -> list:
    return list(at.session_state["_test_live_calls"]) if "_test_live_calls" in at.session_state else []


def test_live_switch_off_by_default_even_with_the_call_function():
    for mentor in (None, {"mode": "off"}, {"mode": "live", "model": "ismeretlen-modell"}):
        at = _live_app(mentor)
        assert not at.exception
        assert _button(at, "ct_mentor_toggle") is None and "ct_view_row" not in str(at._tree)
        assert _calls(at) == []


def test_live_panel_calls_once_per_click_with_the_configured_model():
    at = _live_app({"mode": "live", "model": "gemini-2.5-flash", "show_usage": True})
    _button(at, "ct_mentor_toggle").click()
    at = at.run(timeout=90)
    html = _html(at)
    assert "Homiletikai mentor" in html and "Bemutató" not in html
    assert _calls(at) == []  # a panel megnyitása nem hív

    _button(at, "ct_mentor_ask").click()
    at = at.run(timeout=90)
    assert not at.exception
    calls = _calls(at)
    assert calls == [
        {
            "model_override": "gemini-2.5-flash",
            "thinking_config": {"thinkingBudget": MODULE.thinking_budget},
            "allow_retries": False,
            "use_cache": False,
            "timeout_s": 45,
        }
    ]
    html = _html(at)
    assert STATUS_LABELS["megtartando"] in html
    assert "Mérés · gemini-2.5-flash" in html and "gondolkodás 300" in html
    assert at.session_state[USAGE_LOG_KEY][-1]["total_tokens"] == 1920

    at = at.run(timeout=90)  # újrafuttatás kattintás nélkül: nincs új hívás
    assert len(_calls(at)) == 1


def test_live_mentor_is_absent_for_guests(monkeypatch):
    import cutting_table_mentor_access as access

    monkeypatch.setattr(access, "is_signed_in", lambda: False)
    at = _live_app({"mode": "live"}, ct_mentor_open=True)
    assert not at.exception
    assert _button(at, "ct_mentor_toggle") is None and _button(at, "ct_mentor_ask") is None
    assert "ct_view_row" not in str(at._tree) and _calls(at) == []


def test_live_daily_limit_blocks_the_call_with_a_clear_message(monkeypatch):
    import cutting_table_mentor_access as access

    seen = []
    monkeypatch.setattr(access, "reserve_daily_call", lambda limit: seen.append(limit) or "daily_limit")
    at = _live_app({"mode": "live", "daily_limit_shared_key": 7})
    _button(at, "ct_mentor_toggle").click()
    at = at.run(timeout=90)
    assert seen == []  # a megnyitás nem fogyaszt
    _button(at, "ct_mentor_ask").click()
    at = at.run(timeout=90)
    assert seen == [7] and _calls(at) == [] and TECHNICAL_MESSAGES["daily_limit"] in _html(at)


def test_live_panel_names_the_recipient_before_asking():
    for own, extra in (({}, False), ({"using_builtin_key": False, "api_key": "k"}, True)):
        at = _live_app({"mode": "live"}, ct_mentor_open=True, **own)
        html = _html(at)
        assert "megy át a Google Gemini szolgáltatásnak" in html and _calls(at) == []
        assert ("Saját kulcsnál" in html) is extra


def test_live_usage_line_is_hidden_unless_the_operator_asks():
    at = _live_app({"mode": "live"})
    _button(at, "ct_mentor_toggle").click()
    at = at.run(timeout=90)
    _button(at, "ct_mentor_ask").click()
    at = at.run(timeout=90)
    assert "Mérés ·" not in _html(at) and len(_calls(at)) == 1


def test_live_technical_failure_shows_the_fixed_message_only():
    at = _live_app({"mode": "live"}, _test_live_status="timeout")
    _button(at, "ct_mentor_toggle").click()
    at = at.run(timeout=90)
    _button(at, "ct_mentor_ask").click()
    at = at.run(timeout=90)
    html = _html(at)
    assert TECHNICAL_MESSAGES[OUTCOME_TIMEOUT] in html and "⚠️ hiba" not in html
    assert len(_calls(at)) == 1


def test_live_blocked_request_makes_no_call():
    # Szöveg nélküli kártyáknál nincs mit megnézni: a gomb meg sem jelenik.
    table = build_state()[0]["cutting_table"]
    for copy in table["copies"]:
        for segment in copy["segments"]:
            segment["text"] = ""
    at = _live_app({"mode": "live"}, ct_view="arc", cutting_table=table)
    _button(at, "ct_mentor_toggle").click()
    at = at.run(timeout=90)
    assert _button(at, "ct_mentor_ask") is None and _calls(at) == []


# ---------------------------------------------------------------------------
# M5 előkészítés: gemini-3.5-flash-lite és gemini-3.6-flash
# ---------------------------------------------------------------------------

M5_MODELS = ("gemini-3.5-flash-lite", "gemini-3.6-flash")


@pytest.mark.parametrize("model", M5_MODELS)
def test_m5_models_get_low_thinking_level_and_no_temperature(model):
    from cutting_table_mentor_config import sends_temperature

    assert thinking_config_for(model, MODULE.thinking_budget) == {"thinkingLevel": "low"}
    assert thinking_config_for(model, 0) == {"thinkingLevel": "minimal"}
    assert not sends_temperature(model)
    assert sends_temperature("gemini-2.5-flash") and sends_temperature("gemini-3-flash-preview")


def test_omit_temperature_defaults_off_and_drops_only_temperature():
    import inspect

    import app as app_mod

    for fn in (app_mod.generate_text, app_mod._build_payload):
        param = inspect.signature(fn).parameters["omit_temperature"]
        assert param.default is False
    with patch.object(app_mod, "st") as st_mock:
        st_mock.session_state = {"temperature": 0.3}
        plain = app_mod._build_payload("próba", False, "gemini-2.5-flash", max_output_tokens=100)
        omitted = app_mod._build_payload(
            "próba", False, "gemini-3.6-flash", max_output_tokens=100, omit_temperature=True
        )
    assert plain["generationConfig"] == {"temperature": 0.3, "maxOutputTokens": 100}
    assert omitted["generationConfig"] == {"maxOutputTokens": 100}


@pytest.mark.parametrize("model", M5_MODELS)
def test_full_path_for_m5_models_sends_identical_bodies(model):
    """A két modell ugyanazt a kérést kapja; csak az URL modellneve tér el."""
    state, _cid, refs = build_state()
    request = make_request(state, refs)
    bodies = {}
    for name in (model, "gemini-3.6-flash" if model != "gemini-3.6-flash" else "gemini-3.5-flash-lite"):
        config = MentorConfig(mode=MENTOR_MODE_LIVE, model=name)
        with patched_app([_mentor_reply()]) as (app_mod, posts, _s):
            outcome = ask_mentor(PACKAGE, request, LiveMentorCaller(app_mod.generate_text, config, log=None))
        assert outcome.ok
        assert f"/models/{name}:generateContent" in posts[0][0]
        bodies[name] = posts[0][1]["json"]
    first, second = bodies.values()
    assert first == second
    cfg = first["generationConfig"]
    assert "temperature" not in cfg
    assert cfg["thinkingConfig"] == {"thinkingLevel": "low"}
    assert cfg["maxOutputTokens"] == MODULE.max_output_tokens
