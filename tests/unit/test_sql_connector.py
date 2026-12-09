"""SQL connector: defense in depth below the guard (read-only session + timeout)."""

import pytest

from legacy_bridge.connectors.sql import SqlConnector
from legacy_bridge.protocol.registry import ToolError


@pytest.fixture
def conn(erp_url):
    c = SqlConnector(erp_url, timeout_s=1.0)
    yield c
    c.close()


def test_dialect_detection(erp_url):
    expected = "sqlite" if erp_url.startswith("sqlite") else "postgres"
    assert SqlConnector(erp_url).dialect == expected


def test_run_returns_columns_and_json_friendly_rows(conn):
    res = conn.run(
        "SELECT CUST_NO, CUST_NM, CR_LMT FROM CUST_MST WHERE CUST_NO = :n", {"n": 100100}
    )
    assert [c.upper() for c in res.columns] == ["CUST_NO", "CUST_NM", "CR_LMT"]
    assert len(res.rows) == 1
    cust_no, name, limit = res.rows[0]
    assert cust_no == 100100 and isinstance(name, str)
    assert isinstance(limit, (int, float))  # Decimal converted for JSON


def test_database_itself_refuses_writes_even_if_guard_were_bypassed(conn):
    with pytest.raises(ToolError, match="read-only"):
        conn.run("UPDATE CUST_MST SET CR_LMT = 0")
    # nothing changed
    assert conn.run("SELECT COUNT(*) FROM CUST_MST WHERE CR_LMT = 0").rows[0][0] == 0


def test_runaway_query_times_out(conn):
    runaway = (
        "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) "
        "SELECT COUNT(*) FROM r"
    )
    with pytest.raises(ToolError, match="timed out"):
        conn.run(runaway)
    # connection still usable afterwards
    assert conn.run("SELECT 1").rows == [[1]]


def test_sql_errors_become_tool_errors(conn):
    with pytest.raises(ToolError, match="NO_SUCH_COL|no such column|does not exist"):
        conn.run("SELECT NO_SUCH_COL FROM CUST_MST")
