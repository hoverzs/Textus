"""Vágóasztal — opcionális főfül az Igehirdetési műhely és az Íróasztal között.

1. fejlesztési egység: mellékhatásmentes belépés, menthető munkapéldány és
változásjelzés. 2. egység: a munkapéldány négy nézete (Jelenetek,
Történetív, Képrács, Halláspróba) a `cutting_table_views` modulban. A fül megnyitása semmit nem ír a projektbe, nem fogad el
javaslatot és nem indít MI-hívást. A shell egyetlen hívófüggvényt kaphat
(`mentor_generate_fn`), azt is csak a mentor élő módja használja, kizárólag
a „Kérdezem” gombra.
Tartós írás csak a felhasználó gombnyomására történik (munkapéldány
készítése, aktív munkapéldány váltása, átadás az Íróasztalra).

A későbbi, opcionális MI-mentorálás külön modulban, csak olvasva épülhet
a `cutting_table_data` szerkezetére — ez a modul nem függ tőle.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, MutableMapping

import streamlit as st

from bible_text_ui import render_bible_text_preview
from cutting_table_data import (
    CUTTING_TABLE_KEY,
    MAX_COPIES,
    active_working_copy,
    can_create_working_copy,
    create_working_copy,
    normalize_cutting_table,
    set_active_working_copy,
    storage_usage,
)
from cutting_table_source import (
    OUTLINE_MODEL_LABELS,
    SOURCE_LAYER_LABELS,
    SourceLayer,
    SourceOverview,
    build_source_overview,
    compare_copy_with_source,
)
from cutting_table_handoff import render_handoff
from cutting_table_mentor_ui import (
    MENTOR_CSS,
    mentor_available_in,
    mentor_enabled,
    render_mentor_panel,
    render_mentor_toggle,
)
from cutting_table_style import CUTTING_TABLE_CSS
from cutting_table_views import (
    NOTICE_KEY,
    VIEW_ICONS,
    VIEW_KEY,
    VIEW_LABELS,
    VIEW_RENDERERS,
    VIEW_REHEARSAL,
    VIEW_SCENES,
    render_unit_strip,
    reset_rehearsal_state,
)
from sermon_workshop_data import SERMON_WORKSHOP_KEY
from ui_components import (
    action_row,
    render_context_summary,
    render_empty_state,
    render_info_panel,
    render_page_intro,
    render_work_section,
    work_surface,
)

CUTTING_TABLE_MODE = "cutting_table"
CUTTING_TABLE_LABEL = "Vágóasztal"
CUTTING_TABLE_INTRO = (
    "Itt a vázlatod külön példányán kipróbálhatod, milyen képekkel és milyen "
    "sorrendben mondanád el az üzenetet. Ezt a lépést nyugodtan kihagyhatod. "
    "A Textus minden funkciója elérhető marad, és közvetlenül az Íróasztalon "
    "is folytathatod a munkát."
)

# Projektváltás / betöltés / új munka után a Vágóasztal felületi kulcsai
# (`ct_*` widgetek, `_ct_*` ideiglenes állapot) ürülnek, hogy a korábbi
# projekt választása ne szivárogjon át.
CUTTING_TABLE_RESYNC_FLAG = "_ct_ui_resync"
_UI_KEY_PREFIXES: tuple[str, ...] = ("ct_", "_ct_")

_KEY_SOURCE_LAYER = "ct_source_layer"
_KEY_NEW_COPY_LAYER = "ct_new_copy_layer"
_KEY_ACTIVE_COPY = "ct_active_copy"

_CHANGE_LABELS: dict[str, str] = {
    "added": "Új egység",
    "removed": "Kikerült egység",
    "retitled": "Új cím",
    "text_changed": "Módosult szöveg",
    "reordered": "Megváltozott sorrend",
}


def begin_cutting_table_resync(session_state: MutableMapping[str, Any]) -> None:
    session_state[CUTTING_TABLE_RESYNC_FLAG] = True


def _apply_cutting_table_resync_if_needed() -> None:
    if not st.session_state.pop(CUTTING_TABLE_RESYNC_FLAG, False):
        return
    for key in list(st.session_state.keys()):
        if isinstance(key, str) and key.startswith(_UI_KEY_PREFIXES):
            st.session_state.pop(key, None)


def _format_timestamp(value: str) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%Y.%m.%d. %H:%M")
    except (TypeError, ValueError):
        return value or "—"


def _copy_label(copy: dict[str, Any]) -> str:
    source = copy.get("source") or {}
    model = OUTLINE_MODEL_LABELS.get(source.get("model", ""), "Vázlat")
    layer = SOURCE_LAYER_LABELS.get(source.get("layer", ""), "")
    parts = [_format_timestamp(copy.get("created_at", "")), model]
    if layer:
        parts.append(layer.lower())
    return " · ".join(parts)


def _go_to_sermon_workshop() -> None:
    st.session_state["ui_mode"] = "sermon_workshop"


# ---------------------------------------------------------------------------
# Közös részek
# ---------------------------------------------------------------------------


def _render_context(overview: SourceOverview) -> None:
    """Igeszakasz és fő gondolat — csak olvasva, végig kéznél."""
    sw = st.session_state.get(SERMON_WORKSHOP_KEY)
    sw = sw if isinstance(sw, dict) else {}
    main_idea = str(sw.get("sermon_main_idea") or "").strip()
    render_context_summary(
        [
            ("Igehely", overview.reference or "—"),
            ("Az igehirdetés fő gondolata", main_idea or "—"),
        ]
    )
    render_bible_text_preview(expanded=False)


def _render_units(units: list[tuple[str, str, str]]) -> None:
    """Számozott egységsor: (cím, szöveg, eredeti cím) hármasok."""
    for index, (title, text, original_title) in enumerate(units, start=1):
        with st.expander(f"{index}. {title or 'Cím nélküli egység'}", expanded=False):
            if original_title and original_title != title:
                st.caption(f"Eredeti cím: {original_title}")
            if text.strip():
                st.write(text)
            else:
                st.caption("Ehhez az egységhez nincs szöveg a vázlatban.")


def _layer_option_label(layer: SourceLayer) -> str:
    label = f"{layer.label} ({len(layer.units)} egység)"
    return label if layer.fresh else f"{label} – korábbi állapotból"


def _choose_layer(overview: SourceOverview, *, key: str) -> SourceLayer:
    """Rétegválasztás csak akkor, ha két változat is van."""
    if not overview.needs_choice:
        return overview.layers[0]
    names = [layer.layer for layer in overview.layers]
    if st.session_state.get(key) not in names:
        st.session_state[key] = overview.default_layer
    chosen = st.radio(
        "Melyik változatból készüljön a munkapéldány?",
        names,
        format_func=lambda name: _layer_option_label(overview.layer(name)),
        key=key,
        horizontal=True,
    )
    return overview.layer(chosen) or overview.layers[0]


def _render_stale_note(layer: SourceLayer) -> None:
    if not layer.fresh:
        st.caption(
            "A kidolgozott vázlat a vázlatpontok egy korábbi állapotából "
            "készült. Ettől még dolgozhatsz belőle, de érdemes összevetni a "
            "mostani pontokkal."
        )


def _create_copy(overview: SourceOverview, layer: SourceLayer) -> None:
    create_working_copy(
        st.session_state,
        model=overview.model,
        layer=layer.layer,
        fingerprint=layer.fingerprint,
        reference=overview.reference,
        units=[unit.as_dict() for unit in layer.units],
    )
    st.session_state.pop(_KEY_ACTIVE_COPY, None)
    st.toast("Elkészült a munkapéldány. Az eredeti vázlat változatlan maradt.")
    st.rerun()


# ---------------------------------------------------------------------------
# Belépés munkapéldány nélkül
# ---------------------------------------------------------------------------


def _render_no_outline(overview: SourceOverview) -> None:
    if overview.has_pending_proposal:
        render_empty_state(
            title="Az Igehirdetési műhelyben döntésre váró javaslat van",
            body=(
                "Munkapéldány csak elfogadott vagy kézzel írt vázlatból "
                "készülhet. A javaslatról az Igehirdetési műhelyben dönthetsz."
            ),
        )
    else:
        render_empty_state(
            title="Még nincs vázlat, amiből munkapéldány készülhetne",
            body=(
                "Állítsd össze a vázlatodat az Igehirdetési műhelyben, "
                "utána itt kipróbálhatod a külön példányán."
            ),
        )
    with action_row("cutting_table_back"):
        st.button(
            "Vissza az Igehirdetési műhelybe",
            key="ct_back_to_sermon_workshop",
            on_click=_go_to_sermon_workshop,
        )


def _render_start(overview: SourceOverview) -> None:
    render_work_section(
        title="Munkapéldány készítése",
        body="Az eredeti vázlat érintetlen marad, a munkapéldány külön mentődik a projektben.",
        context=CUTTING_TABLE_LABEL,
    )
    with work_surface("cutting_table_start"):
        st.caption(f"Aktív vázlatmodell: {overview.model_label}")
        if overview.has_pending_proposal:
            render_info_panel(
                title="Döntésre váró javaslat",
                body=(
                    "Az Igehirdetési műhelyben függő MI-javaslat is van. Arról "
                    "ott dönthetsz, a munkapéldány csak az elfogadott tartalomból készül."
                ),
                tone="neutral",
            )
        layer = _choose_layer(overview, key=_KEY_SOURCE_LAYER)
        _render_stale_note(layer)
        _render_units(
            [(u.title, u.text, "") for u in layer.units]
        )
        with action_row("cutting_table_create"):
            if st.button("Munkapéldány készítése", type="primary", key="ct_create_copy"):
                _create_copy(overview, layer)


# ---------------------------------------------------------------------------
# Meglévő munkapéldány
# ---------------------------------------------------------------------------


def _on_active_copy_change() -> None:
    copy_id = st.session_state.get(_KEY_ACTIVE_COPY)
    if isinstance(copy_id, str) and copy_id:
        set_active_working_copy(st.session_state, copy_id)


def _render_copy_selector(table: dict[str, Any], copy: dict[str, Any]) -> None:
    copies = table["copies"]
    if len(copies) < 2:
        return
    # Sorszám: két, ugyanabban a percben készült példány is megkülönböztethető
    # legyen (azonos felirat mellett a választó nem tudna köztük váltani).
    labels = {
        c["id"]: f"{index}. munkapéldány · {_copy_label(c)}"
        for index, c in enumerate(copies, start=1)
    }
    # A tartós aktív példányból töltjük, a widget létrehozása előtt.
    st.session_state[_KEY_ACTIVE_COPY] = copy["id"]
    st.selectbox(
        "Munkapéldány",
        list(labels),
        format_func=labels.get,
        key=_KEY_ACTIVE_COPY,
        on_change=_on_active_copy_change,
        help="A korábbi munkapéldányok változatlanul megmaradnak és folytathatók.",
    )


def _render_source_status(copy: dict[str, Any], overview: SourceOverview) -> None:
    comparison = compare_copy_with_source(copy, overview)
    source = copy["source"]
    if comparison.status == "model_changed":
        render_info_panel(
            title="Másik vázlatmodell az aktív",
            body=(
                f"Ez a munkapéldány a(z) {OUTLINE_MODEL_LABELS.get(source['model'], 'korábbi')} "
                f"modellből készült, az Igehirdetési műhelyben most a(z) "
                f"{overview.model_label} az aktív. A munkapéldány változatlanul folytatható."
            ),
            tone="neutral",
        )
    elif comparison.status == "layer_missing":
        render_info_panel(
            title="A forrásváltozat most nem érhető el",
            body=(
                "A vázlatnak az a változata, amelyből ez a munkapéldány készült, "
                "jelenleg üres vagy nincs meg. A munkapéldány változatlanul folytatható."
            ),
            tone="neutral",
        )
    elif comparison.status == "changed":
        render_info_panel(
            title="Az eredeti vázlat azóta változott",
            body=(
                "A munkapéldányod változatlan. Alább megnézheted, mi módosult "
                "az eredeti vázlatban."
            ),
            tone="warning",
        )
        with st.expander("Mi változott az eredeti vázlatban?", expanded=False):
            for change in comparison.changes:
                label = _CHANGE_LABELS.get(change["kind"], "Változás")
                title = change["title"]
                st.markdown(f"**{label}**" + (f" — {title}" if title else ""))
                if change["kind"] == "retitled":
                    st.caption(f"Korábban: {change['old']}")
                elif change["kind"] == "text_changed":
                    st.caption("Korábban:")
                    st.write(change["old"] or "—")
                    st.caption("Most:")
                    st.write(change["new"] or "—")
                elif change["kind"] in ("added", "removed"):
                    body = change["new"] if change["kind"] == "added" else change["old"]
                    if body:
                        st.write(body)


def _render_new_copy_panel(table: dict[str, Any], overview: SourceOverview) -> None:
    if not overview.layers:
        return
    with st.expander("Új munkapéldány a mostani vázlatból", expanded=False):
        st.caption(
            "A mostani munkapéldány megmarad, és később is folytatható. "
            "Az új példány a vázlat jelenlegi állapotából készül."
        )
        if not can_create_working_copy(table):
            st.caption(
                f"Legfeljebb {MAX_COPIES} munkapéldány tárolható egy projektben."
            )
            return
        layer = _choose_layer(overview, key=_KEY_NEW_COPY_LAYER)
        _render_stale_note(layer)
        if st.button("Új munkapéldány készítése", key="ct_create_new_copy"):
            _create_copy(overview, layer)


def _render_storage_status(table: dict[str, Any], copy: dict[str, Any]) -> None:
    """Látható jelzés, mielőtt egy mentési korlát betelne (nincs csendes vágás)."""
    near = [
        row for row in storage_usage(table, copy) if row["limit"] and row["used"] >= 0.8 * row["limit"]
    ]
    if not near:
        return
    parts = []
    for row in near:
        if row["key"] == "bytes":
            parts.append(f"tárhely {round(row['used'] / 1000)} / {round(row['limit'] / 1000)} kB")
        else:
            parts.append(f"{row['label']} {row['used']} / {row['limit']}")
    render_info_panel(
        title="Közelítesz a munkapéldány mentési korlátjához",
        body=(
            "; ".join(parts)
            + ". A korlát elérésekor új elem nem vehető fel, a meglévők megmaradnak. "
            "Régi, már nem használt munkapéldányt vagy elemet törölve helyet szabadíthatsz fel."
        ),
        tone="warning",
    )


def _render_view_switch(copy: dict[str, Any], mentor_generate_fn: Callable[..., Any] | None = None) -> str:
    # Az aktív nézet újbóli érintése ne hagyja üresen a választót.
    if st.session_state.get(VIEW_KEY) not in VIEW_LABELS:
        last = st.session_state.get("_ct_view_last")
        st.session_state[VIEW_KEY] = last if last in VIEW_LABELS else VIEW_SCENES
    st.session_state["_ct_view_last"] = st.session_state[VIEW_KEY]
    if not mentor_enabled(mentor_generate_fn):
        # Kikapcsolt mentor (D9): pontosan a mentor nélküli felület.
        return _render_view_choice()
    # A Mentor gomb a választóval egy sorban, jobbra; keskeny kijelzőn a
    # 2×2-es rács alá kerül (CSS: `.st-key-ct_view_row`).
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="ct_view_row"):
        chosen = _render_view_choice()
        if mentor_available_in(chosen, mentor_generate_fn):
            render_mentor_toggle()
    return chosen


def _render_view_choice() -> str:
    # Keskeny kijelzőn a négy nézet egyenletes 2×2-es rácsba rendeződik
    # (CSS: `.st-key-ct_view_switch`); az értékek nem változnak.
    with st.container(key="ct_view_switch"):
        chosen = st.segmented_control(
            "Nézet",
            list(VIEW_LABELS),
            format_func=lambda view: f"{VIEW_ICONS[view]} {VIEW_LABELS[view]}",
            key=VIEW_KEY,
            selection_mode="single",
            label_visibility="collapsed",
        )
    return chosen if chosen in VIEW_LABELS else VIEW_SCENES


def _render_copy(
    table: dict[str, Any],
    copy: dict[str, Any],
    overview: SourceOverview,
    mentor_generate_fn: Callable[..., Any] | None = None,
) -> None:
    render_work_section(
        title="Munkapéldány",
        body=f"Készült: {_copy_label(copy)}",
        context=CUTTING_TABLE_LABEL,
    )
    with work_surface("cutting_table_copy"):
        _render_copy_selector(table, copy)
        _render_source_status(copy, overview)
        _render_storage_status(table, copy)
        notice = st.session_state.pop(NOTICE_KEY, None)
        if notice:
            st.warning(notice)
        # A beszéd egésze egy pillantásra, egyben navigáció — mind a négy
        # nézet fölött. Kártyára kattintva a vázlatpont jelenetei nyílnak meg.
        render_unit_strip(copy)
        view = _render_view_switch(copy, mentor_generate_fn)
        if view != VIEW_REHEARSAL:
            # A Halláspróba elrejtései látogatásonként átmenetiek.
            reset_rehearsal_state()
        render_mentor_panel(copy, view, mentor_generate_fn)
        with st.container(key=f"ct_view_{view}"):
            VIEW_RENDERERS[view](copy)
        render_handoff(copy)
    _render_new_copy_panel(table, overview)


# ---------------------------------------------------------------------------
# Belépési pont
# ---------------------------------------------------------------------------


def render_cutting_table_shell(*, mentor_generate_fn: Callable[..., Any] | None = None) -> None:
    """A Vágóasztal munkafelülete.

    Olvasáskor a tartós adatot csak normalizálja (nem írja vissza), így a
    fül megnyitása a projekt tartalmi ujjlenyomatát nem változtatja meg.

    ``mentor_generate_fn``: kizárólag a mentor élő módjához (az alkalmazás
    ``generate_text``-je). A shell maga sosem hívja; a mentor is csak a
    „Kérdezem” gombra, és csak ``[mentor] mode = "live"`` mellett.
    """
    _apply_cutting_table_resync_if_needed()
    st.markdown(CUTTING_TABLE_CSS, unsafe_allow_html=True)
    if mentor_enabled(mentor_generate_fn):
        st.markdown(MENTOR_CSS, unsafe_allow_html=True)
    render_page_intro(
        title=CUTTING_TABLE_LABEL,
        body=CUTTING_TABLE_INTRO,
        workspace_scope=True,
    )
    overview = build_source_overview(st.session_state)
    table = normalize_cutting_table(st.session_state.get(CUTTING_TABLE_KEY))
    _render_context(overview)

    copy = active_working_copy(table)
    if copy is not None:
        _render_copy(table, copy, overview, mentor_generate_fn)
    elif overview.layers:
        _render_start(overview)
    else:
        _render_no_outline(overview)


__all__ = [
    "CUTTING_TABLE_INTRO",
    "CUTTING_TABLE_LABEL",
    "CUTTING_TABLE_MODE",
    "CUTTING_TABLE_RESYNC_FLAG",
    "begin_cutting_table_resync",
    "render_cutting_table_shell",
]
