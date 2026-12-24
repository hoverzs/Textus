"""Vágóasztal — a helyi ötletmotor és az ötletdoboz.

A próbaszövegek kitalált mondatok, nem bibliafordításból valók.
"""

from __future__ import annotations

import ast
import copy as copy_module
import json
from dataclasses import replace
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import cutting_table_ideas as engine
import cutting_table_relations as relations
from cutting_table_data import CUTTING_TABLE_KEY
from cutting_table_ideas import IdeaContext, split_verses, suggest
from sermon_workshop_data import SERMON_WORKSHOP_KEY, get_default_sermon_workshop
from workspace_data import PROJECT_DATA_KEYS, project_content_fingerprint

STORY = """1 Anna kenyeret sütött, és az asztalra tette.
2 Péter bekopogott, és ezt kérdezte: Van itt valaki?
3 Anna kinyitotta az ajtót, és megfogta a kezét.
4 Péter sírt, de Isten nem hagyta magára.
5 A kenyeret kettétörte, és nagy öröm volt a házban."""


ECHO = """1 Elmegyek apámhoz, és ezt mondom neki: nem vagyok már érdemes a házadra, fogadj fel napszámosnak.
2 Anna felkelt, kilépett, elindult, átölelte a testvérét.
3 Azt mondta: Apám, nem vagyok már érdemes a házadra."""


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
    assert set(engine.examples()) <= methods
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
        assert bool(idea.example) == bool(idea.example_kind)


def test_every_method_rests_on_a_shared_card_with_a_rule_and_a_limit():
    cards = engine.method_cards()
    assert {m["kartya"] for m in engine.methods().values()} <= set(cards)
    for name, card in cards.items():
        assert card["szabaly"].strip() and card["hatar"].strip(), name
        assert bool(card.get("oldal")) == (card["forras"] == "konyv"), name


def test_every_placeholder_in_the_advice_is_filled():
    texts = (STORY, ECHO, "1 Miért jöttél? Ki küldött?\n2 Hol lakik az a férfi, akit keresel?")
    for text in texts:
        for idea in suggest(_ctx(text, thought="Isten szeretete olyan, mint a tűz, de nem éget.")):
            assert "{" not in idea.advice and "„”" not in idea.advice, idea


def test_engine_has_no_network_ai_or_ui_dependency():
    tree = ast.parse(Path(engine.__file__).read_text(encoding="utf-8"))
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert names <= {
        "__future__", "cutting_table_draft", "cutting_table_relations", "re", "tomllib", "unicodedata", "zlib", "collections", "dataclasses", "functools", "pathlib", "typing",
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
    shown = [i.example for i in first if i.example]
    assert len(shown) == len(set(shown))


def test_spelling_of_the_reference_does_not_change_the_order():
    verses = split_verses(STORY)
    orders = {tuple(i.id for i in suggest(IdeaContext(reference=r, verses=verses))) for r in ("Lk 1,1-5", "Lk 1,1–5", "Lk 1, 1-5")}
    assert len(orders) == 1


def test_methods_find_their_own_footholds():
    found = _by_method(suggest(_ctx()))
    assert found["targy_utja"].place == "1. és 5. vers"
    assert "az 1. versben" in found["targy_utja"].advice.casefold() and "motivum" not in found
    assert found["hallhato"].place in ("2. vers", "4. vers")
    assert found["kerdes"].anchor.endswith("?")
    assert "Isten" in found["felismeres"].anchor


# --- kapcsolatok a versek között ------------------------------------------------------


def test_missing_ending_of_a_repeated_sentence_is_found_without_explaining_it():
    found = _by_method(suggest(_ctx(ECHO)))["elmarado"]
    assert found.place == "1. és 3. vers" and "fogadj fel napszámosnak" in found.advice
    assert "A 3. versben" in found.advice or "a 3. versben" in found.advice


def test_movements_are_listed_in_order_and_counted():
    found = _by_method(suggest(_ctx(ECHO)))["lanc"]
    assert found.anchor == "Anna felkelt · kilépett · elindult · átölelte a testvérét" and found.advice.startswith("Négy mozzanat")
    assert not found.quoted  # nem összefüggő idézet


def test_movement_chain_keeps_the_negation_and_the_direction():
    (chain,) = relations.chains(["Péter nem ment tovább, mert félt, hanem elébe futott, nyakába borult, és nem engedte el."])
    assert chain.first == "Péter nem ment tovább, hanem elébe futott, nyakába borult, nem engedte el" and chain.word == "4"


@pytest.mark.parametrize(
    ("finder", "verses", "expected"),
    [
        (relations.chains, ["Szólt, felelt, kérdezett, válaszolt neki."], []),
        (relations.chains, ["A bűnökért, igazakért, nektek, ellenetek."], []),
        (relations.chains, ["Magával vitte Pált, Barnabást, Márkot, Jánost."], []),
        (relations.question_series, ["Miért? Hogyan?"], []),
        (relations.absences, ["Senki sem mehet oda."], []),
        (relations.echoes, ["Ezután pedig ezt mondta nekik.", "Ezután pedig ezt mondta nekik."], []),
    ],
)
def test_loose_matches_are_not_reported_as_relations(finder, verses, expected):
    assert finder(verses) == expected


def test_refrain_question_series_and_word_then_effect():
    refrain = relations.echoes(["Miért csüggedt a szívem most?", "Eső esett.", "Miért csüggedt a szívem most?"])
    assert [(r.kind, r.verses, r.first) for r in refrain] == [("refren", (0, 2), "Miért csüggedt a szívem most?")]
    (series,) = relations.question_series(["Ki ez? Honnan jött?", "Miért hallgat?"])
    assert series.word == "3" and series.verses == (0, 1)
    (effect,) = relations.word_then_effect(["Anna ezt mondta: Nyisd ki! És kinyílt a kapu."])
    assert (effect.first, effect.second) == ("Nyisd ki", "És kinyílt a kapu")


def test_turning_to_prayer_is_only_offered_in_prayer_books():
    text = "1 Az Úr nagy, Isten hűséges hozzám.\n2 Te velem vagy az úton."
    psalm = IdeaContext(reference="Zsolt 1", book="PSA", chapter=1, verses=split_verses(text))
    assert "odafordulas" in _by_method(suggest(psalm))
    assert "odafordulas" not in _by_method(suggest(_ctx(text)))


def test_a_connection_comes_before_single_word_ideas():
    relational = {"elmarado", "lanc", "refren", "valtozo", "ellentetpar", "targy_utja", "kerdessor", "szo_es_hatas", "hiany"}
    assert suggest(_ctx())[0].method in relational and suggest(_ctx(ECHO))[0].method in relational


def test_abstract_thought_is_tied_to_a_visible_place_in_the_passage():
    first = suggest(_ctx("1 Anna futott, és megcsókolta.\n2 Péter leült.", thought="A kegyelem megelőz."))[0]
    assert first.method == "fogalom" and first.place == "1. vers" and "megcsókolta" in first.advice


def test_own_simile_and_turn_in_the_thought_are_noticed():
    methods = _by_method(suggest(_ctx(thought="A hit olyan, mint egy kötél. Nem a félelem visz, hanem a bizalom.")))
    assert "sajat_hasonlat" in methods and "gondolat_ellentet" in methods


def test_example_is_left_out_unless_its_themes_match():
    ideas = suggest(_ctx())
    assert any(not i.example for i in ideas)
    for idea in ideas:
        if idea.example and not idea.id.startswith("igehely:"):
            (entry,) = [e for e in engine.examples()[idea.method] if e["szoveg"] == idea.example]
            assert entry["temak"] == [] or set(entry["temak"]) & set(engine.lemmas(STORY))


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
    assert "Az igéből" in _box(at) and "ct-idea-advice" in _box(at)


def test_example_block_appears_only_when_there_is_an_example():
    from cutting_table_idea_ui import idea_html

    ideas = suggest(_ctx(spoken="Ahogy a dián is látszik, itt áll."))
    with_example = next(i for i in ideas if i.example)
    without = next(i for i in ideas if not i.example)
    assert "<details" in idea_html(with_example) and "A mintapélda a Textus sajátja" in idea_html(with_example)
    assert "<details" not in idea_html(without) and "mintapélda" not in idea_html(without)


def test_previous_goes_back_and_next_returns_to_where_it_was():
    at = _app()
    assert at.button(key="ct_idea_back").disabled
    seen = [_box(at)]
    for _ in range(3):
        at.button(key="ct_idea_next").click().run(timeout=60)
        seen.append(_box(at))
    for expected in (seen[2], seen[1]):
        at.button(key="ct_idea_back").click().run(timeout=60)
        assert _box(at) == expected
    for expected in (seen[2], seen[3]):
        at.button(key="ct_idea_next").click().run(timeout=60)
        assert _box(at) == expected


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


def test_the_box_reads_what_was_written_into_the_spoken_field():
    at = _app()
    unit_id = at.session_state["_ct_draft"]["copy"]["units"][0]["id"]
    at.text_area(key=f"ct_say_{unit_id}").input("Ahogy a dián is látszik, itt áll az ajtó.").run(timeout=60)
    seen = [_box(at)]
    for _ in range(14):
        at.button(key="ct_idea_next").click().run(timeout=60)
        seen.append(_box(at))
    assert any("A szövegedből" in box and "dián" in box for box in seen)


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


def _write(at: AppTest, field: str, text: str) -> str:
    (area,) = [a for a in at.text_area if str(a.key).startswith(f"{field}_")]
    area.input(text).run(timeout=60)
    return _box(at)


@pytest.mark.parametrize("field", ["ct_thought", "ct_say"])
def test_first_writing_switches_the_starting_idea_once_and_never_again(field):
    at = _app()
    start = _box(at)
    first = _write(at, field, "Megfogta a kezét.")
    assert first != start and "3. vers" in first and "kezét" in first
    for text in ("Megfogta a kezét, és kopogtak.", "Kenyér van az asztalon.", "Péter sírt.", ""):
        assert _write(at, field, text) == first
    at.button(key="ct_idea_back").click().run(timeout=60)
    assert _box(at) == start  # a kezdőötlet sem veszett el


def test_an_idea_built_on_the_users_word_stays_until_a_click_even_if_the_word_is_gone():
    at = _app()
    first = _write(at, "ct_thought", "Isten kegyelme előbb nyit ajtót.")
    assert "kegyelem" in first
    captions = lambda: " ".join(str(c.value) for c in at.caption)  # noqa: E731
    assert "korábbi mondatodhoz" not in captions()
    assert _write(at, "ct_thought", "Előbb nyit ajtót, mint kérnénk.") == first
    assert "korábbi mondatodhoz" in captions()
    at.button(key="ct_idea_next").click().run(timeout=60)
    assert _box(at) != first and "korábbi mondatodhoz" not in captions()


def test_an_idea_the_user_paged_to_is_not_replaced_by_writing():
    at = _app()
    at.button(key="ct_idea_next").click().run(timeout=60)
    picked = _box(at)
    assert _write(at, "ct_thought", "Megfogta a kezét.") == picked


def test_starting_idea_stays_when_nothing_is_related():
    at = _app()
    start = _box(at)
    assert _write(at, "ct_thought", "Jó reggelt.") == start


def test_a_spoken_voice_comes_before_the_wind():
    text = "1 Nagy szél támadt a hegyen.\n2 A szél után halk hang hallatszott.\n3 Péter megállt."
    sounds = [i for i in suggest(_ctx(text)) if i.method == "hallhato"]
    assert sounds[0].place == "2. vers" and "„hang”" in sounds[0].advice
    only_wind = next(i for i in suggest(_ctx("1 Nagy szél támadt a hegyen.\n2 Péter megállt.")) if i.method == "hallhato")
    assert "mit tesz" in only_wind.advice.casefold() and "csendet" not in only_wind.advice


def test_following_a_movement_does_not_name_a_hand():
    idea = next(i for i in suggest(_ctx("1 Anna letörölte a könnyeit.\n2 Péter hallgatott.")) if i.method == "erintes")
    assert "kez" not in f"{idea.title} {idea.advice}".casefold() and "nyúl" not in idea.advice


def test_john_never_names_the_mother_of_jesus():
    text = (
        "1 Ott állt az anyja, valamint a másik Mária és a harmadik Mária.\n"
        "2 Meglátta az anyját, és így szólt a tanítványhoz: Vidd haza!\n3 A tanítvány odament, és befogadta."
    )
    here = _ctx(text)

    def viewpoints(book):
        return [i for i in suggest(replace(here, book=book)) if i.method == "nezopont"]

    assert viewpoints("JHN") and not any("Mária" in f"{i.anchor}{i.advice}" for i in viewpoints("JHN"))
    assert any("Mária" in i.anchor for i in viewpoints("LUK"))  # máshol a név marad


# --- kreatív műhely: több irány, képzelet, képszegény szakaszok --------------------------


LETTER = """1 A hit nem a mi érdemünk, és nem a mi művünk.
2 Mert a hit ajándék, és aki kapta, nem dicsekedhet vele.
3 Ezért a törvény sem ellensége a hitnek.
4 Tudjuk ugyanis, hogy az ígéret megelőzi a törvényt.
5 Így mindenki ugyanabból él."""


def _versions(method) -> list:
    entry = method["tanacs"]
    return entry if isinstance(entry, list) else [entry]


def test_every_method_opens_its_foothold_from_more_than_one_side():
    assert len(engine.methods()) == 36
    for name, method in engine.methods().items():
        texts = [v["szoveg"] if isinstance(v, dict) else v for v in _versions(method)]
        assert len(texts) >= 2 and len(set(texts)) == len(texts), name
        assert any("?" in text for text in texts), name


def test_two_ideas_of_the_same_method_speak_differently():
    pairs = {}
    for idea in suggest(_ctx()):
        pairs.setdefault(idea.method, []).append(idea)
    doubles = [ideas for ideas in pairs.values() if len(ideas) == 2 and not any(i.id.startswith("igehely") for i in ideas)]
    assert doubles
    for one, other in doubles:
        start = lambda i: i.advice.replace(i.word, "").split()[:3]  # noqa: E731
        assert start(one) != start(other), (one.advice, other.advice)


def test_the_advice_does_not_change_while_the_pastor_is_writing():
    before = {i.id: i.advice for i in suggest(_ctx())}
    for spoken in ("Valaki kopog.", "Péter szeretete és hite."):
        for idea in suggest(_ctx(thought="A kopogás", spoken=spoken)):
            if idea.id in before and not idea.own:
                assert idea.advice == before[idea.id]


def test_an_imagined_scene_is_marked_and_scripture_is_not():
    from cutting_table_idea_ui import idea_html

    ideas = suggest(_ctx()) + suggest(_ctx(ECHO))
    imagined = next(i for i in ideas if i.imagined)
    plain = next(i for i in ideas if not i.imagined)
    assert "Képzeletbeli jelenet, a bibliai szövegben nincs benne." in idea_html(imagined)
    assert "Képzeletbeli jelenet" not in idea_html(plain)


def test_a_passage_without_images_gets_thoughts_instead_of_forced_pictures():
    ideas = suggest(IdeaContext(reference="Próba 1,1–5", book="ROM", chapter=1, verses=split_verses(LETTER)))
    assert ideas[0].title == "Kép nélkül is megszólal" and "nem is kell képet erőltetned rá" in ideas[0].advice
    assert {i.method for i in ideas if i.situation == "keves_kep"} == set(engine.GENERAL_METHODS)
    assert not any(i.method == "lathato" for i in ideas) and not any(i.imagined for i in ideas if i.situation)
    methods = [i.method for i in ideas]
    assert len(methods) == len(set(methods))


def test_a_scene_or_a_comparison_is_never_called_imageless():
    simile = LETTER.replace("5 Így mindenki ugyanabból él.", "5 A hit olyan, mint a kovász a tésztában.")
    for text in (STORY, ECHO, simile):
        assert not any(i.situation == "keves_kep" for i in suggest(_ctx(text)))
