"""Vágóasztal mentor — M0: a szabálycsomag betöltése és a kódszerződés."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from cutting_table_mentor_context import scope_builders
from cutting_table_mentor_rules import (
    DEFAULT_RULES_DIR,
    FIELD_CATALOG,
    NEVER_SENT_FIELDS,
    RESPONSE_FIELDS,
    SCOPES,
    STATUS_VALUES,
    VIEWS,
    default_rule_package,
    load_rule_package,
)

ROOT = Path(__file__).resolve().parents[1]


def _copy_rules(tmp_path: Path) -> Path:
    target = tmp_path / "mentor_rules"
    shutil.copytree(DEFAULT_RULES_DIR, target)
    return target


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_repository_package_loads_without_errors():
    package = default_rule_package()
    assert package.errors == ()
    assert package.usable
    assert set(package.modules) == {"mentor"}
    module = package.module("mentor")
    assert module.visible_word_limit == 100
    assert module.max_variant_sentences == 2
    assert module.min_sources_for_bible_claim == 1  # D7
    assert package.rules_version(module) == "0.3.1/mentor@0.1.0"


def test_one_mentor_with_exactly_one_viewpoint_per_view():
    package = default_rule_package()
    module = package.module("mentor")
    assert [q.views for q in module.questions] == [(view,) for view in VIEWS]
    for view in VIEWS:
        found, question = package.for_view(view)
        assert found is module and question.guidance and question.label
        assert question.fields <= set(FIELD_CATALOG)
        assert "bible.verses" in question.fields  # a hűség minden nézetben érvényes
    # A Halláspróbából csak a látható szöveg és a versek mennek ki.
    assert package.for_view("rehearsal")[1].fields == {"segment.text", "bible.verses"}


def test_acceptance_cases_are_loaded_and_split():
    module = default_rule_package().module("mentor")
    ids = [c.id for c in module.cases]
    assert ids == [f"E{n:02d}" for n in range(1, 17)]
    kinds = {c.id: c.kind for c in module.cases}
    assert kinds["E15"] == kinds["E16"] == "technical"
    assert kinds["E03"] == "pastoral"


def test_response_schema_matches_code_contract():
    schema = json.loads((DEFAULT_RULES_DIR / "common" / "response_schema.json").read_text(encoding="utf-8"))
    assert tuple(schema["required"]) == RESPONSE_FIELDS
    assert tuple(schema["properties"]["allapot"]["enum"]) == STATUS_VALUES
    assert schema["additionalProperties"] is False


def test_never_sent_fields_cannot_be_in_the_whitelist():
    assert not (NEVER_SENT_FIELDS & set(FIELD_CATALOG))


def test_every_known_scope_has_a_builder():
    assert set(SCOPES) == set(scope_builders())


def test_field_outside_whitelist_disables_only_that_module(tmp_path):
    root = _copy_rules(tmp_path)
    extra = root / "modules" / "extra"
    shutil.copytree(root / "modules" / "mentor", extra)
    _edit(extra / "module.toml", 'id = "mentor"', 'id = "extra"')
    _edit(extra / "module.toml", '"segment.text",', '"segment.text", "segment.private_note",')
    _edit(root / "manifest.toml", 'modules = ["mentor"]', 'modules = ["mentor", "extra"]')
    package = load_rule_package(root)
    assert set(package.modules) == {"mentor"}
    assert any("extra" in e and "fehérlistán kívüli" in e for e in package.errors)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("visible_word_limit = 100", "visible_word_limit = 400", "visible_word_limit"),
        ("min_sources_for_bible_claim = 1", "min_sources_for_bible_claim = 0", "min_sources_for_bible_claim"),
        ("thinking_budget = 1024", "thinking_budget = 4096", "thinking_budget"),
        ('scope = "unit"', 'scope = "whole_project"', "hatókör"),
        ('views = ["scenes"]', 'views = ["kitchen"]', "nézet"),
        ('intents = ["observation", "variant"]', 'intents = ["variant"]', "szándék"),
        (', "bible.verses"]', "]", "bible.verses"),
        ('model_tier = "standard"', 'model_tier = "turbo"', "modellszint"),
    ],
)
def test_invalid_module_settings_are_rejected(tmp_path, old, new, message):
    root = _copy_rules(tmp_path)
    _edit(root / "modules" / "mentor" / "module.toml", old, new)
    package = load_rule_package(root)
    assert package.module("mentor") is None
    assert any(message in e for e in package.errors), package.errors


def test_broken_schema_makes_package_unusable(tmp_path):
    root = _copy_rules(tmp_path)
    _edit(root / "common" / "response_schema.json", '"hianyos_forras"', '"hianyzo_forras"')
    package = load_rule_package(root)
    assert not package.usable
    assert package.errors and package.errors[0].startswith("common:")


@pytest.mark.parametrize("name", ["instruction.md", "rules.md", "questions/grid.md"])
def test_missing_text_file_disables_module(tmp_path, name):
    root = _copy_rules(tmp_path)
    (root / "modules" / "mentor" / name).unlink()
    assert load_rule_package(root).module("mentor") is None


def test_mentor_modules_import_without_streamlit():
    code = (
        "import sys; import cutting_table_mentor_engine, cutting_table_mentor_context, "
        "cutting_table_mentor_rules; print('streamlit' in sys.modules)"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); {code}"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"
