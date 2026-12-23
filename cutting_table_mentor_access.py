"""Vágóasztal mentor — hozzáférés és napi keret (M6, első kör).

Hozzáférés: élő módban kizárólag a tulajdonos bejelentkezett Google-fiókja
éri el a mentort. Ugyanaz a kapu dönt, mint az illusztráció-ellenőrzőnél
(``is_authenticated_owner``), helyi kivétel nélkül. A hálózat nélküli
bemutató a fejlesztő saját gépén (szigorú loopback) belépés nélkül is megy.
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


def is_owner() -> bool:
    """A tulajdonos van-e hitelesítve bejelentkezve ebben a munkamenetben."""
    try:
        import streamlit as st

        from illustration_review_ui import is_authenticated_owner

        user = st.user
        return is_authenticated_owner(is_logged_in=bool(user.get("is_logged_in", False)), email=user.get("email"))
    except Exception:  # noqa: BLE001 - zártan hibázik
        return False


def is_local_developer() -> bool:
    try:
        from illustration_review_ui import is_local_loopback_request

        return is_local_loopback_request()
    except Exception:  # noqa: BLE001
        return False


def may_use(mode: str) -> bool:
    if mode == MENTOR_MODE_LIVE:
        return is_owner()
    if mode == MENTOR_MODE_DEMO:
        return is_local_developer() or is_owner()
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


def reserve_for(config: MentorConfig, state: Mapping[str, Any]) -> str | None:
    """D10: a közös kulcs hívásai napi keretesek, a saját kulcséi nem."""
    own_key = not state.get("using_builtin_key", True) and bool(str(state.get("api_key") or "").strip())
    limit = daily_limit_for(config, using_own_key=own_key)
    return None if limit is None else reserve_daily_call(limit)


__all__ = ["USAGE_NAMESPACE", "is_local_developer", "is_owner", "may_use", "reserve_daily_call", "reserve_for"]
