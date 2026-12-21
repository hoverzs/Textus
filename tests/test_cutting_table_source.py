"""Vágóasztal — a forrásvázlat csak olvasó pillanatképe (1. fázis)."""

from __future__ import annotations

import copy

import pytest

from cutting_table_data import create_working_copy
from cutting_table_source import (
    ARC_POINT_TITLES,
    build_source_overview,
    compare_copy_with_source,
)
from sermon_workshop_data import (
    SERMON_WORKSHOP_KEY,
    get_default_sermon_workshop,
)


def _state(sw: dict) -> dict:
    return {
        "last_igehely": "Mk 2,1-12",
        "passage_text": "Négyen hoztak hozzá egy béna embert.",
        SERMON_WORKSHOP_KEY: sw,
    }


def _seven(arc_texts: dict[str, str] | None = None, developed: dict | None = None) -> dict:
    sw = get_default_sermon_workshop()
    for key, text in (arc_texts or {}).items():
        sw["arc"][key]["text"] = text
    if developed is not None:
        sw["developed_outline"] = developed
    return sw


def _movement(key: str, title: str, claim: str, *, development=None, function="") -> dict:
    return {
        "key": key,
        "title": title,
        "function": function,
        "main_claim": claim,
        "development": development or [],
        "exegetical_support": ["Háttéranyag — ne kerüljön a munkapéldányba"],
        "original_language_support": [],
        "historical_theological_support": [],
        "illustration_direction": "",
        "application_direction": "",
        "transition_to_next": "",
    }


def _flexible(model: str, points: list[dict], developed: dict | None = None) -> dict:
    sw = get_default_sermon_workshop()
    sw["outline_model"] = model
    sw["flexible_outlines"][model] = points
    if developed is not None:
        sw["flexible_developed_outlines"][model] = developed
    return sw


def test_arc_titles_match_sermon_workshop_cards():
    import sermon_workshop_ui

    assert ARC_POINT_TITLES == sermon_workshop_ui._ARC_CARD_TITLES


def test_empty_project_has_no_layers_and_no_choice():
    overview = build_source_overview({})
    assert overview.model == "seven_point"
    assert overview.layers == ()
    assert overview.default_layer == ""
    assert not overview.has_pending_proposal


def test_seven_point_points_take_only_filled_cards_in_order():
    sw = _seven({"arrival": "Feláll és viszi az ágyát.", "entry": "Négyen viszik."})
    overview = build_source_overview(_state(sw))
    (layer,) = overview.layers
    assert layer.layer == "points"
    assert [u.source_key for u in layer.units] == ["entry", "arrival"]
    assert [u.title for u in layer.units] == ["Belépés", "Megérkezés"]
    assert not overview.needs_choice


def test_pending_candidate_alone_is_not_a_source():
    sw = _seven()
    sw["developed_outline_candidate"] = {
        "outline": {"movements": [_movement("entry", "Cím", "Állítás")]},
        "reference": "Mk 2,1-12",
        "context_hash": "h",
        "generated_at": "",
    }
    overview = build_source_overview(_state(sw))
    assert overview.layers == ()
    assert overview.has_pending_proposal


def test_both_layers_default_to_fresh_developed_outline():
    developed = {
        "structure_mode": "",
        "structure_note": "",
        "movements": [
            _movement("a", "Az ágy", "Mások viszik", development=["A tetőn át"], function="Belépés"),
            _movement("b", "A szó", "Megbocsáttattak bűneid"),
        ],
    }
    sw = _seven({"entry": "Négyen viszik."}, developed)
    overview = build_source_overview(_state(sw))
    assert overview.needs_choice
    assert overview.default_layer == "developed"
    layer = overview.layer("developed")
    assert layer.fresh  # tárolt hash nélkül nincs hamis „elavult” jelzés
    assert layer.units[0].title == "Belépés / Az ágy"
    assert layer.units[0].text == "Mások viszik\nA tetőn át"
    assert "Háttéranyag" not in " ".join(u.text for u in layer.units)


def test_stale_seven_point_developed_outline_defaults_to_points():
    developed = {"movements": [_movement("a", "Cím", "Állítás")]}
    sw = _seven({"entry": "Négyen viszik."}, developed)
    sw["developed_outline_meta"]["context_hash"] = "régi-hash"
    overview = build_source_overview(_state(sw))
    assert not overview.layer("developed").fresh
    assert overview.default_layer == "points"


def test_stale_developed_outline_is_still_used_when_it_is_the_only_layer():
    developed = {"movements": [_movement("a", "Cím", "Állítás")]}
    sw = _seven({}, developed)
    sw["developed_outline_meta"]["context_hash"] = "régi-hash"
    overview = build_source_overview(_state(sw))
    assert [layer.layer for layer in overview.layers] == ["developed"]
    assert overview.default_layer == "developed"
    assert not overview.needs_choice


@pytest.mark.parametrize("model", ["simple", "custom"])
def test_flexible_points_with_duplicate_titles_keep_their_ids(model):
    points = [
        {"id": "p1", "title": "Kép", "text": "Első"},
        {"id": "p2", "title": "Kép", "text": "Második"},
    ]
    overview = build_source_overview(_state(_flexible(model, points)))
    (layer,) = overview.layers
    assert [u.source_key for u in layer.units] == ["p1", "p2"]


def test_flexible_default_titles_without_text_are_not_an_outline():
    sw = get_default_sermon_workshop()
    sw["outline_model"] = "simple"
    assert build_source_overview(_state(sw)).layers == ()


def test_custom_outline_with_more_than_twelve_units_keeps_last_unit():
    points = [{"id": f"p{i}", "title": f"Pont {i}", "text": f"Szöveg {i}"} for i in range(1, 16)]
    developed = {
        "movements": [_movement(p["id"], p["title"], p["text"]) for p in points],
    }
    overview = build_source_overview(_state(_flexible("custom", points, developed)))
    layer = overview.layer("developed")
    assert len(layer.units) == 15
    assert layer.units[-1].text == "Szöveg 15"
    assert layer.fresh
    assert overview.default_layer == "developed"


def test_flexible_developed_that_lost_authored_text_is_stale():
    points = [{"id": "p1", "title": "Pont", "text": "Új saját szöveg"}]
    developed = {"movements": [_movement("p1", "Pont", "Régi állítás")]}
    overview = build_source_overview(_state(_flexible("simple", points, developed)))
    assert not overview.layer("developed").fresh
    assert overview.default_layer == "points"


def test_duplicate_developed_keys_become_unique():
    developed = {"movements": [_movement("x", "A", "1"), _movement("x", "B", "2")]}
    overview = build_source_overview(_state(_seven({}, developed)))
    assert [u.source_key for u in overview.layers[0].units] == ["x", "x#2"]


def test_overview_never_mutates_state():
    developed = {"movements": [_movement("a", "Cím", "Állítás")]}
    state = _state(_seven({"entry": "Négyen viszik."}, developed))
    state[SERMON_WORKSHOP_KEY]["developed_outline_meta"]["context_hash"] = "h"
    before = copy.deepcopy(state)
    build_source_overview(state)
    assert state == before


def _copy_from(state: dict, layer_name: str = "points") -> dict:
    overview = build_source_overview(state)
    layer = overview.layer(layer_name)
    return create_working_copy(
        state,
        model=overview.model,
        layer=layer.layer,
        fingerprint=layer.fingerprint,
        reference=overview.reference,
        units=[u.as_dict() for u in layer.units],
    )


def test_comparison_reports_current_changed_and_model_changed():
    state = _state(_seven({"entry": "Négyen viszik.", "arrival": "Viszi az ágyát."}))
    working = _copy_from(state)
    assert compare_copy_with_source(working, build_source_overview(state)).is_current

    state[SERMON_WORKSHOP_KEY]["arc"]["entry"]["text"] = "Négyen hozzák."
    state[SERMON_WORKSHOP_KEY]["arc"]["deepening"]["text"] = "Új pont."
    comparison = compare_copy_with_source(working, build_source_overview(state))
    assert comparison.status == "changed"
    kinds = {c["kind"] for c in comparison.changes}
    assert {"text_changed", "added"} <= kinds
    # A munkapéldány maga változatlan.
    assert working["source"]["units"][0]["text"] == "Négyen viszik."

    state[SERMON_WORKSHOP_KEY]["outline_model"] = "simple"
    assert compare_copy_with_source(working, build_source_overview(state)).status == "model_changed"


def test_comparison_reports_missing_layer_and_reorder():
    points = [
        {"id": "p1", "title": "A", "text": "1"},
        {"id": "p2", "title": "B", "text": "2"},
    ]
    state = _state(_flexible("custom", points))
    working = _copy_from(state)
    state[SERMON_WORKSHOP_KEY]["flexible_outlines"]["custom"].reverse()
    comparison = compare_copy_with_source(working, build_source_overview(state))
    assert any(c["kind"] == "reordered" for c in comparison.changes)

    for point in state[SERMON_WORKSHOP_KEY]["flexible_outlines"]["custom"]:
        point["text"] = ""
        point["title"] = ""
    assert compare_copy_with_source(working, build_source_overview(state)).status == "layer_missing"
