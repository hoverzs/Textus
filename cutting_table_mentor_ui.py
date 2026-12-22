"""Vágóasztal — Igehirdetési mentor panel (M3, élő kapcsolat: M4).

A nézetválasztó sorában egy „Mentor” gomb (D2), amely helyben lenyíló
panelt nyit. Egyelőre csak a Jelenetek nézetben és csak üzemeltetői
bekapcsolás után (D9). Bemutató módban (``demo``) előre megírt minták
válaszolnak; élő módban (``live``) a shelltől kapott ``generate_fn``
(az alkalmazás ``generate_text``-je) az ``LiveMentorCaller`` illesztőn át.
A panel:

1. a kártyasoron kiválasztott vázlatpont egy részletét veszi célba
   (szükség esetén egyetlen mondatát),
2. megmutatja, pontosan mi kerülne át (előnézet, kapcsolókkal),
3. a választ a motor ellenőrzése után, a munkapéldánytól külön mutatja.

A munkapéldányba semmit nem ír; minden állapota ``ct_mentor_`` előtagú
munkamenet-kulcs, így a meglévő projektváltási törlés viszi.
"""

from __future__ import annotations

from html import escape
from typing import Any, Callable, Mapping

import streamlit as st

from bible_text_ui import get_bible_text_snapshot
from cutting_table_data import scenes_for_unit, segments_for_scene
from cutting_table_mentor_context import (
    NEIGHBOR_DEFAULT_MAX_WORDS,
    ROLE_AFTER,
    ROLE_BEFORE,
    ROLE_NEXT,
    ROLE_PREVIOUS,
    ROLE_TARGET,
    STALENESS_TEXT_CHANGED,
    MentorRequest,
    RequestOptions,
    bible_input_from_snapshot,
    build_request,
)
from cutting_table_mentor_config import (
    MENTOR_MODE_DEMO,
    MENTOR_MODE_LIVE,
    MENTOR_MODE_OFF,
    MentorConfig,
    mentor_config,
)
from cutting_table_mentor_demo import (
    DEMO_CHOICE_LABELS,
    DEMO_CHOICES,
    demo_generate_fn,
)
from cutting_table_mentor_engine import ask_mentor, store_answer, visible_answer
from cutting_table_mentor_live import USAGE_LOG_KEY, LiveMentorCaller, record_usage
from cutting_table_mentor_rules import (
    INTENT_OBSERVATION,
    INTENT_VARIANT,
    STATUS_LABELS,
    RulePackage,
    default_rule_package,
)
from cutting_table_views import VIEW_SCENES, selected_unit_id
from sermon_workshop_data import SERMON_WORKSHOP_KEY

MENTOR_PANEL_TITLE = "Igehirdetési mentor"
MENTOR_BUTTON_LABEL = "Mentor"
MENTOR_MODULE_ID = "fidelity"
MENTOR_VIEWS: tuple[str, ...] = (VIEW_SCENES,)

OPEN_KEY = "ct_mentor_open"
NOTICE_KEY = "ct_mentor_notice"
IDEA_KEY = "ct_mentor_idea"
# D5: részletenként külön, mindig kikapcsolva indul.
ORIGIN_KEY_PREFIX = "ct_mentor_origin_"
VARIANT_KEY = "ct_mentor_variant"
DEMO_KEY = "ct_mentor_demo_choice"
WHOLE_SEGMENT = -1

# Mi nem kerül át soha — az előnézet alján, hogy a lelkész lássa.
NEVER_SENT_NOTE = (
    "Nem kerül át: a saját megjegyzés, a forráshely szövege, a jelenet címe, "
    "jegyzete, nézőpontja és érzékelhető részlete, a próbák feljegyzései és a "
    "többi munkapéldány."
)

_PIECE_LABELS: dict[str, str] = {
    ROLE_PREVIOUS: "Előző részlet",
    ROLE_BEFORE: "Előtte, ugyanebben a részletben",
    ROLE_TARGET: "Erre figyel",
    ROLE_AFTER: "Utána, ugyanebben a részletben",
    ROLE_NEXT: "Következő részlet",
}

_STATUS_CLASS: dict[str, str] = {
    "megtartando": "keep",
    "merlegelendo": "weigh",
    "ellenorizendo": "check",
    "hianyos_forras": "missing",
}

MENTOR_CSS = """
<style>
.st-key-ct_view_row{flex-wrap:nowrap!important;}
.st-key-ct_view_row > div:first-child{flex:1 1 auto;min-width:0;}
div[class*="st-key-ct_mentor_toggle"] .stButton button[kind]{border:1px solid var(--tx-accent)!important;
background:transparent!important;color:var(--tx-primary-deep)!important;border-radius:999px!important;
padding:4px 14px!important;min-height:36px;white-space:nowrap;box-shadow:none!important;}
div[class*="st-key-ct_mentor_toggle"] .stButton button[kind] [data-testid="stIconMaterial"]{color:var(--tx-gold)!important;}
div[class*="st-key-ct_mentor_toggle"] .stButton button[kind]:hover{background:rgba(228,199,141,.16)!important;
border-color:var(--tx-gold)!important;}
div.st-key-ct_mentor_toggle_open .stButton button[kind]{background:rgba(228,199,141,.26)!important;
border-color:var(--tx-gold)!important;}
.st-key-ct_mentor_panel{border-color:var(--tx-accent)!important;border-top:3px solid var(--tx-accent)!important;
background:var(--tx-surface-strong);}
.st-key-ct_mentor_head{flex-wrap:nowrap!important;}
.st-key-ct_mentor_head > div:first-child{flex:1 1 auto;min-width:0;}
.ct-mentor-title{font:600 1.02rem/1.2 var(--tx-serif);color:var(--tx-primary-deep);}
.ct-mentor-q{font:600 0.95rem/1.3 var(--tx-sans);color:var(--tx-text);margin:2px 0 0;}
.ct-mentor-help{font:400 0.8rem/1.4 var(--tx-sans);color:var(--tx-text-muted);margin:2px 0 2px;}
.ct-mentor-demo{display:inline-block;font:600 0.68rem/1 var(--tx-sans);letter-spacing:.05em;text-transform:uppercase;
color:var(--tx-gold);border:1px dashed var(--tx-accent);border-radius:999px;padding:3px 8px;margin-left:8px;vertical-align:2px;}
.ct-mentor-block{font:400 0.84rem/1.45 var(--tx-sans);color:var(--tx-text);background:var(--tx-bg);
border-left:3px solid var(--tx-accent-light);border-radius:6px;padding:7px 10px;margin:2px 0 6px;}
.ct-mentor-preview{font:400 0.86rem/1.5 var(--tx-sans);color:var(--tx-text);}
.ct-mentor-h{font:600 0.68rem/1 var(--tx-sans);letter-spacing:.06em;text-transform:uppercase;
color:var(--tx-text-muted);margin:14px 0 6px;}
.ct-mentor-h:first-child{margin-top:0;}
.ct-mentor-piece{margin:0 0 6px;padding:5px 9px;border-radius:6px;background:var(--tx-bg);border:1px solid var(--tx-border);}
.ct-mentor-piece.is-target{border:1.5px solid var(--tx-accent);background:rgba(228,199,141,.14);}
.ct-mentor-piece .lbl{display:block;font:600 0.68rem/1.2 var(--tx-sans);letter-spacing:.03em;color:var(--tx-text-muted);margin-bottom:2px;}
.ct-mentor-piece .txt{font:400 0.92rem/1.5 var(--tx-serif);}
.ct-mentor-piece .org{font:600 0.66rem/1 var(--tx-sans);color:var(--tx-gold);border:1px solid var(--tx-accent);
border-radius:999px;padding:2px 6px;margin-left:6px;}
.ct-mentor-verse{margin:0 0 4px;font:400 0.9rem/1.5 var(--tx-serif);}
.ct-mentor-verse b{font:600 0.74rem var(--tx-sans);color:var(--tx-gold);margin-right:6px;}
.ct-mentor-never{font:400 0.76rem/1.4 var(--tx-sans);color:var(--tx-text-muted);margin-top:8px;}
.ct-mentor-answer{border:1px solid var(--tx-border);border-radius:var(--tx-radius-md);padding:11px 13px;margin-top:6px;
background:var(--tx-bg);font-family:var(--tx-sans);}
.ct-mentor-answer.keep{border-left:4px solid var(--tx-success);}
.ct-mentor-answer.weigh{border-left:4px solid var(--tx-accent);}
.ct-mentor-answer.check{border-left:4px solid var(--tx-primary);}
.ct-mentor-answer.missing{border-left:4px dashed var(--tx-neutral);}
.ct-mentor-status{display:inline-block;font:700 0.68rem/1 var(--tx-sans);letter-spacing:.06em;text-transform:uppercase;
padding:4px 8px;border-radius:999px;margin-bottom:7px;}
.keep .ct-mentor-status{color:#fff;background:var(--tx-success);}
.weigh .ct-mentor-status{color:var(--tx-primary-deep);background:var(--tx-accent-light);}
.check .ct-mentor-status{color:#fff;background:var(--tx-primary);}
.missing .ct-mentor-status{color:var(--tx-text-muted);background:transparent;border:1px dashed var(--tx-neutral);}
.ct-mentor-obs{font:400 0.95rem/1.55 var(--tx-serif);color:var(--tx-text);margin:0 0 6px;}
.ct-mentor-row{font:400 0.88rem/1.5 var(--tx-sans);color:var(--tx-text);margin:4px 0 0;}
.ct-mentor-row b{font-weight:600;color:var(--tx-primary-deep);}
.ct-mentor-variant{font:italic 400 0.94rem/1.55 var(--tx-serif);border-left:3px solid var(--tx-accent-light);
padding:2px 0 2px 10px;margin:6px 0 2px;}
.ct-mentor-src{font:600 0.7rem/1 var(--tx-sans);color:var(--tx-gold);border:1px solid var(--tx-accent);border-radius:999px;
padding:3px 7px;margin-right:4px;white-space:nowrap;}
.ct-mentor-meta{font:400 0.74rem/1.4 var(--tx-sans);color:var(--tx-text-muted);margin-top:8px;}
.ct-mentor-old{font:500 0.8rem/1.4 var(--tx-sans);color:var(--tx-gold);margin:2px 0 4px;}
@media (max-width:640px){
.st-key-ct_view_row{flex-direction:column!important;align-items:stretch!important;gap:8px!important;}
.st-key-ct_view_row > div{width:100%!important;max-width:100%!important;}
div[class*="st-key-ct_mentor_toggle"],div[class*="st-key-ct_mentor_toggle"] .stButton,
div[class*="st-key-ct_mentor_toggle"] .stButton > div{width:100%!important;max-width:100%!important;}
div[class*="st-key-ct_mentor_toggle"] .stButton button[kind]{width:100%!important;}
}
</style>
"""


# ---------------------------------------------------------------------------
# Elérhetőség
# ---------------------------------------------------------------------------


def _package() -> RulePackage:
    return default_rule_package()


GenerateFn = Callable[..., Any]


def _mode_for(config: MentorConfig, generate_fn: GenerateFn | None) -> str:
    """A ténylegesen használható üzemmód. Élő mód csak ismert modellel és
    átadott hívófüggvénnyel; különben kikapcsolt (nem esik vissza bemutatóra,
    hogy élesben ne jelenjen meg mintaválasz)."""
    if config.mode == MENTOR_MODE_LIVE:
        return MENTOR_MODE_LIVE if config.live_ready and callable(generate_fn) else MENTOR_MODE_OFF
    return config.mode


def mentor_enabled(generate_fn: GenerateFn | None = None) -> bool:
    """Üzemeltetői kapcsoló (D9) és használható szabálycsomag."""
    if _mode_for(mentor_config(), generate_fn) == MENTOR_MODE_OFF:
        return False
    package = _package()
    return package.usable and package.module(MENTOR_MODULE_ID) is not None


def mentor_available_in(view: str, generate_fn: GenerateFn | None = None) -> bool:
    return view in MENTOR_VIEWS and mentor_enabled(generate_fn)


def _toggle_open() -> None:
    st.session_state[OPEN_KEY] = not st.session_state.get(OPEN_KEY, False)


def render_mentor_toggle() -> None:
    """A nézetválasztó sorának jobb oldali gombja."""
    is_open = bool(st.session_state.get(OPEN_KEY))
    st.button(
        MENTOR_BUTTON_LABEL,
        key="ct_mentor_toggle_open" if is_open else "ct_mentor_toggle",
        icon=":material/school:",
        on_click=_toggle_open,
    )


# ---------------------------------------------------------------------------
# A kérés összeállítása a panel állapotából
# ---------------------------------------------------------------------------


def _main_idea() -> str:
    sw = st.session_state.get(SERMON_WORKSHOP_KEY)
    return str(sw.get("sermon_main_idea") or "").strip() if isinstance(sw, dict) else ""


def _snippet(text: str, words: int = 8) -> str:
    parts = str(text or "").split()
    return " ".join(parts[:words]) + ("…" if len(parts) > words else "")


def _target_options(copy: Mapping[str, Any], unit_id: str) -> list[tuple[str, str]]:
    options: list[tuple[str, str]] = []
    for s_index, scene in enumerate(scenes_for_unit(copy, unit_id), start=1):
        for g_index, segment in enumerate(segments_for_scene(copy, scene["id"]), start=1):
            text = str(segment.get("text") or "").strip()
            label = f"{s_index}. jelenet · {g_index}. részlet"
            label += f" — „{_snippet(text)}”" if text else " — (még üres)"
            options.append((str(segment["id"]), label))
    return options


def _sanitize(key: str, allowed: Any, default: Any) -> None:
    value = st.session_state.get(key)
    if isinstance(value, list):
        clean = [v for v in value if v in allowed]
        if clean != value:
            st.session_state[key] = clean
    elif key in st.session_state and value not in allowed:
        st.session_state[key] = default


def _options(target_id: str, *, verse_numbers: tuple[int, ...] | None) -> RequestOptions:
    state = st.session_state
    sentence = state.get(f"ct_mentor_sentence_{target_id}")
    if not isinstance(sentence, int) or sentence < 0:
        sentence = None
    return RequestOptions(
        question_id="scripture_fidelity",
        intent=INTENT_VARIANT if state.get(VARIANT_KEY) else INTENT_OBSERVATION,
        sentence_index=sentence,
        include_previous=state.get(f"ct_mentor_prev_{target_id}"),
        include_next=state.get(f"ct_mentor_next_{target_id}"),
        include_main_idea=bool(state.get(IDEA_KEY, True)),
        include_origin=bool(state.get(ORIGIN_KEY_PREFIX + target_id, False)),
        verse_numbers=verse_numbers,
    )


def current_request(copy: Mapping[str, Any], target_id: str) -> tuple[MentorRequest, MentorRequest]:
    """(előválasztott, tényleges) kérés. Az előválasztott adja a hiányzó
    versek helyi jelzését és a versválasztó kezdőértékét."""
    package = _package()
    bible = bible_input_from_snapshot(get_bible_text_snapshot(st.session_state))
    common = dict(module_id=MENTOR_MODULE_ID, view=VIEW_SCENES, copy=copy, target_id=target_id, bible=bible,
                  main_idea=_main_idea())
    auto = build_request(package, options=_options(target_id, verse_numbers=None), **common)
    chosen = st.session_state.get(f"ct_mentor_verses_{target_id}")
    auto_numbers = [v.number for v in auto.verses]
    if isinstance(chosen, list) and sorted(chosen) != auto_numbers:
        actual = build_request(package, options=_options(target_id, verse_numbers=tuple(chosen)), **common)
        return auto, actual
    return auto, auto


# ---------------------------------------------------------------------------
# Kirajzolás
# ---------------------------------------------------------------------------


def _preview_summary(request: MentorRequest) -> str:
    parts = [f"{len(request.pieces)} szövegrész" if request.pieces else "nincs szöveg"]
    parts.append(f"{len(request.verses)} vers" if request.verses else "nincs vers")
    if request.main_idea:
        parts.append("fő gondolat")
    if request.origin_included:
        parts.append("eredet")
    return "Ezt kapja meg a mentor · " + " · ".join(parts) + f" · kb. {request.sent_word_count} szó"


def preview_html(request: MentorRequest) -> str:
    """Pontosan az, ami a kérésben átmegy — belső azonosítók nélkül."""
    rows = ['<div class="ct-mentor-h">Elhangzó szöveg</div>']
    for piece in request.pieces:
        cls = "ct-mentor-piece is-target" if piece.role == ROLE_TARGET else "ct-mentor-piece"
        origin = f'<span class="org">{escape(piece.origin_label)}</span>' if piece.origin_label else ""
        rows.append(
            f'<div class="{cls}"><span class="lbl">{escape(_PIECE_LABELS.get(piece.role, ""))}{origin}</span>'
            f'<span class="txt">{escape(piece.text)}</span></div>'
        )
    authorial = []
    if request.main_idea:
        authorial.append(f"<div class=\"ct-mentor-row\"><b>Fő gondolat:</b> {escape(request.main_idea)}</div>")
    if request.unit_passage:
        authorial.append(
            f"<div class=\"ct-mentor-row\"><b>A vázlatpont igehelye:</b> {escape(request.unit_passage)}</div>"
        )
    if authorial:
        rows.append('<div class="ct-mentor-h">Szerzői adatok · nem hangzanak el</div>' + "".join(authorial))
    if request.verses:
        translation = escape(request.translation_label or "fordítás megnevezése nélkül")
        rows.append(f'<div class="ct-mentor-h">Bibliai szöveg · {translation}</div>')
        rows.extend(
            f'<div class="ct-mentor-verse"><b>{escape(v.label)}</b>{escape(v.text)}</div>' for v in request.verses
        )
    rows.append(f'<div class="ct-mentor-never">{escape(NEVER_SENT_NOTE)}</div>')
    return f'<div class="ct-mentor-preview">{"".join(rows)}</div>'


def answer_html(answer: Any, request: MentorRequest, *, earlier: bool = False) -> str:
    cls = _STATUS_CLASS.get(answer.status, "check")
    rows = []
    if earlier:
        rows.append(
            '<div class="ct-mentor-old">A részlet vagy az átadott környezet azóta változott: '
            "ez a válasz a korábbi állapotra vonatkozik.</div>"
        )
    rows.append(f'<span class="ct-mentor-status">{escape(STATUS_LABELS.get(answer.status, answer.status))}</span>')
    rows.append(f'<p class="ct-mentor-obs">{escape(answer.observation)}</p>')
    if answer.question:
        rows.append(f'<div class="ct-mentor-row"><b>Kérdés:</b> {escape(answer.question)}</div>')
    if answer.trial:
        rows.append(f'<div class="ct-mentor-row"><b>Próba:</b> {escape(answer.trial)}</div>')
    if answer.variant:
        rows.append(
            '<div class="ct-mentor-row"><b>Lehetséges változat</b> · a munkapéldányba magától nem kerül be</div>'
            f'<div class="ct-mentor-variant">{escape(answer.variant)}</div>'
        )
    sources = "".join(f'<span class="ct-mentor-src">{escape(s.label)}</span>' for s in answer.sources)
    meta = f"Forrás: {sources}" if sources else "Forrás: nincs megjelölhető vers"
    rows.append(f'<div class="ct-mentor-meta">{meta}</div>')
    return f'<div class="ct-mentor-answer {cls}" role="status">{"".join(rows)}</div>'


def _render_sentence_picker(auto: MentorRequest, target_id: str) -> None:
    """D1: egyetlen mondatra szűkítés — csak ha a részlet több mondatból áll."""
    if len(auto.sentences) <= 1:
        return
    key = f"ct_mentor_sentence_{target_id}"
    choices: list[int] = [WHOLE_SEGMENT, *range(len(auto.sentences))]
    if key not in st.session_state:
        st.session_state[key] = WHOLE_SEGMENT
    _sanitize(key, choices, WHOLE_SEGMENT)
    st.selectbox(
        "Mire figyeljen?",
        choices,
        key=key,
        format_func=lambda i: "Az egész részletre"
        if i == WHOLE_SEGMENT
        else f"{i + 1}. mondat — „{_snippet(auto.sentences[i], 6)}”",
    )


def _render_verse_picker(auto: MentorRequest, target_id: str) -> None:
    """Versválasztó, előválasztással — csak ha van betöltött versszöveg."""
    if auto.verse_options:
        key = f"ct_mentor_verses_{target_id}"
        numbers = [o.number for o in auto.verse_options]
        labels = {o.number: o.label for o in auto.verse_options}
        if key not in st.session_state:
            st.session_state[key] = [v.number for v in auto.verses]
        _sanitize(key, numbers, [])
        st.multiselect(
            "Versek, amelyekkel összeveti",
            numbers,
            key=key,
            format_func=lambda n: labels.get(n, str(n)),
            placeholder="Válaszd ki a verseket",
            help="Előválasztás a részlet forráshelye vagy a vázlatpont igehelye alapján. "
            "Csak a kiválasztott versek kerülnek át.",
        )
        if auto.missing_preselected:
            st.caption(
                "Nincs a betöltött igeszakaszban: " + ", ".join(auto.missing_preselected) + ". "
                "A mentor csak a fenti versekkel tud összevetni."
            )


def _render_preview(request: MentorRequest, target_id: str) -> None:
    with st.expander(_preview_summary(request), expanded=False, icon=":material/visibility:", key="ct_mentor_exp"):
        with st.container(horizontal=True, gap="small", key="ct_mentor_switches"):
            prev, nxt = request.previous, request.next
            for key, info, label in (
                (f"ct_mentor_prev_{target_id}", prev, "Előző részlet"),
                (f"ct_mentor_next_{target_id}", nxt, "Következő részlet"),
            ):
                if key not in st.session_state:
                    st.session_state[key] = info.default_included
                st.checkbox(
                    label,
                    key=key,
                    disabled=not info.available,
                    help=None
                    if not info.available or info.default_included
                    else f"{info.words} szó, hosszabb {NEIGHBOR_DEFAULT_MAX_WORDS}-nál, ezért alapból kimarad.",
                )
            if request.main_idea_available:
                if IDEA_KEY not in st.session_state:
                    st.session_state[IDEA_KEY] = True
                st.checkbox("Fő gondolat", key=IDEA_KEY)
            if request.origin_available:
                origin_key = ORIGIN_KEY_PREFIX + target_id
                if origin_key not in st.session_state:
                    st.session_state[origin_key] = False
                st.checkbox(
                    "Eredet kategóriája",
                    key=origin_key,
                    help="Csak a kategória (pl. Bibliai, Következtetés) megy át, "
                    "a forráshely szövege és a megjegyzéseid nem.",
                )
        if request.pieces:
            st.markdown(preview_html(request), unsafe_allow_html=True)


def _ask(
    request: MentorRequest,
    choice: str,
    *,
    mode: str = MENTOR_MODE_DEMO,
    config: MentorConfig | None = None,
    generate_fn: GenerateFn | None = None,
) -> None:
    if mode == MENTOR_MODE_LIVE and config is not None and generate_fn is not None:
        caller = LiveMentorCaller(generate_fn, config)
        with st.spinner("A mentor olvassa a részletet…"):
            outcome = ask_mentor(_package(), request, caller)
        if caller.last_usage is not None:
            record_usage(st.session_state, caller.last_usage)
    else:
        outcome = ask_mentor(_package(), request, demo_generate_fn(request, choice))
    notices = st.session_state.get(NOTICE_KEY)
    notices = dict(notices) if isinstance(notices, dict) else {}
    notices.pop(request.target_segment_id, None)
    if outcome.ok:
        store_answer(st.session_state, outcome)
    elif outcome.message:
        notices[request.target_segment_id] = outcome.message
    st.session_state[NOTICE_KEY] = notices


def _render_answer(request: MentorRequest) -> None:
    notices = st.session_state.get(NOTICE_KEY)
    notice = notices.get(request.target_segment_id) if isinstance(notices, dict) else None
    if notice:
        st.markdown(f'<div class="ct-mentor-block" role="alert">{escape(notice)}</div>', unsafe_allow_html=True)
        return
    answer, relation = visible_answer(st.session_state, request)
    if answer is not None:
        st.markdown(answer_html(answer, request, earlier=relation == STALENESS_TEXT_CHANGED), unsafe_allow_html=True)


def usage_html(record: Mapping[str, Any]) -> str:
    """Üzemeltetői mérési sor (``show_usage``): csak számok."""
    seconds = f"{int(record.get('latency_ms') or 0) / 1000:.1f}".replace(".", ",")

    def _n(name: str) -> str:
        return f"{int(record.get(name) or 0):,}".replace(",", " ")

    return (
        '<div class="ct-mentor-meta ct-mentor-usage">Mérés · '
        f"{escape(str(record.get('model') or ''))} · {escape(str(record.get('thinking') or ''))} · "
        f"be {_n('prompt_tokens')} · ki {_n('output_tokens')} · gondolkodás {_n('thoughts_tokens')} · "
        f"össz {_n('total_tokens')} · {seconds} mp · {escape(str(record.get('status') or ''))}</div>"
    )


def _render_usage(config: MentorConfig) -> None:
    if not config.show_usage:
        return
    log = st.session_state.get(USAGE_LOG_KEY)
    if isinstance(log, list) and log and isinstance(log[-1], Mapping):
        st.markdown(usage_html(log[-1]), unsafe_allow_html=True)


def render_mentor_panel(copy: Mapping[str, Any], generate_fn: GenerateFn | None = None) -> None:
    """A helyben lenyíló panel — csak ha nyitva van és a nézet engedi."""
    if not st.session_state.get(OPEN_KEY):
        return
    config = mentor_config()
    mode = _mode_for(config, generate_fn)
    if mode == MENTOR_MODE_OFF:
        return
    package = _package()
    module = package.module(MENTOR_MODULE_ID)
    question = module.question("scripture_fidelity") if module else None
    if question is None:
        return
    with st.container(border=True, key="ct_mentor_panel"):
        with st.container(horizontal=True, vertical_alignment="center", key="ct_mentor_head"):
            badge = '<span class="ct-mentor-demo">Bemutató</span>' if mode == MENTOR_MODE_DEMO else ""
            st.markdown(f'<div class="ct-mentor-title">{MENTOR_PANEL_TITLE}{badge}</div>', unsafe_allow_html=True)
            st.button("Bezárás", key="ct_mentor_close", icon=":material/close:", type="tertiary", on_click=_toggle_open)
        st.markdown(
            f'<div class="ct-mentor-q">{escape(question.label)}</div>'
            f'<div class="ct-mentor-help">{escape(question.help)} Nem írja át a szöveget, és nem dönt helyetted.</div>',
            unsafe_allow_html=True,
        )

        unit_id = selected_unit_id(copy)
        options = _target_options(copy, unit_id)
        if not options:
            st.markdown(
                '<div class="ct-mentor-block">Ennél a vázlatpontnál még nincs részlet. '
                "Írj egyet a jelenetbe, és utána kérdezheted a mentort.</div>",
                unsafe_allow_html=True,
            )
            return
        ids = [o[0] for o in options]
        labels = dict(options)
        target_key = f"ct_mentor_target_{unit_id}"
        _sanitize(target_key, ids, ids[0])
        pick, focus = st.columns([3, 2], gap="small")
        with pick:
            target_id = st.selectbox("Melyik részletet nézzük?", ids, key=target_key, format_func=labels.get)
        auto, _request = current_request(copy, target_id)
        with focus:
            _render_sentence_picker(auto, target_id)
        _render_verse_picker(auto, target_id)
        auto, request = current_request(copy, target_id)
        if request.block:
            st.markdown(f'<div class="ct-mentor-block">{escape(request.block.message)}</div>', unsafe_allow_html=True)
        _render_preview(request, target_id)

        st.checkbox(
            "Kérek egy legfeljebb kétmondatos változatot is",
            key=VARIANT_KEY,
            help="A változat csak javaslat: a munkapéldányba magától nem kerül be.",
        )
        with st.container(horizontal=True, vertical_alignment="bottom", gap="small", key="ct_mentor_actions"):
            choice = DEMO_CHOICES[0]
            if mode == MENTOR_MODE_DEMO:
                if DEMO_KEY not in st.session_state:
                    st.session_state[DEMO_KEY] = DEMO_CHOICES[0]
                choice = st.selectbox(
                    "Bemutató válasz",
                    DEMO_CHOICES,
                    key=DEMO_KEY,
                    format_func=DEMO_CHOICE_LABELS.get,
                    help="Bemutató mód: nincs MI-hívás, a válasz előre megírt minta, "
                    "de ugyanazon az ellenőrzésen megy át, mint az élő válasz.",
                )
            asked = st.button(
                "Kérdezem a mentort",
                key="ct_mentor_ask",
                type="primary",
                icon=":material/send:",
                disabled=request.block is not None,
            )
        if asked:
            # Egy kattintás = legfeljebb egy hívás; a motor és az illesztő sem ismétel.
            _ask(request, choice, mode=mode, config=config, generate_fn=generate_fn)
        _render_answer(request)
        _render_usage(config)


__all__ = [
    "MENTOR_BUTTON_LABEL",
    "MENTOR_CSS",
    "MENTOR_PANEL_TITLE",
    "MENTOR_VIEWS",
    "NEVER_SENT_NOTE",
    "OPEN_KEY",
    "answer_html",
    "current_request",
    "mentor_available_in",
    "mentor_enabled",
    "preview_html",
    "render_mentor_panel",
    "render_mentor_toggle",
    "usage_html",
]
