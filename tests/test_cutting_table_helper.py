"""Vágóasztal — az ötletdoboz MI-segéde: kérés, előnézet, ellenőrzés, felület.

Hálózat nélkül: minden válasz előre megírt. A próbaszövegek kitalált mondatok.
"""

from __future__ import annotations

import ast
import json
import re
import socket
from dataclasses import replace
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import cutting_table_helper as helper
import cutting_table_helper_ui as helper_ui
from cutting_table_data import CUTTING_TABLE_KEY, normalize_cutting_table, unit_segments
from cutting_table_helper_demo import demo_generate_fn
from cutting_table_ideas import IdeaContext, current_version, method_cards, methods, split_verses, suggest
from cutting_table_mentor_context import BibleInput
from cutting_table_mentor_engine import TECHNICAL_MESSAGES, MentorCallError
from sermon_workshop_data import SERMON_WORKSHOP_KEY, get_default_sermon_workshop
from tests.cutting_table_mentor_fixtures import MAIN_IDEA, PROBES, build_state, placeholder_passage

STORY = """1 Anna kenyeret sütött, és az asztalra tette.
2 Péter bekopogott, és ezt kérdezte: Van itt valaki?
3 Anna kinyitotta az ajtót, és megfogta a kezét.
4 Péter sírt, de Isten nem hagyta magára."""
THOUGHT = "Isten kegyelme előbb nyit ajtót, mint hogy kérnénk."


def _bible(text: str = STORY, reference: str = "Lk 1,1-4") -> BibleInput:
    return BibleInput(reference, "RÚF 2014", text, "external_api", reference)


def _request(**overrides) -> helper.HelperRequest:
    verses = split_verses(STORY, "Lk 1,1-4")
    ideas = suggest(IdeaContext(reference="Lk 1,1-4", book="LUK", chapter=1, verses=verses, thought=THOUGHT))
    values = {
        "copy_id": "c",
        "unit_id": "u",
        "bible": _bible(),
        "main_idea": "Isten megelőz minket.",
        "thought": THOUGHT,
        "spoken": "Még keressük a szavakat.",
        "other_thoughts": [(2, "A nyitott ajtó küldetés is.")],
        "ideas": ideas,
        "shown": ideas[0],
        **overrides,
    }
    return helper.build_helper_request(**values)


def _response(**overrides) -> dict:
    return {
        "osszefugges": "Péter még csak kérdez, Anna pedig már az ajtónál áll. A gondolatod ebben a sorrendben látszik.",
        "forrasok": ["v2", "v3"],
        "hagyd_igy": False,
        "valtozatok": [{"jelleg": "ige_szavaival", "szoveg": "Péter kopog. Anna nem faggatja. Kinyitja az ajtót."}],
        "kartya": "r3",
        "kartya_kapcsolat": "Ott ugyanez az ajtó már kifelé nyílik.",
        "kep_hatara": None,
        **overrides,
    }


def _ask(request=None, **overrides) -> helper.HelperOutcome:
    raw = json.dumps(_response(**overrides), ensure_ascii=False)
    return helper.ask_helper(request or _request(), lambda _p, **_k: raw)


# --- a kérés ------------------------------------------------------------------------


def test_preview_is_exactly_the_prompt():
    request = _request(insights=["Az ajtó belülről nyílik."], images=["Egy résnyire nyitott ajtó"])
    prompt = helper.build_prompt(request)
    body = prompt.split("--- ADAT KEZDETE ---\n")[1].split("\n--- ADAT VÉGE")[0]
    expected = []
    for title, rows in helper.sections(request):
        expected.append(title.upper())
        expected += [f"{i} = {label}: {text}" if i else f"- {label}: {text}" if label else f"- {text}" for i, label, text in rows]
    assert [line for line in body.split("\n") if line] == expected
    html = helper_ui.sent_html(request)
    for _title, rows in helper.sections(request):
        assert all(text in html for _i, _l, text in rows)


def test_request_carries_the_relations_and_other_thoughts_but_no_book_reference():
    request = _request()
    assert request.findings and not any(request.chosen.title in f and request.chosen.anchor in f for f in request.findings)
    assert request.other_ids == {"r3"}
    everything = helper.build_prompt(request) + helper.build_system_bundle(request)
    assert "Mitchell" not in everything and "174–175" not in everything
    sent = [name for name, card in method_cards().items() if card["szabaly"] in everything or card["hatar"] in everything]
    assert sent == [request.chosen.card]  # csak a választott módszer megy át


def test_only_related_exegesis_is_sent_and_never_more_than_the_limit():
    related = "A 3. versben az ajtó kinyitása megelőzi a kérést, ezért a kegyelem jele. " + "Bővebben erről. " * 20
    text = "## Cím\n\n" + "\n\n".join([related] * 12) + "\n\nA papirusz kora és a kéziratok családfája külön kérdés marad itt."
    sent = _request(exegesis=text).exegesis
    assert sent and sum(map(len, sent)) <= helper.MAX_EXEGESIS_CHARS
    assert not any("papirusz" in p or p.startswith("#") for p in sent)
    assert _request(exegesis="Teljesen más tárgyról szóló, hosszabb bekezdés következik ezen a helyen.").exegesis == ()
    assert _request(exegesis="⚠️ hiba történt az ajtó kegyelem 3. vers").exegesis == ()


def test_works_without_a_thought_and_stops_when_there_is_nothing():
    assert _request(thought="", spoken="", other_thoughts=[]).ok
    empty = _request(thought="", spoken="", other_thoughts=[], bible=BibleInput(), ideas=(), shown=None)
    calls = []
    outcome = helper.ask_helper(empty, lambda *_a, **_k: calls.append(1))
    assert outcome.message == helper.NOTHING_TO_SEND and not calls and outcome.calls == 0


# --- a válasz -----------------------------------------------------------------------


def test_good_answer_gets_its_source_from_the_program():
    outcome = _ask()
    assert outcome.ok, outcome.problems
    answer = outcome.answer
    assert answer.places == ("Lk 1,2", "Lk 1,3")
    idea = _request().chosen
    assert (answer.method_title, answer.source) == (idea.title, idea.source)
    assert (answer.card_place, answer.variants[0].label) == ("2. kártya", "Saját szavakkal az igéből")


def test_leaving_the_sentence_alone_is_a_valid_answer():
    outcome = _ask(hagyd_igy=True, valtozatok=[])
    assert outcome.ok and outcome.answer.keep and outcome.answer.variants == ()


def test_language_help_and_leaving_it_need_no_source():
    plain = [_variant("Előbb nyílik az ajtó, és csak utána kérünk.", "kep_nelkul")]
    assert _ask(osszefugges="A mondatod így rövidebb, és egyszeri hallásra is követhető.", forrasok=[], valtozatok=plain).ok
    assert _ask(forrasok=[], hagyd_igy=True, valtozatok=[]).ok
    # saját mondat nélkül az ige megszólalása is elég lehet
    assert _ask(_request(thought="", spoken="", other_thoughts=[]), hagyd_igy=True, valtozatok=[], kartya=None, kartya_kapcsolat=None).ok


def test_without_scripture_the_sentence_itself_is_worked_on():
    request = _request(bible=BibleInput())
    assert request.ok and request.kinds[-1] == "kep_nelkul" and not {"ige_szavaival", "ige_kepe"} & set(request.kinds)
    assert "a módszert a lelkész saját mondatára alkalmazd" in helper.build_system_bundle(request)
    answer = _ask(request, osszefugges="Rövidebben könnyebb követni.", forrasok=[], valtozatok=[_variant("Előbb nyílik az ajtó.", "kep_nelkul")])
    assert answer.ok, answer.problems


def test_quotes_are_called_checked_only_when_there_was_one():
    assert not _ask().answer.quotes_checked
    assert _ask(osszefugges="Péter ezt kérdezi: „Van itt valaki?” Anna az ajtónál áll.").answer.quotes_checked


def test_a_modern_scene_needs_a_method_that_asks_for_it():
    base = _request().chosen
    own_sentence = replace(base, method="jelzo", card="mozdulat", anchor_kind="A szövegedből")
    assert "elkepzelt" not in _request(shown=own_sentence).kinds
    for name in ("parhuzam", "sajat_kep", "sajat_hasonlat"):
        assert "elkepzelt" in _request(shown=replace(base, method=name, card=methods()[name]["kartya"])).kinds


def test_the_instruction_names_every_field_and_kind():
    text = helper._instruction()
    assert all(f"- {name} — " in text or f"{name} és" in text or f"és {name} — " in text for name in helper._FIELDS)
    assert all(f"{kind} = " in text for kind in helper.VARIANT_KINDS)
    listed = [name for name in re.findall(r"^- (\w+)(?: — | és )", text, re.M) if name in helper._FIELDS]
    assert listed[0] == helper._FIELDS[0] == "hagyd_igy"  # az utasítás és a válaszforma sorrendje egyezik


def test_the_instruction_speaks_of_the_fields_the_request_really_has():
    """Az átírásra és a kipróbálásra vonatkozó szabály a kérés feliratait idézi."""
    text = helper._instruction()
    ideas = suggest(IdeaContext(reference="Lk 1,1-4", book="LUK", chapter=1, verses=split_verses(STORY, "Lk 1,1-4"), spoken=EMOTIVE))
    request = _request(spoken=EMOTIVE, ideas=ideas, shown=next(i for i in ideas if i.method == "jelzo"))
    titles = [title for title, _rows in helper.sections(request)]
    labels = [label for _title, rows in helper.sections(request) for _id, label, _text in rows]
    assert "Az átírandó mondat" in titles and "átírandó mondatot" in text
    assert "Amit szeretnék elmondani" in labels and "„Amit szeretnék elmondani”" in text


def _after_edit(method: str, before: dict, after: dict):
    """A ``before`` szövegre épülő ötlet kérése, miután a kártya ``after`` lett."""
    verses = split_verses(STORY, "Lk 1,1-4")

    def ctx(values):
        return IdeaContext(reference="Lk 1,1-4", book="LUK", chapter=1, verses=verses, **values)

    shown = next(i for i in suggest(ctx(before)) if i.method == method)
    ideas = suggest(ctx(after))
    now = current_version(shown, ideas, ctx(after))
    values = {"thought": "", "spoken": "", **after}
    return shown, _request(ideas=ideas, shown=now, other_thoughts=[], main_idea="", **values)


def test_a_deleted_sentence_is_not_sent_with_the_old_idea():
    old = "Isten kegyelme megfogja a kezünket."
    shown, request = _after_edit("fogalom", {"thought": old}, {"thought": "Valaki kinyitja nekünk az ajtót."})
    prompt = helper.build_prompt(request)
    assert "kegyelem" in shown.advice and request.ok and request.chosen.id == shown.id
    assert "kegyelem" not in prompt and "Tanács" not in prompt and shown.anchor in prompt  # az ige részlete megmaradt
    assert "kegyelem" not in helper_ui.sent_html(request)


def test_a_usable_method_moves_on_to_the_present_sentence():
    shown, request = _after_edit("jelzo", {"spoken": "Ez megható pillanat volt."}, {"spoken": "Ez gyönyörű történet lett."})
    assert "megható" in shown.advice and "megható" not in helper.build_prompt(request)
    assert "gyönyörű" in request.chosen.advice and request.chosen.id == shown.id


def test_an_idea_without_any_support_left_stops_the_request():
    _shown, request = _after_edit("jelzo", {"spoken": "Ez megható pillanat volt."}, {"spoken": "Anna ajtót nyit."})
    assert not request.ok and request.base.block.message == helper.IDEA_LOST


def _variant(text: str, kind: str = "ige_szavaival") -> dict:
    return {"jelleg": kind, "szoveg": text}


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"osszefugges": "Az ige ezt mondja: „Anna bezárta az ajtót, és megfogta a kezét” (Lk 1,3)."}, "quote_altered"),
        ({"osszefugges": "Ugyanez áll a Jn 10,9 versben is."}, "reference_unsent"),
        ({"forrasok": ["v9"]}, "source_unknown"),
        ({"forrasok": []}, "sources_required"),
        ({"forrasok": [], "valtozatok": [_variant("Kinyílik az ajtó.", "kep_nelkul")], "kep_hatara": "Az ige itt többet mond."}, "sources_required"),
        ({"modszer": "reszlet"}, "fields"),
        ({"valtozatok": [_variant("Képzeld el, hogy ma nyílik egy ajtó.", "elkepzelt")]}, "kind_not_for_method"),
        ({"valtozatok": []}, "variant_count"),
        ({"hagyd_igy": True}, "variant_count"),
        ({"valtozatok": [_variant("Egy. Kettő. Három. Négy.")]}, "variant_sentences"),
        ({"valtozatok": [_variant("Emlékszem, nagyanyám is így nyitott ajtót.")]}, "invented_memory"),
        ({"valtozatok": [_variant("Anna kinyitja az ajtót."), _variant("Anna az ajtót kinyitja.", "nezopont")]}, "same_variants"),
        ({"valtozatok": [_variant("Kinyitja.", "vers")]}, "bad_variant"),
        ({"kartya": "r1"}, "card_link"),
        ({"kartya": None}, "card_link"),
        ({"osszefugges": "Mitchell szerint a mozdulat fontosabb."}, "names_method:osszefugges"),
        ({"osszefugges": "szó " * 120}, "too_long:osszefugges"),
        ({"plusz": 1}, "fields"),
    ],
)
def test_faulty_answers_are_not_shown(change, problem):
    outcome = _ask(**change)
    assert not outcome.ok and problem in outcome.problems and outcome.answer is None
    assert "változatlan" in outcome.message and outcome.calls == 1


def test_one_press_is_one_call_even_on_failure():
    calls = []

    def fail(_prompt, **kwargs):
        calls.append(kwargs)
        raise MentorCallError("daily_limit")

    outcome = helper.ask_helper(_request(), fail)
    assert len(calls) == 1 and outcome.message == helper.HELPER_MESSAGES["daily_limit"]
    assert calls[0]["allow_retries"] is False and calls[0]["use_cache"] is False
    assert set(helper.HELPER_MESSAGES) == set(TECHNICAL_MESSAGES)


def test_demo_answers_pass_the_real_validation_without_network(monkeypatch):
    monkeypatch.setattr(socket, "socket", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("hálózat")))
    numbered = "\n".join(f"{n} Kitalált mondat a {n}. helyen." for n in range(11, 25))
    for request in (
        _request(),
        _request(thought="", spoken="", other_thoughts=[]),
        _request(bible=_bible(numbered, "Lk 15,11-24")),
        _request(bible=_bible(numbered.replace("11 ", "38 ").replace("12 ", "39 ").replace("13 ", "40 "), "Mk 4,14-40")),
        _request(bible=_bible(numbered, "1Thessz 5,11-24")),
        _request(bible=_bible(numbered, "1Thessz 5,11-24"), thought="", spoken="", other_thoughts=[]),
    ):
        outcome = helper.ask_helper(request, demo_generate_fn(request))
        assert outcome.ok, outcome.problems


# --- átfogalmazás: a mondat cseréje -------------------------------------------------

EMOTIVE = "Ez megható pillanat volt."


def test_a_sentence_is_replaced_only_where_it_stands_unchanged_and_once():
    swap = helper.replace_sentence
    text = f"Anna ajtót nyit.  {EMOTIVE}\n\nPéter belép."
    assert swap(text, EMOTIVE, " Anna sír. ") == "Anna ajtót nyit.  Anna sír.\n\nPéter belép."
    assert swap(EMOTIVE, EMOTIVE, "Anna sír.") == "Anna sír."
    for edited in (
        "Anna ajtót nyit.",  # törölve
        "Ez nagyon megható pillanat volt.",  # átírva
        f"{EMOTIVE} {EMOTIVE}",  # kétszer áll benne: nem tudható, melyik
        f"{EMOTIVE}\n{EMOTIVE}",
        f"Azt mondta, hogy {EMOTIVE}",  # egy hosszabb mondat része lett
    ):
        assert swap(edited, EMOTIVE, "Anna sír.") is None, edited
    # az írásjel nélküli mondatot közben továbbírták
    assert swap("Ez megható pillanat volt annak, aki látta", "Ez megható pillanat volt", "Anna sír.") is None
    assert swap("Anna ajtót nyit.", "", "Anna sír.") is None


def test_the_program_decides_between_rewriting_and_continuing():
    long = "Amikor " + "nagyon " * 30 + "várunk."
    verses = split_verses(STORY, "Lk 1,1-4")
    for method, spoken, target in (
        ("jelzo", f"Anna ajtót nyit. {EMOTIVE} Péter belép.", EMOTIVE),
        ("szunet", f"Anna ajtót nyit.\n{long}", long),
        ("vetites", "Anna áll. Nézzétek a kivetített képet!", "Nézzétek a kivetített képet!"),
    ):
        ideas = suggest(IdeaContext(reference="Lk 1,1-4", book="LUK", chapter=1, verses=verses, spoken=spoken))
        shown = next(i for i in ideas if i.method == method)
        request = _request(thought="", spoken=spoken, ideas=ideas, shown=shown)
        assert request.rewrites and request.target == target
        assert ("Az átírandó mondat", [("", "", target)]) in helper.sections(request)  # az előnézetben is látszik
    plain = _request()
    assert not plain.rewrites and plain.target == "" and "ÁTÍRANDÓ" not in helper.build_prompt(plain)


# --- források és döntési sorrend ----------------------------------------------------


@pytest.mark.parametrize("first", [23, 1, 7])
def test_the_source_id_is_the_verse_number(first):
    text = "\n".join(f"{n} {line.split(' ', 1)[1]}" for n, line in enumerate(STORY.split("\n"), first))
    reference = f"ApCsel 16,{first}-{first + 3}"
    request = _request(bible=_bible(text, reference))
    assert [(v.id, v.number) for v in request.base.verses] == [(f"v{n}", n) for n in range(first, first + 4)]
    good = {"osszefugges": "Péter még csak kérdez, Anna pedig már nyit."}
    assert _ask(request, forrasok=[f"v{first + 2}"], **good).answer.places == (f"ApCsel 16,{first + 2}",)
    assert "source_unknown" in _ask(request, forrasok=[f"v{first + 4}"], **good).problems  # nincs találgatás


def test_the_mentor_keeps_its_own_ids():
    from cutting_table_mentor_context import MentorRequest, _with_bible

    text = "\n".join(f"{n} {line.split(' ', 1)[1]}" for n, line in enumerate(STORY.split("\n"), 23))
    fields = dict(module_id="", question_id="", view="", rules_version="", intent="", copy_id="", subject_id="")
    mentor = _with_bible(MentorRequest(**fields), _bible(text, "ApCsel 16,23-26"), ("ApCsel 16,23-26",))
    assert [(v.id, v.number) for v in mentor.verses] == [("v1", 23), ("v2", 24), ("v3", 25), ("v4", 26)]


def test_a_verse_named_in_the_answer_is_listed_as_a_source():
    named = _ask(forrasok=["v2"], kep_hatara="A 4. versben Péter még sír, a félelme nem múlt el.")
    assert named.ok and named.answer.places == ("Lk 1,2", "Lk 1,4")
    for text, places in (
        ("Az 1. és a 3. versben Anna cselekszik.", ("Lk 1,1", "Lk 1,3")),
        ("A 2–4. versben Péter kérdez, Anna nyit.", ("Lk 1,2", "Lk 1,3", "Lk 1,4")),
        ("A v1–v3 egyetlen jelenet.", ("Lk 1,1", "Lk 1,2", "Lk 1,3")),
        ("Anna harmadszorra nyit, 4 lépés után.", ("Lk 1,3",)),
    ):
        outcome = _ask(osszefugges=text, forrasok=["v3"])
        assert outcome.ok and outcome.answer.places == places, (text, outcome.problems)


def test_keeping_the_sentence_is_decided_first():
    schema = helper.response_schema(_request())
    assert schema["propertyOrdering"][0] == schema["required"][0] == next(iter(schema["properties"])) == "hagyd_igy"


def test_helper_logic_has_no_streamlit():
    tree = ast.parse(Path(helper.__file__).read_text(encoding="utf-8"))
    names = {(n.module or "") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(n.startswith("streamlit") for n in names)


# --- a felület ------------------------------------------------------------------------


def _render() -> None:
    from cutting_table_ui import render_cutting_table_shell

    render_cutting_table_shell()


def _render_live() -> None:
    from cutting_table_ui import render_cutting_table_shell

    def generate(*_a, **_k):
        raise AssertionError("nem indulhat hívás")

    render_cutting_table_shell(mentor_generate_fn=generate)


@pytest.fixture(autouse=True)
def _access(monkeypatch):
    import cutting_table_mentor_access

    monkeypatch.setattr(cutting_table_mentor_access, "is_local_developer", lambda: True)
    monkeypatch.setattr(cutting_table_mentor_access, "is_signed_in", lambda: True)
    monkeypatch.delenv("TEXTUS_MENTOR_MODE", raising=False)


def _app(mode: str | None = "demo", render=_render, **overrides) -> AppTest:
    at = AppTest.from_function(render)
    if mode is not None:
        at.secrets["mentor"] = {"mode": mode}
    session = {
        "ui_mode": "cutting_table",
        "last_igehely": "Lk 1,1-4",
        "bible_translation": "RÚF 2014",
        "passage_text": STORY,
        "passage_text_source": "external_api",
        "passage_text_fetched_reference": "Lk 1,1-4",
        **overrides,
    }
    for key, value in session.items():
        at.session_state[key] = value
    at.run(timeout=90)
    assert not at.exception
    return at


def _button(at: AppTest, key: str):
    return next((b for b in at.button if b.key == key), None)


def _html(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown)


def test_hidden_when_the_mentor_is_off_and_in_live_mode_until_the_trial():
    assert helper_ui.HELPER_LIVE_READY is False
    for at in (_app(None), _app("off"), _app("live", _render_live)):
        assert _button(at, "ct_helper_ask") is None and "ct-helper" not in _html(at)
        assert _button(at, "ct_idea_next") is not None


def _spoken(at: AppTest) -> str:
    copy = normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])["copies"][0]
    return str(unit_segments(copy, copy["units"][0]["id"])[-1]["text"])


def test_variant_goes_to_the_end_of_the_text_only_on_request_and_can_be_undone():
    at = _app()
    unit_id = at.session_state["_ct_draft"]["copy"]["units"][0]["id"]
    at.text_area(key=f"ct_say_{unit_id}").input("Az én mondatom.").run(timeout=90)
    _button(at, "ct_helper_ask").click().run(timeout=90)
    assert "Összefüggés" in _html(at) and _spoken(at) == "Az én mondatom."
    _button(at, "ct_helper_use_1").click().run(timeout=90)
    assert not at.exception
    text = _spoken(at)
    assert text.startswith("Az én mondatom.\n\n") and len(text) > 20
    assert at.text_area(key=f"ct_say_{unit_id}").value == text
    assert _button(at, "ct_helper_use_1") is None and "Már a szövegedben van" in _html(at)
    assert "azóta változott" not in _html(at)
    _button(at, "ct_undo").click().run(timeout=90)
    assert _spoken(at) == "Az én mondatom."


def test_first_ever_write_can_be_undone_too():
    at = _app()
    _button(at, "ct_helper_ask").click().run(timeout=90)
    assert CUTTING_TABLE_KEY not in at.session_state  # a kérés semmit nem ír
    _button(at, "ct_helper_use_1").click().run(timeout=90)
    assert _spoken(at)
    _button(at, "ct_undo").click().run(timeout=90)
    assert not at.exception
    copy = normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])["copies"][0]
    assert not any(str(s.get("text") or "").strip() for s in unit_segments(copy, copy["units"][0]["id"]))


def test_variant_is_added_to_the_latest_stored_text_of_a_card_with_several_parts():
    state, _cid, refs = build_state()
    at = _app(**state, last_igehely="2Sám 12,1-13", passage_text=placeholder_passage(), passage_text_fetched_reference="2Sám 12,1-13")
    before = normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])["copies"][0]
    texts = [s["text"] for s in unit_segments(before, refs["unit"])]
    assert len(texts) == 3
    _button(at, "ct_helper_ask").click().run(timeout=90)
    _button(at, "ct_helper_use_1").click().run(timeout=90)
    after = normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])["copies"][0]
    now = [s["text"] for s in unit_segments(after, refs["unit"])]
    assert now[:2] == texts[:2] and now[2].startswith(texts[2] + "\n\n")


def _chosen_idea(at: AppTest) -> str:
    return re.search(r'class="ct-idea-title">([^<]+)<', _html(at)).group(1)


def test_answer_belongs_to_the_shown_idea_and_its_method():
    at = _app()
    for _ in range(4):
        assert "Összefüggés" not in _html(at)  # másik ötlet válasza nem marad itt
        _button(at, "ct_helper_ask").click().run(timeout=90)
        assert f"Módszer: {_chosen_idea(at)}. " in _html(at)
        _button(at, "ct_idea_next").click().run(timeout=90)
    _button(at, "ct_idea_back").click().run(timeout=90)
    assert f"Módszer: {_chosen_idea(at)}. " in _html(at)  # visszalépve új kérés nélkül újra látszik


def test_every_method_gets_its_own_card_kinds_and_demo_answer():
    base = _request().chosen
    for name, method in methods().items():
        idea = replace(base, id=f"{name}:x", method=name, title=method["cim"], card=method["kartya"])
        request = _request(shown=idea)
        bundle = helper.build_system_bundle(request)
        assert method_cards()[method["kartya"]]["szabaly"] in bundle
        kinds = helper.response_schema(request)["properties"]["valtozatok"]["items"]["properties"]["jelleg"]["enum"]
        assert kinds == list(request.kinds) and ("elkepzelt" in kinds) == method.get("mai", False)
        outcome = helper.ask_helper(request, demo_generate_fn(request))
        assert outcome.ok and outcome.answer.method_title == method["cim"], (name, outcome.problems)


def test_a_method_built_on_short_sentences_may_use_more_of_them():
    many = [_variant("Lép. Kopog. Vár. Nyílik. Belép.")]
    chain = replace(_request().chosen, method="lanc")
    assert _ask(_request(shown=chain), valtozatok=many).ok
    assert "variant_sentences" in _ask(valtozatok=many).problems


def test_outline_text_is_not_sent_when_its_idea_is_chosen():
    idea = replace(_request().chosen, method="vazlat_irany", card="latvany", anchor="Titkos vázlatirány", anchor_kind="A vázlatodból")
    request = _request(shown=idea)
    assert "Titkos vázlatirány" not in helper.build_prompt(request) + helper_ui.sent_html(request)


def test_answer_is_marked_after_an_edit():
    at = _app()
    _button(at, "ct_helper_ask").click().run(timeout=90)
    assert "Összefüggés" in _html(at) and "azóta változott" not in _html(at)
    unit_id = at.session_state["_ct_draft"]["copy"]["units"][0]["id"]
    at.text_area(key=f"ct_thought_{unit_id}").input("Egészen más gondolat.").run(timeout=90)
    assert "azóta változott" in _html(at)


def test_private_notes_never_reach_the_request():
    state, _cid, _refs = build_state(with_probes=True)
    workshop = get_default_sermon_workshop()
    workshop["sermon_main_idea"] = MAIN_IDEA
    at = _app(
        **{
            **state,
            SERMON_WORKSHOP_KEY: workshop,
            "last_igehely": "2Sám 12,1-13",
            "passage_text": placeholder_passage(),
            "passage_text_fetched_reference": "2Sám 12,1-13",
        }
    )
    page = _html(at)
    sent = page[page.index('<div class="ct-helper-sent">') :].split('<div class="ct-helper-note">')[0]
    assert MAIN_IDEA in sent
    assert not [name for name, probe in PROBES.items() if probe.split()[0] in sent]


def test_earlier_answer_stays_readable_when_the_idea_lost_its_support():
    at = _app()
    unit_id = at.session_state["_ct_draft"]["copy"]["units"][0]["id"]
    at.text_area(key=f"ct_say_{unit_id}").input("Ez megható pillanat volt.").run(timeout=90)
    for _ in range(20):
        if _chosen_idea(at) == methods()["jelzo"]["cim"]:
            break
        _button(at, "ct_idea_next").click().run(timeout=90)
    _button(at, "ct_helper_ask").click().run(timeout=90)
    at.text_area(key=f"ct_say_{unit_id}").input("Anna ajtót nyit.").run(timeout=90)
    page = _html(at)
    assert _button(at, "ct_helper_ask") is None and helper.IDEA_LOST in page
    assert "Összefüggés" in page and "azóta változott" in page and _button(at, "ct_idea_next") is not None


def _with_answer_for(spoken: str, method: str = "jelzo") -> tuple[AppTest, str]:
    at = _app()
    unit_id = at.session_state["_ct_draft"]["copy"]["units"][0]["id"]
    at.text_area(key=f"ct_say_{unit_id}").input(spoken).run(timeout=90)
    for _ in range(20):
        if _chosen_idea(at) == methods()[method]["cim"]:
            break
        _button(at, "ct_idea_next").click().run(timeout=90)
    _button(at, "ct_helper_ask").click().run(timeout=90)
    return at, unit_id


def test_rewriting_replaces_the_sentence_only_on_request_and_can_be_undone():
    before = f"Anna ajtót nyit. {EMOTIVE} Péter belép."
    at, unit_id = _with_answer_for(before)
    assert _spoken(at) == before  # a kérés semmit nem ír
    assert _button(at, "ct_helper_use_1").label == "Erre cserélem"
    assert f"<b>Az eredeti mondatod:</b> {EMOTIVE}" in _html(at)
    _button(at, "ct_helper_use_1").click().run(timeout=90)
    assert not at.exception
    text = _spoken(at)
    assert text.startswith("Anna ajtót nyit. ") and text.endswith(" Péter belép.") and EMOTIVE not in text
    assert at.text_area(key=f"ct_say_{unit_id}").value == text
    page = _html(at)
    assert "Már a szövegedben van" in page
    assert not [m for m in ("azóta változott", helper_ui.ONLY_COPY, helper.IDEA_LOST) if m in page]
    _button(at, "ct_undo").click().run(timeout=90)
    assert _spoken(at) == before and _button(at, "ct_helper_use_1") is not None


@pytest.mark.parametrize("edited", ["Ez igazán megható pillanat volt.", f"{EMOTIVE} {EMOTIVE}", "Megható, ahogy nyit."])
def test_an_edited_sentence_is_never_overwritten(edited):
    at, unit_id = _with_answer_for(EMOTIVE)
    at.text_area(key=f"ct_say_{unit_id}").input(edited).run(timeout=90)
    assert _button(at, "ct_helper_use_1") is None and helper_ui.ONLY_COPY in _html(at)
    assert _spoken(at) == edited


def test_the_swap_checks_the_stored_text_again_at_the_press(monkeypatch):
    """A gomb kirajzolása után átírt szöveg érintetlen marad, és ez látszik is."""
    state, _cid, refs = build_state()
    copy = normalize_cutting_table(state[CUTTING_TABLE_KEY])["copies"][0]
    first = unit_segments(copy, refs["unit"])[0]["text"]
    target = first[slice(*helper.sentences_in(first)[0])]
    latest = json.loads(json.dumps(state[CUTTING_TABLE_KEY]))
    for segment in latest["copies"][0]["segments"]:
        segment["text"] = segment["text"].replace(target, f"Azóta átírva: {target}")
    session = {CUTTING_TABLE_KEY: latest}
    monkeypatch.setattr(helper_ui.st, "session_state", session)
    monkeypatch.setattr(helper_ui, "run_operation", lambda *_a, **_k: pytest.fail("nem írhat"))
    assert helper_ui.replacement(copy, refs["unit"], target, "Új mondat.") is not None  # a régi másolaton menne
    helper_ui.replace_with_variant(copy, refs["unit"], target, "Új mondat.")
    assert session[helper_ui.NOTICE_KEY] == helper_ui.NOT_REPLACED


def test_a_sentence_standing_in_two_parts_is_not_replaced():
    state, _cid, refs = build_state()
    copy = json.loads(json.dumps(normalize_cutting_table(state[CUTTING_TABLE_KEY])["copies"][0]))
    ids = [s["id"] for s in unit_segments(copy, refs["unit"])]
    for segment in copy["segments"]:
        if segment["id"] in ids:
            segment["text"] = f"Anna áll. {EMOTIVE}" if segment["id"] != ids[-1] else "Péter ül."
    assert helper_ui.replacement(copy, refs["unit"], EMOTIVE, "Új.") is None
    assert helper_ui.replacement(copy, refs["unit"], "Péter ül.", "Új.") == (ids[-1], "Új.")
