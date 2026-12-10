"""IgeFalatok phase-3 prototype: citation validation and source list (offline, no API)."""

from __future__ import annotations

import pytest

from igefalat.ai_input import AidInput, Excerpt
from igefalat.aid import SECTIONS, build_prompt, sources_section, strip_unknown_tags, validate
from igefalat.retrieval import TextusGroup, _partition


def _input() -> AidInput:
    group = TextusGroup("Jer", "Jer.14.7-12", [{"doc_id": "d1", "doc_key": "k", "reference_raw": "Jer 14,7-12."}])
    own = [Excerpt("SZ1", "outline", "Szakács Tamás, „A meg nem bocsátó Isten”, 2012 – vázlatkísérlet", "x", 1,
                   {"doc_id": "d1"})]
    lit = [Excerpt("F1", "commentary", "Jubileumi kommentár", "y", 1, {"source_key": "jubileumi kommentár"})]
    return AidInput(group, "Jer 14,7-12", own, lit)


def _answer(extra: str = "") -> str:
    body = "\n".join(f"## {s}\n- szöveg " + "szó " * 90 + "[SZ1, F1]\n- másik pont [MI]" for s in SECTIONS)
    return body + extra


def test_validate_accepts_tagged_answer():
    v = validate(_answer(), _input())
    assert not v.missing_sections and not v.unknown_tags and not v.untagged_bullets
    assert v.cited == ["SZ1", "F1"] and v.tag_counts == {"SZ": 5, "F": 5, "MI": 5}
    assert 400 <= v.words <= 600


def test_validate_flags_fictitious_and_untagged():
    v = validate(_answer("\n- forrás nélkül\n- kitalált [F9]"), _input())
    assert v.unknown_tags == ["F9"]
    assert v.untagged_bullets == ["- forrás nélkül"]
    assert any("ismeretlen" in p for p in v.problems)


def test_unknown_tags_are_removed_and_sources_rebuilt():
    text = strip_unknown_tags("pont [F9]\npont [F1, F7]\npont [MI]", _input())
    assert text == "pont [ellenőrizetlen]\npont [F1]\npont [MI]"
    src = sources_section(["SZ1", "F1"], _input(), {"d1": "https://example.invalid/d1"})
    assert "[SZ1] Szakács Tamás" in src and "https://example.invalid/d1" in src and "[F1] Jubileumi kommentár" in src


def test_prompt_contains_material_and_sections():
    prompt = build_prompt(_input())
    assert all(f"## {s}" in prompt for s in SECTIONS)
    assert "[SZ1]" in prompt and "[F1]" in prompt


def test_limitalt_duplicate_dropped_and_sword_separated():
    docs = [
        {"doc_id": "a", "doc_key": "a", "title": "Cím", "variant": None, "words_own": 900, "book_id": "Matt",
         "reference_core": "Matt.18.21-35"},
        {"doc_id": "b", "doc_key": "b", "title": "Cím", "variant": "limitált", "words_own": 950, "book_id": "Matt",
         "reference_core": "Matt.18.21-35"},
        {"doc_id": "c", "doc_key": "c", "title": None, "variant": "Textus-SWORD", "words_own": 20, "book_id": "Matt",
         "reference_core": "Matt.18.21-35"},
    ]
    g = _partition(docs)
    assert g.doc_ids == ["a"] and [d["doc_id"] for d in g.dropped] == ["b"] and [d["doc_id"] for d in g.sword] == ["c"]


# ---- phase 4: distribution database ---------------------------------------------------------

import sqlite3  # noqa: E402

from igefalat import aid_store  # noqa: E402
from igefalat.gemini import GeminiResult  # noqa: E402


def _raw_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE passages (doc_id, reading, seq, book_id, start_chapter, start_verse, end_chapter, "
                 "end_verse, canonical)")
    conn.execute("INSERT INTO passages VALUES ('d1', 'core', 0, 'Jer', 14, 7, 14, 12, 'Jer.14.7-12')")
    return conn


def _group_and_input():
    aid_input = _input()
    aid_input.group.documents[0].update(title="A meg nem bocsátó Isten", occasion=None, sent_date="2012",
                                        source_url="https://example.invalid/d1")
    return aid_input.group, aid_input


def _result(text: str, finish: str = "STOP") -> GeminiResult:
    return GeminiResult(text, finish, {"promptTokenCount": 7000, "candidatesTokenCount": 1200}, 4000,
                        "gemini-2.5-flash", "gemini-3.5-flash-lite")


def test_record_has_references_and_no_source_text(tmp_path):
    group, aid_input = _group_and_input()
    row, passages, documents, sources = aid_store.build_record(
        _raw_conn(), group, aid_input, _result(_answer()), prompt_version="v-test", price_in=0.3, price_out=2.5)
    assert row["status"] == "ok" and row["cost_usd"] == pytest.approx((7000 * 0.3 + 1200 * 2.5) / 1e6)
    assert passages == [(0, "Jer", 14, 7, 14, 12, "Jer.14.7-12")]
    assert [s[:2] for s in sources] == [("SZ1", "own"), ("F1", "literature")]
    assert "## Források" in row["markdown"] and "[SZ1] Szakács Tamás" in row["markdown"]
    conn = aid_store.connect(tmp_path / "aids.sqlite3")
    aid_store.store_result(conn, row, passages, documents, sources)
    stored = " ".join(str(v) for r in conn.execute("SELECT * FROM aid_sources") for v in r)
    assert "x" not in stored.split() and "y" not in stored.split()  # excerpt texts are not stored


def test_flagging_and_resume(tmp_path):
    group, aid_input = _group_and_input()
    conn = aid_store.connect(tmp_path / "aids.sqlite3")
    bad = aid_store.build_record(_raw_conn(), group, aid_input, _result("## Homiletikai mag és központi feszültség\n"
                                 "- rövid [F9]", finish="MAX_TOKENS"), prompt_version="v", price_in=0.3, price_out=2.5)
    assert bad[0]["status"] == "flagged"
    assert any("ismeretlen" in p for p in bad[0]["problems"].split('"'))
    assert "finishReason=MAX_TOKENS" in bad[0]["problems"]
    aid_store.store_result(conn, *bad)
    gid = aid_store.group_id(group)
    assert aid_store.done_ids(conn, "v") == {gid} and aid_store.done_ids(conn, "other") == set()
    aid_store.store_error(conn, {**bad[0], "aid_id": gid}, "HTTP 500")  # must not overwrite a finished record
    assert conn.execute("SELECT status FROM aids").fetchone()[0] == "flagged"


def test_error_is_retried_and_attempts_counted(tmp_path):
    group, aid_input = _group_and_input()
    conn = aid_store.connect(tmp_path / "aids.sqlite3")
    base = {"aid_id": aid_store.group_id(group), "reference_label": "Jer 14,7-12", "reference_core": "Jer.14.7-12",
            "book_id": "Jer", "prompt_version": "v", "model": "m"}
    aid_store.store_error(conn, base, "HTTP 503")
    assert aid_store.done_ids(conn, "v") == set()
    rec = aid_store.build_record(_raw_conn(), group, aid_input, _result(_answer()), prompt_version="v",
                                 price_in=0.3, price_out=2.5)
    aid_store.store_result(conn, *rec)
    assert conn.execute("SELECT status, attempts FROM aids").fetchone() == ("ok", 2)
    assert aid_store.spent_usd(conn) == pytest.approx(rec[0]["cost_usd"])


def test_wrapped_bullet_tag_on_continuation_line_counts_as_tagged():
    from igefalat.aid import bullet_items

    text = "## Cím\n- **Irány**  \n  Magyarázat a következő sorban [SZ1].\n- csupasz pont\n\nBekezdés [F1]"
    assert bullet_items(text) == ["- **Irány**  \n  Magyarázat a következő sorban [SZ1].", "- csupasz pont"]
    v = validate(_answer(text), _input())
    assert v.untagged_bullets == ["- csupasz pont"]


def test_retry_keeps_better_version_and_counts_all_costs(tmp_path):
    group, aid_input = _group_and_input()
    conn = aid_store.connect(tmp_path / "aids.sqlite3")
    short = aid_store.build_record(_raw_conn(), group, aid_input, _result("## Homiletikai mag és központi feszültség\n"
                                   "- rövid [SZ1]"), prompt_version="v", price_in=0.3, price_out=2.5)
    aid_store.store_result(conn, *short)
    gid = aid_store.group_id(group)
    assert aid_store.flagged_ids(conn, "v", 2) == {gid}
    # an equally bad retry is discarded but paid for
    assert aid_store.store_retry(conn, *short) is False
    assert conn.execute("SELECT attempts FROM aids").fetchone()[0] == 2
    assert aid_store.spent_usd(conn) == pytest.approx(2 * short[0]["cost_usd"])
    assert aid_store.flagged_ids(conn, "v", 2) == set()
    good = aid_store.build_record(_raw_conn(), group, aid_input, _result(_answer()), prompt_version="v",
                                  price_in=0.3, price_out=2.5)
    assert aid_store.store_retry(conn, *good) is True
    assert conn.execute("SELECT status, attempts FROM aids").fetchone() == ("ok", 3)
    assert aid_store.spent_usd(conn) == pytest.approx(2 * short[0]["cost_usd"] + good[0]["cost_usd"])
    assert aid_store.store_retry(conn, *short) is False  # never downgrade
    assert conn.execute("SELECT status FROM aids").fetchone()[0] == "ok"
