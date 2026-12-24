"""Vágóasztal — opcionális főfül az Igehirdetési műhely és az Íróasztal között.

Egy gondolat képszerű, élőszóban természetes megfogalmazása. A vázlat pontjai
azonnal kártyaként jelennek meg; vázlat nélkül egyetlen üres kártya fogad.

A fül megnyitása semmit nem ír a projektbe, nem fogad el javaslatot és nem
indít MI-hívást. A munkapéldány a háttérben, az első módosításkor mentődik
(`cutting_table_views._run`). A shell egyetlen hívófüggvényt kaphat
(`mentor_generate_fn`), azt is csak a mentor élő módja használja, kizárólag a
„Kérdezem” gombra.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, MutableMapping

import streamlit as st

from cutting_table_data import (
    CUTTING_TABLE_KEY,
    MAX_COPIES,
    active_working_copy,
    append_source_units,
    can_create_working_copy,
    create_working_copy,
    draft_working_copy,
    normalize_cutting_table,
    set_active_working_copy,
    storage_usage,
)
from cutting_table_handoff import render_handoff
from cutting_table_idea_ui import render_idea_box
from cutting_table_mentor_ui import (
    MENTOR_CSS,
    mentor_available_in,
    mentor_enabled,
    render_mentor_panel,
    render_mentor_toggle,
)
from cutting_table_source import (
    OUTLINE_MODEL_LABELS,
    SOURCE_LAYER_LABELS,
    SourceComparison,
    SourceLayer,
    SourceOverview,
    build_source_overview,
    compare_copy_with_source,
)
from cutting_table_style import CUTTING_TABLE_CSS
from cutting_table_views import (
    DRAFT_KEY,
    NOTICE_KEY,
    UNDO_KEY,
    UNIT_PICK_KEY,
    VIEW_ARC,
    VIEW_ICONS,
    VIEW_KEY,
    VIEW_LABELS,
    VIEW_REHEARSAL,
    VIEW_RENDERERS,
    VIEW_SCENES,
    mentor_view,
    render_undo,
    render_unit_strip,
    reset_rehearsal_state,
    run_operation,
)
from sermon_workshop_data import SERMON_WORKSHOP_KEY
from ui_components import render_context_summary, render_info_panel, render_page_intro, work_surface

CUTTING_TABLE_MODE = "cutting_table"
CUTTING_TABLE_LABEL = "Vágóasztal"
CUTTING_TABLE_INTRO = (
    "Ötletek a képszerű, élő beszédhez. Olvasgasd őket, vagy írd le alattuk, mit szeretnél elmondani. "
    "Ezt a lépést nyugodtan kihagyhatod."
)

# Projektváltás / betöltés / új munka után a Vágóasztal felületi kulcsai
# (`ct_*` widgetek, `_ct_*` ideiglenes állapot) ürülnek, hogy a korábbi
# projekt választása ne szivárogjon át.
CUTTING_TABLE_RESYNC_FLAG = "_ct_ui_resync"
_UI_KEY_PREFIXES: tuple[str, ...] = ("ct_", "_ct_")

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
    model = OUTLINE_MODEL_LABELS.get(source.get("model", ""), "Saját gondolatokból")
    layer = SOURCE_LAYER_LABELS.get(source.get("layer", ""), "")
    parts = [_format_timestamp(copy.get("created_at", "")), model]
    if layer:
        parts.append(layer.lower())
    return " · ".join(parts)


# ---------------------------------------------------------------------------
# Közös részek
# ---------------------------------------------------------------------------


def _render_context(overview: SourceOverview) -> None:
    """Igeszakasz és fő gondolat egy sorban; ami nincs megadva, nem látszik."""
    sw = st.session_state.get(SERMON_WORKSHOP_KEY)
    sw = sw if isinstance(sw, dict) else {}
    main_idea = str(sw.get("sermon_main_idea") or "").strip()
    items = [("Igehely", overview.reference), ("Az igehirdetés fő gondolata", main_idea)]
    if any(value for _label, value in items):
        render_context_summary([(label, value) for label, value in items if value])


def _layer_option_label(layer: SourceLayer) -> str:
    label = f"{layer.label} ({len(layer.units)} kártya)"
    return label if layer.fresh else f"{label} – korábbi állapotból"


def _choose_layer(overview: SourceOverview, *, key: str) -> SourceLayer:
    """Rétegválasztás csak akkor, ha két változat is van."""
    if not overview.needs_choice:
        return overview.layers[0]
    names = [layer.layer for layer in overview.layers]
    if st.session_state.get(key) not in names:
        st.session_state[key] = overview.default_layer
    chosen = st.radio(
        "Miből készüljenek a kártyák?",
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
    for key in (_KEY_ACTIVE_COPY, DRAFT_KEY, UNDO_KEY, UNIT_PICK_KEY):
        st.session_state.pop(key, None)
    st.toast("Elkészültek a friss kártyák. A korábbi változat megmaradt.")
    st.rerun()


def _draft_copy(overview: SourceOverview) -> dict[str, Any]:
    """Munkapéldány mentés nélkül: a mostani vázlatból, vagy egy üres kártyával.

    Kirajzolások között ugyanaz marad (azonos azonosítók), amíg a vázlat nem
    változik; a projektbe csak az első módosítás írja be.
    """
    layer = overview.layer(overview.default_layer)
    model, fingerprint = (overview.model, layer.fingerprint) if layer else ("", "")
    stamp = [model, layer.layer if layer else "", fingerprint, overview.reference]
    stored = st.session_state.get(DRAFT_KEY)
    if isinstance(stored, dict) and stored.get("stamp") == stamp:
        return stored["copy"]
    copy = draft_working_copy(
        model=model,
        layer=layer.layer if layer else "",
        fingerprint=fingerprint,
        reference=overview.reference,
        units=[unit.as_dict() for unit in layer.units] if layer else (),
    )
    st.session_state[DRAFT_KEY] = {"stamp": stamp, "copy": copy}
    return copy


# ---------------------------------------------------------------------------
# Vázlat és korábbi változatok (a lap alján, összecsukva)
# ---------------------------------------------------------------------------


def _on_active_copy_change() -> None:
    copy_id = st.session_state.get(_KEY_ACTIVE_COPY)
    st.session_state.pop(UNDO_KEY, None)
    if isinstance(copy_id, str) and copy_id:
        set_active_working_copy(st.session_state, copy_id)


def _render_copy_selector(table: dict[str, Any], copy: dict[str, Any]) -> None:
    copies = table["copies"]
    if len(copies) < 2:
        return
    # Sorszám: két, ugyanabban a percben készült példány is megkülönböztethető
    # legyen (azonos felirat mellett a választó nem tudna köztük váltani).
    labels = {
        c["id"]: f"{index}. változat · {_copy_label(c)}"
        for index, c in enumerate(copies, start=1)
    }
    # A tartós aktív példányból töltjük, a widget létrehozása előtt.
    st.session_state[_KEY_ACTIVE_COPY] = copy["id"]
    st.selectbox(
        "Melyik változaton dolgozol?",
        list(labels),
        format_func=labels.get,
        key=_KEY_ACTIVE_COPY,
        on_change=_on_active_copy_change,
        help="A korábbi változatok érintetlenül megmaradnak, és bármikor folytathatók.",
    )


def _render_changes(comparison: SourceComparison) -> None:
    st.markdown("**Mi változott a vázlatban?**")
    for change in comparison.changes:
        label = _CHANGE_LABELS.get(change["kind"], "Változás")
        title = change["title"]
        st.markdown(f"*{label}*" + (f" — {title}" if title else ""))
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


def _append_outline(copy_id: str, overview: SourceOverview, layer: SourceLayer) -> None:
    run_operation(
        append_source_units,
        copy_id,
        model=overview.model,
        layer=layer.layer,
        fingerprint=layer.fingerprint,
        units=[unit.as_dict() for unit in layer.units],
        undo="A vázlat pontjai bekerültek a kártyák közé.",
    )


_STATUS_LINES: dict[str, str] = {
    "changed": "A vázlatod azóta változott. A kártyáid érintetlenek; a lap alján megnézheted, mi módosult.",
    "own": "Közben elkészült a vázlatod. A lap alján a pontjait is felveheted a kártyáid közé.",
}


def _render_versions(
    table: dict[str, Any], copy: dict[str, Any], overview: SourceOverview, comparison: SourceComparison, *, saved: bool
) -> None:
    has_choice = saved or overview.needs_choice
    if len(table["copies"]) < 2 and not (overview.layers and has_choice) and not overview.has_pending_proposal:
        return
    with st.expander("Vázlat és korábbi változatok", expanded=False, icon=":material/layers:", key="ct_exp_versions"):
        _render_copy_selector(table, copy)
        if overview.has_pending_proposal:
            st.caption(
                "Az Igehirdetési műhelyben döntésre váró javaslat van. Ide csak az elfogadott vázlat kerül."
            )
        if comparison.status == "changed":
            _render_changes(comparison)
        elif comparison.status == "model_changed":
            st.caption(f"Az Igehirdetési műhelyben most másik vázlat az aktív: {overview.model_label}.")
        if not overview.layers or not has_choice:
            return
        layer = _choose_layer(overview, key=_KEY_NEW_COPY_LAYER)
        _render_stale_note(layer)
        if saved and comparison.status == "own":
            st.button(
                "A vázlat pontjainak felvétele",
                key="ct_append_outline",
                icon=":material/playlist_add:",
                on_click=_append_outline,
                args=(copy["id"], overview, layer),
            )
        if not can_create_working_copy(table):
            st.caption(f"Legfeljebb {MAX_COPIES} változat tárolható egy projektben.")
            return
        if st.button("Friss kártyák a mostani vázlatból", key="ct_create_new_copy", icon=":material/refresh:"):
            _create_copy(overview, layer)
        if saved:
            st.caption("A mostani kártyáid megmaradnak, és itt bármikor visszaválthatsz rájuk.")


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
        title="Közelítesz a mentési korláthoz",
        body=(
            "; ".join(parts)
            + ". A korlát elérésekor új elem nem vehető fel, a meglévők megmaradnak. "
            "Kártyát vagy részletet törölve helyet szabadíthatsz fel."
        ),
        tone="warning",
    )


# ---------------------------------------------------------------------------
# Nézetek
# ---------------------------------------------------------------------------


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
    # választó alá kerül (CSS: `.st-key-ct_view_row`).
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="ct_view_row"):
        chosen = _render_view_choice()
        if mentor_available_in(mentor_view(copy, chosen), mentor_generate_fn):
            render_mentor_toggle()
    return chosen


def _render_view_choice() -> str:
    # Keskeny kijelzőn a három nézet egyenletes sorba rendeződik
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


def _render_table(
    table: dict[str, Any],
    copy: dict[str, Any],
    overview: SourceOverview,
    mentor_generate_fn: Callable[..., Any] | None,
    *,
    saved: bool,
) -> None:
    comparison = compare_copy_with_source(copy, overview)
    with work_surface("cutting_table_copy"):
        _render_storage_status(table, copy)
        notice = st.session_state.pop(NOTICE_KEY, None)
        if notice:
            st.warning(notice)
        if saved and comparison.status in _STATUS_LINES and (comparison.status != "own" or overview.layers):
            st.markdown(f'<div class="ct-status-line">{_STATUS_LINES[comparison.status]}</div>', unsafe_allow_html=True)
        view = _render_view_switch(copy, mentor_generate_fn)
        if view != VIEW_REHEARSAL:
            # A Halláspróba elrejtései látogatásonként átmenetiek.
            reset_rehearsal_state()
            render_unit_strip(copy, details=view == VIEW_ARC)
        render_undo(copy)
        render_mentor_panel(copy, mentor_view(copy, view), mentor_generate_fn)
        with st.container(key=f"ct_view_{view}"):
            VIEW_RENDERERS[view](copy)
        render_handoff(copy)
    _render_versions(table, copy, overview, comparison, saved=saved)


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
    saved = copy is not None
    copy = copy or _draft_copy(overview)
    if st.session_state.get(VIEW_KEY) != VIEW_REHEARSAL:
        render_idea_box(copy, mentor_generate_fn)
    _render_table(table, copy, overview, mentor_generate_fn, saved=saved)


__all__ = [
    "CUTTING_TABLE_INTRO",
    "CUTTING_TABLE_LABEL",
    "CUTTING_TABLE_MODE",
    "CUTTING_TABLE_RESYNC_FLAG",
    "begin_cutting_table_resync",
    "render_cutting_table_shell",
]
