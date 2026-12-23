"""Vágóasztal — az egységes homiletikai Mentor panelje.

Mind a négy nézetben ugyanaz az egy „Mentor” gomb (üzemeltetői
bekapcsolás után, D9), amely helyben lenyíló panelt nyit. A panelnek
nincs saját választója: azt nézi, ami a lelkész előtt van.

- Jelenetek: a kártyasoron kijelölt vázlatpont;
- Történetív: a teljes elmondandó szöveg;
- Képrács: a kiemelt motívum;
- Halláspróba: pontosan az éppen látható szöveg.

A megnyitás helyi művelet. Az összecsukott előnézet szó szerint azt
mutatja, ami átmegy; adat csak a „Kérdezem” gombra indul. Bemutató módban
(``demo``) előre megírt minta válaszol; élő módban (``live``) a shelltől
kapott ``generate_fn`` az ``LiveMentorCaller`` illesztőn át.

A munkapéldányba semmit nem ír; minden állapota ``ct_mentor_`` előtagú
munkamenet-kulcs, így a meglévő projektváltási törlés viszi.
"""

from __future__ import annotations

from html import escape
from typing import Any, Callable, Mapping

import streamlit as st

from bible_text_ui import get_bible_text_snapshot
from cutting_table_data import scenes_for_unit
from cutting_table_mentor_access import may_use, reserve_for, uses_own_key
from cutting_table_mentor_context import (
    STALENESS_TEXT_CHANGED,
    MentorRequest,
    MentorSubject,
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
from cutting_table_mentor_demo import DEMO_DEFAULT, demo_generate_fn
from cutting_table_mentor_engine import ask_mentor, store_answer, visible_answer
from cutting_table_mentor_live import USAGE_LOG_KEY, LiveMentorCaller, record_usage
from cutting_table_mentor_rules import STATUS_LABELS, RulePackage, default_rule_package
from cutting_table_views import (
    VIEW_ARC,
    VIEW_GRID,
    VIEW_REHEARSAL,
    VIEW_SCENES,
    focused_motif_id,
    hidden_image_ids,
    rehearsal_scene_id,
    selected_unit_id,
)
from sermon_workshop_data import SERMON_WORKSHOP_KEY

MENTOR_PANEL_TITLE = "Homiletikai mentor"
MENTOR_BUTTON_LABEL = "Mentor"
ASK_LABEL = "Kérdezem"

OPEN_KEY = "ct_mentor_open"
NOTICE_KEY = "ct_mentor_notice"
DEMO_KEY = "ct_mentor_demo_choice"  # csak tesztekhez, felület nincs hozzá

# Mi nem kerül át soha — az előnézet alján, hogy a lelkész lássa.
NEVER_SENT_NOTE = (
    "Nem kerül át: a megjegyzéseid, a forráshelyek, az eredetjelölés, a munkacímek, a kulcsmondat, "
    "a jelenetek jegyzete, nézőpontja és érzékelhető részlete, a motívumok leírása, "
    "a próbák feljegyzései és a többi munkapéldány."
)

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
.ct-mentor-scope{font:400 0.88rem/1.45 var(--tx-sans);color:var(--tx-text);margin:0 0 14px;}
.ct-mentor-scope span{color:var(--tx-text-muted);}
.ct-mentor-demo{display:inline-block;font:600 0.68rem/1 var(--tx-sans);letter-spacing:.05em;text-transform:uppercase;
color:var(--tx-gold);border:1px dashed var(--tx-accent);border-radius:999px;padding:3px 8px;margin-left:8px;vertical-align:2px;}
.ct-mentor-block{font:400 0.84rem/1.45 var(--tx-sans);color:var(--tx-text);background:var(--tx-bg);
border-left:3px solid var(--tx-accent-light);border-radius:6px;padding:7px 10px;margin:2px 0 6px;}
.ct-mentor-preview{font:400 0.86rem/1.5 var(--tx-sans);color:var(--tx-text);}
.ct-mentor-h{font:600 0.68rem/1 var(--tx-sans);letter-spacing:.06em;text-transform:uppercase;
color:var(--tx-text-muted);margin:14px 0 6px;}
.ct-mentor-h:first-child{margin-top:0;}
.ct-mentor-piece{margin:0 0 6px;padding:5px 9px;border-radius:6px;background:var(--tx-bg);border:1px solid var(--tx-border);}
.ct-mentor-piece .lbl{display:block;font:600 0.68rem/1.2 var(--tx-sans);letter-spacing:.03em;color:var(--tx-text-muted);margin-bottom:2px;}
.ct-mentor-piece .txt{font:400 0.92rem/1.5 var(--tx-serif);}
.ct-mentor-verse{margin:0 0 4px;font:400 0.9rem/1.5 var(--tx-serif);}
.ct-mentor-verse b{font:600 0.74rem var(--tx-sans);color:var(--tx-gold);margin-right:6px;}
.ct-mentor-never{font:400 0.76rem/1.4 var(--tx-sans);color:var(--tx-text-muted);margin-top:8px;}
.ct-mentor-answer{border:1px solid var(--tx-border);border-radius:var(--tx-radius-md);padding:11px 13px;margin:6px 0 16px;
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
.ct-mentor-about{font:400 0.78rem/1.4 var(--tx-sans);color:var(--tx-text-muted);margin:0 0 6px;}
.ct-mentor-about i{font-family:var(--tx-serif);}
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
    """Üzemeltetői kapcsoló (D9), jogosult felhasználó és használható szabálycsomag."""
    mode = _mode_for(mentor_config(), generate_fn)
    if mode == MENTOR_MODE_OFF or not may_use(mode):
        return False
    return _package().usable


def mentor_available_in(view: str, generate_fn: GenerateFn | None = None) -> bool:
    return mentor_enabled(generate_fn) and _package().for_view(view) is not None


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


def _quoted(text: str) -> str:
    """Rövid idézet; a már idézőjellel kezdődő részlet nem kap újabbat."""
    short = _snippet(text)
    return short if short.startswith(("„", "»", '"')) else f"„{short}”"


def current_subject(copy: Mapping[str, Any], view: str) -> MentorSubject:
    """Amit a lelkész most lát: a nézetek meglévő állapotából, külön
    választó nélkül. Egyetlen motívumnál a kiemelés sem szükséges."""
    if view == VIEW_SCENES:
        return MentorSubject(unit_id=selected_unit_id(copy))
    if view == VIEW_GRID:
        motifs = copy.get("motifs", [])
        return MentorSubject(motif_id=focused_motif_id(copy) or (motifs[0]["id"] if len(motifs) == 1 else ""))
    if view == VIEW_REHEARSAL:
        return MentorSubject(scene_id=rehearsal_scene_id(copy), hidden_ids=frozenset(hidden_image_ids()))
    return MentorSubject()


def current_request(copy: Mapping[str, Any], view: str) -> MentorRequest:
    return build_request(
        _package(),
        view=view,
        subject=current_subject(copy, view),
        copy=copy,
        bible=bible_input_from_snapshot(get_bible_text_snapshot(st.session_state)),
        main_idea=_main_idea(),
    )


# ---------------------------------------------------------------------------
# Kirajzolás
# ---------------------------------------------------------------------------


def _scope_label(copy: Mapping[str, Any], view: str) -> str:
    """Mit néz most a Mentor — a lelkész szavaival."""
    subject = current_subject(copy, view)
    if view == VIEW_SCENES:
        number = next((i for i, u in enumerate(copy.get("units", []), start=1) if u["id"] == subject.unit_id), 0)
        return f"{_article(number)} {number}. vázlatpont szövegét nézi" if number else "a kijelölt vázlatpontot nézi"
    if view == VIEW_ARC:
        return "a teljes beszéd ívét nézi"
    if view == VIEW_GRID:
        name = next((m["name"] for m in copy.get("motifs", []) if m["id"] == subject.motif_id), "")
        return f"a „{name}” motívum útját nézi" if name else "egy kiemelt motívum útját nézi"
    if subject.scene_id:
        for number, unit in enumerate(copy.get("units", []), start=1):
            for index, scene in enumerate(scenes_for_unit(copy, unit["id"]), start=1):
                if scene["id"] == subject.scene_id:
                    return f"{_article(number)} {number}. vázlatpont {index}. jelenetét nézi, ahogyan most látszik"
    return "a próba látható szövegét nézi"


def _article(number: int) -> str:
    return "az" if number in (1, 5) else "a"  # legfeljebb 40 vázlatpont van


def _verse_range(request: MentorRequest) -> str:
    """„2Sám 12,1–13”; kihagyásnál „Zsolt 119,1–3. 105”."""
    groups: list[list[int]] = []
    for number in (v.number for v in request.verses):
        if groups and number == groups[-1][1] + 1:
            groups[-1][1] = number
        else:
            groups.append([number, number])
    spans = [f"{a}–{b}" if a != b else str(a) for a, b in groups]
    head = request.verses[0].label
    return head[: len(head) - len(str(groups[0][0]))] + ". ".join(spans) if head.endswith(str(groups[0][0])) else head


def scope_html(copy: Mapping[str, Any], view: str, request: MentorRequest) -> str:
    """Egy sor: mit néz, és mely versek vannak nála."""
    if request.verses:
        bible = f"Bibliai szöveg: {_verse_range(request)} ({request.translation_label})."
        if request.missing_references:
            bible += f" Nincs a betöltött szakaszban: {'; '.join(request.missing_references)}."
    elif request.bible_note:
        bible = f"{request.bible_note} A szöveghűséget most nem tudja megnézni."
    else:
        bible = ""
    return (
        f'<div class="ct-mentor-scope">Most {escape(_scope_label(copy, view))}. '
        f"<span>{escape(bible)}</span></div>"
    )


def _preview_summary(request: MentorRequest) -> str:
    verses = f"{len(request.verses)} vers" if request.verses else "nincs vers"
    return f"Ezt kapja meg a mentor · {len(request.pieces)} részlet · {verses} · kb. {request.sent_word_count} szó"


def preview_html(request: MentorRequest) -> str:
    """Pontosan az, ami a kérésben átmegy — ugyanazokból a sorokból, mint
    a prompt (``build_prompt``), a kérésen belüli ``r1``/``v1`` jelek nélkül."""
    rows = ['<div class="ct-mentor-h">Elhangzó szöveg</div>']
    rows.extend(
        f'<div class="ct-mentor-piece"><span class="lbl">{escape(p.place)}</span>'
        f'<span class="txt">{escape(p.text)}</span></div>'
        for p in request.pieces
    )
    if request.author_lines:
        rows.append('<div class="ct-mentor-h">Szerzői adatok · nem hangzanak el</div>')
        rows.extend(f'<div class="ct-mentor-row">{escape(line)}</div>' for line in request.author_lines)
    if request.verses:
        rows.append(f'<div class="ct-mentor-h">Bibliai szöveg</div><div class="ct-mentor-row">{escape(request.bible_heading)}</div>')
        rows.extend(
            f'<div class="ct-mentor-verse"><b>{escape(v.label)}</b>{escape(v.text)}</div>' for v in request.verses
        )
    rows.append(f'<div class="ct-mentor-never">{escape(NEVER_SENT_NOTE)}</div>')
    return f'<div class="ct-mentor-preview">{"".join(rows)}</div>'


def destination_html(state: Mapping[str, Any]) -> str:
    """Élő módban, a „Kérdezem” előtt mindig látszik: hová megy a szöveg."""
    text = "A „Kérdezem” gombra a szövegedből csak az előnézetben látható rész megy át a Google Gemini szolgáltatásnak."
    if uses_own_key(state):
        text += " Saját kulcsnál a Google a kulcsodhoz tartozó feltételek szerint kezeli."
    return f'<div class="ct-mentor-never">{escape(text)}</div>'


def answer_html(answer: Any, request: MentorRequest, *, earlier: bool = False) -> str:
    cls = _STATUS_CLASS.get(answer.status, "check")
    rows = []
    if earlier:
        rows.append(
            '<div class="ct-mentor-old">A szöveg vagy a jelölés azóta változott: '
            "ez a válasz a korábbi állapotra vonatkozik.</div>"
        )
    rows.append(f'<span class="ct-mentor-status">{escape(STATUS_LABELS.get(answer.status, answer.status))}</span>')
    rows.append(
        f'<div class="ct-mentor-about">{escape(answer.target.place)} · <i>{escape(_quoted(answer.target.text))}</i></div>'
    )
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
    if answer.sources:
        sources = "".join(f'<span class="ct-mentor-src">{escape(s.label)}</span>' for s in answer.sources)
        rows.append(f'<div class="ct-mentor-meta">Forrás: {sources}</div>')
    return f'<div class="ct-mentor-answer {cls}" role="status">{"".join(rows)}</div>'


def _ask(
    request: MentorRequest,
    *,
    mode: str = MENTOR_MODE_DEMO,
    config: MentorConfig | None = None,
    generate_fn: GenerateFn | None = None,
) -> None:
    if mode == MENTOR_MODE_LIVE and config is not None and generate_fn is not None:
        caller = LiveMentorCaller(generate_fn, config, reserve=lambda: reserve_for(config, st.session_state))
        with st.spinner("A mentor olvassa a szöveget…"):
            outcome = ask_mentor(_package(), request, caller)
        if caller.last_usage is not None:
            record_usage(st.session_state, caller.last_usage)
    else:
        choice = st.session_state.get(DEMO_KEY, DEMO_DEFAULT)
        outcome = ask_mentor(_package(), request, demo_generate_fn(request, choice))
    notices = st.session_state.get(NOTICE_KEY)
    notices = dict(notices) if isinstance(notices, dict) else {}
    notices.pop(request.subject_id, None)
    if outcome.ok:
        store_answer(st.session_state, outcome)
    elif outcome.message:
        notices[request.subject_id] = outcome.message
    st.session_state[NOTICE_KEY] = notices


def _render_answer(request: MentorRequest) -> None:
    notices = st.session_state.get(NOTICE_KEY)
    notice = notices.get(request.subject_id) if isinstance(notices, dict) else None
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


def render_mentor_panel(copy: Mapping[str, Any], view: str, generate_fn: GenerateFn | None = None) -> None:
    """A helyben lenyíló panel: mit néz → előnézet → Kérdezem → egy visszajelzés."""
    if not st.session_state.get(OPEN_KEY) or not mentor_available_in(view, generate_fn):
        return
    config = mentor_config()
    mode = _mode_for(config, generate_fn)
    request = current_request(copy, view)
    with st.container(border=True, key="ct_mentor_panel"):
        with st.container(horizontal=True, vertical_alignment="center", key="ct_mentor_head"):
            badge = '<span class="ct-mentor-demo">Bemutató</span>' if mode == MENTOR_MODE_DEMO else ""
            st.markdown(f'<div class="ct-mentor-title">{MENTOR_PANEL_TITLE}{badge}</div>', unsafe_allow_html=True)
            st.button("Bezárás", key="ct_mentor_close", icon=":material/close:", type="tertiary", on_click=_toggle_open)
        if request.block:
            st.markdown(f'<div class="ct-mentor-block">{escape(request.block.message)}</div>', unsafe_allow_html=True)
            return
        st.markdown(scope_html(copy, view, request), unsafe_allow_html=True)
        with st.expander(_preview_summary(request), expanded=False, icon=":material/visibility:", key="ct_mentor_exp"):
            st.markdown(preview_html(request), unsafe_allow_html=True)
        if mode == MENTOR_MODE_LIVE:
            st.markdown(destination_html(st.session_state), unsafe_allow_html=True)
        if st.button(ASK_LABEL, key="ct_mentor_ask", type="primary", icon=":material/send:"):
            # Egy kattintás = legfeljebb egy hívás; a motor és az illesztő sem ismétel.
            _ask(request, mode=mode, config=config, generate_fn=generate_fn)
        _render_answer(request)
        _render_usage(config)


__all__ = [
    "ASK_LABEL",
    "MENTOR_BUTTON_LABEL",
    "MENTOR_CSS",
    "MENTOR_PANEL_TITLE",
    "NEVER_SENT_NOTE",
    "OPEN_KEY",
    "answer_html",
    "current_request",
    "current_subject",
    "mentor_available_in",
    "mentor_enabled",
    "preview_html",
    "render_mentor_panel",
    "render_mentor_toggle",
    "scope_html",
    "usage_html",
]
