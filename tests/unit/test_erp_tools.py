"""ERP tools, exercised through the real protocol session.

Expected values are computed with independent raw SQL against the legacy
tables, the same way the demo verifies Claude's answers.
"""

from datetime import date

import pytest
from sqlalchemy import create_engine, text

from legacy_bridge.connectors.sql import SqlConnector
from legacy_bridge.protocol.registry import Registry
from legacy_bridge.protocol.session import McpServer, Principal
from legacy_bridge.security.rbac import Policy
from legacy_bridge.tools.erp import register_erp_tools


@pytest.fixture
def make_session(erp_url):
    connectors = []

    async def _make(role="admin"):
        reg = Registry()
        policy = Policy()
        conn = SqlConnector(erp_url)
        connectors.append(conn)
        register_erp_tools(reg, conn, policy, max_rows=50)
        server = McpServer("t", "1", reg, authorizer=policy.can_use_tool)
        session = server.new_session(Principal("tester", role))
        await session.handle(
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}},
            }
        )
        return session

    yield _make
    for c in connectors:
        c.close()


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


def raw(url, sql, **params):
    with create_engine(url).connect() as c:
        return c.execute(text(sql), params).all()


async def test_list_tables_respects_role(make_session):
    analyst = await make_session("analyst")
    names = {
        t["table"] for t in (await call(analyst, "erp_list_tables"))["structuredContent"]["tables"]
    }
    assert names == {"CUST_MST", "ITEM_MST", "ORD_HDR", "ORD_DTL"}
    finance = await make_session("finance")
    tables = (await call(finance, "erp_list_tables"))["structuredContent"]["tables"]
    assert {t["table"] for t in tables} >= {"AR_INV"}
    cust = next(t for t in tables if t["table"] == "CUST_MST")
    assert cust["row_count"] == 60
    assert cust["business_name"] == "Customer master"


async def test_describe_table_translates_cryptic_columns(make_session):
    s = await make_session()
    out = (await call(s, "erp_describe_table", {"table": "cust_mst"}))["structuredContent"]
    cols = {c["column"]: c for c in out["columns"]}
    assert "customer name" in cols["CUST_NM"]["meaning"].lower()
    assert cols["STAT_CD"]["codes"]["H"] == "Credit hold"
    assert "YYYYMMDD" in cols["CRT_DT"]["meaning"]


async def test_describe_forbidden_table_is_refused(make_session):
    s = await make_session("analyst")
    res = await call(s, "erp_describe_table", {"table": "AR_INV"})
    assert res["isError"] and "not available" in res["content"][0]["text"]


async def test_erp_query_runs_guarded_sql(make_session, erp_url):
    s = await make_session()
    out = (await call(s, "erp_query", {"sql": "SELECT COUNT(*) AS n FROM ORD_HDR"}))[
        "structuredContent"
    ]
    assert out["rows"][0][0] == raw(erp_url, "SELECT COUNT(*) FROM ORD_HDR")[0][0]
    assert "LIMIT" in out["sql_executed"].upper()


async def test_erp_query_truncates_and_says_so(make_session):
    s = await make_session()
    out = (await call(s, "erp_query", {"sql": "SELECT * FROM ORD_DTL"}))["structuredContent"]
    assert out["row_count"] == 50
    assert out["truncated"] is True


async def test_erp_query_blocks_drop_table(make_session, erp_url):
    s = await make_session()
    res = await call(s, "erp_query", {"sql": "DROP TABLE CUST_MST"})
    assert res["isError"]
    assert "read-only" in res["content"][0]["text"]
    assert raw(erp_url, "SELECT COUNT(*) FROM CUST_MST")[0][0] == 60


async def test_erp_query_blocks_tables_outside_role(make_session):
    s = await make_session("analyst")
    res = await call(s, "erp_query", {"sql": "SELECT SUM(INV_AMT) FROM AR_INV"})
    assert res["isError"] and "AR_INV" in res["content"][0]["text"]


async def test_customer_summary_matches_raw_data(make_session, erp_url):
    s = await make_session("finance")
    cust_no, name = raw(erp_url, "SELECT CUST_NO, CUST_NM FROM CUST_MST ORDER BY CUST_NO LIMIT 1")[
        0
    ]
    out = (await call(s, "erp_customer_summary", {"customer": str(cust_no)}))["structuredContent"]
    assert out["customer_no"] == cust_no and out["name"] == name

    count = raw(
        erp_url, "SELECT COUNT(*) FROM ORD_HDR WHERE CUST_NO = :c AND ORD_STAT <> 'X'", c=cust_no
    )[0][0]
    revenue = raw(
        erp_url,
        "SELECT COALESCE(SUM(d.ORD_QTY * d.UNIT_PRC), 0) FROM ORD_DTL d JOIN ORD_HDR h ON h.ORD_NO = d.ORD_NO "
        "WHERE h.CUST_NO = :c AND h.ORD_STAT <> 'X'",
        c=cust_no,
    )[0][0]
    assert out["orders"]["count"] == count
    assert out["orders"]["lifetime_revenue"] == pytest.approx(float(revenue), abs=0.01)
    balance = raw(
        erp_url,
        "SELECT COALESCE(SUM(INV_AMT - PD_AMT), 0) FROM AR_INV WHERE CUST_NO = :c AND INV_STAT = 'O'",
        c=cust_no,
    )[0][0]
    assert out["accounts_receivable"]["balance_due"] == pytest.approx(float(balance), abs=0.01)


async def test_customer_summary_by_name_fragment_and_hides_ar_from_analyst(make_session, erp_url):
    s = await make_session("analyst")
    name = raw(erp_url, "SELECT CUST_NM FROM CUST_MST ORDER BY CUST_NO LIMIT 1")[0][0]
    out = (await call(s, "erp_customer_summary", {"customer": name.lower()}))["structuredContent"]
    assert out["name"] == name
    assert "accounts_receivable" not in out


async def test_customer_summary_ambiguous_returns_matches(make_session):
    s = await make_session()
    out = (await call(s, "erp_customer_summary", {"customer": "a"}))["structuredContent"]
    assert out["status"] == "multiple_matches"
    assert 1 < len(out["matches"]) <= 10


async def test_customer_summary_not_found(make_session):
    s = await make_session()
    res = await call(s, "erp_customer_summary", {"customer": "zzzz nobody"})
    assert res["isError"]


async def test_open_invoices_aging_matches_raw_data(make_session, erp_url):
    s = await make_session("finance")
    as_of = date(2026, 12, 1)
    out = (
        await call(s, "erp_open_invoices", {"as_of": as_of.isoformat(), "min_days_overdue": 60})
    )["structuredContent"]
    rows = raw(erp_url, "SELECT INV_NO, DUE_DT, INV_AMT - PD_AMT FROM AR_INV WHERE INV_STAT = 'O'")
    expected = []
    for inv_no, due, bal in rows:
        d = date(due // 10000, due // 100 % 100, due % 100)
        if (as_of - d).days >= 60:
            expected.append((inv_no, float(bal)))
    assert out["invoice_count"] == len(expected) > 0
    assert out["total_balance_due"] == pytest.approx(sum(b for _, b in expected), abs=0.01)
    days = [i["days_overdue"] for i in out["invoices"]]
    assert days == sorted(days, reverse=True)
    assert all(d >= 60 for d in days)


async def test_open_invoices_buckets_cover_all_open_balance(make_session, erp_url):
    s = await make_session("finance")
    out = (await call(s, "erp_open_invoices", {"as_of": "2026-12-01"}))["structuredContent"]
    total = raw(erp_url, "SELECT SUM(INV_AMT - PD_AMT) FROM AR_INV WHERE INV_STAT = 'O'")[0][0]
    assert sum(out["aging_buckets"].values()) == pytest.approx(float(total), abs=0.05)


async def test_open_invoices_denied_for_analyst(make_session):
    s = await make_session("analyst")
    res = await call(s, "erp_open_invoices", {})
    assert res["isError"] and "not allowed" in res["content"][0]["text"]


async def test_low_stock_matches_raw_data(make_session, erp_url):
    s = await make_session()
    out = (await call(s, "erp_low_stock"))["structuredContent"]
    expected = {r[0] for r in raw(erp_url, "SELECT ITEM_NO FROM ITEM_MST WHERE QTY_OH < RORD_PT")}
    assert {i["item_no"] for i in out["items"]} == expected
    assert all(i["shortfall"] == i["reorder_point"] - i["on_hand"] for i in out["items"])


async def test_invalid_as_of_date_is_tool_error(make_session):
    s = await make_session("finance")
    res = await call(s, "erp_open_invoices", {"as_of": "12/01/2026"})
    assert res["isError"]
