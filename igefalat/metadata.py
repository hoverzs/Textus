"""Deterministic metadata: file-name parts, letter dates, source labels."""

from __future__ import annotations

import re
from dataclasses import dataclass

OWN_AUTHOR = "Szakács Tamás"

VARIANT_RE = re.compile(
    r"^(limitált|Textus-SWORD|Utántöltés.*|Magassy-anyag|Kiegészítés|Folytatás|Pótlás.*|Pálfy kommentár|"
    r"\d+\. rész|LMK-előkészítő|.*\((Frissítés|Eredeti hosszú)\))$"
)
OCCASION_RE = re.compile(
    r"^(Szentháromság|Ádvent|Advent|Vízkereszt|Karácsony|Szenteste|Hetvened|Hatvanad|Ötvened|Esto ?mihi|"
    r"Pünkösd|Újév|Óév|Reformáció|Húsvét|Jubilate|Judica|Invocavit|Nagycsütörtök|Nagypéntek|Nagyszombat|"
    r"Mennybemenetel|Reminiscere|Oculi|Laetare|Rogate|Cantate|Exaudi|Quasi ?modo|Misericordia|Miseri ?cordias|"
    r"Virágvasárnap|Palmarum|Ítélet|Örökélet|Reménység|Biblia ?vasárnap|Templomszentelés|Halottak napja|"
    r"Ökumenikus Imahét|Böjt)"
)


@dataclass
class FileNameInfo:
    testament: str | None
    book_group: str | None
    reference_raw: str
    title: str | None
    occasion: str | None
    variant: str | None


def parse_doc_key(doc_key: str) -> FileNameInfo:
    folder, _, base = doc_key.rpartition("/")
    testament, _, group = folder.partition("/")
    group = re.sub(r"^\d+\s*-\s*", "", group) or None
    parts = [p.strip() for p in re.split(r" [-–] ", base) if p.strip()]
    ref = parts.pop(0) if parts else base
    variants = []
    while parts and VARIANT_RE.match(parts[-1]):
        variants.insert(0, parts.pop())
    occasion = None
    if parts and OCCASION_RE.match(parts[-1]) and (len(parts) > 1 or not re.search(r"[!?]$", parts[-1])):
        occasion = parts.pop()
    title = " - ".join(parts) or None
    return FileNameInfo(testament or None, group, ref, title, occasion, " | ".join(variants) or None)


_HU_MONTHS = {m: i for i, m in enumerate(
    ["január", "február", "március", "április", "május", "június", "július", "augusztus",
     "szeptember", "október", "november", "december"], 1)}
_EN_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"], 1)}


def parse_date(text: str) -> str | None:
    """Return ISO date from a mail-header date value, or None."""
    t = text.strip()
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        y, mo, d = map(int, m.groups())
        return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.search(r"(\d{4})\.\s*([a-záéíóöőúüű]+)\s*(\d{1,2})\.?", t, re.I)
    if m and m.group(2).lower() in _HU_MONTHS:
        return f"{int(m.group(1)):04d}-{_HU_MONTHS[m.group(2).lower()]:02d}-{int(m.group(3)):02d}"
    m = re.search(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?", t)
    if m:
        y, mo, d = map(int, m.groups())
        return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.search(r"([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})", t)
    if m and m.group(1).lower() in _EN_MONTHS:
        return f"{int(m.group(3)):04d}-{_EN_MONTHS[m.group(1).lower()]:02d}-{int(m.group(2)):02d}"
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3,})\.?\s+(\d{4})", t)  # RFC 2822: 'Sat, 5 Oct 2002'
    if m:
        mon = next((v for k, v in _EN_MONTHS.items() if k.startswith(m.group(2).lower()[:3])), None)
        if mon:
            return f"{int(m.group(3)):04d}-{mon:02d}-{int(m.group(1)):02d}"
    return None


@dataclass
class SourceLabel:
    label: str
    author: str | None
    work: str
    publisher: str | None
    source_key: str


def parse_source_label(label: str) -> SourceLabel:
    """``Szabó Andor: Lábam előtt mécses a Te igéd. Kálvin Kiadó`` -> parts.

    Labels are bibliographic hints typed by the collector, not verified
    citations: the raw label is always kept next to the parsed fields.
    """
    raw = label.strip()
    body = re.sub(r"\s+", " ", raw)
    author = None
    m = re.match(r"^([^:]{2,80}?):\s+(.+)$", body)
    if m and not re.search(r"(?i)biblia|kommentár|jegyzet", m.group(1)):
        author, body = m.group(1).strip(), m.group(2).strip()
    work, publisher = body, None
    m = re.match(r"^(.+?[^A-ZÁÉÍÓÖŐÚÜŰ\s])([.!?])\s+(?:In:\s*)?(.+)$", body)
    if m:
        work = m.group(1).strip() + (m.group(2) if m.group(2) in "!?" else "")
        publisher = m.group(3).strip()
    key_work = re.sub(r"\s*\[[^\]]*\]\s*", " ", work).strip(" .")
    source_key = re.sub(r"\s+", " ", f"{author}: {key_work}" if author else key_work).casefold()
    return SourceLabel(raw, author, work, publisher, source_key)
