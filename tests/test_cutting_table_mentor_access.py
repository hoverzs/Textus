"""Mentor M6: bejelentkezett felhasználók, napi keret, zárt hibázás."""

from __future__ import annotations

import copy
import json

import pytest

import cutting_table_mentor_access as access
import illustration_review_ui
import user_preferences_storage as storage
from cutting_table_mentor_config import MentorConfig
from cutting_table_mentor_engine import OUTCOME_LIMIT, OUTCOME_QUOTA, MentorCallError
from cutting_table_mentor_live import LiveMentorCaller

DAY = "2026-12-23"


class Store:
    """A ``user_preferences`` RPC-k memóriabeli mása, revíziós zárolással."""

    def __init__(self, prefs: dict | None = None, revision: int = 0) -> None:
        self.prefs, self.revision, self.conflicts = prefs or {}, revision, 0

    def fetch(self, _sub):
        return copy.deepcopy(self.prefs), self.revision

    def save(self, _sub, prefs, expected):
        if self.conflicts:
            self.conflicts -= 1
            self.revision += 1  # közben egy másik lap mentett
        if expected != self.revision:
            return False, copy.deepcopy(self.prefs), self.revision
        self.prefs, self.revision = copy.deepcopy(prefs), self.revision + 1
        return True, copy.deepcopy(prefs), self.revision


@pytest.fixture
def store(monkeypatch):
    fake = Store()
    monkeypatch.setattr(storage, "_authenticated_sub", lambda: "sub-1")
    monkeypatch.setattr(storage, "fetch_user_preferences", fake.fetch)
    monkeypatch.setattr(storage, "save_user_preferences", fake.save)
    return fake


def _login(monkeypatch, user):
    import streamlit as st

    monkeypatch.setattr(st, "user", user)


@pytest.mark.parametrize(
    ("user", "allowed"),
    [
        ({"is_logged_in": True, "sub": "sub-1", "email": "a@example.com"}, True),
        ({"is_logged_in": True, "sub": "sub-2"}, True),
        ({"is_logged_in": False, "sub": "sub-1"}, False),
        ({"is_logged_in": True, "sub": " "}, False),  # azonosító nélkül nincs kihez kötni a keretet
        ({"is_logged_in": True, "email": "a@example.com"}, False),
        ({}, False),
        (None, False),
    ],
)
def test_live_mentor_is_for_every_signed_in_user_only(monkeypatch, user, allowed):
    _login(monkeypatch, user)
    # A helyi gép kivétele az élő módra nem vonatkozik.
    monkeypatch.setattr(illustration_review_ui, "is_local_loopback_request", lambda: True)
    assert access.may_use("live") is allowed and not access.may_use("off")


def test_demo_is_only_for_the_local_machine(monkeypatch):
    _login(monkeypatch, {"is_logged_in": True, "sub": "sub-1"})
    monkeypatch.setattr(illustration_review_ui, "is_local_loopback_request", lambda: False)
    assert not access.may_use("demo")
    monkeypatch.setattr(illustration_review_ui, "is_local_loopback_request", lambda: True)
    assert access.may_use("demo") and not access.may_use("off")


def test_each_user_has_a_separate_daily_limit(monkeypatch):
    rows: dict[str, dict] = {}

    def save(sub, prefs, revision):
        rows[sub] = copy.deepcopy(prefs)
        return True, prefs, revision + 1

    monkeypatch.setattr(storage, "fetch_user_preferences", lambda sub: (copy.deepcopy(rows.get(sub, {})), 0))
    monkeypatch.setattr(storage, "save_user_preferences", save)
    config = MentorConfig(mode="live")
    _login(monkeypatch, {"is_logged_in": True, "sub": "sub-1"})
    assert [access.reserve_for(config, {}) for _ in range(16)] == [None] * 15 + [OUTCOME_LIMIT]
    _login(monkeypatch, {"is_logged_in": True, "sub": "sub-2"})
    assert access.reserve_for(config, {}) is None
    assert {sub: row["mentor_usage"]["calls"] for sub, row in rows.items()} == {"sub-1": 15, "sub-2": 1}


def test_daily_limit_stops_and_restarts_next_day(store):
    assert [access.reserve_daily_call(2, today=DAY) for _ in range(3)] == [None, None, OUTCOME_LIMIT]
    assert store.prefs == {"mentor_usage": {"day": DAY, "calls": 2}}
    assert access.reserve_daily_call(2, today="2026-12-24") is None
    assert access.reserve_daily_call(0, today="2026-12-25") == OUTCOME_LIMIT


def test_reservation_survives_a_conflict_and_keeps_other_preferences(store):
    store.prefs, store.revision = {"outline": {"templates": [], "default_model": "x"}}, 4
    store.conflicts = 1
    assert access.reserve_daily_call(5, today=DAY) is None
    assert store.prefs["outline"] == {"templates": [], "default_model": "x"}
    assert store.prefs["mentor_usage"]["calls"] == 1
    store.conflicts = 99
    assert access.reserve_daily_call(5, today=DAY) == OUTCOME_QUOTA


def test_saving_own_models_after_a_mentor_call_keeps_both(store):
    state: dict = {}
    assert storage.load_user_preferences_into_session(state, "sub-1")
    assert access.reserve_daily_call(5, today=DAY) is None  # a munkamenet revíziója elavul
    ok, _ = storage.update_user_preferences(state, lambda scratch: None)
    assert ok and store.prefs["mentor_usage"]["calls"] == 1 and "outline" in store.prefs


def test_unavailable_counter_means_no_call(monkeypatch, store):
    def broken(_sub):
        raise storage.UserPreferencesError("nincs")

    monkeypatch.setattr(storage, "fetch_user_preferences", broken)
    assert access.reserve_daily_call(5, today=DAY) == OUTCOME_QUOTA
    monkeypatch.setattr(storage, "fetch_user_preferences", lambda _s: ({"mentor_usage": {"day": DAY, "calls": "?"}}, 1))
    assert access.reserve_daily_call(5, today=DAY) == OUTCOME_QUOTA
    monkeypatch.setattr(storage, "_authenticated_sub", lambda: None)
    assert access.reserve_daily_call(5, today=DAY) == OUTCOME_QUOTA


def test_own_key_has_no_limit_and_shared_key_does(store):
    config = MentorConfig(mode="live", daily_limit_shared_key=0)
    assert access.reserve_for(config, {"using_builtin_key": False, "api_key": "k"}) is None
    assert access.reserve_for(config, {"using_builtin_key": False, "api_key": " "}) == OUTCOME_LIMIT
    assert access.reserve_for(config, {}) == OUTCOME_LIMIT and store.prefs == {}


def test_denied_reservation_never_reaches_the_model():
    calls = []
    caller = LiveMentorCaller(
        lambda *a, **k: calls.append(1), MentorConfig(mode="live"), reserve=lambda: OUTCOME_LIMIT, log=None
    )
    with pytest.raises(MentorCallError) as err:
        caller("kérés")
    assert err.value.kind == OUTCOME_LIMIT and calls == [] and caller.calls == 0 and caller.last_usage is None


def test_signed_in_user_gets_fifteen_shared_key_calls_and_sends_no_private_data(monkeypatch):
    """A teljes út a kattintástól a HTTP-kérésig: keret, kulcs, kimenő adat."""
    from cutting_table_mentor_engine import ask_mentor
    from tests.cutting_table_mentor_fixtures import PROBES, TARGET_TEXT, build_state, make_request
    from tests.test_cutting_table_mentor_live import LIVE, PACKAGE, _mentor_reply, patched_app

    row: dict = {"prefs": {}, "revision": 0}

    def save(_sub, prefs, expected):
        assert expected == row["revision"]
        row.update(prefs=copy.deepcopy(prefs), revision=expected + 1)
        return True, prefs, row["revision"]

    monkeypatch.setattr(storage, "_authenticated_sub", lambda: "SUB_PROBA_1")
    monkeypatch.setattr(storage, "fetch_user_preferences", lambda _s: (copy.deepcopy(row["prefs"]), row["revision"]))
    monkeypatch.setattr(storage, "save_user_preferences", save)

    state, _cid, refs = build_state(with_probes=True)
    request = make_request(state, refs)
    with patched_app([_mentor_reply() for _ in range(15)]) as (app_mod, posts, _s):
        outcomes = [
            ask_mentor(
                PACKAGE,
                request,
                LiveMentorCaller(app_mod.generate_text, LIVE, reserve=lambda: access.reserve_for(LIVE, {}), log=None),
            )
            for _ in range(16)
        ]
    assert [o.ok for o in outcomes] == [True] * 15 + [False]
    assert outcomes[-1].kind == OUTCOME_LIMIT and len(posts) == 15
    assert set(row["prefs"]) == {"mentor_usage"} and set(row["prefs"]["mentor_usage"]) == {"day", "calls"}
    for url, sent in posts:
        wire = url + json.dumps(sent, ensure_ascii=False, default=str)
        assert TARGET_TEXT in wire and "SUB_PROBA_1" not in wire
        assert not [name for name, probe in PROBES.items() if probe in wire]
