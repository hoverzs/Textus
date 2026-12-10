"""IgeFalatok phase 5: artifact runtime, passage search, finalization and UI.

Uses a small synthetic artifact built with the real store schema, so the tests
are network-free and independent of the local production artifact.
"""

from __future__ import annotations

import hashlib
import json
import sys
import types
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from igefalat import aid_store  # noqa: E402
from textus_kb import igefalat_runtime as runtime  # noqa: E402
from textus_kb.igefalat_repository import IgefalatRepository, get_repository, parse_query  # noqa: E402

BODY = ("## Homiletikai mag és központi feszültség\n- A tékozló fiú [SZ1]\n"
        "## Exegetikai és teológiai súlypontok\n- Atyai irgalom [F1]\n"
        "## Lehetséges homiletikai irányok\n- Hazatérés [MI]\n"
        "## Aktualizálási lehetőségek\n- Otthontalanság [SZ1, MI]\n"
        "## Értelmezési buktatók\n- Moralizálás [F1]")


def _aid(aid_id, label, book, sc, sv, ec, ev, body=BODY):
    md = (f"# {label} – homiletikai segédanyag\n\n{body}\n\n## Források\n*Az [MI] jelölésű pontok …*\n\n"
          "**Szakács Tamás jegyzetei (IgeFalatok)**\n- [SZ1] Szakács Tamás, „Teszt”, 2010. https://example.invalid/sz1")
    row = {"aid_id": aid_id, "reference_label": label, "reference_core": aid_id.split("#")[0], "book_id": book,
           "prompt_version": "v-test", "model": "m", "model_version": "m", "status": "ok", "problems": "[]",
           "warnings": "[]", "words": 400, "tags_own": 2, "tags_literature": 2, "tags_ai": 2, "markdown": md,
           "finish_reason": "STOP", "prompt_tokens": 1, "output_tokens": 1, "thinking_tokens": 0,
           "cost_usd": 0.001, "latency_ms": 1, "error": None}
    passages = [(0, book, sc, sv, ec, ev, f"{book}.{sc}.{sv}-{ev}")]
    sources = [("SZ1", "own", "Szakács Tamás, „Teszt”, 2010", "d1", "https://example.invalid/sz1", None)]
    return row, passages, [], sources


@pytest.fixture()
def artifact(tmp_path) -> Path:
    path = tmp_path / "igefalat_aids.sqlite3"
    conn = aid_store.connect(path)
    for rec in (_aid("Luke.15.11-32#a", "Lk 15,11-32", "Luke", 15, 11, 15, 32),
                _aid("Luke.15.1-10#b", "Lk 15,1-10", "Luke", 15, 1, 15, 10),
                _aid("Luke.15.1-32#c", "Lk 15,1-32", "Luke", 15, 1, 15, 32),
                _aid("John.3.16-21#d", "Jn 3,16-21", "John", 3, 16, 3, 21)):
        aid_store.store_result(conn, *rec)
    aid_store.set_meta(conn, schema_version=runtime.SCHEMA_VERSION)
    conn.close()
    return path


# ---- runtime ---------------------------------------------------------------------------------

def test_status_missing_and_schema_mismatch(tmp_path, artifact):
    assert runtime.get_status(tmp_path / "nope.sqlite3").reason == "database_missing"
    assert runtime.get_status(artifact).available
    conn = aid_store.connect(artifact)
    aid_store.set_meta(conn, schema_version="0")
    conn.close()
    assert runtime.get_status(artifact).reason == "schema_incompatible"


def _fake_supabase(monkeypatch, data: bytes, calls: list):
    class Bucket:
        def download(self, obj):
            calls.append(obj)
            return data

    client = types.SimpleNamespace(storage=types.SimpleNamespace(from_=lambda b: Bucket()))
    monkeypatch.setitem(sys.modules, "supabase_client",
                        types.SimpleNamespace(get_supabase_client=lambda: client))


def test_explicit_path_never_downloads(tmp_path, monkeypatch):
    calls: list = []
    _fake_supabase(monkeypatch, b"x", calls)
    status = runtime.ensure_status(tmp_path / "missing.sqlite3")
    assert status.reason == "database_missing" and calls == []


def test_download_checksum_mismatch_is_discarded(tmp_path, monkeypatch, artifact):
    calls: list = []
    _fake_supabase(monkeypatch, artifact.read_bytes(), calls)
    target = tmp_path / "dl" / "aids.sqlite3"
    status = runtime.ensure_status(target, storage_bucket_id="b", storage_object_path="o",
                                   expected_database_sha256="0" * 64)
    assert status.reason == "database_checksum_mismatch" and not target.exists() and calls == ["o"]


def test_download_strict_validation_then_atomic_install_and_cache(tmp_path, monkeypatch, artifact):
    calls: list = []
    data = artifact.read_bytes()
    _fake_supabase(monkeypatch, data, calls)
    target = tmp_path / "dl" / "aids.sqlite3"
    sha = hashlib.sha256(data).hexdigest()
    # the pinned production invariants reject a 4-record artifact
    bad = runtime.ensure_status(target, storage_bucket_id="b", storage_object_path="o", expected_database_sha256=sha)
    assert bad.reason == "metadata_validation_failed" and not target.exists()
    monkeypatch.setattr(runtime, "EXPECTED_AID_COUNT", 4)
    monkeypatch.setattr(runtime, "EXPECTED_CONTENT_HASH", runtime.content_hash(aid_store.connect(artifact)))
    ok = runtime.ensure_status(target, storage_bucket_id="b", storage_object_path="o", expected_database_sha256=sha)
    assert ok.available and target.is_file() and not target.with_suffix(".sqlite3.part").exists()
    again = runtime.ensure_status(target, storage_bucket_id="b", storage_object_path="o")
    assert again.available and calls == ["o", "o"]  # local file is the cache: no third download


def test_unconfigured_storage_fails_closed(tmp_path, monkeypatch):
    monkeypatch.delenv(runtime.IGEFALAT_STORAGE_BUCKET_ENV_VAR, raising=False)
    monkeypatch.delenv(runtime.IGEFALAT_STORAGE_OBJECT_ENV_VAR, raising=False)
    monkeypatch.setattr(runtime, "_configured", lambda key, env: "")
    monkeypatch.setenv(runtime.IGEFALAT_DATABASE_PATH_ENV_VAR, "")
    monkeypatch.setattr(runtime, "DEFAULT_DATABASE_PATH", tmp_path / "none.sqlite3")
    assert runtime.ensure_status().reason == "storage_not_configured"


def test_pinned_content_hash_matches_local_artifact():
    path = runtime.DEFAULT_DATABASE_PATH
    if not path.is_file():
        pytest.skip("local IgeFalatok artifact not built")
    status = runtime._validate_database(path, strict=True)
    assert status.available, status.detail


# ---- search ----------------------------------------------------------------------------------

def test_exact_match_first_then_overlaps_by_coverage(artifact):
    matches = IgefalatRepository.load(artifact).find("Lk 15,11–32")
    assert [(m.kind, m.aid.reference_label) for m in matches] == [
        ("exact", "Lk 15,11-32"), ("overlap", "Lk 15,1-32")]
    assert matches[0].aid.body.startswith("## Homiletikai mag")
    assert "[SZ1] Szakács Tamás" in matches[0].aid.sources_markdown


def test_overlap_only_query_and_verse_letters(artifact):
    repo = IgefalatRepository.load(artifact)
    labels = [m.aid.reference_label for m in repo.find("Lk 15,8-12a")]
    assert labels[0] in {"Lk 15,1-10", "Lk 15,1-32", "Lk 15,11-32"} and len(labels) == 3
    assert all(m.kind == "overlap" for m in repo.find("Lk 15,8-12a"))
    assert [m.kind for m in repo.find("Jn 3,16-21b")] == ["exact"]


def test_whole_chapter_query_and_misses(artifact):
    repo = IgefalatRepository.load(artifact)
    assert {m.kind for m in repo.find("Lk 15")} == {"overlap"}
    conn = aid_store.connect(artifact)
    aid_store.store_result(conn, *_aid("Ps.95#f", "Zsolt 95", "Ps", 95, 1, 95, 999))
    conn.close()
    assert [(m.kind, m.aid.reference_label) for m in IgefalatRepository.load(artifact).find("Zsolt 95")] == [
        ("exact", "Zsolt 95")]
    assert repo.find("Mk 1,1-8") == [] and repo.find("nem igehely") == [] and repo.find("") == []
    assert parse_query("Róm 13,11-14").book_id == "Rom"
    assert parse_query("Rm 13,11-14") == parse_query("Róm 13,11-14")
    assert parse_query("Kol 3,17–4,1").end == (4, 1)
    assert parse_query("Lk 6, 36-42") == parse_query("Lk 6,36-42")
    assert parse_query("1Thessz 4,1-8").book_id == "1Thess" and parse_query("Jk 1,22").book_id == "Jas"


def test_repository_cache_refreshes_when_file_changes(artifact):
    first = get_repository(artifact)
    assert get_repository(artifact) is first
    conn = aid_store.connect(artifact)
    aid_store.store_result(conn, *_aid("Mark.1.1-8#e", "Mk 1,1-8", "Mark", 1, 1, 1, 8))
    conn.close()
    assert [m.aid.reference_label for m in get_repository(artifact).find("Mk 1,1-8")] == ["Mk 1,1-8"]


# ---- finalization ----------------------------------------------------------------------------

def test_clean_tag_groups_and_headings():
    assert aid_store.clean_tag_groups("- a [SZ2, F1, 7].") == "- a [SZ2, F1]."
    assert aid_store.clean_tag_groups("- b [7. szabály]") == "- b [MI]"
    assert aid_store.clean_tag_groups("- c [7]") == "- c [MI]"
    assert aid_store.clean_tag_groups("Jer [14,7] és [SZ1]") == "Jer [14,7] és [SZ1]"
    assert aid_store.clean_tag_groups("gyalázatra [2.] –") == "gyalázatra (2. v.) –"
    assert aid_store.clean_tag_groups("ítéletet [2., SZ4].") == "ítéletet (2. v.) [SZ4]."
    assert aid_store.fix_headings("## Aktualizálási lehetőséges\n") == "## Aktualizálási lehetőségek\n"
    assert aid_store.fix_headings("## Valami egészen más\n") == "## Valami egészen más\n"


def test_finalize_keeps_length_as_warning_and_sets_meta(artifact):
    conn = aid_store.connect(artifact)
    short = BODY.replace("- Hazatérés [MI]", "- Hazatérés [SZ1, 7]")
    row, *rest = _aid("Luke.15.11-32#a", "Lk 15,11-32", "Luke", 15, 11, 15, 32, body=short)
    row = dict(row, status="flagged", problems=json.dumps(["terjedelem 30 szó (cél: 350–600)",
                                                           "ismeretlen hivatkozás: SZ9"]))
    aid_store.store_result(conn, row, *rest)
    stats = aid_store.finalize(conn)
    status, warnings, md = conn.execute(
        "SELECT status, warnings, markdown FROM aids WHERE aid_id = 'Luke.15.11-32#a'").fetchone()
    assert status == "ok" and stats["flagged"] == 0 and "[SZ1, 7]" not in md and "Hazatérés [SZ1]" in md
    assert any(w.startswith("terjedelem") for w in json.loads(warnings))
    assert "ismeretlen hivatkozás: SZ9 (eltávolítva)" in json.loads(warnings)
    meta = dict(conn.execute("SELECT key, value FROM meta"))
    assert meta["schema_version"] == "1" and meta["content_hash"] == runtime.content_hash(conn)


def test_finalize_flags_missing_section(artifact):
    conn = aid_store.connect(artifact)
    body = BODY.replace("## Értelmezési buktatók\n- Moralizálás [F1]", "")
    aid_store.store_result(conn, *_aid("John.3.16-21#d", "Jn 3,16-21", "John", 3, 16, 3, 21, body=body))
    aid_store.finalize(conn)
    status, problems = conn.execute("SELECT status, problems FROM aids WHERE aid_id = 'John.3.16-21#d'").fetchone()
    assert status == "flagged" and "Értelmezési buktatók" in problems


# ---- UI --------------------------------------------------------------------------------------

def _render_section() -> None:
    from igefalat_aid_ui import render_igefalat_aid_section

    render_igefalat_aid_section()


def _run(monkeypatch, artifact, passage):
    monkeypatch.setenv(runtime.IGEFALAT_DATABASE_PATH_ENV_VAR, str(artifact))
    app = AppTest.from_function(_render_section)
    if passage is not None:
        app.session_state["last_igehely"] = passage
    return app.run(timeout=60)


def _text(app) -> str:
    return "\n".join([m.value for m in app.markdown] + [c.value for c in app.caption])


def test_ui_shows_full_aid_with_origin_authorship_ai_note_and_sources(monkeypatch, artifact):
    app = _run(monkeypatch, artifact, "Lk 15,11–32")
    assert not app.exception
    text = _text(app)
    assert "Eredeti textus: **Lk 15,11-32** · pontos egyezés" in text
    assert "#### Homiletikai mag és központi feszültség" in text and "Otthontalanság [SZ1, MI]" in text
    assert "Szakács Tamás" in text and "MI-vel feldolgozott" in text
    assert [e.label for e in app.expander] == ["Forrásjegyzék"]
    assert app.selectbox[0].options[0] == "Lk 15,11-32 — pontos egyezés"


def test_ui_switches_to_an_overlapping_aid(monkeypatch, artifact):
    app = _run(monkeypatch, artifact, "Lk 15,11–32")
    app.selectbox[0].select("Lk 15,1-32 — átfedő textus").run(timeout=60)
    assert "Eredeti textus: **Lk 15,1-32** · átfedő textus" in _text(app)


def test_ui_no_match_and_no_passage_notices(monkeypatch, artifact):
    app = _run(monkeypatch, artifact, "Mk 1,1-8")
    assert not app.exception and "Nincs IgeFalatok-segédanyag ehhez a textushoz" in _text(app)
    assert not app.expander
    app = _run(monkeypatch, artifact, None)
    assert "Nincs megadott igehely" in _text(app)


def test_ui_unavailable_database_is_a_quiet_notice(monkeypatch, tmp_path):
    app = _run(monkeypatch, tmp_path / "missing.sqlite3", "Lk 15,11–32")
    assert not app.exception and "most nem érhetők el" in _text(app)


def test_sermon_workshop_shell_renders_the_section_last():
    src = (ROOT / "sermon_workshop_ui.py").read_text(encoding="utf-8")
    shell = src.split("def render_sermon_workshop_shell", 1)[1].split("__all__", 1)[0]
    assert shell.index("render_flat_developed_outline_section(") < shell.index("render_igefalat_aid_section()")


def test_source_links_shortened_and_ai_note_not_repeating_title():
    from igefalat_aid_ui import AI_NOTE, shorten_source_links

    assert not AI_NOTE.startswith("MI-vel feldolgozott")
    url = "https://igefalat.lutheran.hu/%C3%93SZ/1%20-%20T%C3%B3ra/2M%C3%B3z%2019%2C3-8.odt"
    lit = "- [F5] Spinetoli: Lukács (Agapé vagy http://www.mek.iif.hu/porta/lukacs)"
    out = shorten_source_links(f"- [SZ2] Szakács Tamás, „Cím”, 2014. {url}\n{lit}")
    assert f"[megnyitás](<{url}>)" in out
    assert out.count("%C3%93SZ") == 1  # only inside the link target, not as visible text
    assert lit in out  # literature URLs untouched
