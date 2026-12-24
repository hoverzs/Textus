"""Vágóasztal — a forrásvázlat csak olvasó pillanatképe.

Az Igehirdetési műhely aktív vázlatmodelljéből (hétpontos / egyszerű /
saját) legfeljebb két réteget ismer fel:

- ``points``: a kézzel szerkesztett vázlatpontok (hétpontos modellnél a
  hét ív-kártya közül a kitöltöttek, rugalmas modellnél a pontok);
- ``developed``: az elfogadott kidolgozott vázlat (hétpontosnál a
  kanonikus ``developed_outline``, rugalmasnál a modell elfogadott
  kidolgozott vázlata).

A függő MI-javaslatokat (candidate) sosem veszi át — azokról a felhasználó
az eredeti műhelyben dönt. A modul semmit nem ír a munkamenetbe, nem
fogad el javaslatot és nem hív MI-t.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Mapping

from cutting_table_data import (
    SOURCE_LAYER_DEVELOPED,
    SOURCE_LAYER_POINTS,
    normalize_source_snapshot,
    original_source_units,
)
from sermon_workshop_data import (
    _ARC_POINT_KEYS,
    SERMON_WORKSHOP_KEY,
    developed_outline_has_content,
    normalize_developed_outline,
    normalize_developed_outline_movement,
    normalize_outline_model,
    normalize_sermon_workshop,
)

SOURCE_FINGERPRINT_VERSION = 1

OUTLINE_MODEL_LABELS: dict[str, str] = {
    "seven_point": "Hétpontos történetív",
    "simple": "Egyszerű vázlat",
    "custom": "Saját vázlat",
}

SOURCE_LAYER_LABELS: dict[str, str] = {
    SOURCE_LAYER_DEVELOPED: "Kidolgozott vázlat",
    SOURCE_LAYER_POINTS: "Vázlatpontok",
}

# A hét ív-kártya címe — 1:1 az Igehirdetési műhely `_ARC_CARD_TITLES`
# értékeivel (a tesztek ezt az egyezést őrzik).
ARC_POINT_TITLES: dict[str, str] = {
    "entry": "Belépés",
    "starting_point": "Alaphelyzet",
    "first_shift": "Első fordulópont",
    "deepening": "Mélyítés és fokozás",
    "reinterpretation": "Átértelmezés",
    "second_shift": "Második fordulópont",
    "arrival": "Megérkezés",
}


@dataclass(frozen=True)
class SourceUnit:
    source_key: str
    title: str
    text: str

    def as_dict(self) -> dict[str, str]:
        return {"source_key": self.source_key, "title": self.title, "text": self.text}


@dataclass(frozen=True)
class SourceLayer:
    layer: str
    model: str
    units: tuple[SourceUnit, ...]
    fresh: bool = True

    @property
    def label(self) -> str:
        return SOURCE_LAYER_LABELS.get(self.layer, self.layer)

    @property
    def fingerprint(self) -> str:
        return source_fingerprint(self.model, self.layer, [u.as_dict() for u in self.units])


@dataclass(frozen=True)
class SourceOverview:
    model: str
    reference: str
    layers: tuple[SourceLayer, ...] = ()
    has_pending_proposal: bool = False

    @property
    def model_label(self) -> str:
        return OUTLINE_MODEL_LABELS.get(self.model, self.model)

    def layer(self, name: str) -> SourceLayer | None:
        return next((item for item in self.layers if item.layer == name), None)

    @property
    def default_layer(self) -> str:
        """Friss kidolgozott vázlat, egyébként a vázlatpontok."""
        developed = self.layer(SOURCE_LAYER_DEVELOPED)
        points = self.layer(SOURCE_LAYER_POINTS)
        if developed is not None and (developed.fresh or points is None):
            return SOURCE_LAYER_DEVELOPED
        if points is not None:
            return SOURCE_LAYER_POINTS
        return ""

    @property
    def needs_choice(self) -> bool:
        return len(self.layers) > 1


@dataclass(frozen=True)
class SourceComparison:
    """A munkapéldány forrásának összevetése a jelenlegi vázlattal."""

    status: str  # current | changed | model_changed | layer_missing | own (vázlat nélkül indult)
    changes: tuple[dict[str, str], ...] = field(default_factory=tuple)

    @property
    def is_current(self) -> bool:
        return self.status == "current"


def _s(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def source_fingerprint(model: str, layer: str, units: list[Mapping[str, Any]]) -> str:
    """A forrás lényegi tartalmának lenyomata (a munkapéldány nélkül)."""
    payload = [
        SOURCE_FINGERPRINT_VERSION,
        model,
        layer,
        [[_s(u.get("source_key")), _s(u.get("title")), _s(u.get("text"))] for u in units],
    ]
    raw = json.dumps(payload, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _str_list(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(item).strip() for item in raw if str(item).strip()]


def _movement_unit(index: int, movement: Mapping[str, Any]) -> SourceUnit:
    function = _s(movement.get("function"))
    title = _s(movement.get("title"))
    heading = " / ".join(part for part in (function, title) if part)
    lines: list[str] = []
    claim = _s(movement.get("main_claim"))
    if claim:
        lines.append(claim)
    lines.extend(_str_list(movement.get("development")))
    transition = _s(movement.get("transition_to_next"))
    if transition:
        lines.append(f"Átvezetés: {transition}")
    return SourceUnit(
        source_key=_s(movement.get("key")) or f"movement_{index}",
        title=heading or f"{index}. egység",
        text="\n".join(lines),
    )


def _unique_keys(units: list[SourceUnit]) -> tuple[SourceUnit, ...]:
    """Ismétlődő forráskulcs determinisztikus egyedivé tétele.

    A kidolgozott vázlat `key` mezőjének egyediségét a normalizálás nem
    garantálja; a munkapéldány és a változásjelzés viszont kulcs szerint
    párosít, ezért az ismétlődés `#2`, `#3` utótagot kap.
    """
    seen: dict[str, int] = {}
    out: list[SourceUnit] = []
    for unit in units:
        count = seen.get(unit.source_key, 0) + 1
        seen[unit.source_key] = count
        key = unit.source_key if count == 1 else f"{unit.source_key}#{count}"
        out.append(SourceUnit(source_key=key, title=unit.title, text=unit.text))
    return tuple(out)


def _seven_point_points(sw: Mapping[str, Any]) -> SourceLayer | None:
    arc = sw.get("arc") if isinstance(sw.get("arc"), Mapping) else {}
    units = []
    for key in _ARC_POINT_KEYS:
        point = arc.get(key) if isinstance(arc.get(key), Mapping) else {}
        text = _s(point.get("text"))
        if text:
            units.append(SourceUnit(source_key=key, title=ARC_POINT_TITLES[key], text=text))
    return SourceLayer(SOURCE_LAYER_POINTS, "seven_point", tuple(units)) if units else None


def _seven_point_developed_fresh(state: Mapping[str, Any], sw: Mapping[str, Any]) -> bool:
    """Ugyanaz a döntés, mint az Igehirdetési műhely frissességjelzése.

    Tárolt hash nélkül (régi projekt) nincs elég információ — ilyenkor a
    hamis „elavult” jelzés rosszabb a csendnél, ezért frissnek számít.
    """
    meta = sw.get("developed_outline_meta") if isinstance(sw.get("developed_outline_meta"), Mapping) else {}
    stored_hash = _s(meta.get("context_hash"))
    if not stored_hash:
        return True
    try:
        from sermon_workshop_developed_outline_ai import (
            build_developed_outline_context,
            is_blueprint_fresh,
        )

        probe = dict(state)  # sekély másolat: a segédek semmit se írjanak vissza
        context = build_developed_outline_context(probe)
        return bool(
            is_blueprint_fresh(probe)
            and context.context_hash
            and context.context_hash == stored_hash
        )
    except Exception:  # noqa: BLE001 — megjelenítési döntés, sose bukjon el
        return True


def _seven_point_developed(state: Mapping[str, Any], sw: Mapping[str, Any]) -> SourceLayer | None:
    outline = sw.get("developed_outline")
    if not developed_outline_has_content(outline):
        return None
    movements = normalize_developed_outline(outline)["movements"]
    units = _unique_keys([_movement_unit(i, m) for i, m in enumerate(movements, start=1)])
    return SourceLayer(
        SOURCE_LAYER_DEVELOPED,
        "seven_point",
        units,
        fresh=_seven_point_developed_fresh(state, sw),
    )


def _flexible_points(sw: Mapping[str, Any], model: str) -> list[dict[str, str]]:
    outlines = sw.get("flexible_outlines") if isinstance(sw.get("flexible_outlines"), Mapping) else {}
    points = outlines.get(model)
    return [p for p in points if isinstance(p, dict)] if isinstance(points, list) else []


def _flexible_points_layer(sw: Mapping[str, Any], model: str) -> SourceLayer | None:
    points = _flexible_points(sw, model)
    if not any(_s(p.get("text")) for p in points):
        return None
    units = _unique_keys([
        SourceUnit(source_key=_s(p.get("id")), title=_s(p.get("title")), text=_s(p.get("text")))
        for p in points
        if _s(p.get("title")) or _s(p.get("text"))
    ])
    return SourceLayer(SOURCE_LAYER_POINTS, model, units)


def _flexible_developed_layer(sw: Mapping[str, Any], model: str) -> SourceLayer | None:
    accepted = sw.get("flexible_developed_outlines")
    outline = accepted.get(model) if isinstance(accepted, Mapping) else None
    if not isinstance(outline, Mapping):
        return None
    raw_movements = outline.get("movements")
    if not isinstance(raw_movements, list):
        return None
    # Minden pont megmarad (a rugalmas vázlat 12-nél több egységből is
    # állhat) — ugyanaz a döntés, mint az Íróasztal-átadás
    # `preserve_all_movements` ága.
    movements = [normalize_developed_outline_movement(m) for m in raw_movements if isinstance(m, Mapping)]
    if not any(developed_outline_has_content({"movements": [m]}) for m in movements):
        return None
    units = _unique_keys([_movement_unit(i, m) for i, m in enumerate(movements, start=1)])
    try:
        from writing_desk_outline_handoff import _flexible_outline_preserves_points

        fresh = _flexible_outline_preserves_points(dict(outline), _flexible_points(sw, model))
    except Exception:  # noqa: BLE001
        fresh = True
    return SourceLayer(SOURCE_LAYER_DEVELOPED, model, units, fresh=bool(fresh))


def _has_pending_proposal(sw: Mapping[str, Any], model: str) -> bool:
    if model == "seven_point":
        return bool(sw.get("developed_outline_candidate") or sw.get("arc_candidate"))
    for kind in ("point_candidates", "refinement_candidates", "developed_candidates"):
        bucket = sw.get(f"flexible_{kind}")
        if isinstance(bucket, Mapping) and bucket.get(model):
            return True
    return False


def build_source_overview(state: Mapping[str, Any]) -> SourceOverview:
    """A jelenlegi vázlat felismert rétegei — írás és mellékhatás nélkül."""
    sw = normalize_sermon_workshop(state.get(SERMON_WORKSHOP_KEY))
    model = normalize_outline_model(sw.get("outline_model"))
    reference = _s(state.get("last_igehely")) or _s(state.get("igehely_input"))
    if model == "seven_point":
        candidates = (_seven_point_developed(state, sw), _seven_point_points(sw))
    else:
        candidates = (_flexible_developed_layer(sw, model), _flexible_points_layer(sw, model))
    layers = tuple(layer for layer in candidates if layer is not None and layer.units)
    return SourceOverview(
        model=model,
        reference=reference,
        layers=layers,
        has_pending_proposal=_has_pending_proposal(sw, model),
    )


def compare_copy_with_source(copy: Mapping[str, Any], overview: SourceOverview) -> SourceComparison:
    """Változásjelzés: a munkapéldány forrása és a mostani vázlat eltérései.

    Csak jelez és megmutat — automatikus összeolvasztás nincs.
    """
    source = normalize_source_snapshot(copy.get("source"))
    if not source["model"]:
        return SourceComparison("own")
    if source["model"] != overview.model:
        return SourceComparison("model_changed")
    current = overview.layer(source["layer"])
    if current is None:
        return SourceComparison("layer_missing")
    if current.fingerprint == source["fingerprint"]:
        return SourceComparison("current")

    old_units = original_source_units(source)
    new_units = [u.as_dict() for u in current.units]
    old_by_key = {u["source_key"]: u for u in old_units}
    new_by_key = {u["source_key"]: u for u in new_units}
    changes: list[dict[str, str]] = []
    for unit in new_units:
        before = old_by_key.get(unit["source_key"])
        if before is None:
            changes.append({"kind": "added", "title": unit["title"], "old": "", "new": unit["text"]})
            continue
        if before["title"] != unit["title"]:
            changes.append(
                {"kind": "retitled", "title": unit["title"], "old": before["title"], "new": unit["title"]}
            )
        if before["text"] != unit["text"]:
            changes.append(
                {"kind": "text_changed", "title": unit["title"], "old": before["text"], "new": unit["text"]}
            )
    for unit in old_units:
        if unit["source_key"] not in new_by_key:
            changes.append({"kind": "removed", "title": unit["title"], "old": unit["text"], "new": ""})
    old_order = [u["source_key"] for u in old_units if u["source_key"] in new_by_key]
    new_order = [u["source_key"] for u in new_units if u["source_key"] in old_by_key]
    if old_order != new_order:
        changes.append({"kind": "reordered", "title": "", "old": "", "new": ""})
    return SourceComparison("changed", tuple(changes))


__all__ = [
    "ARC_POINT_TITLES",
    "OUTLINE_MODEL_LABELS",
    "SOURCE_LAYER_LABELS",
    "SourceComparison",
    "SourceLayer",
    "SourceOverview",
    "SourceUnit",
    "build_source_overview",
    "compare_copy_with_source",
    "source_fingerprint",
]
