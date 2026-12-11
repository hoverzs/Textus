"""Saját homiletikai modellek (sablonok), alapértelmezett modell, valamint a
rugalmas MI-promptok fő gondolat / fókuszmondat és forrásazonosító-kezelése."""
import json

from streamlit.testing.v1 import AppTest

from sermon_workshop_arc_ai import generate_seven_point_arc
from sermon_workshop_blueprint_ai import generate_sermon_blueprint
from sermon_workshop_data import (
    DEFAULT_OUTLINE_MODEL_KEY, OUTLINE_TEMPLATES_KEY,
    add_flexible_outline_point, apply_default_outline_model, apply_outline_template,
    delete_outline_template, ensure_sermon_workshop_state, get_default_sermon_workshop,
    outline_templates, save_outline_template, set_outline_model,
    update_flexible_outline_point,
)
import pytest

import user_preferences_storage as prefs_storage
from user_preferences_storage import (
    PREFS_OWNER_KEY, clear_user_preferences, load_user_preferences_into_session,
    update_user_preferences,
)
from workspace_data import (
    build_project_data, build_workspace_payload, project_content_fingerprint,
    sanitize_workspace_import_bytes,
)


def custom_state(titles, texts=None):
    state = {"last_igehely": "Lk 15,11-32", "passage_text": "Egy embernek volt két fia."}
    set_outline_model(state, "custom")
    for index, title in enumerate(titles):
        pid = add_flexible_outline_point(state, "custom")
        update_flexible_outline_point(state, "custom", pid, title=title,
                                      text=(texts or {}).get(index, ""))
    return state


def test_template_stores_structure_only_and_reapplies_empty_points():
    state = custom_state(["Az apa futása", "A testvér haragja", ""], {0: "Saját prédikációs tartalom"})
    template_id = save_outline_template(state, "  Háromlépéses  ")
    [template] = outline_templates(state)
    assert template == {"id": template_id, "name": "Háromlépéses", "titles": ["Az apa futása", "A testvér haragja"]}
    assert "Saját prédikációs tartalom" not in json.dumps(state[OUTLINE_TEMPLATES_KEY], ensure_ascii=False)
    # azonos név (kis-/nagybetűtől függetlenül) = felülírás, nem duplikátum
    update_flexible_outline_point(state, "custom", state["sermon_workshop"]["flexible_outlines"]["custom"][1]["id"],
                                  title="Meghívás", text="")
    assert save_outline_template(state, "háromlépéses") == template_id
    assert len(outline_templates(state)) == 1
    assert outline_templates(state)[0]["titles"] == ["Az apa futása", "Meghívás"]
    assert save_outline_template(state, "   ") is None

    other = {"sermon_workshop": get_default_sermon_workshop(), OUTLINE_TEMPLATES_KEY: state[OUTLINE_TEMPLATES_KEY]}
    sw = other["sermon_workshop"]
    sw["flexible_blueprints"]["custom"] = {"stale": True}
    sw["flexible_outlines"]["simple"][0]["text"] = "Egyszerű tartalom"
    sw["arc"]["entry"]["text"] = "Hétpontos tartalom"
    assert apply_outline_template(other, template_id)
    sw = other["sermon_workshop"]  # ensure_sermon_workshop_state normalizálhat (új objektum)
    assert sw["outline_model"] == "custom"
    assert [p["title"] for p in sw["flexible_outlines"]["custom"]] == ["Az apa futása", "Meghívás"]
    assert all(p["text"] == "" and p["id"] for p in sw["flexible_outlines"]["custom"])
    assert sw["flexible_blueprints"]["custom"] is None
    assert sw["flexible_outlines"]["simple"][0]["text"] == "Egyszerű tartalom"
    assert sw["arc"]["entry"]["text"] == "Hétpontos tartalom"
    assert not apply_outline_template(other, "nincs-ilyen")


def test_default_model_applies_to_new_work_and_survives_template_deletion():
    state = custom_state(["Kérdés", "Válasz"])
    template_id = save_outline_template(state, "Kérdés-válasz")
    fresh = {OUTLINE_TEMPLATES_KEY: state[OUTLINE_TEMPLATES_KEY]}
    ensure_sermon_workshop_state(fresh)
    apply_default_outline_model(fresh)  # nincs beállítva → hétpontos, mint eddig
    assert fresh["sermon_workshop"]["outline_model"] == "seven_point"

    fresh[DEFAULT_OUTLINE_MODEL_KEY] = "simple"
    apply_default_outline_model(fresh)
    assert fresh["sermon_workshop"]["outline_model"] == "simple"

    fresh["sermon_workshop"] = get_default_sermon_workshop()
    fresh[DEFAULT_OUTLINE_MODEL_KEY] = "template:" + template_id
    apply_default_outline_model(fresh)
    assert fresh["sermon_workshop"]["outline_model"] == "custom"
    assert [p["title"] for p in fresh["sermon_workshop"]["flexible_outlines"]["custom"]] == ["Kérdés", "Válasz"]

    delete_outline_template(fresh, template_id)
    assert outline_templates(fresh) == []
    assert fresh[DEFAULT_OUTLINE_MODEL_KEY] == "seven_point"


def test_full_outline_prompt_includes_main_idea_and_focus_only_when_set():
    prompts = []

    def generate(prompt, **kwargs):
        prompts.append(prompt)
        points = state["sermon_workshop"]["flexible_outlines"]["custom"]
        return json.dumps({"points": [{"id": p["id"], "text": "Javaslat"} for p in points]})

    state = custom_state(["Egy"])
    assert generate_seven_point_arc(state, generate_fn=generate).ok
    assert "FŐ GONDOLATA" not in prompts[0] and "FÓKUSZMONDATA" not in prompts[0]

    state["text_workshop"] = {"text_main_idea": "Isten keresi az elveszettet."}
    state["sermon_workshop"]["sermon_main_idea"] = "Az Atya mindkét fiút hazahívja."
    assert generate_seven_point_arc(state, generate_fn=generate).ok
    assert "A TEXTUS FŐ GONDOLATA" in prompts[1] and "Isten keresi az elveszettet." in prompts[1]
    assert "AZ IGEHIRDETÉS FÓKUSZMONDATA" in prompts[1] and "Az Atya mindkét fiút hazahívja." in prompts[1]


def _blueprint_with_grounding(points, grounded):
    return json.dumps({
        "central_claim": "Isten keres.", "textual_center": "Az apa futása.",
        "desired_listener_movement": "Hazatérés.",
        "arc_fit": {"verdict": "weak_fit", "reason": ""},
        "recommended_structure": {"mode": "custom", "movements": [
            {"key": p["id"], "function": "Kifejtés", "core_idea": "Gondolat", "grounded_in": list(grounded)}
            for p in points]},
    })


def test_flexible_blueprint_keeps_only_sources_present_in_prompt():
    unfounded = ["Lk 15,20", "arc.entry", "text_summary.main_idea", "raw.exegesis", "text_main_idea"]
    prompts = []

    def generate(prompt, **kwargs):
        prompts.append(prompt)
        points = state["sermon_workshop"]["flexible_outlines"]["custom"]
        return _blueprint_with_grounding(points, unfounded + ["sermon_main_idea"])

    # Nincs fókuszmondat: minden hivatkozás megalapozatlan → üres lista.
    state = custom_state(["Egy", "Kettő"])
    out = generate_sermon_blueprint(state, generate_fn=generate)
    assert out.ok, out
    assert all(m["grounded_in"] == [] for m in out.blueprint["recommended_structure"]["movements"])
    assert "legyen üres" in prompts[-1]

    # Fókuszmondat megadva: csak az marad, mert csak az szerepelt a promptban
    # (a textus fő gondolata üres, a többi forrás nem került be).
    state["sermon_workshop"]["sermon_main_idea"] = "Az Atya hazahív."
    out = generate_sermon_blueprint(state, generate_fn=generate)
    assert out.ok, out
    assert all(m["grounded_in"] == ["sermon_main_idea"]
               for m in out.blueprint["recommended_structure"]["movements"])
    assert "Az Atya hazahív." in prompts[-1] and "sermon_main_idea" in prompts[-1]


def render_editor():
    from sermon_workshop_ui import render_outline_model_editor
    render_outline_model_editor()


def render_setting():
    from sermon_workshop_ui import render_default_outline_model_setting
    render_default_outline_model_setting()


def _stub_app(monkeypatch, session):
    import app as app_mod

    monkeypatch.setattr(app_mod.st, "session_state", session)
    monkeypatch.setattr(app_mod, "_reset_language_grounding_warnings", lambda: None)
    monkeypatch.setattr(app_mod, "_queue_project_widget_sync_from_state", lambda: None)
    return app_mod


def test_app_new_work_uses_default_and_keeps_templates(monkeypatch):
    session = custom_state(["Egy", "Kettő"], {0: "Prédikációs tartalom"})
    template_id = save_outline_template(session, "Kétpontos")
    session[DEFAULT_OUTLINE_MODEL_KEY] = "template:" + template_id
    app_mod = _stub_app(monkeypatch, session)
    app_mod._clear_workspace_content()
    sw = session["sermon_workshop"]
    assert sw["outline_model"] == "custom"
    assert [(p["title"], p["text"]) for p in sw["flexible_outlines"]["custom"]] == [("Egy", ""), ("Kettő", "")]
    assert [t["id"] for t in session[OUTLINE_TEMPLATES_KEY]] == [template_id]


# ---------------------------------------------------------------------------
# Fiókszintű tárolás (user_preferences) — hamis Supabase RPC, ugyanazzal a
# revíziós szemantikával, mint a migráció SQL-függvényei.
# ---------------------------------------------------------------------------
class FakePreferencesServer:
    def __init__(self):
        self.rows = {}
        self.fail = False
        self.calls = []

    def rpc(self, name, params):
        self.calls.append((name, dict(params)))
        server = self

        class _Call:
            def execute(self_inner):
                if server.fail:
                    raise ConnectionError("hálózati hiba")
                return type("R", (), {"data": server._run(name, params)})()
        return _Call()

    def _run(self, name, params):
        sub = params["p_owner_sub"]
        row = self.rows.get(sub)
        if name == "get_user_preferences":
            return [dict(preferences=json.loads(json.dumps(row["preferences"])), revision=row["revision"],
                         schema_version=1)] if row else []
        assert name == "save_user_preferences"
        expected = params["p_expected_revision"]
        if expected == 0 and row is None:
            self.rows[sub] = {"preferences": params["p_preferences"], "revision": 1}
            return [dict(ok=True, preferences=params["p_preferences"], revision=1)]
        if row is not None and row["revision"] == expected:
            row.update(preferences=params["p_preferences"], revision=expected + 1)
            return [dict(ok=True, preferences=params["p_preferences"], revision=expected + 1)]
        return [dict(ok=False, preferences=row["preferences"], revision=row["revision"])] if row else []


@pytest.fixture()
def server(monkeypatch):
    fake = FakePreferencesServer()
    fake.current_sub = "sub"  # a hitelesített Streamlit-munkamenet `sub`-ja
    monkeypatch.setattr(prefs_storage, "_client", lambda: fake)
    monkeypatch.setattr(prefs_storage, "_authenticated_sub", lambda: fake.current_sub)
    return fake


def test_logged_in_preferences_load_save_and_clear(server):
    server.current_sub = "google-sub-1"
    server.rows["google-sub-1"] = {"revision": 3, "preferences": {
        "outline": {"templates": [{"id": "t1", "name": "Mentett", "titles": ["A", "B"]}],
                    "default_model": "template:t1"},
        "jovobeli": {"megmarad": True}}}
    state = custom_state(["Új pont"])
    assert load_user_preferences_into_session(state, "google-sub-1")
    assert [t["name"] for t in state[OUTLINE_TEMPLATES_KEY]] == ["Mentett"]
    assert state[DEFAULT_OUTLINE_MODEL_KEY] == "template:t1"
    assert not load_user_preferences_into_session(state, "google-sub-1")  # egyszer tölt

    ok, template_id = update_user_preferences(state, lambda p: save_outline_template(p, "Saját"))
    assert ok and template_id
    stored = server.rows["google-sub-1"]
    assert stored["revision"] == 4
    assert [t["name"] for t in stored["preferences"]["outline"]["templates"]] == ["Mentett", "Saját"]
    assert stored["preferences"]["jovobeli"] == {"megmarad": True}  # más névtér érintetlen
    assert "Új pont" in json.dumps(stored, ensure_ascii=False)  # cím: szerkezet
    assert state[OUTLINE_TEMPLATES_KEY] == stored["preferences"]["outline"]["templates"]

    clear_user_preferences(state)
    assert not any(k in state for k in (OUTLINE_TEMPLATES_KEY, DEFAULT_OUTLINE_MODEL_KEY, PREFS_OWNER_KEY))


def test_conflict_reapplies_operation_on_fresh_server_state(server):
    state = custom_state(["Egy"])
    load_user_preferences_into_session(state, "sub")
    assert update_user_preferences(state, lambda p: save_outline_template(p, "Első"))[0]
    # másik lap/eszköz közben mentett
    server.rows["sub"]["preferences"]["outline"]["templates"].append({"id": "x", "name": "Másik lapról", "titles": ["Z"]})
    server.rows["sub"]["revision"] += 1
    ok, _ = update_user_preferences(state, lambda p: save_outline_template(p, "Harmadik"))
    assert ok
    names = [t["name"] for t in server.rows["sub"]["preferences"]["outline"]["templates"]]
    assert names == ["Első", "Másik lapról", "Harmadik"]
    assert [t["name"] for t in state[OUTLINE_TEMPLATES_KEY]] == names


def test_network_failure_never_overwrites_saved_models(server):
    server.rows["sub"] = {"revision": 2, "preferences": {"outline": {
        "templates": [{"id": "t", "name": "Mentett", "titles": ["A"]}], "default_model": "simple"}}}
    state = custom_state(["Egy"])
    server.fail = True
    assert not load_user_preferences_into_session(state, "sub")
    assert state[PREFS_OWNER_KEY] == "sub" and state[OUTLINE_TEMPLATES_KEY] == []
    assert update_user_preferences(state, lambda p: save_outline_template(p, "Új")) == (False, None)
    server.fail = False
    # hiba után az első módosítás előbb újraolvas → a mentett modell megmarad
    assert update_user_preferences(state, lambda p: save_outline_template(p, "Új"))[0]
    assert [t["name"] for t in server.rows["sub"]["preferences"]["outline"]["templates"]] == ["Mentett", "Új"]


def test_workspace_file_and_cloud_project_never_carry_account_preferences():
    state = custom_state(["Egy"])
    state[OUTLINE_TEMPLATES_KEY] = [{"id": "t", "name": "Fiókos", "titles": ["A"]}]
    state[DEFAULT_OUTLINE_MODEL_KEY] = "template:t"
    payload = build_workspace_payload(version="t", state=state)
    assert OUTLINE_TEMPLATES_KEY not in payload and DEFAULT_OUTLINE_MODEL_KEY not in payload
    assert OUTLINE_TEMPLATES_KEY not in build_project_data(state)
    # a korábbi (köztes) fájlformátum is betölthető, a preferenciák figyelmen kívül maradnak
    legacy = dict(payload, **{OUTLINE_TEMPLATES_KEY: state[OUTLINE_TEMPLATES_KEY],
                              DEFAULT_OUTLINE_MODEL_KEY: "template:t"})
    report = sanitize_workspace_import_bytes(json.dumps(legacy, ensure_ascii=False).encode())
    assert not report.rejected
    assert OUTLINE_TEMPLATES_KEY not in report.data and DEFAULT_OUTLINE_MODEL_KEY not in report.data
    assert report.data["sermon_workshop"]["flexible_outlines"]["custom"][0]["title"] == "Egy"
    fingerprint = project_content_fingerprint(state)
    state[OUTLINE_TEMPLATES_KEY] = []
    assert project_content_fingerprint(state) == fingerprint


def test_app_sync_guest_clears_and_login_loads_default_into_untouched_work(monkeypatch, server):
    server.rows["sub"] = {"revision": 1, "preferences": {"outline": {
        "templates": [], "default_model": "simple"}}}
    session = {OUTLINE_TEMPLATES_KEY: [{"id": "maradvány", "name": "X", "titles": ["A"]}]}
    app_mod = _stub_app(monkeypatch, session)
    monkeypatch.setattr(app_mod, "_owner_sub", lambda: None)
    app_mod._sync_user_preferences()
    assert OUTLINE_TEMPLATES_KEY not in session  # vendégnél semmi személyes nem marad

    monkeypatch.setattr(app_mod, "_owner_sub", lambda: "sub")
    ensure_sermon_workshop_state(session)
    app_mod._sync_user_preferences()
    assert session["sermon_workshop"]["outline_model"] == "simple"
    assert session[PREFS_OWNER_KEY] == "sub"

    # Megnyitott projektnél a betöltés nem írja át a munkát; projektbetöltés
    # pedig a fiókszintű preferenciákat nem írja felül.
    other = {"current_project_id": "p1", "sermon_workshop": get_default_sermon_workshop()}
    app_mod = _stub_app(monkeypatch, other)
    monkeypatch.setattr(app_mod, "_owner_sub", lambda: "sub")
    app_mod._sync_user_preferences()
    assert other["sermon_workshop"]["outline_model"] == "seven_point"
    app_mod._apply_project_data_to_session(build_project_data(custom_state(["Projektpont"])))
    assert other[DEFAULT_OUTLINE_MODEL_KEY] == "simple" and other[PREFS_OWNER_KEY] == "sub"


def test_ui_guest_sees_only_notice_and_no_default_setting():
    app = AppTest.from_function(render_editor).run()
    app.selectbox(key="sw_outline_model").select("custom").run()
    captions = " ".join(c.value for c in app.caption)
    assert "Jelentkezz be saját homiletikai modelljeid mentéséhez." in captions
    assert not any(e.label == "Saját modellek" for e in app.expander)
    assert not [b for b in app.button if b.key and b.key.startswith("sw_template_")]
    # a vendég vázlata ugyanúgy szerkeszthető
    app.button(key="sw_flexible_custom_add").click().run()
    assert len(app.session_state["sermon_workshop"]["flexible_outlines"]["custom"]) == 1
    setting = AppTest.from_function(render_setting).run()
    assert not [s for s in setting.selectbox if s.key == "settings_default_outline_model"]


def test_ui_logged_in_save_load_delete_and_default_persist(server):
    app = AppTest.from_function(render_editor)
    app.session_state[PREFS_OWNER_KEY] = "sub"
    app.session_state[OUTLINE_TEMPLATES_KEY] = []
    app.session_state[DEFAULT_OUTLINE_MODEL_KEY] = "seven_point"
    app.session_state["_user_prefs_revision"] = 0
    app.session_state["_user_prefs_raw"] = {}
    app.run()
    app.selectbox(key="sw_outline_model").select("custom").run()
    for _ in range(2):
        app.button(key="sw_flexible_custom_add").click().run()
    points = app.session_state["sermon_workshop"]["flexible_outlines"]["custom"]
    for point, title in zip(points, ["Belépés", "Kifutás"]):
        app.text_input(key=f"sw_flexible_custom_{point['id']}_title").set_value(title).run()
    app.text_area(key=f"sw_flexible_custom_{points[0]['id']}_text").set_value("Saját szöveg").run()

    app.text_input(key="sw_template_name").set_value("Kétlépéses").run()
    app.button(key="sw_template_save").click().run()
    assert not app.exception
    stored = server.rows["sub"]["preferences"]["outline"]["templates"]
    assert [t["titles"] for t in stored] == [["Belépés", "Kifutás"]]
    assert "Saját szöveg" not in json.dumps(server.rows, ensure_ascii=False)

    assert app.button(key="sw_template_apply").disabled
    app.checkbox(key="sw_template_confirm_replace").check().run()
    app.button(key="sw_template_apply").click().run()
    custom = app.session_state["sermon_workshop"]["flexible_outlines"]["custom"]
    assert [(p["title"], p["text"]) for p in custom] == [("Belépés", ""), ("Kifutás", "")]

    setting = AppTest.from_function(render_setting)
    for key in (PREFS_OWNER_KEY, OUTLINE_TEMPLATES_KEY, DEFAULT_OUTLINE_MODEL_KEY,
                "_user_prefs_revision", "_user_prefs_raw"):
        setting.session_state[key] = app.session_state[key]
    setting.run()
    setting.selectbox(key="settings_default_outline_model").select_index(3).run()
    assert server.rows["sub"]["preferences"]["outline"]["default_model"] == "template:" + stored[0]["id"]

    # a beállítás-panel mentése után a szerkesztő elavult revízióval ment → ütközés, újraalkalmazás
    app.checkbox(key="sw_template_confirm_delete").check().run()
    app.button(key="sw_template_delete").click().run()
    assert not app.exception
    assert server.rows["sub"]["preferences"]["outline"] == {"templates": [], "default_model": "seven_point"}


def test_account_switch_or_logout_never_writes_other_users_row(server):
    server.rows["alice"] = {"revision": 1, "preferences": {"outline": {
        "templates": [{"id": "a", "name": "Alice modellje", "titles": ["A"]}], "default_model": "simple"}}}
    server.rows["bob"] = {"revision": 1, "preferences": {"outline": {"templates": [], "default_model": "custom"}}}
    state = custom_state(["Egy"])
    server.current_sub = "alice"
    assert load_user_preferences_into_session(state, "alice")
    # a munkamenet közben más fiók (vagy kijelentkezés) — a betöltött adat nem írható
    server.current_sub = "bob"
    assert update_user_preferences(state, lambda p: save_outline_template(p, "Bob próbája")) == (False, None)
    assert PREFS_OWNER_KEY not in state and OUTLINE_TEMPLATES_KEY not in state
    server.current_sub = None
    assert not load_user_preferences_into_session(state, "alice")  # nem hitelesített sub-ot nem tölt
    assert PREFS_OWNER_KEY not in state
    # a hívó által megadott, a munkamenettől eltérő azonosítóval sem olvas
    server.current_sub = "bob"
    assert not load_user_preferences_into_session(state, "alice")
    assert [name for name, _ in server.calls].count("save_user_preferences") == 0
    assert server.rows["alice"]["preferences"]["outline"]["templates"][0]["name"] == "Alice modellje"
    assert server.rows["bob"]["revision"] == 1


def test_privileged_client_is_separate_and_fails_closed(monkeypatch):
    prefs_storage._privileged_client.cache_clear()
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    import streamlit as st
    monkeypatch.setattr(st, "secrets", {"supabase": {"url": "https://example.supabase.co",
                                                     "key": "sb_publishable_csak-anon"}}, raising=False)
    created = []
    monkeypatch.setattr("supabase.create_client", lambda url, key: created.append(key) or object())
    with pytest.raises(prefs_storage.UserPreferencesError):
        prefs_storage._client()
    assert created == []  # a publishable kulcsra soha nem esik vissza
    with pytest.raises(prefs_storage.UserPreferencesError):
        prefs_storage.fetch_user_preferences("sub")

    prefs_storage._privileged_client.cache_clear()
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "service-role-teszt")
    prefs_storage._client()
    assert created == ["service-role-teszt"]
    prefs_storage._privileged_client.cache_clear()


def test_storage_never_uses_the_shared_publishable_client():
    import inspect
    source = inspect.getsource(prefs_storage)
    assert "get_supabase_client" not in source and "supabase_client" not in source


def test_migration_grants_functions_only_to_service_role():
    import re
    from pathlib import Path
    sql = Path(__file__).resolve().parents[1].joinpath(
        "supabase", "migrations", "20261211120000_user_preferences.sql").read_text(encoding="utf-8")
    code = "\n".join(line.split("--", 1)[0] for line in sql.splitlines()).lower()
    for fn in ("get_user_preferences(text)", "save_user_preferences(text, jsonb, integer, integer)"):
        assert f"revoke all on function public.{fn} from public, anon, authenticated;" in code
        grants = re.findall(rf"grant execute on function public\.{re.escape(fn)} to ([^;]+);", code)
        assert grants == ["service_role"], grants
    assert "revoke all on table public.user_preferences from public, anon, authenticated;" in code
    assert not re.search(r"grant [^;]* on table public\.user_preferences to [^;]*(anon|authenticated)", code)
    assert "enable row level security" in code
    assert code.count("security definer") == 2 and code.count("set search_path = ''") == 2

