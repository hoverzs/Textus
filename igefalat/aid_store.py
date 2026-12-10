"""Distribution database of synthesized homiletical aids (phase 4).

Separate from the raw corpus database: it holds only the generated aids, their
Bible references, the cited source *metadata* (never source text) and the
prompt version. One row per textus group; generation is resumable because a
group whose row is ``ok``/``flagged`` for the current prompt version is skipped.
"""

from __future__ import annotations

import hashlib
import re
import json
import sqlite3
import time
from pathlib import Path

from igefalat import DATA_DIR

AIDS_DB_PATH = DATA_DIR / "igefalat_aids.sqlite3"
DONE_STATUSES = ("ok", "flagged")

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS aids (
    aid_id TEXT PRIMARY KEY,
    reference_label TEXT NOT NULL,
    reference_core TEXT NOT NULL,
    book_id TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    model TEXT, model_version TEXT,
    status TEXT NOT NULL,              -- ok | flagged | error
    problems TEXT, warnings TEXT,      -- JSON lists
    words INTEGER, tags_own INTEGER, tags_literature INTEGER, tags_ai INTEGER,
    markdown TEXT,                     -- final aid incl. generated source list
    finish_reason TEXT,
    prompt_tokens INTEGER, output_tokens INTEGER, thinking_tokens INTEGER,
    cost_usd REAL, latency_ms INTEGER,
    cost_total_usd REAL,               -- all calls for this group, incl. discarded retries
    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS aid_passages (
    aid_id TEXT NOT NULL REFERENCES aids(aid_id) ON DELETE CASCADE,
    seq INTEGER NOT NULL, book_id TEXT NOT NULL,
    start_chapter INTEGER, start_verse INTEGER, end_chapter INTEGER, end_verse INTEGER,
    canonical TEXT, PRIMARY KEY (aid_id, seq)
);
CREATE INDEX IF NOT EXISTS aid_passages_book ON aid_passages(book_id, start_chapter);
CREATE TABLE IF NOT EXISTS aid_documents (
    aid_id TEXT NOT NULL REFERENCES aids(aid_id) ON DELETE CASCADE,
    doc_id TEXT NOT NULL, reference_raw TEXT, title TEXT, occasion TEXT, sent_date TEXT, source_url TEXT,
    PRIMARY KEY (aid_id, doc_id)
);
CREATE TABLE IF NOT EXISTS aid_sources (
    aid_id TEXT NOT NULL REFERENCES aids(aid_id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    source_type TEXT NOT NULL,         -- own | literature
    label TEXT NOT NULL,
    doc_id TEXT, source_url TEXT, source_key TEXT,
    PRIMARY KEY (aid_id, tag)
);
"""


def group_id(group) -> str:
    digest = hashlib.sha1("|".join(sorted(group.doc_ids)).encode()).hexdigest()[:10]
    return f"{group.reference_core}#{digest}"


def connect(path: Path = AIDS_DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(aids)")}
    if "cost_total_usd" not in cols:  # databases created before retries were tracked
        with conn:
            conn.execute("ALTER TABLE aids ADD COLUMN cost_total_usd REAL")
            conn.execute("UPDATE aids SET cost_total_usd = cost_usd")
    return conn


def set_meta(conn: sqlite3.Connection, **values) -> None:
    with conn:
        conn.executemany("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                         [(k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) for k, v in values.items()])


def done_ids(conn: sqlite3.Connection, prompt_version: str) -> set[str]:
    marks = ",".join("?" * len(DONE_STATUSES))
    return {r[0] for r in conn.execute(
        f"SELECT aid_id FROM aids WHERE prompt_version = ? AND status IN ({marks})", (prompt_version, *DONE_STATUSES))}


def spent_usd(conn: sqlite3.Connection) -> float:
    return conn.execute("SELECT COALESCE(SUM(COALESCE(cost_total_usd, cost_usd)), 0) FROM aids").fetchone()[0]


def flagged_ids(conn: sqlite3.Connection, prompt_version: str, max_attempts: int) -> set[str]:
    """Flagged aids of this prompt version that may still be regenerated."""
    return {r[0] for r in conn.execute(
        "SELECT aid_id FROM aids WHERE prompt_version = ? AND status = 'flagged' AND attempts < ?",
        (prompt_version, max_attempts))}


def quality(status: str, problems: list[str], words: int, word_min: int, word_max: int) -> tuple:
    """Ordering for keeping the better of two versions: ok > fewer problems > closer to the length range."""
    return (status == "ok", -len(problems), -max(0, word_min - (words or 0), (words or 0) - word_max))


def _replace_children(conn, aid_id, passages, documents, sources) -> None:
    for table in ("aid_passages", "aid_documents", "aid_sources"):
        conn.execute(f"DELETE FROM {table} WHERE aid_id = ?", (aid_id,))
    conn.executemany("INSERT INTO aid_passages VALUES (?,?,?,?,?,?,?,?)", [(aid_id, *p) for p in passages])
    conn.executemany("INSERT INTO aid_documents VALUES (?,?,?,?,?,?,?)", [(aid_id, *d) for d in documents])
    conn.executemany("INSERT INTO aid_sources VALUES (?,?,?,?,?,?,?)", [(aid_id, *s) for s in sources])


def store_result(conn: sqlite3.Connection, row: dict, passages, documents, sources) -> None:
    """Upsert one generated aid with its references in a single transaction."""
    row = dict(row, created_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    with conn:
        prev = conn.execute("SELECT attempts, COALESCE(cost_total_usd, cost_usd, 0) FROM aids WHERE aid_id = ?",
                            (row["aid_id"],)).fetchone()
        row["attempts"] = (prev[0] if prev else 0) + 1
        row["cost_total_usd"] = round((prev[1] if prev else 0) + (row.get("cost_usd") or 0), 6)
        cols = ",".join(row)
        conn.execute(f"INSERT OR REPLACE INTO aids ({cols}) VALUES ({','.join('?' * len(row))})", list(row.values()))
        _replace_children(conn, row["aid_id"], passages, documents, sources)


def store_retry(conn: sqlite3.Connection, row: dict, passages, documents, sources) -> bool:
    """Store a regenerated aid only if it is better than the stored one; its cost is counted either way."""
    from igefalat.aid import WORD_MAX, WORD_MIN

    prev = conn.execute("SELECT status, problems, words FROM aids WHERE aid_id = ?", (row["aid_id"],)).fetchone()
    new_q = quality(row["status"], json.loads(row["problems"]), row["words"], WORD_MIN, WORD_MAX)
    if prev is None or prev[0] not in DONE_STATUSES or             new_q > quality(prev[0], json.loads(prev[1] or "[]"), prev[2], WORD_MIN, WORD_MAX):
        store_result(conn, row, passages, documents, sources)
        return True
    with conn:
        conn.execute("UPDATE aids SET attempts = attempts + 1, "
                     "cost_total_usd = COALESCE(cost_total_usd, cost_usd, 0) + ? WHERE aid_id = ?",
                     (row.get("cost_usd") or 0, row["aid_id"]))
    return False


def store_error(conn: sqlite3.Connection, row: dict, error: str) -> None:
    """Record a failed call; the group is retried on the next run (keeps an earlier success intact)."""
    with conn:
        prev = conn.execute("SELECT status, attempts FROM aids WHERE aid_id = ?", (row["aid_id"],)).fetchone()
        if prev and prev[0] in DONE_STATUSES:
            return
        conn.execute(
            "INSERT OR REPLACE INTO aids (aid_id, reference_label, reference_core, book_id, prompt_version, model, "
            "status, error, attempts, created_at) VALUES (?,?,?,?,?,?,'error',?,?,?)",
            (row["aid_id"], row["reference_label"], row["reference_core"], row["book_id"], row["prompt_version"],
             row["model"], error[:1000], (prev[1] if prev else 0) + 1, time.strftime("%Y-%m-%dT%H:%M:%S")))


def build_record(raw_conn: sqlite3.Connection, group, aid_input, result, *, prompt_version: str,
                 price_in: float, price_out: float) -> tuple[dict, list, list, list]:
    """Validate one model answer and turn it into the distribution rows (no source text is copied)."""
    from igefalat.aid import sources_section, strip_unknown_tags, validate

    raw = result.text.strip()
    check = validate(raw, aid_input)
    problems = list(check.problems)
    if result.finish_reason != "STOP":
        problems.append(f"finishReason={result.finish_reason}")
    warnings = [] if check.tag_counts["MI"] else ["nincs [MI] jelölés"]
    cited = [t for t in check.cited if t not in check.unknown_tags]
    urls = {d["doc_id"]: d["source_url"] for d in group.documents}
    markdown = (f"# {aid_input.reference_label} – homiletikai segédanyag\n\n{strip_unknown_tags(raw, aid_input)}\n\n"
                + sources_section(cited, aid_input, urls))
    usage = result.usage or {}
    p_tok = usage.get("promptTokenCount", 0)
    o_tok = usage.get("candidatesTokenCount", 0)
    t_tok = usage.get("thoughtsTokenCount", 0)
    head = group.documents[0]
    row = {
        "aid_id": group_id(group), "reference_label": aid_input.reference_label,
        "reference_core": group.reference_core, "book_id": group.book_id, "prompt_version": prompt_version,
        "model": result.model, "model_version": result.model_version,
        "status": "flagged" if problems else "ok",
        "problems": json.dumps(problems, ensure_ascii=False), "warnings": json.dumps(warnings, ensure_ascii=False),
        "words": check.words, "tags_own": check.tag_counts["SZ"], "tags_literature": check.tag_counts["F"],
        "tags_ai": check.tag_counts["MI"], "markdown": markdown, "finish_reason": result.finish_reason,
        "prompt_tokens": p_tok, "output_tokens": o_tok, "thinking_tokens": t_tok,
        "cost_usd": round((p_tok * price_in + (o_tok + t_tok) * price_out) / 1e6, 6),
        "latency_ms": result.latency_ms, "error": None,
    }
    passages = [tuple(r) for r in raw_conn.execute(
        "SELECT seq, book_id, start_chapter, start_verse, end_chapter, end_verse, canonical FROM passages "
        "WHERE doc_id = ? AND reading = 'core' ORDER BY seq", (head["doc_id"],))]
    documents = [(d["doc_id"], d["reference_raw"], d["title"], d["occasion"], d["sent_date"], d["source_url"])
                 for d in group.documents]
    ex = aid_input.excerpts
    sources = []
    for tag in cited:
        e = ex[tag]
        if tag.startswith("SZ"):
            sources.append((tag, "own", e.label, e.meta.get("doc_id"), urls.get(e.meta.get("doc_id")), None))
        else:
            sources.append((tag, "literature", e.label, None, None, e.meta.get("source_key")))
    return row, passages, documents, sources


# ---- phase 5: finalization (no API calls) -----------------------------------------------------

SCHEMA_VERSION = "1"
_ANY_BRACKET = re.compile(r"\[([^\[\]\n]{1,60})\]")
_TAG_ITEM = re.compile(r"^(SZ\d+|F\d+|MI)$")
_RULE_ITEM = re.compile(r"^\d+(\.\s*szabály)?$")   # leaked prompt-rule number: 7, 7. szabály
_VERSE_ITEM = re.compile(r"^(\d+)\.$")              # verse ordinal used as a citation: 2.


def clean_tag_groups(text: str) -> str:
    """Repair citation brackets that mix in non-source items.

    [SZ2, 7] -> [SZ2]; [7. szabály] / [7] -> [MI]; [2., SZ4] -> (2. v.) [SZ4]; [2.] -> (2. v.).
    Brackets that are not citation-like (e.g. a verse reference [14,7]) are left alone.
    """

    def repl(m: re.Match) -> str:
        items = [i.strip() for i in m.group(1).split(",") if i.strip()]
        if not items or not all(_TAG_ITEM.match(i) or _RULE_ITEM.match(i) or _VERSE_ITEM.match(i) for i in items):
            return m.group(0)
        tags = [i for i in items if _TAG_ITEM.match(i)]
        verses = [_VERSE_ITEM.match(i).group(1) for i in items if _VERSE_ITEM.match(i)]
        if len(tags) == len(items) or (not tags and not verses and len(items) > 1):
            return m.group(0)
        verse_txt = f"({', '.join(verses)}. v.)" if verses else ""
        tag_txt = f"[{', '.join(tags)}]" if tags else ("" if verses else "[MI]")
        return " ".join(x for x in (verse_txt, tag_txt) if x)

    return _ANY_BRACKET.sub(repl, text)


def fix_headings(text: str) -> str:
    """Snap near-miss section headings (model typos) to the canonical ones."""
    import difflib

    from igefalat.aid import SECTIONS

    def repl(m: re.Match) -> str:
        title = m.group(2).strip().rstrip(":")
        if title in SECTIONS or title == "Források":
            return m.group(0)
        best = difflib.get_close_matches(title, SECTIONS, n=1, cutoff=0.8)
        return f"{m.group(1)} {best[0]}" if best else m.group(0)

    return re.sub(r"(?m)^(#{2,3})\s+(.+)$", repl, text)


def finalize(conn: sqlite3.Connection) -> dict:
    """Fix minor form errors in place and reclassify: only structural defects keep a record flagged.

    Length, untagged bullets and already-removed unknown tags become warnings.
    """
    from igefalat.aid import SECTIONS, WORD_MAX, WORD_MIN, _TAG_GROUP, _body_words, bullet_items

    stats = {"text_changed": 0, "ok": 0, "flagged": 0}
    with conn:
        rows = conn.execute("SELECT aid_id, markdown, problems, finish_reason FROM aids "
                            "WHERE status IN ('ok', 'flagged')").fetchall()
        for aid_id, markdown, problems_json, finish in rows:
            head, sep, sources = markdown.partition("\n## Források")
            new_head = fix_headings(clean_tag_groups(head))
            if new_head != head:
                stats["text_changed"] += 1
            old_problems = json.loads(problems_json or "[]")
            problems, warnings = [], []
            missing = [s for s in SECTIONS if not re.search(rf"(?m)^#+\s*{re.escape(s)}", new_head)]
            if missing:
                problems.append(f"hiányzó szakasz: {', '.join(missing)}")
            if finish != "STOP":
                problems.append(f"finishReason={finish}")
            words = _body_words(new_head)
            if not WORD_MIN <= words <= WORD_MAX:
                warnings.append(f"terjedelem {words} szó (cél: {WORD_MIN}–{WORD_MAX})")
            untagged = [i for i in bullet_items(new_head) if not _TAG_GROUP.search(i)
                        and "[ellenőrizetlen]" not in i]
            if untagged:
                warnings.append(f"{len(untagged)} jelöletlen pont")
            warnings += [f"{p} (eltávolítva)" for p in old_problems if p.startswith("ismeretlen hivatkozás")]
            tags = [t.strip() for g in _TAG_GROUP.findall(new_head) for t in g.split(",") if t.strip()]
            if "MI" not in tags:
                warnings.append("nincs [MI] jelölés")
            status = "flagged" if problems else "ok"
            stats[status] += 1
            conn.execute(
                "UPDATE aids SET markdown = ?, status = ?, problems = ?, warnings = ?, words = ?, "
                "tags_own = ?, tags_literature = ?, tags_ai = ? WHERE aid_id = ?",
                (new_head + sep + sources, status, json.dumps(problems, ensure_ascii=False),
                 json.dumps(warnings, ensure_ascii=False), words, sum(t.startswith("SZ") for t in tags),
                 sum(t.startswith("F") for t in tags), tags.count("MI"), aid_id))
    from textus_kb.igefalat_runtime import content_hash

    stats["content_hash"] = content_hash(conn)
    set_meta(conn, schema_version=SCHEMA_VERSION, finalized_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
             aid_count=str(stats["ok"] + stats["flagged"]), content_hash=stats["content_hash"])
    return stats
