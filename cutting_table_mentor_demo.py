"""Vágóasztal mentor — bemutató mód.

Az üzemmód (D9: ``off`` / ``demo`` / ``live``) feloldása a
``cutting_table_mentor_config`` modulban él; a régi nevek innen is
importálhatók.

A bemutató válaszadó ugyanazon a motoron és válaszellenőrzésen megy át,
mint az élő hívás, így a felület minden ágát (négy állapot, technikai
hiba) valódi kódúton mutatja be. Hálózatot nem használ.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from cutting_table_mentor_config import (
    MENTOR_MODE_DEMO,
    MENTOR_MODE_ENV,
    MENTOR_MODE_LIVE,
    MENTOR_MODE_OFF,
    MENTOR_MODES,
    mentor_mode,
    resolve_mentor_mode,
)
from cutting_table_mentor_context import MentorRequest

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
    "MENTOR_MODE_LIVE",
    "MENTOR_MODE_OFF",
    "demo_answer",
    "demo_generate_fn",
    "mentor_mode",
    "resolve_mentor_mode",
]
