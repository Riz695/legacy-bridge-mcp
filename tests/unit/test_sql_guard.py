"""SQL guardrail: the model may only ever run one bounded, read-only SELECT
against tables its role is allowed to see."""

import pytest

from legacy_bridge.security.sql_guard import SqlGuardViolation, guard_select

TABLES = {"CUST_MST", "ORD_HDR", "ORD_DTL"}


def ok(sql, **kw):
    return guard_select(
        sql, allowed_tables=kw.pop("tables", TABLES), max_rows=kw.pop("max_rows", 100), **kw
    )


def blocked(sql, **kw):
    with pytest.raises(SqlGuardViolation) as exc:
        ok(sql, **kw)
    return str(exc.value)


# --- allowed ---------------------------------------------------------------


def test_simple_select_gets_limit_added():
    out = ok("SELECT CUST_NO, CUST_NM FROM CUST_MST")
    assert out.upper().endswith("LIMIT 100")


def test_existing_small_limit_is_kept():
    assert "LIMIT 5" in ok("SELECT * FROM CUST_MST LIMIT 5").upper()


def test_large_limit_is_capped():
    out = ok("SELECT * FROM CUST_MST LIMIT 100000")
    assert "LIMIT 100" in out.upper() and "100000" not in out


def test_joins_aggregates_and_lowercase_names_allowed():
    ok(
        "select h.cust_no, count(*) as n, sum(d.ord_qty * d.unit_prc) "
        "from ord_hdr h join ord_dtl d on d.ord_no = h.ord_no group by h.cust_no"
    )


def test_cte_reading_allowed_tables_is_allowed():
    ok("WITH big AS (SELECT * FROM CUST_MST WHERE CR_LMT > 1000) SELECT COUNT(*) FROM big")


def test_union_of_selects_is_allowed():
    ok("SELECT CUST_NO FROM CUST_MST UNION SELECT CUST_NO FROM ORD_HDR")


def test_subquery_is_allowed():
    ok("SELECT * FROM CUST_MST WHERE CUST_NO IN (SELECT CUST_NO FROM ORD_HDR)")


def test_trailing_semicolon_is_fine():
    ok("SELECT 1 FROM CUST_MST;")


def test_postgres_dialect_output():
    out = ok("SELECT CUST_NM FROM CUST_MST", dialect="postgres")
    assert "LIMIT 100" in out.upper()


# --- blocked ---------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE CUST_MST",
        "DELETE FROM CUST_MST",
        "UPDATE CUST_MST SET CR_LMT = 0",
        "INSERT INTO CUST_MST (CUST_NO) VALUES (1)",
        "ALTER TABLE CUST_MST ADD COLUMN X INT",
        "CREATE TABLE T AS SELECT * FROM CUST_MST",
        "TRUNCATE TABLE CUST_MST",
        "PRAGMA writable_schema = 1",
        "ATTACH DATABASE '/tmp/x.db' AS x",
        "GRANT ALL ON CUST_MST TO PUBLIC",
    ],
)
def test_writes_and_ddl_are_blocked(sql):
    assert "read-only" in blocked(sql).lower() or "only select" in blocked(sql).lower()


def test_stacked_statements_are_blocked():
    assert "one statement" in blocked("SELECT * FROM CUST_MST; DROP TABLE CUST_MST").lower()


def test_comment_smuggling_is_blocked():
    blocked("SELECT * FROM CUST_MST /* harmless */; DELETE FROM CUST_MST -- bye")


def test_select_into_is_blocked():
    blocked("SELECT * INTO NEW_T FROM CUST_MST")


def test_writable_cte_is_blocked():
    blocked(
        "WITH gone AS (DELETE FROM CUST_MST RETURNING *) SELECT * FROM gone",
        dialect="postgres",
    )


def test_table_outside_allowlist_is_blocked():
    msg = blocked("SELECT * FROM AR_INV")
    assert "AR_INV" in msg


def test_table_outside_allowlist_hidden_in_subquery_is_blocked():
    blocked("SELECT * FROM CUST_MST WHERE CUST_NO IN (SELECT CUST_NO FROM AR_INV)")


def test_system_catalogs_are_blocked():
    blocked("SELECT * FROM sqlite_master")
    blocked("SELECT * FROM pg_catalog.pg_user", dialect="postgres")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT load_extension('evil') FROM CUST_MST",
        "SELECT pg_sleep(100) FROM CUST_MST",
        "SELECT pg_read_file('/etc/passwd') FROM CUST_MST",
    ],
)
def test_dangerous_functions_are_blocked(sql):
    assert "function" in blocked(sql, dialect="postgres").lower()


def test_unparseable_sql_is_blocked():
    blocked("SELEC * FRM CUST_MST")


def test_empty_sql_is_blocked():
    blocked("   ")
