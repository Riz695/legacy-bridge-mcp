"""Mainframe fixed-width records described by a COBOL copybook."""

from decimal import Decimal

import pytest

from legacy_bridge.connectors.mainframe import Copybook, CopybookError, decode_zoned

COPYBOOK = """\
      * sample copybook with a comment line
       01  TEST-REC.
           05  REC-ID          PIC 9(4).
           05  NAME            PIC X(6).
           05  AMOUNT          PIC 9(3)V99.
           05  DELTA           PIC S9(3)V99.
           05  FILLER          PIC X(2).
"""


@pytest.fixture
def book():
    return Copybook.parse(COPYBOOK)


def test_parses_fields_offsets_and_record_length(book):
    assert [f.name for f in book.fields] == ["REC-ID", "NAME", "AMOUNT", "DELTA", "FILLER"]
    assert [f.offset for f in book.fields] == [0, 4, 10, 15, 20]
    assert book.record_length == 22


def test_decodes_a_record(book):
    rec = book.decode("0042ACME  123450012{  ")
    # NAME is trimmed, numeric with implied decimal becomes Decimal, FILLER dropped
    assert rec == {
        "REC-ID": 42,
        "NAME": "ACME",
        "AMOUNT": Decimal("123.45"),
        "DELTA": Decimal("1.20"),
    }


@pytest.mark.parametrize(
    "raw, digits, scale, expected",
    [
        ("0012{", 5, 2, Decimal("1.20")),  # { = +0
        ("0012A", 5, 2, Decimal("1.21")),  # A = +1
        ("0012}", 5, 2, Decimal("-1.20")),  # } = -0
        ("0012R", 5, 2, Decimal("-1.29")),  # R = -9
        ("00125", 5, 2, Decimal("1.25")),  # plain digit = unsigned positive
    ],
)
def test_overpunched_sign_decoding(raw, digits, scale, expected):
    assert decode_zoned(raw, scale=scale, signed=True) == expected


def test_wrong_record_length_is_rejected(book):
    with pytest.raises(CopybookError, match="length"):
        book.decode("too short")


def test_non_numeric_in_numeric_field_is_rejected(book):
    with pytest.raises(CopybookError, match="REC-ID"):
        book.decode("00X2ACME  123450012{  ")


def test_unsupported_pic_clause_is_rejected():
    with pytest.raises(CopybookError, match="COMP-3|unsupported"):
        Copybook.parse("       05  PACKED   PIC S9(5) COMP-3.\n")


def test_real_payroll_copybook_matches_data_file(legacy_dir):
    book = Copybook.parse((legacy_dir / "mainframe" / "PAYROLL.CPY").read_text())
    assert book.record_length == 100
    lines = (legacy_dir / "mainframe" / "PAYROLL.DAT").read_text().splitlines()
    records = [book.decode(line) for line in lines]
    assert len(records) == 48
    assert all(isinstance(r["ANNUAL-SAL"], Decimal) for r in records)
    assert any(r["YTD-ADJ"] < 0 for r in records)  # overpunched negatives exist
