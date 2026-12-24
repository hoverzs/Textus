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
- Az „Amit szeretnék elmondani” szövege a `source.units` listában él,
  `thought:<kártyaazonosító>` kulccsal (`unit_thought`). Szándékosan nem új
  mező: egy korábbi kiadás az ismeretlen mezőt mentéskor eldobná, ezt a
  bejegyzést viszont megőrzi. Bejegyzés nélkül az eredeti vázlatszöveg él.

A jelenetek, szövegrészek, motívumok, előfordulások és próbák listái a
2. fejlesztési fázis mezőit már most rögzítik, hogy a séma ne változzon
menet közben. A későbbi, opcionális MI-mentorálás csak olvasni fogja ezt
a szerkezetet (külön modulban), az adatréteg nem hív MI-t.
"""

from __future__ import annotations

import json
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

# Az „Amit szeretnék elmondani” bejegyzéseinek kulcsa a `source.units`-ban.
THOUGHT_PREFIX = "thought:"
# A 2026-12-23-i kiadás a `source.units` listát MAX_UNITS elemnél levágja. Ami
# nem fér bele, az csomagban áll: a lista végén egy-egy `packed:` bejegyzés
# szövege több bejegyzést hordoz JSON-ként. A méret a projektmentés
# szöveghatára (100 000 karakter) alatt marad.
PACKED_PREFIX = "packed:"
MAX_PACKED_CHARS = 90_000
PACKED_TITLE = "További szövegek (a Vágóasztal újabb változata mutatja)"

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

# Dramaturgiai szerepek (2.5): választható, nem kötelező, nincs előírt
# sorrendjük. A Fordulat és az Örömhír jelöléstől függetlenek.
DRAMATIC_ROLE_LABELS: dict[str, str] = {
    "attunement": "Ráhangolás",
    "question": "Kérdésfelvetés",
    "tension": "Feszültségteremtés",
    "unfolding": "Kibontás",
    "deepening": "Elmélyülés",
    "confrontation": "Szembesítés",
    "recognition": "Felismerés",
    "climax": "Csúcspont",
    "resolution": "Feloldás",
    "application": "Alkalmazás",
    "outlook": "Kitekintés",
    "closing": "Lezárás",
    "custom": "Egyéni",
}
DRAMATIC_ROLES: tuple[str, ...] = tuple(DRAMATIC_ROLE_LABELS)
CUSTOM_ROLE = "custom"
# 0 = megadatlan; 1–5 a kézzel adott feszültségérték.
TENSION_LEVELS: tuple[int, ...] = (1, 2, 3, 4, 5)

# Motívum-előfordulás kézi minősítése (2.5). Automatikus jelölés csak a
# „Megjelenik” és a „Visszatér”; jelentésváltozást a rendszer nem talál ki.
MOTIF_DEVELOPMENT_LABELS: dict[str, str] = {
    "deepens": "Elmélyül",
    "reinterpreted": "Átértelmeződik",
    "fulfilled": "Beteljesedik",
}
MOTIF_DEVELOPMENTS: tuple[str, ...] = tuple(MOTIF_DEVELOPMENT_LABELS)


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


def is_thought_key(key: Any) -> bool:
    return _as_str(key).startswith(THOUGHT_PREFIX)


def _unpack(units: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """A tárolt bejegyzések, a csomagok tartalmával együtt. Az olvashatatlan
    csomag változatlanul megmarad."""
    out: list[dict[str, str]] = []
    for unit in units:
        inner: list[dict[str, str]] = []
        if _as_str(unit.get("source_key")).startswith(PACKED_PREFIX):
            try:
                items = json.loads(unit["text"])
            except (ValueError, RecursionError):
                items = None
            if isinstance(items, list):
                inner = [u for u in map(_normalize_source_unit, items) if u is not None]
        out.extend(inner or [dict(unit)])
    return out


def _pack(entries: list[dict[str, str]]) -> list[dict[str, str]]:
    """Legfeljebb MAX_UNITS bejegyzés; a többlet a lista végéről csomagba kerül."""
    if len(entries) <= MAX_UNITS:
        return entries
    texts = [json.dumps(entry, ensure_ascii=False) for entry in entries]
    small = [i for i, text in enumerate(texts) if len(text) + 2 <= MAX_PACKED_CHARS]
    for count in range(1, MAX_UNITS + 1):
        chosen = small[-(len(entries) - MAX_UNITS + count) :]
        groups: list[list[str]] = []
        size = MAX_PACKED_CHARS
        for index in chosen:
            size += len(texts[index]) + 2
            if size > MAX_PACKED_CHARS:
                groups.append([])
                size = len(texts[index]) + 2
            groups[-1].append(texts[index])
        packed = set(chosen)
        if len(entries) - len(packed) + len(groups) <= MAX_UNITS:
            return [e for i, e in enumerate(entries) if i not in packed] + [
                {"source_key": f"{PACKED_PREFIX}{n}", "title": PACKED_TITLE, "text": f"[{', '.join(group)}]"}
                for n, group in enumerate(groups, start=1)
            ]
    return entries


def source_entries(source: Mapping[str, Any]) -> list[dict[str, str]]:
    """Az eredeti vázlategységek és a saját gondolatok, kicsomagolva."""
    units = source.get("units")
    return _unpack(units) if isinstance(units, list) else []


def original_source_units(source: Mapping[str, Any]) -> list[dict[str, str]]:
    """A vázlatból másolt, változatlan egységek (a saját gondolatok nélkül)."""
    return [u for u in source_entries(source) if not is_thought_key(u.get("source_key"))]


def normalize_source_snapshot(raw: Any) -> dict[str, Any]:
    """A másoláskor rögzített forrás (modell, réteg, egységek), utána a
    kártyák saját gondolatai (`thought:` kulcsok)."""
    data = raw if isinstance(raw, Mapping) else {}
    model = _as_str(data.get("model"))
    layer = _as_str(data.get("layer"))
    units_raw = data.get("units") if isinstance(data.get("units"), list) else []
    units = _unpack(u for u in map(_normalize_source_unit, units_raw) if u is not None)
    originals = [u for u in units if not is_thought_key(u["source_key"])]
    thoughts = [u for u in units if is_thought_key(u["source_key"])]
    return {
        "model": model if model in SOURCE_MODELS else "",
        "layer": layer if layer in SOURCE_LAYERS else "",
        "fingerprint": _as_str(data.get("fingerprint")),
        "reference": _as_str(data.get("reference")),
        "units": _pack(originals[:MAX_UNITS] + thoughts[:MAX_UNITS]),
    }


def _tension(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value if value in TENSION_LEVELS else 0


def _unit_fields(item: Mapping[str, Any]) -> dict[str, Any]:
    # Igehely, kulcsmondat és fő motívum (2.5): opcionális kártyaadatok.
    # A fő motívum azonosítóval hivatkozik, így az átnevezés mindenhol érvényes.
    return {
        "source_key": _as_str(item.get("source_key")),
        "working_title": _as_str(item.get("working_title")),
        "passage": _as_str(item.get("passage")),
        "key_sentence": _as_str(item.get("key_sentence")),
        "main_motif_id": _as_str(item.get("main_motif_id")),
    }


def _scene_fields(item: Mapping[str, Any]) -> dict[str, Any]:
    role = _as_str(item.get("role"))
    # A nézőpont, az érzékelhető részlet és a jegyzet opcionális, belső
    # munkajegyzet — sosem kerül az elmondásra szánt szövegbe.
    return {
        "unit_id": _as_str(item.get("unit_id")),
        "title": _as_str(item.get("title")),
        "perspective": _as_str(item.get("perspective")),
        "sensory_detail": _as_str(item.get("sensory_detail")),
        "note": _as_str(item.get("note")),
        "tension": _tension(item.get("tension")),
        "role": role if role in DRAMATIC_ROLES else "",
        "role_custom": _as_str(item.get("role_custom")),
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
    development = _as_str(item.get("development"))
    return {
        "motif_id": _as_str(item.get("motif_id")),
        "unit_id": _as_str(item.get("unit_id")),
        "scene_id": _as_str(item.get("scene_id")),
        "appearance": _as_str(item.get("appearance")),
        "meaning": _as_str(item.get("meaning")),
        "development": development if development in MOTIF_DEVELOPMENTS else "",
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
    copy = {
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
    # Törölt motívumra mutató fő motívum ne maradjon árván.
    motif_ids = {m["id"] for m in copy["motifs"]}
    for unit in copy["units"]:
        if unit["main_motif_id"] not in motif_ids:
            unit["main_motif_id"] = ""
    return copy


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


def _new_unit(unit_id: str, source_key: str, title: str) -> dict[str, Any]:
    return {
        "id": unit_id,
        "source_key": source_key,
        "working_title": title,
        "passage": "",
        "key_sentence": "",
        "main_motif_id": "",
    }


def _checked_source_units(units: Iterable[Mapping[str, Any]], *, taken: int = 0) -> list[dict[str, str]]:
    source_units = [u for u in (_normalize_source_unit(item) for item in units) if u is not None]
    if not source_units:
        raise ValueError("Üres vázlatból nem készül munkapéldány")
    if len(source_units) + taken > MAX_UNITS:
        raise ValueError("A vázlat túl sok egységből áll a Vágóasztalhoz")
    return source_units


def draft_working_copy(
    *,
    model: str = "",
    layer: str = "",
    fingerprint: str = "",
    reference: str = "",
    units: Iterable[Mapping[str, Any]] = (),
    id_factory: Callable[[], str] | None = None,
) -> dict[str, Any]:
    """Még el nem mentett munkapéldány; semmit nem ír sehová.

    Vázlat nélkül (üres `model`) egyetlen üres, saját kártyával indul.
    Az azonosítók véglegesek, így a mentéskor (`store_working_copy`) a
    felület mezői ugyanazok maradnak.
    """
    new_id = id_factory or _new_id
    copy: dict[str, Any] = {
        "id": new_id(),
        "created_at": "",
        "source": {
            "model": model,
            "layer": layer,
            "fingerprint": fingerprint,
            "reference": reference,
            "units": [],
        },
        "units": [],
        "scenes": [],
        "segments": [],
        "motifs": [],
        "occurrences": [],
        "rehearsals": [],
    }
    if not model:
        unit_id = new_id()
        copy["units"].append(_new_unit(unit_id, THOUGHT_PREFIX + unit_id, ""))
        return copy
    if model not in SOURCE_MODELS:
        raise ValueError("Ismeretlen vázlatmodell")
    if layer not in SOURCE_LAYERS:
        raise ValueError("Ismeretlen vázlatréteg")
    copy["source"]["units"] = _checked_source_units(units)
    copy["units"] = [_new_unit(new_id(), u["source_key"], u["title"]) for u in copy["source"]["units"]]
    return copy


def store_working_copy(
    session_state: MutableMapping[str, Any], copy: Mapping[str, Any], *, now: datetime | None = None
) -> dict[str, Any]:
    """Az elkészített munkapéldány mentése; ez lesz az aktív. A korábbi
    példányok érintetlenül megmaradnak."""
    table = ensure_cutting_table_state(session_state)
    if not can_create_working_copy(table):
        raise ValueError("Elérted a munkapéldányok felső korlátját")
    stored = normalize_working_copy(copy)
    stored["created_at"] = (now or datetime.now()).isoformat(timespec="seconds")
    table["copies"].append(stored)
    table["active_copy_id"] = stored["id"]
    return stored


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
    copy = draft_working_copy(
        model=model, layer=layer, fingerprint=fingerprint, reference=reference, units=units, id_factory=id_factory
    )
    return store_working_copy(session_state, copy, now=now)


def set_active_working_copy(session_state: MutableMapping[str, Any], copy_id: str) -> None:
    table = ensure_cutting_table_state(session_state)
    if not any(c["id"] == copy_id for c in table["copies"]):
        raise ValueError("Ismeretlen munkapéldány")
    table["active_copy_id"] = copy_id


# ---------------------------------------------------------------------------
# Szerkesztés (2. fázis) — minden művelet egy munkapéldányon belül
# ---------------------------------------------------------------------------

# Szöveghossz-korlátok: jóval a mentési szűrő 100 000 karakteres vágása
# alatt. A felület `max_chars`-szal előre jelzi őket; a műveletek a korlát
# fölötti bemenetet elutasítják, sosem vágják le csendben.
MAX_TITLE_CHARS = 200
MAX_SEGMENT_CHARS = 4000
MAX_NOTE_CHARS = 2000
MAX_PASSAGE_CHARS = 120
MAX_KEY_SENTENCE_CHARS = 300
MAX_ROLE_CHARS = 80

# A tartós Vágóasztal-adat ajánlott felső mérete (bájt, JSON). A projekt
# munkamenet-fájlja 2 MB-ig tölthető vissza; e fölött figyelmeztetünk.
SOFT_MAX_TABLE_BYTES = 600_000

_SCENE_TEXT_FIELDS: dict[str, int] = {
    "title": MAX_TITLE_CHARS,
    "perspective": MAX_NOTE_CHARS,
    "sensory_detail": MAX_NOTE_CHARS,
    "note": MAX_NOTE_CHARS,
}
_SEGMENT_TEXT_FIELDS: dict[str, int] = {
    "text": MAX_SEGMENT_CHARS,
    "source_note": MAX_NOTE_CHARS,
    "private_note": MAX_NOTE_CHARS,
}
_SEGMENT_BOOL_FIELDS: tuple[str, ...] = ("include", "is_image", "turn", "gospel")
_OCCURRENCE_TEXT_FIELDS: dict[str, int] = {
    "appearance": MAX_NOTE_CHARS,
    "meaning": MAX_NOTE_CHARS,
}


class CuttingTableLimitError(ValueError):
    """Mentési korlát elérése — a felület ezt az üzenetet mutatja meg."""


def _new_id() -> str:
    return str(uuid.uuid4())


def _working_copy(session_state: MutableMapping[str, Any], copy_id: str) -> dict[str, Any]:
    table = ensure_cutting_table_state(session_state)
    copy = next((c for c in table["copies"] if c["id"] == copy_id), None)
    if copy is None:
        raise ValueError("Ismeretlen munkapéldány")
    return copy


def _find(items: list[dict[str, Any]], item_id: str, what: str) -> dict[str, Any]:
    item = next((i for i in items if i["id"] == item_id), None)
    if item is None:
        raise ValueError(f"Ismeretlen {what}")
    return item


def _checked_text(value: Any, limit: int, label: str) -> str:
    text = _as_str(value)
    if len(text) > limit:
        raise CuttingTableLimitError(
            f"{label}: legfeljebb {limit} karakter menthető ({len(text)} karakter)."
        )
    return text


def _ensure_room(items: list[Any], limit: int, label: str) -> None:
    if len(items) >= limit:
        raise CuttingTableLimitError(
            f"Elérted a(z) {label} felső korlátját ({limit}). Újat csak egy "
            "meglévő törlése után vehetsz fel — így semmi nem vész el mentéskor."
        )


def _move_within(items: list[dict[str, Any]], item_id: str, offset: int, group_field: str | None) -> bool:
    """Egy elem cseréje a csoportján belüli előző / következő elemmel."""
    if offset not in (-1, 1):
        raise ValueError("Egy hellyel mozgatható")
    index = next((i for i, item in enumerate(items) if item["id"] == item_id), None)
    if index is None:
        raise ValueError("Ismeretlen elem")
    group = items[index].get(group_field) if group_field else None
    step = range(index + offset, len(items) if offset > 0 else -1, offset)
    for target in step:
        if group_field is None or items[target].get(group_field) == group:
            items[index], items[target] = items[target], items[index]
            return True
    return False


# --- vázlatpontok (munkaegységek) -------------------------------------------


_UNIT_TEXT_FIELDS: dict[str, tuple[int, str]] = {
    "working_title": (MAX_TITLE_CHARS, "Munkacím"),
    "passage": (MAX_PASSAGE_CHARS, "Igehely"),
    "key_sentence": (MAX_KEY_SENTENCE_CHARS, "Kulcsmondat"),
}


def rename_unit(session_state: MutableMapping[str, Any], copy_id: str, unit_id: str, title: str) -> None:
    update_unit(session_state, copy_id, unit_id, working_title=title)


def update_unit(session_state: MutableMapping[str, Any], copy_id: str, unit_id: str, **fields: Any) -> None:
    copy = _working_copy(session_state, copy_id)
    unit = _find(copy["units"], unit_id, "vázlatpont")
    changes: dict[str, Any] = {}
    for name, value in fields.items():
        if name in _UNIT_TEXT_FIELDS:
            limit, label = _UNIT_TEXT_FIELDS[name]
            changes[name] = _checked_text(value, limit, label)
        elif name == "main_motif_id":
            motif_id = _as_str(value)
            if motif_id:
                _find(copy["motifs"], motif_id, "motívum")
            changes[name] = motif_id
        else:
            raise ValueError(f"Nem szerkeszthető mező: {name}")
    unit.update(changes)


def move_unit(session_state: MutableMapping[str, Any], copy_id: str, unit_id: str, offset: int) -> bool:
    return _move_within(_working_copy(session_state, copy_id)["units"], unit_id, offset, None)


def add_unit(
    session_state: MutableMapping[str, Any], copy_id: str, *, id_factory: Callable[[], str] | None = None
) -> str:
    """Új, saját kártya a sor végén (vázlat nélkül is)."""
    copy = _working_copy(session_state, copy_id)
    _ensure_room(copy["units"], MAX_UNITS, "kártyák")
    unit_id = (id_factory or _new_id)()
    copy["units"].append(_new_unit(unit_id, THOUGHT_PREFIX + unit_id, ""))
    return unit_id


def delete_unit(session_state: MutableMapping[str, Any], copy_id: str, unit_id: str) -> None:
    """Kártya törlése minden szövegével. A vázlatból másolt eredeti a
    pillanatképben megmarad; az utolsó kártya nem törölhető."""
    copy = _working_copy(session_state, copy_id)
    _find(copy["units"], unit_id, "kártya")
    if len(copy["units"]) == 1:
        raise ValueError("Az utolsó kártya nem törölhető")
    scene_ids = {s["id"] for s in copy["scenes"] if s["unit_id"] == unit_id}
    copy["units"][:] = [u for u in copy["units"] if u["id"] != unit_id]
    copy["scenes"][:] = [s for s in copy["scenes"] if s["unit_id"] != unit_id]
    copy["segments"][:] = [g for g in copy["segments"] if g["scene_id"] not in scene_ids]
    copy["occurrences"][:] = [o for o in copy["occurrences"] if o["unit_id"] != unit_id]
    _put_thought(copy, unit_id, None)


def append_source_units(
    session_state: MutableMapping[str, Any],
    copy_id: str,
    *,
    model: str,
    layer: str,
    fingerprint: str,
    units: Iterable[Mapping[str, Any]],
    id_factory: Callable[[], str] | None = None,
) -> None:
    """Egy vázlat nélkül indult munkapéldány végére felveszi a közben elkészült
    vázlat pontjait. A meglévő kártyák változatlanok."""
    copy = _working_copy(session_state, copy_id)
    if copy["source"]["model"]:
        raise ValueError("Ez a munkapéldány már vázlatból készült")
    if model not in SOURCE_MODELS or layer not in SOURCE_LAYERS:
        raise ValueError("Ismeretlen vázlat")
    new_units = _checked_source_units(units, taken=len(copy["units"]))
    new_id = id_factory or _new_id
    copy["source"].update({"model": model, "layer": layer, "fingerprint": fingerprint})
    copy["source"]["units"] = _pack(new_units + source_entries(copy["source"]))
    copy["units"].extend(_new_unit(new_id(), u["source_key"], u["title"]) for u in new_units)


# --- „Amit szeretnék elmondani” ------------------------------------------------


def _put_thought(copy: dict[str, Any], unit_id: str, entry: dict[str, str] | None) -> None:
    """A kártya saját gondolatának cseréje; None esetén törlése."""
    key = THOUGHT_PREFIX + unit_id
    kept = [u for u in source_entries(copy["source"]) if u["source_key"] != key]
    copy["source"]["units"] = _pack(kept + ([entry] if entry else []))


def original_text(copy: Mapping[str, Any], unit: Mapping[str, Any]) -> str:
    """A kártya eredeti vázlatszövege; saját kártyánál üres."""
    key = unit.get("source_key")
    if is_thought_key(key):
        return ""
    return next((u["text"] for u in original_source_units(copy.get("source", {})) if u["source_key"] == key), "")


def unit_thought(copy: Mapping[str, Any], unit: Mapping[str, Any]) -> str:
    """Az „Amit szeretnék elmondani” szövege: a saját változat, ennek
    hiányában az eredeti vázlatszöveg."""
    key = THOUGHT_PREFIX + str(unit.get("id"))
    for entry in source_entries(copy.get("source", {})):
        if entry.get("source_key") == key:
            return entry["text"]
    return original_text(copy, unit)


def set_unit_thought(session_state: MutableMapping[str, Any], copy_id: str, unit_id: str, text: Any) -> None:
    copy = _working_copy(session_state, copy_id)
    unit = _find(copy["units"], unit_id, "kártya")
    original = original_text(copy, unit)
    clean = _checked_text(text, max(MAX_SEGMENT_CHARS, len(original)), "Gondolat")
    entry = {"source_key": THOUGHT_PREFIX + unit_id, "title": _as_str(unit.get("working_title")), "text": clean}
    _put_thought(copy, unit_id, entry if clean != original else None)


# --- egy kártya egy szövege -----------------------------------------------------
#
# Új kártyán a jelenet és a részlet a háttérben él: az első íráskor készül
# egy-egy belőlük. A korábbi, több részletből álló kártyák változatlanok.


def ensure_unit_segment(
    session_state: MutableMapping[str, Any],
    copy_id: str,
    unit_id: str,
    *,
    id_factory: Callable[[], str] | None = None,
) -> tuple[str, str]:
    """A kártya első jelenetének és részletének azonosítója; ha nincs, készül."""
    copy = _working_copy(session_state, copy_id)
    _find(copy["units"], unit_id, "kártya")
    scene = primary_scene(copy, unit_id)
    scene_id = scene["id"] if scene else add_scene(session_state, copy_id, unit_id, id_factory=id_factory)
    segments = segments_for_scene(_working_copy(session_state, copy_id), scene_id)
    segment_id = segments[0]["id"] if segments else add_segment(session_state, copy_id, scene_id, id_factory=id_factory)
    return scene_id, segment_id


def update_unit_segment(session_state: MutableMapping[str, Any], copy_id: str, unit_id: str, **fields: Any) -> None:
    """A kártya (első) szövegének vagy jelölésének módosítása."""
    if "text" in fields:
        _checked_text(fields["text"], MAX_SEGMENT_CHARS, "Szöveg")  # hiba előtt ne készüljön üres részlet
    _scene_id, segment_id = ensure_unit_segment(session_state, copy_id, unit_id)
    update_segment(session_state, copy_id, segment_id, **fields)


def update_unit_scene(session_state: MutableMapping[str, Any], copy_id: str, unit_id: str, **fields: Any) -> None:
    """A kártya (első) jelenetének saját jegyzete, feszültsége, szerepe."""
    scene_id, _segment_id = ensure_unit_segment(session_state, copy_id, unit_id)
    update_scene(session_state, copy_id, scene_id, **fields)


# --- visszavonás ------------------------------------------------------------------


def restore_working_copy(session_state: MutableMapping[str, Any], snapshot: Mapping[str, Any]) -> bool:
    """Egy korábbi pillanatkép visszaállítása ugyanabba a munkapéldányba."""
    table = ensure_cutting_table_state(session_state)
    for index, copy in enumerate(table["copies"]):
        if copy["id"] == snapshot.get("id"):
            table["copies"][index] = normalize_working_copy(snapshot)
            return True
    return False


# --- jelenetek -----------------------------------------------------------------


def add_scene(
    session_state: MutableMapping[str, Any],
    copy_id: str,
    unit_id: str,
    *,
    title: str = "",
    id_factory: Callable[[], str] | None = None,
) -> str:
    """Új jelenet a vázlatpont alá, egy üres „Így mondanám el” részlettel."""
    new_id = id_factory or _new_id
    copy = _working_copy(session_state, copy_id)
    _find(copy["units"], unit_id, "vázlatpont")
    _ensure_room(copy["scenes"], MAX_SCENES, "jelenetek")
    _ensure_room(copy["segments"], MAX_SEGMENTS, "szövegrészek")
    scene = {
        "id": new_id(),
        "unit_id": unit_id,
        "title": _checked_text(title, MAX_TITLE_CHARS, "Jelenetcím"),
        "perspective": "",
        "sensory_detail": "",
        "note": "",
        "tension": 0,
        "role": "",
        "role_custom": "",
    }
    # A vázlatpont utolsó jelenete után kerül, a teljes sorrendben is.
    insert_at = len(copy["scenes"])
    for index, existing in enumerate(copy["scenes"]):
        if existing["unit_id"] == unit_id:
            insert_at = index + 1
    copy["scenes"].insert(insert_at, scene)
    copy["segments"].append(_empty_segment(new_id(), scene["id"]))
    return scene["id"]


def update_scene(session_state: MutableMapping[str, Any], copy_id: str, scene_id: str, **fields: Any) -> None:
    scene = _find(_working_copy(session_state, copy_id)["scenes"], scene_id, "jelenet")
    changes: dict[str, Any] = {}
    for name, value in fields.items():
        if name in _SCENE_TEXT_FIELDS:
            changes[name] = _checked_text(value, _SCENE_TEXT_FIELDS[name], "Jelenet")
        elif name == "tension":
            # None / 0 = megadatlan; más érték csak 1–5 lehet.
            level = 0 if value in (None, 0) else value
            if level and (isinstance(level, bool) or level not in TENSION_LEVELS):
                raise ValueError("A feszültség 1 és 5 közötti egész szám lehet")
            changes[name] = level
        elif name == "role":
            role = _as_str(value)
            if role and role not in DRAMATIC_ROLES:
                raise ValueError("Ismeretlen dramaturgiai szerep")
            changes[name] = role
        elif name == "role_custom":
            changes[name] = _checked_text(value, MAX_ROLE_CHARS, "Saját szerep").strip()
        else:
            raise ValueError(f"Nem szerkeszthető mező: {name}")
    scene.update(changes)


def move_scene(session_state: MutableMapping[str, Any], copy_id: str, scene_id: str, offset: int) -> bool:
    return _move_within(_working_copy(session_state, copy_id)["scenes"], scene_id, offset, "unit_id")


def delete_scene(session_state: MutableMapping[str, Any], copy_id: str, scene_id: str) -> None:
    """Jelenet törlése a szövegrészeivel együtt.

    A motívum-előfordulások megmaradnak, a vázlatponthoz kötve (a rácsban
    írt jegyzet ne tűnjön el egy jelenet törlésével).
    """
    copy = _working_copy(session_state, copy_id)
    _find(copy["scenes"], scene_id, "jelenet")
    copy["scenes"][:] = [s for s in copy["scenes"] if s["id"] != scene_id]
    copy["segments"][:] = [g for g in copy["segments"] if g["scene_id"] != scene_id]
    for occurrence in copy["occurrences"]:
        if occurrence["scene_id"] == scene_id:
            occurrence["scene_id"] = ""


# --- szövegrészek -------------------------------------------------------------


def _empty_segment(segment_id: str, scene_id: str) -> dict[str, Any]:
    return {
        "id": segment_id,
        "scene_id": scene_id,
        "text": "",
        "include": True,
        "is_image": False,
        "origin": "",
        "source_note": "",
        "private_note": "",
        "turn": False,
        "gospel": False,
    }


def add_segment(
    session_state: MutableMapping[str, Any],
    copy_id: str,
    scene_id: str,
    *,
    text: str = "",
    id_factory: Callable[[], str] | None = None,
) -> str:
    copy = _working_copy(session_state, copy_id)
    _find(copy["scenes"], scene_id, "jelenet")
    _ensure_room(copy["segments"], MAX_SEGMENTS, "szövegrészek")
    segment = _empty_segment((id_factory or _new_id)(), scene_id)
    segment["text"] = _checked_text(text, MAX_SEGMENT_CHARS, "Szövegrész")
    insert_at = len(copy["segments"])
    for index, existing in enumerate(copy["segments"]):
        if existing["scene_id"] == scene_id:
            insert_at = index + 1
    copy["segments"].insert(insert_at, segment)
    return segment["id"]


def update_segment(session_state: MutableMapping[str, Any], copy_id: str, segment_id: str, **fields: Any) -> None:
    segment = _find(_working_copy(session_state, copy_id)["segments"], segment_id, "szövegrész")
    for name, value in fields.items():
        if name in _SEGMENT_TEXT_FIELDS:
            segment[name] = _checked_text(value, _SEGMENT_TEXT_FIELDS[name], "Szövegrész")
        elif name in _SEGMENT_BOOL_FIELDS:
            segment[name] = bool(value)
        elif name == "origin":
            origin = _as_str(value)
            if origin and origin not in SEGMENT_ORIGINS:
                raise ValueError("Ismeretlen eredetjelölés")
            segment["origin"] = origin
        else:
            raise ValueError(f"Nem szerkeszthető mező: {name}")


def move_segment(session_state: MutableMapping[str, Any], copy_id: str, segment_id: str, offset: int) -> bool:
    return _move_within(_working_copy(session_state, copy_id)["segments"], segment_id, offset, "scene_id")


def delete_segment(session_state: MutableMapping[str, Any], copy_id: str, segment_id: str) -> None:
    copy = _working_copy(session_state, copy_id)
    _find(copy["segments"], segment_id, "szövegrész")
    copy["segments"][:] = [g for g in copy["segments"] if g["id"] != segment_id]


# --- motívumok és előfordulások --------------------------------------------


def add_motif(
    session_state: MutableMapping[str, Any],
    copy_id: str,
    name: str,
    *,
    id_factory: Callable[[], str] | None = None,
) -> str:
    copy = _working_copy(session_state, copy_id)
    clean = _checked_text(name, MAX_TITLE_CHARS, "Motívum neve").strip()
    if not clean:
        raise ValueError("A motívumnak nevet kell adni")
    _ensure_room(copy["motifs"], MAX_MOTIFS, "motívumok")
    motif = {"id": (id_factory or _new_id)(), "name": clean}
    copy["motifs"].append(motif)
    return motif["id"]


def rename_motif(session_state: MutableMapping[str, Any], copy_id: str, motif_id: str, name: str) -> None:
    motif = _find(_working_copy(session_state, copy_id)["motifs"], motif_id, "motívum")
    clean = _checked_text(name, MAX_TITLE_CHARS, "Motívum neve").strip()
    if clean:
        motif["name"] = clean


def delete_motif(session_state: MutableMapping[str, Any], copy_id: str, motif_id: str) -> None:
    copy = _working_copy(session_state, copy_id)
    _find(copy["motifs"], motif_id, "motívum")
    copy["motifs"][:] = [m for m in copy["motifs"] if m["id"] != motif_id]
    copy["occurrences"][:] = [o for o in copy["occurrences"] if o["motif_id"] != motif_id]
    for unit in copy["units"]:
        if unit.get("main_motif_id") == motif_id:
            unit["main_motif_id"] = ""


def add_occurrence(
    session_state: MutableMapping[str, Any],
    copy_id: str,
    motif_id: str,
    unit_id: str,
    *,
    scene_id: str = "",
    id_factory: Callable[[], str] | None = None,
) -> str:
    copy = _working_copy(session_state, copy_id)
    _find(copy["motifs"], motif_id, "motívum")
    _find(copy["units"], unit_id, "vázlatpont")
    if scene_id:
        scene = _find(copy["scenes"], scene_id, "jelenet")
        if scene["unit_id"] != unit_id:
            raise ValueError("A jelenet másik vázlatponthoz tartozik")
    _ensure_room(copy["occurrences"], MAX_OCCURRENCES, "motívum-előfordulások")
    occurrence = {
        "id": (id_factory or _new_id)(),
        "motif_id": motif_id,
        "unit_id": unit_id,
        "scene_id": scene_id,
        "appearance": "",
        "meaning": "",
        "development": "",
    }
    copy["occurrences"].append(occurrence)
    return occurrence["id"]


def update_occurrence(
    session_state: MutableMapping[str, Any], copy_id: str, occurrence_id: str, **fields: Any
) -> None:
    copy = _working_copy(session_state, copy_id)
    occurrence = _find(copy["occurrences"], occurrence_id, "előfordulás")
    for name, value in fields.items():
        if name in _OCCURRENCE_TEXT_FIELDS:
            occurrence[name] = _checked_text(value, _OCCURRENCE_TEXT_FIELDS[name], "Motívumjegyzet")
        elif name == "scene_id":
            scene_id = _as_str(value)
            if scene_id:
                scene = _find(copy["scenes"], scene_id, "jelenet")
                if scene["unit_id"] != occurrence["unit_id"]:
                    raise ValueError("A jelenet másik vázlatponthoz tartozik")
            occurrence["scene_id"] = scene_id
        elif name == "development":
            development = _as_str(value)
            if development and development not in MOTIF_DEVELOPMENTS:
                raise ValueError("Ismeretlen motívumfejlődés")
            occurrence["development"] = development
        else:
            raise ValueError(f"Nem szerkeszthető mező: {name}")


def set_motif_units(
    session_state: MutableMapping[str, Any], copy_id: str, motif_id: str, unit_ids: Iterable[str]
) -> None:
    """Melyik kártyákon jelenik meg a motívum. Ahol már jelen volt, ott a
    jegyzetei változatlanok; ahonnan kikerül, ott az előfordulásai törlődnek."""
    copy = _working_copy(session_state, copy_id)
    _find(copy["motifs"], motif_id, "motívum")
    wanted = set(unit_ids)
    present = {o["unit_id"] for o in copy["occurrences"] if o["motif_id"] == motif_id}
    new = [u["id"] for u in copy["units"] if u["id"] in wanted - present]
    if len(copy["occurrences"]) + len(new) > MAX_OCCURRENCES:
        _ensure_room([None] * MAX_OCCURRENCES, MAX_OCCURRENCES, "motívum-előfordulások")
    copy["occurrences"][:] = [
        o for o in copy["occurrences"] if o["motif_id"] != motif_id or o["unit_id"] in wanted
    ]
    for unit_id in new:
        add_occurrence(session_state, copy_id, motif_id, unit_id)


def delete_occurrence(session_state: MutableMapping[str, Any], copy_id: str, occurrence_id: str) -> None:
    copy = _working_copy(session_state, copy_id)
    _find(copy["occurrences"], occurrence_id, "előfordulás")
    copy["occurrences"][:] = [o for o in copy["occurrences"] if o["id"] != occurrence_id]


# --- halláspróba ----------------------------------------------------------------


def add_rehearsal(
    session_state: MutableMapping[str, Any],
    copy_id: str,
    *,
    scope: str,
    scene_id: str = "",
    own_impression: str = "",
    listener_feedback: str = "",
    now: datetime | None = None,
    id_factory: Callable[[], str] | None = None,
) -> str:
    copy = _working_copy(session_state, copy_id)
    if scope not in REHEARSAL_SCOPES:
        raise ValueError("Ismeretlen próbatípus")
    own = _checked_text(own_impression, MAX_NOTE_CHARS, "Saját benyomás").strip()
    heard = _checked_text(listener_feedback, MAX_NOTE_CHARS, "Hallgatói visszajelzés").strip()
    if not own and not heard:
        raise ValueError("Üres próbajegyzet nem menthető")
    _ensure_room(copy["rehearsals"], MAX_REHEARSALS, "próbajegyzetek")
    rehearsal = {
        "id": (id_factory or _new_id)(),
        "created_at": (now or datetime.now()).isoformat(timespec="seconds"),
        "scope": scope,
        "scene_id": scene_id if scope == "scene" else "",
        "own_impression": own,
        "listener_feedback": heard,
    }
    copy["rehearsals"].append(rehearsal)
    return rehearsal["id"]


def delete_rehearsal(session_state: MutableMapping[str, Any], copy_id: str, rehearsal_id: str) -> None:
    copy = _working_copy(session_state, copy_id)
    _find(copy["rehearsals"], rehearsal_id, "próbajegyzet")
    copy["rehearsals"][:] = [r for r in copy["rehearsals"] if r["id"] != rehearsal_id]


# ---------------------------------------------------------------------------
# Olvasó segédek — a három nézet ugyanebből az adatból dolgozik
# ---------------------------------------------------------------------------


def scenes_for_unit(copy: Mapping[str, Any], unit_id: str) -> list[dict[str, Any]]:
    return [s for s in copy.get("scenes", []) if s.get("unit_id") == unit_id]


def segments_for_scene(copy: Mapping[str, Any], scene_id: str) -> list[dict[str, Any]]:
    return [g for g in copy.get("segments", []) if g.get("scene_id") == scene_id]


def ordered_segments(copy: Mapping[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    """(vázlatpont, jelenet, szövegrész) hármasok a beszéd sorrendjében."""
    out = []
    for unit in copy.get("units", []):
        for scene in scenes_for_unit(copy, unit["id"]):
            for segment in segments_for_scene(copy, scene["id"]):
                out.append((unit, scene, segment))
    return out


def unit_segments(copy: Mapping[str, Any], unit_id: str) -> list[dict[str, Any]]:
    return [g for s in scenes_for_unit(copy, unit_id) for g in segments_for_scene(copy, s["id"])]


def primary_scene(copy: Mapping[str, Any], unit_id: str) -> dict[str, Any] | None:
    """A kártya fő jelenete: az első, amelynek van részlete, különben az első."""
    scenes = scenes_for_unit(copy, unit_id)
    return next((s for s in scenes if segments_for_scene(copy, s["id"])), scenes[0] if scenes else None)


def card_title(copy: Mapping[str, Any], index: int, unit: Mapping[str, Any]) -> str:
    """A kártya címe; cím nélkül a gondolat első szavai, végül a sorszáma."""
    title = _as_str(unit.get("working_title")).strip()
    if title:
        return title
    words = unit_thought(copy, unit).split()
    if words:
        return " ".join(words[:5]).rstrip(",;:") + ("…" if len(words) > 5 else "")
    return f"{index}. gondolat"


def word_count(text: str) -> int:
    return len(_as_str(text).split())


def motif_track(copy: Mapping[str, Any], motif_id: str) -> list[dict[str, Any]]:
    """Egy motívum útja a vázlatpontokon át.

    Vázlatpontonként: az előfordulások (jelenetsorrendben) és az automatikus
    jelzések — ``first`` (Megjelenik: első előfordulás) és ``return``
    (Visszatér: kihagyás után ismét jelen van). Tartalmi minősítést
    (Elmélyül, Átértelmeződik, Beteljesedik) csak a felhasználó ad, az
    előfordulás ``development`` mezőjében; a rendszer nem vet össze szövegeket.
    """
    scene_order = {s["id"]: i for i, s in enumerate(copy.get("scenes", []))}
    track: list[dict[str, Any]] = []
    seen_any = False
    previous_unit_had = False
    for unit in copy.get("units", []):
        occurrences = [
            o for o in copy.get("occurrences", [])
            if o.get("motif_id") == motif_id and o.get("unit_id") == unit["id"]
        ]
        occurrences.sort(key=lambda o: (bool(o.get("scene_id")), scene_order.get(o.get("scene_id"), -1)))
        marks: list[str] = []
        if occurrences:
            if not seen_any:
                marks.append("first")
            elif not previous_unit_had:
                marks.append("return")
            seen_any = True
        developments = [o.get("development") for o in occurrences if o.get("development") in MOTIF_DEVELOPMENTS]
        track.append(
            {
                "unit": unit,
                "occurrences": occurrences,
                "marks": marks,
                "developments": list(dict.fromkeys(developments)),
            }
        )
        previous_unit_had = bool(occurrences)
    return track


def scene_role_label(scene: Mapping[str, Any]) -> str:
    role = scene.get("role", "")
    if role == CUSTOM_ROLE:
        return _as_str(scene.get("role_custom")).strip() or DRAMATIC_ROLE_LABELS[CUSTOM_ROLE]
    return DRAMATIC_ROLE_LABELS.get(role, "")


def storage_usage(table: Mapping[str, Any], copy: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Mennyire közelít a munkapéldány a mentési korlátokhoz."""
    rows: list[dict[str, Any]] = []
    if copy is not None:
        for key, label, limit in (
            ("units", "kártya", MAX_UNITS),
            ("scenes", "kártyarész", MAX_SCENES),
            ("segments", "szövegrész", MAX_SEGMENTS),
            ("motifs", "motívum", MAX_MOTIFS),
            ("occurrences", "motívum-előfordulás", MAX_OCCURRENCES),
            ("rehearsals", "próbajegyzet", MAX_REHEARSALS),
        ):
            rows.append({"key": key, "label": label, "used": len(copy.get(key, [])), "limit": limit})
    size = len(json.dumps(table, ensure_ascii=False).encode("utf-8"))
    rows.append({"key": "bytes", "label": "tárhely", "used": size, "limit": SOFT_MAX_TABLE_BYTES})
    return rows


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
    "CUSTOM_ROLE",
    "DRAMATIC_ROLES",
    "DRAMATIC_ROLE_LABELS",
    "MAX_KEY_SENTENCE_CHARS",
    "MAX_PASSAGE_CHARS",
    "MAX_ROLE_CHARS",
    "MOTIF_DEVELOPMENTS",
    "MOTIF_DEVELOPMENT_LABELS",
    "TENSION_LEVELS",
    "scene_role_label",
    "update_unit",
    "CuttingTableLimitError",
    "MAX_MOTIFS",
    "MAX_NOTE_CHARS",
    "MAX_OCCURRENCES",
    "MAX_REHEARSALS",
    "MAX_SCENES",
    "MAX_SEGMENT_CHARS",
    "MAX_SEGMENTS",
    "MAX_TITLE_CHARS",
    "SOFT_MAX_TABLE_BYTES",
    "add_motif",
    "add_occurrence",
    "add_rehearsal",
    "add_scene",
    "add_segment",
    "delete_motif",
    "delete_occurrence",
    "delete_rehearsal",
    "delete_scene",
    "delete_segment",
    "motif_track",
    "move_scene",
    "move_segment",
    "move_unit",
    "ordered_segments",
    "rename_motif",
    "rename_unit",
    "scenes_for_unit",
    "segments_for_scene",
    "storage_usage",
    "update_occurrence",
    "update_scene",
    "update_segment",
    "word_count",
    "THOUGHT_PREFIX",
    "add_unit",
    "append_source_units",
    "card_title",
    "delete_unit",
    "draft_working_copy",
    "ensure_unit_segment",
    "original_source_units",
    "original_text",
    "primary_scene",
    "restore_working_copy",
    "set_motif_units",
    "set_unit_thought",
    "store_working_copy",
    "unit_segments",
    "unit_thought",
    "update_unit_scene",
    "update_unit_segment",
]
