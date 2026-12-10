"""IgeFalatok offline pipeline: references, metadata, extraction, segmentation, build."""

from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from igefalat import DB_PATH, extract
from igefalat.metadata import parse_date, parse_doc_key, parse_source_label
from igefalat.pipeline import build
from igefalat.references import parse_reference
from igefalat.structure import has_residual_pii, segment


# ----------------------------------------------------------------- references
@pytest.mark.parametrize(
    "raw, core, full",
    [
        ("1Móz 1,1-4.(5-)26-31;2,1-4a.", "Gen.1.1-4;Gen.1.26-31;Gen.2.1-4", "Gen.1.1-31;Gen.2.1-4"),
        ("Rm 9,(14-)15-16(-18).", "Rom.9.15-16", "Rom.9.14-18"),
        ("1Jn 2,1-2[-6].", "1John.2.1-2", "1John.2.1-6"),
        ("1Móz 1,26-28.[29-]31.", "Gen.1.26-28;Gen.1.31", "Gen.1.26-31"),
        ("Zsid 7,[[17-]23-]24-27[-28].", "Heb.7.24-27", "Heb.7.17-28"),
        ("Ézs [52,13-]53,1-12.", "Isa.53.1-12", "Isa.52.13-53.12"),
        ("1Kor (12,31-)13,1-13.", "1Cor.13.1-13", "1Cor.12.31-13.13"),
        ("Ézs 26,12.[-18.]19-20[-21].", "Isa.26.12;Isa.26.19-20", "Isa.26.12-21"),
        ("Jer 15,([)10-(])16([)-21(]).", "Jer.15.16", "Jer.15.10-21"),
        ("Jk 2,14-17(-24[-26]).", "Jas.2.14-17", "Jas.2.14-26"),
        ("1Móz 32,14.21b-31.", "Gen.32.14;Gen.32.21-31", "Gen.32.14;Gen.32.21-31"),
        ("Filem [1-]4-16[[-21]-25].", "Phlm.1.4-16", "Phlm.1.1-25"),
        ("1Thessz 4,13-18.", "1Thess.4.13-18", "1Thess.4.13-18"),
    ],
)
def test_reference_core_and_full_readings(raw, core, full):
    ref = parse_reference(raw)
    assert ref.label("core") == core
    assert ref.label("full") == full


def test_reference_flags_and_envelope():
    ref = parse_reference("1Móz 1,1-4.(5-)26-31;2,1-4a.")
    assert ref.has_optional and ref.partial_verses and not ref.whole_chapter
    assert ref.envelope.canonical_string() == "Gen.1.1-2.4"
    whole = parse_reference("Jób 14")
    assert whole.whole_chapter and whole.core[0].end_verse == 999


# ------------------------------------------------------------------- metadata
def test_parse_doc_key_variants():
    info = parse_doc_key("ÓSZ/1 - Tóra/1Móz 11,1-9. - Ellen-Pünkösd és ellen-Bábel - Pünkösd 2. - limitált")
    assert (info.testament, info.book_group) == ("ÓSZ", "Tóra")
    assert info.reference_raw == "1Móz 11,1-9."
    assert info.title == "Ellen-Pünkösd és ellen-Bábel"
    assert info.occasion == "Pünkösd 2."
    assert info.variant == "limitált"
    two_dash = parse_doc_key("ÓSZ/1 - Tóra/2Móz 32,30-34(-35). - Engesztelés talán - és elvégezve - Judica (Böjt 5.)")
    assert two_dash.title == "Engesztelés talán - és elvégezve"
    assert two_dash.occasion == "Judica (Böjt 5.)"
    no_occ = parse_doc_key("ÚSZ/6 - Pál hosszú levelei/Rm 10,12-17. - Üdvösségre halló fül")
    assert no_occ.occasion is None and no_occ.title == "Üdvösségre halló fül"


@pytest.mark.parametrize(
    "value, iso",
    [("2002. október 5. 00:51", "2002-10-05"), ("2015-04-22 06:40", "2015-04-22"),
     ("Fri, 02 Nov 2007 14:39:31 +0100", "2007-11-02"), ("Saturday, October 05, 2002 12:51 AM", "2002-10-05"),
     ("nincs dátum", None)],
)
def test_parse_date(value, iso):
    assert parse_date(value) == iso


def test_parse_source_label():
    sl = parse_source_label("Szabó Andor: Lábam előtt mécses a Te igéd. Kálvin Kiadó")
    assert (sl.author, sl.work, sl.publisher) == ("Szabó Andor", "Lábam előtt mécses a Te igéd", "Kálvin Kiadó")
    assert sl.source_key == "szabó andor: lábam előtt mécses a te igéd"
    no_author = parse_source_label("Jubileumi kommentár. In: BibliaTéka CD-ROM. Arcanum Digitéka Kft.")
    assert no_author.author is None and no_author.source_key == "jubileumi kommentár"
    bang = parse_source_label("Cornelis van der Waal: Kutassátok az Írásokat! Iránytű Kiadó")
    assert bang.work == "Kutassátok az Írásokat!" and bang.publisher == "Iránytű Kiadó"


# ----------------------------------------------------------------- extraction
def test_rtf_codepage_unicode_and_char_style_text():
    rtf = (rb"{\rtf1\ansi\ansicpg1250{\fonttbl{\f0\fcharset238 Times;}{\f1\fcharset161 Greek;}}"
           rb"{\*\generator X;}\f0 Kezd\'f5 \u337?r{\*\cs27\b Jubileumi komment\'e1r}\par\f1 \'e1\par}")
    text = extract.rtf_to_text(rtf)
    assert "Kezdő őr" in text
    assert "Jubileumi kommentár" in text  # OOo '\*\cs' groups must stay visible
    assert "α" in text  # cp1253 font
    assert "Times" not in text and "X;" not in text


def _write_odt(path: Path, paragraphs: list[str]) -> None:
    ns = 'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" ' \
         'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'
    body = "".join(f"<text:p>{p}</text:p>" for p in paragraphs)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {ns}><office:body><office:text>' \
          f"{body}</office:text></office:body></office:document-content>"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("content.xml", xml)


def test_odt_extraction_spaces_and_notes(tmp_path):
    p = tmp_path / "a.odt"
    _write_odt(p, ["Egy<text:s text:c=\"2\"/>kettő<text:note><text:note-citation>1</text:note-citation>"
                   "<text:note-body><text:p>jegyzet</text:p></text:note-body></text:note>", "Második"])
    # runs of spaces are normalised to one; note bodies stay inline in brackets
    assert extract.extract(p, "odt") == ["Egy kettő [jegyzet]", "Második"]


def test_unwrap_joins_hard_wrapped_lines():
    lines = ["Ez egy hosszú, e-mailben tördelt sor, amely a következőben", "folytatódik.", "",
             "(A Szent István Társulati Biblia", "jegyzetei):"]
    assert extract.unwrap(lines) == [
        "Ez egy hosszú, e-mailben tördelt sor, amely a következőben folytatódik.", "",
        "(A Szent István Társulati Biblia jegyzetei):"]


# --------------------------------------------------------------- segmentation
SAMPLE = [
    "Feladó: \"Szakács Tamás\" <tommyca@example.hu>",
    "Címzett: \"FraterNet\" <lista@example.hu>; \"Valaki\" <valaki@example.hu>",
    "Elküldve: 2004. szeptember 24. 0:23",
    "Tárgy: Ám 5,21-24. - Bővizű törvény",
    "",
    "Kedves ’Hallgatók’!",
    "Rövid bevezető levél, hívj a (30) 426-5583 számon.",
    "Áldott és ihletett készülést, igehirdetést-igehallgatást!",
    "Vázlatkísérlet:",
    "Bővizű törvény",
    "Első pont",
    "Második pont",
    "A vázlathoz:",
    "Saját magyarázat a vázlathoz.",
    "Kommentárok: [A színes jelölések értelme: vörös...]",
    "(Szabó Andor: Lábam előtt mécses a Te igéd. Kálvin Kiadó):",
    "Átvett kommentárszöveg.",
    "[KJV] King James Version (1769):",
    "Amos 5:21 I hate, I despise your feast days",
    "Magyar Bibliatársulat Újfordítású Bibliája:",
    "Ám 5,21 Gyűlölöm, megvetem ünnepeiteket",
    "Minden jog fenn nem tartva! E dokumentum a Tommy(©A)®ight szabályai alá esik.",
    "Sálóm-Eiréné-Pax, Üdv:",
    " ___________________.oOOo__( )__oOOo.___________________",
    "| Tommyca - Szakács Tamás |",
    "| 2611 Felsőpetény, Ságvári Endre u. 12. |",
    "| tommyca@example.hu |",
    "[1]\tLábjegyzet a végén.",
]


def test_segment_separates_own_third_party_and_removes_personal_data():
    st = segment(SAMPLE)
    kinds = [(u.kind, u.origin) for u in st.units]
    assert kinds == [
        ("letter_intro", "own"), ("outline", "own"), ("outline_notes", "own"),
        ("commentary", "third_party"), ("bible_text", "third_party"), ("bible_text", "third_party"),
        ("footnotes", "uncertain"),
    ]
    assert st.header["_date"] == "2004-09-24"
    assert st.units[1].extra == {"title": "Bővizű törvény", "points": ["Első pont", "Második pont"]}
    assert st.units[3].source_label == "Szabó Andor: Lábam előtt mécses a Te igéd. Kálvin Kiadó"
    assert st.license_notice.startswith("Minden jog fenn nem tartva")
    everything = "\n".join(u.text for u in st.units)
    assert "@" not in everything and "Felsőpetény" not in everything and "Tommyca" not in everything
    assert "[telefon]" in st.units[0].text and not has_residual_pii(everything)
    assert "Kedves" not in everything and "Áldott és ihletett" not in everything
    assert "színes jelölések" not in everything


def test_segment_header_with_values_on_next_line():
    st = segment(["Tárgy:", "Mt 22,1-14. - Sok és kevés", "Feladó:", "Szakács Tamás <x@example.hu>",
                  "Dátum:", "Fri, 19 Oct 2007 00:40:17 +0200", "Címzett:", "Lista <l@example.hu>",
                  "Kedves Testvérek!", "Saját szöveg."])
    assert st.header["_date"] == "2007-10-19"
    assert [u.text for u in st.units] == ["Saját szöveg."]


def test_segment_signature_box_without_salutation_line():
    st = segment(["Átvett szöveg vége.", "", " \\\\/////", " / _ _ \\",
                  " ___.oOOo__( )__oOOo.___", "| Tommyca - Szakács Tamás |", "| (30) 426-5583 |", " (_/"])
    assert [u.text for u in st.units] == ["Átvett szöveg vége."]


def test_segment_signature_glued_to_paragraph():
    st = segment(["Saját szöveg vége. Sálóm-Eiréné-Pax, Üdv:", "| Tommyca |"])
    assert [u.text for u in st.units] == ["Saját szöveg vége."]


# ---------------------------------------------------------------------- build
def _doc(doc_id, key, fmt):
    return {"doc_id": doc_id, "doc_key": key, "format": fmt, "url": f"https://example.invalid/{doc_id}",
            "listing_path": key + "." + fmt, "modified": "09-Feb-2016 07:43", "size": 1,
            "local_file": f"{doc_id}.{fmt}", "available_formats": [fmt]}


def test_build_is_resumable_and_isolates_failures(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    body = SAMPLE[:14] + ["Hosszabb saját gondolat a textusról. " * 30] + SAMPLE[14:]  # >100 words
    (corpus / "good.txt").write_text("\n".join(body), encoding="utf-8")
    (corpus / "bad.odt").write_bytes(b"not a zip")
    docs = [_doc("good", "ÓSZ/4 - Kis próféták/Ám 5,21-24. - Bővizű törvény - Szentháromság u. 16", "txt"),
            _doc("bad", "ÚSZ/1 - Mt/Mt 5,1-12. - Boldogok - Mindenszentek", "odt")]
    db = tmp_path / "t.sqlite3"
    stats = build(docs, db, corpus_dir=corpus, log=lambda *_: None)
    assert stats["processed"] == 1 and stats["errors"] == 1
    conn = sqlite3.connect(db)
    good = conn.execute("SELECT status, sent_date, reference_core, occasion, words_own FROM documents "
                        "WHERE doc_id='good'").fetchone()
    assert good[:4] == ("ok", "2004-09-24", "Amos.5.21-24", "Szentháromság u. 16") and good[4] > 0
    assert conn.execute("SELECT status FROM documents WHERE doc_id='bad'").fetchone() == ("error",)
    assert conn.execute("SELECT COUNT(*) FROM errors WHERE doc_id='bad'").fetchone() == (1,)
    rights = dict(conn.execute("SELECT kind, rights FROM units WHERE doc_id='good'").fetchall())
    assert rights["outline"] == "permission_granted" and rights["commentary"] == "metadata_only"
    conn.close()
    again = build(docs, db, corpus_dir=corpus, log=lambda *_: None)
    # unchanged finished doc is skipped; the failed one is retried (and fails again)
    assert (again["skipped"], again["processed"], again["errors"]) == (1, 0, 1)


# ------------------------------------------- real corpus (local only, skipped in CI)
@pytest.mark.skipif(not DB_PATH.exists(), reason="local IgeFalatok database not built")
def test_built_corpus_invariants():
    conn = sqlite3.connect(DB_PATH)
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1041
    assert conn.execute("SELECT COUNT(*) FROM documents WHERE reference_core IS NULL").fetchone()[0] == 0
    texts = [t for (t,) in conn.execute("SELECT text FROM units")]
    assert not [t for t in texts if has_residual_pii(t)]
    statuses = {s for (s,) in conn.execute("SELECT DISTINCT status FROM documents")}
    assert statuses <= {"ok", "needs_review", "error"}
    for (flags,) in conn.execute("SELECT flags FROM documents"):
        assert isinstance(json.loads(flags), list)
    conn.close()
