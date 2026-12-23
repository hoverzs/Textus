"""Mentor M6 (első kör): csak a tulajdonos fiókja, napi keret, zárt hibázás."""

from __future__ import annotations

import copy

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


def _login(monkeypatch, **user):
    import streamlit as st

    monkeypatch.setattr(st, "user", user)
    monkeypatch.setattr(illustration_review_ui, "REVIEWER_EMAIL", "tulajdonos@example.com")


@pytest.mark.parametrize(
    ("user", "allowed"),
    [
        ({"is_logged_in": True, "email": "Tulajdonos@example.com"}, True),
        ({"is_logged_in": True, "email": "mas@example.com"}, False),
        ({"is_logged_in": False, "email": "tulajdonos@example.com"}, False),
        ({"is_logged_in": True}, False),
        ({}, False),
    ],
)
def test_live_mentor_is_only_for_the_owner_account(monkeypatch, user, allowed):
    _login(monkeypatch, **user)
    # A helyi gép kivétele az élő módra nem vonatkozik.
    monkeypatch.setattr(illustration_review_ui, "is_local_loopback_request", lambda: True)
    assert access.may_use("live") is allowed


def test_demo_needs_the_local_machine_or_the_owner(monkeypatch):
    _login(monkeypatch)
    monkeypatch.setattr(illustration_review_ui, "is_local_loopback_request", lambda: False)
    assert not access.may_use("demo") and not access.may_use("off")
    monkeypatch.setattr(illustration_review_ui, "is_local_loopback_request", lambda: True)
    assert access.may_use("demo") and not access.may_use("off")


def test_unreadable_login_means_no_access(monkeypatch):
    import streamlit as st

    monkeypatch.setattr(st, "user", None)
    assert not access.is_owner()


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
