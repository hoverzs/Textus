"""Vágóasztal → Íróasztal: az elmondásra szánt szöveg átadása.

A munkapéldányt csak olvassa. Kizárólag a szövegrészek `text` mezője kerül
át, a beszéd sorrendjében; cím, jegyzet, jelölés, motívum és mentorválasz
soha. A Halláspróba elrejtéseit nem ismeri. Meglévő kéziratot csak kifejezett
választásra (hozzáfűzés vagy csere) módosít.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import streamlit as st

from cutting_table_data import CUTTING_TABLE_KEY, active_working_copy, normalize_cutting_table, ordered_segments
from writing_desk_data import (
    draft_has_visible_content,
    draft_html_for_editor,
    draft_visible_text,
    ensure_writing_desk_state,
    plain_text_to_draft_html,
    writing_desk_draft_content,
)
from writing_desk_ui import (
    WRITING_DESK_MODE,
    WRITING_DESK_REPLACED_DRAFT_KEY,
    flush_writing_desk_draft_from_widget,
    replace_writing_desk_draft_content,
    replace_writing_desk_draft_keeping_previous,
)

HANDOFF_CONFIRM_KEY = "_ct_handoff_confirm"
_BLANK_LINE = "<p><br></p>"


@dataclass(frozen=True)
class SpokenManuscript:
    html: str
    empty_units: int


def spoken_manuscript(copy: Mapping[str, Any]) -> SpokenManuscript:
    """Részletenként külön bekezdés, a jelenetek között üres sor, címek nélkül."""
    scenes: dict[str, list[str]] = {}
    filled_units: set[str] = set()
    for unit, scene, segment in ordered_segments(copy):
        text = str(segment.get("text") or "").strip()
        if not text or segment.get("include", True) is False:
            continue
        scenes.setdefault(scene["id"], []).append(plain_text_to_draft_html(text))
        filled_units.add(unit["id"])
    return SpokenManuscript(
        html=_BLANK_LINE.join("".join(parts) for parts in scenes.values()),
        empty_units=sum(1 for unit in copy.get("units", []) if unit["id"] not in filled_units),
    )


def _lines(content: str) -> list[str]:
    lines = (" ".join(line.split()) for line in draft_visible_text(content).split("\n"))
    return [line for line in lines if line]


def draft_already_contains(draft: str, html: str) -> bool:
    """Benne van-e a teljes szöveg, egyben és ugyanebben a sorrendben."""
    existing, wanted = _lines(draft), _lines(html)
    if not wanted:
        return False
    return any(
        existing[start : start + len(wanted)] == wanted for start in range(len(existing) - len(wanted) + 1)
    )


def _current_draft() -> str:
    return writing_desk_draft_content(ensure_writing_desk_state(st.session_state))


def _active_copy_and_html() -> tuple[dict[str, Any] | None, str]:
    copy = active_working_copy(normalize_cutting_table(st.session_state.get(CUTTING_TABLE_KEY)))
    return copy, spoken_manuscript(copy).html if copy else ""


def _open_writing_desk(message: str) -> None:
    st.session_state.pop(HANDOFF_CONFIRM_KEY, None)
    st.session_state["ui_mode"] = WRITING_DESK_MODE
    st.toast(message)


def request_handoff() -> None:
    """Üres Íróasztalra azonnal átad; meglévő kéziratnál csak kérdez."""
    copy, html = _active_copy_and_html()
    if not copy or not html:
        return
    flush_writing_desk_draft_from_widget()
    draft = _current_draft()
    if draft_already_contains(draft, html):
        _open_writing_desk("Ez a szöveg már az Íróasztalon van, nem került át újra.")
    elif draft_has_visible_content(draft):
        st.session_state[HANDOFF_CONFIRM_KEY] = copy["id"]
    else:
        replace_writing_desk_draft_content(html)
        _open_writing_desk("A szöveg az Íróasztalra került.")


def append_handoff() -> None:
    _copy, html = _active_copy_and_html()
    if not html:
        return
    flush_writing_desk_draft_from_widget()
    # A hozzáfűzés nem csere: egy korábban lecserélt kézirat visszahozható marad.
    previous = st.session_state.get(WRITING_DESK_REPLACED_DRAFT_KEY)
    replace_writing_desk_draft_content(draft_html_for_editor(_current_draft()) + _BLANK_LINE + html)
    if previous:
        st.session_state[WRITING_DESK_REPLACED_DRAFT_KEY] = previous
    _open_writing_desk("A szöveg a kézirat végére került.")


def replace_handoff() -> None:
    _copy, html = _active_copy_and_html()
    if not html:
        return
    flush_writing_desk_draft_from_widget()
    replace_writing_desk_draft_keeping_previous(html)
    _open_writing_desk("A kézirat lecserélve.")


def cancel_handoff() -> None:
    st.session_state.pop(HANDOFF_CONFIRM_KEY, None)


def _empty_units_note(count: int) -> str:
    if count == 1:
        return "1 vázlatpontnak még nincs elmondandó szövege, ez kimarad."
    return f"{count} vázlatpontnak még nincs elmondandó szövege, ezek kimaradnak."


def render_handoff(copy: Mapping[str, Any]) -> None:
    manuscript = spoken_manuscript(copy)
    with st.container(key="ct_handoff"):
        if manuscript.html and st.session_state.get(HANDOFF_CONFIRM_KEY) == copy["id"]:
            st.warning(
                "Az Íróasztalon már van kézirat. Hová kerüljön a Vágóasztal szövege? "
                "Csere után az előző kézirat az Íróasztalon visszaállítható, amíg ez a munka nyitva van."
            )
            with st.container(horizontal=True, gap="small"):
                st.button("Végére fűzöm", key="ct_handoff_append", type="primary", on_click=append_handoff)
                st.button("Lecserélem", key="ct_handoff_replace", on_click=replace_handoff)
                st.button("Mégse", key="ct_handoff_cancel", on_click=cancel_handoff)
        else:
            st.button(
                "Átadás az Íróasztalra",
                key="ct_handoff_start",
                type="primary",
                disabled=not manuscript.html,
                on_click=request_handoff,
                help=None if manuscript.html else "Még nincs elmondásra szánt szöveg.",
            )
        if manuscript.html and manuscript.empty_units:
            st.caption(_empty_units_note(manuscript.empty_units))


__all__ = [
    "HANDOFF_CONFIRM_KEY",
    "append_handoff",
    "cancel_handoff",
    "draft_already_contains",
    "render_handoff",
    "replace_handoff",
    "request_handoff",
    "spoken_manuscript",
]
