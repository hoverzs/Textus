"""Vágóasztal mentor — üzemeltetői beállítások (D8, D9, D10).

Minden érték az üzemeltetőé, a felhasználó nem állítja. Forrás, elsőbbségi
sorrendben:

* környezeti változók (helyi futtatáshoz és az M5 összehasonlító
  méréshez): ``TEXTUS_MENTOR_MODE``, ``TEXTUS_MENTOR_MODEL``;
* a Streamlit-titkok ``[mentor]`` szakasza (éles környezet)::

      [mentor]
      mode = "off"                 # off | demo | live
      model = "gemini-3.6-flash"   # D8: az M5 vakpróba alapján; csak a mentoré
      timeout_s = 45
      daily_limit_shared_key = 15  # D10: napi hívások; 0 = nincs hívás
      show_usage = false           # mérési sor a válasz alatt (M5)

Üzemmódok (D9): ``off`` az alapértelmezés, és minden ismeretlen vagy hibás
érték is ``off``; ilyenkor a Vágóasztal pontosan a mentor nélküli felület.
``demo`` előre megírt mintaválaszokkal működik, hálózat nélkül. ``live`` az
élő MI-kapcsolat; csak akkor használható, ha a beállított modellhez van
gondolkodási profil és az alkalmazás átadta a hívófüggvényt.

A modell gondolkodási keretét (``thinkingConfig``) a modellcsalád szerint
fordítjuk: a 2.5-ös modellek ``thinkingBudget`` tokenkeretet kapnak a
modell saját tartományába szorítva, a 3-as család ``thinkingLevel``
szintet. A két mezőt soha nem küldjük együtt.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Mapping

MENTOR_MODE_ENV = "TEXTUS_MENTOR_MODE"
MENTOR_MODEL_ENV = "TEXTUS_MENTOR_MODEL"

MENTOR_MODE_OFF = "off"
MENTOR_MODE_DEMO = "demo"
MENTOR_MODE_LIVE = "live"
MENTOR_MODES: tuple[str, ...] = (MENTOR_MODE_OFF, MENTOR_MODE_DEMO, MENTOR_MODE_LIVE)

DEFAULT_MODEL = "gemini-3.6-flash"  # kizárólag a mentor modellje
DEFAULT_TIMEOUT_S = 45
TIMEOUT_BOUNDS = (10, 120)
DEFAULT_DAILY_LIMIT_SHARED_KEY = 15
DAILY_LIMIT_BOUNDS = (0, 1000)

THINKING_BUDGET = "budget"
THINKING_LEVEL = "level"


# ---------------------------------------------------------------------------
# Modellprofilok (gondolkodási keret)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelProfile:
    """Egy modellcsalád gondolkodási szabályai.

    ``budget`` családnál ``min_budget``–``max_budget`` a megengedett
    tartomány, ``can_disable`` esetén a 0 is (kikapcsolt gondolkodás).
    ``level`` családnál ``levels`` a modell által elfogadott szintek.
    """

    prefix: str
    kind: str
    min_budget: int = 0
    max_budget: int = 0
    can_disable: bool = False
    levels: tuple[str, ...] = ()
    # False: a modell a mintavételi paramétereket (temperature) dokumentáltan
    # figyelmen kívül hagyja, és az eltávolításukat kéri — nem küldjük.
    sampling: bool = True


# A sorrend számít: a hosszabb (pontosabb) előtag van elöl.
MODEL_PROFILES: tuple[ModelProfile, ...] = (
    ModelProfile("gemini-2.5-flash-lite", THINKING_BUDGET, 512, 24576, can_disable=True),
    ModelProfile("gemini-2.5-flash", THINKING_BUDGET, 1, 24576, can_disable=True),
    ModelProfile("gemini-2.5-pro", THINKING_BUDGET, 128, 32768, can_disable=False),
    # Hivatalos modelloldalak (2026. júliusi frissítés, ellenőrizve 2026-12-22):
    # szintek minimal/low/medium/high; alapértelmezés 3.5 Flash-Lite: minimal,
    # 3.6 Flash: medium; a temperature/top_p/top_k paramétert távolítsuk el.
    ModelProfile("gemini-3.5-flash-lite", THINKING_LEVEL, levels=("minimal", "low", "medium", "high"), sampling=False),
    ModelProfile("gemini-3.6-flash", THINKING_LEVEL, levels=("minimal", "low", "medium", "high"), sampling=False),
    ModelProfile("gemini-3-flash", THINKING_LEVEL, levels=("minimal", "low", "medium", "high")),
    ModelProfile("gemini-3.1-pro", THINKING_LEVEL, levels=("low", "medium", "high")),
    ModelProfile("gemini-3-pro", THINKING_LEVEL, levels=("low", "high")),
    # Ismeretlen 3.x változat: csak a mindenhol elfogadott két szint.
    ModelProfile("gemini-3", THINKING_LEVEL, levels=("low", "high")),
)

# A modul tokenkeretéből a 3-as család szintje: e határig "low", fölötte "high".
LEVEL_LOW_MAX_BUDGET = 2048


def profile_for(model: str) -> ModelProfile | None:
    name = str(model or "").strip().lower()
    if name.startswith("models/"):
        name = name[len("models/"):]
    for profile in MODEL_PROFILES:
        if name.startswith(profile.prefix):
            return profile
    return None


def thinking_config_for(model: str, budget: int) -> dict[str, Any] | None:
    """A modellnek megfelelő ``thinkingConfig``; ismeretlen modellnél None."""
    profile = profile_for(model)
    if profile is None:
        return None
    budget = int(budget)
    if profile.kind == THINKING_BUDGET:
        if budget <= 0 and profile.can_disable:
            return {"thinkingBudget": 0}
        return {"thinkingBudget": max(profile.min_budget, min(profile.max_budget, budget))}
    if budget <= 0 and "minimal" in profile.levels:
        level = "minimal"
    elif budget <= LEVEL_LOW_MAX_BUDGET:
        level = "low"
    else:
        level = "high"
    if level not in profile.levels:
        level = profile.levels[0]
    return {"thinkingLevel": level}


def sends_temperature(model: str) -> bool:
    """Küldhető-e ``temperature`` a modellnek (ismeretlen modellnél igen)."""
    profile = profile_for(model)
    return True if profile is None else profile.sampling


def describe_thinking(config: Mapping[str, Any] | None) -> str:
    if not config:
        return "modell alapértelmezése"
    if "thinkingLevel" in config:
        return f"szint: {config['thinkingLevel']}"
    return f"keret: {config.get('thinkingBudget')} token"


# ---------------------------------------------------------------------------
# Beállítások
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MentorConfig:
    mode: str = MENTOR_MODE_OFF
    model: str = DEFAULT_MODEL
    timeout_s: int = DEFAULT_TIMEOUT_S
    daily_limit_shared_key: int = DEFAULT_DAILY_LIMIT_SHARED_KEY
    show_usage: bool = False
    problems: tuple[str, ...] = ()

    @property
    def model_known(self) -> bool:
        return profile_for(self.model) is not None

    @property
    def live(self) -> bool:
        return self.mode == MENTOR_MODE_LIVE

    @property
    def live_ready(self) -> bool:
        return self.live and self.model_known


def daily_limit_for(config: MentorConfig, *, using_own_key: bool) -> int | None:
    """D10: napi mentorhívás-keret. Saját kulcsnál nincs keret (None).

    Csak az érték; a számlálás: ``cutting_table_mentor_access``."""
    if using_own_key:
        return None
    return int(config.daily_limit_shared_key)


def _normalize_mode(value: Any) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in MENTOR_MODES else MENTOR_MODE_OFF


def _section(secrets: Mapping[str, Any] | None) -> Mapping[str, Any]:
    try:
        section = (secrets or {}).get("mentor")
    except Exception:  # noqa: BLE001 - hiányzó/sérült titokfájl
        return {}
    return section if isinstance(section, Mapping) else {}


def _bounded_int(raw: Any, default: int, bounds: tuple[int, int], name: str, problems: list[str]) -> int:
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, int | float | str):
        problems.append(f"bad:{name}")
        return default
    try:
        value = int(float(raw))
    except (TypeError, ValueError):
        problems.append(f"bad:{name}")
        return default
    if not bounds[0] <= value <= bounds[1]:
        problems.append(f"out_of_range:{name}")
        return max(bounds[0], min(bounds[1], value))
    return value


def _as_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in {"1", "true", "yes", "igen", "on"}


def resolve_mentor_mode(
    secrets: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Az üzemmód tiszta függvényként. A környezeti változó elsőbbséget
    élvez; minden hiba vagy ismeretlen érték ``off``."""
    env = os.environ if environ is None else environ
    raw_env = str(env.get(MENTOR_MODE_ENV) or "").strip()
    if raw_env:
        return _normalize_mode(raw_env)
    try:
        return _normalize_mode(_section(secrets).get("mode"))
    except Exception:  # noqa: BLE001
        return MENTOR_MODE_OFF


def resolve_mentor_config(
    secrets: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
) -> MentorConfig:
    env = os.environ if environ is None else environ
    problems: list[str] = []
    try:
        section = _section(secrets)
        mode = resolve_mentor_mode(secrets, env)
        model = str(env.get(MENTOR_MODEL_ENV) or "").strip() or str(section.get("model") or "").strip() or DEFAULT_MODEL
        if profile_for(model) is None:
            problems.append("unknown_model")
        timeout_s = _bounded_int(section.get("timeout_s"), DEFAULT_TIMEOUT_S, TIMEOUT_BOUNDS, "timeout_s", problems)
        limit = _bounded_int(
            section.get("daily_limit_shared_key"),
            DEFAULT_DAILY_LIMIT_SHARED_KEY,
            DAILY_LIMIT_BOUNDS,
            "daily_limit_shared_key",
            problems,
        )
        show_usage = _as_bool(section.get("show_usage"))
    except Exception:  # noqa: BLE001 - bármi hiba: kikapcsolt mentor
        return MentorConfig(problems=("unreadable",))
    return MentorConfig(
        mode=mode,
        model=model,
        timeout_s=timeout_s,
        daily_limit_shared_key=limit,
        show_usage=show_usage,
        problems=tuple(problems),
    )


def _streamlit_secrets() -> Mapping[str, Any] | None:
    try:
        import streamlit as st

        secrets: Mapping[str, Any] = st.secrets
        # Titokfájl nélkül a hozzáférés kivételt dob: ez is ``off``.
        secrets.get("mentor")
    except Exception:  # noqa: BLE001
        return None
    return secrets


def mentor_config() -> MentorConfig:
    """Az aktuális beállítások a futó Streamlit-alkalmazásban."""
    return resolve_mentor_config(_streamlit_secrets())


def mentor_mode() -> str:
    return resolve_mentor_mode(_streamlit_secrets())


__all__ = [
    "DEFAULT_DAILY_LIMIT_SHARED_KEY",
    "DEFAULT_MODEL",
    "DEFAULT_TIMEOUT_S",
    "MENTOR_MODEL_ENV",
    "MENTOR_MODES",
    "MENTOR_MODE_DEMO",
    "MENTOR_MODE_ENV",
    "MENTOR_MODE_LIVE",
    "MENTOR_MODE_OFF",
    "MODEL_PROFILES",
    "MentorConfig",
    "ModelProfile",
    "daily_limit_for",
    "describe_thinking",
    "mentor_config",
    "mentor_mode",
    "profile_for",
    "resolve_mentor_config",
    "resolve_mentor_mode",
    "sends_temperature",
    "thinking_config_for",
]
