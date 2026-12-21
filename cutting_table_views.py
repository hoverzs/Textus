"""Vágóasztal — a munkapéldány négy nézete (2. fejlesztési egység).

Jelenetek, Történetív és Képrács ugyanannak az anyagnak három nézete: mind
ugyanazokat a tartós rekordokat (`cutting_table_data`) olvassák és írják,
saját másolat nélkül. A Halláspróba csak olvas (plusz külön próbajegyzet).

Widget-minta (a rugalmas vázlatszerkesztő bevált mintája): minden mező
kirajzolás előtt a tartós adatból töltődik, és `on_change`-re azonnal oda
ment — így nézet- vagy fülváltáskor sem marad le el nem mentett szöveg,
és egyik nézet sem láthat elavult értéket.

Semmilyen kitöltési sorrendet, képhasználatot vagy módszert nem követel:
minden mező és jelölés elhagyható, egy kép nélküli, érvelő beszéd is teljes.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

import streamlit as st

from cutting_table_data import (
    MAX_MOTIFS,
    MAX_NOTE_CHARS,
    MAX_OCCURRENCES,
    MAX_SCENES,
    MAX_SEGMENT_CHARS,
    MAX_SEGMENTS,
    MAX_TITLE_CHARS,
    SEGMENT_ORIGIN_LABELS,
    SEGMENT_ORIGINS,
    CuttingTableLimitError,
    add_motif,
    add_occurrence,
    add_rehearsal,
    add_scene,
    add_segment,
    delete_motif,
    delete_occurrence,
    delete_rehearsal,
    delete_scene,
    delete_segment,
    motif_track,
    move_scene,
    move_segment,
    move_unit,
    ordered_segments,
    rename_motif,
    rename_unit,
    scenes_for_unit,
    segments_for_scene,
    update_occurrence,
    update_scene,
    update_segment,
)
from cutting_table_style import (
    arc_bar_html,
    grid_html,
    minutes_label,
    reading_html,
    timeline_html,
)
from sermon_workshop_data import SERMON_WORKSHOP_KEY

NOTICE_KEY = "_ct_notice"

VIEW_KEY = "ct_view"
VIEW_SCENES = "scenes"
VIEW_ARC = "arc"
VIEW_GRID = "grid"
VIEW_REHEARSAL = "rehearsal"
VIEW_LABELS: dict[str, str] = {
    VIEW_SCENES: "Jelenetek",
    VIEW_ARC: "Történetív",
    VIEW_GRID: "Képrács",
    VIEW_REHEARSAL: "Halláspróba",
}

UNIT_PICK_KEY = "ct_unit_pick"
# A kép nélküli próba látogatásonként átmeneti: a nézet elhagyásakor a
# felület alaphelyzetbe állítja (különben a kapcsoló kikapcsoltnak látszhatna,
# miközben a szerver még elrejti a képeket).
NO_IMAGE_KEY = "ct_rehearsal_no_image"
MOTIF_PICK_KEY = "ct_grid_motif"

# Segítő kérdések — egyszerre egy látszik, válasz nem kötelező.
HELPER_QUESTIONS: tuple[tuple[str, str], ...] = (
    ("Nézőpont", "Kinek a helyéről figyeled a történetet? Mit veszel így észre?"),
    (
        "Érzékelhető részlet",
        "Melyik egyetlen mozdulat vagy hang elég ahhoz, hogy a hallgató maga elé képzelje a jelenetet?",
    ),
    ("Felfedezés", "Mit ismerhet fel a hallgató, ha itt még nem mondod ki a következtetést?"),
    ("A hasonlat határa", "Mit sugallhat a kép, amit az ige már nem mond? Hol engeded el?"),
    (
        "Hangos próba",
        "Mit tudott visszamondani a hallgató a saját szavaival? Mit fogalmaznál most másként?",
    ),
)

_SUPPORT_LABELS: tuple[tuple[str, str], ...] = (
    ("Szövegi kapaszkodó", "exegetical_support"),
    ("Eredeti nyelvi támasz", "original_language_support"),
    ("Történeti/teológiai támasz", "historical_theological_support"),
    ("Illusztrációs irány", "illustration_direction"),
    ("Alkalmazási irány", "application_direction"),
)


# ---------------------------------------------------------------------------
# Közös segédek
# ---------------------------------------------------------------------------


def _run(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
    """Adatművelet futtatása; korlát vagy hiba esetén látható üzenet, adat-
    változás nélkül (a műveletek előbb ellenőriznek, csak utána írnak)."""
    try:
        fn(st.session_state, *args, **kwargs)
    except CuttingTableLimitError as exc:
        st.session_state[NOTICE_KEY] = str(exc)
    except ValueError as exc:
        st.session_state[NOTICE_KEY] = f"A művelet nem sikerült: {exc}"


def _save_field(fn: Callable[..., Any], copy_id: str, item_id: str, field: str, widget_key: str) -> None:
    _run(fn, copy_id, item_id, **{field: st.session_state.get(widget_key)})


def _save_unit_title(copy_id: str, unit_id: str, widget_key: str) -> None:
    _run(rename_unit, copy_id, unit_id, st.session_state.get(widget_key) or "")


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


def _unit_title(index: int, unit: Mapping[str, Any]) -> str:
    return str(unit.get("working_title") or "").strip() or f"{index}. vázlatpont"


def _snippet(text: str, words: int = 9) -> str:
    parts = str(text or "").split()
    if not parts:
        return "(üres részlet)"
    return " ".join(parts[:words]) + (" …" if len(parts) > words else "")


def _sticky_pick(key: str, ids: list[str]) -> str:
    """Egyválasztós csempe, amely a kijelölt elem újbóli érintésére sem
    marad üresen: ilyenkor az utolsó érvényes választás marad meg."""
    last_key = f"_{key}_last"
    current = st.session_state.get(key)
    if current not in ids:
        current = st.session_state.get(last_key)
        if current not in ids:
            current = ids[0] if ids else ""
        st.session_state[key] = current
    st.session_state[last_key] = current
    return current


def selected_unit_id(copy: Mapping[str, Any]) -> str:
    ids = [u["id"] for u in copy.get("units", [])]
    current = st.session_state.get(UNIT_PICK_KEY)
    if current in ids:
        return current
    last = st.session_state.get(f"_{UNIT_PICK_KEY}_last")
    return last if last in ids else (ids[0] if ids else "")


# ---------------------------------------------------------------------------
# Háttéranyag — helyben, csak olvasva, másolat nélkül
# ---------------------------------------------------------------------------


def _source_movement(copy: Mapping[str, Any], unit: Mapping[str, Any]) -> Mapping[str, Any] | None:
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
    support = _support_lines(_source_movement(copy, unit))
    general = _global_background()
    with st.expander("Háttéranyag", expanded=False):
        st.caption("Csak olvasható; a projektben összegyűjtött anyagból, másolat nélkül.")
        if support:
            st.markdown("**Ehhez a ponthoz**")
            for label, text in support:
                st.markdown(f"*{label}:* {text}")
        for label, text in general:
            st.markdown(f"**{label}**")
            st.markdown(text)
        if not support and not general:
            st.caption("Ehhez a projekthez még nincs összegyűjtött háttéranyag.")


# ---------------------------------------------------------------------------
# Jelenetek
# ---------------------------------------------------------------------------


def _render_unit_header(copy: Mapping[str, Any], index: int, unit: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    key = f"ct_unit_title_{unit['id']}"
    _seed(key, unit.get("working_title", ""))
    st.text_input(
        "Munkacím",
        key=key,
        max_chars=MAX_TITLE_CHARS,
        on_change=_save_unit_title,
        args=(copy_id, unit["id"], key),
        help="Csak neked szól; a beszédben nem hangzik el.",
    )
    units = copy["units"]
    with st.container(horizontal=True, gap="small"):
        st.button(
            "Fel",
            key=f"ct_unit_up_{unit['id']}",
            disabled=index == 1,
            on_click=_run,
            args=(move_unit, copy_id, unit["id"], -1),
            help="A vázlatpont előrébb kerül a munkapéldányban.",
        )
        st.button(
            "Le",
            key=f"ct_unit_down_{unit['id']}",
            disabled=index == len(units),
            on_click=_run,
            args=(move_unit, copy_id, unit["id"], 1),
            help="A vázlatpont hátrébb kerül a munkapéldányban.",
        )


def _render_original(copy: Mapping[str, Any], unit: Mapping[str, Any]) -> None:
    from html import escape

    originals = {u["source_key"]: u for u in copy.get("source", {}).get("units", [])}
    original = originals.get(unit.get("source_key"), {})
    text = str(original.get("text") or "").strip()
    title = str(original.get("title") or "").strip()
    body = escape(text).replace("\n", "<br>") if text else "<em>Ehhez a ponthoz nincs szöveg a vázlatban.</em>"
    st.markdown(
        '<div class="ct-original">'
        f'<div class="ct-original-title">Eredeti vázlat{(" · " + escape(title)) if title else ""}</div>'
        f"{body}</div>",
        unsafe_allow_html=True,
    )


def _next_question(scene_id: str) -> None:
    key = f"_ct_q_{scene_id}"
    st.session_state[key] = (int(st.session_state.get(key, 0)) + 1) % len(HELPER_QUESTIONS)


def _render_helper_question(scene_id: str) -> None:
    index = int(st.session_state.get(f"_ct_q_{scene_id}", 0)) % len(HELPER_QUESTIONS)
    situation, question = HELPER_QUESTIONS[index]
    st.markdown(f"**Segítő kérdés · {situation}**")
    st.markdown(f"*{question}*")
    st.button("Másik kérdés", key=f"ct_q_next_{scene_id}", on_click=_next_question, args=(scene_id,))
    st.caption("Nem kell válaszolnod rá; csak gondolkodást segít.")


def _render_segment_details(copy: Mapping[str, Any], scene_id: str, segments: list[dict[str, Any]]) -> None:
    copy_id = copy["id"]
    for position, segment in enumerate(segments, start=1):
        gid = segment["id"]
        with st.container(border=True, key=f"ct_seg_box_{gid}"):
            st.caption(f"{position}\\. részlet · {_snippet(segment.get('text', ''))}")
            with st.container(horizontal=True, gap="small"):
                for field, label, help_text in (
                    ("is_image", "Képi mondat", "A kép nélküli próbán ez a részlet átmenetileg elrejthető."),
                    ("turn", "Fordulat", "Itt változik meg az addig hallottak értelme."),
                    ("gospel", "Örömhír", "Itt szólal meg az evangélium."),
                ):
                    key = f"ct_seg_{field}_{gid}"
                    _seed(key, bool(segment.get(field)))
                    st.checkbox(
                        label,
                        key=key,
                        help=help_text,
                        on_change=_save_field,
                        args=(update_segment, copy_id, gid, field, key),
                    )
            origin_key = f"ct_seg_origin_{gid}"
            _seed(origin_key, segment.get("origin", ""))
            st.selectbox(
                "Eredet (csak neked)",
                ("",) + SEGMENT_ORIGINS,
                format_func=lambda o: SEGMENT_ORIGIN_LABELS.get(o, "Nincs megjelölve"),
                key=origin_key,
                on_change=_save_field,
                args=(update_segment, copy_id, gid, "origin", origin_key),
            )
            source_key = f"ct_seg_source_note_{gid}"
            _seed(source_key, segment.get("source_note", ""))
            st.text_input(
                "Forráshely",
                key=source_key,
                max_chars=MAX_NOTE_CHARS,
                placeholder="pl. 2Sám 12,7 vagy egy könyv, beszélgetés",
                on_change=_save_field,
                args=(update_segment, copy_id, gid, "source_note", source_key),
            )
            note_key = f"ct_seg_private_note_{gid}"
            _seed(note_key, segment.get("private_note", ""))
            st.text_area(
                "Saját megjegyzés",
                key=note_key,
                height=68,
                max_chars=MAX_NOTE_CHARS,
                placeholder="Belső jegyzet — sosem kerül a beszédbe.",
                on_change=_save_field,
                args=(update_segment, copy_id, gid, "private_note", note_key),
            )
            with st.container(horizontal=True, gap="small"):
                st.button(
                    "Fel",
                    key=f"ct_seg_up_{gid}",
                    disabled=position == 1,
                    on_click=_run,
                    args=(move_segment, copy_id, gid, -1),
                )
                st.button(
                    "Le",
                    key=f"ct_seg_down_{gid}",
                    disabled=position == len(segments),
                    on_click=_run,
                    args=(move_segment, copy_id, gid, 1),
                )
                _delete_control(
                    copy_id=copy_id,
                    item_id=gid,
                    fn=delete_segment,
                    label="Részlet törlése",
                    question="Törlöd ezt a részletet a jegyzeteivel együtt?",
                    needs_confirm=bool(
                        str(segment.get("text") or "").strip()
                        or segment.get("private_note")
                        or segment.get("source_note")
                    ),
                )


def _render_occurrence_fields(copy: Mapping[str, Any], occurrence: Mapping[str, Any]) -> None:
    """Egy motívum-előfordulás mezői — a kártyán és a rácsban ugyanaz a rekord."""
    copy_id = copy["id"]
    oid = occurrence["id"]
    for field, label, placeholder in (
        ("appearance", "Hogyan jelenik meg?", "pl. a bárányt elveszik a szegénytől"),
        ("meaning", "Mit értünk meg általa?", "pl. Dávid még kívülről ítél"),
    ):
        key = f"ct_occ_{field}_{oid}"
        _seed(key, occurrence.get(field, ""))
        st.text_area(
            label,
            key=key,
            height=68,
            max_chars=MAX_NOTE_CHARS,
            placeholder=placeholder,
            on_change=_save_field,
            args=(update_occurrence, copy_id, oid, field, key),
        )


def _render_scene_motifs(copy: Mapping[str, Any], unit: Mapping[str, Any], scene: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    motifs = {m["id"]: m for m in copy.get("motifs", [])}
    st.markdown("**Motívumok ebben a jelenetben**")
    occurrences = [o for o in copy.get("occurrences", []) if o.get("scene_id") == scene["id"]]
    for occurrence in occurrences:
        name = motifs.get(occurrence["motif_id"], {}).get("name", "Motívum")
        with st.container(border=True, key=f"ct_scene_occ_{occurrence['id']}"):
            st.markdown(f"**{name}**")
            _render_occurrence_fields(copy, occurrence)
            _delete_control(
                copy_id=copy_id,
                item_id=occurrence["id"],
                fn=delete_occurrence,
                label="Leválasztás",
                question="Törlöd a motívum ezen előfordulását a jegyzeteivel együtt?",
                needs_confirm=bool(occurrence.get("appearance") or occurrence.get("meaning")),
            )
    if not motifs:
        st.caption("Motívumot a Képrács nézetben vehetsz fel; utána itt is hozzákapcsolhatod.")
        return
    pick_key = f"ct_scene_motif_pick_{scene['id']}"
    if st.session_state.get(pick_key) not in motifs:
        st.session_state[pick_key] = next(iter(motifs))
    with st.container(horizontal=True, gap="small", vertical_alignment="bottom"):
        st.selectbox(
            "Motívum",
            list(motifs),
            format_func=lambda mid: motifs[mid]["name"],
            key=pick_key,
        )
        st.button(
            "Hozzákapcsolás",
            key=f"ct_scene_motif_add_{scene['id']}",
            disabled=_full(copy, "occurrences", MAX_OCCURRENCES),
            on_click=lambda: _run(
                add_occurrence,
                copy_id,
                st.session_state.get(pick_key),
                unit["id"],
                scene_id=scene["id"],
            ),
        )


def _render_scene_card(
    copy: Mapping[str, Any],
    unit: Mapping[str, Any],
    scene: Mapping[str, Any],
    position: int,
    count: int,
) -> None:
    copy_id = copy["id"]
    sid = scene["id"]
    segments = segments_for_scene(copy, sid)
    with st.container(border=True, key=f"ct_scene_{sid}"):
        title_key = f"ct_scene_title_{sid}"
        _seed(title_key, scene.get("title", ""))
        st.text_input(
            "Jelenet",
            key=title_key,
            max_chars=MAX_TITLE_CHARS,
            placeholder="Rövid munkacím — nem hangzik el",
            on_change=_save_field,
            args=(update_scene, copy_id, sid, "title", title_key),
        )
        for index, segment in enumerate(segments):
            key = f"ct_seg_text_{segment['id']}"
            _seed(key, segment.get("text", ""))
            st.text_area(
                "Így mondanám el" if index == 0 else f"Folytatás · {index + 1}. részlet",
                key=key,
                height=104,
                max_chars=MAX_SEGMENT_CHARS,
                placeholder="Ahogyan a hallgatók előtt elmondanád…",
                on_change=_save_field,
                args=(update_segment, copy_id, segment["id"], "text", key),
            )
            flags = [
                label
                for field, label in (("is_image", "Kép"), ("turn", "Fordulat"), ("gospel", "Örömhír"))
                if segment.get(field)
            ]
            if flags:
                st.caption(" · ".join(flags))
        with st.container(horizontal=True, gap="small"):
            st.button(
                "Részlet hozzáadása",
                key=f"ct_seg_add_{sid}",
                disabled=_full(copy, "segments", MAX_SEGMENTS),
                help=_limit_help("szövegrészek", MAX_SEGMENTS) if _full(copy, "segments", MAX_SEGMENTS) else
                "Külön mondat vagy kép — így külön jelölhető és próbálható.",
                on_click=_run,
                args=(add_segment, copy_id, sid),
            )
            st.button(
                "Fel",
                key=f"ct_scene_up_{sid}",
                disabled=position == 1,
                on_click=_run,
                args=(move_scene, copy_id, sid, -1),
            )
            st.button(
                "Le",
                key=f"ct_scene_down_{sid}",
                disabled=position == count,
                on_click=_run,
                args=(move_scene, copy_id, sid, 1),
            )
        with st.expander("Kérdések, jelölések és jegyzetek", expanded=False):
            _render_helper_question(sid)
            st.divider()
            for field, label, placeholder in (
                ("perspective", "Nézőpont", "Kinek a szemével látjuk a jelenetet?"),
                ("sensory_detail", "Érzékelhető részlet", "Egy mozdulat, hang, illat…"),
                ("note", "Jegyzet", "Bármi, ami eszedbe jut — csak neked szól."),
            ):
                key = f"ct_scene_{field}_{sid}"
                _seed(key, scene.get(field, ""))
                st.text_area(
                    label,
                    key=key,
                    height=68,
                    max_chars=MAX_NOTE_CHARS,
                    placeholder=placeholder,
                    on_change=_save_field,
                    args=(update_scene, copy_id, sid, field, key),
                )
            st.divider()
            st.markdown("**Részletek**")
            st.caption(
                "Jelöld, ha egy részlet kép, fordulat vagy örömhír. Mindegyik elhagyható; "
                "ugyanaz a részlet lehet egyszerre Fordulat és Örömhír is."
            )
            _render_segment_details(copy, sid, segments)
            st.divider()
            _render_scene_motifs(copy, unit, scene)
            st.divider()
            has_content = any(
                str(g.get("text") or "").strip() or g.get("private_note") or g.get("source_note")
                for g in segments
            ) or any(scene.get(f) for f in ("title", "perspective", "sensory_detail", "note"))
            _delete_control(
                copy_id=copy_id,
                item_id=sid,
                fn=delete_scene,
                label="Jelenet törlése",
                question=(
                    "Törlöd a jelenetet minden részletével? A motívumjegyzetek megmaradnak, "
                    "a vázlatponthoz kötve."
                ),
                needs_confirm=bool(has_content),
            )


def render_scenes_view(copy: Mapping[str, Any]) -> None:
    units = copy.get("units", [])
    if not units:
        return
    ids = [u["id"] for u in units]
    _sticky_pick(UNIT_PICK_KEY, ids)
    titles = {u["id"]: f"{i}. {_unit_title(i, u)}" for i, u in enumerate(units, start=1)}
    st.pills("Vázlatpont", ids, format_func=titles.get, key=UNIT_PICK_KEY, selection_mode="single")
    unit_id = selected_unit_id(copy)
    index = ids.index(unit_id) + 1
    unit = units[index - 1]
    copy_id = copy["id"]

    left, right = st.columns([2, 3], gap="large")
    with left:
        _render_original(copy, unit)
        with st.expander("Munkacím és sorrend", expanded=False):
            _render_unit_header(copy, index, unit)
        _render_background(copy, unit)
    with right:
        scenes = scenes_for_unit(copy, unit_id)
        if not scenes:
            st.caption(
                "Ehhez a ponthoz még nincs jelenet. Nem kötelező: vehetsz fel egyet vagy "
                "többet, ha itt képpel, történettel vagy egy megfogalmazással kísérleteznél."
            )
        for position, scene in enumerate(scenes, start=1):
            _render_scene_card(copy, unit, scene, position, len(scenes))
        full = _full(copy, "scenes", MAX_SCENES) or _full(copy, "segments", MAX_SEGMENTS)
        st.button(
            "Új jelenet ehhez a ponthoz",
            key=f"ct_scene_add_{unit_id}",
            type="primary" if not scenes else "secondary",
            disabled=full,
            help=_limit_help("jelenetek", MAX_SCENES) if full else None,
            on_click=_run,
            args=(add_scene, copy_id, unit_id),
        )


# ---------------------------------------------------------------------------
# Történetív
# ---------------------------------------------------------------------------


def render_arc_view(copy: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    st.markdown(arc_bar_html(copy), unsafe_allow_html=True)
    st.caption(
        "A sáv a vázlatpontok elmondott szövegének arányát mutatja; rajta a Fordulat és "
        "az Örömhír helye. Jelölés nélkül is teljes lehet a beszéd."
    )
    st.markdown(timeline_html(copy), unsafe_allow_html=True)
    triples = [t for t in ordered_segments(copy) if str(t[2].get("text") or "").strip()]
    with st.expander("Fordulat és Örömhír megjelölése", expanded=False):
        if not triples:
            st.caption("Előbb írj legalább egy részletet a Jelenetek nézetben.")
            return
        st.caption(
            "Ugyanaz a részlet lehet mindkettő, bármelyik sorrendben, vagy egyik sem. "
            "Ha csak egy mondatot jelölnél, vedd fel külön részletként a Jelenetek nézetben."
        )
        current_unit = None
        unit_numbers = {u["id"]: i for i, u in enumerate(copy.get("units", []), start=1)}
        for unit, scene, segment in triples:
            if unit["id"] != current_unit:
                current_unit = unit["id"]
                number = unit_numbers[unit["id"]]
                st.markdown(f"**{number}. {_unit_title(number, unit)}**")
            gid = segment["id"]
            with st.container(border=True, key=f"ct_arc_row_{gid}"):
                st.markdown(_snippet(segment.get("text", ""), 24))
                with st.container(horizontal=True, gap="small"):
                    for field, label in (("turn", "Fordulat"), ("gospel", "Örömhír")):
                        key = f"ct_arc_{field}_{gid}"
                        _seed(key, bool(segment.get(field)))
                        st.checkbox(
                            label,
                            key=key,
                            on_change=_save_field,
                            args=(update_segment, copy_id, gid, field, key),
                        )


# ---------------------------------------------------------------------------
# Képrács
# ---------------------------------------------------------------------------


def _add_motif_from_form(copy_id: str) -> None:
    name = str(st.session_state.get("ct_new_motif_name") or "").strip()
    if not name:
        st.session_state[NOTICE_KEY] = "Adj nevet a motívumnak."
        return
    before = st.session_state.get(NOTICE_KEY)
    _run(add_motif, copy_id, name)
    if st.session_state.get(NOTICE_KEY) == before:
        st.session_state["ct_new_motif_name"] = ""


def render_grid_view(copy: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    motifs = copy.get("motifs", [])
    full = _full(copy, "motifs", MAX_MOTIFS)
    with st.form("ct_new_motif_form", border=False):
        with st.container(horizontal=True, gap="small", vertical_alignment="bottom"):
            st.text_input(
                "Új motívum",
                key="ct_new_motif_name",
                max_chars=MAX_TITLE_CHARS,
                placeholder="pl. bárány, ágy, víz, kenyér",
                disabled=full,
            )
            st.form_submit_button(
                "Felvétel",
                disabled=full,
                on_click=_add_motif_from_form,
                args=(copy_id,),
            )
    if full:
        st.caption(_limit_help("motívumok", MAX_MOTIFS))
    if not motifs:
        st.caption(
            "A rács sorai az általad megnevezett motívumok, oszlopai a vázlatpontok. "
            "Nem kötelező: egy kép nélküli, érvelő beszédhez nem kell motívum."
        )
        return

    st.markdown(grid_html(copy), unsafe_allow_html=True)
    st.caption("Jelzések: első · visszatér (kihagyás után) · új jelentés (eltér az előzőtől).")

    ids = [m["id"] for m in motifs]
    _sticky_pick(MOTIF_PICK_KEY, ids)
    names = {m["id"]: m["name"] for m in motifs}
    st.pills("Motívum útja", ids, format_func=names.get, key=MOTIF_PICK_KEY, selection_mode="single")
    motif_id = st.session_state.get(MOTIF_PICK_KEY)
    motif_id = motif_id if motif_id in ids else ids[0]
    motif = next(m for m in motifs if m["id"] == motif_id)

    with st.expander("A motívum neve", expanded=False):
        name_key = f"ct_motif_name_{motif_id}"
        _seed(name_key, motif["name"])
        st.text_input(
            "Név",
            key=name_key,
            max_chars=MAX_TITLE_CHARS,
            on_change=_save_motif_name,
            args=(copy_id, motif_id, name_key),
        )
        _delete_control(
            copy_id=copy_id,
            item_id=motif_id,
            fn=delete_motif,
            label="Motívum törlése",
            question="Törlöd a motívumot és minden előfordulását a jegyzetekkel együtt?",
            needs_confirm=any(o.get("motif_id") == motif_id for o in copy.get("occurrences", [])),
        )

    occurrences_full = _full(copy, "occurrences", MAX_OCCURRENCES)
    for index, entry in enumerate(motif_track(copy, motif_id), start=1):
        unit = entry["unit"]
        marks = {"first": "első", "return": "visszatér", "shift": "új jelentés"}
        mark_text = " · ".join(marks[m] for m in entry["marks"] if m in marks)
        scenes = scenes_for_unit(copy, unit["id"])
        scene_titles = {"": "Az egész pont"}
        scene_titles.update(
            {s["id"]: (str(s.get("title") or "").strip() or f"{n}. jelenet") for n, s in enumerate(scenes, start=1)}
        )
        add_kwargs = dict(
            key=f"ct_occ_add_{motif_id}_{unit['id']}",
            disabled=occurrences_full,
            help=_limit_help("motívum-előfordulások", MAX_OCCURRENCES) if occurrences_full else None,
            on_click=_run,
            args=(add_occurrence, copy_id, motif_id, unit["id"]),
        )
        if not entry["occurrences"]:
            # Ahol a motívum nem jelenik meg: egyetlen tömör sor.
            with st.container(
                horizontal=True, gap="small", vertical_alignment="center", key=f"ct_track_{motif_id}_{unit['id']}"
            ):
                st.caption(f"{index}\\. {_unit_title(index, unit)} — itt nem jelenik meg")
                st.button("Itt is megjelenik", **add_kwargs)
            continue
        with st.container(border=True, key=f"ct_track_{motif_id}_{unit['id']}"):
            st.markdown(
                f"**{index}. {_unit_title(index, unit)}**" + (f" — *{mark_text}*" if mark_text else "")
            )
            for occurrence in entry["occurrences"]:
                oid = occurrence["id"]
                scene_key = f"ct_occ_scene_{oid}"
                _seed(scene_key, occurrence.get("scene_id", "") if occurrence.get("scene_id", "") in scene_titles else "")
                st.selectbox(
                    "Hol?",
                    list(scene_titles),
                    format_func=scene_titles.get,
                    key=scene_key,
                    on_change=_save_field,
                    args=(update_occurrence, copy_id, oid, "scene_id", scene_key),
                )
                _render_occurrence_fields(copy, occurrence)
                _delete_control(
                    copy_id=copy_id,
                    item_id=oid,
                    fn=delete_occurrence,
                    label="Előfordulás törlése",
                    question="Törlöd ezt az előfordulást a jegyzeteivel együtt?",
                    needs_confirm=bool(occurrence.get("appearance") or occurrence.get("meaning")),
                )
            st.button("Még egyszer megjelenik itt", **add_kwargs)


# ---------------------------------------------------------------------------
# Halláspróba
# ---------------------------------------------------------------------------


# A próbajegyzet piszkozata nem widget-kulcsban él: a Streamlit a ki nem
# rajzolt widget állapotát eldobja, így nézetváltáskor elveszne a még el nem
# mentett szöveg. A widget minden kirajzoláskor innen töltődik.
_REHEARSAL_DRAFTS: dict[str, str] = {
    "ct_rehearsal_own": "_ct_rehearsal_draft_own",
    "ct_rehearsal_heard": "_ct_rehearsal_draft_heard",
}


def _keep_rehearsal_draft(widget_key: str) -> None:
    st.session_state[_REHEARSAL_DRAFTS[widget_key]] = st.session_state.get(widget_key, "")


def _rehearsal_text(widget_key: str) -> str:
    if widget_key in st.session_state:
        return str(st.session_state.get(widget_key) or "")
    return str(st.session_state.get(_REHEARSAL_DRAFTS[widget_key]) or "")


def _save_rehearsal(copy_id: str, scope: str, scene_id: str) -> None:
    own = _rehearsal_text("ct_rehearsal_own")
    heard = _rehearsal_text("ct_rehearsal_heard")
    if not str(own).strip() and not str(heard).strip():
        st.session_state[NOTICE_KEY] = "Írj legalább egy benyomást vagy visszajelzést."
        return
    before = st.session_state.get(NOTICE_KEY)
    _run(
        add_rehearsal,
        copy_id,
        scope=scope,
        scene_id=scene_id,
        own_impression=own,
        listener_feedback=heard,
    )
    if st.session_state.get(NOTICE_KEY) == before:
        for widget_key, draft_key in _REHEARSAL_DRAFTS.items():
            st.session_state[widget_key] = ""
            st.session_state[draft_key] = ""
        st.session_state["_ct_rehearsal_saved"] = True


def render_rehearsal_view(copy: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    scenes = [
        (unit, scene)
        for unit in copy.get("units", [])
        for scene in scenes_for_unit(copy, unit["id"])
    ]
    unit_numbers = {u["id"]: i for i, u in enumerate(copy.get("units", []), start=1)}
    scope_key = "ct_rehearsal_scope"
    if st.session_state.get(scope_key) not in ("full", "scene"):
        st.session_state[scope_key] = "full"
    scope = st.radio(
        "Mit próbálsz?",
        ("full", "scene"),
        format_func={"full": "Az egész beszédet", "scene": "Egy jelenetet"}.get,
        key=scope_key,
        horizontal=True,
    )
    scene_id = ""
    if scope == "scene":
        if not scenes:
            st.caption("Még nincs jelenet.")
            return
        labels = {
            scene["id"]: (
                f"{unit_numbers[unit['id']]}. "
                f"{str(scene.get('title') or '').strip() or 'Cím nélküli jelenet'}"
            )
            for unit, scene in scenes
        }
        pick_key = "ct_rehearsal_scene"
        if st.session_state.get(pick_key) not in labels:
            st.session_state[pick_key] = next(iter(labels))
        scene_id = st.selectbox("Jelenet", list(labels), format_func=labels.get, key=pick_key)

    has_images = any(
        segment.get("is_image") and str(segment.get("text") or "").strip()
        for _u, scene, segment in ordered_segments(copy)
        if not scene_id or scene["id"] == scene_id
    )
    hide = st.toggle(
        "Próba kép nélkül",
        key=NO_IMAGE_KEY,
        disabled=not has_images,
        help="Csak a „Képi mondat” jelölésű részleteket rejti el, átmenetileg. A munkapéldány nem változik.",
    )
    if not has_images:
        st.caption("Ebben a részben nincs képi mondatnak jelölt részlet.")
    html, words, hidden = reading_html(copy, scene_id=scene_id, hide_images=bool(hide and has_images))
    if not html:
        st.caption("Itt még nincs elmondásra szánt szöveg. A Jelenetek nézetben írhatsz.")
    else:
        meta = minutes_label(words)
        if hidden:
            meta += f" · {hidden} képi részlet most elrejtve"
        st.caption(meta)
        st.markdown(html, unsafe_allow_html=True)

    st.markdown("**A próba után**")
    if st.session_state.pop("_ct_rehearsal_saved", False):
        st.success("A próbajegyzet elmentve.")
    for widget_key, draft_key in _REHEARSAL_DRAFTS.items():
        _seed(widget_key, st.session_state.get(draft_key, ""))
    with st.container(border=True, key="ct_rehearsal_notes"):
        st.text_area(
            "Saját benyomásom",
            key="ct_rehearsal_own",
            on_change=_keep_rehearsal_draft,
            args=("ct_rehearsal_own",),
            height=80,
            max_chars=MAX_NOTE_CHARS,
            placeholder="Hol akadtál meg? Mi szólt erősebben, mint vártad?",
        )
        st.text_area(
            "Amit a hallgató visszamondott",
            key="ct_rehearsal_heard",
            on_change=_keep_rehearsal_draft,
            args=("ct_rehearsal_heard",),
            height=80,
            max_chars=MAX_NOTE_CHARS,
            placeholder="A hallgató saját szavaival — ha volt próbahallgatód.",
        )
        st.button(
            "Próbajegyzet mentése",
            key="ct_rehearsal_save",
            on_click=_save_rehearsal,
            args=(copy_id, scope, scene_id),
        )
    rehearsals = list(reversed(copy.get("rehearsals", [])))
    if rehearsals:
        scene_labels = {s["id"]: str(s.get("title") or "").strip() or "jelenet" for _u, s in scenes}
        with st.expander(f"Korábbi próbák ({len(rehearsals)})", expanded=False):
            for rehearsal in rehearsals:
                when = str(rehearsal.get("created_at") or "").replace("T", " ")[:16]
                what = (
                    "egész beszéd"
                    if rehearsal.get("scope") == "full"
                    else f"jelenet: {scene_labels.get(rehearsal.get('scene_id'), 'törölt jelenet')}"
                )
                with st.container(border=True, key=f"ct_rehearsal_{rehearsal['id']}"):
                    st.caption(f"{when} · {what}")
                    if rehearsal.get("own_impression"):
                        st.markdown(f"*Saját benyomás:* {rehearsal['own_impression']}")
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


VIEW_RENDERERS: dict[str, Callable[[Mapping[str, Any]], None]] = {
    VIEW_SCENES: render_scenes_view,
    VIEW_ARC: render_arc_view,
    VIEW_GRID: render_grid_view,
    VIEW_REHEARSAL: render_rehearsal_view,
}


__all__ = [
    "HELPER_QUESTIONS",
    "NOTICE_KEY",
    "NO_IMAGE_KEY",
    "VIEW_KEY",
    "VIEW_LABELS",
    "VIEW_RENDERERS",
    "VIEW_SCENES",
    "render_arc_view",
    "render_grid_view",
    "render_rehearsal_view",
    "render_scenes_view",
    "selected_unit_id",
]
