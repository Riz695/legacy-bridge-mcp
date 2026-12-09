"""Mainframe flat-file connector: COBOL copybook parser + fixed-width decoder.

Mainframe batch extracts are fixed-width text records. The layout lives in a
COBOL *copybook*: each ``PIC`` clause gives a field's type and width.
Supported clauses (enough for typical ASCII extracts):

* ``PIC X(n)``         alphanumeric, right-padded with spaces
* ``PIC 9(n)``         unsigned zoned decimal integer
* ``PIC 9(n)V99``      unsigned with an *implied* decimal point (no '.' in data)
* ``PIC S9(n)V99``     signed, sign *over-punched* into the last digit

Over-punch: the last digit doubles as the sign. ``{ A..I`` mean +0..+9 and
``} J..R`` mean -0..-9, a leftover from 80-column punch cards.

Packed decimal (``COMP-3``) and binary (``COMP``) need EBCDIC byte handling and
are rejected explicitly rather than mis-read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from legacy_bridge.protocol.registry import ToolError


class CopybookError(ToolError):
    pass


_POSITIVE = "{ABCDEFGHI"
_NEGATIVE = "}JKLMNOPQR"

_FIELD_RE = re.compile(
    r"^\s*(?P<level>\d{2})\s+(?P<name>[A-Z0-9-]+)(?:\s+PIC\s+(?P<pic>[^.]+?))?\s*\.\s*$",
    re.IGNORECASE,
)
_PIC_RE = re.compile(
    r"^(?P<sign>S)?(?P<kind>[9X])\((?P<n>\d+)\)(?:V(?P<dec>9+|9\((?P<decn>\d+)\)))?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Field:
    name: str
    kind: str  # "X" or "9"
    offset: int
    length: int
    scale: int = 0
    signed: bool = False


def decode_zoned(raw: str, *, scale: int, signed: bool) -> Decimal | int:
    """Decode a zoned-decimal string with an implied decimal point."""
    sign = 1
    digits = raw
    last = raw[-1:]
    if signed and last and not last.isdigit():
        if last in _POSITIVE:
            digits = raw[:-1] + str(_POSITIVE.index(last))
        elif last in _NEGATIVE:
            digits = raw[:-1] + str(_NEGATIVE.index(last))
            sign = -1
        else:
            raise CopybookError(f"Invalid over-punch sign character {last!r}")
    if not digits.isdigit():
        raise CopybookError(f"Non-numeric data {raw!r}")
    value = int(digits) * sign
    if scale == 0:
        return value
    return Decimal(value).scaleb(-scale)


class Copybook:
    def __init__(self, fields: list[Field]) -> None:
        self.fields = fields
        self.record_length = sum(f.length for f in fields)

    @classmethod
    def parse(cls, text: str) -> Copybook:
        fields: list[Field] = []
        offset = 0
        for line in text.splitlines():
            # Columns 1-6 are sequence numbers, column 7 '*' marks a comment.
            if len(line) > 6 and line[6] == "*":
                continue
            if not line.strip():
                continue
            match = _FIELD_RE.match(line)
            if not match:
                if "PIC" in line.upper():
                    raise CopybookError(f"Unsupported copybook line: {line.strip()!r}")
                continue
            pic = match.group("pic")
            if pic is None:
                continue  # group item (e.g. 01 PAYROLL-REC.)
            pic = pic.strip().upper()
            if "COMP" in pic:
                raise CopybookError(f"COMP/COMP-3 fields are unsupported: {pic}")
            pm = _PIC_RE.match(pic.replace(" ", ""))
            if not pm:
                raise CopybookError(f"Unsupported PIC clause: {pic}")
            int_digits = int(pm.group("n"))
            dec = pm.group("dec")
            scale = int(pm.group("decn")) if pm.group("decn") else (len(dec) if dec else 0)
            if pm.group("kind").upper() == "X" and (scale or pm.group("sign")):
                raise CopybookError(f"Unsupported PIC clause: {pic}")
            length = int_digits + scale
            fields.append(
                Field(
                    name=match.group("name").upper(),
                    kind=pm.group("kind").upper(),
                    offset=offset,
                    length=length,
                    scale=scale,
                    signed=bool(pm.group("sign")),
                )
            )
            offset += length
        if not fields:
            raise CopybookError("Copybook defines no elementary fields")
        return cls(fields)

    def decode(self, record: str) -> dict[str, Any]:
        record = record.rstrip("\r\n")
        if len(record) != self.record_length:
            raise CopybookError(
                f"Record length {len(record)} does not match copybook length {self.record_length}"
            )
        out: dict[str, Any] = {}
        for f in self.fields:
            if f.name == "FILLER":
                continue
            raw = record[f.offset : f.offset + f.length]
            if f.kind == "X":
                out[f.name] = raw.rstrip()
            else:
                try:
                    out[f.name] = decode_zoned(raw, scale=f.scale, signed=f.signed)
                except CopybookError as exc:
                    raise CopybookError(f"Field {f.name}: {exc}") from exc
        return out


class FlatFile:
    """A fixed-width data set plus its copybook, decoded on every read
    (the mainframe extract is refreshed by a nightly batch job)."""

    def __init__(self, data_path: Path, copybook_path: Path) -> None:
        self.data_path = data_path
        self.copybook_path = copybook_path

    def copybook(self) -> Copybook:
        return Copybook.parse(self.copybook_path.read_text())

    def records(self) -> list[dict[str, Any]]:
        book = self.copybook()
        with self.data_path.open(encoding="ascii") as fh:
            return [book.decode(line) for line in fh if line.strip()]

    def raw_lines(self) -> list[str]:
        return [
            line.rstrip("\n") for line in self.data_path.read_text().splitlines() if line.strip()
        ]
