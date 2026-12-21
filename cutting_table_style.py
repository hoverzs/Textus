"""Vágóasztal — stílus és csak olvasó HTML-nézetek (áttekintő sáv, ív, rács,
olvasónézet).

Minden felhasználói szöveg `html.escape`-en megy át; a markup egyetlen
blokkban, üres sor nélkül épül, hogy a Markdown-feldolgozás ne nyúljon bele.
A színek és betűk a Textus meglévő `--tx-*` tokenjeit használják.
"""

from __future__ import annotations

from html import escape
from typing import Any, Mapping

from cutting_table_data import (
    motif_track,
    ordered_segments,
    scenes_for_unit,
    segments_for_scene,
    word_count,
)

# Hangos felolvasás átlagos tempója — csak tájékoztató becslés.
WORDS_PER_MINUTE = 110

CUTTING_TABLE_CSS = """
<style>
.ct-board{display:grid;grid-template-columns:repeat(auto-fill,minmax(132px,1fr));gap:8px;margin:2px 0 10px;}
.ct-board-unit{position:relative;background:var(--tx-surface-strong);border:1px solid var(--tx-border);
border-radius:var(--tx-radius-md);padding:9px 10px 8px;box-shadow:var(--tx-shadow-soft);min-height:84px;}
.ct-board-unit.is-active{border-color:var(--tx-primary);box-shadow:0 0 0 2px var(--tx-primary-soft),var(--tx-shadow-soft);}
.ct-board-num{font:600 0.72rem var(--tx-sans);color:var(--tx-text-muted);letter-spacing:.04em;}
.ct-board-title{font:600 0.9rem/1.25 var(--tx-serif);color:var(--tx-primary-deep);margin:2px 0 6px;
overflow-wrap:anywhere;}
.ct-board-scenes{display:flex;flex-wrap:wrap;gap:4px;align-items:center;min-height:10px;}
.ct-dot{width:9px;height:9px;border-radius:50%;border:1.5px solid var(--tx-neutral);display:inline-block;}
.ct-dot.filled{background:var(--tx-primary);border-color:var(--tx-primary);}
.ct-dot.image{background:var(--tx-accent-light);border-color:var(--tx-accent);}
.ct-board-empty{font:400 0.72rem var(--tx-sans);color:var(--tx-neutral);}
.ct-chips{display:flex;flex-wrap:wrap;gap:4px;margin-top:6px;}
.ct-chip{font:600 0.68rem/1 var(--tx-sans);padding:3px 7px;border-radius:999px;border:1px solid var(--tx-border);
color:var(--tx-text-muted);background:var(--tx-bg);white-space:nowrap;}
.ct-chip.turn{color:var(--tx-primary-deep);border-color:var(--tx-primary);background:var(--tx-primary-soft);}
.ct-chip.gospel{color:var(--tx-gold);border-color:var(--tx-accent);background:rgba(228,199,141,.28);}
.ct-chip.image{color:var(--tx-gold);border-color:var(--tx-accent-light);}
.ct-chip.shift{color:var(--tx-danger);border-color:rgba(166,93,72,.45);}
.ct-chip.return{color:var(--tx-success);border-color:rgba(111,154,120,.55);}
.ct-original{font:400 0.98rem/1.6 var(--tx-serif);color:var(--tx-text);border-left:3px solid var(--tx-accent-light);
padding:4px 0 4px 12px;white-space:normal;}
.ct-original-title{font:600 0.75rem var(--tx-sans);text-transform:uppercase;letter-spacing:.06em;
color:var(--tx-text-muted);margin-bottom:4px;}
.ct-arc{margin:6px 0 14px;}
.ct-arc-track{position:relative;display:flex;height:30px;border-radius:999px;overflow:visible;
background:var(--tx-primary-soft);margin:26px 0 26px;}
.ct-arc-seg{position:relative;min-width:18px;height:100%;border-right:2px solid var(--tx-surface-strong);
background:linear-gradient(90deg,rgba(25,53,81,.10),rgba(25,53,81,.22));display:flex;align-items:center;justify-content:center;
font:600 0.72rem var(--tx-sans);color:var(--tx-primary-deep);}
.ct-arc-seg:first-child{border-radius:999px 0 0 999px;}
.ct-arc-seg:last-child{border-radius:0 999px 999px 0;border-right:none;}
.ct-arc-pin{position:absolute;transform:translateX(-50%);font:600 0.68rem/1 var(--tx-sans);white-space:nowrap;
padding:3px 7px;border-radius:999px;}
.ct-arc-pin::after{content:"";position:absolute;left:50%;width:2px;height:12px;transform:translateX(-50%);}
.ct-arc-pin.turn{top:-24px;color:#fff;background:var(--tx-primary);}
.ct-arc-pin.turn::after{top:100%;background:var(--tx-primary);}
.ct-arc-pin.gospel{bottom:-24px;color:var(--tx-primary-deep);background:var(--tx-accent-light);}
.ct-arc-pin.gospel::after{bottom:100%;background:var(--tx-accent);}
.ct-arc-meta{font:400 0.8rem var(--tx-sans);color:var(--tx-text-muted);}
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
.ct-grid-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch;margin:4px 0 12px;border:1px solid var(--tx-border);
border-radius:var(--tx-radius-md);background:var(--tx-surface-strong);}
.ct-grid{border-collapse:separate;border-spacing:0;width:100%;font-family:var(--tx-sans);}
.ct-grid th,.ct-grid td{padding:8px 10px;border-bottom:1px solid var(--tx-border);vertical-align:top;text-align:left;}
.ct-grid thead th{font:600 0.74rem var(--tx-sans);color:var(--tx-text-muted);background:var(--tx-bg);min-width:140px;}
.ct-grid tbody th{position:sticky;left:0;background:var(--tx-surface-strong);font:600 0.86rem var(--tx-serif);
color:var(--tx-primary-deep);min-width:90px;border-right:1px solid var(--tx-border);z-index:1;}
.ct-grid td{font:400 0.82rem/1.4 var(--tx-sans);color:var(--tx-text);min-width:140px;overflow-wrap:anywhere;}
.ct-grid td.is-empty{color:var(--tx-border);text-align:center;}
.ct-grid td .meaning,.ct-path .meaning{display:block;color:var(--tx-text-muted);font-style:italic;margin-top:3px;}
.ct-paths{display:none;margin:4px 0 12px;}
.ct-path{background:var(--tx-surface-strong);border:1px solid var(--tx-border);border-radius:var(--tx-radius-md);
padding:10px 12px;margin-bottom:8px;}
.ct-path-name{font:600 0.95rem var(--tx-serif);color:var(--tx-primary-deep);margin-bottom:4px;}
.ct-path ol{list-style:none;margin:0;padding:0 0 0 14px;border-left:2px solid var(--tx-accent-light);}
.ct-path li{position:relative;margin:6px 0 0;font:400 0.84rem/1.4 var(--tx-sans);color:var(--tx-text);}
.ct-path li::before{content:"";position:absolute;left:-19px;top:5px;width:8px;height:8px;border-radius:50%;
background:var(--tx-accent);}
.ct-path li.is-absent{color:var(--tx-neutral);font-size:0.76rem;}
.ct-path li.is-absent::before{background:var(--tx-surface-strong);border:1.5px solid var(--tx-border);width:5px;height:5px;left:-18px;}
.ct-path-unit{font:600 0.74rem var(--tx-sans);color:var(--tx-text-muted);}
.ct-reading{font:400 1.18rem/1.75 var(--tx-serif);color:var(--tx-text);max-width:var(--tx-prose-width);
background:var(--tx-surface-strong);border:1px solid var(--tx-border);border-radius:var(--tx-radius-lg);
padding:26px 30px;box-shadow:var(--tx-shadow-surface);}
.ct-reading p{margin:0 0 0.9em;}
.ct-reading .ct-reading-break{height:0.9em;}
@media (max-width:640px){
.ct-grid-wrap{display:none;}
.ct-paths{display:block;}
.ct-tl-line{font-size:0.88rem;}
.ct-board{grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:6px;}
.ct-board-title{font-size:0.84rem;}
.ct-reading{font-size:1.08rem;padding:18px 16px;border-radius:var(--tx-radius-md);}
}
</style>
"""


def _esc(text: Any) -> str:
    return escape(str(text or ""), quote=True).replace("\n", "<br>")


def _unit_label(index: int, unit: Mapping[str, Any]) -> str:
    return str(unit.get("working_title") or "").strip() or f"{index}. vázlatpont"


def _chips(*, turn: bool = False, gospel: bool = False, image: bool = False) -> str:
    parts = []
    if turn:
        parts.append('<span class="ct-chip turn">Fordulat</span>')
    if gospel:
        parts.append('<span class="ct-chip gospel">Örömhír</span>')
    if image:
        parts.append('<span class="ct-chip image">Kép</span>')
    return "".join(parts)


def storyboard_html(copy: Mapping[str, Any], *, active_unit_id: str = "") -> str:
    """A teljes beszéd egy pillantásra: vázlatpontok, jelenetek, jelölések."""
    cards = []
    for index, unit in enumerate(copy.get("units", []), start=1):
        scenes = scenes_for_unit(copy, unit["id"])
        dots = []
        turn = gospel = False
        for scene in scenes:
            segments = segments_for_scene(copy, scene["id"])
            has_text = any(str(g.get("text") or "").strip() for g in segments)
            has_image = any(g.get("is_image") for g in segments)
            turn = turn or any(g.get("turn") for g in segments)
            gospel = gospel or any(g.get("gospel") for g in segments)
            cls = "ct-dot image" if has_image else ("ct-dot filled" if has_text else "ct-dot")
            title = _esc(scene.get("title") or "Jelenet")
            dots.append(f'<span class="{cls}" title="{title}"></span>')
        scenes_html = "".join(dots) or '<span class="ct-board-empty">nincs jelenet</span>'
        chips = _chips(turn=turn, gospel=gospel)
        active = " is-active" if unit["id"] == active_unit_id else ""
        cards.append(
            f'<div class="ct-board-unit{active}">'
            f'<div class="ct-board-num">{index}.</div>'
            f'<div class="ct-board-title">{_esc(_unit_label(index, unit))}</div>'
            f'<div class="ct-board-scenes">{scenes_html}</div>'
            + (f'<div class="ct-chips">{chips}</div>' if chips else "")
            + "</div>"
        )
    return f'<div class="ct-board" role="list" aria-label="A beszéd vázlatpontjai">{"".join(cards)}</div>'


def spoken_words(copy: Mapping[str, Any], *, hide_images: bool = False) -> int:
    return sum(
        word_count(segment.get("text", ""))
        for _unit, _scene, segment in ordered_segments(copy)
        if not (hide_images and segment.get("is_image"))
    )


def minutes_label(words: int) -> str:
    if words <= 0:
        return "még nincs elmondásra szánt szöveg"
    minutes = max(1, round(words / WORDS_PER_MINUTE))
    return f"{words} szó · hangosan kb. {minutes} perc"


def arc_bar_html(copy: Mapping[str, Any]) -> str:
    """Előrehaladás-sáv: a vázlatpontok szószám szerinti hossza, rajta a
    Fordulat és az Örömhír helye (a beszéd időbeli arányában)."""
    units = copy.get("units", [])
    if not units:
        return ""
    weights: list[int] = []
    # (jelölés, vázlatpont indexe, pozíció a ponton belül szóban)
    marks: list[tuple[str, int, float]] = []
    for unit_index, unit in enumerate(units):
        unit_words = 0
        for scene in scenes_for_unit(copy, unit["id"]):
            for segment in segments_for_scene(copy, scene["id"]):
                words = word_count(segment.get("text", ""))
                midpoint = unit_words + max(words, 1) / 2
                for kind in ("turn", "gospel"):
                    if segment.get(kind):
                        marks.append((kind, unit_index, midpoint))
                unit_words += words
        weights.append(unit_words)
    total = sum(weights)
    # Szöveg nélküli pont is látszódjon: minimális szélesség.
    floor = max(1, total // (len(units) * 6)) if total else 1
    widths = [max(w, floor) for w in weights]
    width_total = sum(widths)
    starts = [sum(widths[:i]) for i in range(len(widths))]
    segs = "".join(
        f'<div class="ct-arc-seg" style="flex:{w} 1 0" title="{_esc(_unit_label(i, u))}">{i}</div>'
        for i, (u, w) in enumerate(zip(units, widths), start=1)
    )
    labels = {"turn": "Fordulat", "gospel": "Örömhír"}
    pins = []
    for kind, unit_index, midpoint in marks:
        real = weights[unit_index]
        part = min(1.0, midpoint / real) if real else 0.5
        pct = (starts[unit_index] + part * widths[unit_index]) / width_total * 100
        pct = min(97.0, max(3.0, pct))
        pins.append(f'<span class="ct-arc-pin {kind}" style="left:{pct:.1f}%">{labels[kind]}</span>')
    return (
        '<div class="ct-arc" aria-label="A gondolatmenet előrehaladása">'
        f'<div class="ct-arc-track">{segs}{"".join(pins)}</div>'
        f'<div class="ct-arc-meta">{_esc(minutes_label(total))}</div>'
        "</div>"
    )


def timeline_html(copy: Mapping[str, Any]) -> str:
    """Történetív: vázlatpontok → jelenetek rövid címmel és a megjelölt mondatokkal."""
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
            title = str(scene.get("title") or "").strip() or "Cím nélküli jelenet"
            meta = f'<span class="ct-tl-muted">{words} szó</span>' if words else '<span class="ct-tl-muted">még üres</span>'
            scene_items.append(
                '<li class="ct-tl-scene">'
                f'<div class="ct-tl-scene-title">{_esc(title)} {_chips(image=has_image)} {meta}</div>'
                f'{"".join(lines)}</li>'
            )
        classes = "ct-tl-unit" + (" has-turn" if unit_turn else "") + (" has-gospel" if unit_gospel and not unit_turn else "")
        body = (
            f'<ul class="ct-tl-scenes">{"".join(scene_items)}</ul>'
            if scene_items
            else '<div class="ct-tl-muted">Ehhez a ponthoz még nincs jelenet.</div>'
        )
        items.append(
            f'<li class="{classes}"><div class="ct-tl-head"><span class="num">{index}.</span>'
            f'{_esc(_unit_label(index, unit))}</div>{body}</li>'
        )
    return f'<ol class="ct-timeline">{"".join(items)}</ol>'


_TRACK_MARKS = {
    "first": ("", "első"),
    "return": ("return", "visszatér"),
    "shift": ("shift", "új jelentés"),
}


def _occurrence_html(occurrence: Mapping[str, Any], scene_titles: Mapping[str, str]) -> str:
    appearance = str(occurrence.get("appearance") or "").strip() or "megjelenik"
    meaning = str(occurrence.get("meaning") or "").strip()
    scene = scene_titles.get(occurrence.get("scene_id"), "")
    prefix = f"<strong>{_esc(scene)}:</strong> " if scene else ""
    return (
        f"<div>{prefix}{_esc(appearance)}"
        + (f'<span class="meaning">{_esc(meaning)}</span>' if meaning else "")
        + "</div>"
    )


def _marks_html(marks: list[str]) -> str:
    chips = "".join(
        f'<span class="ct-chip {_TRACK_MARKS[m][0]}">{_TRACK_MARKS[m][1]}</span>'
        for m in marks
        if m in _TRACK_MARKS
    )
    return f'<div class="ct-chips">{chips}</div>' if chips else ""


def grid_html(copy: Mapping[str, Any]) -> str:
    """Képrács: sorok a motívumok, oszlopok a vázlatpontok.

    Keskeny kijelzőn a táblázat helyett motívumonkénti függőleges „út”
    jelenik meg (ugyanabból az adatból), hogy vízszintes görgetés nélkül is
    követhető legyen a megjelenés, a jelentésváltozás és a visszatérés.
    """
    units = copy.get("units", [])
    motifs = copy.get("motifs", [])
    if not motifs:
        return ""
    head = "".join(
        f'<th scope="col">{i}. {_esc(_unit_label(i, u))}</th>' for i, u in enumerate(units, start=1)
    )
    scene_titles = {s["id"]: str(s.get("title") or "").strip() for s in copy.get("scenes", [])}
    rows = []
    paths = []
    for motif in motifs:
        cells = []
        steps = []
        for index, entry in enumerate(motif_track(copy, motif["id"]), start=1):
            label = f'<span class="ct-path-unit">{index}. {_esc(_unit_label(index, entry["unit"]))}</span>'
            occurrences = entry["occurrences"]
            if not occurrences:
                cells.append('<td class="is-empty">·</td>')
                steps.append(f'<li class="is-absent">{label}</li>')
                continue
            body = "".join(_occurrence_html(o, scene_titles) for o in occurrences)
            marks = _marks_html(entry["marks"])
            cells.append(f"<td>{body}{marks}</td>")
            steps.append(f"<li>{label}{body}{marks}</li>")
        rows.append(f'<tr><th scope="row">{_esc(motif.get("name"))}</th>{"".join(cells)}</tr>')
        paths.append(
            f'<div class="ct-path"><div class="ct-path-name">{_esc(motif.get("name"))}</div>'
            f'<ol>{"".join(steps)}</ol></div>'
        )
    return (
        '<div class="ct-grid-wrap"><table class="ct-grid">'
        f'<thead><tr><th scope="col">Motívum</th>{head}</tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
        f'<div class="ct-paths">{"".join(paths)}</div>'
    )


def reading_html(
    copy: Mapping[str, Any], *, scene_id: str = "", hide_images: bool = False
) -> tuple[str, int, int]:
    """Tiszta olvasónézet: csak az elmondásra szánt szöveg, munkacímek és
    belső jegyzetek nélkül. Visszaad: (html, szószám, elrejtett részletek)."""
    paragraphs: list[str] = []
    hidden = 0
    words = 0
    previous_scene = None
    for _unit, scene, segment in ordered_segments(copy):
        if scene_id and scene["id"] != scene_id:
            continue
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        if hide_images and segment.get("is_image"):
            hidden += 1
            continue
        if previous_scene is not None and scene["id"] != previous_scene:
            paragraphs.append('<div class="ct-reading-break"></div>')
        previous_scene = scene["id"]
        paragraphs.append(f"<p>{_esc(text)}</p>")
        words += word_count(text)
    if not paragraphs:
        return "", 0, hidden
    return f'<article class="ct-reading" lang="hu">{"".join(paragraphs)}</article>', words, hidden


__all__ = [
    "CUTTING_TABLE_CSS",
    "WORDS_PER_MINUTE",
    "arc_bar_html",
    "grid_html",
    "minutes_label",
    "reading_html",
    "spoken_words",
    "storyboard_html",
    "timeline_html",
]
