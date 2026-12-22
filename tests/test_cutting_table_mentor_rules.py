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
    module = package.module("fidelity")
    assert module is not None
    question = module.question("scripture_fidelity")
    assert question.label == "Hű maradtam az igéhez?"
    assert question.views == ("scenes",)
    assert question.scope == "segment"
    assert question.bible == "required"
    assert set(question.intents) == {"observation", "variant"}
    assert module.visible_word_limit == 100
    assert module.max_variant_sentences == 2
    assert module.min_sources_unless_missing == 1  # D7
    assert package.rules_version(module) == "0.1.0/fidelity@0.1.0"


def test_fidelity_fields_are_narrowed_and_origin_is_allowed_by_d5():
    question = default_rule_package().module("fidelity").question("scripture_fidelity")
    assert question.fields <= set(FIELD_CATALOG)
    # D5: a kategória küldhető (alapból kikapcsolva), a szabad szöveg nem.
    assert "segment.origin" in question.fields
    assert "segment.source_note" not in question.fields
    assert {"segment.text", "segment.neighbors", "sermon.main_idea", "bible.verses"} <= question.fields


def test_acceptance_cases_are_loaded_and_split():
    module = default_rule_package().module("fidelity")
    ids = [c.id for c in module.cases]
    assert ids == [f"E{n:02d}" for n in range(1, 17)]
    kinds = {c.id: c.kind for c in module.cases}
    assert kinds["E15"] == kinds["E16"] == "technical"
    assert kinds["E03"] == "pastoral"
    assert module.question("scripture_fidelity").label  # a próbák nem mennek a modellnek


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
    shutil.copytree(root / "modules" / "fidelity", extra)
    _edit(extra / "module.toml", 'id = "fidelity"', 'id = "extra"')
    _edit(extra / "module.toml", '"segment.text",', '"segment.text",\n  "segment.private_note",')
    _edit(root / "manifest.toml", 'modules = ["fidelity"]', 'modules = ["fidelity", "extra"]')
    package = load_rule_package(root)
    assert set(package.modules) == {"fidelity"}
    assert any("extra" in e and "fehérlistán kívüli" in e for e in package.errors)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("visible_word_limit = 100", "visible_word_limit = 400", "visible_word_limit"),
        ("thinking_budget = 1024", "thinking_budget = 4096", "thinking_budget"),
        ('scope = "segment"', 'scope = "whole_project"', "hatókör"),
        ('views = ["scenes"]', 'views = ["kitchen"]', "nézet"),
        ('bible = "required"', 'bible = "none"', "bible"),
        ('intents = ["observation", "variant"]', 'intents = ["variant"]', "szándék"),
        ('"bible.verses",', "", "bible.verses"),
        ('model_tier = "standard"', 'model_tier = "turbo"', "modellszint"),
    ],
)
def test_invalid_module_settings_are_rejected(tmp_path, old, new, message):
    root = _copy_rules(tmp_path)
    _edit(root / "modules" / "fidelity" / "module.toml", old, new)
    package = load_rule_package(root)
    assert package.module("fidelity") is None
    assert any(message in e for e in package.errors), package.errors


def test_broken_schema_makes_package_unusable(tmp_path):
    root = _copy_rules(tmp_path)
    _edit(root / "common" / "response_schema.json", '"hianyos_forras"', '"hianyzo_forras"')
    package = load_rule_package(root)
    assert not package.usable
    assert package.errors and package.errors[0].startswith("common:")


def test_missing_instruction_file_disables_module(tmp_path):
    root = _copy_rules(tmp_path)
    (root / "modules" / "fidelity" / "instruction.md").unlink()
    package = load_rule_package(root)
    assert package.module("fidelity") is None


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
