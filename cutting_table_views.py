"""Vágóasztal — a munkapéldány három nézete.

Szerkesztés, Áttekintés és Halláspróba: mind ugyanazokat a tartós rekordokat
(`cutting_table_data`) olvassák és írják, saját másolat nélkül.

Egy kártya egy gondolat, két mezővel: „Amit szeretnék elmondani” és „Ahogyan
elmondanám”. A jelenet és a részlet a háttérben él (a régi, több részletből
álló kártyák minden adata megmarad és szerkeszthető). Minden más beállítás
összecsukva, elhagyhatóan áll.

Widget-minta (a rugalmas vázlatszerkesztő bevált mintája): minden mező
kirajzolás előtt a tartós adatból töltődik, és `on_change`-re azonnal oda
ment — így nézet- vagy fülváltáskor sem marad le el nem mentett szöveg,
és egyik nézet sem láthat elavult értéket.

Még el nem mentett munkapéldány (`DRAFT_KEY`): a fül megnyitása semmit nem ír
a projektbe; az első módosítás (`_run`) menti a példányt, ugyanazokkal az
azonosítókkal, így a mezők a mentéskor nem cserélődnek le.
"""

from __future__ import annotations

import copy as copy_module
from html import escape
from typing import Any, Callable, Mapping

import streamlit as st

from bible_text_ui import get_bible_text_snapshot, render_bible_text_preview
from cutting_table_data import (
    CUSTOM_ROLE,
    CUTTING_TABLE_KEY,
    DRAMATIC_ROLE_LABELS,
    DRAMATIC_ROLES,
    MAX_KEY_SENTENCE_CHARS,
    MAX_MOTIFS,
    MAX_NOTE_CHARS,
    MAX_PASSAGE_CHARS,
    MAX_ROLE_CHARS,
    MAX_SEGMENT_CHARS,
    MAX_SEGMENTS,
    MAX_TITLE_CHARS,
    MAX_UNITS,
    MOTIF_DEVELOPMENT_LABELS,
    MOTIF_DEVELOPMENTS,
    SEGMENT_ORIGIN_LABELS,
    SEGMENT_ORIGINS,
    TENSION_LEVELS,
    CuttingTableLimitError,
    active_working_copy,
    add_motif,
    add_rehearsal,
    add_segment,
    add_unit,
    card_title,
    delete_motif,
    delete_occurrence,
    delete_rehearsal,
    delete_scene,
    delete_segment,
    delete_unit,
    motif_track,
    move_scene,
    move_segment,
    move_unit,
    normalize_cutting_table,
    ordered_segments,
    original_text,
    primary_scene,
    rename_motif,
    restore_working_copy,
    scenes_for_unit,
    segments_for_scene,
    set_motif_units,
    set_unit_thought,
    store_working_copy,
    unit_segments,
    unit_thought,
    update_occurrence,
    update_scene,
    update_segment,
    update_unit,
    update_unit_scene,
    update_unit_segment,
)
from cutting_table_style import (
    AUTO_MARK_LABELS,
    READING_SIZES,
    arc_bar_html,
    card_html,
    curve_html,
    grid_html,
    minutes_label,
    motif_path_html,
    reading_html,
    spoken_words,
    timeline_html,
)
from sermon_workshop_data import SERMON_WORKSHOP_KEY

NOTICE_KEY = "_ct_notice"
# Még el nem mentett munkapéldány: {"stamp": …, "copy": …} (csak munkamenet).
DRAFT_KEY = "_ct_draft"
# Egylépéses visszavonás törlés után: {"label": …, "copy": …} (csak munkamenet).
UNDO_KEY = "_ct_undo"

VIEW_KEY = "ct_view"
VIEW_SCENES = "scenes"
VIEW_ARC = "arc"
VIEW_REHEARSAL = "rehearsal"
# Saját nézete nincs többé: az Áttekintésben kiemelt motívumnál ez a Mentor
# nézőpontja (`mentor_view`).
VIEW_GRID = "grid"
VIEW_LABELS: dict[str, str] = {
    VIEW_SCENES: "Szerkesztés",
    VIEW_ARC: "Áttekintés",
    VIEW_REHEARSAL: "Halláspróba",
}
# Visszafogott, egyszínű ikonok a nézetválasztóban.
VIEW_ICONS: dict[str, str] = {
    VIEW_SCENES: ":material/edit:",
    VIEW_ARC: ":material/timeline:",
    VIEW_REHEARSAL: ":material/hearing:",
}

# Sima munkamenet-kulcs (nem widget): a kártyák gombjai állítják.
UNIT_PICK_KEY = "ct_unit_pick"
# Áttekintés: a kiemelt motívum (újbóli érintéssel a kiemelés megszűnik).
MOTIF_PICK_KEY = "ct_grid_motif"
_MOTIF_STORE = "_ct_grid_motif"
TENSION_OPTIONS: tuple[int, ...] = TENSION_LEVELS
# Halláspróba — látogatásonként átmeneti állapot, a nézet elhagyásakor
# alaphelyzetbe áll; tartós adatot sosem ír. Egyetlen igazságforrás az
# elrejtett képi részletek halmaza; az összesített kapcsoló ebből számolódik.
NO_IMAGE_KEY = "ct_rehearsal_no_image"
HIDDEN_IMAGES_KEY = "_ct_hidden_images"
REHEARSAL_SCENE_KEY = "ct_rehearsal_scene"  # üres = az egész beszéd
READER_SIZE_KEY = "ct_reader_size"
TRANSIENT_REHEARSAL_KEYS: tuple[str, ...] = (NO_IMAGE_KEY, HIDDEN_IMAGES_KEY)

_SUPPORT_LABELS: tuple[tuple[str, str], ...] = (
    ("Szövegi kapaszkodó", "exegetical_support"),
    ("Eredeti nyelvi támasz", "original_language_support"),
    ("Történeti/teológiai támasz", "historical_theological_support"),
    ("Illusztrációs irány", "illustration_direction"),
    ("Alkalmazási irány", "application_direction"),
)


# ---------------------------------------------------------------------------
# Írás: az első módosítás ment, a törlés visszavonható
# ---------------------------------------------------------------------------

_UNDO_LABELS: dict[Callable[..., Any], str] = {
    delete_unit: "A kártya törölve.",
    delete_scene: "A rész törölve.",
    delete_segment: "A részlet törölve.",
    delete_motif: "A motívum törölve.",
    delete_occurrence: "A motívum itt törölve.",
    delete_rehearsal: "A próbajegyzet törölve.",
}


def _copy_by_id(copy_id: str) -> dict[str, Any] | None:
    table = normalize_cutting_table(st.session_state.get(CUTTING_TABLE_KEY))
    return next((c for c in table["copies"] if c["id"] == copy_id), None)


def _run(fn: Callable[..., Any], copy_id: str, *args: Any, undo: str = "", **kwargs: Any) -> Any:
    """Adatművelet futtatása; korlát vagy hiba esetén látható üzenet, adat-
    változás nélkül (a műveletek előbb ellenőriznek, csak utána írnak).

    A még el nem mentett munkapéldányt az első művelet menti. Törlés előtt
    pillanatkép készül; minden más művelet lezárja a visszavonás lehetőségét.
    """
    state = st.session_state
    before = state.get(CUTTING_TABLE_KEY)
    snapshot = _copy_by_id(copy_id)
    draft = state.get(DRAFT_KEY)
    try:
        if snapshot is None and isinstance(draft, dict) and draft["copy"]["id"] == copy_id:
            store_working_copy(state, draft["copy"])
        result = fn(state, copy_id, *args, **kwargs)
    except ValueError as exc:
        if snapshot is None:  # hibás első művelet ne hagyjon példányt a projektben
            if before is None:
                state.pop(CUTTING_TABLE_KEY, None)
            else:
                state[CUTTING_TABLE_KEY] = before
        limit = isinstance(exc, CuttingTableLimitError)
        state[NOTICE_KEY] = str(exc) if limit else f"A művelet nem sikerült: {exc}"
        return None
    state.pop(DRAFT_KEY, None)
    label = undo or _UNDO_LABELS.get(fn, "")
    previous = snapshot or (draft["copy"] if isinstance(draft, dict) and draft["copy"]["id"] == copy_id else None)
    if label and previous is not None:
        state[UNDO_KEY] = {"label": label, "copy": previous}
    else:
        state.pop(UNDO_KEY, None)
    return result


run_operation = _run  # a shell ugyanezen az úton ír


def _undo() -> None:
    entry = st.session_state.pop(UNDO_KEY, None)
    if isinstance(entry, dict):
        restore_working_copy(st.session_state, copy_module.deepcopy(entry["copy"]))


def render_undo(copy: Mapping[str, Any]) -> None:
    entry = st.session_state.get(UNDO_KEY)
    if not isinstance(entry, dict) or entry["copy"]["id"] != copy["id"]:
        return
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key="ct_undo_bar"):
        st.markdown(f'<span class="ct-undo-text">{escape(entry["label"])}</span>', unsafe_allow_html=True)
        st.button("Visszavonás", key="ct_undo", icon=":material/undo:", type="tertiary", on_click=_undo)


def _save_field(fn: Callable[..., Any], copy_id: str, item_id: str, field: str, widget_key: str) -> None:
    value = st.session_state.get(widget_key)
    _run(fn, copy_id, item_id, **{field: "" if value is None else value})


def _save_thought(copy_id: str, unit_id: str, widget_key: str) -> None:
    _run(set_unit_thought, copy_id, unit_id, st.session_state.get(widget_key) or "")


def _save_motif_name(copy_id: str, motif_id: str, widget_key: str) -> None:
    _run(rename_motif, copy_id, motif_id, st.session_state.get(widget_key) or "")


def _seed(key: str, value: Any) -> None:
    """A widget értéke mindig a tartós adatból indul (kirajzolás előtt)."""
    st.session_state[key] = value


def _confirm_key(item_id: str) -> str:
    return f"_ct_confirm_{item_id}"


def _ask_delete(item_id: str) -> None:
    st.session_state[_confirm_key(item_id)] = True


def _cancel_delete(item_id: str) -> None:
    st.session_state.pop(_confirm_key(item_id), None)


def _delete_confirmed(fn: Callable[..., Any], copy_id: str, item_id: str) -> None:
    st.session_state.pop(_confirm_key(item_id), None)
    _run(fn, copy_id, item_id)


def _delete_control(
    *,
    copy_id: str,
    item_id: str,
    fn: Callable[..., Any],
    label: str,
    question: str,
    needs_confirm: bool,
) -> None:
    """Törlés: tartalommal bíró elemnél kétlépcsős megerősítés."""
    if not needs_confirm:
        st.button(label, key=f"ct_del_{item_id}", on_click=_run, args=(fn, copy_id, item_id))
        return
    if st.session_state.get(_confirm_key(item_id)):
        st.warning(question)
        with st.container(horizontal=True, gap="small"):
            st.button(
                "Igen, törlöm",
                key=f"ct_del_yes_{item_id}",
                type="primary",
                on_click=_delete_confirmed,
                args=(fn, copy_id, item_id),
            )
            st.button("Mégse", key=f"ct_del_no_{item_id}", on_click=_cancel_delete, args=(item_id,))
    else:
        st.button(label, key=f"ct_del_{item_id}", on_click=_ask_delete, args=(item_id,))


def _full(copy: Mapping[str, Any], key: str, limit: int) -> bool:
    return len(copy.get(key, [])) >= limit


def _limit_help(label: str, limit: int) -> str:
    return f"Elérted a(z) {label} felső korlátját ({limit}). Előbb törölj egy meglévőt."


def _snippet(text: str, words: int = 9) -> str:
    parts = str(text or "").split()
    if not parts:
        return "(üres részlet)"
    return " ".join(parts[:words]) + (" …" if len(parts) > words else "")


def selected_unit_id(copy: Mapping[str, Any]) -> str:
    ids = [u["id"] for u in copy.get("units", [])]
    current = st.session_state.get(UNIT_PICK_KEY)
    return current if current in ids else (ids[0] if ids else "")


def _select_unit(unit_id: str) -> None:
    """Kártyára kattintás: a kártya szerkesztője nyílik meg."""
    st.session_state[UNIT_PICK_KEY] = unit_id
    st.session_state[VIEW_KEY] = VIEW_SCENES


def mentor_view(copy: Mapping[str, Any], view: str) -> str:
    """A Mentor nézőpontja: az Áttekintésben kiemelt motívumnál annak útja."""
    return VIEW_GRID if view == VIEW_ARC and focused_motif_id(copy) else view


# ---------------------------------------------------------------------------
# Háttéranyag — helyben, csak olvasva, másolat nélkül
# ---------------------------------------------------------------------------


def source_movement(copy: Mapping[str, Any], unit: Mapping[str, Any]) -> Mapping[str, Any] | None:
    sw = st.session_state.get(SERMON_WORKSHOP_KEY)
    if not isinstance(sw, Mapping):
        return None
    model = copy.get("source", {}).get("model")
    if model == "seven_point":
        outline = sw.get("developed_outline")
    else:
        accepted = sw.get("flexible_developed_outlines")
        outline = accepted.get(model) if isinstance(accepted, Mapping) else None
    movements = outline.get("movements") if isinstance(outline, Mapping) else None
    if not isinstance(movements, list):
        return None
    key = str(unit.get("source_key") or "").split("#", 1)[0]
    return next((m for m in movements if isinstance(m, Mapping) and m.get("key") == key), None)


def _support_lines(movement: Mapping[str, Any] | None) -> list[tuple[str, str]]:
    if movement is None:
        return []
    lines = []
    for label, field in _SUPPORT_LABELS:
        value = movement.get(field)
        if isinstance(value, list):
            text = "; ".join(str(v).strip() for v in value if str(v).strip())
        else:
            text = str(value or "").strip()
        if text:
            lines.append((label, text))
    return lines


def _global_background() -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    tw = st.session_state.get("text_workshop")
    if isinstance(tw, Mapping):
        idea = str(tw.get("text_main_idea") or "").strip()
        if idea:
            items.append(("A textus fő gondolata", idea))
        insights = tw.get("approved_insights")
        if isinstance(insights, list):
            texts = [str(i.get("content") or "").strip() for i in insights if isinstance(i, Mapping)]
            texts = [t for t in texts if t]
            if texts:
                items.append(("Jóváhagyott felismerések", "\n".join(f"– {t}" for t in texts)))
    desk = st.session_state.get("writing_desk")
    extracts = desk.get("extracts") if isinstance(desk, Mapping) else None
    if isinstance(extracts, Mapping):
        try:
            from writing_desk_extracts import EXTRACT_LABELS
        except Exception:  # noqa: BLE001
            EXTRACT_LABELS = {}
        for key, extract in extracts.items():
            content = str(extract.get("content") or "").strip() if isinstance(extract, Mapping) else ""
            if content:
                items.append((f"Íróasztal-kivonat: {EXTRACT_LABELS.get(key, key)}", content))
    basket = st.session_state.get("basket")
    if isinstance(basket, list) and basket:
        lines = []
        for item in basket:
            if isinstance(item, (list, tuple)):
                lines.append(" — ".join(str(x).strip() for x in item if str(x).strip()))
            else:
                lines.append(str(item).strip())
        lines = [line for line in lines if line]
        if lines:
            items.append(("Vázlatkosár", "\n".join(f"– {line}" for line in lines)))
    return items


def _render_background(copy: Mapping[str, Any], unit: Mapping[str, Any]) -> None:
    """Csak akkor jelenik meg, ha van mit mutatnia."""
    support = _support_lines(source_movement(copy, unit))
    general = _global_background()
    if not support and not general:
        return
    with st.expander("Háttéranyag", expanded=False, icon=":material/menu_book:"):
        if support:
            st.markdown("**Ehhez a gondolathoz**")
            for label, text in support:
                st.markdown(f"*{label}:* {text}")
        for label, text in general:
            st.markdown(f"**{label}**")
            st.markdown(text)


# ---------------------------------------------------------------------------
# Kártyasor (navigáció és áttekintés)
# ---------------------------------------------------------------------------


def _card_label(copy: Mapping[str, Any], index: int, unit: Mapping[str, Any], current: bool) -> str:
    title = card_title(copy, index, unit)
    for mark in "[]*_`$<>":  # a gombfelirat Markdown: a cím sima szöveg maradjon
        title = title.replace(mark, "\\" + mark)
    # A „Kiválasztva” jelzés a gomb feliratának része: billentyűzettel és
    # képernyőolvasóval is ez a kártya akadálymentes neve.
    label = title if str(unit.get("working_title") or "").strip() == "" and title.startswith(f"{index}. ") else f"{index}. {title}"
    return label + (" :primary-badge[Kiválasztva]" if current else "")


def _add_card(copy_id: str) -> None:
    unit_id = _run(add_unit, copy_id)
    if unit_id:
        _select_unit(unit_id)


def render_unit_strip(copy: Mapping[str, Any], *, details: bool = False) -> None:
    """A kártyák sora: áttekintés és navigáció egyben, a végén új kártyával.

    Asztali nézetben a kártyák tördelődnek; keskeny kijelzőn vízszintesen
    görgethető filmszalag, a következő kártya kilóg a képből.
    """
    units = copy.get("units", [])
    current = selected_unit_id(copy)
    with st.container(horizontal=True, gap=None, key="ct_strip"):
        for index, unit in enumerate(units, start=1):
            is_current = unit["id"] == current
            with st.container(key=f"ct_frame_{unit['id']}", width=176, gap=None):
                st.button(
                    _card_label(copy, index, unit, is_current),
                    key=f"ct_card_{unit['id']}",
                    type="primary" if is_current else "secondary",
                    on_click=_select_unit,
                    args=(unit["id"],),
                )
                st.markdown(card_html(copy, unit, details=details, current=False), unsafe_allow_html=True)
        full = _full(copy, "units", MAX_UNITS)
        with st.container(key="ct_add_frame", width=120, gap=None):
            st.button(
                "Új gondolat",
                key="ct_card_add",
                icon=":material/add:",
                type="tertiary",
                disabled=full,
                help=_limit_help("kártyák", MAX_UNITS) if full else None,
                on_click=_add_card,
                args=(copy["id"],),
            )


# ---------------------------------------------------------------------------
# Szerkesztés
# ---------------------------------------------------------------------------


_SEGMENT_FLAGS: tuple[tuple[str, str, str], ...] = (
    ("turn", "Fordulat", "Itt változik meg az addig hallottak értelme."),
    ("gospel", "Örömhír", "Itt szólal meg az evangélium."),
    ("is_image", "Képi rész", "A Halláspróbán átmenetileg elrejthető, hogy lásd, megáll-e nélküle a beszéd."),
)


def _segment_flags_html(segment: Mapping[str, Any]) -> str:
    chips = []
    if segment.get("is_image"):
        chips.append('<span class="ct-chip image">Kép</span>')
    if segment.get("turn"):
        chips.append('<span class="ct-chip turn">Fordulat</span>')
    if segment.get("gospel"):
        chips.append('<span class="ct-chip gospel">Örömhír</span>')
    origin = SEGMENT_ORIGIN_LABELS.get(segment.get("origin", ""))
    if origin:
        chips.append(f'<span class="ct-chip auto">{origin}</span>')
    if segment.get("private_note") or segment.get("source_note"):
        chips.append('<span class="ct-chip auto">jegyzet</span>')
    return f'<div class="ct-chips">{"".join(chips)}</div>' if chips else ""


def _render_filled_segment_fields(copy_id: str, segment: Mapping[str, Any]) -> None:
    """Korábban megadott eredet, forráshely és megjegyzés: csak ott látszik,
    ahol van benne adat, és ott változatlanul szerkeszthető."""
    gid = segment["id"]
    if segment.get("origin"):
        key = f"ct_seg_origin_{gid}"
        _seed(key, segment["origin"])
        st.selectbox(
            "Eredet",
            ("",) + SEGMENT_ORIGINS,
            format_func=lambda o: SEGMENT_ORIGIN_LABELS.get(o, "Nincs megjelölve"),
            key=key,
            on_change=_save_field,
            args=(update_segment, copy_id, gid, "origin", key),
        )
    for field, label in (("source_note", "Forráshely"), ("private_note", "Saját megjegyzés")):
        if not segment.get(field):
            continue
        key = f"ct_seg_{field}_{gid}"
        _seed(key, segment[field])
        st.text_input(
            label,
            key=key,
            max_chars=max(MAX_NOTE_CHARS, len(segment[field])),
            on_change=_save_field,
            args=(update_segment, copy_id, gid, field, key),
        )


def _render_segment_flags(copy_id: str, segment: Mapping[str, Any]) -> None:
    gid = segment["id"]
    for field, label, help_text in _SEGMENT_FLAGS:
        key = f"ct_seg_{field}_{gid}"
        _seed(key, bool(segment.get(field)))
        st.checkbox(
            label,
            key=key,
            help=help_text,
            on_change=_save_field,
            args=(update_segment, copy_id, gid, field, key),
        )


def _render_segment_menu(copy: Mapping[str, Any], segment: Mapping[str, Any], position: int, count: int) -> None:
    """Több részletből álló kártyán: egy részlet jelölései és mozgatása."""
    copy_id = copy["id"]
    gid = segment["id"]
    with st.popover("Részlet", icon=":material/more_horiz:", type="tertiary", key=f"ct_seg_menu_{gid}"):
        _render_segment_flags(copy_id, segment)
        _render_filled_segment_fields(copy_id, segment)
        with st.container(horizontal=True, gap="small"):
            st.button(
                "Fel",
                key=f"ct_seg_up_{gid}",
                icon=":material/arrow_upward:",
                disabled=position == 1,
                on_click=_run,
                args=(move_segment, copy_id, gid, -1),
            )
            st.button(
                "Le",
                key=f"ct_seg_down_{gid}",
                icon=":material/arrow_downward:",
                disabled=position == count,
                on_click=_run,
                args=(move_segment, copy_id, gid, 1),
            )
        _delete_control(
            copy_id=copy_id,
            item_id=gid,
            fn=delete_segment,
            label="Részlet törlése",
            question="Törlöd ezt a részletet?",
            needs_confirm=bool(
                str(segment.get("text") or "").strip() or segment.get("private_note") or segment.get("source_note")
            ),
        )


def _render_filled_scene_fields(copy_id: str, scene: Mapping[str, Any], *, with_note: bool) -> None:
    """Korábban megadott jelenetadatok: csak ott látszanak, ahol van adat."""
    sid = scene["id"]
    fields = [("title", "A rész munkacíme"), ("perspective", "Nézőpont"), ("sensory_detail", "Érzékelhető részlet")]
    if with_note:
        fields.append(("note", "Saját jegyzet"))
    for field, label in fields:
        if not scene.get(field):
            continue
        key = f"ct_scene_{field}_{sid}"
        _seed(key, scene[field])
        limit = MAX_TITLE_CHARS if field == "title" else MAX_NOTE_CHARS
        st.text_input(
            label,
            key=key,
            max_chars=max(limit, len(scene[field])),
            on_change=_save_field,
            args=(update_scene, copy_id, sid, field, key),
        )


def _render_scene_menu(copy: Mapping[str, Any], scene: Mapping[str, Any], position: int, count: int) -> None:
    """Korábbi, több jelenetből álló kártyán: egy rész adatai és mozgatása."""
    copy_id = copy["id"]
    sid = scene["id"]
    with st.popover("Rész", icon=":material/more_horiz:", type="tertiary", key=f"ct_scene_menu_{sid}"):
        _render_filled_scene_fields(copy_id, scene, with_note=position > 1)
        with st.container(horizontal=True, gap="small"):
            for label, icon, offset, disabled in (
                ("Fel", "arrow_upward", -1, position == 1),
                ("Le", "arrow_downward", 1, position == count),
            ):
                st.button(
                    label,
                    key=f"ct_scene_{'up' if offset < 0 else 'down'}_{sid}",
                    icon=f":material/{icon}:",
                    disabled=disabled,
                    on_click=_run,
                    args=(move_scene, copy_id, sid, offset),
                )
        _delete_control(
            copy_id=copy_id,
            item_id=sid,
            fn=delete_scene,
            label="Rész törlése",
            question="Törlöd ezt a részt minden részletével?",
            needs_confirm=True,
        )


def _render_spoken(copy: Mapping[str, Any], unit: Mapping[str, Any]) -> None:
    """„Ahogyan elmondanám”: új kártyán egyetlen mező. A korábbi, több
    részletből álló kártyák szövegei egymás alatt, összevonás nélkül."""
    copy_id, uid = copy["id"], unit["id"]
    segments = unit_segments(copy, uid)
    scenes = [s for s in scenes_for_unit(copy, uid) if segments_for_scene(copy, s["id"])]
    first = segments[0] if segments else {}
    many = len(segments) > 1

    def field(segment: Mapping[str, Any], *, is_first: bool) -> None:
        key = f"ct_say_{uid}" if is_first else f"ct_seg_text_{segment['id']}"
        text = str(segment.get("text") or "")
        _seed(key, text)
        st.text_area(
            "Ahogyan elmondanám" if is_first else "Folytatás",
            key=key,
            height="content",
            max_chars=max(MAX_SEGMENT_CHARS, len(text)),
            placeholder="Írd úgy, ahogyan a gyülekezet előtt kimondanád…" if is_first else "",
            label_visibility="visible" if is_first else "collapsed",
            on_change=_save_field,
            args=(update_unit_segment, copy_id, uid, "text", key)
            if is_first
            else (update_segment, copy_id, segment["id"], "text", key),
        )

    if not many:
        field(first, is_first=True)
        return
    for number, scene in enumerate(scenes, start=1):
        if len(scenes) > 1:
            with st.container(
                horizontal=True, gap="small", vertical_alignment="center", key=f"ct_part_{scene['id']}"
            ):
                title = str(scene.get("title") or "").strip() or f"{number}. rész"
                st.markdown(f'<div class="ct-part">{escape(title)}</div>', unsafe_allow_html=True)
                _render_scene_menu(copy, scene, number, len(scenes))
        parts = segments_for_scene(copy, scene["id"])
        for index, segment in enumerate(parts, start=1):
            field(segment, is_first=segment["id"] == first["id"])
            with st.container(
                horizontal=True, gap="small", vertical_alignment="center", key=f"ct_seg_row_{segment['id']}"
            ):
                flags = _segment_flags_html(segment)
                if flags:
                    st.markdown(flags, unsafe_allow_html=True)
                _render_segment_menu(copy, segment, index, len(parts))


def _restore_original(copy_id: str, unit_id: str, text: str) -> None:
    _run(set_unit_thought, copy_id, unit_id, text, undo="Az eredeti vázlatszöveg visszaállítva.")


def _render_settings(copy: Mapping[str, Any], index: int, unit: Mapping[str, Any]) -> None:
    copy_id, uid = copy["id"], unit["id"]
    segments = unit_segments(copy, uid)
    scenes = scenes_for_unit(copy, uid)
    primary = primary_scene(copy, uid)
    # Több, szöveggel bíró rész adatai a részek saját menüjében vannak.
    in_parts = {g["scene_id"] for g in segments}
    with st.expander("További beállítások", expanded=False, icon=":material/tune:", key=f"ct_exp_more_{uid}"):
        left, right = st.columns(2, gap="small")
        for column, field, label, limit, placeholder in (
            (left, "working_title", "A kártya címe", MAX_TITLE_CHARS, "Csak neked szól"),
            (right, "passage", "Igehely", MAX_PASSAGE_CHARS, "pl. 2Sám 12,1–4"),
        ):
            key = f"ct_unit_{field}_{uid}"
            value = str(unit.get(field) or "")
            _seed(key, value)
            column.text_input(
                label,
                key=key,
                max_chars=max(limit, len(value)),
                placeholder=placeholder,
                on_change=_save_field,
                args=(update_unit, copy_id, uid, field, key),
            )
        if unit.get("key_sentence"):
            key = f"ct_unit_key_sentence_{uid}"
            _seed(key, unit["key_sentence"])
            st.text_input(
                "Kulcsmondat",
                key=key,
                max_chars=max(MAX_KEY_SENTENCE_CHARS, len(unit["key_sentence"])),
                on_change=_save_field,
                args=(update_unit, copy_id, uid, "key_sentence", key),
            )
        note_key = f"ct_note_{uid}"
        note = str(primary.get("note") or "") if primary else ""
        _seed(note_key, note)
        st.text_area(
            "Saját jegyzet",
            key=note_key,
            height=68,
            max_chars=max(MAX_NOTE_CHARS, len(note)),
            placeholder="Csak neked szól: nem hangzik el, és az MI sem kapja meg.",
            on_change=_save_field,
            args=(update_unit_scene, copy_id, uid, "note", note_key),
        )
        if len(segments) <= 1:
            segment = segments[0] if segments else {}
            with st.container(horizontal=True, gap="medium", key=f"ct_marks_{uid}"):
                for field, label, help_text in _SEGMENT_FLAGS:
                    key = f"ct_mark_{field}_{uid}"
                    _seed(key, bool(segment.get(field)))
                    st.checkbox(
                        label,
                        key=key,
                        help=help_text,
                        on_change=_save_field,
                        args=(update_unit_segment, copy_id, uid, field, key),
                    )
            if segment:
                _render_filled_segment_fields(copy_id, segment)
        for scene in scenes:
            if scene["id"] not in in_parts or len(in_parts) == 1:
                _render_filled_scene_fields(copy_id, scene, with_note=scene is not primary)
        original = original_text(copy, unit)
        if original.strip() and unit_thought(copy, unit) != original:
            st.markdown(
                '<div class="ct-original"><div class="ct-original-title">Eredeti vázlatszöveg</div>'
                f"{escape(original).replace(chr(10), '<br>')}</div>",
                unsafe_allow_html=True,
            )
            st.button(
                "Visszaállítom az eredetit",
                key=f"ct_original_{uid}",
                icon=":material/history:",
                type="tertiary",
                on_click=_restore_original,
                args=(copy_id, uid, original),
            )
        units = copy["units"]
        with st.container(horizontal=True, gap="small", key=f"ct_card_actions_{uid}"):
            st.button(
                "Előrébb",
                key=f"ct_unit_up_{uid}",
                icon=":material/arrow_back:",
                disabled=index == 1,
                on_click=_run,
                args=(move_unit, copy_id, uid, -1),
            )
            st.button(
                "Hátrébb",
                key=f"ct_unit_down_{uid}",
                icon=":material/arrow_forward:",
                disabled=index == len(units),
                on_click=_run,
                args=(move_unit, copy_id, uid, 1),
            )
            if primary and segments:
                full = _full(copy, "segments", MAX_SEGMENTS)
                st.button(
                    "Külön részlet",
                    key=f"ct_seg_add_{uid}",
                    icon=":material/add:",
                    disabled=full,
                    help=_limit_help("szövegrészek", MAX_SEGMENTS)
                    if full
                    else "Külön mező, például egy képnek: így külön jelölhető és próbálható.",
                    on_click=_run,
                    args=(add_segment, copy_id, segments[-1]["scene_id"]),
                )
        if len(units) > 1:
            _delete_control(
                copy_id=copy_id,
                item_id=uid,
                fn=delete_unit,
                label="Kártya törlése",
                question="Törlöd a kártyát a szövegével együtt?",
                needs_confirm=bool(scenes or unit_thought(copy, unit).strip()),
            )


def render_scenes_view(copy: Mapping[str, Any]) -> None:
    """Szerkesztés: egy kártya, két mező; oldalt az ige és a háttéranyag."""
    units = copy.get("units", [])
    if not units:
        return
    ids = [u["id"] for u in units]
    uid = selected_unit_id(copy)
    index = ids.index(uid) + 1
    unit = units[index - 1]
    copy_id = copy["id"]
    main, side = st.columns([2, 1], gap="medium")
    with main, st.container(key="ct_editor"):
        thought = unit_thought(copy, unit)
        thought_key = f"ct_thought_{uid}"
        _seed(thought_key, thought)
        st.text_area(
            "Amit szeretnék elmondani",
            key=thought_key,
            height="content",
            max_chars=max(MAX_SEGMENT_CHARS, len(thought), len(original_text(copy, unit))),
            placeholder="Egyetlen gondolat is elég a kezdéshez.",
            on_change=_save_thought,
            args=(copy_id, uid, thought_key),
        )
        _render_spoken(copy, unit)
        _render_settings(copy, index, unit)
    with side, st.container(key="ct_side"):
        has_text = bool(str(get_bible_text_snapshot(st.session_state)["passage_text"] or "").strip())
        render_bible_text_preview(expanded=has_text)
        _render_background(copy, unit)


# ---------------------------------------------------------------------------
# Áttekintés
# ---------------------------------------------------------------------------


def _remember(widget_key: str, store_key: str) -> None:
    st.session_state[store_key] = st.session_state.get(widget_key)


def _save_tension(fn: Callable[..., Any], copy_id: str, item_id: str, widget_key: str) -> None:
    _run(fn, copy_id, item_id, tension=st.session_state.get(widget_key) or 0)


def _render_dramaturgy_fields(copy_id: str, scene: Mapping[str, Any], item_id: str, fn: Callable[..., Any]) -> None:
    """Feszültség (1–5) és dramaturgiai szerep — mindkettő elhagyható.

    ``fn``: egyrészes kártyán ``update_unit_scene`` a kártya azonosítójával,
    a korábbi, többrészes kártyákon ``update_scene`` a jelenetével.
    """
    tension_key = f"ct_arc_tension_{item_id}"
    _seed(tension_key, scene.get("tension") or None)
    st.pills(
        "Feszültség",
        TENSION_OPTIONS,
        key=tension_key,
        selection_mode="single",
        help="1 = nyugodt, 5 = legfeszültebb. Újbóli érintésre törlődik.",
        on_change=_save_tension,
        args=(fn, copy_id, item_id, tension_key),
    )
    role = scene.get("role", "") if scene.get("role", "") in DRAMATIC_ROLES else ""
    role_key = f"ct_arc_role_{item_id}"
    _seed(role_key, role)
    st.selectbox(
        "Szerepe a beszédben",
        ("",) + DRAMATIC_ROLES,
        format_func=lambda r: DRAMATIC_ROLE_LABELS.get(r, "Nincs megadva"),
        key=role_key,
        on_change=_save_field,
        args=(fn, copy_id, item_id, "role", role_key),
    )
    if role == CUSTOM_ROLE:
        custom_key = f"ct_arc_role_custom_{item_id}"
        _seed(custom_key, scene.get("role_custom", ""))
        st.text_input(
            "Saját megnevezés",
            key=custom_key,
            max_chars=MAX_ROLE_CHARS,
            placeholder="pl. Csend, Tanúságtétel",
            on_change=_save_field,
            args=(fn, copy_id, item_id, "role_custom", custom_key),
        )


def _render_arc_marks(copy_id: str, segment: Mapping[str, Any], item_id: str, fn: Callable[..., Any]) -> None:
    with st.container(horizontal=True, gap="small"):
        for field, label, _help in _SEGMENT_FLAGS[:2]:
            key = f"ct_arc_{field}_{item_id}"
            _seed(key, bool(segment.get(field)))
            st.checkbox(label, key=key, on_change=_save_field, args=(fn, copy_id, item_id, field, key))


def _render_dramaturgy(copy: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    with st.expander("Dramaturgia", expanded=False, icon=":material/show_chart:", key="ct_exp_dramaturgy"):
        st.caption("Minden elhagyható. Két feszültségértéktől kirajzolódik a beszéd íve.")
        for index, unit in enumerate(copy.get("units", []), start=1):
            uid = unit["id"]
            scenes = scenes_for_unit(copy, uid)
            segments = unit_segments(copy, uid)
            with st.container(border=True, key=f"ct_arc_unit_{uid}"):
                st.markdown(
                    f'<div class="ct-row-title"><span class="ct-num">{index}</span>'
                    f"{escape(card_title(copy, index, unit))}</div>",
                    unsafe_allow_html=True,
                )
                if len(scenes) <= 1:
                    _render_dramaturgy_fields(copy_id, scenes[0] if scenes else {}, uid, update_unit_scene)
                else:
                    for number, scene in enumerate(scenes, start=1):
                        st.caption(str(scene.get("title") or "").strip() or f"{number}. rész")
                        _render_dramaturgy_fields(copy_id, scene, scene["id"], update_scene)
                if len(segments) <= 1:
                    _render_arc_marks(copy_id, segments[0] if segments else {}, uid, update_unit_segment)
                else:
                    for segment in segments:
                        st.caption(_snippet(segment.get("text", ""), 14))
                        _render_arc_marks(copy_id, segment, segment["id"], update_segment)


def _add_motif_from_form(copy_id: str) -> None:
    name = str(st.session_state.get("ct_new_motif_name") or "").strip()
    if not name:
        st.session_state[NOTICE_KEY] = "Adj nevet a motívumnak."
        return
    motif_id = _run(add_motif, copy_id, name)
    if motif_id:
        st.session_state["ct_new_motif_name"] = ""
        st.session_state[_MOTIF_STORE] = motif_id  # rögtön megjelölhető, hol jelenik meg


def focused_motif_id(copy: Mapping[str, Any]) -> str:
    ids = {m["id"] for m in copy.get("motifs", [])}
    value = st.session_state.get(_MOTIF_STORE)
    return value if value in ids else ""


def _save_motif_units(copy_id: str, motif_id: str, widget_key: str) -> None:
    wanted = list(st.session_state.get(widget_key) or [])
    copy = _copy_by_id(copy_id) or {}
    lost = [o for o in copy.get("occurrences", []) if o["motif_id"] == motif_id and o["unit_id"] not in wanted]
    noted = any(o.get("appearance") or o.get("meaning") or o.get("development") for o in lost)
    _run(
        set_motif_units,
        copy_id,
        motif_id,
        wanted,
        undo="A motívum innen lekerült, a hozzá írt jegyzettel együtt." if noted else "",
    )


def _render_occurrence_fields(copy: Mapping[str, Any], occurrence: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    oid = occurrence["id"]
    for field, label, placeholder in (
        ("appearance", "Hogyan jelenik meg?", "pl. a bárányt elveszik a szegénytől"),
        ("meaning", "Mit értünk meg általa?", "pl. Dávid még kívülről ítél"),
    ):
        key = f"ct_occ_{field}_{oid}"
        value = str(occurrence.get(field) or "")
        _seed(key, value)
        st.text_input(
            label,
            key=key,
            max_chars=max(MAX_NOTE_CHARS, len(value)),
            placeholder=placeholder,
            on_change=_save_field,
            args=(update_occurrence, copy_id, oid, field, key),
        )
    key = f"ct_occ_development_{oid}"
    current = occurrence.get("development", "")
    _seed(key, current if current in MOTIF_DEVELOPMENTS else None)
    st.pills(
        "Mi történik vele?",
        MOTIF_DEVELOPMENTS,
        format_func=MOTIF_DEVELOPMENT_LABELS.get,
        key=key,
        selection_mode="single",
        on_change=_save_field,
        args=(update_occurrence, copy_id, oid, "development", key),
    )


def _render_motif_editor(copy: Mapping[str, Any], motif: Mapping[str, Any]) -> None:
    copy_id, motif_id = copy["id"], motif["id"]
    units = copy.get("units", [])
    labels = {u["id"]: f"{i}. {card_title(copy, i, u)}" for i, u in enumerate(units, start=1)}
    track = motif_track(copy, motif_id)
    cards_key = f"ct_motif_cards_{motif_id}"
    _seed(cards_key, [entry["unit"]["id"] for entry in track if entry["occurrences"]])
    st.pills(
        "Melyik kártyákon jelenik meg?",
        list(labels),
        format_func=labels.get,
        key=cards_key,
        selection_mode="multi",
        on_change=_save_motif_units,
        args=(copy_id, motif_id, cards_key),
    )
    with st.expander("A motívum részletei", expanded=False, icon=":material/tune:", key=f"ct_exp_motif_{motif_id}"):
        name_key = f"ct_motif_name_{motif_id}"
        _seed(name_key, motif["name"])
        st.text_input(
            "Név",
            key=name_key,
            max_chars=max(MAX_TITLE_CHARS, len(motif["name"])),
            on_change=_save_motif_name,
            args=(copy_id, motif_id, name_key),
        )
        for entry in track:
            for occurrence in entry["occurrences"]:
                oid = occurrence["id"]
                with st.container(border=True, key=f"ct_track_{oid}"):
                    auto = " · ".join(AUTO_MARK_LABELS[m] for m in entry["marks"] if m in AUTO_MARK_LABELS)
                    st.markdown(
                        f'<div class="ct-row-title">{escape(labels[entry["unit"]["id"]])}'
                        + (f'<span class="ct-chip auto">{escape(auto)}</span>' if auto else "")
                        + "</div>",
                        unsafe_allow_html=True,
                    )
                    _render_occurrence_fields(copy, occurrence)
                    if len(entry["occurrences"]) > 1:
                        _delete_control(
                            copy_id=copy_id,
                            item_id=oid,
                            fn=delete_occurrence,
                            label="Törlés",
                            question="Törlöd ezt az előfordulást a jegyzeteivel együtt?",
                            needs_confirm=bool(occurrence.get("appearance") or occurrence.get("meaning")),
                        )
        _delete_control(
            copy_id=copy_id,
            item_id=motif_id,
            fn=delete_motif,
            label="Motívum törlése",
            question="Törlöd a motívumot minden előfordulásával?",
            needs_confirm=any(o.get("motif_id") == motif_id for o in copy.get("occurrences", [])),
        )


def _render_motifs(copy: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    motifs = copy.get("motifs", [])
    names = {m["id"]: m["name"] for m in motifs}
    st.markdown('<div class="ct-section">Visszatérő motívumok</div>', unsafe_allow_html=True)
    focus = ""
    if motifs:
        _seed(MOTIF_PICK_KEY, focused_motif_id(copy) or None)
        focus = st.pills(
            "Motívum kiemelése",
            list(names),
            format_func=names.get,
            key=MOTIF_PICK_KEY,
            selection_mode="single",
            on_change=_remember,
            args=(MOTIF_PICK_KEY, _MOTIF_STORE),
            label_visibility="collapsed",
        )
        focus = focus if focus in names else ""
        html = motif_path_html(copy, focus) if focus else grid_html(copy)
        st.markdown(html, unsafe_allow_html=True)
    if focus:
        _render_motif_editor(copy, next(m for m in motifs if m["id"] == focus))
    full = _full(copy, "motifs", MAX_MOTIFS)
    with st.form("ct_new_motif_form", border=False):
        with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="ct_motif_row"):
            st.text_input(
                "Új motívum",
                key="ct_new_motif_name",
                max_chars=MAX_TITLE_CHARS,
                placeholder="Egy visszatérő kép, pl. bárány, ajtó, kenyér",
                label_visibility="collapsed",
                disabled=full,
            )
            st.form_submit_button(
                "Motívum felvétele",
                icon=":material/add:",
                disabled=full,
                on_click=_add_motif_from_form,
                args=(copy_id,),
            )
    if full:
        st.caption(_limit_help("motívumok", MAX_MOTIFS))


def render_arc_view(copy: Mapping[str, Any]) -> None:
    """Áttekintés: arányok, ív, motívumok egymás alatt."""
    st.markdown('<div class="ct-section">A beszéd íve</div>', unsafe_allow_html=True)
    if spoken_words(copy):
        st.markdown(arc_bar_html(copy), unsafe_allow_html=True)
    else:
        st.markdown(
            '<div class="ct-empty">Amint megírsz egy-egy kártyát, itt látszik, mennyi időt kap a beszédben.</div>',
            unsafe_allow_html=True,
        )
    html, set_count, _total = curve_html(copy)
    if set_count > 1:
        st.markdown(html, unsafe_allow_html=True)
    _render_dramaturgy(copy)
    if any(str(g.get("text") or "").strip() for g in copy.get("segments", [])):
        with st.expander("Történetív részletesen", expanded=False, icon=":material/timeline:", key="ct_exp_timeline"):
            st.markdown(timeline_html(copy), unsafe_allow_html=True)
    _render_motifs(copy)


# ---------------------------------------------------------------------------
# Halláspróba
# ---------------------------------------------------------------------------


# A próbajegyzet piszkozata nem widget-kulcsban él: a Streamlit a ki nem
# rajzolt widget állapotát eldobja, így nézetváltáskor elveszne a még el nem
# mentett szöveg. A widget minden kirajzoláskor innen töltődik.
_REHEARSAL_NOTE_KEY = "ct_rehearsal_own"
_REHEARSAL_DRAFT = "_ct_rehearsal_draft_own"


def _save_rehearsal(copy_id: str, scene_id: str) -> None:
    note = str(st.session_state.get(_REHEARSAL_NOTE_KEY) or st.session_state.get(_REHEARSAL_DRAFT) or "")
    if not note.strip():
        st.session_state[NOTICE_KEY] = "Írj legalább egy mondatot a próbáról."
        return
    saved = _run(add_rehearsal, copy_id, scope="scene" if scene_id else "full", scene_id=scene_id, own_impression=note)
    if saved:
        st.session_state[_REHEARSAL_NOTE_KEY] = ""
        st.session_state[_REHEARSAL_DRAFT] = ""
        st.session_state["_ct_rehearsal_saved"] = True


def hidden_image_ids() -> set[str]:
    """A Halláspróbán most elrejtett képi részletek — csak munkamenetben."""
    return set(st.session_state.get(HIDDEN_IMAGES_KEY) or ())


def _rehearsal_labels(copy: Mapping[str, Any]) -> dict[str, str]:
    """Próbálható részek: jelenetazonosító → a kártya címe."""
    labels: dict[str, str] = {}
    for index, unit in enumerate(copy.get("units", []), start=1):
        scenes = [
            s
            for s in scenes_for_unit(copy, unit["id"])
            if any(str(g.get("text") or "").strip() for g in segments_for_scene(copy, s["id"]))
        ]
        for number, scene in enumerate(scenes, start=1):
            part = str(scene.get("title") or "").strip() or f"{number}. rész"
            labels[scene["id"]] = f"{index}. {card_title(copy, index, unit)}" + (f" · {part}" if len(scenes) > 1 else "")
    return labels


def rehearsal_scene_id(copy: Mapping[str, Any]) -> str:
    """A Halláspróbán most próbált rész; üres, ha az egész beszéd."""
    current = st.session_state.get(REHEARSAL_SCENE_KEY)
    return current if current in _rehearsal_labels(copy) else ""


def _set_hidden(ids: set[str]) -> None:
    st.session_state[HIDDEN_IMAGES_KEY] = sorted(ids)


def _toggle_all_images(widget_key: str, image_ids: tuple[str, ...]) -> None:
    hidden = hidden_image_ids()
    if st.session_state.get(widget_key):
        hidden |= set(image_ids)
    else:
        hidden -= set(image_ids)
    _set_hidden(hidden)


def _toggle_one_image(widget_key: str, segment_id: str) -> None:
    hidden = hidden_image_ids()
    if st.session_state.get(widget_key):
        hidden.add(segment_id)
    else:
        hidden.discard(segment_id)
    _set_hidden(hidden)


def reset_rehearsal_state() -> None:
    """A nézet elhagyásakor: minden átmeneti elrejtés megszűnik."""
    for key in TRANSIENT_REHEARSAL_KEYS:
        st.session_state.pop(key, None)
    for key in [k for k in st.session_state.keys() if isinstance(k, str) and k.startswith("ct_hide_")]:
        st.session_state.pop(key, None)


@st.dialog("Halláspróba — olvasónézet", width="large")
def _reader_dialog(scene_id: str) -> None:
    table = normalize_cutting_table(st.session_state.get(CUTTING_TABLE_KEY))
    copy = active_working_copy(table) or {}
    if st.session_state.get(READER_SIZE_KEY) not in READING_SIZES:
        last = st.session_state.get("_ct_reader_size_last")
        st.session_state[READER_SIZE_KEY] = last if last in READING_SIZES else "l"
    st.session_state["_ct_reader_size_last"] = st.session_state[READER_SIZE_KEY]
    size = st.segmented_control(
        "Betűméret",
        list(READING_SIZES),
        format_func=READING_SIZES.get,
        key=READER_SIZE_KEY,
        selection_mode="single",
        label_visibility="collapsed",
    )
    html, _words, _hidden = reading_html(
        copy, scene_id=scene_id, hidden_ids=hidden_image_ids(), size=size or "l", focus=True
    )
    st.markdown(html or "*Itt még nincs elmondásra szánt szöveg.*", unsafe_allow_html=True)


def _render_no_image_trial(copy: Mapping[str, Any], scene_id: str) -> None:
    """Próba kép nélkül — elhagyható, összecsukva."""
    images = [
        segment
        for _u, scene, segment in ordered_segments(copy)
        if (not scene_id or scene["id"] == scene_id)
        and segment.get("is_image")
        and str(segment.get("text") or "").strip()
    ]
    image_ids = tuple(g["id"] for g in images)
    hidden = hidden_image_ids()
    with st.expander("Próba kép nélkül", expanded=False, icon=":material/image:", key="ct_exp_hide_images"):
        if not images:
            st.caption(
                "Megáll-e a beszéd a képek nélkül is? A kártya További beállításainál jelöld meg a képi részt, "
                "és itt átmenetileg elrejtheted."
            )
            return
        # Az összesített kapcsoló az egyedi elrejtésekből számolódik.
        _seed(NO_IMAGE_KEY, all(i in hidden for i in image_ids))
        st.toggle(
            "Minden kép elrejtése",
            key=NO_IMAGE_KEY,
            on_change=_toggle_all_images,
            args=(NO_IMAGE_KEY, image_ids),
        )
        for segment in images:
            key = f"ct_hide_{segment['id']}"
            _seed(key, segment["id"] in hidden)
            st.checkbox(
                _snippet(segment.get("text", ""), 12),
                key=key,
                on_change=_toggle_one_image,
                args=(key, segment["id"]),
            )
        st.caption("Csak erre a próbára; a nézet elhagyásakor minden kép visszakerül.")


def _render_rehearsal_notes(copy: Mapping[str, Any], scene_id: str, labels: Mapping[str, str]) -> None:
    copy_id = copy["id"]
    if st.session_state.pop("_ct_rehearsal_saved", False):
        st.toast("A próbajegyzet elmentve.")
    _seed(_REHEARSAL_NOTE_KEY, st.session_state.get(_REHEARSAL_DRAFT, ""))
    st.text_area(
        "Mit vettél észre?",
        key=_REHEARSAL_NOTE_KEY,
        on_change=_remember,
        args=(_REHEARSAL_NOTE_KEY, _REHEARSAL_DRAFT),
        height=80,
        max_chars=MAX_NOTE_CHARS,
        placeholder="Hol akadtál meg? Mi szólt erősebben, mint vártad?",
    )
    st.button("Jegyzet mentése", key="ct_rehearsal_save", on_click=_save_rehearsal, args=(copy_id, scene_id))
    rehearsals = list(reversed(copy.get("rehearsals", [])))
    if not rehearsals:
        return
    with st.expander(f"Korábbi próbák ({len(rehearsals)})", expanded=False, icon=":material/history:"):
        for rehearsal in rehearsals:
            when = str(rehearsal.get("created_at") or "").replace("T", " ")[:16]
            full = rehearsal.get("scope") == "full"
            what = "az egész beszéd" if full else labels.get(rehearsal.get("scene_id"), "egy korábbi rész")
            with st.container(border=True, key=f"ct_rehearsal_{rehearsal['id']}"):
                st.caption(f"{when} · {what}")
                if rehearsal.get("own_impression"):
                    st.write(rehearsal["own_impression"])
                if rehearsal.get("listener_feedback"):
                    st.markdown(f"*Hallgatói visszajelzés:* {rehearsal['listener_feedback']}")
                _delete_control(
                    copy_id=copy_id,
                    item_id=rehearsal["id"],
                    fn=delete_rehearsal,
                    label="Törlés",
                    question="Törlöd ezt a próbajegyzetet?",
                    needs_confirm=True,
                )


def render_rehearsal_view(copy: Mapping[str, Any]) -> None:
    labels = _rehearsal_labels(copy)
    scene_id = ""
    if len(labels) > 1:
        if st.session_state.get(REHEARSAL_SCENE_KEY) not in labels:
            st.session_state[REHEARSAL_SCENE_KEY] = ""
        scene_id = st.selectbox(
            "Mit próbálsz?",
            ["", *labels],
            format_func=lambda s: labels.get(s, "Az egész beszédet"),
            key=REHEARSAL_SCENE_KEY,
        )
    if not labels:
        st.markdown(
            '<div class="ct-empty">Itt olvashatod majd egyben, kezelőelemek nélkül, amit elmondanál. '
            "Írj előbb egy kártyán az „Ahogyan elmondanám” mezőbe.</div>",
            unsafe_allow_html=True,
        )
        return
    html, words, hidden_count = reading_html(copy, scene_id=scene_id, hidden_ids=hidden_image_ids())
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key="ct_reading_head"):
        meta = minutes_label(words)
        if hidden_count:
            meta += f" · {hidden_count} képi rész most elrejtve"
        st.caption(meta)
        if st.button("Olvasónézet", key="ct_reader_open", icon=":material/fullscreen:", type="tertiary"):
            _reader_dialog(scene_id)
    st.markdown(html or '<div class="ct-empty">Most minden rész el van rejtve.</div>', unsafe_allow_html=True)
    _render_no_image_trial(copy, scene_id)
    _render_rehearsal_notes(copy, scene_id, labels)


VIEW_RENDERERS: dict[str, Callable[[Mapping[str, Any]], None]] = {
    VIEW_SCENES: render_scenes_view,
    VIEW_ARC: render_arc_view,
    VIEW_REHEARSAL: render_rehearsal_view,
}


__all__ = [
    "DRAFT_KEY",
    "HIDDEN_IMAGES_KEY",
    "MOTIF_PICK_KEY",
    "NOTICE_KEY",
    "NO_IMAGE_KEY",
    "UNDO_KEY",
    "UNIT_PICK_KEY",
    "VIEW_ARC",
    "VIEW_GRID",
    "VIEW_ICONS",
    "VIEW_KEY",
    "VIEW_LABELS",
    "VIEW_RENDERERS",
    "VIEW_REHEARSAL",
    "VIEW_SCENES",
    "focused_motif_id",
    "hidden_image_ids",
    "mentor_view",
    "rehearsal_scene_id",
    "render_arc_view",
    "render_rehearsal_view",
    "render_scenes_view",
    "render_undo",
    "render_unit_strip",
    "reset_rehearsal_state",
    "run_operation",
    "selected_unit_id",
    "source_movement",
]
