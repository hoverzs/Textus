"""Tűrő igehely-bemenet: a nem előírásszerű írásmódok mindhárom értelmezőben ugyanazt a helyet adják."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bible_reference_input import normalize_reference_input  # noqa: E402
from biblical_passage_refs import passage_span  # noqa: E402
from ruf_bible_service import parse_bible_reference  # noqa: E402
from textus_kb.canonical_reference import CanonicalReference  # noqa: E402

# (bemenet, RÚF-könyvkód, fejezet, kezdővers, záróvers, kanonikus alak)
CASES = [
    ("lk 6,39", "LUK", 6, 39, 39, "Luke.6.39"),
    ("LK. 6, 39", "LUK", 6, 39, 39, "Luke.6.39"),
    ("Lk 6 39", "LUK", 6, 39, 39, "Luke.6.39"),
    ("Lk6,39", "LUK", 6, 39, 39, "Luke.6.39"),
    ("Lk 6:39", "LUK", 6, 39, 39, "Luke.6.39"),
    ("Lk 6, 36 - 42", "LUK", 6, 36, 42, "Luke.6.36-42"),
    ("Lk 6,36–42.", "LUK", 6, 36, 42, "Luke.6.36-42"),
    ("Lukács evangéliuma 6,39", "LUK", 6, 39, 39, "Luke.6.39"),
    ("Lukács ev. 6,39", "LUK", 6, 39, 39, "Luke.6.39"),
    ("1. Kor 13,1-13", "1CO", 13, 1, 13, "1Cor.13.1-13"),
    ("I. Kor 13,4", "1CO", 13, 4, 4, "1Cor.13.4"),
    ("II Kor 5,17", "2CO", 5, 17, 17, "2Cor.5.17"),
    ("1 Korinthusiakhoz 13,4", "1CO", 13, 4, 4, "1Cor.13.4"),
    ("Rm 8,28", "ROM", 8, 28, 28, "Rom.8.28"),
    ("Rómaiakhoz írt levél 8,28", "ROM", 8, 28, 28, "Rom.8.28"),
    ("Mt 5,1-12a", "MAT", 5, 1, 12, "Matt.5.1-12"),
    ("Mt 5,1b-12", "MAT", 5, 1, 12, "Matt.5.1-12"),
    ("Jk 1,22", "JAS", 1, 22, 22, "Jas.1.22"),
    ("1Thessz 4,1-8", "1TH", 4, 1, 8, "1Thess.4.1-8"),
    ("II. Tesz 3,10", "2TH", 3, 10, 10, "2Thess.3.10"),
    ("1 Mózes 1,1", "GEN", 1, 1, 1, "Gen.1.1"),
    ("V. Móz 6,4-9", "DEU", 6, 4, 9, "Deut.6.4-9"),
    ("Iz 40,1", "ISA", 40, 1, 1, "Isa.40.1"),
    ("Óz 11,1", "HOS", 11, 1, 1, "Hos.11.1"),
    ("Szof 3,14", "ZEP", 3, 14, 14, "Zeph.3.14"),
    ("zsolt. 23, 1 - 6", "PSA", 23, 1, 6, "Ps.23.1-6"),
    ("ApCsel 2, 1-13", "ACT", 2, 1, 13, "Acts.2.1-13"),
]


@pytest.mark.parametrize("text, code, chapter, v1, v2, canonical", CASES)
def test_all_parsers_agree_on_tolerant_input(text, code, chapter, v1, v2, canonical):
    ruf = parse_bible_reference(text)
    assert (ruf.book.code, ruf.chapter, ruf.verse_start, ruf.verse_end) == (code, chapter, v1, v2)
    span = passage_span(text)
    assert (span.book_code, span.start_chapter, span.start_verse, span.end_chapter, span.end_verse) == (
        code, chapter, v1, chapter, v2)
    assert CanonicalReference.parse(text).canonical_string() == canonical


def test_user_text_is_kept_as_requested_reference():
    assert parse_bible_reference("lk. 6, 39").requested_reference == "lk. 6, 39"


def test_space_separated_chapter_verse_is_not_read_as_one_chapter():
    ref = parse_bible_reference("Lk 6 39")  # korábban: 639. fejezet
    assert (ref.chapter, ref.verse_start) == (6, 39)


def test_single_chapter_book_range_is_verses():
    span = passage_span("Júd 24-25")
    assert (span.start_chapter, span.start_verse, span.end_chapter, span.end_verse) == (1, 24, 1, 25)


def test_exact_forms_and_osis_unchanged():
    assert CanonicalReference.parse("Luke.6.39").canonical_string() == "Luke.6.39"
    assert normalize_reference_input("Jn 3,16") == "Jn 3,16"
    assert normalize_reference_input("Zsolt 23") == "Zsolt 23"
    assert normalize_reference_input("") == ""


@pytest.mark.parametrize("text", ["Ján 3,16", "valami 3,16", "Lk"])
def test_unknown_or_incomplete_input_still_fails_clearly(text):
    with pytest.raises(ValueError):
        parse_bible_reference(text)
