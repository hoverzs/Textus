"""Vágóasztal — az ötletdoboz.

Megnyitáskor azonnal mutat egy ötletet a projektben már meglévő anyagból
(`cutting_table_ideas`). Nem kér adatot, nem hív MI-t, és a projektbe semmit
sem ír: a lapozás állása csak munkamenet-kulcs (`_ct_*`). Az MI-beszélgetés
(`cutting_table_helper_ui`) a doboz alján, elküldött üzenetre indul.
"""

from __future__ import annotations

import re
import zlib
from collections.abc import Callable, Collection, Mapping
from dataclasses import asdict
from html import escape
from typing import Any

import streamlit as st

from bible_text_ui import get_bible_text_snapshot
from cutting_table_data import unit_segments, unit_thought
from cutting_table_helper_ui import render_helper
from cutting_table_ideas import Idea, IdeaContext, split_verses, suggest
from cutting_table_mentor_context import bible_input_from_snapshot, passage_belongs_to_reference
from cutting_table_views import selected_unit_id, source_movement
from sermon_workshop_data import SERMON_WORKSHOP_KEY

IDEA_STATE_KEY = "_ct_ideas"
IDEA_NEXT_KEY = "ct_idea_next"
IDEA_BACK_KEY = "ct_idea_back"
MAX_TRAIL = 40
IMAGINED = "Képzeletbeli jelenet, a bibliai szövegben nincs benne. A szószéken is jelezd: „Elképzelem, hogy…”"

_CARD_VERSES_RE = re.compile(r"\d+\s*[,:]\s*(\d+)(?:\s*[–-]\s*(\d+))?(?!\s*[,:]\s*\d)")


def _card_verses(passage: str) -> frozenset[int]:
    out: set[int] = set()
    for match in _CARD_VERSES_RE.finditer(passage or ""):
        first, last = int(match.group(1)), int(match.group(2) or match.group(1))
        out.update(range(first, min(last, first + 60) + 1))
    return frozenset(out)


def _book_and_chapter(reference: str) -> tuple[str, int]:
    try:
        from ruf_bible_service import parse_bible_reference

        parsed = parse_bible_reference(reference)
    except Exception:  # noqa: BLE001 — értelmezhetetlen igehely: nincs könyvkód
        return "", 0
    return parsed.book.code, parsed.chapter


def build_idea_context(copy: Mapping[str, Any]) -> IdeaContext:
    """Csak olvas: textus, fő gondolat, elfogadott képek, jóváhagyott
    felismerések és a kiválasztott kártya. A saját jegyzet nem kerül bele."""
    bible = bible_input_from_snapshot(get_bible_text_snapshot(st.session_state))
    text = bible.passage_text if passage_belongs_to_reference(bible) else ""
    book, chapter = _book_and_chapter(bible.reference)
    workshop = st.session_state.get(SERMON_WORKSHOP_KEY)
    workshop = workshop if isinstance(workshop, Mapping) else {}
    study = st.session_state.get("text_workshop")
    study = study if isinstance(study, Mapping) else {}
    insights = study.get("approved_insights")
    images = workshop.get("selected_images")
    images = [i for i in images if isinstance(i, Mapping) and i.get("image")] if isinstance(images, list) else []

    uid = selected_unit_id(copy)
    unit = next((u for u in copy.get("units", []) if u["id"] == uid), None)
    movement = source_movement(copy, unit) if unit else None
    source_key = str((unit or {}).get("source_key") or "").split("#", 1)[0]
    ours = [str(i["image"]) for i in images if source_key and i.get("movement_id") == source_key]
    return IdeaContext(
        reference=bible.reference,
        book=book,
        chapter=chapter,
        verses=split_verses(text, bible.reference),
        main_idea=" ".join(
            str(v).strip() for v in (workshop.get("sermon_main_idea"), study.get("text_main_idea")) if str(v or "").strip()
        ),
        insights=tuple(
            str(i.get("content") or "").strip()
            for i in (insights if isinstance(insights, list) else [])
            if isinstance(i, Mapping) and str(i.get("content") or "").strip()
        ),
        thought=unit_thought(copy, unit) if unit else "",
        spoken="\n".join(str(s.get("text") or "") for s in unit_segments(copy, uid)) if unit else "",
        card_verses=_card_verses(str(unit.get("passage") or "")) if unit else frozenset(),
        card_images=tuple(ours),
        images=tuple(str(i["image"]) for i in images if str(i["image"]) not in ours),
        directions=(str(movement.get("illustration_direction") or "").strip(),)
        if movement and str(movement.get("illustration_direction") or "").strip()
        else (),
    )


def _state() -> dict[str, Any]:
    state = st.session_state.get(IDEA_STATE_KEY)
    if not isinstance(state, dict):
        # trail: kártyánként a mutatott ötletek sora; at: hol tart benne;
        # starter: kártyák, amelyeken még a magától adott kezdőötlet látszik;
        # shown: a már mutatott ötletek tartalma, az adott igeszakaszhoz.
        state = {"trail": {}, "at": {}, "seen": [], "starter": [], "shown": {}, "passage": 0}
        st.session_state[IDEA_STATE_KEY] = state
    return state


def settle(uid: str) -> None:
    """Innentől a látható ötlet választott: magától már nem cserélődik."""
    state = _state()
    state["starter"] = [u for u in state["starter"] if u != uid]


def _show(uid: str, idea_id: str) -> None:
    """Új ötlet a kártya sorának végére."""
    state = _state()
    trail = [*state["trail"].get(uid, []), idea_id][-MAX_TRAIL:]
    state["trail"][uid], state["at"][uid] = trail, len(trail) - 1
    state["seen"] = [i for i in state["seen"] if i != idea_id] + [idea_id]


def _step(uid: str, ids: Collection[str], direction: int) -> int | None:
    """A sor következő, még érvényes helye az adott irányban."""
    state = _state()
    trail, at = state["trail"].get(uid, []), state["at"].get(uid, 0)
    here = trail[at] if at < len(trail) else ""
    position = at + direction
    while 0 <= position < len(trail):
        if trail[position] in ids and trail[position] != here:
            return position
        position += direction
    return None


def available_ideas(ctx: IdeaContext, ideas: tuple[Idea, ...]) -> dict[str, Idea]:
    """A mostani ötletek és a már látottak: szerkesztés közben a látható ötlet
    akkor sem tűnik el, ha a sorból kiesik."""
    state = _state()
    passage = zlib.crc32("\n".join((ctx.reference, *(v.text for v in ctx.verses))).encode("utf-8"))
    if state["passage"] != passage:
        state["passage"], state["shown"] = passage, {}
    kept = {key: Idea(**values) for key, values in state["shown"].items()}
    return {**kept, **{i.id: i for i in ideas}}


def outdated(idea: Idea, ideas: tuple[Idea, ...]) -> bool:
    """A lelkész korábbi mondatára épül, és az a mondat azóta megváltozott."""
    return idea.own and all(i.id != idea.id for i in ideas)


def current_idea(uid: str, ideas: tuple[Idea, ...], ctx: IdeaContext) -> Idea:
    """A legutóbb mutatott ötlet marad, írás közben nem cserélődik ki.

    Egyetlen kivétel: ha a kártyán még a magától adott kezdőötlet áll, az első
    beírt gondolatra vagy szövegre egyszer a leginkább kapcsolódóra vált."""
    state = _state()
    available = available_ideas(ctx, ideas)
    trail = state["trail"].get(uid, [])
    shown = available.get(trail[state["at"][uid]]) if trail else None
    written = bool(ctx.thought.strip() or ctx.spoken.strip())
    related = next((i for i in ideas if i.related), None) if written else None
    if shown is None:
        fresh = [i for i in ideas if i.id not in state["seen"]]
        shown = next((i for i in fresh if i.related), None) or related or (fresh[0] if fresh else ideas[0])
        _show(uid, shown.id)
        settle(uid)
        if not written:
            state["starter"].append(uid)
    elif related and uid in state["starter"]:
        if related.id != shown.id:
            shown = related
            _show(uid, shown.id)
        settle(uid)
    state["shown"][shown.id] = asdict(shown)
    return shown


def _previous_idea(uid: str, ids: tuple[str, ...]) -> None:
    settle(uid)
    position = _step(uid, ids, -1)
    if position is not None:
        _state()["at"][uid] = position


def _next_idea(uid: str, ids: tuple[str, ...], steps: tuple[str, ...]) -> None:
    settle(uid)
    # Visszalépés után előbb oda jut vissza, ahonnan elindult.
    position = _step(uid, steps, +1)
    if position is not None:
        _state()["at"][uid] = position
        return
    seen = _state()["seen"]
    fresh = [i for i in ids if i not in seen]
    # Ha már mind sorra került, a legrégebben látott jön újra.
    _show(uid, fresh[0] if fresh else min(ids, key=seen.index))


def idea_html(idea: Idea) -> str:
    anchor = ""
    if idea.anchor:
        tag = "q" if idea.quoted else "p"
        place = f" · {escape(idea.place)}" if idea.place else ""
        anchor = (
            f'<div class="ct-idea-anchor"><span class="ct-idea-label">{escape(idea.anchor_kind)}{place}</span>'
            f"<{tag}>{escape(idea.anchor)}</{tag}></div>"
        )
    basis = f"Módszer: {idea.source}" if idea.from_book else idea.source
    example = own = ""
    if idea.example:
        example = (
            '<details class="ct-idea-example"><summary>Mintapélda</summary>'
            f'<p>{escape(idea.example)}</p><span class="ct-idea-kind">{escape(idea.example_kind)}</span></details>'
        )
        own = " A mintapélda a Textus sajátja."
    imagined = f'<span class="ct-idea-imagined">{IMAGINED}</span>' if idea.imagined else ""
    return (
        f'<div class="ct-idea"><div class="ct-idea-title">{escape(idea.title)}</div>'
        f'<div class="ct-idea-body">{anchor}<p class="ct-idea-advice">{escape(idea.advice)}{imagined}</p></div>{example}</div>'
        f'<div class="ct-idea-source">{escape(basis.rstrip("."))}.{own}</div>'
    )


@st.fragment
def render_idea_box(copy: Mapping[str, Any], generate_fn: Callable[..., Any] | None = None) -> None:
    """``generate_fn``: csak az MI-segéd élő módjához; a doboz maga nem hívja."""
    ctx = build_idea_context(copy)
    ideas = suggest(ctx)
    uid = selected_unit_id(copy)
    idea = current_idea(uid, ideas, ctx)
    with st.container(key="ct_idea_box"):
        with st.container(horizontal=True, vertical_alignment="center", key="ct_idea_head"):
            st.markdown(
                '<div class="ct-idea-eyebrow">Ötlet az igeszakaszodhoz</div>'
                if ctx.verses
                else '<div class="ct-idea-eyebrow">Ötlet az induláshoz</div>',
                unsafe_allow_html=True,
            )
            if len(ideas) > 1:
                ids = tuple(i.id for i in ideas)
                steps = tuple(key for key, i in available_ideas(ctx, ideas).items() if not outdated(i, ideas))
                with st.container(horizontal=True, gap="small", key="ct_idea_nav", width="content"):
                    st.button(
                        "Előző",
                        key=IDEA_BACK_KEY,
                        icon=":material/arrow_back:",
                        type="tertiary",
                        disabled=_step(uid, steps, -1) is None,
                        on_click=_previous_idea,
                        args=(uid, steps),
                    )
                    st.button(
                        "Másik ötlet",
                        key=IDEA_NEXT_KEY,
                        icon=":material/refresh:",
                        on_click=_next_idea,
                        args=(uid, ids, steps),
                    )
        st.markdown(idea_html(idea), unsafe_allow_html=True)
        if outdated(idea, ideas):
            st.caption("Ez az ötlet a korábbi mondatodhoz készült. A „Másik ötlet” már a mostanihoz igazodik.")
        if not ctx.verses:
            st.caption("Ha betöltöd az igeszakasz szövegét, az ötletek ahhoz igazodnak.")
        if render_helper(copy, uid, ctx, ideas, idea, generate_fn):
            settle(uid)  # amiről beszélgetni kezdett, az a választott ötlet


__all__ = [
    "IDEA_BACK_KEY",
    "IDEA_NEXT_KEY",
    "IDEA_STATE_KEY",
    "build_idea_context",
    "current_idea",
    "idea_html",
    "render_idea_box",
]
