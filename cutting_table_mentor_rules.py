"""Vágóasztal — homiletikai mentor: a szakmai szabálycsomag betöltése.

A szakmai tartalom (kérdések, mentorutasítások, döntési szabályok,
keretek, elfogadási próbák) a ``mentor_rules/`` mappában él, adatként.
Ez a modul csak betölti és ellenőrzi; MI-t nem hív, Streamlitet nem
használ, a munkamenetbe nem ír.

A kód és a szabálycsomag közti szerződés itt van rögzítve:

- ``FIELD_CATALOG``: a kódban rögzített fehérlista. Csak ezek a mezők
  kerülhetnek egy mentorkérésbe. A szabálycsomag ezt **szűkítheti**
  (kérdésenként ``fields``), bővíteni nem tudja: ismeretlen mezőnév esetén
  a modul nem töltődik be.
- ``SCOPES``: a kód által ismert hatókörök, nézetenként egy. Új hatókör új
  kódot igényel a kontextusépítőben; a közös működési logika (betöltés,
  prompt, ellenőrzés, elavulás) változatlan.
- A válaszséma a csomag ``common/response_schema.json`` fájlja. A betöltő
  ellenőrzi, hogy a kód által értett szerződést írja le.

Hibás modul nem töltődik be; a többi modul ettől még használható. Hibás
közös rész (manifest, séma, közös utasítás) esetén a csomag üres.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from prompt_safety import INPUT_LIMITS

DEFAULT_RULES_DIR = Path(__file__).resolve().parent / "mentor_rules"

# ---------------------------------------------------------------------------
# Kódszerződés
# ---------------------------------------------------------------------------

VIEWS: tuple[str, ...] = ("scenes", "arc", "grid", "rehearsal")

# A kódban rögzített fehérlista: mező → rövid leírás. Új mező felvétele
# tudatos kódmódosítás (és adatvédelmi teszt) nélkül nem lehetséges.
FIELD_CATALOG: dict[str, str] = {
    "segment.text": "az elmondásra szánt szöveg",
    "segment.marks": "a Fordulat és az Örömhír jelölése",
    "scene.role": "a jelenet dramaturgiai szerepe",
    "scene.tension": "a jelenethez adott feszültségérték",
    "motif.name": "a vizsgált motívum neve",
    "motif.marks": "a motívum előfordulásainak helye és jelölése",
    "unit.passage": "a vázlatpont igehelye",
    "sermon.main_idea": "az igehirdetés fő gondolata",
    "bible.verses": "a kiválasztott bibliai versek a fordítás megnevezésével",
}

# Soha nem küldhető mezők — dokumentáció és adatvédelmi tesztek számára.
# Ezek a nevek a FIELD_CATALOG-ba nem vehetők fel.
NEVER_SENT_FIELDS: frozenset[str] = frozenset(
    {
        "segment.private_note",
        "segment.source_note",
        "segment.origin",
        "scene.note",
        "scene.perspective",
        "scene.sensory_detail",
        "scene.title",
        "unit.working_title",
        "unit.key_sentence",
        "occurrence.appearance",
        "occurrence.meaning",
        "rehearsal.own_impression",
        "rehearsal.listener_feedback",
        "copy.other_working_copies",
        "workshop.background",
    }
)

# Hatókör → a hozzá kötelező mezők.
SCOPES: dict[str, frozenset[str]] = {
    "unit": frozenset({"segment.text"}),
    "sermon": frozenset({"segment.text"}),
    "motif": frozenset({"segment.text", "motif.name", "motif.marks"}),
    "rehearsal": frozenset({"segment.text"}),
}

INTENTS: tuple[str, ...] = ("observation", "variant")
INTENT_OBSERVATION = "observation"
INTENT_VARIANT = "variant"

# A válaszséma kódban értett szerződése.
RESPONSE_FIELDS: tuple[str, ...] = (
    "allapot",
    "cel",
    "forrasok",
    "megfigyeles",
    "kerdes",
    "proba",
    "valtozat",
)
VISIBLE_TEXT_FIELDS: tuple[str, ...] = ("megfigyeles", "kerdes", "proba", "valtozat")
NULLABLE_TEXT_FIELDS: tuple[str, ...] = ("kerdes", "proba", "valtozat")
STATUS_MISSING_SOURCE = "hianyos_forras"
STATUS_NEEDS_CHECK = "ellenorizendo"
STATUS_VALUES: tuple[str, ...] = ("megtartando", "merlegelendo", STATUS_NEEDS_CHECK, STATUS_MISSING_SOURCE)
STATUS_LABELS: dict[str, str] = {
    "megtartando": "Érdemes megtartani",
    "merlegelendo": "Mérlegelendő",
    "ellenorizendo": "Ellenőrizendő",
    STATUS_MISSING_SOURCE: "Hiányzó forrás",
}

MODEL_TIERS: tuple[str, ...] = ("standard", "light")

# Kódban szabott határok: a szabálycsomag ezeken belül állíthat.
_INT_BOUNDS: dict[str, tuple[int, int]] = {
    "visible_word_limit": (20, 150),
    "max_variant_sentences": (1, 3),
    "min_sources_for_bible_claim": (1, 5),
    "max_context_chars": (500, INPUT_LIMITS["prompt_context_total"]),
    "max_output_tokens": (256, 8192),
    "thinking_budget": (0, 8192),
}
_TEMPERATURE_BOUNDS = (0.0, 1.0)
_MAX_TEXT_FILE_CHARS = 20_000
_ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


class MentorRulesError(ValueError):
    """Hibás szabálycsomag vagy modul."""


# ---------------------------------------------------------------------------
# Adatszerkezetek
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MentorQuestion:
    id: str
    label: str
    help: str
    views: tuple[str, ...]
    scope: str
    intents: tuple[str, ...]
    fields: frozenset[str]
    guidance: str  # a nézet szakmai szempontja (questions/<id>.md)

    def allows(self, field_name: str) -> bool:
        return field_name in self.fields


@dataclass(frozen=True)
class MentorCase:
    id: str
    input: str
    expected: str
    kind: str
    technical_check: str = ""


@dataclass(frozen=True)
class MentorModule:
    id: str
    version: str
    title: str
    source_document: str
    model_tier: str
    visible_word_limit: int
    max_variant_sentences: int
    min_sources_for_bible_claim: int
    max_context_chars: int
    max_output_tokens: int
    thinking_budget: int
    temperature: float
    instruction: str
    rules: str
    questions: tuple[MentorQuestion, ...]
    cases: tuple[MentorCase, ...] = ()

    def question(self, question_id: str) -> MentorQuestion | None:
        return next((q for q in self.questions if q.id == question_id), None)


@dataclass(frozen=True)
class RulePackage:
    package_version: str
    schema_version: str
    system_text: str
    response_contract: str
    response_schema: Mapping[str, Any]
    modules: Mapping[str, MentorModule]
    errors: tuple[str, ...] = field(default_factory=tuple)

    def module(self, module_id: str) -> MentorModule | None:
        return self.modules.get(module_id)

    def rules_version(self, module: MentorModule) -> str:
        """A szabályverzió, amely a válasz elavulásának része."""
        return f"{self.package_version}/{module.id}@{module.version}"

    def for_view(self, view: str) -> tuple[MentorModule, MentorQuestion] | None:
        """Az adott nézethez tartozó szempont — nézetenként egy."""
        return next(((m, q) for m in self.modules.values() for q in m.questions if view in q.views), None)

    @property
    def usable(self) -> bool:
        return bool(self.modules)


# ---------------------------------------------------------------------------
# Betöltés
# ---------------------------------------------------------------------------


def _read_text(path: Path) -> str:
    if not path.is_file():
        raise MentorRulesError(f"Hiányzó fájl: {path.name}")
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise MentorRulesError(f"Üres fájl: {path.name}")
    if len(text) > _MAX_TEXT_FILE_CHARS:
        raise MentorRulesError(f"Túl hosszú fájl: {path.name}")
    return text


def _read_toml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise MentorRulesError(f"Hiányzó fájl: {path.name}")
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise MentorRulesError(f"Hibás TOML ({path.name}): {exc}") from exc


def _req_str(data: Mapping[str, Any], key: str, where: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise MentorRulesError(f"{where}: hiányzó vagy üres szövegmező: {key}")
    return value.strip()


def _req_int(data: Mapping[str, Any], key: str, where: str) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise MentorRulesError(f"{where}: egész szám kell: {key}")
    low, high = _INT_BOUNDS[key]
    if not low <= value <= high:
        raise MentorRulesError(f"{where}: {key} a megengedett tartományon kívül ({low}–{high})")
    return value


def _req_str_list(data: Mapping[str, Any], key: str, where: str) -> tuple[str, ...]:
    value = data.get(key)
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and v.strip() for v in value):
        raise MentorRulesError(f"{where}: nem üres szöveglista kell: {key}")
    items = tuple(v.strip() for v in value)
    if len(set(items)) != len(items):
        raise MentorRulesError(f"{where}: ismétlődő elem: {key}")
    return items


def _check_id(value: str, where: str) -> str:
    if not value or not set(value) <= _ID_CHARS:
        raise MentorRulesError(f"{where}: az azonosító csak kisbetű, számjegy és _ lehet: {value!r}")
    return value


def validate_response_schema(schema: Any) -> Mapping[str, Any]:
    """A csomag sémája a kód által értett hétmezős szerződést írja-e le."""
    if not isinstance(schema, Mapping) or schema.get("type") != "object":
        raise MentorRulesError("A válaszséma gyökere objektum kell legyen.")
    if schema.get("additionalProperties") is not False:
        raise MentorRulesError("A válaszséma nem engedhet további mezőket.")
    required = schema.get("required")
    props = schema.get("properties")
    if not isinstance(required, list) or set(required) != set(RESPONSE_FIELDS) or len(required) != len(RESPONSE_FIELDS):
        raise MentorRulesError("A válaszséma kötelező mezői eltérnek a kód szerződésétől.")
    if not isinstance(props, Mapping) or set(props) != set(RESPONSE_FIELDS):
        raise MentorRulesError("A válaszséma mezői eltérnek a kód szerződésétől.")
    status = props["allapot"]
    if not isinstance(status, Mapping) or tuple(status.get("enum") or ()) != STATUS_VALUES:
        raise MentorRulesError("Az állapotértékek eltérnek a kód szerződésétől.")
    if not isinstance(props["forrasok"], Mapping) or props["forrasok"].get("type") != "array":
        raise MentorRulesError("A forrasok mező lista kell legyen.")
    for name in NULLABLE_TEXT_FIELDS:
        types = props[name].get("type") if isinstance(props[name], Mapping) else None
        if not isinstance(types, list) or set(types) != {"string", "null"}:
            raise MentorRulesError(f"A(z) {name} mező szöveg vagy null kell legyen.")
    for name in ("cel", "megfigyeles"):
        if not isinstance(props[name], Mapping) or props[name].get("type") != "string":
            raise MentorRulesError(f"A(z) {name} mező szöveg kell legyen.")
    return schema


def _load_question(raw: Any, where: str, questions_dir: Path) -> MentorQuestion:
    if not isinstance(raw, Mapping):
        raise MentorRulesError(f"{where}: a kérdés táblázat kell legyen.")
    qid = _check_id(_req_str(raw, "id", where), where)
    where = f"{where}/{qid}"
    views = _req_str_list(raw, "views", where)
    unknown_views = set(views) - set(VIEWS)
    if unknown_views:
        raise MentorRulesError(f"{where}: ismeretlen nézet: {sorted(unknown_views)}")
    scope = _req_str(raw, "scope", where)
    if scope not in SCOPES:
        raise MentorRulesError(f"{where}: ismeretlen hatókör: {scope!r}")
    intents = _req_str_list(raw, "intents", where)
    if INTENT_OBSERVATION not in intents or set(intents) - set(INTENTS):
        raise MentorRulesError(f"{where}: hibás szándéklista: {intents}")
    fields = frozenset(_req_str_list(raw, "fields", where))
    unknown_fields = fields - set(FIELD_CATALOG)
    if unknown_fields:
        raise MentorRulesError(f"{where}: a fehérlistán kívüli mező: {sorted(unknown_fields)}")
    missing = SCOPES[scope] - fields
    if missing:
        raise MentorRulesError(f"{where}: a hatókörhöz kötelező mező hiányzik: {sorted(missing)}")
    if "bible.verses" not in fields:
        raise MentorRulesError(f"{where}: a bibliai hűség minden nézetben érvényes, a bible.verses nem hagyható el.")
    return MentorQuestion(
        id=qid,
        label=_req_str(raw, "label", where),
        help=_req_str(raw, "help", where),
        views=views,
        scope=scope,
        intents=intents,
        fields=fields,
        guidance=_read_text(questions_dir / f"{qid}.md"),
    )


def _load_cases(path: Path, where: str) -> tuple[MentorCase, ...]:
    if not path.is_file():
        return ()
    data = _read_toml(path)
    raw_cases = data.get("cases", [])
    if not isinstance(raw_cases, list):
        raise MentorRulesError(f"{where}: a cases lista kell legyen.")
    cases: list[MentorCase] = []
    for raw in raw_cases:
        if not isinstance(raw, Mapping):
            raise MentorRulesError(f"{where}: hibás próbaeset.")
        kind = _req_str(raw, "kind", where)
        if kind not in ("technical", "pastoral"):
            raise MentorRulesError(f"{where}: ismeretlen próbatípus: {kind!r}")
        cases.append(
            MentorCase(
                id=_req_str(raw, "id", where),
                input=_req_str(raw, "input", where),
                expected=_req_str(raw, "expected", where),
                kind=kind,
                technical_check=str(raw.get("technical_check") or "").strip(),
            )
        )
    ids = [c.id for c in cases]
    if len(set(ids)) != len(ids):
        raise MentorRulesError(f"{where}: ismétlődő próbaazonosító.")
    return tuple(cases)


def load_module(module_dir: Path) -> MentorModule:
    where = module_dir.name
    data = _read_toml(module_dir / "module.toml")
    module_id = _check_id(_req_str(data, "id", where), where)
    if module_id != module_dir.name:
        raise MentorRulesError(f"{where}: a modulazonosító és a mappanév eltér ({module_id!r}).")
    model_tier = _req_str(data, "model_tier", where)
    if model_tier not in MODEL_TIERS:
        raise MentorRulesError(f"{where}: ismeretlen modellszint: {model_tier!r}")
    temperature = data.get("temperature")
    if not isinstance(temperature, int | float) or isinstance(temperature, bool):
        raise MentorRulesError(f"{where}: a temperature szám kell legyen.")
    if not _TEMPERATURE_BOUNDS[0] <= float(temperature) <= _TEMPERATURE_BOUNDS[1]:
        raise MentorRulesError(f"{where}: a temperature 0 és 1 között lehet.")
    max_output = _req_int(data, "max_output_tokens", where)
    thinking = _req_int(data, "thinking_budget", where)
    if thinking >= max_output:
        raise MentorRulesError(f"{where}: a thinking_budget kisebb kell legyen a max_output_tokens értéknél.")
    raw_questions = data.get("questions")
    if not isinstance(raw_questions, list) or not raw_questions:
        raise MentorRulesError(f"{where}: legalább egy kérdés kell.")
    questions = tuple(_load_question(q, f"{where}/questions", module_dir / "questions") for q in raw_questions)
    qids = [q.id for q in questions]
    if len(set(qids)) != len(qids):
        raise MentorRulesError(f"{where}: ismétlődő kérdésazonosító.")
    return MentorModule(
        id=module_id,
        version=_req_str(data, "version", where),
        title=_req_str(data, "title", where),
        source_document=_req_str(data, "source_document", where),
        model_tier=model_tier,
        visible_word_limit=_req_int(data, "visible_word_limit", where),
        max_variant_sentences=_req_int(data, "max_variant_sentences", where),
        min_sources_for_bible_claim=_req_int(data, "min_sources_for_bible_claim", where),
        max_context_chars=_req_int(data, "max_context_chars", where),
        max_output_tokens=max_output,
        thinking_budget=thinking,
        temperature=float(temperature),
        instruction=_read_text(module_dir / "instruction.md"),
        rules=_read_text(module_dir / "rules.md"),
        questions=questions,
        cases=_load_cases(module_dir / "cases.toml", where),
    )


def load_rule_package(root: Path | str | None = None) -> RulePackage:
    """A szabálycsomag betöltése. Hibás közös rész → üres csomag hibákkal;
    hibás modul → kimarad, a többi betöltődik."""
    base = Path(root) if root is not None else DEFAULT_RULES_DIR
    try:
        manifest = _read_toml(base / "manifest.toml")
        package_version = _req_str(manifest, "package_version", "manifest")
        schema_version = _req_str(manifest, "schema_version", "manifest")
        module_ids = _req_str_list(manifest, "modules", "manifest")
        system_text = _read_text(base / "common" / "system.md")
        response_contract = _read_text(base / "common" / "response_contract.md")
        schema_path = base / "common" / "response_schema.json"
        if not schema_path.is_file():
            raise MentorRulesError("Hiányzó fájl: response_schema.json")
        try:
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise MentorRulesError(f"Hibás JSON (response_schema.json): {exc}") from exc
        validate_response_schema(schema)
    except MentorRulesError as exc:
        return RulePackage("", "", "", "", {}, {}, (f"common: {exc}",))

    modules: dict[str, MentorModule] = {}
    errors: list[str] = []
    for module_id in module_ids:
        try:
            module = load_module(base / "modules" / module_id)
        except MentorRulesError as exc:
            errors.append(f"{module_id}: {exc}")
            continue
        modules[module.id] = module
    return RulePackage(
        package_version=package_version,
        schema_version=schema_version,
        system_text=system_text,
        response_contract=response_contract,
        response_schema=schema,
        modules=modules,
        errors=tuple(errors),
    )


@lru_cache(maxsize=1)
def default_rule_package() -> RulePackage:
    """A repóban lévő csomag, folyamatonként egyszer betöltve."""
    return load_rule_package(DEFAULT_RULES_DIR)


__all__ = [
    "DEFAULT_RULES_DIR",
    "FIELD_CATALOG",
    "INTENTS",
    "INTENT_OBSERVATION",
    "INTENT_VARIANT",
    "MODEL_TIERS",
    "MentorCase",
    "MentorModule",
    "MentorQuestion",
    "MentorRulesError",
    "NEVER_SENT_FIELDS",
    "NULLABLE_TEXT_FIELDS",
    "RESPONSE_FIELDS",
    "RulePackage",
    "SCOPES",
    "STATUS_LABELS",
    "STATUS_MISSING_SOURCE",
    "STATUS_NEEDS_CHECK",
    "STATUS_VALUES",
    "VIEWS",
    "VISIBLE_TEXT_FIELDS",
    "default_rule_package",
    "load_module",
    "load_rule_package",
    "validate_response_schema",
]
