"""Resumable build: manifest documents -> local SQLite.

Each document is processed in its own transaction. A document whose file
hash and ``PIPELINE_VERSION`` already match the stored row is skipped, so an
interrupted run continues where it stopped. Failures are stored in
``documents.status='error'`` + ``errors`` and never stop the batch.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from pathlib import Path

from igefalat import CORPUS_DIR, extract
from igefalat.metadata import OWN_AUTHOR, parse_doc_key
from igefalat.references import parse_reference
from igefalat.structure import has_residual_pii, legacy_greek_hits, segment, source_fields

PIPELINE_VERSION = "4"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY,
    doc_key TEXT NOT NULL,
    testament TEXT, book_group TEXT,
    reference_raw TEXT, reference_core TEXT, reference_full TEXT, book_id TEXT,
    title TEXT, occasion TEXT, variant TEXT,
    sent_date TEXT, subject TEXT, author TEXT, license_notice TEXT,
    source_url TEXT NOT NULL, listing_path TEXT, format TEXT, available_formats TEXT,
    file_size INTEGER, file_sha256 TEXT, listing_modified TEXT,
    words_total INTEGER, words_own INTEGER, units_own INTEGER, units_third_party INTEGER,
    pii_masked INTEGER, removed_json TEXT,
    status TEXT NOT NULL, flags TEXT NOT NULL,
    pipeline_version TEXT NOT NULL, processed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS passages (
    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    reading TEXT NOT NULL CHECK (reading IN ('core', 'full')),
    seq INTEGER NOT NULL,
    book_id TEXT NOT NULL, start_chapter INTEGER NOT NULL, start_verse INTEGER NOT NULL,
    end_chapter INTEGER NOT NULL, end_verse INTEGER NOT NULL, canonical TEXT NOT NULL,
    PRIMARY KEY (doc_id, reading, seq)
);
CREATE INDEX IF NOT EXISTS passages_book ON passages(book_id, start_chapter, end_chapter);
CREATE TABLE IF NOT EXISTS units (
    unit_id INTEGER PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    kind TEXT NOT NULL, origin TEXT NOT NULL, rights TEXT NOT NULL,
    heading TEXT, author TEXT,
    source_label TEXT, source_author TEXT, source_work TEXT, source_publisher TEXT, source_key TEXT,
    text TEXT NOT NULL, words INTEGER NOT NULL, extra TEXT, flags TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS units_doc ON units(doc_id, seq);
CREATE INDEX IF NOT EXISTS units_kind ON units(kind, origin);
CREATE TABLE IF NOT EXISTS errors (
    doc_id TEXT NOT NULL, stage TEXT NOT NULL, message TEXT NOT NULL, at TEXT NOT NULL
);
"""

REVIEW_FLAGS = {"extraction_error", "reference_unparsed", "residual_pii", "trailing_after_signature",
                "own_unstructured", "author_uncertain", "replacement_chars", "very_short",
                "legacy_greek_suspected"}


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    conn.execute("INSERT OR REPLACE INTO meta VALUES ('pipeline_version', ?)", (PIPELINE_VERSION,))
    return conn


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _words(text: str) -> int:
    return len(re.findall(r"\w+", text))


def _rights(origin: str, label: str | None, variant: str | None) -> str:
    if (label and "Magassy" in label) or (variant and "Magassy" in variant):
        return "blocked"
    return {"own": "permission_granted", "third_party": "metadata_only"}.get(origin, "needs_review")


def process_document(doc: dict, path: Path) -> dict:
    """Pure processing step: returns rows for the database (no I/O besides reading ``path``)."""
    info = parse_doc_key(doc["doc_key"])
    flags: list[str] = []
    row = {
        "doc_id": doc["doc_id"], "doc_key": doc["doc_key"], "testament": info.testament,
        "book_group": info.book_group, "reference_raw": info.reference_raw, "title": info.title,
        "occasion": info.occasion, "variant": info.variant, "source_url": doc["url"],
        "listing_path": doc["listing_path"], "format": doc["format"],
        "available_formats": ",".join(doc.get("available_formats", [])), "file_size": doc["size"],
        "listing_modified": doc.get("modified"), "reference_core": None, "reference_full": None,
        "book_id": None, "sent_date": None, "subject": None, "author": OWN_AUTHOR, "license_notice": None,
        "words_total": 0, "words_own": 0, "units_own": 0, "units_third_party": 0, "pii_masked": 0,
        "removed_json": None,
    }
    passages: list[tuple] = []
    try:
        ref = parse_reference(info.reference_raw)
        row.update(reference_core=ref.label("core"), reference_full=ref.label("full"), book_id=ref.book_id)
        for reading, spans in (("core", ref.core), ("full", ref.full)):
            for seq, r in enumerate(spans):
                passages.append((reading, seq, r.book_id, r.start_chapter, r.start_verse,
                                 r.end_chapter, r.end_verse, r.canonical_string()))
        if ref.whole_chapter:
            flags.append("whole_chapter_reference")
    except Exception:
        flags.append("reference_unparsed")

    paragraphs = extract.extract(path, doc["format"])
    structure = segment(paragraphs)
    hdr = structure.header
    row["sent_date"] = hdr.get("_date")
    row["subject"] = hdr.get("tárgy") or hdr.get("subject")
    sender = hdr.get("feladó") or hdr.get("from")
    folded = "".join(c for c in unicodedata.normalize("NFKD", sender or "") if not unicodedata.combining(c))
    if sender and not re.search(r"szakacs|tommyca", folded, re.I):
        flags.append("author_uncertain")
        row["author"] = None
    if not hdr:
        flags.append("no_mail_header")
    if not row["sent_date"]:
        m = re.search(r"(\d{4})\.(\d{2})\.(\d{2})\.", doc["doc_key"])
        if m:
            row["sent_date"] = "-".join(m.groups())
            flags.append("date_from_filename")
        else:
            flags.append("no_date")
    row["license_notice"] = structure.license_notice
    row["pii_masked"] = structure.pii_masked
    row["removed_json"] = json.dumps(structure.removed, ensure_ascii=False)

    units = []
    for seq, u in enumerate(structure.units):
        text = u.text
        rights = _rights(u.origin, u.source_label, info.variant)
        uflags = []
        if has_residual_pii(text):
            uflags.append("residual_pii")
        if u.origin == "own" and legacy_greek_hits(text) >= 5:
            uflags.append("legacy_greek_suspected")
        units.append({
            "seq": seq, "kind": u.kind, "origin": u.origin, "rights": rights, "heading": u.heading,
            "author": row["author"] if u.origin == "own" else None, "source_label": u.source_label,
            **{k: None for k in ("source_author", "source_work", "source_publisher", "source_key")},
            **source_fields(u), "text": text, "words": _words(text),
            "extra": json.dumps(u.extra, ensure_ascii=False) if u.extra else None,
            "flags": json.dumps(uflags),
        })
        flags.extend(f for f in uflags if f not in flags)

    own = [u for u in units if u["origin"] == "own"]
    row["words_total"] = sum(u["words"] for u in units)
    row["words_own"] = sum(u["words"] for u in own)
    row["units_own"] = len(own)
    row["units_third_party"] = sum(1 for u in units if u["origin"] == "third_party")
    if any(u["kind"] == "trailing" for u in units):
        flags.append("trailing_after_signature")
    if any(u["origin"] in ("mixed", "uncertain") and u["kind"] != "footnotes" for u in units):
        flags.append("mixed_or_uncertain_units")
    if not any(u["kind"] == "outline" for u in units):
        flags.append("no_outline")
    if not own:
        flags.append("no_own_content")
    elif row["units_third_party"] == 0 and row["words_own"] > 3000:
        flags.append("own_unstructured")  # likely missed the own/third-party boundary
    elif len(own) == 1 and own[0]["kind"] == "letter_intro" and own[0]["words"] > 2500:
        flags.append("own_unstructured")
    if "".join(paragraphs).count("�") >= 5:
        flags.append("replacement_chars")
    if row["words_total"] < 100:
        flags.append("very_short")
    if any(u["rights"] == "blocked" for u in units):
        flags.append("blocked_content")
    row["flags"] = flags
    row["status"] = "needs_review" if REVIEW_FLAGS.intersection(flags) else "ok"
    return {"document": row, "passages": passages, "units": units}


def _store(conn: sqlite3.Connection, result: dict, sha: str) -> None:
    d = dict(result["document"])
    d.update(file_sha256=sha, flags=json.dumps(d["flags"]), pipeline_version=PIPELINE_VERSION,
             processed_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    conn.execute("DELETE FROM documents WHERE doc_id = ?", (d["doc_id"],))
    cols = list(d)
    conn.execute(f"INSERT INTO documents ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                 [d[c] for c in cols])
    conn.executemany("INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?)",
                     [(d["doc_id"], *p) for p in result["passages"]])
    for u in result["units"]:
        cols = ["doc_id", *u]
        conn.execute(f"INSERT INTO units ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                     [d["doc_id"], *u.values()])


def _store_error(conn: sqlite3.Connection, doc: dict, sha: str | None, stage: str, exc: Exception) -> None:
    info = parse_doc_key(doc["doc_key"])
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc["doc_id"],))
    conn.execute(
        "INSERT INTO documents (doc_id, doc_key, reference_raw, title, occasion, variant, source_url, "
        "listing_path, format, file_size, file_sha256, status, flags, pipeline_version, processed_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (doc["doc_id"], doc["doc_key"], info.reference_raw, info.title, info.occasion, info.variant, doc["url"],
         doc["listing_path"], doc["format"], doc["size"], sha, "error", json.dumps(["extraction_error"]),
         PIPELINE_VERSION, now))
    conn.execute("INSERT INTO errors VALUES (?,?,?,?)", (doc["doc_id"], stage, f"{type(exc).__name__}: {exc}"[:500], now))


def _dates_from_siblings(conn: sqlite3.Connection) -> None:
    """'limitált' and other re-saved variants lost the mail header; borrow the
    letter date from the dated document with the same pericope and title."""
    rows = conn.execute(
        "SELECT d.doc_id, d.flags, (SELECT s.sent_date FROM documents s WHERE s.reference_raw = d.reference_raw "
        "AND s.title = d.title AND s.sent_date IS NOT NULL AND s.doc_id != d.doc_id "
        "AND s.flags NOT LIKE '%date_from_sibling%' ORDER BY s.sent_date LIMIT 1) "
        "FROM documents d WHERE d.sent_date IS NULL AND d.title IS NOT NULL").fetchall()
    for doc_id, flags, date in rows:
        if date:
            fl = [f for f in json.loads(flags) if f != "no_date"] + ["date_from_sibling"]
            conn.execute("UPDATE documents SET sent_date = ?, flags = ? WHERE doc_id = ?", (date, json.dumps(fl), doc_id))


def build(docs: list[dict], db_path: Path, corpus_dir: Path = CORPUS_DIR, rebuild: bool = False,
          log=print) -> dict:
    conn = connect(db_path)
    stats = {"processed": 0, "skipped": 0, "errors": 0, "missing_file": 0}
    # failed documents are retried on every run; finished ones only when file or pipeline changed
    done = {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT doc_id, file_sha256, pipeline_version FROM documents WHERE status != 'error'")}
    for i, doc in enumerate(docs, 1):
        path = corpus_dir / doc["local_file"]
        if not path.exists():
            stats["missing_file"] += 1
            continue
        sha = _sha256(path)
        if not rebuild and done.get(doc["doc_id"]) == (sha, PIPELINE_VERSION):
            stats["skipped"] += 1
            continue
        try:
            result = process_document(doc, path)
            with conn:
                _store(conn, result, sha)
            stats["processed"] += 1
        except Exception as exc:  # record and continue with the rest
            with conn:
                conn.execute("DELETE FROM errors WHERE doc_id = ?", (doc["doc_id"],))
                _store_error(conn, doc, sha, "process", exc)
            stats["errors"] += 1
        if i % 100 == 0:
            log(f"{i}/{len(docs)}")
    with conn:
        conn.execute("DELETE FROM errors WHERE doc_id IN (SELECT doc_id FROM documents WHERE status != 'error')")
        _dates_from_siblings(conn)
    summary = dict(conn.execute("SELECT status, COUNT(*) FROM documents GROUP BY status").fetchall())
    conn.close()
    stats["db_status"] = summary
    return stats
