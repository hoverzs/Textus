"""Vágóasztal — a vázlat külön munkapéldányainak tartós adatmodellje.

Tiszta adatréteg (Streamlit nélkül), a `writing_desk_data` mintájára.

Alapelvek:
- A munkapéldány a forrásvázlat (Igehirdetési műhely) MÁSOLATA: a forrás
  innen sosem íródik, és a forrás későbbi változása sem írja át a
  munkapéldányt (egyirányú, gombnyomásra készülő pillanatkép).
- A `normalize_cutting_table(None)` eredménye determinisztikus (nincs benne
  időbélyeg vagy véletlen azonosító), így a mezőt még nem ismerő, régi
  projektek ujjlenyomata a betöltés után sem változik.
- Lapos, listás szerkezet: a projektmentés `_sanitize_value` szűrője 200
  listaelem / 200 kulcs / 12 szint felett szó nélkül vág — a korlátok ezért
  itt, láthatóan érvényesülnek (`MAX_*`), nem a mentéskor.
- Mezőnevek: egyik sem tartalmazhat tiltott kulcsrészletet (pl. `token`,
  `secret`), és nem egyezhet kizárt munkamenet-kulccsal, mert azt a
  projektmentés eldobná.
- Minden objektum saját, belső azonosítót kap a másoláskor; a forrás
  kulcsa (`source_key`) csak hivatkozás a különbségek megmutatásához.

A jelenetek, szövegrészek, motívumok, előfordulások és próbák listái a
2. fejlesztési fázis mezőit már most rögzítik, hogy a séma ne változzon
menet közben. A későbbi, opcionális MI-mentorálás csak olvasni fogja ezt
a szerkezetet (külön modulban), az adatréteg nem hív MI-t.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Callable, Iterable, Mapping, MutableMapping

CUTTING_TABLE_KEY = "cutting_table"
CUTTING_TABLE_SCHEMA_VERSION = 1

SOURCE_LAYER_POINTS = "points"
SOURCE_LAYER_DEVELOPED = "developed"
SOURCE_LAYERS: tuple[str, ...] = (SOURCE_LAYER_DEVELOPED, SOURCE_LAYER_POINTS)

SOURCE_MODELS: tuple[str, ...] = ("seven_point", "simple", "custom")

# Felső korlátok — mind a mentési szűrő 200-as listaküszöbe alatt.
MAX_COPIES = 10
MAX_UNITS = 40
MAX_SCENES = 120
MAX_SEGMENTS = 180
MAX_MOTIFS = 40
MAX_OCCURRENCES = 180
MAX_REHEARSALS = 60

# Választható eredetjelölések (csak a lelkésznek szólnak).
SEGMENT_ORIGINS: tuple[str, ...] = (
    "biblical",
    "inference",
    "imagined",
    "contemporary",
)
SEGMENT_ORIGIN_LABELS: dict[str, str] = {
    "biblical": "Bibliai részlet",
    "inference": "Következtetés",
    "imagined": "Elképzelt részlet",
    "contemporary": "Mai párhuzam",
}

REHEARSAL_SCOPES: tuple[str, ...] = ("scene", "full")


def _as_str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _as_bool(value: Any) -> bool:
    return value if isinstance(value, bool) else False


def get_default_cutting_table() -> dict[str, Any]:
    """Üres Vágóasztal — determinisztikus, időbélyeg és azonosító nélkül."""
    return {
        "schema_version": CUTTING_TABLE_SCHEMA_VERSION,
        "active_copy_id": "",
        "copies": [],
    }


# ---------------------------------------------------------------------------
# Normalizálás
# ---------------------------------------------------------------------------


def _repair_id(raw: Any, *, kind: str, index: int, used: set[str], reserved: set[str]) -> str:
    """Hiányzó / ismétlődő azonosító determinisztikus javítása.

    Ugyanaz a minta, mint a `normalize_flexible_outlines`-ban: a javított
    azonosító a pozícióból képződik, így az ujjlenyomat két normalizálás
    között stabil marad, és mentés után tartóssá válik.
    """
    item_id = _as_str(raw).strip()
    if not item_id or item_id in used:
        item_id = f"recovered_{kind}_{index}"
        while item_id in used or item_id in reserved:
            item_id += "_"
    used.add(item_id)
    return item_id


def _normalize_records(
    raw: Any,
    *,
    kind: str,
    limit: int,
    build: Callable[[Mapping[str, Any]], dict[str, Any]],
) -> list[dict[str, Any]]:
    items = raw if isinstance(raw, list) else []
    dicts = [item for item in items if isinstance(item, Mapping)]
    reserved = {_as_str(item.get("id")).strip() for item in dicts}
    used: set[str] = set()
    out: list[dict[str, Any]] = []
    for index, item in enumerate(dicts):
        if len(out) >= limit:
            break
        record = {"id": _repair_id(item.get("id"), kind=kind, index=index, used=used, reserved=reserved)}
        record.update(build(item))
        out.append(record)
    return out


def _normalize_source_unit(raw: Any) -> dict[str, str] | None:
    if not isinstance(raw, Mapping):
        return None
    return {
        "source_key": _as_str(raw.get("source_key")),
        "title": _as_str(raw.get("title")),
        "text": _as_str(raw.get("text")),
    }


def normalize_source_snapshot(raw: Any) -> dict[str, Any]:
    """A másoláskor rögzített, változatlan forrás (modell, réteg, egységek)."""
    data = raw if isinstance(raw, Mapping) else {}
    model = _as_str(data.get("model"))
    layer = _as_str(data.get("layer"))
    units_raw = data.get("units") if isinstance(data.get("units"), list) else []
    units = [u for u in (_normalize_source_unit(item) for item in units_raw) if u is not None]
    return {
        "model": model if model in SOURCE_MODELS else "",
        "layer": layer if layer in SOURCE_LAYERS else "",
        "fingerprint": _as_str(data.get("fingerprint")),
        "reference": _as_str(data.get("reference")),
        "units": units[:MAX_UNITS],
    }


def _unit_fields(item: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "source_key": _as_str(item.get("source_key")),
        "working_title": _as_str(item.get("working_title")),
    }


def _scene_fields(item: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "unit_id": _as_str(item.get("unit_id")),
        "title": _as_str(item.get("title")),
    }


def _segment_fields(item: Mapping[str, Any]) -> dict[str, Any]:
    origin = _as_str(item.get("origin"))
    include = item.get("include")
    return {
        "scene_id": _as_str(item.get("scene_id")),
        "text": _as_str(item.get("text")),
        # Alapból a kéziratba kerül — csak kifejezett kikapcsolás hagyja ki.
        "include": include if isinstance(include, bool) else True,
        "is_image": _as_bool(item.get("is_image")),
        "origin": origin if origin in SEGMENT_ORIGINS else "",
        "source_note": _as_str(item.get("source_note")),
        "private_note": _as_str(item.get("private_note")),
        "turn": _as_bool(item.get("turn")),
        "gospel": _as_bool(item.get("gospel")),
    }


def _motif_fields(item: Mapping[str, Any]) -> dict[str, Any]:
    return {"name": _as_str(item.get("name"))}


def _occurrence_fields(item: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "motif_id": _as_str(item.get("motif_id")),
        "unit_id": _as_str(item.get("unit_id")),
        "scene_id": _as_str(item.get("scene_id")),
        "appearance": _as_str(item.get("appearance")),
        "meaning": _as_str(item.get("meaning")),
    }


def _rehearsal_fields(item: Mapping[str, Any]) -> dict[str, Any]:
    scope = _as_str(item.get("scope"))
    return {
        "created_at": _as_str(item.get("created_at")),
        "scope": scope if scope in REHEARSAL_SCOPES else "full",
        "scene_id": _as_str(item.get("scene_id")),
        "own_impression": _as_str(item.get("own_impression")),
        "listener_feedback": _as_str(item.get("listener_feedback")),
    }


def normalize_working_copy(raw: Any, *, index: int = 0) -> dict[str, Any]:
    data = raw if isinstance(raw, Mapping) else {}
    return {
        "id": _as_str(data.get("id")).strip() or f"recovered_copy_{index}",
        "created_at": _as_str(data.get("created_at")),
        "source": normalize_source_snapshot(data.get("source")),
        "units": _normalize_records(data.get("units"), kind="unit", limit=MAX_UNITS, build=_unit_fields),
        "scenes": _normalize_records(data.get("scenes"), kind="scene", limit=MAX_SCENES, build=_scene_fields),
        "segments": _normalize_records(
            data.get("segments"), kind="segment", limit=MAX_SEGMENTS, build=_segment_fields
        ),
        "motifs": _normalize_records(data.get("motifs"), kind="motif", limit=MAX_MOTIFS, build=_motif_fields),
        "occurrences": _normalize_records(
            data.get("occurrences"), kind="occurrence", limit=MAX_OCCURRENCES, build=_occurrence_fields
        ),
        "rehearsals": _normalize_records(
            data.get("rehearsals"), kind="rehearsal", limit=MAX_REHEARSALS, build=_rehearsal_fields
        ),
    }


def normalize_cutting_table(raw: Any) -> dict[str, Any]:
    """Bármilyen bemenetből érvényes Vágóasztal-adat. Idempotens."""
    base = get_default_cutting_table()
    if not isinstance(raw, Mapping):
        return base
    copies_raw = raw.get("copies") if isinstance(raw.get("copies"), list) else []
    copies: list[dict[str, Any]] = []
    used: set[str] = set()
    for index, item in enumerate(c for c in copies_raw if isinstance(c, Mapping)):
        if len(copies) >= MAX_COPIES:
            break
        copy = normalize_working_copy(item, index=index)
        while copy["id"] in used:
            copy["id"] += "_"
        used.add(copy["id"])
        copies.append(copy)
    active = _as_str(raw.get("active_copy_id"))
    if active not in used:
        active = copies[-1]["id"] if copies else ""
    base["active_copy_id"] = active
    base["copies"] = copies
    return base


def ensure_cutting_table_state(session_state: MutableMapping[str, Any]) -> dict[str, Any]:
    """Érvényes Vágóasztal-adat a munkamenetben.

    Hiányzó mezőnél a determinisztikus alapérték kerül be — ez a projekt
    tartalmi ujjlenyomatát nem változtatja meg.
    """
    normalized = normalize_cutting_table(session_state.get(CUTTING_TABLE_KEY))
    session_state[CUTTING_TABLE_KEY] = normalized
    return normalized


def cutting_table_has_content(raw: Any) -> bool:
    return bool(normalize_cutting_table(raw)["copies"])


# ---------------------------------------------------------------------------
# Munkapéldányok
# ---------------------------------------------------------------------------


def active_working_copy(table: Mapping[str, Any]) -> dict[str, Any] | None:
    active = _as_str(table.get("active_copy_id"))
    copies = table.get("copies") if isinstance(table.get("copies"), list) else []
    return next((c for c in copies if isinstance(c, dict) and c.get("id") == active), None)


def can_create_working_copy(table: Mapping[str, Any]) -> bool:
    copies = table.get("copies") if isinstance(table.get("copies"), list) else []
    return len(copies) < MAX_COPIES


def create_working_copy(
    session_state: MutableMapping[str, Any],
    *,
    model: str,
    layer: str,
    fingerprint: str,
    reference: str,
    units: Iterable[Mapping[str, Any]],
    now: datetime | None = None,
    id_factory: Callable[[], str] | None = None,
) -> dict[str, Any]:
    """Új munkapéldány a megadott forrásegységekből; ez lesz az aktív.

    A korábbi példányok érintetlenül megmaradnak. A forrásegységek szövege
    és címe a `source` alá másolódik (csak olvasható eredeti), a munka-
    egységek saját belső azonosítót és szerkeszthető munkacímet kapnak.
    """
    if model not in SOURCE_MODELS:
        raise ValueError("Ismeretlen vázlatmodell")
    if layer not in SOURCE_LAYERS:
        raise ValueError("Ismeretlen vázlatréteg")
    new_id = id_factory or (lambda: str(uuid.uuid4()))
    table = ensure_cutting_table_state(session_state)
    if not can_create_working_copy(table):
        raise ValueError("Elérted a munkapéldányok felső korlátját")
    source_units = [u for u in (_normalize_source_unit(item) for item in units) if u is not None]
    if not source_units:
        raise ValueError("Üres vázlatból nem készül munkapéldány")
    if len(source_units) > MAX_UNITS:
        raise ValueError("A vázlat túl sok egységből áll a Vágóasztalhoz")
    copy = {
        "id": new_id(),
        "created_at": (now or datetime.now()).isoformat(timespec="seconds"),
        "source": {
            "model": model,
            "layer": layer,
            "fingerprint": fingerprint,
            "reference": reference,
            "units": source_units,
        },
        "units": [
            {
                "id": new_id(),
                "source_key": unit["source_key"],
                "working_title": unit["title"],
            }
            for unit in source_units
        ],
        "scenes": [],
        "segments": [],
        "motifs": [],
        "occurrences": [],
        "rehearsals": [],
    }
    table["copies"].append(copy)
    table["active_copy_id"] = copy["id"]
    return copy


def set_active_working_copy(session_state: MutableMapping[str, Any], copy_id: str) -> None:
    table = ensure_cutting_table_state(session_state)
    if not any(c["id"] == copy_id for c in table["copies"]):
        raise ValueError("Ismeretlen munkapéldány")
    table["active_copy_id"] = copy_id


__all__ = [
    "CUTTING_TABLE_KEY",
    "CUTTING_TABLE_SCHEMA_VERSION",
    "MAX_COPIES",
    "MAX_UNITS",
    "SEGMENT_ORIGINS",
    "SEGMENT_ORIGIN_LABELS",
    "SOURCE_LAYERS",
    "SOURCE_LAYER_DEVELOPED",
    "SOURCE_LAYER_POINTS",
    "active_working_copy",
    "can_create_working_copy",
    "create_working_copy",
    "cutting_table_has_content",
    "ensure_cutting_table_state",
    "get_default_cutting_table",
    "normalize_cutting_table",
    "normalize_source_snapshot",
    "normalize_working_copy",
    "set_active_working_copy",
]
