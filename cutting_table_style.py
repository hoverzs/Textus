"""Vágóasztal — stílus és csak olvasó HTML-részek.

Kártyatartalom, a szerkesztő mezői, az Áttekintés rajzai (arányos sáv,
dramaturgiai görbe, idővonal, motívumrács és motívumút) és a Halláspróba
olvasónézete.

Minden felhasználói szöveg `html.escape`-en megy át; a markup egyetlen
blokkban, üres sor nélkül épül, hogy a Markdown-feldolgozás ne nyúljon bele.
A színek és betűk a Textus meglévő `--tx-*` tokenjeit használják.

A kártyák és a nézetválasztó a Streamlit kulcsos konténereinek
(`.st-key-…`) szerkezetére támaszkodó CSS-t használnak. Streamlit 1.58
alatt kipróbálva; verziófrissítéskor a `tests/test_cutting_table_views.py`
szerkezeti tesztjei és egy böngészős ellenőrzés szükséges.
"""

from __future__ import annotations

from html import escape
from typing import Any, Iterable, Mapping

from cutting_table_data import (
    MOTIF_DEVELOPMENT_LABELS,
    card_title,
    motif_track,
    ordered_segments,
    scene_role_label,
    scenes_for_unit,
    segments_for_scene,
    unit_thought,
    word_count,
)

# Hangos felolvasás átlagos tempója — csak tájékoztató becslés.
WORDS_PER_MINUTE = 110

# Olvasónézet betűméret-fokozatai (Halláspróba).
READING_SIZES: dict[str, str] = {
    "s": "Kisebb",
    "m": "Normál",
    "l": "Nagyobb",
    "xl": "Legnagyobb",
}

CUTTING_TABLE_CSS = """
<style>
/* --- ötletdoboz ----------------------------------------------------------- */
.st-key-ct_idea_box{padding:16px 20px 14px!important;border-radius:var(--tx-radius-md);gap:10px!important;
background:linear-gradient(180deg,rgba(228,199,141,.2),rgba(228,199,141,.07));border:1px solid rgba(177,138,80,.32);}
.st-key-ct_idea_head{justify-content:space-between!important;flex-wrap:nowrap!important;}
.st-key-ct_idea_box [data-testid="stMarkdownContainer"]{margin-bottom:0!important;}
.ct-idea-eyebrow{font:600 0.86rem/1.3 var(--tx-sans);color:var(--tx-gold);}
.st-key-ct_idea_next button{border-radius:999px!important;background:var(--tx-surface-strong)!important;white-space:nowrap;
border:1px solid rgba(177,138,80,.5)!important;color:var(--tx-primary-deep)!important;}
.st-key-ct_idea_next button:hover{border-color:var(--tx-gold)!important;}
.st-key-ct_idea_nav{flex:0 0 auto!important;flex-wrap:nowrap!important;align-items:center!important;}
.st-key-ct_idea_back button{white-space:nowrap;color:var(--tx-text)!important;}
.st-key-ct_idea_back button:disabled{opacity:.4;}
.ct-idea-title{font:600 1.32rem/1.25 var(--tx-serif);color:var(--tx-primary-deep);margin-bottom:10px;text-wrap:balance;}
.ct-idea-body{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.35fr);gap:26px;align-items:start;}
.ct-idea-body>.ct-idea-advice:only-child{grid-column:1/-1;}
.ct-idea-anchor{border-left:3px solid var(--tx-accent);padding:1px 0 1px 14px;}
.ct-idea-label{display:block;font:500 0.8rem/1.35 var(--tx-sans);color:var(--tx-text-muted);margin-bottom:2px;}
.ct-idea-anchor q{font:italic 400 1.04rem/1.5 var(--tx-serif);color:var(--tx-primary-deep);quotes:"„" "”";}
.ct-idea-anchor p{font:500 1rem/1.5 var(--tx-sans);color:var(--tx-primary-deep);margin:0;}
.ct-idea p.ct-idea-advice{font:400 1rem/1.6 var(--tx-sans);color:var(--tx-text);margin:0;max-width:62ch;}
.ct-idea-imagined{display:block;margin-top:8px;font:italic 400 0.86rem/1.45 var(--tx-sans);color:var(--tx-text-muted);}
.ct-idea-example{margin-top:14px;background:var(--tx-surface-strong);border-radius:var(--tx-radius-md);padding:9px 14px;}
.ct-idea-example summary{cursor:pointer;font:500 0.9rem/1.5 var(--tx-sans);color:var(--tx-primary-deep);}
.ct-idea-example p{font:400 1.08rem/1.6 var(--tx-serif);color:var(--tx-text);margin:6px 0 6px;max-width:62ch;}
.ct-idea-kind,.ct-idea-source{font:400 0.78rem/1.4 var(--tx-sans);color:var(--tx-text-muted);}
.ct-idea-source{margin-top:10px;}
/* --- vázlatpont-kártyák (filmszalag) ------------------------------------ */
.st-key-ct_strip{flex-wrap:wrap!important;gap:10px!important;padding:2px 2px 6px;align-items:stretch!important;}
[class*="st-key-ct_frame_"]{position:relative;background:var(--tx-surface-strong);border:1px solid var(--tx-border);
border-radius:var(--tx-radius-md);padding:10px 12px 10px!important;box-shadow:var(--tx-shadow-soft);
min-height:104px;gap:3px!important;transition:border-color .15s ease,box-shadow .15s ease,background .15s ease;}
[class*="st-key-ct_frame_"]::before{content:"";position:absolute;left:12px;right:12px;top:0;height:3px;
border-radius:0 0 3px 3px;background:transparent;}
[class*="st-key-ct_frame_"] div{position:static!important;}
/* A kártya címgombja: a Textus általános gombstílusa (keret, kitöltés,
   egysoros levágás) itt nem érvényes — nagyobb specifitással felülírva. */
.st-key-ct_strip [class*="st-key-ct_frame_"] [class*="st-key-ct_card_"],
.st-key-ct_strip [class*="st-key-ct_frame_"] .stButton{width:100%!important;display:block!important;}
.st-key-ct_strip [class*="st-key-ct_frame_"] .stButton > button[kind]{background:transparent!important;border:none!important;
box-shadow:none!important;padding:0!important;min-height:0!important;width:100%!important;max-width:100%!important;
white-space:normal!important;overflow:visible!important;justify-content:flex-start!important;text-align:left;
color:var(--tx-primary-deep)!important;}
.st-key-ct_strip [class*="st-key-ct_frame_"] .stButton > button[kind] div,
.st-key-ct_strip [class*="st-key-ct_frame_"] .stButton > button[kind] span{min-width:0;max-width:100%;white-space:normal!important;
justify-content:flex-start!important;text-align:left!important;}
.st-key-ct_strip [class*="st-key-ct_frame_"] .stButton > button[kind] p{font:600 0.95rem/1.25 var(--tx-serif)!important;
text-align:left;color:var(--tx-primary-deep)!important;margin:0;white-space:normal!important;overflow-wrap:break-word;
hyphens:manual;}
.st-key-ct_strip [class*="st-key-ct_frame_"] .stButton > button[kind] .stMarkdownBadge{display:inline-block;margin:3px 0 0;
font:700 0.64rem/1 var(--tx-sans)!important;letter-spacing:.06em;text-transform:uppercase;padding:3px 7px;border-radius:999px;
background:var(--tx-primary)!important;color:#fff!important;}
[class*="st-key-ct_frame_"] button::after{content:"";position:absolute;inset:0;border-radius:var(--tx-radius-md);z-index:1;}
[class*="st-key-ct_frame_"] button:focus,[class*="st-key-ct_frame_"] button:focus-visible{outline:none!important;}
[class*="st-key-ct_frame_"]:has(button:focus-visible){outline:3px solid var(--tx-accent);outline-offset:2px;}
[class*="st-key-ct_frame_"]:hover{border-color:var(--tx-primary);}
[class*="st-key-ct_frame_"]:has([data-testid="stBaseButton-primary"]){border:2px solid var(--tx-primary);
background:var(--tx-primary-soft);box-shadow:var(--tx-shadow-surface);padding:9px 11px 9px!important;}
[class*="st-key-ct_frame_"]:has([data-testid="stBaseButton-primary"])::before{background:var(--tx-accent);}
[class*="st-key-ct_frame_"] [data-testid="stMarkdownContainer"]{margin-bottom:0!important;}
.ct-card{pointer-events:none;font-family:var(--tx-sans);}
.ct-card-passage{font:600 0.72rem var(--tx-sans);color:var(--tx-gold);letter-spacing:.02em;}
.ct-card-key{font:italic 400 0.8rem/1.35 var(--tx-serif);color:var(--tx-text);margin-top:3px;
display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;}
.ct-card-status{font:400 0.72rem/1.3 var(--tx-sans);color:var(--tx-text-muted);margin-top:5px;}
.ct-card-current{display:inline-block;font:700 0.66rem/1 var(--tx-sans);letter-spacing:.06em;text-transform:uppercase;
color:#fff;background:var(--tx-primary);border-radius:999px;padding:3px 7px;margin-bottom:3px;}
.ct-card-status.is-open{color:var(--tx-neutral);font-style:italic;}
/* új kártya a sor végén: szaggatott, halk, de teljes felületén kattintható */
.st-key-ct_strip .st-key-ct_add_frame{align-self:stretch;min-height:84px;border:1.5px dashed var(--tx-accent-light);
border-radius:var(--tx-radius-md);background:transparent;transition:border-color .15s ease,background .15s ease;}
.st-key-ct_strip .st-key-ct_add_frame > div,.st-key-ct_strip .st-key-ct_add_frame .stButton,
.st-key-ct_strip .st-key-ct_add_frame .stButton > div{height:100%!important;width:100%!important;}
.st-key-ct_strip .st-key-ct_add_frame .stButton > button[kind]{width:100%!important;height:100%!important;min-height:80px!important;
background:transparent!important;border:none!important;box-shadow:none!important;color:var(--tx-gold)!important;}
.st-key-ct_strip .st-key-ct_add_frame .stButton > button[kind] p{font:600 0.86rem/1.2 var(--tx-sans)!important;color:var(--tx-gold)!important;}
.st-key-ct_strip .st-key-ct_add_frame:hover{border-color:var(--tx-accent);background:rgba(228,199,141,.14);}
/* --- szerkesztő: két mező, a második a főszereplő --------------------------- */
.st-key-ct_editor [class*="st-key-ct_thought_"] textarea{font:400 1rem/1.55 var(--tx-sans)!important;color:var(--tx-text)!important;}
.st-key-ct_editor [class*="st-key-ct_say_"] textarea,
.st-key-ct_editor [class*="st-key-ct_seg_text_"] textarea{font:400 1.14rem/1.7 var(--tx-serif)!important;color:var(--tx-text)!important;
padding:14px 16px!important;}
.st-key-ct_editor [class*="st-key-ct_say_"] [data-baseweb="textarea"],
.st-key-ct_editor [class*="st-key-ct_seg_text_"] [data-baseweb="textarea"]{border-color:var(--tx-accent)!important;
background:var(--tx-surface-strong)!important;box-shadow:var(--tx-shadow-surface);}
.st-key-ct_editor [class*="st-key-ct_say_"] [data-testid="stWidgetLabel"] p{color:var(--tx-primary-deep)!important;
font:600 1.02rem/1.3 var(--tx-serif)!important;}
.st-key-ct_editor textarea::placeholder{font-style:italic;color:var(--tx-neutral)!important;opacity:1;}
.ct-part{font:600 0.8rem var(--tx-sans);color:var(--tx-text-muted);letter-spacing:.02em;}
/* a mezők a szöveggel nőnek; üresen is legyen helye a gondolatnak */
.st-key-ct_editor [class*="st-key-ct_thought_"] textarea{min-height:76px!important;}
.st-key-ct_editor [class*="st-key-ct_say_"] textarea{min-height:168px!important;}
.st-key-ct_editor:has([class*="st-key-ct_seg_text_"]) [class*="st-key-ct_say_"] textarea,
.st-key-ct_editor [class*="st-key-ct_seg_text_"] textarea{min-height:64px!important;}
/* oldalt: az ige kéznél, saját görgetéssel */
.st-key-ct_side [data-testid="stExpanderDetails"]{max-height:430px;overflow-y:auto;scrollbar-width:thin;
scrollbar-color:var(--tx-accent-light) transparent;}
/* --- rövid jelzések ----------------------------------------------------------- */
.ct-status-line{font:400 0.84rem/1.45 var(--tx-sans);color:var(--tx-text-muted);border-left:3px solid var(--tx-accent-light);
padding:2px 0 2px 10px;}
.ct-empty{font:400 1rem/1.6 var(--tx-serif);color:var(--tx-text-muted);background:var(--tx-bg);border-radius:var(--tx-radius-md);
padding:22px 24px;max-width:var(--tx-prose-width);}
.st-key-ct_undo_bar{background:var(--tx-primary-soft);border-radius:var(--tx-radius-sm);padding:2px 12px!important;}
.st-key-ct_undo_bar [data-testid="stMarkdownContainer"]{margin-bottom:0!important;}
.ct-undo-text{font:500 0.86rem var(--tx-sans);color:var(--tx-primary-deep);}
.ct-section{font:600 1.08rem/1.3 var(--tx-serif);color:var(--tx-primary-deep);margin:10px 0 2px;}
.ct-row-title{font:600 0.98rem/1.35 var(--tx-serif);color:var(--tx-primary-deep);display:flex;align-items:center;gap:8px;flex-wrap:wrap;}
.ct-num{display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:50%;flex:none;
font:600 0.74rem/1 var(--tx-sans);color:#fff;background:var(--tx-primary);}
/* --- nézetválasztó ---------------------------------------------------------- */
.st-key-ct_view_switch{margin-top:2px;}
/* --- chipek --------------------------------------------------------------- */
.ct-chips{display:flex;flex-wrap:wrap;gap:4px;margin-top:5px;}
.ct-chip{font:600 0.68rem/1 var(--tx-sans);padding:3px 7px;border-radius:999px;border:1px solid var(--tx-border);
color:var(--tx-text-muted);background:var(--tx-bg);white-space:nowrap;}
.ct-chip.turn{color:var(--tx-primary-deep);border-color:var(--tx-primary);background:var(--tx-primary-soft);}
.ct-chip.gospel{color:var(--tx-gold);border-color:var(--tx-accent);background:rgba(228,199,141,.28);}
.ct-chip.image{color:var(--tx-gold);border-color:var(--tx-accent-light);}
.ct-chip.motif{color:var(--tx-primary);border-color:rgba(25,53,81,.25);background:var(--tx-surface-strong);}
.ct-chip.auto{color:var(--tx-text-muted);}
.ct-chip.return{color:var(--tx-success);border-color:rgba(111,154,120,.55);}
.ct-chip.dev{color:var(--tx-gold);border-color:var(--tx-accent);background:rgba(228,199,141,.18);}
.ct-chip.role{color:var(--tx-primary-deep);border-style:dashed;}
/* --- eredeti vázlat ------------------------------------------------------- */
.ct-original{font:400 0.98rem/1.6 var(--tx-serif);color:var(--tx-text);border-left:3px solid var(--tx-accent-light);
padding:4px 0 4px 12px;white-space:normal;margin-bottom:6px;}
.ct-original-title{font:600 0.75rem var(--tx-sans);text-transform:uppercase;letter-spacing:.06em;
color:var(--tx-text-muted);margin-bottom:4px;}
.ct-seg-flags{font:500 0.72rem var(--tx-sans);color:var(--tx-text-muted);margin:-6px 0 4px;}
/* --- Történetív -------------------------------------------------------------- */
.ct-arc{margin:6px 0 10px;}
.ct-arc-track{position:relative;display:flex;height:30px;border-radius:999px;background:var(--tx-primary-soft);
margin:26px 8px 26px 22px;}
.ct-arc-seg{position:relative;min-width:18px;height:100%;border-right:2px solid var(--tx-surface-strong);
background:linear-gradient(90deg,rgba(25,53,81,.10),rgba(25,53,81,.22));display:flex;align-items:center;justify-content:center;
font:600 0.72rem var(--tx-sans);color:var(--tx-primary-deep);}
.ct-arc-seg:first-child{border-radius:999px 0 0 999px;}
.ct-arc-seg:last-child{border-radius:0 999px 999px 0;border-right:none;}
.ct-arc-pin{position:absolute;transform:translateX(-50%);font:600 0.68rem/1 var(--tx-sans);white-space:nowrap;
padding:3px 7px;border-radius:999px;z-index:2;}
.ct-arc-pin::after{content:"";position:absolute;left:50%;width:2px;height:12px;transform:translateX(-50%);}
.ct-arc-pin.turn{top:-24px;color:#fff;background:var(--tx-primary);}
.ct-arc-pin.turn::after{top:100%;background:var(--tx-primary);}
.ct-arc-pin.gospel{bottom:-24px;color:var(--tx-primary-deep);background:var(--tx-accent-light);}
.ct-arc-pin.gospel::after{bottom:100%;background:var(--tx-accent);}
.ct-arc-meta{font:400 0.8rem var(--tx-sans);color:var(--tx-text-muted);}
.ct-curve{position:relative;height:168px;margin:4px 0 6px;border:1px solid var(--tx-border);border-radius:var(--tx-radius-md);
background:linear-gradient(180deg,var(--tx-surface-strong),var(--tx-bg));}
.ct-curve-plot{position:absolute;left:22px;right:8px;top:16px;bottom:40px;}
.ct-curve svg{position:absolute;inset:0;width:100%;height:100%;overflow:visible;}
.ct-curve-axis{position:absolute;left:7px;font:600 0.62rem var(--tx-sans);color:var(--tx-neutral);transform:translateY(-50%);}
.ct-curve-pt{position:absolute;width:12px;height:12px;border-radius:50%;background:var(--tx-accent);
border:2px solid var(--tx-surface-strong);box-shadow:0 0 0 1.5px var(--tx-gold);transform:translate(-50%,-50%);z-index:2;}
.ct-curve-role{position:absolute;transform:translate(-50%,-150%);font:600 0.62rem var(--tx-sans);color:var(--tx-primary-deep);
white-space:nowrap;max-width:110px;overflow:hidden;text-overflow:ellipsis;background:rgba(255,254,252,.85);padding:0 3px;
border-radius:4px;z-index:2;}
.ct-curve-unset{position:absolute;bottom:-26px;width:8px;height:8px;border-radius:50%;border:1.5px dashed var(--tx-neutral);
transform:translateX(-50%);background:transparent;}
.ct-curve-unit{position:absolute;top:-16px;bottom:-30px;border-left:1px dashed rgba(82,97,108,.25);}
.ct-curve-unit span{position:absolute;bottom:0;left:4px;font:600 0.62rem var(--tx-sans);color:var(--tx-text-muted);}
.ct-curve-legend{font:400 0.76rem var(--tx-sans);color:var(--tx-text-muted);margin-bottom:8px;}
.ct-timeline{list-style:none;margin:6px 0 0;padding:0 0 0 18px;border-left:2px solid var(--tx-border);}
.ct-tl-unit{position:relative;margin:0 0 16px;}
.ct-tl-unit::before{content:"";position:absolute;left:-25px;top:4px;width:12px;height:12px;border-radius:50%;
background:var(--tx-surface-strong);border:2px solid var(--tx-primary);}
.ct-tl-unit.has-turn::before{background:var(--tx-primary);}
.ct-tl-unit.has-gospel::before{background:var(--tx-accent);border-color:var(--tx-accent);}
.ct-tl-head{font:600 0.95rem var(--tx-serif);color:var(--tx-primary-deep);}
.ct-tl-head .num{font:600 0.75rem var(--tx-sans);color:var(--tx-text-muted);margin-right:6px;}
.ct-tl-scenes{list-style:none;margin:4px 0 0;padding:0;}
.ct-tl-scene{margin:6px 0 0;padding:7px 10px;background:var(--tx-surface-strong);border:1px solid var(--tx-border);
border-radius:var(--tx-radius-sm);}
.ct-tl-scene-title{font:600 0.84rem var(--tx-sans);color:var(--tx-text);display:flex;flex-wrap:wrap;gap:6px;align-items:center;}
.ct-tl-line{font:400 0.92rem/1.5 var(--tx-serif);margin:6px 0 0;padding-left:10px;border-left:3px solid var(--tx-border);}
.ct-tl-line.turn{border-left-color:var(--tx-primary);}
.ct-tl-line.gospel{border-left-color:var(--tx-accent);}
.ct-tl-muted{font:400 0.8rem var(--tx-sans);color:var(--tx-neutral);margin-top:4px;}
/* --- Képrács ------------------------------------------------------------------ */
.ct-grid-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch;margin:4px 0 12px;border:1px solid var(--tx-border);
border-radius:var(--tx-radius-md);background:var(--tx-surface-strong);}
.ct-grid{border-collapse:separate;border-spacing:0;width:100%;font-family:var(--tx-sans);}
.ct-grid th,.ct-grid td{padding:8px 10px;border-bottom:1px solid var(--tx-border);vertical-align:top;text-align:left;
transition:opacity .15s ease;}
.ct-grid thead th{font:600 0.74rem var(--tx-sans);color:var(--tx-text-muted);background:var(--tx-bg);min-width:140px;}
.ct-grid tbody th{position:sticky;left:0;background:var(--tx-surface-strong);font:600 0.86rem var(--tx-serif);
color:var(--tx-primary-deep);min-width:90px;border-right:1px solid var(--tx-border);z-index:1;}
.ct-grid td{font:400 0.82rem/1.4 var(--tx-sans);color:var(--tx-text);min-width:140px;overflow-wrap:anywhere;}
.ct-grid td.is-empty{color:var(--tx-border);text-align:center;}
/* jegyzet nélküli megjelenés: arany gyöngy a motívum szálán */
.ct-dot{width:16px;height:16px;border-radius:50%;background:var(--tx-accent);border:2px solid var(--tx-surface-strong);
box-shadow:0 0 0 1.5px var(--tx-gold);margin:4px auto 2px;}
.ct-grid td.is-on:has(.ct-dot){text-align:center;}
.ct-grid td.is-on:has(.ct-dot) .ct-chips{justify-content:center;}
.ct-path li .ct-dot{display:none;}
.ct-grid td .meaning,.ct-path .meaning{display:block;color:var(--tx-text-muted);font-style:italic;margin-top:3px;}
.ct-grid.has-focus tbody tr:not(.is-focus) th,.ct-grid.has-focus tbody tr:not(.is-focus) td{opacity:.38;}
.ct-grid tbody tr.is-focus th{background:var(--tx-primary-soft);box-shadow:inset 3px 0 0 var(--tx-accent);}
.ct-grid tbody tr.is-focus td{background:linear-gradient(var(--tx-accent),var(--tx-accent)) center 50%/100% 2px no-repeat,
rgba(228,199,141,.10);}
.ct-grid tbody tr.is-focus td.is-on{background:linear-gradient(var(--tx-accent),var(--tx-accent)) center 50%/100% 2px no-repeat,
rgba(228,199,141,.10);}
.ct-grid tbody tr.is-focus td.is-on > div:first-child{background:var(--tx-surface-strong);border:1px solid var(--tx-accent);
border-radius:var(--tx-radius-sm);padding:5px 7px;}
.ct-mpath{display:flex;align-items:flex-start;gap:0;margin:6px 0 12px;overflow-x:auto;padding:4px 2px 6px;}
.ct-mpath-step{flex:1 0 96px;position:relative;text-align:center;padding:0 4px;}
.ct-mpath-step::before{content:"";position:absolute;top:10px;left:0;right:0;height:2px;background:var(--tx-border);}
.ct-mpath-step:first-child::before{left:50%;}
.ct-mpath-step:last-child::before{right:50%;}
.ct-mpath-step.on::before{background:var(--tx-accent);}
.ct-mpath-node{position:relative;z-index:1;display:inline-block;width:20px;height:20px;border-radius:50%;
background:var(--tx-surface-strong);border:2px solid var(--tx-border);}
.ct-mpath-step.on .ct-mpath-node{background:var(--tx-accent);border-color:var(--tx-gold);}
.ct-mpath-unit{font:600 0.7rem/1.25 var(--tx-sans);color:var(--tx-text-muted);margin-top:4px;}
.ct-mpath-step.on .ct-mpath-unit{color:var(--tx-primary-deep);}
.ct-mpath .ct-chips{justify-content:center;}
.ct-paths{display:none;margin:4px 0 12px;}
.ct-path{background:var(--tx-surface-strong);border:1px solid var(--tx-border);border-radius:var(--tx-radius-md);
padding:10px 12px;margin-bottom:8px;}
.ct-path.is-dim{opacity:.45;}
.ct-path.is-focus{border-color:var(--tx-accent);box-shadow:0 0 0 2px rgba(228,199,141,.45);}
.ct-path-name{font:600 0.95rem var(--tx-serif);color:var(--tx-primary-deep);margin-bottom:4px;}
.ct-path ol{list-style:none;margin:0;padding:0 0 0 14px;border-left:2px solid var(--tx-accent-light);}
.ct-path li{position:relative;margin:6px 0 0;font:400 0.84rem/1.4 var(--tx-sans);color:var(--tx-text);}
.ct-path li::before{content:"";position:absolute;left:-19px;top:5px;width:8px;height:8px;border-radius:50%;
background:var(--tx-accent);}
.ct-path li.is-absent{color:var(--tx-neutral);font-size:0.76rem;}
.ct-path li.is-absent::before{background:var(--tx-surface-strong);border:1.5px solid var(--tx-border);width:5px;height:5px;left:-18px;}
.ct-path-unit{font:600 0.74rem var(--tx-sans);color:var(--tx-text-muted);}
/* --- Halláspróba -------------------------------------------------------------- */
.ct-reading{font:400 1.18rem/1.75 var(--tx-serif);color:var(--tx-text);max-width:var(--tx-prose-width);
background:var(--tx-surface-strong);border:1px solid var(--tx-border);border-radius:var(--tx-radius-lg);
padding:26px 30px;box-shadow:var(--tx-shadow-surface);}
.ct-reading p{margin:0 0 0.9em;}
/* A Textus általános `.stMarkdown p` betűmérete itt nem érvényes: a bekezdés a
   felolvasási nézet (és a nagyítás) méretét örökli. */
.stMarkdown .ct-reading p{font-size:inherit;line-height:inherit;font-family:inherit;}
.ct-reading .ct-reading-break{height:0.9em;}
.ct-reading.size-s{font-size:1.02rem;}
.ct-reading.size-l{font-size:1.42rem;line-height:1.8;}
.ct-reading.size-xl{font-size:1.72rem;line-height:1.85;}
.ct-reading.is-focus{border:none;box-shadow:none;padding:6px 4px;max-width:46em;margin:0 auto;background:transparent;}
@media (max-width:640px){
.st-key-ct_idea_box{padding:14px 14px 12px!important;}
.ct-idea-body{grid-template-columns:minmax(0,1fr);gap:12px;}
.st-key-ct_idea_head{flex-wrap:wrap!important;gap:4px!important;}
.st-key-ct_idea_nav{width:100%!important;justify-content:space-between!important;}
.ct-idea-title{font-size:1.2rem;}
.st-key-ct_strip{flex-wrap:nowrap!important;overflow-x:auto;scroll-snap-type:x mandatory;-webkit-overflow-scrolling:touch;
scrollbar-width:thin;scrollbar-color:var(--tx-accent) transparent;padding-bottom:10px;}
[class*="st-key-ct_frame_"]{flex:0 0 auto!important;width:44vw!important;max-width:44vw!important;scroll-snap-align:start;}
.st-key-ct_strip .st-key-ct_add_frame{flex:0 0 auto!important;width:34vw!important;max-width:34vw!important;scroll-snap-align:start;}
.st-key-ct_editor [class*="st-key-ct_say_"] textarea,
.st-key-ct_editor [class*="st-key-ct_seg_text_"] textarea{font-size:1.08rem!important;padding:12px!important;}
/* a feliratok férjenek ki: a nézetválasztó ikonjai itt elmaradnak */
.st-key-ct_view_switch [data-testid="stButtonGroup"] button :has(> [data-testid="stIconMaterial"]),
.st-key-ct_view_switch [data-testid="stButtonGroup"] button [data-testid="stIconMaterial"]{display:none!important;}
.st-key-ct_view_switch [data-testid="stButtonGroup"] button{padding-left:4px!important;padding-right:4px!important;}
.st-key-ct_view_switch [data-testid="stButtonGroup"] button p{font-size:0.86rem!important;}
.st-key-ct_motif_row{flex-wrap:wrap!important;}
.st-key-ct_motif_row > div{flex:1 1 100%!important;}
.st-key-ct_view_switch [data-testid="stButtonGroup"] > div{display:grid!important;grid-template-columns:repeat(3,minmax(0,1fr))!important;
width:100%!important;max-width:100%!important;}
.st-key-ct_view_switch [data-testid="stElementContainer"],.st-key-ct_view_switch [data-testid="stButtonGroup"]{width:100%!important;max-width:100%!important;}
.st-key-ct_view_switch [data-testid="stButtonGroup"] button{width:100%;max-width:none;}
.ct-grid-wrap{display:none;}
.ct-paths{display:block;}
.ct-tl-line{font-size:0.88rem;}
.ct-reading{font-size:1.08rem;padding:18px 16px;border-radius:var(--tx-radius-md);}
.ct-reading.size-s{font-size:0.98rem;}
.ct-reading.size-l{font-size:1.26rem;}
.ct-reading.size-xl{font-size:1.5rem;}
.ct-curve-role{display:none;}
}
</style>
"""


def _esc(text: Any) -> str:
    return escape(str(text or ""), quote=True).replace("\n", "<br>")


def _chips(*, turn: bool = False, gospel: bool = False, image: bool = False) -> str:
    parts = []
    if turn:
        parts.append('<span class="ct-chip turn">Fordulat</span>')
    if gospel:
        parts.append('<span class="ct-chip gospel">Örömhír</span>')
    if image:
        parts.append('<span class="ct-chip image">Kép</span>')
    return "".join(parts)


def minutes_label(words: int) -> str:
    if words <= 0:
        return "még nincs elmondásra szánt szöveg"
    minutes = max(1, round(words / WORDS_PER_MINUTE))
    return f"{words} szó · hangosan kb. {minutes} perc"


def short_minutes(words: int) -> str:
    if words <= 0:
        return ""
    if words < WORDS_PER_MINUTE / 2:
        return "<1 perc"
    return f"~{max(1, round(words / WORDS_PER_MINUTE))} perc"


def spoken_words(copy: Mapping[str, Any], *, hide_images: bool = False) -> int:
    return sum(
        word_count(segment.get("text", ""))
        for _unit, _scene, segment in ordered_segments(copy)
        if not (hide_images and segment.get("is_image"))
    )


def unit_stats(copy: Mapping[str, Any], unit_id: str) -> dict[str, Any]:
    scenes = scenes_for_unit(copy, unit_id)
    words = images = 0
    turn = gospel = False
    for scene in scenes:
        for segment in segments_for_scene(copy, scene["id"]):
            words += word_count(segment.get("text", ""))
            images += 1 if segment.get("is_image") and str(segment.get("text") or "").strip() else 0
            turn = turn or bool(segment.get("turn"))
            gospel = gospel or bool(segment.get("gospel"))
    return {"scenes": len(scenes), "words": words, "images": images, "turn": turn, "gospel": gospel}


def _card_motifs(copy: Mapping[str, Any], unit: Mapping[str, Any], limit: int = 2) -> list[str]:
    """A kártyán megjelenő motívumok neve; elöl a korábban kijelölt fő motívum."""
    here = {o.get("motif_id") for o in copy.get("occurrences", []) if o.get("unit_id") == unit["id"]}
    main = unit.get("main_motif_id", "")
    motifs = [m for m in copy.get("motifs", []) if m["id"] in here or m["id"] == main]
    motifs.sort(key=lambda m: m["id"] != main)
    return [m["name"] for m in motifs[:limit]]


def card_html(
    copy: Mapping[str, Any], unit: Mapping[str, Any], *, details: bool, current: bool
) -> str:
    """A vázlatpont-kártya csak olvasó tartalma (a kattintható gomb alatt).

    A „Kiválasztva” felirat látható szöveg, így képernyőolvasó és
    billentyűzetes használat mellett is egyértelmű, melyik kártya aktív.
    """
    stats = unit_stats(copy, unit["id"])
    parts = ['<div class="ct-card">']
    if current:
        parts.append('<span class="ct-card-current">Kiválasztva</span>')
    if details:
        passage = str(unit.get("passage") or "").strip()
        if passage:
            parts.append(f'<div class="ct-card-passage">{_esc(passage)}</div>')
        key_sentence = str(unit.get("key_sentence") or "").strip()
        if key_sentence:
            # Már idézőjeles mondat (pl. „Te vagy az az ember!”) nem kap még egyet.
            quoted = key_sentence[0] in "„\"'“»" and key_sentence[-1] in "”\"'«"
            text = _esc(key_sentence) if quoted else f"„{_esc(key_sentence)}”"
            parts.append(f'<div class="ct-card-key">{text}</div>')
        elif str(unit.get("working_title") or "").strip():
            # Cím nélkül a kártya címe már maga a gondolat eleje.
            thought = unit_thought(copy, unit).strip()
            if thought:
                parts.append(f'<div class="ct-card-key">{_esc(thought)}</div>')
    status = short_minutes(stats["words"]) or "még nincs megírva"
    parts.append(f'<div class="ct-card-status{" is-open" if not stats["words"] else ""}">{_esc(status)}</div>')
    chips = _chips(turn=stats["turn"], gospel=stats["gospel"])
    if details:
        for name in _card_motifs(copy, unit):
            chips += f'<span class="ct-chip motif">◆ {_esc(name)}</span>'
    if chips:
        parts.append(f'<div class="ct-chips">{chips}</div>')
    parts.append("</div>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# Történetív — közös tengely a sávhoz és a dramaturgiai görbéhez
# ---------------------------------------------------------------------------


def arc_layout(copy: Mapping[str, Any]) -> dict[str, Any]:
    """Szószám-arányos tengely (0–100%).

    Vázlatpontonként: kezdő pozíció és szélesség (az üres pont is kap egy kis
    minimális helyet); jelenetenként és megjelölt részletenként: a pozíció a
    saját vázlatpontján belüli szóhelyzet alapján. Szöveg nélküli jelenetek a
    pontjukon belül egyenletesen oszlanak el.
    """
    units = list(copy.get("units", []))
    unit_rows: list[dict[str, Any]] = []
    for unit in units:
        scenes = scenes_for_unit(copy, unit["id"])
        scene_rows = []
        marks = []
        cursor = 0
        for scene in scenes:
            start = cursor
            for segment in segments_for_scene(copy, scene["id"]):
                words = word_count(segment.get("text", ""))
                for kind in ("turn", "gospel"):
                    if segment.get(kind):
                        marks.append((kind, cursor + max(words, 1) / 2))
                cursor += words
            scene_rows.append((scene, start, cursor - start))
        unit_rows.append({"unit": unit, "words": cursor, "scenes": scene_rows, "marks": marks})
    total = sum(row["words"] for row in unit_rows)
    floor = max(1, total // (len(units) * 6)) if total and units else 1
    widths = [max(row["words"], floor) for row in unit_rows]
    width_total = sum(widths) or 1
    out_units, scene_x, pins = [], {}, []
    start_pct = 0.0
    for row, width in zip(unit_rows, widths):
        width_pct = width / width_total * 100
        real = row["words"]
        count = len(row["scenes"])
        for index, (scene, start, words) in enumerate(row["scenes"]):
            if real:
                part = (start + max(words, 0) / 2) / real if words else (start / real if start else 0.0)
                part = min(max(part, 0.04), 0.96)
            else:
                part = (index + 0.5) / count
            scene_x[scene["id"]] = start_pct + part * width_pct
        for kind, word_pos in row["marks"]:
            part = min(1.0, word_pos / real) if real else 0.5
            pins.append((kind, min(97.0, max(3.0, start_pct + part * width_pct))))
        out_units.append({"unit": row["unit"], "start": start_pct, "width": width_pct, "words": real})
        start_pct += width_pct
    return {"units": out_units, "scene_x": scene_x, "pins": pins, "total": total}


def arc_bar_html(copy: Mapping[str, Any]) -> str:
    """Előrehaladás-sáv: a vázlatpontok szószám szerinti hossza, rajta a
    Fordulat és az Örömhír helye (a beszéd időbeli arányában)."""
    layout = arc_layout(copy)
    if not layout["units"]:
        return ""
    segs = "".join(
        f'<div class="ct-arc-seg" style="flex:{row["width"]:.3f} 1 0" title="{_esc(card_title(copy, i, row["unit"]))}">{i}</div>'
        for i, row in enumerate(layout["units"], start=1)
    )
    labels = {"turn": "Fordulat", "gospel": "Örömhír"}
    pins = "".join(
        f'<span class="ct-arc-pin {kind}" style="left:{pct:.1f}%">{labels[kind]}</span>'
        for kind, pct in layout["pins"]
    )
    return (
        '<div class="ct-arc" aria-label="A gondolatmenet előrehaladása">'
        f'<div class="ct-arc-track">{segs}{pins}</div>'
        f'<div class="ct-arc-meta">{_esc(minutes_label(layout["total"]))}</div>'
        "</div>"
    )


def _tension_y(level: int) -> float:
    """1 → alul, 5 → felül (a rajzterület %-ában). Megadatlan érték nincs a skálán."""
    return 100 - (level - 1) * 25


def curve_html(copy: Mapping[str, Any]) -> tuple[str, int, int]:
    """Dramaturgiai görbe ugyanazon a tengelyen, mint a sáv.

    Csak a kézzel megadott (1–5) értékek kapnak pontot. A megadatlan
    jelenetek a rajzterület alatt, szaggatott karikával jelennek meg, és a
    görbét nem húzzák le nullára: két megadott pont közé, ha köztük
    megadatlan jelenet van, csak halvány pontozott összekötés kerül.
    Visszaad: (html, megadott jelenetek száma, összes jelenet).
    """
    layout = arc_layout(copy)
    scenes = [scene for row in layout["units"] for scene in scenes_for_unit(copy, row["unit"]["id"])]
    if not scenes:
        return "", 0, 0
    xs = layout["scene_x"]
    unit_titles = {u["id"]: card_title(copy, i, u) for i, u in enumerate(copy.get("units", []), start=1)}
    grid = "".join(
        f'<line x1="0" x2="100" y1="{_tension_y(level):.1f}" y2="{_tension_y(level):.1f}" '
        'stroke="rgba(82,97,108,.16)" stroke-width="1" vector-effect="non-scaling-stroke"/>'
        for level in (1, 2, 3, 4, 5)
    )
    lines, points, unset = [], [], []
    previous: tuple[float, float] | None = None
    gap_since_previous = False
    for scene in scenes:
        x = xs.get(scene["id"], 0.0)
        level = scene.get("tension") or 0
        title = str(scene.get("title") or "").strip() or unit_titles.get(scene["unit_id"], "")
        role = scene_role_label(scene)
        if not level:
            unset.append(
                f'<span class="ct-curve-unset" style="left:{x:.2f}%" title="{_esc(title)}: nincs megadva"></span>'
            )
            gap_since_previous = True
            continue
        y = _tension_y(level)
        if previous is not None:
            style = (
                'stroke="var(--tx-accent)" stroke-width="2.5"'
                if not gap_since_previous
                else 'stroke="rgba(120,87,37,.45)" stroke-width="1.5" stroke-dasharray="2 5"'
            )
            lines.append(
                f'<line x1="{previous[0]:.2f}" y1="{previous[1]:.2f}" x2="{x:.2f}" y2="{y:.2f}" {style} '
                'vector-effect="non-scaling-stroke" stroke-linecap="round"/>'
            )
        tooltip = f"{title} · feszültség {level}" + (f" · {role}" if role else "")
        points.append(
            f'<span class="ct-curve-pt" style="left:{x:.2f}%;top:{y:.2f}%" title="{_esc(tooltip)}" '
            f'aria-label="{_esc(tooltip)}"></span>'
        )
        if role:
            points.append(f'<span class="ct-curve-role" style="left:{x:.2f}%;top:{y:.2f}%">{_esc(role)}</span>')
        previous = (x, y)
        gap_since_previous = False
    units = "".join(
        f'<div class="ct-curve-unit" style="left:{row["start"]:.2f}%"><span>{i}</span></div>'
        for i, row in enumerate(layout["units"], start=1)
    )
    labels = "".join(
        f'<span class="ct-curve-axis" style="top:calc(16px + (100% - 56px) * {_tension_y(level) / 100:.2f})">{level}</span>'
        for level in (1, 2, 3, 4, 5)
    )
    svg = (
        '<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">'
        f"{grid}{''.join(lines)}</svg>"
    )
    html = (
        '<div class="ct-curve" role="img" aria-label="Dramaturgiai görbe: kézzel megadott feszültségértékek">'
        f'{labels}<div class="ct-curve-plot">{units}{svg}{"".join(points)}{"".join(unset)}</div></div>'
    )
    set_count = len(scenes) - len(unset)
    return html, set_count, len(scenes)


def _opening(segments: Iterable[Mapping[str, Any]], words: int = 18) -> str:
    parts = " ".join(str(g.get("text") or "") for g in segments).split()
    if not parts:
        return ""
    return f'<p class="ct-tl-line">{_esc(" ".join(parts[:words]))}{" …" if len(parts) > words else ""}</p>'


def timeline_html(copy: Mapping[str, Any]) -> str:
    """Történetív: vázlatpontok → jelenetek rövid címmel, szereppel és a
    megjelölt mondatokkal."""
    items = []
    for index, unit in enumerate(copy.get("units", []), start=1):
        scenes = scenes_for_unit(copy, unit["id"])
        unit_turn = unit_gospel = False
        scene_items = []
        for scene in scenes:
            segments = segments_for_scene(copy, scene["id"])
            lines = []
            for segment in segments:
                text = str(segment.get("text") or "").strip()
                if not text or not (segment.get("turn") or segment.get("gospel")):
                    continue
                cls = "turn" if segment.get("turn") else "gospel"
                lines.append(
                    f'<p class="ct-tl-line {cls}">{_esc(text)} '
                    f'{_chips(turn=bool(segment.get("turn")), gospel=bool(segment.get("gospel")))}</p>'
                )
            unit_turn = unit_turn or any(g.get("turn") for g in segments)
            unit_gospel = unit_gospel or any(g.get("gospel") for g in segments)
            words = sum(word_count(g.get("text", "")) for g in segments)
            has_image = any(g.get("is_image") for g in segments)
            title = str(scene.get("title") or "").strip()
            opening = "" if lines else _opening(segments)
            extra = ""
            role = scene_role_label(scene)
            if role:
                extra += f'<span class="ct-chip role">{_esc(role)}</span>'
            if scene.get("tension"):
                extra += f'<span class="ct-chip auto">feszültség {int(scene["tension"])}</span>'
            meta = f'<span class="ct-tl-muted">{words} szó</span>' if words else '<span class="ct-tl-muted">még üres</span>'
            scene_items.append(
                '<li class="ct-tl-scene">'
                f'<div class="ct-tl-scene-title">{_esc(title)} {_chips(image=has_image)}{extra} {meta}</div>'
                f'{opening}{"".join(lines)}</li>'
            )
        classes = "ct-tl-unit" + (" has-turn" if unit_turn else "") + (" has-gospel" if unit_gospel and not unit_turn else "")
        body = (
            f'<ul class="ct-tl-scenes">{"".join(scene_items)}</ul>'
            if scene_items
            else '<div class="ct-tl-muted">még nincs megírva</div>'
        )
        items.append(
            f'<li class="{classes}"><div class="ct-tl-head"><span class="num">{index}.</span>'
            f'{_esc(card_title(copy, index, unit))}</div>{body}</li>'
        )
    return f'<ol class="ct-timeline">{"".join(items)}</ol>'


# ---------------------------------------------------------------------------
# Képrács
# ---------------------------------------------------------------------------

AUTO_MARK_LABELS: dict[str, str] = {"first": "Megjelenik", "return": "Visszatér"}


def _occurrence_html(occurrence: Mapping[str, Any], scene_titles: Mapping[str, str]) -> str:
    appearance = str(occurrence.get("appearance") or "").strip()
    meaning = str(occurrence.get("meaning") or "").strip()
    if not appearance and not meaning:
        return '<div class="ct-dot" role="img" aria-label="megjelenik"></div>'
    scene = scene_titles.get(occurrence.get("scene_id"), "")
    prefix = f"<strong>{_esc(scene)}:</strong> " if scene else ""
    return (
        f"<div>{prefix}{_esc(appearance)}"
        + (f'<span class="meaning">{_esc(meaning)}</span>' if meaning else "")
        + "</div>"
    )


def _marks_html(marks: Iterable[str], developments: Iterable[str]) -> str:
    chips = "".join(
        f'<span class="ct-chip {"return" if m == "return" else "auto"}">{AUTO_MARK_LABELS[m]}</span>'
        for m in marks
        if m in AUTO_MARK_LABELS
    )
    chips += "".join(
        f'<span class="ct-chip dev">{MOTIF_DEVELOPMENT_LABELS[d]}</span>'
        for d in developments
        if d in MOTIF_DEVELOPMENT_LABELS
    )
    return f'<div class="ct-chips">{chips}</div>' if chips else ""


def grid_html(copy: Mapping[str, Any], *, focus_motif_id: str = "") -> str:
    """Képrács: sorok a motívumok, oszlopok a vázlatpontok.

    Kiemelt motívumnál a sora kiemelkedik (a többi elhalványul), és a
    megjelenései között arany szál fut. Keskeny kijelzőn a táblázat helyett
    motívumonkénti függőleges út jelenik meg ugyanebből az adatból.
    """
    units = copy.get("units", [])
    motifs = copy.get("motifs", [])
    if not motifs:
        return ""
    focus = focus_motif_id if any(m["id"] == focus_motif_id for m in motifs) else ""
    head = "".join(
        f'<th scope="col">{i}. {_esc(card_title(copy, i, u))}</th>' for i, u in enumerate(units, start=1)
    )
    scene_titles = {s["id"]: str(s.get("title") or "").strip() for s in copy.get("scenes", [])}
    rows = []
    paths = []
    for motif in motifs:
        cells = []
        steps = []
        for index, entry in enumerate(motif_track(copy, motif["id"]), start=1):
            label = f'<span class="ct-path-unit">{index}. {_esc(card_title(copy, index, entry["unit"]))}</span>'
            occurrences = entry["occurrences"]
            if not occurrences:
                cells.append('<td class="is-empty">·</td>')
                steps.append(f'<li class="is-absent">{label}</li>')
                continue
            body = "".join(_occurrence_html(o, scene_titles) for o in occurrences)
            marks = _marks_html(entry["marks"], entry["developments"])
            cells.append(f'<td class="is-on">{body}{marks}</td>')
            steps.append(f"<li>{label}{body}{marks}</li>")
        row_class = ' class="is-focus"' if motif["id"] == focus else ""
        rows.append(f'<tr{row_class}><th scope="row">{_esc(motif.get("name"))}</th>{"".join(cells)}</tr>')
        path_class = "ct-path" + (" is-focus" if motif["id"] == focus else (" is-dim" if focus else ""))
        paths.append(
            f'<div class="{path_class}"><div class="ct-path-name">{_esc(motif.get("name"))}</div>'
            f'<ol>{"".join(steps)}</ol></div>'
        )
    table_class = "ct-grid has-focus" if focus else "ct-grid"
    return (
        f'<div class="ct-grid-wrap"><table class="{table_class}">'
        f'<thead><tr><th scope="col">Motívum</th>{head}</tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
        f'<div class="ct-paths">{"".join(paths)}</div>'
    )


def motif_path_html(copy: Mapping[str, Any], motif_id: str) -> str:
    """A kiemelt motívum teljes útja vízszintes „filmkockákként”."""
    steps = []
    for index, entry in enumerate(motif_track(copy, motif_id), start=1):
        on = bool(entry["occurrences"])
        chips = _marks_html(entry["marks"], entry["developments"]) if on else ""
        steps.append(
            f'<div class="ct-mpath-step{" on" if on else ""}">'
            f'<span class="ct-mpath-node" aria-hidden="true"></span>'
            f'<div class="ct-mpath-unit">{index}. {_esc(card_title(copy, index, entry["unit"]))}</div>{chips}</div>'
        )
    return f'<div class="ct-mpath" role="list" aria-label="A motívum útja">{"".join(steps)}</div>'


# ---------------------------------------------------------------------------
# Halláspróba
# ---------------------------------------------------------------------------


def reading_html(
    copy: Mapping[str, Any],
    *,
    scene_id: str = "",
    hide_images: bool = False,
    hidden_ids: Iterable[str] = (),
    size: str = "m",
    focus: bool = False,
) -> tuple[str, int, int]:
    """Tiszta olvasónézet: csak az elmondásra szánt szöveg, munkacímek és
    belső jegyzetek nélkül.

    Elrejtve: ``hide_images`` esetén minden képi részlet, egyébként a
    ``hidden_ids``-ben szereplő képi részletek. Nem képi részlet nem rejthető
    el. Visszaad: (html, szószám, elrejtett részletek száma).
    """
    hidden = set(hidden_ids)
    paragraphs: list[str] = []
    hidden_count = 0
    words = 0
    previous_scene = None
    for _unit, scene, segment in ordered_segments(copy):
        if scene_id and scene["id"] != scene_id:
            continue
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        if segment.get("is_image") and (hide_images or segment["id"] in hidden):
            hidden_count += 1
            continue
        if previous_scene is not None and scene["id"] != previous_scene:
            paragraphs.append('<div class="ct-reading-break"></div>')
        previous_scene = scene["id"]
        paragraphs.append(f"<p>{_esc(text)}</p>")
        words += word_count(text)
    if not paragraphs:
        return "", 0, hidden_count
    size_class = f" size-{size}" if size in READING_SIZES and size != "m" else ""
    focus_class = " is-focus" if focus else ""
    return (
        f'<article class="ct-reading{size_class}{focus_class}" lang="hu">{"".join(paragraphs)}</article>',
        words,
        hidden_count,
    )


__all__ = [
    "AUTO_MARK_LABELS",
    "CUTTING_TABLE_CSS",
    "READING_SIZES",
    "WORDS_PER_MINUTE",
    "arc_bar_html",
    "arc_layout",
    "card_html",
    "curve_html",
    "grid_html",
    "minutes_label",
    "motif_path_html",
    "reading_html",
    "short_minutes",
    "spoken_words",
    "timeline_html",
    "unit_stats",
]
