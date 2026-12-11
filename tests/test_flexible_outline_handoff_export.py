from __future__ import annotations

import io
import json

import pytest
from docx import Document

import writing_desk_ui
from sermon_workshop_data import (
    add_flexible_outline_point,
    ensure_sermon_workshop_state,
    flexible_outline_hash,
    set_outline_model,
    update_flexible_outline_point,
)
from workspace_data import build_project_data, sanitize_project_data
from writing_desk_data import WRITING_DESK_KEY
from writing_desk_docx import build_writing_desk_docx_bytes
from writing_desk_outline_handoff import apply_developed_outline_handoff
from writing_desk_ui import WRITING_DESK_MODE


def _state_with_flexible_outline(model: str, count: int) -> dict:
    state: dict = {
        "last_igehely": "Jn 3,16",
        "passage_text": "Mert úgy szerette Isten a világot.",
        "ui_mode": "sermon_workshop",
    }
    set_outline_model(state, model)
    if model == "custom":
        for _ in range(count):
            add_flexible_outline_point(state, model)
    points = state["sermon_workshop"]["flexible_outlines"][model]
    for index, point in enumerate(points, start=1):
        update_flexible_outline_point(
            state,
            model,
            point["id"],
            title=f"Saját pontcím {index} – őű",
            text=f"Felhasználói szöveg {index}: A & B < C.",
        )
    return state


def _developed_outline_from_points(points: list[dict[str, str]]) -> dict:
    return {
        "structure_mode": "custom",
        "structure_note": "",
        "movements": [
            {
                "key": point["id"],
                "title": point["title"],
                "function": "",
                "main_claim": "",
                "development": [point["text"]],
                "exegetical_support": [],
                "original_language_support": [],
                "historical_theological_support": [],
                "illustration_direction": "",
                "application_direction": "",
                "transition_to_next": "",
            }
            for point in points
        ],
    }


def _desk_html(state: dict) -> str:
    return state[WRITING_DESK_KEY]["draft"]["content"]


def _docx_text(html: str) -> str:
    blob = build_writing_desk_docx_bytes(html)
    assert blob is not None
    document = Document(io.BytesIO(blob))
    return "\n".join(paragraph.text for paragraph in document.paragraphs)


@pytest.mark.parametrize(("model", "count"), (("simple", 4), ("custom", 13)))
def test_flexible_candidate_handoff_and_docx_keep_every_point_verbatim(
    monkeypatch, model: str, count: int
):
    import streamlit as st

    state = _state_with_flexible_outline(model, count)
    monkeypatch.setattr(st, "session_state", state)
    monkeypatch.setattr(writing_desk_ui.st, "session_state", state)
    workshop = ensure_sermon_workshop_state(state)
    points = workshop["flexible_outlines"][model]
    outline = _developed_outline_from_points(points)
    workshop["flexible_developed_candidates"][model] = {
        "outline": outline,
        "context_hash": flexible_outline_hash(state),
    }

    result = apply_developed_outline_handoff(
        state, reference="Jn 3,16", context_hash="unused-for-flexible"
    )

    assert result["accepted"] is True
    assert result["transferred"] is True
    assert state["ui_mode"] == WRITING_DESK_MODE
    html = _desk_html(state)
    docx_text = _docx_text(html)
    titles = [point["title"] for point in points]
    texts = [point["text"] for point in points]
    assert len(titles) == count
    assert [html.index(title) for title in titles] == sorted(
        html.index(title) for title in titles
    )
    assert [docx_text.index(title) for title in titles] == sorted(
        docx_text.index(title) for title in titles
    )
    for title, text in zip(titles, texts):
        assert title in html
        assert text.replace("&", "&amp;").replace("<", "&lt;") in html
        assert title in docx_text
        assert text in docx_text
    assert "Belépés" not in html
    assert "Megérkezés" not in html


def test_saved_and_reloaded_flexible_outline_can_be_handed_off_and_exported(
    monkeypatch,
):
    import streamlit as st

    state = _state_with_flexible_outline("custom", 9)
    workshop = ensure_sermon_workshop_state(state)
    points = workshop["flexible_outlines"]["custom"]
    workshop["flexible_developed_outlines"]["custom"] = (
        _developed_outline_from_points(points)
    )
    stored = json.loads(json.dumps(build_project_data(state), ensure_ascii=False))
    restored = sanitize_project_data(stored)
    monkeypatch.setattr(st, "session_state", restored)
    monkeypatch.setattr(writing_desk_ui.st, "session_state", restored)

    result = apply_developed_outline_handoff(
        restored, reference="Jn 3,16", context_hash="unused-for-flexible"
    )

    assert result["transferred"] is True
    html = _desk_html(restored)
    docx_text = _docx_text(html)
    for index in range(1, 10):
        assert f"Saját pontcím {index} – őű" in html
        assert f"Felhasználói szöveg {index}: A & B < C." in docx_text


def test_handoff_rejects_flexible_outline_that_lost_authored_text(
    monkeypatch,
):
    import streamlit as st

    state = _state_with_flexible_outline("custom", 3)
    monkeypatch.setattr(st, "session_state", state)
    monkeypatch.setattr(writing_desk_ui.st, "session_state", state)
    workshop = ensure_sermon_workshop_state(state)
    points = workshop["flexible_outlines"]["custom"]
    outline = _developed_outline_from_points(points)
    outline["movements"][1]["development"] = ["Átírt tartalom."]
    workshop["flexible_developed_candidates"]["custom"] = {
        "outline": outline,
        "context_hash": flexible_outline_hash(state),
    }

    result = apply_developed_outline_handoff(
        state, reference="Jn 3,16", context_hash="unused-for-flexible"
    )

    assert result["accepted"] is False
    assert result["transferred"] is False
    assert result["reason"] == "flexible_content_mismatch"
    assert WRITING_DESK_KEY not in state
