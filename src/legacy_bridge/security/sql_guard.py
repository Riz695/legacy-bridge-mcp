"""Read-only SQL guardrail.

LLM-written SQL is untrusted input. Instead of blocklisting keywords with
regexes (easy to bypass with comments, casing or stacked statements), the
query is parsed into an AST with sqlglot and checked structurally:

1. exactly one statement;
2. the statement is a SELECT (or UNION/INTERSECT/EXCEPT of SELECTs);
3. no node anywhere in the tree writes, defines or administers anything
   (catches writable CTEs and ``SELECT ... INTO``);
4. every table read is on the caller's allowlist (CTE names excepted);
5. no dangerous function calls (file reads, sleeps, extension loading);
6. a row LIMIT is always present and never above ``max_rows``.

The database connection is *also* opened read-only with a statement timeout
(see ``connectors/sql.py``): defense in depth, the guard is not the only wall.
"""

from __future__ import annotations

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from legacy_bridge.protocol.registry import ToolError


class SqlGuardViolation(ToolError):
    """The query was rejected. The message is shown to the model."""


_FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.TruncateTable,
    exp.Command,  # PRAGMA, ATTACH, GRANT, VACUUM ... anything sqlglot cannot model
    exp.Into,
    exp.Grant,
    exp.Pragma,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Set,
    exp.Use,
    exp.Copy,
    exp.LoadData,
)

_FORBIDDEN_FUNCTIONS = {
    "load_extension",
    "readfile",
    "writefile",
    "edit",
    "fts3_tokenizer",
    "pg_sleep",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "lo_import",
    "lo_export",
    "dblink",
    "dblink_exec",
    "set_config",
    "current_setting",
    "query_to_xml",
    "sleep",
    "benchmark",
}

_SET_OPS = (exp.Union, exp.Intersect, exp.Except)


def _is_read_query(node: exp.Expression) -> bool:
    if isinstance(node, exp.Select):
        return True
    if isinstance(node, _SET_OPS):
        return _is_read_query(node.left) and _is_read_query(node.right)
    if isinstance(node, exp.Subquery):
        return _is_read_query(node.this)
    return False


def _function_name(node: exp.Expression) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.this).lower()
    return (node.sql_name() or "").lower()


def guard_select(
    sql: str,
    *,
    allowed_tables: set[str],
    max_rows: int,
    dialect: str = "sqlite",
) -> str:
    """Return a safe, row-limited version of ``sql`` or raise ``SqlGuardViolation``."""
    if not sql or not sql.strip():
        raise SqlGuardViolation("Empty query.")

    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except ParseError as exc:
        first = exc.errors[0]["description"] if exc.errors else str(exc)
        raise SqlGuardViolation(f"Could not parse SQL: {first}") from exc

    if len(statements) != 1:
        raise SqlGuardViolation(
            f"Exactly one statement is allowed, got {len(statements)}. "
            "This connection is read-only: only SELECT queries are permitted."
        )
    tree = statements[0]

    for node in tree.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise SqlGuardViolation(
                f"Blocked: '{type(node).__name__.upper()}' is not allowed. "
                "This connection is read-only: only SELECT queries are permitted."
            )

    if not _is_read_query(tree):
        raise SqlGuardViolation("Only SELECT queries are permitted on this read-only connection.")

    for func in tree.find_all(exp.Func):
        name = _function_name(func)
        if name in _FORBIDDEN_FUNCTIONS:
            raise SqlGuardViolation(f"Blocked: function '{name}' is not allowed.")

    cte_names = {cte.alias_or_name.upper() for cte in tree.find_all(exp.CTE)}
    allowed_upper = {t.upper() for t in allowed_tables}
    for table in tree.find_all(exp.Table):
        name = table.name.upper()
        if not name or name in cte_names:
            continue
        qualified = ".".join(p for p in (table.db, name) if p).upper()
        if table.db or name not in allowed_upper:
            raise SqlGuardViolation(
                f"Blocked: table '{qualified}' is not available to your role. "
                f"Allowed tables: {', '.join(sorted(allowed_upper))}."
            )

    current = tree.args.get("limit")
    limit_value = None
    if current is not None:
        expr = current.expression if isinstance(current, exp.Limit) else current
        if isinstance(expr, exp.Literal) and expr.is_int:
            limit_value = int(expr.this)
    if limit_value is None or limit_value > max_rows:
        tree = (
            tree.limit(max_rows, copy=False)
            if isinstance(tree, exp.Select)
            else (exp.select("*").from_(tree.subquery("q")).limit(max_rows))
        )

    return tree.sql(dialect=dialect)
