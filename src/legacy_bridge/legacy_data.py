"""Deterministic fake data for the simulated legacy systems.

Everything is generated from a fixed random seed and a fixed anchor date, so
the demo video, the docs and the tests always see the same numbers.

* ORION ERP (SQL): customers, items, orders, order lines, AR invoices.
* PAYROLL.DAT (mainframe): fixed-width COBOL records described by PAYROLL.CPY.
* shipments.json: the backing store of the ShipTrack 2003 SOAP mock.
"""

from __future__ import annotations

import json
import random
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import create_engine, text

REPO_ROOT = Path(__file__).resolve().parents[2]
LEGACY_DIR = REPO_ROOT / "legacy_systems"
SCHEMA_SQL = LEGACY_DIR / "erp" / "schema.sql"

ANCHOR = date(2026, 12, 1)  # data runs up to the end of November 2026
START = date(2025, 1, 2)
SEED = 1994  # the year ORION went live

TABLES_IN_DROP_ORDER = ("AR_INV", "ORD_DTL", "ORD_HDR", "ITEM_MST", "CUST_MST")

_NAME_A = [
    "Acme",
    "Bluewater",
    "Cardinal",
    "Delta",
    "Evergreen",
    "Frontier",
    "Granite",
    "Harbor",
    "Ironwood",
    "Jupiter",
    "Keystone",
    "Lakeside",
    "Midland",
    "Northstar",
    "Oakridge",
    "Pioneer",
    "Quarry",
    "Redline",
    "Summit",
    "Tristate",
    "Union",
    "Valley",
    "Westfield",
    "Yellowstone",
    "Zenith",
    "Allied",
    "Beacon",
    "Coastal",
    "Dominion",
    "Eastgate",
]
_NAME_B = [
    "Fabrication",
    "Mechanical",
    "Builders",
    "Electric",
    "Hardware",
    "Plumbing",
    "Construction",
    "Maintenance",
    "Contractors",
    "Facilities",
    "Supply Co",
    "Industries",
    "Welding",
    "HVAC",
]
_CITIES = [
    ("COLUMBUS", "OH"),
    ("DAYTON", "OH"),
    ("TOLEDO", "OH"),
    ("PITTSBURGH", "PA"),
    ("ERIE", "PA"),
    ("DETROIT", "MI"),
    ("LANSING", "MI"),
    ("INDIANAPOLIS", "IN"),
    ("LOUISVILLE", "KY"),
    ("CHICAGO", "IL"),
    ("PEORIA", "IL"),
    ("MILWAUKEE", "WI"),
]
_ITEMS = [
    ("HEX BOLT 1/2-13 X 2 ZINC", "BX", 18.40),
    ("HEX NUT 1/2-13 ZINC", "BX", 9.75),
    ("FLAT WASHER 1/2 SAE", "BX", 6.20),
    ("LAG SCREW 3/8 X 4", "BX", 22.10),
    ("ANCHOR WEDGE 1/2 X 4-1/4", "BX", 41.00),
    ("THREADED ROD 1/2-13 X 6FT", "EA", 7.85),
    ("PIPE BLACK 1IN X 21FT", "EA", 54.30),
    ("PIPE ELBOW 1IN 90DEG", "EA", 3.15),
    ("BALL VALVE 1IN BRASS", "EA", 24.90),
    ("PVC PIPE 2IN SCH40 10FT", "EA", 11.60),
    ("COPPER TUBE 3/4 TYPE L", "FT", 4.45),
    ("WIRE THHN 12AWG BLK", "FT", 0.42),
    ("WIRE THHN 10AWG RED", "FT", 0.66),
    ("CONDUIT EMT 3/4 X 10FT", "EA", 8.95),
    ("BREAKER 20A 1P", "EA", 12.75),
    ("JUNCTION BOX 4IN SQ", "EA", 2.85),
    ("LED HIGH BAY 150W", "EA", 139.00),
    ("SAFETY GLASSES CLEAR", "BX", 31.20),
    ("NITRILE GLOVES L", "CS", 64.50),
    ("HARD HAT TYPE II", "EA", 23.40),
    ("HI-VIS VEST CL2 XL", "EA", 9.10),
    ("GRINDING DISC 4-1/2", "BX", 27.80),
    ("CUT-OFF WHEEL 14IN", "EA", 6.95),
    ("DRILL BIT SET HSS 29PC", "EA", 48.60),
    ("WELD ROD 7018 1/8 10LB", "BX", 38.25),
    ("MIG WIRE ER70S-6 .035", "EA", 79.90),
    ("ARGON MIX CYL EXCHANGE", "EA", 92.00),
    ("SHOP TOWELS ROLL", "CS", 44.30),
    ("DEGREASER 1GAL", "EA", 17.65),
    ("WD-40 STYLE LUBE 12OZ", "CS", 52.80),
    ("DUCT TAPE 2IN SILVER", "CS", 71.40),
    ("ZIP TIES 11IN BLK", "BX", 12.30),
    ("PALLET JACK WHEEL", "EA", 36.75),
    ("CHAIN 3/8 GR70", "FT", 5.20),
    ("SHACKLE 1/2 SCREW PIN", "EA", 8.40),
    ("RATCHET STRAP 2IN 27FT", "EA", 19.90),
    ("LADDER 8FT FIBERGLASS", "EA", 189.00),
    ("FIRE EXTINGUISHER ABC 10LB", "EA", 74.50),
    ("FIRST AID KIT 50P", "EA", 46.20),
    ("SPILL KIT 20GAL", "EA", 158.00),
]
_LAST = [
    "MILLER",
    "JOHNSON",
    "GARCIA",
    "NGUYEN",
    "PATEL",
    "KOWALSKI",
    "OBRIEN",
    "SMITH",
    "LEE",
    "HERNANDEZ",
    "WASHINGTON",
    "SCHMIDT",
    "ROSSI",
    "MURPHY",
    "KIM",
    "OKAFOR",
    "LARSEN",
    "BROOKS",
    "CHEN",
    "DIAZ",
]
_FIRST = [
    "JAMES",
    "MARIA",
    "ROBERT",
    "LINDA",
    "DAVID",
    "AISHA",
    "MICHAEL",
    "SOFIA",
    "DANIEL",
    "GRACE",
    "KEVIN",
    "PRIYA",
    "THOMAS",
    "ELENA",
    "ANDRE",
    "NOOR",
    "CARLOS",
    "HANNAH",
]
_DEPTS = {
    "SALE": ["ACCOUNT MANAGER", "INSIDE SALES REP", "SALES DIRECTOR"],
    "WHSE": ["WAREHOUSE ASSOCIATE", "FORKLIFT OPERATOR", "WAREHOUSE LEAD"],
    "FINC": ["AR SPECIALIST", "STAFF ACCOUNTANT", "CONTROLLER"],
    "ITSV": ["SYSTEMS ANALYST", "AS400 PROGRAMMER", "IT MANAGER"],
    "PURC": ["BUYER", "PURCHASING MANAGER"],
}


def ymd(d: date) -> int:
    return d.year * 10000 + d.month * 100 + d.day


def from_ymd(value: int) -> date:
    return date(value // 10000, value // 100 % 100, value % 100)


def _schema_statements() -> list[str]:
    body = "\n".join(line.split("--", 1)[0] for line in SCHEMA_SQL.read_text().splitlines())
    return [s.strip() for s in body.split(";") if s.strip()]


def seed_erp(url: str) -> None:
    """(Re)create and fill the ORION ERP tables at ``url`` (SQLite or Postgres)."""
    rng = random.Random(SEED)
    engine = create_engine(url)

    customers = []
    used_names: set[str] = set()
    for i in range(60):
        while True:
            name = f"{rng.choice(_NAME_A)} {rng.choice(_NAME_B)}".upper()
            if name not in used_names:
                used_names.add(name)
                break
        city, st = rng.choice(_CITIES)
        customers.append(
            {
                "CUST_NO": 100100 + i * 7,
                "CUST_NM": name,
                "CUST_TYP": rng.choices("RWG", weights=[3, 6, 1])[0],
                "CITY_NM": city,
                "ST_CD": st,
                "CR_LMT": rng.choice([5000, 10000, 15000, 25000, 50000, 75000]),
                "STAT_CD": "A",
                "CRT_DT": ymd(date(1994, 3, 1) + timedelta(days=rng.randint(0, 11000))),
            }
        )
    # A handful of customers who pay late; the AR team cares about them.
    slow_payers = set(rng.sample([c["CUST_NO"] for c in customers], 6))
    for c in customers:
        if c["CUST_NO"] in slow_payers and rng.random() < 0.5:
            c["STAT_CD"] = "H"
    for c in rng.sample(customers, 4):
        if c["CUST_NO"] not in slow_payers:
            c["STAT_CD"] = "I"

    items = []
    for i, (desc, uom, price) in enumerate(_ITEMS):
        reorder = rng.choice([20, 40, 50, 100, 200, 500])
        on_hand = (
            rng.randint(0, reorder - 1)
            if rng.random() < 0.25
            else rng.randint(reorder, reorder * 6)
        )
        items.append(
            {
                "ITEM_NO": f"{['FST', 'PLB', 'ELC', 'SAF', 'ABR', 'WLD', 'JAN', 'RIG', 'GEN'][i // 5]}-{1000 + i * 13}",
                "ITEM_DESC": desc,
                "UOM_CD": uom,
                "UNIT_PRC": price,
                "QTY_OH": on_hand,
                "RORD_PT": reorder,
                "WHSE_CD": rng.choice(["COL", "COL", "PIT", "DET"]),
            }
        )

    active = [c for c in customers if c["STAT_CD"] != "I"]
    orders, lines, invoices = [], [], []
    span = (ANCHOR - timedelta(days=1) - START).days
    order_dates = sorted(START + timedelta(days=rng.randint(0, span)) for _ in range(480))
    inv_no = 700001
    for n, odate in enumerate(order_dates):
        cust = rng.choice(active)
        age = (ANCHOR - odate).days
        if rng.random() < 0.03:
            status = "X"
        elif age > 20:
            status = "I"
        elif age > 6:
            status = rng.choice("SI")
        else:
            status = rng.choice("OS")
        ord_no = 500001 + n
        tracking = f"1ST{rng.randint(10**9, 10**10 - 1)}" if status in "SI" else None
        orders.append(
            {
                "ORD_NO": ord_no,
                "CUST_NO": cust["CUST_NO"],
                "ORD_DT": ymd(odate),
                "ORD_STAT": status,
                "SHIP_TRK": tracking,
            }
        )
        total_cents = 0
        for ln in range(1, rng.randint(1, 5) + 1):
            item = rng.choice(items)
            qty = rng.randint(1, 40) * (10 if item["UOM_CD"] == "FT" else 1)
            price_cents = round(item["UNIT_PRC"] * 100)
            if cust["CUST_TYP"] == "W":
                price_cents = round(price_cents * 0.9)  # wholesale discount
            lines.append(
                {
                    "ORD_NO": ord_no,
                    "LN_NO": ln,
                    "ITEM_NO": item["ITEM_NO"],
                    "ORD_QTY": qty,
                    "UNIT_PRC": price_cents / 100,
                }
            )
            total_cents += qty * price_cents
        if status == "I":
            inv_date = odate + timedelta(days=rng.randint(1, 4))
            due = inv_date + timedelta(days=30)
            days_past_due = (ANCHOR - due).days
            slow = cust["CUST_NO"] in slow_payers
            if days_past_due < 0:
                paid_frac = 0.0 if rng.random() < 0.7 else 1.0
            elif slow:
                paid_frac = rng.choice([0.0, 0.0, 0.0, 0.5, 1.0]) if days_past_due < 300 else 1.0
            else:
                paid_frac = 1.0 if rng.random() < 0.97 else 0.0
            paid_cents = round(total_cents * paid_frac)
            invoices.append(
                {
                    "INV_NO": inv_no,
                    "ORD_NO": ord_no,
                    "CUST_NO": cust["CUST_NO"],
                    "INV_DT": ymd(inv_date),
                    "DUE_DT": ymd(due),
                    "INV_AMT": total_cents / 100,
                    "PD_AMT": paid_cents / 100,
                    "INV_STAT": "P" if paid_cents >= total_cents else "O",
                }
            )
            inv_no += 1

    with engine.begin() as conn:
        for table in TABLES_IN_DROP_ORDER:
            conn.execute(text(f"DROP TABLE IF EXISTS {table}"))
        for stmt in _schema_statements():
            conn.execute(text(stmt))
        for table, rows in (
            ("CUST_MST", customers),
            ("ITEM_MST", items),
            ("ORD_HDR", orders),
            ("ORD_DTL", lines),
            ("AR_INV", invoices),
        ):
            cols = list(rows[0])
            conn.execute(
                text(
                    f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})"
                ),
                rows,
            )
    engine.dispose()


# --------------------------------------------------------------------------- mainframe

PAYROLL_COPYBOOK = """\
      *================================================================*
      * PAYROLL.CPY   ACME INDUSTRIAL SUPPLY - PAYROLL MASTER RECORD   *
      * WRITTEN 1991-04-12 BY D.KOWALSKI   LAST CHANGE 2009-08-30      *
      * RECORD LENGTH 100, FIXED, EBCDIC ON HOST / ASCII ON EXTRACT    *
      *================================================================*
       01  PAYROLL-REC.
           05  EMP-ID              PIC 9(6).
           05  EMP-LAST-NM         PIC X(15).
           05  EMP-FIRST-NM        PIC X(12).
           05  DEPT-CD             PIC X(4).
           05  JOB-TITLE           PIC X(20).
           05  HIRE-DT             PIC 9(8).
           05  ANNUAL-SAL          PIC 9(7)V99.
           05  YTD-GROSS           PIC 9(7)V99.
           05  YTD-ADJ             PIC S9(5)V99.
           05  EMP-STAT            PIC X(1).
           05  FILLER              PIC X(9).
"""


def _overpunch(value_cents: int, digits: int) -> str:
    """Zoned decimal with the sign 'over-punched' into the last digit (COBOL S9)."""
    positive = "{ABCDEFGHI"
    negative = "}JKLMNOPQR"
    body = f"{abs(value_cents):0{digits}d}"
    table = negative if value_cents < 0 else positive
    return body[:-1] + table[int(body[-1])]


def seed_payroll(directory: Path) -> Path:
    rng = random.Random(SEED + 1)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "PAYROLL.CPY").write_text(PAYROLL_COPYBOOK)
    salary_band = {
        "SALE": (52, 140),
        "WHSE": (38, 62),
        "FINC": (55, 150),
        "ITSV": (68, 155),
        "PURC": (50, 110),
    }
    records = []
    used = set()
    for i in range(48):
        while True:
            first, last = rng.choice(_FIRST), rng.choice(_LAST)
            if (first, last) not in used:
                used.add((first, last))
                break
        dept = rng.choice(list(_DEPTS))
        title = rng.choice(_DEPTS[dept])
        lo, hi = salary_band[dept]
        salary_cents = rng.randint(lo, hi) * 100_000 + rng.choice([0, 25_000, 50_000])
        status = "T" if rng.random() < 0.08 else ("L" if rng.random() < 0.05 else "A")
        ytd_gross = (
            round(salary_cents * (11 / 12))
            if status == "A"
            else round(salary_cents * rng.uniform(0.2, 0.8))
        )
        adj = rng.choice([0, 0, 0, 0, rng.randint(-150_000, 250_000)])
        hire = date(1985, 1, 1) + timedelta(days=rng.randint(0, 14000))
        rec = (
            f"{204100 + i * 3:06d}"
            f"{last:<15.15}"
            f"{first:<12.12}"
            f"{dept:<4}"
            f"{title:<20.20}"
            f"{ymd(hire):08d}"
            f"{salary_cents:09d}"
            f"{ytd_gross:09d}"
            f"{_overpunch(adj, 7)}"
            f"{status}"
            f"{'':9}"
        )
        assert len(rec) == 100, len(rec)
        records.append(rec)
    path = directory / "PAYROLL.DAT"
    path.write_text("\n".join(records) + "\n")
    return path


# --------------------------------------------------------------------------- SOAP mock data


def seed_shipments(erp_url: str, path: Path) -> Path:
    """Create the ShipTrack store for every tracking number found in the ERP."""
    rng = random.Random(SEED + 2)
    engine = create_engine(erp_url)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT h.ORD_NO, h.ORD_DT, h.SHIP_TRK, c.CITY_NM, c.ST_CD FROM ORD_HDR h "
                "JOIN CUST_MST c ON c.CUST_NO = h.CUST_NO "
                "WHERE h.SHIP_TRK IS NOT NULL ORDER BY h.ORD_NO"
            )
        ).all()
    engine.dispose()
    store = {}
    for ord_no, ord_dt, trk, city, st in rows:
        shipped = from_ymd(ord_dt) + timedelta(days=rng.randint(1, 3))
        transit = rng.randint(2, 6)
        age = (ANCHOR - shipped).days
        carrier = rng.choice(["ROADWAY FREIGHT", "OHIO VALLEY LTL", "GREAT LAKES XPRESS"])
        events = [
            {"date": shipped.isoformat(), "code": "PU", "desc": "PICKED UP", "loc": "COLUMBUS OH"}
        ]
        if age >= 1:
            events.append(
                {
                    "date": (shipped + timedelta(days=1)).isoformat(),
                    "code": "IT",
                    "desc": "IN TRANSIT",
                    "loc": "TERMINAL HUB",
                }
            )
        if age >= transit:
            if rng.random() < 0.06:
                events.append(
                    {
                        "date": (shipped + timedelta(days=transit)).isoformat(),
                        "code": "EX",
                        "desc": "DELIVERY EXCEPTION - CONSIGNEE CLOSED",
                        "loc": f"{city} {st}",
                    }
                )
            else:
                events.append(
                    {
                        "date": (shipped + timedelta(days=transit)).isoformat(),
                        "code": "DL",
                        "desc": "DELIVERED",
                        "loc": f"{city} {st}",
                    }
                )
        status = {"PU": "PICKED_UP", "IT": "IN_TRANSIT", "DL": "DELIVERED", "EX": "EXCEPTION"}[
            events[-1]["code"]
        ]
        store[trk] = {
            "tracking": trk,
            "order": ord_no,
            "carrier": carrier,
            "status": status,
            "ship_date": shipped.isoformat(),
            "eta": (shipped + timedelta(days=transit)).isoformat(),
            "destination": f"{city} {st}",
            "events": events,
        }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(store, indent=1, sort_keys=True))
    return path


def seed_all(erp_url: str, legacy_dir: Path = LEGACY_DIR) -> None:
    seed_erp(erp_url)
    seed_payroll(legacy_dir / "mainframe")
    seed_shipments(erp_url, legacy_dir / "soap_mock" / "shipments.json")
