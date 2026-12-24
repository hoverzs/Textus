"""Vágóasztal mentor — hozzáférés és napi keret (M6).

Hozzáférés: élő módban minden bejelentkezett felhasználó eléri a mentort,
vendég nem (helyi gépen sem). A belépést ugyanaz a hitelesített Google
``sub`` igazolja, amelyhez a napi keret is tartozik. A hálózat nélküli
bemutató csak a fejlesztő saját gépén (szigorú loopback) látszik.
Bármilyen hiba: nincs hozzáférés.

Napi keret: a hívás ELŐTT foglalunk egy helyet a fiókszintű tárolóban
(``user_preferences``, ``mentor_usage`` névtér), revíziós zárolással, így
új munkamenettel, másik lappal vagy újraindítással sem kerülhető meg.
Sikertelen hívás is számít. Ha a tároló nem érhető el, nem indul kérés.
Csak a nap (UTC) és a darabszám tárolódik, szöveg nem.
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any, Mapping

import user_preferences_storage as storage
from cutting_table_mentor_config import MENTOR_MODE_DEMO, MENTOR_MODE_LIVE, MentorConfig, daily_limit_for
from cutting_table_mentor_engine import OUTCOME_LIMIT, OUTCOME_QUOTA

USAGE_NAMESPACE = "mentor_usage"
_SAVE_ATTEMPTS = 3  # csak revízióütközésnél; MI-hívást nem ismétel


def is_signed_in() -> bool:
    """Van-e hitelesített, azonosítható felhasználó ebben a munkamenetben."""
    return bool(storage._authenticated_sub())


def is_owner_account() -> bool:
    """A Textus tulajdonosának hitelesített fiókja (ugyanaz a szabály, mint az
    illusztráció-review panelé). Helyi gépen sem ad kivételt; hibánál hamis."""
    try:
        import streamlit as st

        from illustration_review_ui import is_authenticated_owner

        return is_signed_in() and is_authenticated_owner(
            is_logged_in=bool(st.user.get("is_logged_in", False)), email=st.user.get("email")
        )
    except Exception:  # noqa: BLE001
        return False


def is_local_developer() -> bool:
    try:
        from illustration_review_ui import is_local_loopback_request

        return is_local_loopback_request()
    except Exception:  # noqa: BLE001
        return False


def may_use(mode: str) -> bool:
    if mode == MENTOR_MODE_LIVE:
        return is_signed_in()
    if mode == MENTOR_MODE_DEMO:
        return is_local_developer()
    return False


def reserve_daily_call(limit: int, *, today: str | None = None) -> str | None:
    """Egy hívás lefoglalása. None: indulhat; különben a motor kimenetel-kódja."""
    owner = storage._authenticated_sub()
    if not owner:
        return OUTCOME_QUOTA
    day = today or datetime.now(timezone.utc).date().isoformat()
    try:
        for _ in range(_SAVE_ATTEMPTS):
            prefs, revision = storage.fetch_user_preferences(owner)
            usage = prefs.get(USAGE_NAMESPACE)
            used = 0
            if isinstance(usage, Mapping) and usage.get("day") == day:
                used = int(usage.get("calls") or 0)
            if used >= limit:
                return OUTCOME_LIMIT
            updated = copy.deepcopy(prefs)
            updated[USAGE_NAMESPACE] = {"day": day, "calls": used + 1}
            ok, _prefs, _revision = storage.save_user_preferences(owner, updated, revision)
            if ok:
                return None
    except Exception:  # noqa: BLE001 - ellenőrizhetetlen keret mellett nem hívunk
        pass
    return OUTCOME_QUOTA


def uses_own_key(state: Mapping[str, Any]) -> bool:
    """Ugyanaz a feltétel, mint amivel az alkalmazás kulcsot választ (``_resolve_api_key``)."""
    return not state.get("using_builtin_key", True) and bool(str(state.get("api_key") or "").strip())


def reserve_for(config: MentorConfig, state: Mapping[str, Any]) -> str | None:
    """D10: a közös kulcs hívásai napi keretesek, a saját kulcséi nem."""
    limit = daily_limit_for(config, using_own_key=uses_own_key(state))
    return None if limit is None else reserve_daily_call(limit)


__all__ = ["USAGE_NAMESPACE", "is_local_developer", "is_owner_account", "is_signed_in", "may_use", "reserve_daily_call", "reserve_for", "uses_own_key"]
