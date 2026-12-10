"""Clean and segment one extracted IgeFalatok document.

Line-based state machine over the paragraph list:

* mail header blocks -> removed (date/subject/sender kept as metadata)
* salutation, recurring boilerplate, signature box -> removed
* Szakács's own sections (Bevezető gondolatok, Vázlatkísérlet, A vázlathoz,
  Egyéb gondolatok, *Archívum) -> ``origin='own'`` units
* ``(Szerző: Cím. Kiadó):`` lines -> one third-party unit per source
* Bible-translation / SWORD-module headers -> ``bible_text`` / commentary
* e-mail addresses, phone numbers and postal addresses are masked
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from igefalat.metadata import parse_date, parse_source_label

HEADER_KEY = re.compile(
    r"^(Feladó|Címzett|Másolatot kap|Titkos másolat|Elküldve|Küldve|Dátum|Tárgy|"
    r"From|To|Cc|Bcc|Date|Sent|Subject)\s*:", re.I)
FORWARD_MARK = re.compile(r"^-{2,}\s*(Eredeti üzenet|Original Message|Továbbított üzenet|Forwarded message)\s*-{2,}$", re.I)
SIGNATURE_RE = re.compile(r"Sálóm-Eiréné-(?:Pax, )?Üdv")
LICENSE_RE = re.compile(r"Minden jog fenn nem tartva|Tommy\s*\(©[aA]\)")
BOILERPLATE = ("kiemelésszíneket", "A színes jelölések értelme", "Senki ne csodálkozzon, ha idő szűke",
               "Áldott és ihletett készülést")
SECTIONS = [
    ("introduction", re.compile(r"^Bevezető gondolatok\s*:\s*(.*)$")),
    ("outline", re.compile(r"^Vázlat(?:kísérlet)?\s*\d*\s*(?:\(.*\))?\s*:\s*(.*)$")),
    ("colleague_material", re.compile(r"^LMK.{0,40}\(([^)]{3,60})\)\s*:\s*()$")),
    ("outline_notes", re.compile(r"^A vázlathoz\s*\d*\s*:\s*(.*)$")),
    ("other_thoughts", re.compile(r"^Egyéb gondolatok(?: az ige kapcsán)?\s*:\s*(.*)$")),
    ("archive", re.compile(r"^(?:Ige-|Előkészítő-)?Archívum\s*:\s*(.*)$")),
    ("discussion", re.compile(r"^(?:Hozzászólások|LMK-[nr]?\s+elhangzott gondolatok)\s*:\s*(.*)$")),
    ("editorial_note", re.compile(r"^Kommentárok\s*:\s*(.*)$")),
    ("sermons_zone", re.compile(r"^Igehirdetések\s*:\s*(.*)$")),
]
SOURCE_INTRO = re.compile(r"^\((.{3,300})\)\s*:\s*$")
# early letters: 'Jubileumi kommentár:' without the parentheses
SOURCE_PLAIN = re.compile(r"^([^()\[\]:]{3,80}?(?:[Kk]ommentár|jegyzetei|magyarázata|kommentársorozat))\s*:\s*$")
SWORD_HEADER = re.compile(r"^\[([A-Za-z0-9]+)\]\s+(.{3,150}?):\s*$")
SWORD_COMMENTARIES = {"Clarke", "Geneva", "JFB", "MHC", "MHCC", "Wesley", "DTN", "MAK", "RWP", "Barnes",
                      "Gill", "TSK", "Scofield", "KD", "Poole", "Darby", "Family", "Vincent"}
BIBLE_HEADER = re.compile(
    r"^(?!\()(?=.*(Biblia|Bible|Bibliá|Vulgat|Károli|King James|LXX|Testament|Hebraica|újfordítás|"
    r"Septuaginta|Neovulgáta|Nestle))(.{3,140}):\s*$")
VERSE_LABEL = re.compile(r"^\W{0,2}\d?\s?\.?\s?[^\W\d_]{1,14}\.?\s?\d+\s?[,.:]\s?\d+")

ORIGIN = {
    "letter_intro": "own", "introduction": "own", "outline": "own", "outline_notes": "own",
    "other_thoughts": "own", "archive": "own", "editorial_note": "own",
    "discussion": "mixed", "sermons_zone": "uncertain", "trailing": "uncertain", "footnotes": "uncertain",
    "commentary": "third_party", "colleague_material": "third_party", "third_party_sermon": "third_party", "bible_text": "third_party",
}

EMAIL_RE = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
PHONE_RE = re.compile(r"(?:\+36|\b06)[\s\-/]*\(?\d{1,2}\)?[\s\-/]*\d{3}[\s\-]?\d{3,4}|\(\d{1,2}\)\s*\d{3}[\s\-]\d{3,4}")
POSTAL_RE = re.compile(r"\b\d{4} [A-ZÁÉÍÓÖŐÚÜŰ][\wáéíóöőúüű\-]+,\s[^,\n]{2,40}?\s(?:u\.|utca|út|útja|tér|krt\.)\s*\d+[\d/.]*")
FOOTNOTE_RE = re.compile(r"^\[\d+\]\s")
MARKER_ONLY = re.compile(r"^(\[\d+\]\s*)+$")
ART_RE = re.compile(r"^[\s\\/|_()oO.\-*'`~^=+#<>]*$")
LEGACY_GREEK = re.compile(r"\b[a-z]*[avhw][/=|`][a-z]+\b|\b[a-z]+[,][a-z]+j\b")


@dataclass
class Unit:
    kind: str
    heading: str | None = None
    source_label: str | None = None
    lines: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)

    @property
    def origin(self) -> str:
        return ORIGIN[self.kind]

    @property
    def text(self) -> str:
        return re.sub(r"\n{3,}", "\n\n", "\n".join(self.lines)).strip()


@dataclass
class DocStructure:
    units: list[Unit]
    header: dict
    license_notice: str | None
    removed: dict
    pii_masked: int


def scrub_pii(text: str) -> tuple[str, int]:
    n = 0
    for rx, repl in ((EMAIL_RE, "[e-mail]"), (PHONE_RE, "[telefon]"), (POSTAL_RE, "[cím]")):
        text, k = rx.subn(repl, text)
        n += k
    return text, n


def has_residual_pii(text: str) -> bool:
    return bool(EMAIL_RE.search(text) or PHONE_RE.search(text) or POSTAL_RE.search(text))


def _next_nonempty(lines: list[str], i: int) -> str:
    for j in range(i + 1, min(i + 6, len(lines))):
        if lines[j].strip():
            return lines[j].strip()
    return ""


def _is_header_start(lines: list[str], i: int, seen_content: bool) -> bool:
    if not HEADER_KEY.match(lines[i].strip()):
        return False
    if not seen_content:
        return True
    window = [ln.strip() for ln in lines[i: i + 6]]
    return sum(1 for ln in window if HEADER_KEY.match(ln)) >= 2


def segment(paragraphs: list[str]) -> DocStructure:
    lines = paragraphs
    units: list[Unit] = []
    current = Unit("letter_intro")
    units.append(current)
    header: dict = {}
    removed = {"header_lines": 0, "signature_lines": 0, "boilerplate_lines": 0, "salutation": 0}
    license_lines: list[str] = []
    zone = None  # 'sermons' after "Igehirdetések:"
    in_signature = False
    after_signature = False
    seen_content = False
    i = 0
    n = len(lines)

    def start(kind: str, heading: str | None = None, label: str | None = None) -> Unit:
        nonlocal current
        current = Unit(kind, heading=heading, source_label=label)
        units.append(current)
        return current

    while i < n:
        s = lines[i].strip()

        if (in_signature or after_signature) and FOOTNOTE_RE.match(s) and current.kind != "footnotes":
            in_signature = False
            start("footnotes")
        if in_signature:
            if (not s or ART_RE.match(s) or s.startswith("|") or len(s) < 60 or EMAIL_RE.search(s)
                    or s.count("|") >= 3):
                removed["signature_lines"] += 1
                i += 1
                continue
            in_signature = False
            start("trailing")

        if FORWARD_MARK.match(s):
            removed["header_lines"] += 1
            i += 1
            continue
        if _is_header_start(lines, i, seen_content):
            pending_key = None  # 'Feladó:' with its value on the next line
            while i < n and lines[i].strip():
                m = HEADER_KEY.match(lines[i].strip())
                if m:
                    key = m.group(1).lower()
                    value = lines[i].strip()[m.end():].strip()
                    if value:
                        header.setdefault(key, value)
                    pending_key = None if value else key
                elif pending_key:
                    header.setdefault(pending_key, lines[i].strip())
                    pending_key = None
                elif not ("@" in lines[i] or lines[i][:1] in " \t"):
                    break  # header ran straight into the letter body
                removed["header_lines"] += 1
                i += 1
            continue
        if ".oOOo" in s and not in_signature:  # signature box without the 'Sálóm' line (trimmed variants)
            while current.lines and (not current.lines[-1].strip() or ART_RE.match(current.lines[-1].strip())):
                current.lines.pop()
                removed["signature_lines"] += 1
            in_signature = after_signature = True
            removed["signature_lines"] += 1
            i += 1
            continue
        sig = SIGNATURE_RE.search(s)
        if sig and sig.start() > 0 and s[: sig.start()].strip(' "0123456789'):
            current.lines.append(s[: sig.start()].rstrip(' "'))  # signature glued to a paragraph
        if sig:
            in_signature = after_signature = True
            removed["signature_lines"] += 1
            i += 1
            continue
        if LICENSE_RE.search(s):
            license_lines.append(s)
            i += 1
            continue
        if s and any(b in s for b in BOILERPLATE) and len(s) < 2000:
            removed["boilerplate_lines"] += 1
            i += 1
            continue
        if (current.kind == "letter_intro" and not "".join(current.lines).strip()
                and s.startswith("Kedves") and s.endswith("!") and len(s) < 150):
            removed["salutation"] += 1
            i += 1
            continue
        if s:
            seen_content = True

        section = next(((k, m) for k, rx in SECTIONS if (m := rx.match(s))), None)
        if section and len(s) < 400:
            kind, m = section
            zone = "sermons" if kind == "sermons_zone" else None
            if kind == "colleague_material":
                unit = start(kind, heading=s, label=m.group(1))
                i += 1
                continue
            unit = start(kind, heading=s[: m.start(1)].strip() if m.group(1) else s)
            rest = m.group(1).strip()
            if rest and not any(b in rest for b in BOILERPLATE):
                unit.lines.append(rest)
            i += 1
            continue
        m = SOURCE_INTRO.match(s)
        if m and len(m.group(1).split()) >= 2:
            start("third_party_sermon" if zone == "sermons" else "commentary", heading=s, label=m.group(1))
            i += 1
            continue
        m = SOURCE_PLAIN.match(s)
        if m:
            start("third_party_sermon" if zone == "sermons" else "commentary", heading=s, label=m.group(1))
            i += 1
            continue
        m = SWORD_HEADER.match(s)
        if m:
            code, name = m.groups()
            is_comm = code in SWORD_COMMENTARIES or re.search(r"(?i)comment|notes|kommentar", name)
            start("commentary" if is_comm else "bible_text", heading=s, label=f"[{code}] {name}")
            i += 1
            continue
        if BIBLE_HEADER.match(s) and VERSE_LABEL.match(_next_nonempty(lines, i)):
            start("bible_text", heading=s, label=s.rstrip(": "))
            i += 1
            continue
        current.lines.append(lines[i])
        i += 1

    total_masked = 0
    kept: list[Unit] = []
    for u in units:
        if not u.text or MARKER_ONLY.match(u.text):
            continue
        cleaned = []
        for line in u.lines:
            line, k = scrub_pii(line)
            total_masked += k
            cleaned.append(line)
        u.lines = cleaned
        if u.kind == "outline":
            body = [ln.strip() for ln in u.lines if ln.strip()]
            if body:
                u.extra = {"title": body[0],
                           "points": [ln for ln in body[1:] if len(ln) <= 160 and not ln.startswith("(")]}
        kept.append(u)
    for k in ("date", "elküldve", "sent", "dátum", "küldve"):
        if header.get(k) and parse_date(header[k]):
            header["_date"] = parse_date(header[k])
            break
    return DocStructure(kept, header, "\n".join(license_lines) or None, removed, total_masked)


def source_fields(unit: Unit) -> dict:
    if not unit.source_label:
        return {}
    if unit.source_label.startswith("[") or unit.kind == "bible_text":
        return {"source_author": None, "source_work": unit.source_label, "source_publisher": None,
                "source_key": unit.source_label}
    sl = parse_source_label(unit.source_label)
    return {"source_author": sl.author, "source_work": sl.work, "source_publisher": sl.publisher,
            "source_key": sl.source_key}


def legacy_greek_hits(text: str) -> int:
    return len(LEGACY_GREEK.findall(text))
