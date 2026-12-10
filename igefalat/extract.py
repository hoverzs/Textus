"""Format-specific plain-text extraction -> list of paragraphs.

Every extractor returns ``list[str]`` (one entry per paragraph, may be empty
strings for blank lines). Only stdlib + lxml; legacy Word .doc goes through
the ``antiword`` binary (Git for Windows ships one), with a crude fallback.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import unicodedata
import zipfile
from pathlib import Path

from lxml import etree, html as lxml_html

_ODF_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_OOO_TEXT = "http://openoffice.org/2000/text"  # StarOffice/OOo 1.x (.sxw)
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


class ExtractionError(RuntimeError):
    pass


# --------------------------------------------------------------------- ODF
def _odf_inline(el, ns: str, out: list[str]) -> None:
    tag = etree.QName(el).localname if isinstance(el.tag, str) else ""
    if tag == "s":
        out.append(" " * int(el.get(f"{{{ns}}}c", "1")))
    elif tag == "tab":
        out.append("\t")
    elif tag == "line-break":
        out.append("\n")
    elif tag in ("note", "footnote", "endnote"):
        body = next((c for c in el if isinstance(c.tag, str) and etree.QName(c).localname.endswith("body")), None)
        if body is not None:
            parts: list[str] = []
            for p in body.iter(f"{{{ns}}}p"):
                _odf_children(p, ns, parts)
            note = "".join(parts).strip()
            if note:
                out.append(f" [{note}]")
        out.append(el.tail or "")
        return
    elif tag in ("note-citation", "footnote-citation", "endnote-citation", "tracked-changes"):
        pass
    else:
        out.append(el.text or "")
        for child in el:
            _odf_inline(child, ns, out)
    out.append(el.tail or "")


def _odf_children(p, ns: str, out: list[str]) -> None:
    out.append(p.text or "")
    for child in p:
        _odf_inline(child, ns, out)


def _odf_walk(el, ns: str, paras: list[str]) -> None:
    for child in el:
        if not isinstance(child.tag, str):
            continue
        local = etree.QName(child).localname
        if local in ("p", "h"):
            parts: list[str] = []
            _odf_children(child, ns, parts)
            paras.extend("".join(parts).split("\n"))
        elif local in ("tracked-changes", "sequence-decls", "variable-decls", "user-field-decls"):
            continue
        else:
            _odf_walk(child, ns, paras)


def extract_odf(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        xml = zf.read("content.xml")
    root = etree.fromstring(xml, parser=etree.XMLParser(huge_tree=True, resolve_entities=False))
    ns = _ODF_TEXT if root.nsmap and _ODF_TEXT in root.nsmap.values() else _OOO_TEXT
    body = next(root.iter("{urn:oasis:names:tc:opendocument:xmlns:office:1.0}body",
                          "{http://openoffice.org/2000/office}body"), None)
    if body is None:
        raise ExtractionError("no office:body")
    paras: list[str] = []
    _odf_walk(body, ns, paras)
    return paras


# -------------------------------------------------------------------- DOCX
def extract_docx(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        root = etree.fromstring(zf.read("word/document.xml"), parser=etree.XMLParser(huge_tree=True, resolve_entities=False))
    paras = []
    for p in root.iter(f"{{{_W}}}p"):
        parts = []
        for el in p.iter(f"{{{_W}}}t", f"{{{_W}}}tab", f"{{{_W}}}br"):
            local = etree.QName(el).localname
            parts.append(el.text or "" if local == "t" else ("\t" if local == "tab" else "\n"))
        paras.extend("".join(parts).split("\n"))
    return paras


# --------------------------------------------------------------------- RTF
_CHARSET_CP = {0: "cp1252", 1: "cp1250", 2: "cp1252", 161: "cp1253", 162: "cp1254", 177: "cp1255",
               178: "cp1256", 186: "cp1257", 204: "cp1251", 238: "cp1250"}
_SKIP_DEST = {
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header", "footer", "headerl", "headerr",
    "headerf", "footerl", "footerr", "footerf", "fldinst", "xmlnstbl", "listtable", "listoverridetable",
    "rsidtbl", "generator", "themedata", "colorschememapping", "latentstyles", "datastore", "pgdsctbl",
    "revtbl", "bkmkstart", "bkmkend", "mmathPr", "filetbl", "operator", "author", "title", "company",
    "fchars", "lchars", "nonshppict", "shppict", "shpinst", "sp", "sn", "sv", "template", "printim",
    "falt", "panose", "leveltext", "levelnumbers", "listname", "wgrffmtfilter", "docvar", "xe", "tc",
}
_STAR_TRANSPARENT = {"cs"}
_SPECIAL = {"par": "\n", "line": "\n", "sect": "\n", "page": "\n", "row": "\n", "tab": "\t", "cell": "\t",
            "emdash": "\u2014", "endash": "\u2013", "lquote": "\u2018", "rquote": "\u2019",
            "ldblquote": "\u201c", "rdblquote": "\u201d", "bullet": "\u2022", "emspace": " ", "enspace": " "}
_RTF_TOKEN = re.compile(r"\\([a-zA-Z]{1,32})(-?\d{1,10})? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|[\r\n]+|([^\\{}\r\n]+)")
_FONT_DEF = re.compile(r"\{\\f(\d+)[^{}]*?\\fcharset(\d+)")


def rtf_to_text(data: bytes) -> str:
    text = data.decode("latin-1")
    m = re.search(r"\\ansicpg(\d+)", text[:2000])
    default_cp = f"cp{m.group(1)}" if m else "cp1250"
    fonts: dict[int, str] = {}
    ft = text.find("{\\fonttbl")
    if ft != -1:
        for fnum, cs in _FONT_DEF.findall(text[ft: ft + 200000]):
            fonts[int(fnum)] = _CHARSET_CP.get(int(cs), default_cp)
    out: list[str] = []
    pending: bytearray = bytearray()
    # group state: (skip, uc, codepage)
    skip, uc, cp = False, 1, default_cp
    stack: list[tuple[bool, int, str]] = []
    ucskip = 0
    star = False

    def flush() -> None:
        if pending:
            try:
                out.append(pending.decode(cp))
            except (UnicodeDecodeError, LookupError):
                out.append(pending.decode(default_cp, "replace"))
            pending.clear()

    for word, arg, hexb, sym, brace, chars in (mm.groups() for mm in _RTF_TOKEN.finditer(text)):
        if brace:
            flush()
            ucskip = 0
            if brace == "{":
                stack.append((skip, uc, cp))
                star = False
            else:
                if stack:
                    skip, uc, cp = stack.pop()
            continue
        if word:
            if word in _STAR_TRANSPARENT:
                star = False  # OOo writes '{\*\cs27 ... text}': style ref, text stays visible
            if star or word in _SKIP_DEST:
                star = False
                skip = True
                continue
            if skip:
                continue
            if word == "uc":
                uc = int(arg or 1)
            elif word == "u":
                flush()
                code = int(arg or 0)
                if code < 0:
                    code += 65536
                out.append(chr(code))
                ucskip = uc
            elif word == "f" and arg is not None:
                flush()
                cp = fonts.get(int(arg), default_cp)
            elif word in _SPECIAL:
                flush()
                out.append(_SPECIAL[word])
            elif word in ("plain",):
                pass
            continue
        if hexb:
            if skip:
                continue
            if ucskip:
                ucskip -= 1
                continue
            pending.append(int(hexb, 16))
            continue
        if sym:
            if sym == "*":
                star = True
                continue
            if skip:
                continue
            flush()
            if ucskip:
                ucskip -= 1
                continue
            if sym in "\\{}":
                out.append(sym)
            elif sym == "~":
                out.append("\u00a0")
            elif sym == "_":
                out.append("-")
            elif sym in "\r\n":
                out.append("\n")
            continue
        if chars:
            if skip:
                continue
            flush()
            if ucskip:
                n = min(ucskip, len(chars))
                chars = chars[n:]
                ucskip -= n
            out.append(chars)
    flush()
    return "".join(out)


def extract_rtf(path: Path) -> list[str]:
    return rtf_to_text(path.read_bytes()).split("\n")


# --------------------------------------------------------------------- DOC
def _antiword() -> str | None:
    return shutil.which("antiword") or (
        r"C:\Program Files\Git\ucrt64\bin\antiword.exe"
        if Path(r"C:\Program Files\Git\ucrt64\bin\antiword.exe").exists() else None
    )


def extract_doc(path: Path) -> list[str]:
    exe = _antiword()
    if not exe:
        raise ExtractionError("antiword not available")
    proc = subprocess.run([exe, "-m", "UTF-8.txt", "-w", "0", str(path)], capture_output=True, timeout=120)
    if proc.returncode != 0 or not proc.stdout.strip():
        raise ExtractionError(f"antiword failed: {proc.stderr.decode('utf-8', 'replace')[:200]}")
    return proc.stdout.decode("utf-8", "replace").split("\n")


# ---------------------------------------------------------------- HTML/TXT
def extract_htm(path: Path) -> list[str]:
    raw = path.read_bytes()
    m = re.search(rb"charset=[\"']?([\w-]+)", raw[:4000], re.I)
    enc = m.group(1).decode("ascii") if m else "windows-1250"
    try:
        text = raw.decode(enc)
    except (LookupError, UnicodeDecodeError):
        text = raw.decode("windows-1250", "replace")
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|h\d|li|table)>", "\n", text)
    doc = lxml_html.fromstring(text)
    for bad in doc.xpath("//script|//style|//head"):
        bad.getparent().remove(bad)
    return doc.text_content().split("\n")


def extract_txt(path: Path) -> list[str]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1250", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


EXTRACTORS = {"odt": extract_odf, "sxw": extract_odf, "docx": extract_docx, "doc": extract_doc,
              "rtf": extract_rtf, "htm": extract_htm, "txt": extract_txt}

_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u200b\u200e\u200f\ufeff\u00ad]")


def normalize_paragraph(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = _CTRL.sub("", text.replace("\u00a0", " "))
    text = re.sub(r"[ \t]+", lambda m: "\t" if "\t" in m.group(0) and m.group(0).strip(" ") == "\t" else " ", text)
    return text.rstrip()


_HEADERISH = re.compile(r"^(Feladó|Címzett|Elküldve|Tárgy|From|To|Sent|Date|Subject|Másolatot kap)\s*:", re.I)


def is_hard_wrapped(paras: list[str]) -> bool:
    lengths = [len(p) for p in paras if len(p.strip()) >= 20]
    if len(lengths) < 20:
        return False
    short = sum(1 for n in lengths if n <= 80)
    near_margin = sum(1 for n in lengths if 55 <= n <= 80)  # wrapped mail fills lines up to the margin
    return short >= 0.85 * len(lengths) and near_margin >= 0.4 * len(lengths)


def unwrap(paras: list[str]) -> list[str]:
    """Re-join e-mail style hard-wrapped lines into paragraphs (txt/htm exports)."""
    out: list[str] = []
    for line in paras:
        s = line.strip()
        prev = out[-1] if out else ""
        open_paren = prev.lstrip().startswith("(") and ")" not in prev
        mid_sentence = len(prev) >= 50 and not prev.rstrip().endswith((".", "!", "?", ":"))
        if (s and prev.strip() and (mid_sentence or open_paren) and not _HEADERISH.match(s)
                and not _HEADERISH.match(prev.strip())):
            out[-1] = prev.rstrip() + " " + s
        else:
            out.append(line)
    return out


def extract(path: Path, fmt: str) -> list[str]:
    try:
        paras = EXTRACTORS[fmt](path)
    except ExtractionError:
        raise
    except Exception as exc:  # corrupt zip/xml etc.
        raise ExtractionError(f"{type(exc).__name__}: {exc}") from exc
    paras = [normalize_paragraph(p) for p in paras]
    if fmt in ("txt", "htm") and is_hard_wrapped(paras):
        paras = unwrap(paras)
    return paras
