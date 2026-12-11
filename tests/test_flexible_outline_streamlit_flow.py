from __future__ import annotations

import io

from docx import Document
from streamlit.testing.v1 import AppTest

from sermon_workshop_developed_outline_ai import (
    validate_developed_outline_response,
)
from writing_desk_data import WRITING_DESK_KEY
from writing_desk_docx import build_writing_desk_docx_bytes


def _render_flexible_flow() -> None:
    import json
    import streamlit as st

    from sermon_workshop_data import ensure_sermon_workshop_state
    from sermon_workshop_ui import render_outline_model_editor

    st.session_state.setdefault("last_igehely", "Jn 3,16")
    st.session_state.setdefault(
        "passage_text", "Mert úgy szerette Isten a világot."
    )

    def generate(_prompt, **kwargs):
        workshop = ensure_sermon_workshop_state(st.session_state)
        model = workshop["outline_model"]
        points = workshop["flexible_outlines"][model]
        label = kwargs["tab_label"]
        if label == "Vázlatpontok javaslata":
            payload = {
                "points": [
                    {"id": point["id"], "text": point["text"]}
                    for point in points
                ]
            }
            return json.dumps(payload, ensure_ascii=False)
        if label == "Igehirdetési tervrajz":
            return json.dumps(
                {
                    "central_claim": "Isten szeretete cselekszik.",
                    "textual_center": "Isten szeretete a szakasz közepe.",
                    "desired_listener_movement": "Bizalomból válaszolni.",
                    "arc_fit": {"verdict": "weak_fit", "reason": ""},
                    "recommended_structure": {
                        "mode": "custom",
                        "movements": [
                            {
                                "key": point["id"],
                                "function": "Kifejtés",
                                "core_idea": point["text"],
                                "grounded_in": [],
                            }
                            for point in points
                        ],
                    },
                },
                ensure_ascii=False,
            )
        if label == "Részletes prédikációs munkavázlat":
            payload = {
                    "structure_mode": "custom",
                    "structure_note": "",
                    "movements": [
                        {
                            "key": point["id"],
                            "title": point["title"],
                            "function": "Kifejtés",
                            "main_claim": "Kidolgozott állítás.",
                            "development": [
                                point["text"] or "Kidolgozott kifejtés."
                            ],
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
            raw = json.dumps(payload, ensure_ascii=False)
            st.session_state["_qa_developed_payload"] = raw
            return raw
        raise AssertionError(f"Váratlan MI-hívás: {label}")

    render_outline_model_editor(generate_fn=generate)


def test_streamlit_simple_model_full_flow_to_docx():
    app = AppTest.from_function(_render_flexible_flow).run(timeout=60)
    app.selectbox(key="sw_outline_model").select("simple").run(timeout=60)
    app.text_input[0].set_value("Saját bevezető cím").run(timeout=60)
    app.text_area[0].set_value("Szó szerinti saját szöveg őű.").run(
        timeout=60
    )

    app.button(key="sw_flex_generate").click().run(timeout=60)
    assert not app.error
    assert (
        app.session_state["sermon_workshop"]["flexible_point_candidates"][
            "simple"
        ]
        is not None
    )
    app.button(key="sw_flex_accept_all").click().run(timeout=60)
    app.button(key="sw_flex_blueprint").click().run(timeout=60)
    app.button(key="sw_flex_developed").click().run(timeout=60)
    workshop = app.session_state["sermon_workshop"]
    validation = validate_developed_outline_response(
        app.session_state["_qa_developed_payload"],
        blueprint=workshop["flexible_blueprints"]["simple"]["blueprint"],
        expected_points=workshop["flexible_outlines"]["simple"],
    )
    assert app.session_state["sermon_workshop"][
        "flexible_developed_candidates"
    ]["simple"] is not None, {
        "warnings": [warning.value for warning in app.warning],
        "validation_reason": validation.reason,
    }
    app.button(key="sw_flex_developed_accept").click().run(timeout=60)
    app.button(key="sw_flexible_handoff").click().run(timeout=60)

    assert not app.exception
    html = app.session_state[WRITING_DESK_KEY]["draft"]["content"]
    assert "Saját bevezető cím" in html
    assert "Szó szerinti saját szöveg őű." in html
    blob = build_writing_desk_docx_bytes(html)
    assert blob is not None
    document = Document(io.BytesIO(blob))
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "Saját bevezető cím" in text
    assert "Szó szerinti saját szöveg őű." in text
