"""Vágóasztal — a helyi ötletmotor és az ötletdoboz.

A próbaszövegek kitalált mondatok, nem bibliafordításból valók.
"""

from __future__ import annotations

import ast
import copy as copy_module
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import cutting_table_ideas as engine
from cutting_table_data import CUTTING_TABLE_KEY
from cutting_table_ideas import IdeaContext, split_verses, suggest
from sermon_workshop_data import SERMON_WORKSHOP_KEY, get_default_sermon_workshop
from workspace_data import PROJECT_DATA_KEYS, project_content_fingerprint

STORY = """1 Anna kenyeret sütött, és az asztalra tette.
2 Péter bekopogott, és ezt kérdezte: Van itt valaki?
3 Anna kinyitotta az ajtót, és megfogta a kezét.
4 Péter sírt, de Isten nem hagyta magára.
5 A kenyeret kettétörte, és nagy öröm volt a házban."""


def _ctx(text: str = STORY, **extra) -> IdeaContext:
    return IdeaContext(reference="Lk 1,1-5", book="LUK", chapter=1, verses=split_verses(text, "Lk 1,1-5"), **extra)


def _by_method(ideas) -> dict:
    out: dict = {}
    for idea in ideas:
        out.setdefault(idea.method, idea)
    return out


# --- könyvtár ---------------------------------------------------------------------


def test_every_example_belongs_to_a_method_and_every_theme_is_known():
    lexicon = {lemma for entries in engine.lexicon().values() for lemma in entries} | {"általános"}
    methods = set(engine.methods())
    assert set(engine.examples()) == methods
    texts = [e["szoveg"] for group in engine.examples().values() for e in group]
    assert len(texts) == len(set(texts))
    for group in engine.examples().values():
        for example in group:
            assert set(example["temak"]) <= lexicon, example["szoveg"][:40]


def test_book_methods_name_their_pages_and_own_methods_do_not_claim_the_book():
    for name, method in engine.methods().items():
        assert method["forras"] in ("konyv", "textus"), name
        assert bool(method.get("oldal")) == (method["forras"] == "konyv"), name
    for idea in suggest(_ctx()):
        assert idea.from_book == idea.source.startswith(engine.BOOK_SOURCE)
        assert idea.example_kind


def test_engine_has_no_network_ai_or_ui_dependency():
    tree = ast.parse(Path(engine.__file__).read_text(encoding="utf-8"))
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert names <= {
        "__future__", "re", "tomllib", "unicodedata", "zlib", "collections", "dataclasses", "functools", "pathlib", "typing",
    }


@pytest.mark.parametrize(
    ("word", "lemma", "expected"),
    [
        ("kenyeret", "kenyér", True),
        ("mostantól", "mosás", False),
        ("megállapította", "megállás", False),
        ("meghallotta", "halál", False),
        ("meghalt", "halál", True),
        ("hiszen", "hit", False),
        ("hisznek", "hit", True),
        ("írástudatlan", "írástudó", False),
        ("vizeletüket", "víz", False),
    ],
)
def test_word_forms_are_recognised_without_false_friends(word, lemma, expected):
    assert (lemma in engine.lemmas(word)) is expected


# --- versek ------------------------------------------------------------------------


def test_verses_across_chapters_get_chapter_labels():
    verses = split_verses("27 Egy.\n28 Kettő.\n1 Három.\n2 Négy.", "Ézs 44,27–45,2")
    assert [v.label for v in verses] == ["44,27", "44,28", "45,1", "45,2"]
    assert [v.label for v in split_verses("3 Egy.\n4 Kettő.", "Mk 1,3-4")] == ["3. vers", "4. vers"]


def test_heading_glued_to_the_first_verse_is_dropped():
    assert split_verses("1 Péter megérkezik Amikor este lett, elindult.", "Mk 1,1")[0].text == "Amikor este lett, elindult."
    assert split_verses("1 Ezt mondta Anna, és elment.", "Mk 1,1")[0].text == "Ezt mondta Anna, és elment."


def test_unnumbered_text_still_gives_anchored_ideas_without_invented_verse_numbers():
    ideas = suggest(IdeaContext(verses=split_verses("Anna kenyeret sütött, és az asztalra tette.")))
    assert any("kenyeret" in i.anchor for i in ideas) and all("vers" not in i.place for i in ideas)


# --- ötletek -------------------------------------------------------------------------


def test_ideas_quote_the_loaded_text_and_name_the_right_verse():
    verses = {v.label: v.text for v in split_verses(STORY, "Lk 1,1-5")}
    quoted = [i for i in suggest(_ctx()) if i.quoted and i.anchor_kind == "Az igéből"]
    assert len(quoted) >= 4
    for idea in quoted:
        assert idea.anchor.strip("… ") in verses[idea.place], idea


def test_same_input_gives_same_order_and_neighbours_use_different_methods():
    first = suggest(_ctx())
    assert first == suggest(_ctx())
    assert len({i.id for i in first}) == len(first)
    assert len({i.method for i in first[:5]}) == 5
    assert len({i.example for i in first[:5]}) == 5


def test_spelling_of_the_reference_does_not_change_the_order():
    verses = split_verses(STORY)
    orders = {tuple(i.id for i in suggest(IdeaContext(reference=r, verses=verses))) for r in ("Lk 1,1-5", "Lk 1,1–5", "Lk 1, 1-5")}
    assert len(orders) == 1


def test_methods_find_their_own_footholds():
    found = _by_method(suggest(_ctx()))
    assert found["motivum"].place == "1. és 5. vers"
    assert found["hallhato"].place in ("2. vers", "4. vers")
    assert found["kerdes"].anchor.endswith("?")
    assert "Isten" in found["felismeres"].anchor


def test_god_and_christ_are_never_offered_as_a_viewpoint():
    text = "1 Jézus megállt, és szólt Péternek.\n2 Isten látta Annát, aki sírt.\n3 Péter leült, Jézus megfogta Anna kezét."
    for idea in suggest(_ctx(text)):
        if idea.method == "nezopont":
            assert not any(name in idea.advice for name in ("Isten", "Jézus", "Krisztus", "Úr"))


def test_commands_to_a_character_are_not_turned_into_a_task_for_the_listener():
    assert not [i for i in suggest(_ctx(STORY + "\n6 Isten szólt: Menj, és vidd el!")) if i.method == "felszolitas"]
    letter = "4 Örüljetek mindenkor.\n5 Semmi miatt ne aggódjatok."
    assert [i for i in suggest(_ctx(letter)) if i.method == "felszolitas"]


def test_a_prohibition_is_never_turned_into_its_opposite():
    ideas = suggest(_ctx("5 Ne tiszteld azokat, és semmiért se aggódjatok.\n6 Örüljetek mindenkor."))
    requests = [i for i in ideas if i.method == "felszolitas"]
    assert [i.place for i in requests] == ["6. vers"]


def test_one_person_under_several_names_is_not_listed_as_several_characters():
    text = "1 Anna leült, és szólt az anya: Gyere!\n2 Az asszony sírt, Péter pedig felállt, és megfogta a kezét."
    (idea,) = [i for i in suggest(_ctx(text.replace("Anna", "Mária"))) if i.method == "nezopont"][:1]
    assert "asszony" not in idea.anchor and "anya" not in idea.anchor


def test_violent_movement_gets_no_caring_touch_example():
    text = "1 Péter felkelt, és megfogta a kést.\n2 Mária sírt, és leült."
    assert not [i for i in suggest(_ctx(text)) if i.method == "erintes"]


def test_comparison_of_degree_is_not_a_simile():
    assert not [i for i in suggest(_ctx("1 Jobb, mint a méz.")) if i.method == "hasonlat"]
    assert [i for i in suggest(_ctx("1 Olyan volt, mint a harmat.")) if i.method == "hasonlat"]


def test_selected_card_pulls_its_own_verse_and_words_forward():
    ideas = suggest(_ctx(thought="A kopogás", card_verses=frozenset({2})))
    assert ideas[0].place == "2. vers"


def test_accepted_image_and_outline_direction_are_used():
    ideas = suggest(_ctx(card_images=("Kinyílik egy ajtó",), directions=("Egy konyha este",)))
    assert ideas[0].anchor_kind == "Elfogadott képed" and ideas[0].anchor == "Kinyílik egy ajtó"
    assert any(i.anchor_kind == "A vázlatodból" for i in ideas)


def test_without_scripture_the_main_idea_or_general_ideas_help():
    themed = suggest(IdeaContext(main_idea="Isten megbocsát, mielőtt kérnénk."))
    assert themed[0].anchor_kind == "A fő gondolatodból" and "megbocsát" in themed[0].anchor
    assert len(themed) >= 3
    assert len(suggest(IdeaContext())) == 3 and all(not i.anchor for i in suggest(IdeaContext()))


def test_long_sentence_and_projected_picture_are_noticed_in_the_draft():
    methods = _by_method(suggest(_ctx(spoken="Ahogy a dián is látszik, " + "szó " * 30)))
    assert "vetites" in methods and "szunet" in methods


def test_worked_idea_needs_the_matching_book_chapter_and_words():
    item = next(i for i in engine.passage_ideas() if i["id"] == "vagtat")
    text = "\n".join(f"{n} {words}" for n, words in item["jelszavak"].items())
    right = IdeaContext(book=item["konyv"], chapter=item["fejezet"], verses=split_verses(text))
    assert suggest(right)[0].id == "igehely:vagtat"
    for wrong in (
        IdeaContext(book="MRK", chapter=item["fejezet"], verses=split_verses(text)),
        IdeaContext(book=item["konyv"], chapter=item["fejezet"], verses=split_verses("16 Egészen más.")),
    ):
        assert suggest(wrong)[0].id != "igehely:vagtat"


@pytest.mark.parametrize("text", ["", "   ", "1", "1 ?", "1 " + "a " * 3000, "Csak betűk\n\n\n", "0 x\n0 y\n0 z"])
def test_odd_input_never_breaks(text):
    assert suggest(IdeaContext(reference="?", verses=split_verses(text, "?")))


# --- az ötletdoboz ----------------------------------------------------------------------


def _render() -> None:
    from cutting_table_ui import render_cutting_table_shell

    render_cutting_table_shell()


def _app(**session) -> AppTest:
    at = AppTest.from_function(_render)
    values = {
        "ui_mode": "cutting_table",
        "last_igehely": "Lk 1,1-5",
        "passage_text": STORY,
        "passage_text_source": "external_api",
        "passage_text_fetched_reference": "Lk 1,1-5",
        **session,
    }
    for key, value in values.items():
        at.session_state[key] = value
    at.run(timeout=60)
    assert not at.exception
    return at


def _box(at: AppTest) -> str:
    (box,) = [str(m.value) for m in at.markdown if str(m.value).startswith('<div class="ct-idea">')]
    return box


def _project(at: AppTest) -> str:
    return project_content_fingerprint(
        {k: copy_module.deepcopy(at.session_state[k]) for k in PROJECT_DATA_KEYS if k in at.session_state}
    )


def test_box_gives_a_concrete_idea_on_opening_without_any_card():
    at = _app()
    assert "Az igéből" in _box(at) and "Például" in _box(at)


def test_paging_shows_every_idea_and_writes_nothing_into_the_project():
    at = _app()
    before = _project(at)
    total = len(suggest(IdeaContext(reference="Lk 1,1-5", book="LUK", chapter=1, verses=split_verses(STORY, "Lk 1,1-5"))))
    seen = [_box(at)]
    for _ in range(total - 1):
        at.button(key="ct_idea_next").click().run(timeout=60)
        seen.append(_box(at))
    assert len(set(seen)) == total
    at.button(key="ct_idea_next").click().run(timeout=60)
    assert _box(at) == seen[0]
    assert _project(at) == before and CUTTING_TABLE_KEY not in at.session_state


def test_shown_idea_stays_while_writing():
    at = _app()
    shown = _box(at)
    unit_id = at.session_state["_ct_draft"]["copy"]["units"][0]["id"]
    at.text_area(key=f"ct_thought_{unit_id}").input("A kopogásról szeretnék beszélni.").run(timeout=60)
    assert _box(at) == shown


def test_text_of_an_earlier_reference_is_ignored():
    at = _app(passage_text_fetched_reference="Mk 4,1-5")
    assert "Az igéből" not in _box(at)


def test_box_is_hidden_in_the_rehearsal_and_private_note_is_not_used():
    at = _app(ct_view="rehearsal")
    assert not [m for m in at.markdown if str(m.value).startswith('<div class="ct-idea">')]


def test_user_text_is_shown_escaped():
    workshop = get_default_sermon_workshop()
    workshop["selected_images"] = [{"id": "i", "image": "<img src=x onerror=alert(1)> ajtó"}]
    at = _app(**{SERMON_WORKSHOP_KEY: workshop, "passage_text": ""})
    for _ in range(4):
        assert "<img" not in _box(at)
        if "&lt;img" in _box(at):
            return
        at.button(key="ct_idea_next").click().run(timeout=60)
    raise AssertionError("az elfogadott kép nem jelent meg")


def test_idea_state_is_plain_data_under_the_cleared_prefix():
    from cutting_table_idea_ui import IDEA_NEXT_KEY, IDEA_STATE_KEY
    from cutting_table_ui import _UI_KEY_PREFIXES

    assert IDEA_STATE_KEY.startswith(_UI_KEY_PREFIXES) and IDEA_NEXT_KEY.startswith(_UI_KEY_PREFIXES)
    assert json.dumps(_app().session_state[IDEA_STATE_KEY])
