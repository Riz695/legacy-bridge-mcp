from decimal import Decimal

import pytest

from legacy_bridge.connectors.mainframe import FlatFile
from legacy_bridge.protocol.registry import Registry
from legacy_bridge.protocol.session import McpServer, Principal
from legacy_bridge.security.rbac import Policy
from legacy_bridge.tools.hr import register_hr_tools


@pytest.fixture
def payroll(legacy_dir):
    return FlatFile(
        legacy_dir / "mainframe" / "PAYROLL.DAT", legacy_dir / "mainframe" / "PAYROLL.CPY"
    )


@pytest.fixture
def make_session(payroll):
    async def _make(role):
        reg = Registry()
        policy = Policy()
        register_hr_tools(reg, payroll, policy)
        server = McpServer("t", "1", reg, authorizer=policy.can_use_tool)
        s = server.new_session(Principal("p", role))
        await s.handle(
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}},
            }
        )
        return s, server

    return _make


async def call(session, name, args=None):
    resp = await session.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": args or {}},
        }
    )
    return resp["result"]


async def test_lookup_by_last_name_decodes_fields(make_session, payroll):
    first = payroll.records()[0]
    s, _ = await make_session("finance")
    out = (await call(s, "hr_employee_lookup", {"query": first["EMP-LAST-NM"].lower()}))[
        "structuredContent"
    ]
    match = next(e for e in out["employees"] if e["emp_id"] == first["EMP-ID"])
    assert match["name"] == f"{first['EMP-FIRST-NM']} {first['EMP-LAST-NM']}"
    assert match["annual_salary"] == float(first["ANNUAL-SAL"])
    assert match["hire_date"].count("-") == 2  # ISO date, not YYYYMMDD


async def test_lookup_by_employee_id(make_session, payroll):
    first = payroll.records()[0]
    s, _ = await make_session("finance")
    out = (await call(s, "hr_employee_lookup", {"query": str(first["EMP-ID"])}))[
        "structuredContent"
    ]
    assert [e["emp_id"] for e in out["employees"]] == [first["EMP-ID"]]


async def test_analyst_sees_directory_but_not_compensation(make_session, payroll):
    first = payroll.records()[0]
    s, _ = await make_session("analyst")
    out = (await call(s, "hr_employee_lookup", {"query": str(first["EMP-ID"])}))[
        "structuredContent"
    ]
    emp = out["employees"][0]
    assert "annual_salary" not in emp and "ytd_gross" not in emp
    assert "hidden" in out["note"].lower()


async def test_payroll_summary_matches_raw_records(make_session, payroll):
    s, _ = await make_session("finance")
    out = (await call(s, "hr_payroll_summary"))["structuredContent"]
    active = [r for r in payroll.records() if r["EMP-STAT"] == "A"]
    assert out["total_active_headcount"] == len(active)
    assert out["total_annual_salary"] == pytest.approx(float(sum(r["ANNUAL-SAL"] for r in active)))
    dept = {d["department_code"]: d for d in out["departments"]}
    for code in {r["DEPT-CD"] for r in active}:
        members = [r for r in active if r["DEPT-CD"] == code]
        assert dept[code]["headcount"] == len(members)
        avg = sum(r["ANNUAL-SAL"] for r in members) / len(members)
        assert dept[code]["average_salary"] == pytest.approx(float(round(avg, 2)))
        assert isinstance(avg, Decimal)


async def test_payroll_summary_denied_for_analyst(make_session):
    s, _ = await make_session("analyst")
    res = await call(s, "hr_payroll_summary")
    assert res["isError"]


async def test_copybook_resource_is_readable(make_session):
    s, _ = await make_session("analyst")
    resp = await s.handle(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "resources/read",
            "params": {"uri": "legacy://mainframe/copybook/PAYROLL"},
        }
    )
    assert "PIC 9(6)" in resp["result"]["contents"][0]["text"]


async def test_lookup_whole_department_without_search_term(make_session, payroll):
    s, _ = await make_session("analyst")
    out = (await call(s, "hr_employee_lookup", {"department": "FINC"}))["structuredContent"]
    expected = [r for r in payroll.records() if r["DEPT-CD"] == "FINC"]
    assert out["match_count"] == len(expected)


async def test_lookup_needs_query_or_department(make_session):
    s, _ = await make_session("analyst")
    res = await call(s, "hr_employee_lookup", {})
    assert res["isError"]
