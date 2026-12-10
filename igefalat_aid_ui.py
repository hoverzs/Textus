"""IgeFalatok homiletikai segédanyag — az Igehirdetési műhelyben, a saját vázlat mellett.

Retrieval-only nézet: nincs generálás-gomb és MI-hívás. A segédanyagok a
`data/generated/igefalat_aids.sqlite3` artifactból jönnek (ld.
`textus_kb.igefalat_runtime` — Supabase Storage-ból töltődik, ha helyben
nincs meg), a keresés az aktuális igehely alapján automatikus
(`textus_kb.igefalat_repository`): pontos textusegyezés elöl, utána az
átfedő textusok. A műhely többi szakaszát nem érinti, saját állapotot csak a
találatválasztó widget tart.
"""

from __future__ import annotations

import hashlib
import re

import streamlit as st

from textus_kb import igefalat_runtime
from textus_kb.igefalat_repository import AidMatch, find_aids
from ui_components import render_info_panel, render_work_section, work_surface

SELECT_KEY = "igefalat_aid_choice"

AUTHORSHIP_NOTE = (
    "Szakács Tamás evangélikus lelkész IgeFalatok-jegyzetei és az azokban idézett "
    "szakirodalom alapján (igefalat.lutheran.hu)."
)
AI_NOTE = (
    "Gondolkodási támpont, nem kész prédikáció. "
    "A [SZ] jelölés Szakács Tamás jegyzeteire, az [F] a szakirodalomra utal; az [MI] jelölésű "
    "pontok a modell saját továbbgondolásai. A hivatkozásokat érdemes ellenőrizni."
)
_KIND_LABELS = {"exact": "pontos egyezés", "overlap": "átfedő textus"}
_IGEFALAT_URL = re.compile(r"https?://igefalat\.lutheran\.hu/\S+")


def shorten_source_links(sources: str) -> str:
    """A hosszú, %-kódolt igefalat.lutheran.hu fájlcímek helyett rövid „megnyitás” link.

    A szakirodalom (rövid, olvasható) webcímei változatlanok maradnak.
    """
    return _IGEFALAT_URL.sub(lambda m: f"[megnyitás](<{m.group(0)}>)", sources)


def _current_passage() -> str:
    for key in ("last_igehely", "igehely_input"):
        value = str(st.session_state.get(key) or "").strip()
        if value:
            return value
    return ""


def _get_status() -> igefalat_runtime.IgefalatRuntimeStatus:
    """Monkeypatchable seam (mint `commentary_ui._get_status`)."""
    return igefalat_runtime.ensure_status()


def _find(passage: str, database_path: str) -> list[AidMatch]:
    return find_aids(passage, database_path)


def _option_label(match: AidMatch) -> str:
    return f"{match.aid.reference_label} — {_KIND_LABELS.get(match.kind, match.kind)}"


def demote_headings(markdown: str) -> str:
    """A segédanyag `##` szakaszcímei a műhely szakaszcímei alá kerülnek."""
    return re.sub(r"(?m)^#{1,3}\s+", "#### ", markdown)


def render_igefalat_aid_section() -> None:
    render_work_section(
        title="IgeFalatok homiletikai segédanyag",
        body="Szakmai segédanyag a textushoz, a saját vázlatod mellé.",
        context="Igehirdetési műhely",
    )
    with work_surface("igefalat_aid"):
        passage = _current_passage()
        if not passage:
            render_info_panel(
                title="Nincs megadott igehely",
                body="Add meg a textust, és itt megjelenik a hozzá tartozó IgeFalatok-segédanyag.",
                tone="neutral",
            )
            return

        status = _get_status()
        if not status.available:
            render_info_panel(
                title="Az IgeFalatok-segédanyagok most nem érhetők el",
                body="A segédanyag-adatbázis nem tölthető be; a műhely többi része változatlanul használható.",
                tone="neutral",
            )
            return

        try:
            matches = _find(passage, status.database_path)
        except Exception:  # noqa: BLE001 - a hibás artifact nem törheti el a műhelyt
            matches = []
        if not matches:
            render_info_panel(
                title="Nincs IgeFalatok-segédanyag ehhez a textushoz",
                body=f"A gyűjteményben nincs olyan textus, amely egyezne vagy átfedne ezzel: {passage}.",
                tone="neutral",
            )
            return

        chosen = matches[0]
        if len(matches) > 1:
            labels = [_option_label(m) for m in matches]
            picked = st.selectbox(
                "Találatok",
                labels,
                key=f"{SELECT_KEY}_{hashlib.sha1(passage.encode('utf-8')).hexdigest()[:10]}",
                help="Elöl a pontosan egyező textus, utána az átfedők.",
            )
            chosen = matches[labels.index(picked)] if picked in labels else matches[0]

        aid = chosen.aid
        st.caption(
            f"Eredeti textus: **{aid.reference_label}** · {_KIND_LABELS.get(chosen.kind, chosen.kind)} "
            f"· aktuális textus: {passage}"
        )
        render_info_panel(title="MI-vel feldolgozott segédanyag", body=AI_NOTE, tone="info")
        st.markdown(demote_headings(aid.body))
        st.caption(f"Szerző: {AUTHORSHIP_NOTE}")
        sources = aid.sources_markdown
        if sources:
            with st.expander("Forrásjegyzék", expanded=False):
                st.markdown(shorten_source_links(sources))


__all__ = ["AI_NOTE", "AUTHORSHIP_NOTE", "demote_headings", "render_igefalat_aid_section", "shorten_source_links"]
