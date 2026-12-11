"""Fiókszintű felhasználói preferenciák — Supabase `user_preferences` tábla.

Szerver-bizalmi modell (mint az illusztrációs írási útvonal): a sor kulcsa
a hitelesített Streamlit-munkamenet Google `sub` azonosítója (`st.user["sub"]`),
a táblát kizárólag a `get_user_preferences` / `save_user_preferences` RPC éri
el, és azokat CSAK a `service_role` futtathatja
(ld. supabase/migrations/20261211120000_user_preferences.sql).

A privilegizált kliens ELKÜLÖNÍTETT: saját kulcs (`SUPABASE_SERVICE_KEY` env
vagy `[supabase].service_key` a Streamlit Secrets-ben), soha nem esik vissza a
publishable `[supabase].key`-re, és kizárólag ebből a modulból érhető el.
Minden írás előtt újra ellenőrzi, hogy a munkamenet bejelentkezett
felhasználója azonos azzal, akinek a preferenciái be vannak töltve.

A munkamenetben a preferenciák CSAK bejelentkezett felhasználónál élnek
(`PREFS_OWNER_KEY` jelzi, kié); vendégnél és kijelentkezéskor törlődnek.
Első névtér: `preferences["outline"] = {"templates": [...], "default_model": str}`;
más (jövőbeli) névtereket a mentés érintetlenül visszaír.
"""

from __future__ import annotations

import copy
import os
from functools import lru_cache
from typing import Any, Callable, MutableMapping

from sermon_workshop_data import (
    DEFAULT_OUTLINE_MODEL_KEY,
    OUTLINE_TEMPLATES_KEY,
    normalize_default_outline_model,
    normalize_outline_templates,
)

PREFS_OWNER_KEY = "_user_prefs_owner"
PREFS_REVISION_KEY = "_user_prefs_revision"
PREFS_RAW_KEY = "_user_prefs_raw"
PREFS_SCHEMA_VERSION = 1
_SESSION_KEYS = (
    OUTLINE_TEMPLATES_KEY, DEFAULT_OUTLINE_MODEL_KEY,
    PREFS_OWNER_KEY, PREFS_REVISION_KEY, PREFS_RAW_KEY,
)


class UserPreferencesError(RuntimeError):
    """A preferenciák most nem olvashatók / írhatók (hálózat, Supabase)."""


def _secret(env_name: str, field: str) -> str:
    value = (os.environ.get(env_name, "") or "").strip()
    if value:
        return value
    try:
        import streamlit as st

        return str(st.secrets.get("supabase", {}).get(field) or "").strip()
    except Exception:  # noqa: BLE001
        return ""


@lru_cache(maxsize=1)
def _privileged_client():
    """Csak szerveroldali, `service_role` kulcsos kliens — kizárólag ehhez a
    modulhoz. Hiányzó kulcsnál zártan hibázik (nincs anon/publishable fallback)."""
    url = _secret("SUPABASE_URL", "url")
    key = _secret("SUPABASE_SERVICE_KEY", "service_key")
    if not url or not key:
        raise UserPreferencesError(
            "A fiókszintű beállításokhoz SUPABASE_URL és SUPABASE_SERVICE_KEY "
            "([supabase].service_key) szükséges.")
    from supabase import create_client

    return create_client(url, key)


def _client():
    try:
        return _privileged_client()
    except UserPreferencesError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise UserPreferencesError("A Supabase-kliens nem hozható létre.") from exc


def _authenticated_sub() -> str | None:
    """A hitelesített Streamlit-munkamenet Google `sub` azonosítója (vagy None)."""
    try:
        import streamlit as st

        user = st.user
        if not user.get("is_logged_in", False):
            return None
        return (user.get("sub") or "").strip() or None
    except Exception:  # noqa: BLE001
        return None


def fetch_user_preferences(owner_sub: str) -> tuple[dict[str, Any], int]:
    """(preferences, revision); még nem létező sornál ({}, 0)."""
    try:
        rows = _client().rpc("get_user_preferences", {"p_owner_sub": owner_sub}).execute().data or []
    except Exception as exc:  # noqa: BLE001
        raise UserPreferencesError(str(exc)) from exc
    if not rows:
        return {}, 0
    prefs = rows[0].get("preferences")
    return (prefs if isinstance(prefs, dict) else {}), int(rows[0].get("revision") or 0)


def save_user_preferences(
    owner_sub: str, preferences: dict[str, Any], expected_revision: int,
) -> tuple[bool, dict[str, Any], int]:
    """(ok, preferences, revision). Ütközésnél ok=False és a szerver friss állapota."""
    try:
        rows = _client().rpc("save_user_preferences", {
            "p_owner_sub": owner_sub, "p_preferences": preferences,
            "p_expected_revision": int(expected_revision), "p_schema_version": PREFS_SCHEMA_VERSION,
        }).execute().data or []
    except Exception as exc:  # noqa: BLE001
        raise UserPreferencesError(str(exc)) from exc
    if not rows:
        return False, {}, 0
    row = rows[0]
    prefs = row.get("preferences")
    return bool(row.get("ok")), (prefs if isinstance(prefs, dict) else {}), int(row.get("revision") or 0)


def _apply_to_session(state: MutableMapping[str, Any], prefs: dict[str, Any], revision: int | None) -> None:
    outline = prefs.get("outline") if isinstance(prefs.get("outline"), dict) else {}
    templates = normalize_outline_templates(outline.get("templates"))
    state[OUTLINE_TEMPLATES_KEY] = templates
    state[DEFAULT_OUTLINE_MODEL_KEY] = normalize_default_outline_model(outline.get("default_model"), templates)
    state[PREFS_RAW_KEY] = copy.deepcopy(prefs)
    state[PREFS_REVISION_KEY] = revision


def clear_user_preferences(state: MutableMapping[str, Any]) -> None:
    """Kijelentkezés / vendég: a személyes beállítások ne maradjanak a munkamenetben."""
    for key in _SESSION_KEYS:
        state.pop(key, None)


def user_preferences_available(state: MutableMapping[str, Any]) -> bool:
    return bool(state.get(PREFS_OWNER_KEY))


def load_user_preferences_into_session(state: MutableMapping[str, Any], owner_sub: str) -> bool:
    """Felhasználónként egyszer tölt (másik fióknál előbb töröl). True = most töltött be."""
    if not owner_sub or _authenticated_sub() != owner_sub:
        clear_user_preferences(state)
        return False
    if state.get(PREFS_OWNER_KEY) == owner_sub:
        return False
    clear_user_preferences(state)
    state[PREFS_OWNER_KEY] = owner_sub
    try:
        prefs, revision = fetch_user_preferences(owner_sub)
    except UserPreferencesError:
        # Üres, de nem írható állapot: a következő módosítás előbb újraolvas,
        # így egy hálózati hiba sosem írja felül üres listával a mentett modelleket.
        _apply_to_session(state, {}, None)
        return False
    _apply_to_session(state, prefs, revision)
    return True


def update_user_preferences(
    state: MutableMapping[str, Any], mutate: Callable[[MutableMapping[str, Any]], Any],
) -> tuple[bool, Any]:
    """Olvasás–módosítás–írás revízióval; ütközéskor a friss állapotra egyszer újra.

    `mutate` a preferencia-kulcsokat (és a `sermon_workshop` hivatkozást)
    tartalmazó munkapéldányon dolgozik; a munkamenet csak sikeres mentés után
    változik. Visszatérés: (ok, mutate eredménye)."""
    owner = state.get(PREFS_OWNER_KEY)
    if not owner:
        return False, None
    if _authenticated_sub() != owner:
        # A betöltött preferenciák nem a most bejelentkezett felhasználóéi
        # (kijelentkezés / fiókváltás): semmit nem írunk, a munkamenetből törlünk.
        clear_user_preferences(state)
        return False, None
    revision = state.get(PREFS_REVISION_KEY)
    prefs = state.get(PREFS_RAW_KEY) if isinstance(state.get(PREFS_RAW_KEY), dict) else {}
    try:
        if revision is None:
            prefs, revision = fetch_user_preferences(owner)
        for _ in range(2):
            scratch: dict[str, Any] = {"sermon_workshop": state.get("sermon_workshop")}
            _apply_to_session(scratch, prefs, revision)
            result = mutate(scratch)
            new_prefs = copy.deepcopy(prefs)
            new_prefs["outline"] = {
                "templates": scratch[OUTLINE_TEMPLATES_KEY],
                "default_model": normalize_default_outline_model(
                    scratch.get(DEFAULT_OUTLINE_MODEL_KEY), scratch[OUTLINE_TEMPLATES_KEY]),
            }
            ok, server_prefs, server_revision = save_user_preferences(owner, new_prefs, revision)
            if ok:
                _apply_to_session(state, server_prefs or new_prefs, server_revision)
                return True, result
            prefs, revision = server_prefs, server_revision
    except UserPreferencesError:
        return False, None
    _apply_to_session(state, prefs, revision)
    return False, None


__all__ = [
    "PREFS_OWNER_KEY",
    "UserPreferencesError",
    "clear_user_preferences",
    "fetch_user_preferences",
    "load_user_preferences_into_session",
    "save_user_preferences",
    "update_user_preferences",
    "user_preferences_available",
]
