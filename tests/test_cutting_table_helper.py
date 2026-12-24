"""Vágóasztal — beszélgetés az MI-vel: kérés, előnézet, idézetjelölés, felület.

Hálózat nélkül: minden válasz előre megírt. A próbaszövegek kitalált mondatok.
"""

from __future__ import annotations

import ast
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
from cutting_table_mentor_engine import (
    OUTCOME_INVALID,
    OUTCOME_LIMIT,
    OUTCOME_PROVIDER,
    OUTCOME_TRUNCATED,
    OUTCOME_WAIT,
    TECHNICAL_MESSAGES,
    MentorCallError,
)
import cutting_table_mentor_access as mentor_access
from cutting_table_mentor_quotes import doubtful_parts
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


def _ask(answer: str, message: str = "Mondj három kezdést.", request=None) -> helper.Turn:
    return helper.ask_helper(request or _request(), message, lambda _p, **_k: answer)


# --- a kérés ------------------------------------------------------------------------


def _material(prompt: str) -> list[str]:
    body = prompt.split("--- ADAT KEZDETE ---\n")[1].split("\n--- ADAT VÉGE")[0]
    return [line for line in body.split("\n") if line]


def test_preview_is_exactly_the_prompt():
    talk = (_ask("**1.** Az ajtó felől.\n\n> Valaki nyit."),)
    request = _request(insights=["Az ajtó belülről nyílik."], images=["Egy résnyire nyitott ajtó"], turns=talk)
    expected = []
    for title, rows in helper.sections(request):
        expected.append(title.upper())
        expected += "\n".join(f"- {label}: {text}" if label else f"- {text}" for label, text in rows).split("\n")
    prompt = helper.build_prompt(request, "És a másik oldalról?")
    assert _material(prompt) == [line for line in expected if line]
    assert prompt.endswith("A LELKÉSZ MOSTANI ÜZENETE\n\nÉs a másik oldalról?")
    html = helper_ui.sent_html(request)
    assert all(text in html.replace("&gt;", ">").replace("<br>", "\n") for _title, rows in helper.sections(request) for _l, text in rows)


def test_request_carries_the_other_thoughts_but_no_book_reference():
    request = _request()
    everything = helper.build_prompt(request, "Dolgozzuk ki.") + helper.build_system_bundle(request)
    assert request.findings and "A nyitott ajtó küldetés is." in everything
    assert "Mitchell" not in everything and "174–175" not in everything
    sent = [name for name, card in method_cards().items() if card["szabaly"] in everything or card["hatar"] in everything]
    assert sent == [request.chosen.card]  # csak a látható ötlet kártyája megy át


def test_only_related_exegesis_is_sent_and_never_more_than_the_limit():
    related = "A 3. versben az ajtó kinyitása megelőzi a kérést, ezért a kegyelem jele. " + "Bővebben erről. " * 20
    text = "## Cím\n\n" + "\n\n".join([related] * 12) + "\n\nA papirusz kora és a kéziratok családfája külön kérdés marad itt."
    sent = _request(exegesis=text).exegesis
    assert sent and sum(map(len, sent)) <= helper.MAX_EXEGESIS_CHARS
    assert not any("papirusz" in p or p.startswith("#") for p in sent)
    assert _request(exegesis="Teljesen más tárgyról szóló, hosszabb bekezdés következik ezen a helyen.").exegesis == ()
    assert _request(exegesis="⚠️ hiba történt az ajtó kegyelem 3. vers").exegesis == ()


def test_works_without_a_thought_and_stops_when_there_is_nothing():
    assert _request(thought="", spoken="", other_thoughts=[]).base.block is None
    empty = _request(thought="", spoken="", other_thoughts=[], bible=BibleInput(), ideas=(), shown=None)
    calls = []
    turn = helper.ask_helper(empty, "Ötletelj.", lambda *_a, **_k: calls.append(1))
    assert turn.error == helper.NOTHING_TO_SEND and not calls
    assert not helper.ask_helper(_request(), "   ", lambda *_a, **_k: calls.append(1)).blocks and not calls


def test_a_long_passage_says_which_verses_can_go():
    text = "\n".join(f"{n} Kitalált mondat a {n}. helyen." for n in range(1, 60))
    request = _request(bible=_bible(text, "Lk 1,1-59"), shown=None, ideas=())
    assert not request.base.verses and helper.LONG_PASSAGE in helper.build_prompt(request, "x")
    narrow = _request(bible=_bible(text, "Lk 1,1-59"), shown=None, ideas=(), passage="Lk 1,3-4")
    assert [v.number for v in narrow.base.verses] == [3, 4] and narrow.source == request.source
    # nem ment át, de be van töltve: helyes idézet, nincs mit megjelölni
    assert not _ask("Ott áll: „Kitalált mondat a 50. helyen” (Lk 1,50).", request=narrow).blocks[0].doubts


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
    prompt = helper.build_prompt(request, "Dolgozzuk ki.")
    assert "kegyelem" in shown.advice and request.chosen.id == shown.id
    assert "kegyelem" not in prompt and "Tanács" not in prompt and shown.anchor in prompt  # az ige részlete megmaradt


def test_the_talk_goes_on_when_the_idea_lost_its_support():
    _shown, request = _after_edit("jelzo", {"spoken": "Ez megható pillanat volt."}, {"spoken": "Anna ajtót nyit."})
    assert request.chosen is None and request.base.block is None
    prompt = helper.build_prompt(request, "Mondj mást.") + helper.build_system_bundle(request)
    assert "megható" not in prompt and "LÁTHATÓ ÖTLET MÓDSZERE" not in prompt


# --- a párbeszéd --------------------------------------------------------------------


def test_the_model_gets_the_earlier_messages_in_order():
    turns = (_ask("Első válasz.", "Első kérdés?"), helper.Turn("Elakadt.", _request().source, error="hiba"), _ask("Második válasz.", "Második?"))
    lines = _material(helper.build_prompt(_request(turns=turns), "Az elsőt vidd tovább."))
    talk = lines[lines.index("A BESZÉLGETÉS EDDIG") + 1 :]
    assert talk == ["- Lelkész: Első kérdés?", "- Ötletelő: Első válasz.", "- Lelkész: Második?", "- Ötletelő: Második válasz."]


def test_only_the_recent_whole_messages_go():
    turns = [_ask(f"{n}. válasz.", f"{n}. kérdés?") for n in range(1, 12)]
    sent = _request(turns=turns).history
    assert [t.question for t in sent] == [f"{n}. kérdés?" for n in range(12 - helper.MAX_HISTORY_TURNS, 12)]
    long = [_ask("szó " * 2500, f"{n}?") for n in range(4)]
    assert [t.question for t in _request(turns=long).history] == ["3?"]


def test_another_passage_starts_another_talk():
    turn = _ask("Az ajtó felől.")
    other = _bible(STORY.replace("Anna", "Márta"))
    assert _request(turns=(turn,)).history and not _request(turns=(turn,), bible=other).history


def test_the_model_knows_which_quotation_was_marked():
    turn = _ask("Ezt írja: „Péter bekopogott, és ezt mondta” (Lk 1,2).")
    assert "nem egyezik a betöltött igével: „Péter bekopogott, és ezt mondta”" in helper.build_prompt(_request(turns=(turn,)), "Javítsd.")


def test_one_message_is_one_call_even_on_failure():
    calls = []

    def fail(_prompt, **kwargs):
        calls.append(kwargs)
        raise MentorCallError(OUTCOME_LIMIT)

    turn = helper.ask_helper(_request(), "Mondj egyet.", fail)
    assert len(calls) == 1 and turn.error == helper.HELPER_MESSAGES[OUTCOME_LIMIT] and not turn.blocks
    assert calls[0]["allow_retries"] is False and calls[0]["use_cache"] is False
    assert set(helper.HELPER_MESSAGES) == set(TECHNICAL_MESSAGES)


def test_provider_errors_never_look_like_an_answer():
    marker = helper.call_kwargs(_request())["incomplete_response_message"]
    for raw, code in (
        (marker, OUTCOME_TRUNCATED),
        ("⏳ Várj.", OUTCOME_WAIT),
        ("⚠️ Hiba.", OUTCOME_PROVIDER),
        ("", OUTCOME_INVALID),
        (" > ", OUTCOME_INVALID),
    ):
        assert _ask(raw).error == helper.HELPER_MESSAGES[code], raw


def test_the_instruction_allows_dialogue_and_keeps_the_borders():
    text = helper.build_system_bundle(_request())
    for part in ("három valóban különböző", "Ha mást kér", "korábbi irányt", "új nézőpontot", "visszakérdez", "te mit tennél", "Elképzelt jelenet:", "betűre pontosan"):
        assert part in text
    assert len(text.split()) < 430


# --- a válasz olvasása --------------------------------------------------------------


def test_speakable_parts_are_separated_and_free_of_markup():
    answer = "**1. Az ajtó.** Innen indulj.\n> **Valaki** kopog.\n> *Nyílik* az ajtó.\n\n> Másik rész.\nMelyik legyen?"
    assert helper.split_answer(answer) == [
        ("**1. Az ajtó.** Innen indulj.", False),
        ("Valaki kopog.\nNyílik az ajtó.", True),
        ("Másik rész.", True),
        ("Melyik legyen?", False),
    ]


@pytest.mark.parametrize(
    ("text", "note"),
    (
        ("„Péter bekopogott, és ezt mondta” (Lk 1,2)", "quote_altered"),
        ("A Lk 1,2 szerint: „Péter bekopogott, és ezt mondta”", "quote_altered"),
        ("Lk 1,2: „Valami egészen más mondat”", "quote_altered"),
        ("A 2. versben ez áll: „Valami egészen más mondat”", "quote_altered"),
        ("„Anna kinyitotta az ajtót” (Lk 1,2)", "quote_wrong_verse"),
        ("(Lk 1,2) „Anna kinyitotta az ajtót”", "quote_wrong_verse"),
        ("„hagyta magára” (Lk 1,4)", "quote_negation_cut"),
        ("„Emlékezetből idézett mondat” (Jn 3,16)", "quote_unsent_verse"),
        ("Jn 3,16: „Emlékezetből idézett mondat”", "quote_unsent_verse"),
        ("Olvasd mellé a Jn 3,16-ot.", "reference_unsent"),
        ("Nézd meg a 9. verset is.", "reference_unsent"),
    ),
)
def test_doubtful_scripture_is_marked_and_the_rest_stays(text, note):
    turn = _ask(f"Első irány.\n\n> {text}\n\n> Ezt nyugodtan elmondhatod.")
    first, faulty, good = turn.blocks
    assert (first.text, faulty.text, good.text) == ("Első irány.", text, "Ezt nyugodtan elmondhatod.")
    assert not first.doubts and not good.doubts
    assert [n for _a, _b, n in faulty.doubts] == [helper.DOUBT_NOTES[note]]
    start, end, _note = faulty.doubts[0]
    assert text[start:end].startswith(("„", "Jn 3,16", "9. vers"))


@pytest.mark.parametrize(
    "text",
    (
        "„Péter bekopogott, és ezt kérdezte” (Lk 1,2)",
        "A 2. versben: „Van itt valaki?”",
        # az igehely az előtte álló idézeté, nem a következő sorban állóé
        "„Péter bekopogott, és ezt kérdezte” (Lk 1,2)\n„Anna kinyitotta az ajtót” (Lk 1,3)",
        "Elképzelem, hogy valaki ezt súgja: „Nézd már, ki áll ott!”",
        "A 4. vers után hangozzon el ez: „Vajon ki áll még kint?”",
        "Így kezdeném: „Még keressük a szavakat.”",
        "Olvasd egyben: Lk 1,1–4.",
        "A 2–3. vers fordul egyet.",
    ),
)
def test_free_speech_and_exact_quotes_are_not_marked(text):
    assert not _ask(text).blocks[0].doubts


def test_a_reference_the_pastor_brought_up_is_not_marked():
    assert not _ask("A Jn 3,16 felől is indulhatsz.", "Kapcsold össze a Jn 3,16-tal!").blocks[0].doubts
    assert not _ask("A Jn 3,16 felől is indulhatsz.", request=_request(thought="Jn 3,16")).blocks[0].doubts
    # idézni belőle akkor sem ellenőrizhető
    assert _ask("Jn 3,16: „Emlékezetből idézett mondat”", "Kapcsold össze a Jn 3,16-tal!").blocks[0].doubts


AMOS = "\n".join(f"{n} {line.split(' ', 1)[1]}" for n, line in enumerate(STORY.split("\n"), 21))


def _amos(**overrides) -> helper.HelperRequest:
    return _request(bible=_bible(AMOS, "Ám 5,21-24"), passage="Ám 5,21-24", **overrides)


@pytest.mark.parametrize(
    "reference",
    ("Ám 5,21–24", "Ám 5,21-24", "Ámós 5,21–24", "Ámós 5,21 – 24", "Ámós 5:21-24", "Ámos 5,21–24", "a 21–24. vers"),
)
def test_the_full_book_name_is_the_same_passage(reference):
    assert not doubtful_parts(f"Itt {reference} alapján Anna cselekszik.", _amos().loaded)


@pytest.mark.parametrize(
    "reference",
    (
        "Ámós 5,20–24",  # a tartomány eleje nem ment át
        "Ámós 5,21–25",  # a vége nem ment át
        "Ám 5,21-25",
        "Ámós 5,24–21",
        "Ámós 5,4",
        "Ámós 6,21",  # hibás fejezet
        "Jóel 5,21",  # idegen könyv
        "Hóseás 5,21–24",
        "Amerika 5,21",  # nem bibliai könyv
        "a 20–24. vers",
        "a 21–25. vers",
        "a 25. vers",
    ),
)
def test_a_reference_that_is_not_loaded_is_marked(reference):
    (doubt,) = doubtful_parts(f"Itt {reference} alapján Anna cselekszik.", _amos().loaded)
    assert doubt.code == "reference_unsent"


def test_the_mentor_keeps_its_own_ids():
    from cutting_table_mentor_context import MentorRequest, _with_bible

    text = "\n".join(f"{n} {line.split(' ', 1)[1]}" for n, line in enumerate(STORY.split("\n"), 23))
    fields = dict(module_id="", question_id="", view="", rules_version="", intent="", copy_id="", subject_id="")
    mentor = _with_bible(MentorRequest(**fields), _bible(text, "ApCsel 16,23-26"), ("ApCsel 16,23-26",))
    assert [(v.id, v.number) for v in mentor.verses] == [("v1", 23), ("v2", 24), ("v3", 25), ("v4", 26)]


def test_demo_answers_work_without_network(monkeypatch):
    monkeypatch.setattr(socket, "socket", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("hálózat")))
    numbered = "\n".join(f"{n} Kitalált mondat a {n}. helyen." for n in range(11, 25))
    for request in (_request(), _request(thought="", spoken=""), _request(bible=_bible(numbered, "Lk 15,11-24")), _request(shown=None)):
        for message in ("Dolgozzuk ki ezt.", "Mondj három merész kezdést.", "Mesélje el a szolga.", "Mi legyen?"):
            turn = helper.ask_helper(request, message, demo_generate_fn(request, message))
            assert turn.blocks and not any(b.doubts for b in turn.blocks), (message, turn)
        turn = helper.ask_helper(request, "Mutass egy pontatlan idézetet!", demo_generate_fn(request, "pontatlan"))
        assert [bool(b.doubts) for b in turn.blocks] == [False, True, False]


def test_every_method_reaches_the_model_with_its_own_card():
    base = _request().chosen
    for name, method in methods().items():
        idea = replace(base, id=f"{name}:x", method=name, title=method["cim"], card=method["kartya"])
        assert method_cards()[method["kartya"]]["hatar"] in helper.build_system_bundle(_request(shown=idea))


def test_outline_text_is_not_sent_when_its_idea_is_shown():
    idea = replace(_request().chosen, method="vazlat_irany", card="latvany", anchor="Titkos vázlatirány", anchor_kind="A vázlatodból")
    assert "Titkos vázlatirány" not in helper.build_prompt(_request(shown=idea), "x")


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


def _send(at: AppTest, text: str) -> None:
    at.chat_input[0].set_value(text).run(timeout=90)
    assert not at.exception


def _uses(at: AppTest) -> list:
    return [b for b in at.button if str(b.key).startswith("ct_helper_use_")]


def _answers(monkeypatch, *answers: str) -> list[str]:
    """Kötött válaszok sorban; a visszaadott lista a kiküldött promptokat gyűjti."""
    prompts, queue = [], list(answers)

    def generate(prompt, **_k):
        prompts.append(prompt)
        return queue.pop(0)

    monkeypatch.setattr(helper_ui, "demo_generate_fn", lambda _request, _message: generate)
    return prompts


def _spoken(at: AppTest) -> str:
    copy = normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])["copies"][0]
    return str(unit_segments(copy, copy["units"][0]["id"])[-1]["text"])


def test_hidden_when_the_mentor_is_off_and_in_live_mode_for_other_users():
    assert helper_ui.HELPER_LIVE_READY is False
    for at in (_app(None), _app("off"), _app("live", _render_live)):
        assert not at.chat_input and "ct-helper" not in _html(at)
        assert _button(at, "ct_idea_next") is not None


def test_live_mode_shows_the_field_only_to_the_owner(monkeypatch):
    monkeypatch.setattr(helper_ui, "is_owner_account", lambda: True)
    assert len(_app("live", _render_live).chat_input) == 1  # megjelenik, de magától nem hív
    assert not _app("off").chat_input  # az üzemeltetői kapcsoló a tulajdonosnál is dönt


@pytest.mark.parametrize(
    ("user", "expected"),
    (
        ({"is_logged_in": True, "sub": "g-1", "email": " OWNER@example.org "}, True),
        ({"is_logged_in": True, "sub": "g-2", "email": "masvalaki@example.org"}, False),
        ({"is_logged_in": True, "sub": "g-2"}, False),
        ({"is_logged_in": True, "sub": "", "email": "owner@example.org"}, False),
        ({"is_logged_in": False, "sub": "g-1", "email": "owner@example.org"}, False),
        ({}, False),
    ),
)
def test_owner_account_needs_a_verified_login_with_the_owner_address(monkeypatch, user, expected):
    import illustration_review_ui
    import streamlit

    monkeypatch.undo()  # a fájl közös belépés-helyettesítője nélkül
    monkeypatch.setattr(illustration_review_ui, "REVIEWER_EMAIL", "owner@example.org")
    monkeypatch.setattr(illustration_review_ui, "is_local_loopback_request", lambda: True)  # nem ad jogot
    monkeypatch.setattr(streamlit, "user", user)
    assert mentor_access.is_owner_account() is expected


def test_a_message_from_another_account_starts_no_live_call(monkeypatch):
    class Config:
        mode, model, model_known, timeout_s = "live", "gemini-3.6-flash", True, 30

    def generate(*_a, **_k):
        raise AssertionError("nem indulhat hívás")

    monkeypatch.setattr(helper_ui, "mentor_config", lambda: Config)
    monkeypatch.setattr(helper_ui, "is_owner_account", lambda: False)
    assert helper_ui._ask(_request(), "Mondj egyet.", generate) is None


def test_a_conversation_builds_on_what_was_said(monkeypatch):
    prompts = _answers(monkeypatch, "Első irány.", "Második irány.", "Harmadik irány.")
    at = _app()
    for question in ("Mondj egyet.", "Mást kérek.", "Az elsőt vidd tovább."):
        _send(at, question)
    assert "A BESZÉLGETÉS EDDIG" not in prompts[0]
    assert "Első irány." in prompts[2] and "Második irány." in prompts[2] and prompts[2].endswith("Az elsőt vidd tovább.")
    assert [e.label for e in at.expander if "beszélgetés" in e.label] == ["A beszélgetés eddig · 2"]
    page = _html(at)
    assert page.index("Harmadik irány.") > page.index("Első irány.")
    assert len(at.chat_input) == 1


def test_the_talk_stays_when_another_idea_is_shown(monkeypatch):
    prompts = _answers(monkeypatch, "Első irány.", "Második irány.")
    at = _app()
    _send(at, "Mondj egyet.")
    _button(at, "ct_idea_next").click().run(timeout=90)
    assert "Első irány." in _html(at) and len(prompts) == 1  # lapozásra nem indul hívás
    title = re.search(r'class="ct-idea-title">([^<]+)<', _html(at)).group(1)
    _send(at, "Ezt is dolgozzuk ki.")
    assert f"- Ötlet: {title}" in prompts[1] and "Első irány." in prompts[1]


def test_a_part_goes_to_the_end_of_the_text_only_on_request_and_can_be_undone(monkeypatch):
    _answers(monkeypatch, "Irány.\n\n> Valaki kopog.\n\n> Nyílik az ajtó.")
    at = _app()
    unit_id = at.session_state["_ct_draft"]["copy"]["units"][0]["id"]
    at.text_area(key=f"ct_say_{unit_id}").input("Az én mondatom.").run(timeout=90)
    _send(at, "Mondj egyet.")
    assert _spoken(at) == "Az én mondatom." and len(_uses(at)) == 2
    _uses(at)[1].click().run(timeout=90)
    assert not at.exception
    assert _spoken(at) == "Az én mondatom.\n\nNyílik az ajtó." == at.text_area(key=f"ct_say_{unit_id}").value
    assert len(_uses(at)) == 1 and "Már a szövegedben van" in _html(at)
    _button(at, "ct_undo").click().run(timeout=90)
    assert _spoken(at) == "Az én mondatom."


def test_first_ever_write_can_be_undone_too(monkeypatch):
    _answers(monkeypatch, "> Valaki kopog.")
    at = _app()
    _send(at, "Mondj egyet.")
    assert CUTTING_TABLE_KEY not in at.session_state  # a kérés semmit nem ír
    _uses(at)[0].click().run(timeout=90)
    assert _spoken(at) == "Valaki kopog." and "Már a szövegedben van" in _html(at)
    _button(at, "ct_undo").click().run(timeout=90)
    assert not at.exception
    copy = normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])["copies"][0]
    assert not any(str(s.get("text") or "").strip() for s in unit_segments(copy, copy["units"][0]["id"]))


def test_a_part_is_added_to_the_latest_stored_text_of_a_card_with_several_parts(monkeypatch):
    _answers(monkeypatch, "> Valaki kopog.")
    state, _cid, refs = build_state()
    at = _app(**state, last_igehely="2Sám 12,1-13", passage_text=placeholder_passage(), passage_text_fetched_reference="2Sám 12,1-13")
    before = normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])["copies"][0]
    texts = [s["text"] for s in unit_segments(before, refs["unit"])]
    assert len(texts) == 3
    _send(at, "Mondj egyet.")
    _uses(at)[0].click().run(timeout=90)
    after = normalize_cutting_table(at.session_state[CUTTING_TABLE_KEY])["copies"][0]
    assert [s["text"] for s in unit_segments(after, refs["unit"])] == [*texts[:2], f"{texts[2]}\n\nValaki kopog."]


def test_a_misquote_is_marked_and_cannot_be_inserted():
    at = _app()
    _send(at, "Mutass egy pontatlan idézetet!")
    page = _html(at)
    assert page.count('<mark class="ct-helper-doubt">') == 1 and "nem találtam meg a betöltött igeszakaszban" in page
    assert len(_uses(at)) == 1  # csak a hibátlan résznél van gomb


def test_a_part_that_returns_to_the_card_is_only_noted(monkeypatch):
    _answers(monkeypatch, "> Valaki áll a sötét folyosón, és kopog.")
    at = _app()
    unit_id = at.session_state["_ct_draft"]["copy"]["units"][0]["id"]
    at.text_area(key=f"ct_say_{unit_id}").input("Valaki áll a sötét folyosón.").run(timeout=90)
    _send(at, "Írd tovább.")
    assert helper_ui.TOLD_AGAIN in _html(at) and len(_uses(at)) == 1


def test_a_failed_message_stays_readable_and_leaves_the_talk_later(monkeypatch):
    prompts = _answers(monkeypatch, "⚠️ Hiba.", "Rendben.")
    at = _app()
    _send(at, "Hosszan megfogalmazott kérés.")
    assert "Hosszan megfogalmazott kérés." in _html(at) and helper.HELPER_MESSAGES[OUTCOME_PROVIDER] in _html(at)
    _send(at, "Újra.")
    assert "Hosszan megfogalmazott" not in _html(at) and "Hosszan megfogalmazott" not in prompts[1]


def test_answers_cannot_bring_markup_to_the_page():
    block = helper.Block('<img src=x onerror="1"> **Kiemelt** és *dőlt*\n- pont')
    html = helper_ui.block_html(block)
    assert "<img" not in html and "<b>Kiemelt</b>" in html and "<i>dőlt</i>" in html and "<br>• pont" in html


def test_private_notes_never_reach_the_model(monkeypatch):
    prompts = _answers(monkeypatch, "Első.", "Második.")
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
    _send(at, "Mondj egyet.")
    _send(at, "És még egyet.")
    page = _html(at)
    preview = page[page.index('<div class="ct-helper-sent">') :].split(helper_ui.NEVER_SENT[:12])[0]
    for sent in (*prompts, preview):
        assert MAIN_IDEA in sent
        assert not [name for name, probe in PROBES.items() if probe.split()[0] in sent]


def test_live_messages_share_the_daily_quota_with_the_mentor(monkeypatch):
    """Az élő út, hálózat nélkül: üzenetenként egy foglalás ugyanabból a keretből."""
    calls, reserved = [], []

    def generate(prompt, **kwargs):
        calls.append(prompt)
        kwargs["usage_sink"].update(status="ok")
        return "Rendben."

    class Config:
        mode, model, model_known, timeout_s = "live", "gemini-3.6-flash", True, 30

    monkeypatch.setattr(helper_ui, "is_owner_account", lambda: True)
    monkeypatch.setattr(helper_ui, "mentor_config", lambda: Config)
    monkeypatch.setattr(helper_ui, "record_usage", lambda *_a: None)
    monkeypatch.setattr(helper_ui, "reserve_for", lambda *_a: reserved.append(1) or (OUTCOME_LIMIT if len(reserved) > 1 else None))
    assert helper_ui._ask(_request(), "Mondj egyet.", generate).blocks[0].text == "Rendben."
    assert helper_ui._ask(_request(), "Még egyet.", generate).error == helper.HELPER_MESSAGES[OUTCOME_LIMIT]
    assert len(calls) == 1 and len(reserved) == 2
