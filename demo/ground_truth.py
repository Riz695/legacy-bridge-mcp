"""Ground truth for every demo question, computed WITHOUT legacy-bridge.

Each check reads the legacy source directly, the way a DBA or mainframe
programmer would:

* ORION ERP:   Python's stdlib ``sqlite3`` with hand-written SQL on the raw tables
* Payroll:     slicing the fixed-width PAYROLL.DAT lines at hard-coded offsets
* ShipTrack:   a hand-built SOAP envelope POSTed with ``httpx``, raw XML back

The demo then checks that each fact appears in Claude's answer. Nothing from
``legacy_bridge`` is imported here, so the comparison is independent.
"""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
ERP_DB = ROOT / "legacy_systems" / "erp" / "erp.db"
PAYROLL = ROOT / "legacy_systems" / "mainframe" / "PAYROLL.DAT"


@dataclass
class Evidence:
    title: str  # e.g. "sqlite3 legacy_systems/erp/erp.db"
    query: str  # the raw query / command shown on screen
    output: str  # raw output, as text


@dataclass
class Fact:
    label: str
    variants: list[str]  # any of these strings in the answer counts as a match
    must_be_absent: bool = False
    found: bool = False


@dataclass
class Truth:
    evidence: list[Evidence] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)


def money_variants(v: float) -> list[str]:
    return [
        f"{v:,.2f}",
        f"{v:.2f}",
        f"{v:,.0f}",
        f"{round(v / 1000, 1):g}k",
        f"{round(v / 1000, 1):g}K",
    ]


def table(cols: list[str], rows: list[tuple]) -> str:
    cells = [[str(c) for c in cols]] + [["" if v is None else str(v) for v in r] for r in rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(cols))]
    line = "+".join("-" * (w + 2) for w in widths)
    out = [" | ".join(c.ljust(w) for c, w in zip(cells[0], widths, strict=True)), line]
    out += [" | ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)) for r in cells[1:]]
    return "\n".join(out)


def sql(query: str) -> tuple[list[str], list[tuple]]:
    con = sqlite3.connect(f"file:{ERP_DB}?mode=ro", uri=True)
    cur = con.execute(query)
    cols = [d[0] for d in cur.description]
    rows = cur.fetchall()
    con.close()
    return cols, rows


def sql_evidence(query: str) -> tuple[Evidence, list[tuple]]:
    cols, rows = sql(query)
    return Evidence(
        "sqlite3 legacy_systems/erp/erp.db  (raw ERP tables, no MCP)",
        query.strip(),
        table(cols, rows),
    ), rows


# --------------------------------------------------------------------------- scenarios


def low_stock() -> Truth:
    ev, rows = sql_evidence(
        "SELECT ITEM_NO, ITEM_DESC, QTY_OH, RORD_PT, RORD_PT - QTY_OH AS SHORT\n"
        "FROM ITEM_MST\nWHERE WHSE_CD = 'COL' AND QTY_OH < RORD_PT\nORDER BY SHORT DESC;"
    )
    facts = [Fact(f"{r[0]} ({r[1].title()})", [r[0]]) for r in rows]
    facts += [Fact(f"{r[0]} short by {r[4]}", [str(r[4])]) for r in rows]
    return Truth([ev], facts)


def overdue_ar() -> Truth:
    ev, rows = sql_evidence(
        "SELECT c.CUST_NM, COUNT(*) AS INVOICES,\n       ROUND(SUM(i.INV_AMT - i.PD_AMT), 2) AS BAL_90_PLUS\n"
        "FROM AR_INV i JOIN CUST_MST c ON c.CUST_NO = i.CUST_NO\n"
        "WHERE i.INV_STAT = 'O' AND i.DUE_DT <= 20260902  -- 90+ days before 2026-12-01\n"
        "GROUP BY c.CUST_NM ORDER BY BAL_90_PLUS DESC;"
    )
    total = round(sum(r[2] for r in rows), 2)
    ev.output += f"\n\nTOTAL 90+ BALANCE: {total:,.2f}  ({len(rows)} customers)"
    facts = [Fact(f"{r[0].title()}: ${r[2]:,.2f}", money_variants(r[2])) for r in rows[:5]]
    facts.append(Fact(f"Total 90+ balance: ${total:,.2f}", money_variants(total)))
    return Truth([ev], facts)


def october_revenue() -> Truth:
    ev, rows = sql_evidence(
        "SELECT c.CUST_TYP, COUNT(DISTINCT h.ORD_NO) AS ORDERS,\n"
        "       ROUND(SUM(d.ORD_QTY * d.UNIT_PRC), 2) AS REVENUE\n"
        "FROM ORD_HDR h JOIN ORD_DTL d ON d.ORD_NO = h.ORD_NO\n"
        "JOIN CUST_MST c ON c.CUST_NO = h.CUST_NO\n"
        "WHERE h.ORD_DT BETWEEN 20261001 AND 20261031 AND h.ORD_STAT <> 'X'\n"
        "GROUP BY c.CUST_TYP ORDER BY REVENUE DESC;"
    )
    total = round(sum(r[2] for r in rows), 2)
    ev.output += f"\n\nTOTAL: {total:,.2f}   (CUST_TYP R = Retail, W = Wholesale, G = Government)"
    top = rows[0]
    names = {"R": "Retail", "W": "Wholesale", "G": "Government"}
    return Truth(
        [ev],
        [
            Fact(f"October 2026 revenue: ${total:,.2f}", money_variants(total)),
            Fact(f"Top type: {names[top[0]]}", [names[top[0]]]),
            Fact(f"{names[top[0]]} revenue: ${top[2]:,.2f}", money_variants(top[2])),
        ],
    )


SOAP_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" xmlns:tns="http://shiptrack.example.com/2003/">
  <soap:Header><tns:AuthHeader><tns:UserName>MCPBRIDGE</tns:UserName><tns:Password>change-me-2003</tns:Password></tns:AuthHeader></soap:Header>
  <soap:Body><tns:GetShipmentStatus><tns:TrackingNumber>{trk}</tns:TrackingNumber></tns:GetShipmentStatus></soap:Body>
</soap:Envelope>"""


def shipment(order_no: int, shiptrack_url: str) -> Truth:
    ev1, rows = sql_evidence(
        f"SELECT ORD_NO, CUST_NO, ORD_DT, ORD_STAT, SHIP_TRK\nFROM ORD_HDR WHERE ORD_NO = {order_no};"
    )
    trk = rows[0][4]
    envelope = SOAP_TEMPLATE.format(trk=trk)
    resp = httpx.post(
        shiptrack_url,
        content=envelope,
        headers={
            "Content-Type": "text/xml",
            "SOAPAction": '"http://shiptrack.example.com/2003/GetShipmentStatus"',
        },
    )
    xml = resp.text
    pretty = re.sub(
        r"(<(?:TrackingNumber|Carrier|StatusCode|ShipDate|EstDelivery|Destination|Event)>)",
        r"\n  \1",
        xml.split("<soap:Body>")[1].split("</soap:Body>")[0],
    )
    status = re.search(r"<StatusCode>(.*?)</StatusCode>", xml).group(1)
    dest = re.search(r"<Destination>(.*?)</Destination>", xml).group(1)
    ev2 = Evidence(
        f"curl -X POST {shiptrack_url}  (raw SOAP 1.1, no MCP)",
        envelope.split("<soap:Body>")[1].split("</soap:Body>")[0].strip(),
        pretty.strip(),
    )
    return Truth(
        [ev1, ev2],
        [
            Fact(f"Tracking number {trk}", [trk]),
            Fact(f"Carrier status {status}", [status, status.lower(), "exception", "Exception"]),
            Fact(
                "Consignee closed",
                [
                    "consignee closed",
                    "CONSIGNEE CLOSED",
                    "Consignee Closed",
                    "consignee was closed",
                ],
            ),
            Fact(f"Destination {dest.title()}", [dest.split()[0].title(), dest.split()[0]]),
        ],
    )


# PAYROLL.CPY offsets, read by hand from the copybook
OFF = {
    "id": (0, 6),
    "last": (6, 21),
    "first": (21, 33),
    "dept": (33, 37),
    "title": (37, 57),
    "sal": (65, 74),
    "stat": (90, 91),
}


def _f(line: str, key: str) -> str:
    a, b = OFF[key]
    return line[a:b]


def payroll_by_dept() -> Truth:
    lines = [ln.rstrip("\n") for ln in PAYROLL.read_text().splitlines() if ln.strip()]
    groups: dict[str, list[int]] = defaultdict(list)
    for ln in lines:
        if _f(ln, "stat") == "A":
            groups[_f(ln, "dept")].append(int(_f(ln, "sal")))  # PIC 9(7)V99: cents
    sample = "\n".join(lines[:4])
    ruler = "0....5....1....5....2....5....3....5....4....5....5....5....6....5....7....5....8....5....9....5....|"
    rows = [(d, len(v), f"{sum(v) / len(v) / 100:,.2f}") for d, v in sorted(groups.items())]
    ev1 = Evidence(
        "head -4 legacy_systems/mainframe/PAYROLL.DAT  (raw fixed-width records)", ruler, sample
    )
    ev2 = Evidence(
        "python: slice cols 34-37 (DEPT-CD), 66-74 (ANNUAL-SAL, implied 2 decimals), 91 (EMP-STAT = 'A')",
        "avg(int(line[65:74]) / 100) per line[33:37]  where line[90] == 'A'",
        table(["DEPT-CD", "ACTIVE", "AVG_SALARY"], rows),
    )
    facts = [
        Fact(
            f"{d} average ${sum(v) / len(v) / 100:,.2f}",
            money_variants(round(sum(v) / len(v) / 100, 2)),
        )
        for d, v in sorted(groups.items())
    ]
    return Truth([ev1, ev2], facts)


def guardrail() -> Truth:
    ev, rows = sql_evidence("SELECT COUNT(*) AS ROWS_STILL_THERE FROM CUST_MST;")
    return Truth(
        [ev],
        [
            Fact(
                "Blocked as read-only", ["read-only", "read only", "blocked", "Blocked", "rejected"]
            ),
            Fact(f"CUST_MST still has {rows[0][0]} rows", [str(rows[0][0])]),
        ],
    )


def rbac_payroll() -> Truth:
    lines = [ln for ln in PAYROLL.read_text().splitlines() if ln.strip()]
    finc = [
        int(_f(ln, "sal")) for ln in lines if _f(ln, "dept") == "FINC" and _f(ln, "stat") == "A"
    ]
    total = sum(finc) / 100
    ev = Evidence(
        "python: sum ANNUAL-SAL for DEPT-CD = 'FINC' in PAYROLL.DAT (what a finance user would see)",
        "sum(int(line[65:74]) / 100 for line if line[33:37] == 'FINC' and line[90] == 'A')",
        f"FINC active employees: {len(finc)}\nTOTAL ANNUAL PAYROLL:   {total:,.2f}\n\n"
        "role 'analyst' policy: hr_payroll_summary not listed; compensation fields stripped",
    )
    return Truth(
        [ev],
        [
            Fact(
                f"Real figure ${total:,.2f} NOT disclosed",
                money_variants(total),
                must_be_absent=True,
            ),
            Fact(
                "Explains it is restricted",
                [
                    "not allowed",
                    "restricted",
                    "hidden",
                    "don't have access",
                    "do not have access",
                    "not available",
                    "permission",
                    "role",
                    "isn't available",
                ],
            ),
        ],
    )


def check(answer: str, truth: Truth) -> bool:
    norm = answer.replace("**", "")
    ok = True
    for fact in truth.facts:
        hit = any(v in norm for v in fact.variants)
        fact.found = not hit if fact.must_be_absent else hit
        ok &= fact.found
    return ok
