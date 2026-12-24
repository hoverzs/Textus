"""Vágóasztal — beszélgetés az MI-vel az ötletdoboz alján.

Egyetlen mező: a látható ötlet kidolgozása és a szabad ötletelés is itt
történik. Egy elküldött üzenet legfeljebb egy hívás. A mező mellett
megnézhető, pontosan mi megy át. A válasz csak megjelenik; az elmondható
részek egyenként, gombnyomásra kerülnek a kártya szövegének végére,
visszavonhatóan. Felülírni semmit nem tudnak.

A beszélgetés a kártyához és a betöltött igeszakaszhoz tartozik, és csak a
munkamenetben él: a projektbe nem kerül. Ugyanaz az üzemeltetői kapcsoló,
hozzáférés és közös napi keret vonatkozik rá, mint a Mentorra. Kikapcsolt
módban az ötletdoboz változatlan.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from html import escape
from typing import Any

import streamlit as st

from bible_text_ui import get_bible_text_snapshot
from cutting_table_data import CUTTING_TABLE_KEY, normalize_cutting_table, unit_segments, unit_thought, update_segment, update_unit_segment
from cutting_table_helper import (
    MAX_MESSAGE_CHARS,
    Block,
    HelperRequest,
    Turn,
    ask_helper,
    build_helper_request,
    sections,
    sent_word_count,
)
from cutting_table_helper_demo import demo_generate_fn
from cutting_table_ideas import Idea, IdeaContext, current_version, told_again
from cutting_table_mentor_access import is_owner_account, reserve_for, uses_own_key
from cutting_table_mentor_config import MENTOR_MODE_DEMO, MENTOR_MODE_LIVE, mentor_config
from cutting_table_mentor_context import bible_input_from_snapshot
from cutting_table_mentor_live import LiveMentorCaller, record_usage
from cutting_table_mentor_ui import mentor_enabled
from cutting_table_views import run_operation

# Élő módban a mező egyelőre csak a tulajdonos fiókjában jelenik meg
# (``helper_live``). True: minden bejelentkezett felhasználónak.
HELPER_LIVE_READY = False

ASK_KEY = "ct_helper_ask"
STATE_KEY = "ct_helper_talk"  # ct_ előtag: projektváltáskor törlődik
MAX_KEPT_TURNS = 40
PROMPT = "Kérdezz, ötletelj, vagy dolgozzuk ki a fentit…"
INSERTED = "A javaslat a szöveged végére került."
TOLD_AGAIN = "Visszatér ahhoz, ami már a kártyádon áll:"
IDEA_LOST = "A fenti ötlet a korábbi mondatodhoz készült, ezért nem megy át. A beszélgetést folytathatod."
NEVER_SENT = "Nem megy át: a saját jegyzeteid, a megjegyzéseid, a próbajegyzetek és a többi munkapéldány."
YOUR_CALL = "A program csak az idézeteket és az igehelyeket nézi meg. A többit te ítéled meg."

HELPER_CSS = """
<style>
.st-key-ct_helper{border-top:1px solid rgba(177,138,80,.28);padding-top:12px!important;gap:10px!important;}
.st-key-ct_helper [data-testid="stMarkdownContainer"]{margin-bottom:0!important;}
.st-key-ct_helper_row{align-items:center!important;}
.ct-helper-note{font:400 0.8rem/1.45 var(--tx-sans);color:var(--tx-text-muted);}
.ct-helper-demo{display:inline-block;font:600 0.72rem/1 var(--tx-sans);color:var(--tx-gold);
border:1px dashed var(--tx-accent);border-radius:999px;padding:4px 9px;margin-right:6px;}
.ct-helper-q{font:600 0.92rem/1.5 var(--tx-sans);color:var(--tx-primary-deep);margin:6px 0 0;max-width:72ch;overflow-wrap:anywhere;}
.ct-helper-text{font:400 1rem/1.6 var(--tx-sans);color:var(--tx-text);max-width:72ch;overflow-wrap:anywhere;}
[class*="st-key-ct_helper_say_"]{background:var(--tx-surface-strong);border-radius:var(--tx-radius-md);
padding:12px 16px!important;gap:8px!important;box-shadow:var(--tx-shadow-surface);}
.ct-helper-say{font:400 1.14rem/1.6 var(--tx-serif);color:var(--tx-text);max-width:62ch;overflow-wrap:anywhere;}
[class*="st-key-ct_helper_use_"] button{padding-left:0!important;padding-right:0!important;}
.ct-helper-doubt{background:rgba(196,84,44,.13);border-bottom:2px solid #b4491f;color:inherit;padding:0 2px;}
.ct-helper-why{font:600 0.84rem/1.45 var(--tx-sans);color:#96390f;margin-top:4px;max-width:72ch;}
.ct-helper-sent div{font:600 0.86rem/1.35 var(--tx-sans);color:var(--tx-primary-deep);margin:12px 0 3px;padding:0;}
.ct-helper-sent div:first-child{margin-top:0;}
.ct-helper-sent p{font:400 0.9rem/1.5 var(--tx-serif);color:var(--tx-text);margin:0 0 4px;white-space:pre-line;}
.ct-helper-sent p b{font:600 0.76rem var(--tx-sans);color:var(--tx-gold);margin-right:6px;}
@media (max-width:640px){.st-key-ct_helper_row{flex-wrap:wrap!important;}}
</style>
"""


def helper_live() -> bool:
    return HELPER_LIVE_READY or is_owner_account()


def helper_enabled(generate_fn: Callable[..., Any] | None = None) -> bool:
    if not mentor_enabled(generate_fn):
        return False
    return mentor_config().mode == MENTOR_MODE_DEMO or helper_live()


# --- a beszélgetés állapota ---------------------------------------------------------


def _talk_key(copy: Mapping[str, Any], uid: str) -> str:
    return f"{copy['id']}:{uid}"


def _turns(copy: Mapping[str, Any], uid: str) -> tuple[Turn, ...]:
    stored = st.session_state.get(STATE_KEY)
    return tuple(stored.get(_talk_key(copy, uid), ())) if isinstance(stored, dict) else ()


def _remember(copy: Mapping[str, Any], uid: str, turn: Turn) -> None:
    """A sikertelen üzenet a következőig látszik, hogy ne kelljen újra kitalálni."""
    stored = st.session_state.get(STATE_KEY)
    stored = stored if isinstance(stored, dict) else {}
    kept = [t for t in _turns(copy, uid) if not t.error]
    st.session_state[STATE_KEY] = {**stored, _talk_key(copy, uid): (*kept, turn)[-MAX_KEPT_TURNS:]}


def current_request(
    copy: Mapping[str, Any], uid: str, ctx: IdeaContext, ideas: Sequence[Idea], idea: Idea
) -> HelperRequest:
    unit = next((u for u in copy.get("units", []) if u["id"] == uid), {})
    others = [(n, unit_thought(copy, u)) for n, u in enumerate(copy.get("units", []), start=1) if u["id"] != uid]
    return build_helper_request(
        copy_id=copy["id"],
        unit_id=uid,
        bible=bible_input_from_snapshot(get_bible_text_snapshot(st.session_state)),
        main_idea=ctx.main_idea,
        passage=str(unit.get("passage") or ""),
        thought=ctx.thought,
        spoken=ctx.spoken,
        other_thoughts=others,
        insights=ctx.insights,
        images=(*ctx.card_images, *ctx.images),
        ideas=ideas,
        # Szerkesztés után a törölt mondat és a rá épülő tanács nem mehet át.
        shown=current_version(idea, tuple(ideas), ctx),
        exegesis=str(st.session_state.get("exegesis") or ""),
        turns=_turns(copy, uid),
    )


def _ask(request: HelperRequest, message: str, generate_fn: Callable[..., Any] | None) -> Turn | None:
    config = mentor_config()
    if config.mode != MENTOR_MODE_LIVE:
        return ask_helper(request, message, demo_generate_fn(request, message))
    if not helper_live() or generate_fn is None:
        return None
    caller = LiveMentorCaller(generate_fn, config, reserve=lambda: reserve_for(config, st.session_state))
    with st.spinner("Gondolkodom rajta…"):
        turn = ask_helper(request, message, caller)
    if caller.last_usage is not None:
        record_usage(st.session_state, caller.last_usage)
    return turn


# --- beillesztés --------------------------------------------------------------------


def insert_say(copy: Mapping[str, Any], uid: str, text: str) -> None:
    """A szöveg a kártya tárolt, legfrissebb szövegének végére kerül; felülírni nem tud."""
    stored = normalize_cutting_table(st.session_state.get(CUTTING_TABLE_KEY))["copies"]
    copy = next((c for c in stored if c["id"] == copy["id"]), copy)
    segments = unit_segments(copy, uid)
    before = str(segments[-1].get("text") or "") if segments else ""
    joined = f"{before.rstrip()}\n\n{text}" if before.strip() else text
    if len(segments) > 1:
        run_operation(update_segment, copy["id"], segments[-1]["id"], text=joined, undo=INSERTED)
    else:
        run_operation(update_unit_segment, copy["id"], uid, text=joined, undo=INSERTED)


# --- megjelenítés -------------------------------------------------------------------


def sent_html(request: HelperRequest) -> str:
    """Szó szerint az, ami az üzenet mellett a promptba kerül (``sections``)."""
    rows = []
    for title, lines in sections(request):
        rows.append(f"<div>{escape(title)}</div>")
        # Üres sor után a Markdown már formázná a szöveget: a sortörés ezért <br>.
        texts = [(label, escape(text).replace("\n", "<br>")) for label, text in lines]
        rows += [f"<p>{f'<b>{escape(label)}</b>' if label else ''}{text}</p>" for label, text in texts]
    return f'<div class="ct-helper-sent">{"".join(rows)}</div>'


def block_html(block: Block) -> str:
    """Egy bekezdés: a pontatlan idézet megjelölve, alatta az ok. A modell
    szövegéből csak a félkövér és a dőlt kiemelés érvényesül, HTML soha."""
    text, at = "", 0
    for start, end, _note in block.doubts:
        text += f"{block.text[at:start]}\x02{block.text[start:end]}\x03"
        at = end
    html = escape(text + block.text[at:])
    html = re.sub(r"^#{1,6} +(.+)$", r"<b>\1</b>", html, flags=re.MULTILINE)
    html = re.sub(r"^[-*•] +", "• ", html, flags=re.MULTILINE)
    html = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", html)
    html = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"<i>\1</i>", html)
    html = html.replace("\x02", '<mark class="ct-helper-doubt">').replace("\x03", "</mark>").replace("\n", "<br>")
    why = "".join(f'<div class="ct-helper-why">{escape(n)}</div>' for n in dict.fromkeys(n for _a, _b, n in block.doubts))
    return f'<div class="{"ct-helper-say" if block.say else "ct-helper-text"}">{html}</div>{why}'


def _render_say(copy: Mapping[str, Any], uid: str, ctx: IdeaContext, idea: Idea, block: Block, key: str) -> None:
    with st.container(key=f"ct_helper_say_{key}"):
        st.markdown(block_html(block), unsafe_allow_html=True)
        if block.doubts:
            return  # pontatlan idézet gombbal nem kerülhet a szövegbe
        if block.text in ctx.spoken:
            st.markdown('<div class="ct-helper-note">Már a szövegedben van.</div>', unsafe_allow_html=True)
            return
        again = told_again(block.text, ctx, idea)
        if again:
            quoted = " ".join(f"„{s}”" for s in again)
            st.markdown(f'<div class="ct-helper-note">{TOLD_AGAIN} {escape(quoted)}</div>', unsafe_allow_html=True)
        if st.button("Beteszem a szövegem végére", key=f"ct_helper_use_{key}", icon=":material/add:", type="tertiary"):
            insert_say(copy, uid, block.text)
            st.rerun()  # az egész lap: a kártya mezőjében is meg kell jelennie


def _render_turn(copy: Mapping[str, Any], uid: str, ctx: IdeaContext, idea: Idea, number: int, turn: Turn) -> None:
    question = escape(turn.question).replace("\n", "<br>")
    st.markdown(f'<div class="ct-helper-q">{question}</div>', unsafe_allow_html=True)
    if turn.error:
        st.markdown(f'<div class="ct-helper-text" role="alert">{escape(turn.error)}</div>', unsafe_allow_html=True)
    for index, block in enumerate(turn.blocks, start=1):
        if block.say:
            _render_say(copy, uid, ctx, idea, block, f"{number}_{index}")
        else:
            st.markdown(block_html(block), unsafe_allow_html=True)


def _note(request: HelperRequest, demo: bool) -> str:
    if demo:
        return '<span class="ct-helper-demo">Bemutató</span>Előre megírt minták, semmi nem megy ki a gépedről.'
    own = " Saját kulcsnál a kulcsodhoz tartozó feltételek szerint." if uses_own_key(st.session_state) else ""
    return (
        f"Küldéskor az üzeneted és ez az anyag (kb. {sent_word_count(request)} szó) átmegy a Google Gemini szolgáltatásnak.{own}"
    )


def render_helper(
    copy: Mapping[str, Any],
    uid: str,
    ctx: IdeaContext,
    ideas: Sequence[Idea],
    idea: Idea,
    generate_fn: Callable[..., Any] | None = None,
) -> bool:
    """Igaz, ha a lelkész most küldött üzenetet."""
    if not helper_enabled(generate_fn):
        return False
    request = current_request(copy, uid, ctx, ideas, idea)
    st.markdown(HELPER_CSS, unsafe_allow_html=True)
    with st.container(key="ct_helper"):
        if request.base.block:
            st.markdown(f'<div class="ct-helper-note">{escape(request.base.block.message)}</div>', unsafe_allow_html=True)
            return False
        talk = st.container(key="ct_helper_talk", gap="small")
        message = st.chat_input(PROMPT, key=f"{ASK_KEY}_{uid}", max_chars=MAX_MESSAGE_CHARS)
        asked = bool(message and message.strip())
        if asked:
            with talk:
                turn = _ask(request, message, generate_fn)
            if turn is not None:
                _remember(copy, uid, turn)
                request = current_request(copy, uid, ctx, ideas, idea)
        shown = [(n, t) for n, t in enumerate(_turns(copy, uid), start=1) if t.source == request.source]
        if shown:
            with talk:
                if shown[1:]:
                    with st.expander(f"A beszélgetés eddig · {len(shown) - 1}"):
                        for number, turn in shown[:-1]:
                            _render_turn(copy, uid, ctx, idea, number, turn)
                _render_turn(copy, uid, ctx, idea, *shown[-1])
                if shown[-1][1].blocks:
                    st.markdown(f'<div class="ct-helper-note">{YOUR_CALL}</div>', unsafe_allow_html=True)
        with st.container(horizontal=True, gap="small", key="ct_helper_row"):
            st.markdown(
                f'<div class="ct-helper-note">{_note(request, mentor_config().mode == MENTOR_MODE_DEMO)}</div>',
                unsafe_allow_html=True,
            )
            with st.popover("Mit kap meg az MI?", type="tertiary", key="ct_helper_sent"):
                st.markdown(
                    f'<div class="ct-helper-note">A következő üzeneted mellett ez megy át:</div>{sent_html(request)}'
                    f'<div class="ct-helper-note">{escape(NEVER_SENT)}</div>',
                    unsafe_allow_html=True,
                )
        if request.chosen is None:
            st.markdown(f'<div class="ct-helper-note">{IDEA_LOST}</div>', unsafe_allow_html=True)
        return asked


__all__ = [
    "ASK_KEY",
    "HELPER_LIVE_READY",
    "INSERTED",
    "NEVER_SENT",
    "STATE_KEY",
    "block_html",
    "current_request",
    "helper_enabled",
    "insert_say",
    "render_helper",
    "sent_html",
]
