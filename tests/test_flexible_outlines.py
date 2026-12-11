import copy
import json

import pytest
from streamlit.testing.v1 import AppTest

from sermon_workshop_data import (
    add_flexible_outline_point, delete_flexible_outline_point,
    ensure_sermon_workshop_state, get_default_sermon_workshop,
    move_flexible_outline_point, normalize_sermon_workshop,
    set_outline_model, update_flexible_outline_point,
)
from workspace_data import (
    build_project_data, build_workspace_payload, project_content_fingerprint,
    sanitize_project_data, sanitize_workspace_import_bytes,
)


def test_legacy_defaults_and_content_are_preserved():
    legacy = get_default_sermon_workshop()
    legacy.pop('outline_model')
    legacy.pop('flexible_outlines')
    legacy['arc']['entry']['text'] = 'Korábbi tartalom'
    original = copy.deepcopy(legacy)
    normalized = normalize_sermon_workshop(legacy)
    assert normalized['outline_model'] == 'seven_point'
    assert normalized['arc'] == original['arc']
    assert len(normalized['flexible_outlines']['simple']) == 4
    assert normalized['flexible_outlines']['custom'] == []
    assert legacy == original
    assert normalize_sermon_workshop(normalized) == normalized


def test_switches_and_edits_preserve_all_models():
    state = {}
    sw = ensure_sermon_workshop_state(state)
    sw['arc']['entry']['text'] = 'Hétpontos'
    old_arc = copy.deepcopy(sw['arc'])
    for model in ('simple', 'custom'):
        set_outline_model(state, model)
        pid = add_flexible_outline_point(state, model)
        update_flexible_outline_point(state, model, pid, title='Saját cím', text='Saját szöveg')
    saved = copy.deepcopy(state['sermon_workshop']['flexible_outlines'])
    for model in ('seven_point', 'simple', 'custom', 'seven_point'):
        set_outline_model(state, model)
        assert state['sermon_workshop']['flexible_outlines'] == saved
        assert state['sermon_workshop']['arc'] == old_arc


def test_reordering_deletion_empty_lists_and_stable_identity():
    state = {}
    ids = [add_flexible_outline_point(state, 'custom') for _ in range(3)]
    update_flexible_outline_point(state, 'custom', ids[1], title='Második', text='Mozgó tartalom')
    move_flexible_outline_point(state, 'custom', ids[1], -1)
    points = state['sermon_workshop']['flexible_outlines']['custom']
    assert [p['id'] for p in points] == [ids[1], ids[0], ids[2]]
    assert points[0]['text'] == 'Mozgó tartalom'
    move_flexible_outline_point(state, 'custom', ids[1], -1)
    assert state['sermon_workshop']['flexible_outlines']['custom'] == points
    for pid in ids:
        delete_flexible_outline_point(state, 'custom', pid)
    for point in list(state['sermon_workshop']['flexible_outlines']['simple']):
        delete_flexible_outline_point(state, 'simple', point['id'])
    assert normalize_sermon_workshop(state['sermon_workshop'])['flexible_outlines'] == {'simple': [], 'custom': []}


@pytest.mark.parametrize('model', ['seven_point', 'simple', 'custom'])
def test_project_and_workspace_roundtrip(model):
    state = {}
    set_outline_model(state, model)
    pid = add_flexible_outline_point(state, 'custom')
    update_flexible_outline_point(state, 'custom', pid, title='Átrendezett cím', text='Őrzött szöveg')
    second = add_flexible_outline_point(state, 'custom')
    move_flexible_outline_point(state, 'custom', second, -1)
    expected = copy.deepcopy(state['sermon_workshop'])
    project = json.loads(json.dumps(build_project_data(state)))
    restored = sanitize_project_data(project)
    assert ensure_sermon_workshop_state(restored) == expected
    workspace = build_workspace_payload(version='test', state=state)
    report = sanitize_workspace_import_bytes(json.dumps(workspace))
    assert not report.rejected
    assert ensure_sermon_workshop_state(report.data) == expected
    assert project_content_fingerprint(state) == project_content_fingerprint(restored)
    update_flexible_outline_point(state, 'custom', pid, title='Új cím', text='Őrzött szöveg')
    assert project_content_fingerprint(state) != project_content_fingerprint(restored)


def test_old_workspace_and_damaged_ids_normalize_safely():
    report = sanitize_workspace_import_bytes('{"_app":"Textus"}')
    assert report.data['sermon_workshop']['outline_model'] == 'seven_point'
    raw = {'flexible_outlines': {'custom': [
        {'id': 'same', 'text': 'a'}, {'id': 'same', 'text': 'b'},
        {'text': 'c'}, {'id': 'recovered_custom_2', 'text': 'd'},
    ]}}
    sw = normalize_sermon_workshop(raw)
    points = sw['flexible_outlines']['custom']
    assert len({p['id'] for p in points}) == 4
    assert [p['text'] for p in points] == list('abcd')
    assert normalize_sermon_workshop(sw)["flexible_outlines"] == sw["flexible_outlines"]
    assert normalize_sermon_workshop(raw) == sw


@pytest.mark.parametrize('model', ['simple', 'custom'])
def test_ai_entry_points_do_not_call_generator_or_mutate_state(model):
    from sermon_workshop_arc_ai import generate_seven_point_arc
    from sermon_workshop_blueprint_ai import generate_sermon_blueprint
    from sermon_workshop_developed_outline_ai import generate_developed_outline
    from sermon_workshop_refinement_ai import generate_field_refinement
    state = {}
    set_outline_model(state, model)
    saved = copy.deepcopy(state)
    def forbidden(*args, **kwargs):
        pytest.fail('MI-hívás indult rugalmas modellből')
    for fn in (generate_seven_point_arc, generate_sermon_blueprint, generate_developed_outline):
        outcome = fn(state, generate_fn=forbidden)
        assert not outcome.ok
        assert outcome.error_message
    outcome = generate_field_refinement(state, field_key='entry', current_text='', generate_fn=forbidden)
    assert not outcome.ok
    assert state["sermon_workshop"]["flexible_outlines"] == saved["sermon_workshop"]["flexible_outlines"]
    assert state["sermon_workshop"]["arc"] == saved["sermon_workshop"]["arc"]


def render_editor():
    from sermon_workshop_ui import render_outline_model_editor
    render_outline_model_editor()


def test_ui_switch_edit_reorder_delete_and_restore():
    app = AppTest.from_function(render_editor).run()
    app.selectbox(key='sw_outline_model').select('simple').run()
    assert not app.exception
    assert len(app.text_input) == 4
    app.text_input[0].set_value('Saját cím').run()
    app.text_area[0].set_value('Saját tartalom').run()
    app.button(key='sw_flexible_simple_simple_1_down').click().run()
    assert app.text_input[1].value == 'Saját cím'
    assert app.text_area[1].value == 'Saját tartalom'
    app.selectbox(key='sw_outline_model').select('custom').run()
    assert len(app.text_input) == 0
    app.button(key='sw_flexible_custom_add').click().run()
    app.text_input[0].set_value('Egyéni').run()
    delete = next(b for b in app.button if b.label == 'Pont törlése')
    assert delete.disabled
    app.checkbox[0].check().run()
    next(b for b in app.button if b.label == 'Pont törlése').click().run()
    assert len(app.text_input) == 0
    app.selectbox(key='sw_outline_model').select('simple').run()
    assert app.text_input[1].value == 'Saját cím'
    assert not app.exception
    replacement = get_default_sermon_workshop()
    replacement['outline_model'] = 'simple'
    app.session_state['sermon_workshop'] = replacement
    app.run()
    assert app.text_input[0].value == 'Bevezetés'
    assert app.text_area[0].value == ''


def render_shell():
    from sermon_workshop_ui import render_sermon_workshop_shell
    render_sermon_workshop_shell()


def test_shell_hides_unsupported_ai_actions():
    app = AppTest.from_function(render_shell).run(timeout=60)
    app.selectbox(key='sw_outline_model').select('custom').run(timeout=60)
    assert not app.exception
    assert not app.exception
    keys = {b.key for b in app.button}
    assert not keys.intersection({'sw_flat_arc_generate', 'sw_flat_blueprint_generate', 'sw_flat_outline_generate', 'sw_refine_quick_entry'})


def test_shell_keeps_igefalat_section_for_every_outline_model():
    app = AppTest.from_function(render_shell).run(timeout=60)
    for model in ('seven_point', 'simple', 'custom'):
        app.selectbox(key='sw_outline_model').select(model).run(timeout=60)
        assert not app.exception
        shown = ' '.join(str(m.value) for m in app.markdown)
        assert 'IgeFalatok homiletikai segédanyag' in shown, model


def test_switching_back_to_seven_point_reseeds_arc_widgets(monkeypatch):
    """A rejtett hétpontos mezők visszaváltáskor a tartós adatból töltődnek újra,
    különben a böngésző üres értéket küldene vissza, és felülírná a mentett szöveget."""
    import sermon_workshop_ui as ui

    state = {"sermon_workshop": get_default_sermon_workshop()}
    state["sermon_workshop"]["outline_model"] = "simple"
    state["sermon_workshop"].setdefault("arc", {})["entry"] = {"text": "Mentett belépés"}
    state["sw_flat_arc_entry"] = ""  # stale value the browser would send back
    state["sw_outline_model"] = "seven_point"
    monkeypatch.setattr(ui.st, "session_state", state)
    ui._save_outline_model()
    assert state["sermon_workshop"]["outline_model"] == "seven_point"
    assert state["sw_flat_arc_entry"] == "Mentett belépés"
    assert state["sw_flat_arc_arrival"] == ""
