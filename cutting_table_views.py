"""Vágóasztal — a munkapéldány négy nézete (2. fejlesztési egység).

A nézetek fölött a vázlatpont-kártyák sora navigál.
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
    CUSTOM_ROLE,
    CUTTING_TABLE_KEY,
    DRAMATIC_ROLE_LABELS,
    DRAMATIC_ROLES,
    MAX_KEY_SENTENCE_CHARS,
    MAX_MOTIFS,
    MAX_NOTE_CHARS,
    MAX_OCCURRENCES,
    MAX_PASSAGE_CHARS,
    MAX_ROLE_CHARS,
    MAX_SCENES,
    MAX_SEGMENT_CHARS,
    MAX_SEGMENTS,
    MAX_TITLE_CHARS,
    MOTIF_DEVELOPMENT_LABELS,
    MOTIF_DEVELOPMENTS,
    SEGMENT_ORIGIN_LABELS,
    TENSION_LEVELS,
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
    active_working_copy,
    normalize_cutting_table,
    scene_role_label,
    scenes_for_unit,
    segments_for_scene,
    update_occurrence,
    update_scene,
    update_segment,
    update_unit,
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
# Visszafogott, egyszínű ikonok a nézetválasztóban.
VIEW_ICONS: dict[str, str] = {
    VIEW_SCENES: ":material/movie:",
    VIEW_ARC: ":material/timeline:",
    VIEW_GRID: ":material/grid_view:",
    VIEW_REHEARSAL: ":material/hearing:",
}

# Sima munkamenet-kulcs (nem widget): a kártyák gombjai állítják.
UNIT_PICK_KEY = "ct_unit_pick"
CARD_DETAILS_KEY = "ct_card_details"
CURVE_KEY = "ct_show_curve"
_CURVE_STORE = "_ct_show_curve"
# Képrács: a kiemelt motívum (újbóli érintéssel a kiemelés megszűnik).
MOTIF_PICK_KEY = "ct_grid_motif"
_MOTIF_STORE = "_ct_grid_motif"
TENSION_OPTIONS: tuple[int, ...] = TENSION_LEVELS
# Halláspróba — látogatásonként átmeneti állapot, a nézet elhagyásakor
# alaphelyzetbe áll; tartós adatot sosem ír. Egyetlen igazságforrás az
# elrejtett képi részletek halmaza; az összesített kapcsoló ebből számolódik.
NO_IMAGE_KEY = "ct_rehearsal_no_image"
HIDDEN_IMAGES_KEY = "_ct_hidden_images"
REHEARSAL_SCOPE_KEY = "ct_rehearsal_scope"
REHEARSAL_SCENE_KEY = "ct_rehearsal_scene"
READER_SIZE_KEY = "ct_reader_size"
TRANSIENT_REHEARSAL_KEYS: tuple[str, ...] = (NO_IMAGE_KEY, HIDDEN_IMAGES_KEY)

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


def _save_unit_field(copy_id: str, unit_id: str, field: str, widget_key: str) -> None:
    value = st.session_state.get(widget_key)
    _run(update_unit, copy_id, unit_id, **{field: "" if value is None else value})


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


def selected_unit_id(copy: Mapping[str, Any]) -> str:
    ids = [u["id"] for u in copy.get("units", [])]
    current = st.session_state.get(UNIT_PICK_KEY)
    return current if current in ids else (ids[0] if ids else "")


def _select_unit(unit_id: str) -> None:
    """Kártyára kattintás: a vázlatpont jelenetei nyílnak meg."""
    st.session_state[UNIT_PICK_KEY] = unit_id
    st.session_state[VIEW_KEY] = VIEW_SCENES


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
    with st.expander("Háttéranyag", expanded=False, icon=":material/menu_book:"):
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
# Vázlatpont-kártyák (navigáció minden nézet fölött)
# ---------------------------------------------------------------------------


def _card_label(index: int, unit: Mapping[str, Any], current: bool) -> str:
    title = _unit_title(index, unit).replace("[", "(").replace("]", ")")
    # A „Kiválasztva” jelzés a gomb feliratának része: billentyűzettel és
    # képernyőolvasóval is ez a kártya akadálymentes neve.
    return f"{index}. {title}" + (" :primary-badge[Kiválasztva]" if current else "")


def render_unit_strip(copy: Mapping[str, Any]) -> None:
    """A vázlatpontok kártyasora: áttekintés és navigáció egyben.

    Asztali nézetben a kártyák tördelődnek; keskeny kijelzőn vízszintesen
    görgethető filmszalag, a következő kártya kilóg a képből, és felirat jelzi,
    hogy további kártyák vannak.
    """
    units = copy.get("units", [])
    if not units:
        return
    current = selected_unit_id(copy)
    if CARD_DETAILS_KEY not in st.session_state:
        st.session_state[CARD_DETAILS_KEY] = True
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key="ct_strip_head"):
        st.markdown(
            '<div class="ct-strip-meta"><strong>A beszéd vázlatpontjai</strong> · '
            f"{len(units)} pont · {minutes_label(spoken_words(copy))}</div>",
            unsafe_allow_html=True,
        )
        st.toggle(
            "Kártyarészletek",
            key=CARD_DETAILS_KEY,
            help="Igehely, kulcsmondat és fő motívum a kártyákon. Kikapcsolva csak a cím és az állapot látszik.",
        )
    details = bool(st.session_state.get(CARD_DETAILS_KEY))
    if len(units) > 2:
        st.markdown(
            f'<div class="ct-strip-hint" aria-hidden="true">{len(units)} kártya · görgess oldalra a többiért →</div>',
            unsafe_allow_html=True,
        )
    with st.container(horizontal=True, gap=None, key="ct_strip"):
        for index, unit in enumerate(units, start=1):
            is_current = unit["id"] == current
            with st.container(key=f"ct_frame_{unit['id']}", width=196, gap=None):
                st.button(
                    _card_label(index, unit, is_current),
                    key=f"ct_card_{unit['id']}",
                    type="primary" if is_current else "secondary",
                    on_click=_select_unit,
                    args=(unit["id"],),
                )
                st.markdown(card_html(copy, unit, details=details, current=False), unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Jelenetek
# ---------------------------------------------------------------------------


def _render_unit_details(copy: Mapping[str, Any], index: int, unit: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    uid = unit["id"]
    filled = sum(bool(str(unit.get(f) or "").strip()) for f in ("passage", "key_sentence", "main_motif_id"))
    label = "Vázlatpont adatai" + (f" · {filled}/3 megadva" if filled else "")
    with st.expander(label, expanded=False, icon=":material/edit_note:", key=f"ct_exp_unit_{uid}"):
        for field, title, limit, placeholder, help_text in (
            ("working_title", "Munkacím", MAX_TITLE_CHARS, "", "Csak neked szól; a beszédben nem hangzik el."),
            ("passage", "Igehely", MAX_PASSAGE_CHARS, "pl. 2Sám 12,1–4", None),
        ):
            key = f"ct_unit_{field}_{uid}"
            _seed(key, unit.get(field, ""))
            st.text_input(
                title,
                key=key,
                max_chars=limit,
                placeholder=placeholder,
                help=help_text,
                on_change=_save_unit_field,
                args=(copy_id, uid, field, key),
            )
        key = f"ct_unit_key_sentence_{uid}"
        _seed(key, unit.get("key_sentence", ""))
        st.text_area(
            "Kulcsmondat",
            key=key,
            height=68,
            max_chars=MAX_KEY_SENTENCE_CHARS,
            placeholder="Az a mondat, amelyet a hallgató ebből a pontból hazavisz.",
            on_change=_save_unit_field,
            args=(copy_id, uid, "key_sentence", key),
        )
        motifs = {m["id"]: m["name"] for m in copy.get("motifs", [])}
        if motifs:
            key = f"ct_unit_main_motif_id_{uid}"
            current = unit.get("main_motif_id", "")
            _seed(key, current if current in motifs else "")
            st.selectbox(
                "Fő motívum",
                [""] + list(motifs),
                format_func=lambda mid: motifs.get(mid, "Nincs kiválasztva"),
                key=key,
                help="A Képrács motívumai közül; átnevezéskor a kártyán is frissül.",
                on_change=_save_unit_field,
                args=(copy_id, uid, "main_motif_id", key),
            )
        else:
            st.caption("Fő motívumot akkor választhatsz, ha a Képrács nézetben már felvettél motívumot.")
        units = copy["units"]
        with st.container(horizontal=True, gap="small"):
            st.button(
                "Előrébb",
                key=f"ct_unit_up_{uid}",
                icon=":material/arrow_back:",
                disabled=index == 1,
                on_click=_run,
                args=(move_unit, copy_id, uid, -1),
                help="A vázlatpont előrébb kerül a munkapéldányban.",
            )
            st.button(
                "Hátrébb",
                key=f"ct_unit_down_{uid}",
                icon=":material/arrow_forward:",
                disabled=index == len(units),
                on_click=_run,
                args=(move_unit, copy_id, uid, 1),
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


# A változó feliratú (számlálót mutató) lenyílók kulcsot kapnak: különben a
# Streamlit új elemnek tekintené őket, és minden módosítás után bezáródnának.


def _render_helper_question(scene_id: str) -> None:
    index = int(st.session_state.get(f"_ct_q_{scene_id}", 0)) % len(HELPER_QUESTIONS)
    situation, question = HELPER_QUESTIONS[index]
    with st.expander(
        f"Segítő kérdés · {situation}", expanded=False, icon=":material/help_outline:", key=f"ct_exp_help_{scene_id}"
    ):
        st.markdown(f"*{question}*")
        st.button("Másik kérdés", key=f"ct_q_next_{scene_id}", on_click=_next_question, args=(scene_id,))
        st.caption("Nem kell válaszolnod rá; csak a gondolkodást segíti.")


_SEGMENT_FLAGS: tuple[tuple[str, str, str], ...] = (
    ("is_image", "Képi mondat", "A Halláspróbán ez a részlet átmenetileg elrejthető."),
    ("turn", "Fordulat", "Itt változik meg az addig hallottak értelme."),
    ("gospel", "Örömhír", "Itt szólal meg az evangélium."),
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


def _render_segment_menu(copy: Mapping[str, Any], segment: Mapping[str, Any], position: int, count: int) -> None:
    """Egy részlet jelölései, eredete, jegyzetei és mozgatása — egy
    kis felugró panelben, hogy a jelenet alapnézete csak a szöveg legyen."""
    copy_id = copy["id"]
    gid = segment["id"]
    with st.popover("Jelölések", icon=":material/more_horiz:", type="tertiary", key=f"ct_seg_menu_{gid}"):
        st.caption("Mindegyik elhagyható; ugyanaz a részlet lehet egyszerre Fordulat és Örömhír is.")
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
        origin_key = f"ct_seg_origin_{gid}"
        _seed(origin_key, segment.get("origin", ""))
        st.selectbox(
            "Eredet",
            ("",) + SEGMENT_ORIGINS,
            format_func=lambda o: SEGMENT_ORIGIN_LABELS.get(o, "Nincs megjelölve"),
            key=origin_key,
            help="Neked szóló jelölés. Csak a kategória mehet át a mentornak, "
            "és csak akkor, ha az előnézetben külön bekapcsolod.",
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
            question="Törlöd ezt a részletet a jegyzeteivel együtt?",
            needs_confirm=bool(
                str(segment.get("text") or "").strip() or segment.get("private_note") or segment.get("source_note")
            ),
        )


def _render_development_pills(copy_id: str, occurrence: Mapping[str, Any]) -> None:
    oid = occurrence["id"]
    key = f"ct_occ_development_{oid}"
    current = occurrence.get("development", "")
    _seed(key, current if current in MOTIF_DEVELOPMENTS else None)
    st.pills(
        "Kézi minősítés (elhagyható)",
        MOTIF_DEVELOPMENTS,
        format_func=MOTIF_DEVELOPMENT_LABELS.get,
        key=key,
        selection_mode="single",
        help="A rendszer ezt nem találja ki: csak te jelölheted. Újbóli érintésre a jelölés megszűnik.",
        on_change=_save_field,
        args=(update_occurrence, copy_id, oid, "development", key),
    )


def _render_occurrence_fields(copy: Mapping[str, Any], occurrence: Mapping[str, Any]) -> None:
    """Egy motívum-előfordulás mezői — a jeleneten és a rácsban ugyanaz a rekord."""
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
    _render_development_pills(copy_id, occurrence)


def _render_scene_motifs(copy: Mapping[str, Any], unit: Mapping[str, Any], scene: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    motifs = {m["id"]: m for m in copy.get("motifs", [])}
    occurrences = [o for o in copy.get("occurrences", []) if o.get("scene_id") == scene["id"]]
    label = "Motívumok" + (f" · {len(occurrences)}" if occurrences else "")
    with st.expander(label, expanded=False, icon=":material/diamond:", key=f"ct_exp_motifs_{scene['id']}"):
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


def _save_tension(copy_id: str, scene_id: str, widget_key: str) -> None:
    _run(update_scene, copy_id, scene_id, tension=st.session_state.get(widget_key) or 0)


def _render_dramaturgy_fields(copy: Mapping[str, Any], scene: Mapping[str, Any], prefix: str) -> None:
    """Feszültség (1–5) és dramaturgiai szerep — mindkettő elhagyható, és
    független a Fordulat/Örömhír jelöléstől."""
    copy_id = copy["id"]
    sid = scene["id"]
    tension_key = f"{prefix}_tension_{sid}"
    _seed(tension_key, scene.get("tension") or None)
    st.pills(
        "Feszültség",
        TENSION_OPTIONS,
        key=tension_key,
        selection_mode="single",
        help="1 = nyugodt, 5 = legfeszültebb. Újbóli érintésre a megadás törlődik.",
        on_change=_save_tension,
        args=(copy_id, sid, tension_key),
    )
    role_key = f"{prefix}_role_{sid}"
    _seed(role_key, scene.get("role", "") if scene.get("role", "") in DRAMATIC_ROLES else "")
    st.selectbox(
        "Dramaturgiai szerep",
        ("",) + DRAMATIC_ROLES,
        format_func=lambda r: DRAMATIC_ROLE_LABELS.get(r, "Nincs megadva"),
        key=role_key,
        on_change=_save_field,
        args=(update_scene, copy_id, sid, "role", role_key),
    )
    if scene.get("role") == CUSTOM_ROLE:
        custom_key = f"{prefix}_role_custom_{sid}"
        _seed(custom_key, scene.get("role_custom", ""))
        st.text_input(
            "Saját megnevezés",
            key=custom_key,
            max_chars=MAX_ROLE_CHARS,
            placeholder="pl. Csend, Tanúságtétel",
            on_change=_save_field,
            args=(update_scene, copy_id, sid, "role_custom", custom_key),
        )


def _dramaturgy_summary(scene: Mapping[str, Any]) -> str:
    parts = []
    if scene.get("tension"):
        parts.append(f"feszültség {int(scene['tension'])}")
    role = scene_role_label(scene)
    if role:
        parts.append(role)
    return "Dramaturgia" + (" · " + " · ".join(parts) if parts else "")


def _render_scene_menu(copy: Mapping[str, Any], scene: Mapping[str, Any], position: int, count: int) -> None:
    copy_id = copy["id"]
    sid = scene["id"]
    segments = segments_for_scene(copy, sid)
    with st.popover("Jelenet", icon=":material/more_horiz:", key=f"ct_scene_menu_{sid}",
                    help="Jelenet áthelyezése vagy törlése"):
        with st.container(horizontal=True, gap="small"):
            st.button(
                "Fel",
                key=f"ct_scene_up_{sid}",
                icon=":material/arrow_upward:",
                disabled=position == 1,
                on_click=_run,
                args=(move_scene, copy_id, sid, -1),
            )
            st.button(
                "Le",
                key=f"ct_scene_down_{sid}",
                icon=":material/arrow_downward:",
                disabled=position == count,
                on_click=_run,
                args=(move_scene, copy_id, sid, 1),
            )
        has_content = any(
            str(g.get("text") or "").strip() or g.get("private_note") or g.get("source_note") for g in segments
        ) or any(scene.get(f) for f in ("title", "perspective", "sensory_detail", "note"))
        _delete_control(
            copy_id=copy_id,
            item_id=sid,
            fn=delete_scene,
            label="Jelenet törlése",
            question="Törlöd a jelenetet minden részletével? A motívumjegyzetek megmaradnak, a vázlatponthoz kötve.",
            needs_confirm=bool(has_content),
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
        with st.container(horizontal=True, gap="small", vertical_alignment="bottom"):
            title_key = f"ct_scene_title_{sid}"
            _seed(title_key, scene.get("title", ""))
            st.text_input(
                f"{position}. jelenet",
                key=title_key,
                max_chars=MAX_TITLE_CHARS,
                placeholder="Rövid munkacím — nem hangzik el",
                on_change=_save_field,
                args=(update_scene, copy_id, sid, "title", title_key),
            )
            _render_scene_menu(copy, scene, position, count)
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
            with st.container(
                horizontal=True, gap="small", vertical_alignment="center", key=f"ct_seg_row_{segment['id']}"
            ):
                flags = _segment_flags_html(segment)
                if flags:
                    st.markdown(flags, unsafe_allow_html=True)
                _render_segment_menu(copy, segment, index + 1, len(segments))
        segments_full = _full(copy, "segments", MAX_SEGMENTS)
        st.button(
            "Részlet",
            key=f"ct_seg_add_{sid}",
            icon=":material/add:",
            type="tertiary",
            disabled=segments_full,
            help=_limit_help("szövegrészek", MAX_SEGMENTS)
            if segments_full
            else "Külön mondat vagy kép — így külön jelölhető és próbálható.",
            on_click=_run,
            args=(add_segment, copy_id, sid),
        )
        _render_helper_question(sid)
        filled = sum(bool(str(scene.get(f) or "").strip()) for f in ("perspective", "sensory_detail", "note"))
        with st.expander(
            "Nézőpont és érzékelés" + (f" · {filled}/3" if filled else ""),
            expanded=False,
            icon=":material/visibility:",
            key=f"ct_exp_view_{sid}",
        ):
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
        with st.expander(
            _dramaturgy_summary(scene), expanded=False, icon=":material/show_chart:", key=f"ct_exp_drama_{sid}"
        ):
            _render_dramaturgy_fields(copy, scene, "ct_scene")
            st.caption("Mindkettő elhagyható. A Történetív görbéje csak a megadott értékeket rajzolja ki.")
        _render_scene_motifs(copy, unit, scene)


def render_scenes_view(copy: Mapping[str, Any]) -> None:
    units = copy.get("units", [])
    if not units:
        return
    ids = [u["id"] for u in units]
    unit_id = selected_unit_id(copy)
    index = ids.index(unit_id) + 1
    unit = units[index - 1]
    copy_id = copy["id"]
    st.markdown(f"##### {index}\\. {_unit_title(index, unit)}")
    _render_original(copy, unit)
    left, right = st.columns(2, gap="small")
    with left:
        _render_unit_details(copy, index, unit)
    with right:
        _render_background(copy, unit)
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
        icon=":material/add:",
        type="primary" if not scenes else "secondary",
        disabled=full,
        help=_limit_help("jelenetek", MAX_SCENES) if full else None,
        on_click=_run,
        args=(add_scene, copy_id, unit_id),
    )


# ---------------------------------------------------------------------------
# Történetív
# ---------------------------------------------------------------------------


def _remember(widget_key: str, store_key: str) -> None:
    st.session_state[store_key] = st.session_state.get(widget_key)


def render_arc_view(copy: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    st.markdown(arc_bar_html(copy), unsafe_allow_html=True)
    st.caption(
        "A sáv a vázlatpontok elmondott szövegének arányát mutatja; rajta a Fordulat és "
        "az Örömhír helye. Jelölés nélkül is teljes lehet a beszéd."
    )
    _seed(CURVE_KEY, bool(st.session_state.get(_CURVE_STORE)))
    show_curve = st.toggle(
        "Dramaturgiai görbe",
        key=CURVE_KEY,
        on_change=_remember,
        args=(CURVE_KEY, _CURVE_STORE),
        help="A jelenetekhez kézzel adott feszültségértékek, ugyanazon a tengelyen, mint a sáv.",
    )
    if show_curve:
        html, set_count, total = curve_html(copy)
        if not total:
            st.caption("Még nincs jelenet; a görbe a jelenetek feszültségértékeiből rajzolódik.")
        else:
            st.markdown(html, unsafe_allow_html=True)
            if set_count == 0:
                note = (
                    "Még egy jelenetnek sincs feszültségértéke. Lent, vagy a jelenet "
                    "Dramaturgia részében adhatod meg."
                )
            else:
                note = f"{set_count} / {total} jelenetnek van feszültségértéke."
                if set_count < total:
                    note += " A megadatlanok a görbe alatt, szaggatott karikával jelennek meg — nem nulla értékként."
            st.markdown(f'<div class="ct-curve-legend">{note}</div>', unsafe_allow_html=True)
    st.markdown(timeline_html(copy), unsafe_allow_html=True)

    unit_numbers = {u["id"]: i for i, u in enumerate(copy.get("units", []), start=1)}
    scenes = [(unit, scene) for unit in copy.get("units", []) for scene in scenes_for_unit(copy, unit["id"])]
    if scenes:
        with st.expander("Feszültség és szerep jelenetenként", expanded=False, icon=":material/show_chart:"):
            st.caption("Mindkettő elhagyható, és független a Fordulat/Örömhír jelöléstől.")
            for unit, scene in scenes:
                number = unit_numbers[unit["id"]]
                title = str(scene.get("title") or "").strip() or "Cím nélküli jelenet"
                with st.container(border=True, key=f"ct_arc_scene_{scene['id']}"):
                    st.markdown(f"**{number}\\. {_unit_title(number, unit)}** · {title}")
                    _render_dramaturgy_fields(copy, scene, "ct_arc")

    triples = [t for t in ordered_segments(copy) if str(t[2].get("text") or "").strip()]
    with st.expander("Fordulat és Örömhír megjelölése", expanded=False, icon=":material/flag:"):
        if not triples:
            st.caption("Előbb írj legalább egy részletet a Jelenetek nézetben.")
            return
        st.caption(
            "Ugyanaz a részlet lehet mindkettő, bármelyik sorrendben, vagy egyik sem. "
            "Ha csak egy mondatot jelölnél, vedd fel külön részletként a Jelenetek nézetben."
        )
        current_unit = None
        for unit, scene, segment in triples:
            if unit["id"] != current_unit:
                current_unit = unit["id"]
                number = unit_numbers[unit["id"]]
                st.markdown(f"**{number}\\. {_unit_title(number, unit)}**")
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


def focused_motif_id(copy: Mapping[str, Any]) -> str:
    ids = {m["id"] for m in copy.get("motifs", [])}
    value = st.session_state.get(_MOTIF_STORE)
    return value if value in ids else ""


def _render_motif_editor(copy: Mapping[str, Any], motif: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    motif_id = motif["id"]
    with st.expander("A motívum neve", expanded=False, icon=":material/edit:"):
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
        auto = " · ".join(AUTO_MARK_LABELS[m] for m in entry["marks"] if m in AUTO_MARK_LABELS)
        scenes = scenes_for_unit(copy, unit["id"])
        scene_titles = {"": "Az egész pont"}
        scene_titles.update(
            {s["id"]: (str(s.get("title") or "").strip() or f"{n}. jelenet") for n, s in enumerate(scenes, start=1)}
        )
        add_kwargs = dict(
            key=f"ct_occ_add_{motif_id}_{unit['id']}",
            icon=":material/add:",
            disabled=occurrences_full,
            help=_limit_help("motívum-előfordulások", MAX_OCCURRENCES) if occurrences_full else None,
            on_click=_run,
            args=(add_occurrence, copy_id, motif_id, unit["id"]),
        )
        if not entry["occurrences"]:
            with st.container(
                horizontal=True, gap="small", vertical_alignment="center", key=f"ct_track_{motif_id}_{unit['id']}"
            ):
                st.caption(f"{index}\\. {_unit_title(index, unit)} — itt nem jelenik meg")
                st.button("Itt is megjelenik", type="tertiary", **add_kwargs)
            continue
        with st.container(border=True, key=f"ct_track_{motif_id}_{unit['id']}"):
            st.markdown(f"**{index}\\. {_unit_title(index, unit)}**" + (f" — *{auto}*" if auto else ""))
            for occurrence in entry["occurrences"]:
                oid = occurrence["id"]
                scene_key = f"ct_occ_scene_{oid}"
                current_scene = occurrence.get("scene_id", "")
                _seed(scene_key, current_scene if current_scene in scene_titles else "")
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
            st.button("Még egyszer megjelenik itt", type="tertiary", **add_kwargs)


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
                icon=":material/add:",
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

    names = {m["id"]: m["name"] for m in motifs}
    _seed(MOTIF_PICK_KEY, focused_motif_id(copy) or None)
    focus = st.pills(
        "Motívum kiemelése",
        list(names),
        format_func=names.get,
        key=MOTIF_PICK_KEY,
        selection_mode="single",
        on_change=_remember,
        args=(MOTIF_PICK_KEY, _MOTIF_STORE),
        help=(
            "A kiválasztott motívum útja kiemelkedik, és alatta szerkesztheted. "
            "Újbóli érintésre a kiemelés megszűnik."
        ),
    )
    focus = focus if focus in names else ""
    if focus:
        st.markdown(motif_path_html(copy, focus), unsafe_allow_html=True)
    st.markdown(grid_html(copy, focus_motif_id=focus), unsafe_allow_html=True)
    st.caption(
        "Automatikus jelzés: Megjelenik (első előfordulás) · Visszatér (kihagyás után). "
        "Elmélyül, Átértelmeződik, Beteljesedik: csak kézzel, az előfordulásnál."
    )
    if not focus:
        st.caption("Egy motívum útjának szerkesztéséhez válaszd ki fent.")
        return
    st.markdown(f"**„{names[focus]}” útja**")
    _render_motif_editor(copy, next(m for m in motifs if m["id"] == focus))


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


def hidden_image_ids() -> set[str]:
    """A Halláspróbán most elrejtett képi részletek — csak munkamenetben."""
    return set(st.session_state.get(HIDDEN_IMAGES_KEY) or ())


def rehearsal_scene_id(copy: Mapping[str, Any]) -> str:
    """A Halláspróbán most próbált jelenet; üres, ha az egész beszéd."""
    if st.session_state.get(REHEARSAL_SCOPE_KEY) != "scene":
        return ""
    ids = [s["id"] for u in copy.get("units", []) for s in scenes_for_unit(copy, u["id"])]
    current = st.session_state.get(REHEARSAL_SCENE_KEY)
    return current if current in ids else (ids[0] if ids else "")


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


def render_rehearsal_view(copy: Mapping[str, Any]) -> None:
    copy_id = copy["id"]
    scenes = [(unit, scene) for unit in copy.get("units", []) for scene in scenes_for_unit(copy, unit["id"])]
    unit_numbers = {u["id"]: i for i, u in enumerate(copy.get("units", []), start=1)}
    scope_key = REHEARSAL_SCOPE_KEY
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
        pick_key = REHEARSAL_SCENE_KEY
        if st.session_state.get(pick_key) not in labels:
            st.session_state[pick_key] = next(iter(labels))
        scene_id = st.selectbox("Jelenet", list(labels), format_func=labels.get, key=pick_key)

    images = [
        segment
        for _u, scene, segment in ordered_segments(copy)
        if (not scene_id or scene["id"] == scene_id)
        and segment.get("is_image")
        and str(segment.get("text") or "").strip()
    ]
    image_ids = tuple(g["id"] for g in images)
    hidden = hidden_image_ids()
    # Az összesített kapcsoló az egyedi elrejtésekből számolódik: akkor áll
    # bekapcsolva, ha a próbált rész minden képi mondata el van rejtve.
    _seed(NO_IMAGE_KEY, bool(image_ids) and all(i in hidden for i in image_ids))
    st.toggle(
        "Próba kép nélkül",
        key=NO_IMAGE_KEY,
        disabled=not image_ids,
        on_change=_toggle_all_images,
        args=(NO_IMAGE_KEY, image_ids),
        help="A „Képi mondat” jelölésű részleteket rejti el, átmenetileg. A munkapéldány nem változik.",
    )
    if not image_ids:
        st.caption("Ebben a részben nincs képi mondatnak jelölt részlet.")
    else:
        count_hidden = sum(1 for i in image_ids if i in hidden)
        with st.expander(
            f"Képek egyenként · {count_hidden}/{len(image_ids)} elrejtve",
            expanded=False,
            icon=":material/image:",
            key="ct_exp_hide_images",
        ):
            st.caption("Csak erre a próbára; a nézet elhagyásakor minden kép visszakerül.")
            for segment in images:
                key = f"ct_hide_{segment['id']}"
                _seed(key, segment["id"] in hidden)
                st.checkbox(
                    _snippet(segment.get("text", ""), 12),
                    key=key,
                    on_change=_toggle_one_image,
                    args=(key, segment["id"]),
                )
    html, words, hidden_count = reading_html(copy, scene_id=scene_id, hidden_ids=hidden)
    if not html:
        st.caption("Itt még nincs elmondásra szánt szöveg. A Jelenetek nézetben írhatsz.")
    else:
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            meta = minutes_label(words)
            if hidden_count:
                meta += f" · {hidden_count} képi részlet most elrejtve"
            st.caption(meta)
            if st.button(
                "Olvasónézet",
                key="ct_reader_open",
                icon=":material/fullscreen:",
                type="tertiary",
                help="Tiszta, nagyítható olvasás, kezelőelemek nélkül.",
            ):
                _reader_dialog(scene_id)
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
        with st.expander(f"Korábbi próbák ({len(rehearsals)})", expanded=False, icon=":material/history:"):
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
    "CARD_DETAILS_KEY",
    "CURVE_KEY",
    "HELPER_QUESTIONS",
    "HIDDEN_IMAGES_KEY",
    "MOTIF_PICK_KEY",
    "NOTICE_KEY",
    "NO_IMAGE_KEY",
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
    "rehearsal_scene_id",
    "render_arc_view",
    "render_grid_view",
    "render_rehearsal_view",
    "render_scenes_view",
    "render_unit_strip",
    "reset_rehearsal_state",
    "selected_unit_id",
]
