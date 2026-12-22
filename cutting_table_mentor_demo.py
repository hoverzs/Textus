"""Vágóasztal mentor — üzemeltetői kapcsoló (D9) és bemutató mód.

A mentor üzemmódját az üzemeltető állítja, a felhasználó nem:

* ``TEXTUS_MENTOR_MODE`` környezeti változó (helyi futtatáshoz), ennek
  hiányában
* ``[mentor] mode`` a Streamlit-titkokban (éles környezet).

Értékek: ``off`` (alapértelmezés, és minden ismeretlen érték is ez),
``demo`` (bemutató: a felület működik, de MI-hívás nincs, a válaszok előre
megírt minták). Az élő mód (``live``) az M4 lépésben érkezik; addig az is
``off``-ként viselkedik. Kikapcsolt állapotban a Vágóasztal felülete
pontosan a mentor nélküli változat.

A bemutató válaszadó ugyanazon a motoron és válaszellenőrzésen megy át,
mint a későbbi élő hívás, így a felület minden ágát (négy állapot,
technikai hiba) valódi kódúton mutatja be. Hálózatot nem használ.
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable, Mapping

from cutting_table_mentor_context import MentorRequest

MENTOR_MODE_ENV = "TEXTUS_MENTOR_MODE"
MENTOR_MODE_OFF = "off"
MENTOR_MODE_DEMO = "demo"
MENTOR_MODES: tuple[str, ...] = (MENTOR_MODE_OFF, MENTOR_MODE_DEMO)

DEMO_INVALID = "invalid"
DEMO_CHOICES: tuple[str, ...] = (
    "megtartando",
    "merlegelendo",
    "ellenorizendo",
    "hianyos_forras",
    DEMO_INVALID,
)
DEMO_CHOICE_LABELS: dict[str, str] = {
    "megtartando": "Érdemes megtartani",
    "merlegelendo": "Mérlegelendő",
    "ellenorizendo": "Ellenőrizendő",
    "hianyos_forras": "Hiányzó forrás",
    DEMO_INVALID: "Technikai hiba (értelmezhetetlen válasz)",
}


def _normalize(value: Any) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in MENTOR_MODES else MENTOR_MODE_OFF


def resolve_mentor_mode(
    secrets: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Az üzemmód tiszta függvényként (tesztelhető). A környezeti változó
    elsőbbséget élvez; minden hiba vagy ismeretlen érték ``off``."""
    env = os.environ if environ is None else environ
    raw_env = str(env.get(MENTOR_MODE_ENV) or "").strip()
    if raw_env:
        return _normalize(raw_env)
    try:
        section = (secrets or {}).get("mentor")
        if isinstance(section, Mapping):
            return _normalize(section.get("mode"))
    except Exception:  # noqa: BLE001 - hiányzó/sérült titokfájl: kikapcsolva
        return MENTOR_MODE_OFF
    return MENTOR_MODE_OFF


def mentor_mode() -> str:
    """Az aktuális üzemmód a futó Streamlit-alkalmazásban."""
    try:
        import streamlit as st

        secrets: Mapping[str, Any] | None = st.secrets
        # Titokfájl nélkül a hozzáférés kivételt dob: ez is ``off``.
        secrets.get("mentor")  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001
        secrets = None
    return resolve_mentor_mode(secrets)


# ---------------------------------------------------------------------------
# Bemutató válaszadó
# ---------------------------------------------------------------------------


def _first_sentence(text: str) -> str:
    text = " ".join(str(text or "").split())
    for mark in (". ", "! ", "? "):
        if mark in text:
            return text.split(mark, 1)[0] + mark.strip()
    return text


def demo_answer(request: MentorRequest, choice: str) -> dict[str, Any]:
    """Sémahelyes mintaválasz a kérés saját azonosítóival."""
    label = request.verses[0].label if request.verses else "kijelölt vers"
    sources = [request.verses[0].id] if request.verses else []
    answer: dict[str, Any] = {
        "allapot": choice,
        "cel": request.target_id,
        "forrasok": sources,
        "megfigyeles": "",
        "kerdes": None,
        "proba": None,
        "valtozat": None,
    }
    if choice == "megtartando":
        answer["megfigyeles"] = (
            f"A részlet azt mondja el, amit a {label} is mond, és nem tesz hozzá új állítást. "
            "Itt az elhangzó szöveg követi az igét."
        )
    elif choice == "merlegelendo":
        answer["megfigyeles"] = (
            f"A részlet egy értelmezést a szöveg állításaként mond ki. A {label} ezt így nem mondja, "
            "de nem is mond ellent neki."
        )
        answer["kerdes"] = "Hogyan jeleznéd a hallgatónak, hogy itt a te értelmezésed szól?"
    elif choice == "ellenorizendo":
        answer["megfigyeles"] = (
            f"A részlet erősebb kapcsolatot állít, mint amit a {label} alátámaszt. "
            "A hallgató ezt az ige tanításaként fogja hallani."
        )
        answer["kerdes"] = "Melyik versre építed ezt az állítást?"
        answer["proba"] = "Olvasd fel egymás után a részletet és a verset, és figyeld, ugyanazt hallod-e."
    else:  # hianyos_forras
        answer["forrasok"] = []
        answer["megfigyeles"] = (
            "A kiválasztott versekben nem találom azt, amire ez a részlet épül, ezért nem tudom összevetni. "
            "Válaszd ki a hozzá tartozó verset, vagy töltsd be azt a szakaszt, ahonnan származik."
        )
    if request.intent == "variant" and choice != "hianyos_forras" and request.verses:
        quoted = _first_sentence(request.verses[0].text)
        if quoted and quoted[-1] not in ".!?…":
            quoted += "."
        answer["valtozat"] = f"Ahogy a {label} mondja: „{quoted}”"
    return answer


def demo_generate_fn(request: MentorRequest, choice: str) -> Callable[..., str]:
    """``generate_fn``-pótló a bemutató módhoz: nem hív hálózatot."""
    choice = choice if choice in DEMO_CHOICES else "megtartando"

    def generate(prompt: str, **_kwargs: Any) -> str:
        if choice == DEMO_INVALID:
            return "Ez a válasz szándékosan nem JSON: így látszik a technikai hiba kezelése."
        return json.dumps(demo_answer(request, choice), ensure_ascii=False)

    return generate


__all__ = [
    "DEMO_CHOICES",
    "DEMO_CHOICE_LABELS",
    "DEMO_INVALID",
    "MENTOR_MODES",
    "MENTOR_MODE_DEMO",
    "MENTOR_MODE_ENV",
    "MENTOR_MODE_OFF",
    "demo_answer",
    "demo_generate_fn",
    "mentor_mode",
    "resolve_mentor_mode",
]
