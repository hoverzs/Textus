import copy
import json

import pytest

from sermon_workshop_arc_ai import generate_seven_point_arc
from sermon_workshop_blueprint_ai import generate_sermon_blueprint
from sermon_workshop_data import (
    accept_flexible_suggestion, add_flexible_outline_point,
    ensure_sermon_workshop_state, move_flexible_outline_point,
    set_outline_model, update_flexible_outline_point,
)
from sermon_workshop_developed_outline_ai import generate_developed_outline
from sermon_workshop_refinement_ai import generate_field_refinement
from workspace_data import build_project_data, sanitize_project_data


def setup(model, count):
    state = {"last_igehely": "Jn 3,16", "passage_text": "Mert úgy szerette Isten a világot."}
    set_outline_model(state, model)
    if model == "simple":
        points = state["sermon_workshop"]["flexible_outlines"][model]
    else:
        for _ in range(count):
            add_flexible_outline_point(state, model)
        points = state["sermon_workshop"]["flexible_outlines"][model]
    for index, point in enumerate(points):
        update_flexible_outline_point(state, model, point["id"],
                                      title=f"Cím {index}", text=f"Saját {index}")
    return state


def blueprint_payload(points):
    return {
        "central_claim": "Isten szeret.", "textual_center": "Isten cselekvése.",
        "desired_listener_movement": "A hallgató felismeri a szeretetet.",
        "arc_fit": {"verdict": "weak_fit", "reason": ""},
        "recommended_structure": {"mode": "custom", "movements": [
            {"key": p["id"], "function": "Kifejtés", "core_idea": p["text"], "grounded_in": []}
            for p in points]},
    }


def developed_payload(points):
    return {"structure_mode": "custom", "structure_note": "", "movements": [
        {"key": p["id"], "title": p["title"], "function": "Kifejtés",
         "main_claim": "Isten szeretete hordoz.", "development": ["Részletes kibontás."],
         "exegetical_support": [], "original_language_support": [],
         "historical_theological_support": [], "illustration_direction": "",
         "application_direction": "", "transition_to_next": ""}
        for p in points]}


@pytest.mark.parametrize("model,count", [("simple", 4), ("custom", 13)])
def test_four_generators_preserve_ids_order_titles_and_authored_text(model, count):
    state = setup(model, count)
    points = copy.deepcopy(state["sermon_workshop"]["flexible_outlines"][model])
    expected_ids = [p["id"] for p in points]
    seen = []
    def generate(prompt, **kwargs):
        seen.append(kwargs["tab_label"])
        if "Vázlatpontok" in kwargs["tab_label"]:
            return json.dumps({"points": [{"id": p["id"], "text": "Javaslat " + p["text"]}
                                         for p in points]})
        if "pontosítása" in kwargs["tab_label"]:
            return "Pontosított szöveg."
        if "tervrajz" in kwargs["tab_label"]:
            return json.dumps(blueprint_payload(points))
        return json.dumps(developed_payload(points))

    full = generate_seven_point_arc(state, generate_fn=generate)
    assert full.ok and full.status == "candidate"
    assert state["sermon_workshop"]["flexible_outlines"][model] == points
    assert [p["id"] for p in state["sermon_workshop"]["flexible_point_candidates"][model]["points"]] == expected_ids
    refinement = generate_field_refinement(
        state, field_key=points[0]["id"], current_text=points[0]["text"], generate_fn=generate)
    assert refinement.ok
    assert state["sermon_workshop"]["flexible_outlines"][model] == points
    blueprint = generate_sermon_blueprint(state, generate_fn=generate)
    assert blueprint.ok, blueprint
    assert [m["key"] for m in blueprint.blueprint["recommended_structure"]["movements"]] == expected_ids
    developed = generate_developed_outline(state, generate_fn=generate)
    assert developed.ok, developed
    assert [m["title"] for m in developed.outline["movements"]] == [p["title"] for p in points]
    assert all(p["text"] in m["development"] for p, m in zip(points, developed.outline["movements"]))
    assert state["sermon_workshop"]["flexible_outlines"][model] == points
    assert len(seen) == 4
    saved = sanitize_project_data(build_project_data(state))
    assert saved["sermon_workshop"]["flexible_blueprints"][model] is not None
    assert len(saved["sermon_workshop"]["flexible_developed_candidates"][model]["outline"]["movements"]) == count
    assert accept_flexible_suggestion(state, "developed_candidates")
    assert accept_flexible_suggestion(state, "refinement_candidates")
    assert state["sermon_workshop"]["flexible_outlines"][model][0]["text"] == "Pontosított szöveg."
    assert not accept_flexible_suggestion(state, "point_candidates")


def test_invalid_shapes_and_reorder_leave_data_untouched():
    state = setup("custom", 3)
    sw = ensure_sermon_workshop_state(state)
    before = copy.deepcopy(sw["flexible_outlines"]["custom"])
    def wrong(*args, **kwargs):
        return json.dumps({"points": [{"id": before[1]["id"], "text": "hiba"}]})
    assert not generate_seven_point_arc(state, generate_fn=wrong).ok
    assert sw["flexible_outlines"]["custom"] == before
    assert sw["flexible_point_candidates"]["custom"] is None
    def good(*args, **kwargs):
        return json.dumps({"points": [{"id": p["id"], "text": "Javaslat"} for p in before]})
    assert generate_seven_point_arc(state, generate_fn=good).ok
    move_flexible_outline_point(state, "custom", before[0]["id"], 1)
    assert not accept_flexible_suggestion(state, "point_candidates")
    assert [p["id"] for p in state["sermon_workshop"]["flexible_outlines"]["custom"]] == [before[1]["id"], before[0]["id"], before[2]["id"]]


def test_invalid_blueprint_and_developed_outline_preserve_previous_results():
    state = setup("custom", 3)
    sw = ensure_sermon_workshop_state(state)
    points = copy.deepcopy(sw["flexible_outlines"]["custom"])

    def wrong_blueprint(*args, **kwargs):
        payload = blueprint_payload(points)
        payload["recommended_structure"]["movements"].reverse()
        return json.dumps(payload)

    previous_blueprint = copy.deepcopy(sw["flexible_blueprints"]["custom"])
    outcome = generate_sermon_blueprint(state, generate_fn=wrong_blueprint)
    assert not outcome.ok
    assert sw["flexible_blueprints"]["custom"] == previous_blueprint
    assert sw["flexible_outlines"]["custom"] == points

    def valid_blueprint(*args, **kwargs):
        return json.dumps(blueprint_payload(points))

    assert generate_sermon_blueprint(state, generate_fn=valid_blueprint).ok

    def wrong_developed(*args, **kwargs):
        payload = developed_payload(points)
        payload["movements"][0]["title"] = "Átírt cím"
        return json.dumps(payload)

    previous_candidate = copy.deepcopy(sw["flexible_developed_candidates"]["custom"])
    outcome = generate_developed_outline(state, generate_fn=wrong_developed)
    assert not outcome.ok
    assert sw["flexible_developed_candidates"]["custom"] == previous_candidate
    assert sw["flexible_outlines"]["custom"] == points


def test_legacy_seven_point_path_uses_existing_validation():
    state = {"last_igehely": "Jn 3,16", "passage_text": "Mert úgy szerette Isten a világot."}
    sw = ensure_sermon_workshop_state(state)
    assert sw["outline_model"] == "seven_point"
    def wrong(*args, **kwargs):
        return json.dumps({"points": []})
    result = generate_seven_point_arc(state, generate_fn=wrong)
    assert not result.ok
    assert sw["arc"] == ensure_sermon_workshop_state(state)["arc"]



@pytest.mark.parametrize("model,count", [("simple", 4), ("custom", 3)])
def test_live_shapes_titles_as_keys_and_paraphrased_text_are_handled(model, count):
    """Élő Gemini-válaszok mintái (2026-12-11): a modell a pontcímet írta
    `key`-nek, és a saját szöveget átfogalmazta a pontjavaslatban."""
    state = setup(model, count)
    points = copy.deepcopy(state["sermon_workshop"]["flexible_outlines"][model])
    expected_ids = [p["id"] for p in points]

    def generate(prompt, **kwargs):
        label = kwargs["tab_label"]
        if "Vázlatpontok" in label:
            return json.dumps({"points": [{"id": p["id"], "text": "Átfogalmazott javaslat."} for p in points]})
        if "tervrajz" in label:
            payload = blueprint_payload(points)
            for movement, point in zip(payload["recommended_structure"]["movements"], points):
                movement["key"] = point["title"]
                movement["grounded_in"] = ["Lk 15,20", "sermon_main_idea"]  # invented source + valid id
            return json.dumps(payload)
        payload = developed_payload(points)
        for movement, point in zip(payload["movements"], points):
            movement["key"] = point["title"]
        return json.dumps(payload)

    assert generate_seven_point_arc(state, generate_fn=generate).ok
    assert accept_flexible_suggestion(state, "point_candidates")
    after = state["sermon_workshop"]["flexible_outlines"][model]
    assert all(p["text"] in a["text"] and "Átfogalmazott javaslat." in a["text"] for p, a in zip(points, after))

    blueprint = generate_sermon_blueprint(state, generate_fn=generate)
    assert blueprint.ok, blueprint
    assert [m["key"] for m in blueprint.blueprint["recommended_structure"]["movements"]] == expected_ids
    developed = generate_developed_outline(state, generate_fn=generate)
    assert developed.ok, developed
    assert [m["key"] for m in developed.outline["movements"]] == expected_ids
    assert accept_flexible_suggestion(state, "developed_candidates")
