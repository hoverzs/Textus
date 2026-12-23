"""Vágóasztal — az MI-segéd az ötletdoboz alján.

Egy gomb: „Kidolgozás a saját anyagomból”. A gomb mellett megnézhető,
pontosan mi megy át. Egy kattintás legfeljebb egy hívás. A válasz csak
megjelenik; a szövegbe egyedül a „Beteszem” gombra kerül, a meglévő szöveg
végére, visszavonhatóan.

Ugyanaz az üzemeltetői kapcsoló, hozzáférés és közös napi keret vonatkozik
rá, mint a Mentorra. Kikapcsolt módban az ötletdoboz változatlan.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from html import escape
from typing import Any

import streamlit as st

from bible_text_ui import get_bible_text_snapshot
from cutting_table_data import CUTTING_TABLE_KEY, normalize_cutting_table, unit_segments, unit_thought, update_segment, update_unit_segment
from cutting_table_helper import (
    HelperAnswer,
    HelperRequest,
    ask_helper,
    build_helper_request,
    sections,
    sent_word_count,
)
from cutting_table_helper_demo import demo_generate_fn
from cutting_table_ideas import Idea, IdeaContext, current_version
from cutting_table_mentor_access import reserve_for, uses_own_key
from cutting_table_mentor_config import MENTOR_MODE_DEMO, MENTOR_MODE_LIVE, mentor_config
from cutting_table_mentor_context import bible_input_from_snapshot
from cutting_table_mentor_live import LiveMentorCaller, record_usage
from cutting_table_mentor_ui import mentor_enabled
from cutting_table_views import run_operation

# Az élő hívás a külön engedélyezett próba után kapcsolható be. Addig élő
# módú kiadásban sem jelenik meg a gomb, csak a helyi bemutatóban.
HELPER_LIVE_READY = False

ASK_KEY = "ct_helper_ask"
STATE_KEY = "ct_helper_answers"  # ct_ előtag: projektváltáskor törlődik
ASK_LABEL = "Kidolgozás a saját anyagomból · MI"
INSERTED = "A változat a szöveged végére került."
NEVER_SENT = "Nem megy át: a saját jegyzeteid, a megjegyzéseid, a próbajegyzetek és a többi munkapéldány."

HELPER_CSS = """
<style>
.st-key-ct_helper{border-top:1px solid rgba(177,138,80,.28);padding-top:12px!important;gap:10px!important;}
.st-key-ct_helper [data-testid="stMarkdownContainer"]{margin-bottom:0!important;}
.st-key-ct_helper_row{align-items:center!important;}
.st-key-ct_helper_ask button{border-radius:999px!important;white-space:nowrap;}
.ct-helper-note{font:400 0.8rem/1.45 var(--tx-sans);color:var(--tx-text-muted);}
.ct-helper-demo{display:inline-block;font:600 0.72rem/1 var(--tx-sans);color:var(--tx-gold);
border:1px dashed var(--tx-accent);border-radius:999px;padding:4px 9px;margin-right:6px;}
.ct-helper-h{font:600 0.86rem/1.35 var(--tx-sans);color:var(--tx-primary-deep);margin:0 0 4px;}
.ct-helper-h.first{margin-top:10px;}
.ct-helper-h span{font-weight:400;color:var(--tx-text-muted);}
.ct-helper-link{font:400 1.06rem/1.6 var(--tx-serif);color:var(--tx-text);margin:0 0 6px;max-width:68ch;}
[class*="st-key-ct_helper_variant_"]{background:var(--tx-surface-strong);border-radius:var(--tx-radius-md);
padding:12px 16px!important;gap:8px!important;box-shadow:var(--tx-shadow-surface);}
.ct-helper-say{font:400 1.14rem/1.6 var(--tx-serif);color:var(--tx-text);margin:0;max-width:62ch;}
.ct-helper-more{font:400 0.92rem/1.55 var(--tx-sans);color:var(--tx-text);margin:0 0 4px;max-width:72ch;}
.ct-helper-more b{font-weight:600;color:var(--tx-primary-deep);}
.ct-helper-sent div{font:600 0.86rem/1.35 var(--tx-sans);color:var(--tx-primary-deep);margin:12px 0 3px;padding:0;}
.ct-helper-sent div:first-child{margin-top:0;}
.ct-helper-sent p{font:400 0.9rem/1.5 var(--tx-serif);color:var(--tx-text);margin:0 0 4px;white-space:pre-line;}
.ct-helper-sent p b{font:600 0.76rem var(--tx-sans);color:var(--tx-gold);margin-right:6px;}
@media (max-width:640px){
.st-key-ct_helper_row{flex-wrap:wrap!important;}
.st-key-ct_helper_ask,.st-key-ct_helper_ask .stButton,.st-key-ct_helper_ask button{width:100%!important;}
}
</style>
"""


def helper_enabled(generate_fn: Callable[..., Any] | None = None) -> bool:
    if not mentor_enabled(generate_fn):
        return False
    return mentor_config().mode == MENTOR_MODE_DEMO or HELPER_LIVE_READY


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
    )


def sent_html(request: HelperRequest) -> str:
    """Szó szerint az, ami a promptba kerül (``sections``)."""
    rows = []
    for title, lines in sections(request):
        rows.append(f"<div>{escape(title)}</div>")
        rows += [
            f"<p>{f'<b>{escape(label)}</b>' if label else ''}{escape(text)}</p>" for _ident, label, text in lines
        ]
    return f'<div class="ct-helper-sent">{"".join(rows)}</div>'


def _answers() -> dict[str, Any]:
    stored = st.session_state.get(STATE_KEY)
    return dict(stored) if isinstance(stored, dict) else {}


def _remember(uid: str, idea_id: str, **values: Any) -> None:
    """A válasz ahhoz az ötlethez tartozik, amelyhez kérték: lapozáskor eltűnik
    vele, visszalépéskor új hívás nélkül újra látszik."""
    answers = _answers()
    st.session_state[STATE_KEY] = {**answers, uid: {**answers.get(uid, {}), idea_id: values}}


def _ask(request: HelperRequest, uid: str, idea_id: str, ctx: IdeaContext, generate_fn: Callable[..., Any] | None) -> None:
    config = mentor_config()
    if config.mode == MENTOR_MODE_LIVE:
        if not HELPER_LIVE_READY or generate_fn is None:
            return
        caller = LiveMentorCaller(generate_fn, config, reserve=lambda: reserve_for(config, st.session_state))
        with st.spinner("Keresem az összefüggést…"):
            outcome = ask_helper(request, caller)
        if caller.last_usage is not None:
            record_usage(st.session_state, caller.last_usage)
    else:
        outcome = ask_helper(request, demo_generate_fn(request))
    _remember(
        uid,
        idea_id,
        answer=outcome.answer,
        message=outcome.message,
        source=request.base.source_fingerprint,
        own=(ctx.thought, ctx.spoken),
    )


def insert_variant(copy: Mapping[str, Any], uid: str, text: str) -> None:
    """A változat a kártya meglévő szövegének végére kerül; felülírni nem tud."""
    # Mindig a tárolt, legfrissebb szöveghez fűzünk, nem a kirajzoláskori másolathoz.
    stored = normalize_cutting_table(st.session_state.get(CUTTING_TABLE_KEY))["copies"]
    copy = next((c for c in stored if c["id"] == copy["id"]), copy)
    segments = unit_segments(copy, uid)
    before = str(segments[-1].get("text") or "") if segments else ""
    joined = f"{before.rstrip()}\n\n{text}" if before.strip() else text
    if len(segments) > 1:
        run_operation(update_segment, copy["id"], segments[-1]["id"], text=joined, undo=INSERTED)
    else:
        run_operation(update_unit_segment, copy["id"], uid, text=joined, undo=INSERTED)


def _render_answer(copy: Mapping[str, Any], uid: str, ctx: IdeaContext, answer: HelperAnswer, older: bool) -> None:
    if older:
        st.markdown(
            '<div class="ct-helper-note">A kártya szövege azóta változott. Ez a javaslat a korábbihoz készült.</div>',
            unsafe_allow_html=True,
        )
    places = f" · {escape(' · '.join(answer.places))}" if answer.places else ""
    title = "Hagyd így" if answer.keep else "Összefüggés"
    st.markdown(
        f'<div class="ct-helper-h first">{title}<span>{places}</span></div>'
        f'<p class="ct-helper-link">{escape(answer.connection)}</p>',
        unsafe_allow_html=True,
    )
    slots = st.columns(len(answer.variants)) if answer.variants else []
    for number, (slot, variant) in enumerate(zip(slots, answer.variants), start=1):
        with slot, st.container(key=f"ct_helper_variant_{number}"):
            st.markdown(
                f'<div class="ct-helper-h"><span>{escape(variant.label)}</span></div>'
                f'<p class="ct-helper-say">{escape(variant.text)}</p>',
                unsafe_allow_html=True,
            )
            if variant.text in ctx.spoken:
                st.markdown('<div class="ct-helper-note">Már a szövegedben van.</div>', unsafe_allow_html=True)
            elif st.button("Beteszem a szövegem végére", key=f"ct_helper_use_{number}", icon=":material/add:"):
                insert_variant(copy, uid, variant.text)
                st.rerun()  # az egész lap: a kártya mezőjében is meg kell jelennie
    more = []
    if answer.card_link:
        more.append(f"<b>{escape(answer.card_place)}:</b> {escape(answer.card_link)}")
    if answer.limit:
        more.append(f"<b>A kép határa:</b> {escape(answer.limit)}")
    more_html = "".join(f'<p class="ct-helper-more">{line}</p>' for line in more)
    method = "" if answer.keep else f"Módszer: {escape(answer.method_title)}. {escape(answer.source.rstrip('.'))}. "
    judge = "teológiai pontosságot te ítéled meg."
    checked = f"Az idézeteket a program ellenőrizte, a {judge}" if answer.quotes_checked else f"A {judge}"
    st.markdown(
        f'{more_html}<div class="ct-helper-note">{method}{checked}</div>',
        unsafe_allow_html=True,
    )


def render_helper(
    copy: Mapping[str, Any],
    uid: str,
    ctx: IdeaContext,
    ideas: Sequence[Idea],
    idea: Idea,
    generate_fn: Callable[..., Any] | None = None,
) -> bool:
    """Igaz, ha most kért kidolgozást a látható ötlethez."""
    if not helper_enabled(generate_fn):
        return False
    demo = mentor_config().mode == MENTOR_MODE_DEMO
    request = current_request(copy, uid, ctx, ideas, idea)
    st.markdown(HELPER_CSS, unsafe_allow_html=True)
    with st.container(key="ct_helper"):
        asked = False
        if not request.base.block:
            with st.container(horizontal=True, gap="small", key="ct_helper_row"):
                asked = st.button(ASK_LABEL, key=ASK_KEY, icon=":material/auto_awesome:", type="primary")
                with st.popover("Mit kap meg az MI?", type="tertiary", key="ct_helper_sent"):
                    st.markdown(sent_html(request), unsafe_allow_html=True)
                    st.markdown(f'<div class="ct-helper-note">{escape(NEVER_SENT)}</div>', unsafe_allow_html=True)
        if request.base.block:
            note = escape(request.base.block.message)  # a korábbi válasz ettől még látszik
        elif demo:
            note = '<span class="ct-helper-demo">Bemutató</span>Előre megírt mintaválasz, semmi nem megy ki a gépedről.'
        else:
            note = (
                f"Gombnyomásra ez az anyag (kb. {sent_word_count(request)} szó) átmegy a Google Gemini szolgáltatásnak."
                + (" Saját kulcsnál a kulcsodhoz tartozó feltételek szerint." if uses_own_key(st.session_state) else "")
            )
        st.markdown(f'<div class="ct-helper-note">{note}</div>', unsafe_allow_html=True)
        if asked:
            _ask(request, uid, idea.id, ctx, generate_fn)
        entry = _answers().get(uid, {}).get(idea.id)
        if not isinstance(entry, dict) or entry.get("source") != request.base.source_fingerprint:
            return asked
        if entry.get("answer") is None:
            st.markdown(f'<div class="ct-helper-more" role="alert">{escape(entry["message"])}</div>', unsafe_allow_html=True)
            return asked
        answer: HelperAnswer = entry["answer"]
        thought, spoken = entry["own"]
        added = spoken
        for variant in answer.variants:
            if variant.text in ctx.spoken and variant.text not in added:
                added = f"{added.rstrip()}\n\n{variant.text}" if added.strip() else variant.text
        same = ctx.thought == thought and sorted(ctx.spoken.split()) == sorted(added.split())
        _render_answer(copy, uid, ctx, answer, older=not same)
        return asked


__all__ = [
    "ASK_KEY",
    "ASK_LABEL",
    "HELPER_LIVE_READY",
    "INSERTED",
    "NEVER_SENT",
    "STATE_KEY",
    "current_request",
    "helper_enabled",
    "insert_variant",
    "render_helper",
    "sent_html",
]
