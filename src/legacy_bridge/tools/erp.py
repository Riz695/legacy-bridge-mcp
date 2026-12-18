"""ORION ERP tools.

Two styles on purpose:

* **Curated tools** (``erp_customer_summary``, ``erp_open_invoices``,
  ``erp_low_stock``) answer the common business questions with vetted,
  parameterised SQL and return clean, friendly field names. Fast, cheap and
  predictable: prefer these.
* **Exploration tools** (``erp_list_tables``, ``erp_describe_table``,
  ``erp_query``) let the model answer anything else with its own SQL, behind the
  read-only guard and the role's table allowlist.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import inspect

from legacy_bridge.connectors.semantic import CATALOG
from legacy_bridge.connectors.sql import SqlConnector
from legacy_bridge.legacy_data import from_ymd
from legacy_bridge.protocol.registry import Registry, Tool, ToolError
from legacy_bridge.protocol.session import CallContext
from legacy_bridge.security.rbac import Policy
from legacy_bridge.security.sql_guard import guard_select

READ_ONLY = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}


def _money(value: Any) -> float:
    return round(float(value or 0), 2)


def _parse_iso(value: str | None) -> date:
    if not value:
        return date.today()
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ToolError(f"as_of must be an ISO date like 2026-12-01, got {value!r}") from exc


def register_erp_tools(
    registry: Registry, conn: SqlConnector, policy: Policy, *, max_rows: int = 200
) -> None:
    def allowed_tables(ctx: CallContext) -> set[str]:
        return policy.tables_for(ctx.principal)

    def require_table(ctx: CallContext, table: str) -> str:
        name = table.strip().upper()
        if name not in CATALOG or name not in allowed_tables(ctx):
            raise ToolError(
                f"Table '{table}' is not available to role '{ctx.principal.role}'. "
                f"Available: {', '.join(sorted(allowed_tables(ctx)))}."
            )
        return name

    # ------------------------------------------------------------ exploration

    def list_tables(args: dict[str, Any], ctx: CallContext) -> dict[str, Any]:
        tables = []
        for name in sorted(allowed_tables(ctx)):
            meta = CATALOG[name]
            count = conn.run(f"SELECT COUNT(*) FROM {name}").rows[0][0]
            tables.append(
                {
                    "table": name,
                    "business_name": meta["business_name"],
                    "description": meta["description"],
                    "row_count": count,
                }
            )
        return {"system": "ORION ERP (AS/400 heritage, 1994)", "tables": tables}

    def describe_table(args: dict[str, Any], ctx: CallContext) -> dict[str, Any]:
        name = require_table(ctx, args["table"])
        meta = CATALOG[name]
        inspector = inspect(conn.engine)
        physical = name if conn.dialect == "sqlite" else name.lower()
        types = {c["name"].upper(): str(c["type"]) for c in inspector.get_columns(physical)}
        columns = []
        for col, info in meta["columns"].items():
            entry = {"column": col, "type": types.get(col, "?"), "meaning": info["meaning"]}
            if "codes" in info:
                entry["codes"] = info["codes"]
            columns.append(entry)
        return {
            "table": name,
            "business_name": meta["business_name"],
            "description": meta["description"],
            "columns": columns,
        }

    def query(args: dict[str, Any], ctx: CallContext) -> dict[str, Any]:
        # Ask for one extra row so truncation can be reported honestly.
        safe_sql = guard_select(
            args["sql"],
            allowed_tables=allowed_tables(ctx),
            max_rows=max_rows + 1,
            dialect=conn.dialect,
        )
        result = conn.run(safe_sql)
        truncated = len(result.rows) > max_rows
        rows = result.rows[:max_rows]
        out: dict[str, Any] = {
            "sql_executed": safe_sql,
            "columns": [c.upper() for c in result.columns],
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
        }
        if truncated:
            out["note"] = (
                f"Only the first {max_rows} rows are returned. Aggregate in SQL for totals."
            )
        return out

    # ------------------------------------------------------------ curated

    def customer_summary(args: dict[str, Any], ctx: CallContext) -> dict[str, Any]:
        term = args["customer"].strip()
        cols = "CUST_NO, CUST_NM, CUST_TYP, CITY_NM, ST_CD, CR_LMT, STAT_CD, CRT_DT"
        if term.isdigit():
            rows = conn.run(
                f"SELECT {cols} FROM CUST_MST WHERE CUST_NO = :n", {"n": int(term)}
            ).rows
        else:
            rows = conn.run(
                f"SELECT {cols} FROM CUST_MST WHERE UPPER(CUST_NM) LIKE :p ORDER BY CUST_NM",
                {"p": f"%{term.upper()}%"},
            ).rows
            exact = [r for r in rows if r[1] == term.upper()]
            rows = exact or rows
        if not rows:
            raise ToolError(f"No customer matches {term!r}.")
        if len(rows) > 1:
            return {
                "status": "multiple_matches",
                "matches": [{"customer_no": r[0], "name": r[1], "city": r[3]} for r in rows[:10]],
                "hint": "Call again with the customer number.",
            }
        c = rows[0]
        typ = CATALOG["CUST_MST"]["columns"]["CUST_TYP"]["codes"]
        stat = CATALOG["CUST_MST"]["columns"]["STAT_CD"]["codes"]
        orders = conn.run(
            "SELECT COUNT(DISTINCT h.ORD_NO), COALESCE(SUM(d.ORD_QTY * d.UNIT_PRC), 0), MAX(h.ORD_DT), "
            "COUNT(DISTINCT CASE WHEN h.ORD_STAT = 'O' THEN h.ORD_NO END) "
            "FROM ORD_HDR h LEFT JOIN ORD_DTL d ON d.ORD_NO = h.ORD_NO "
            "WHERE h.CUST_NO = :n AND h.ORD_STAT <> 'X'",
            {"n": c[0]},
        ).rows[0]
        out: dict[str, Any] = {
            "customer_no": c[0],
            "name": c[1],
            "type": typ.get(c[2], c[2]),
            "city": c[3],
            "state": c[4],
            "credit_limit": _money(c[5]),
            "status": stat.get(c[6], c[6]),
            "customer_since": from_ymd(c[7]).isoformat() if c[7] else None,
            "orders": {
                "count": orders[0],
                "lifetime_revenue": _money(orders[1]),
                "last_order_date": from_ymd(orders[2]).isoformat() if orders[2] else None,
                "open_orders": orders[3],
            },
            "source": "ORION ERP: CUST_MST, ORD_HDR, ORD_DTL",
        }
        if "AR_INV" in allowed_tables(ctx):
            today = date.today()
            inv = conn.run(
                "SELECT DUE_DT, INV_AMT - PD_AMT FROM AR_INV WHERE CUST_NO = :n AND INV_STAT = 'O'",
                {"n": c[0]},
            ).rows
            overdue = sum(float(bal) for due, bal in inv if from_ymd(due) < today)
            out["accounts_receivable"] = {
                "open_invoices": len(inv),
                "balance_due": _money(sum(float(b) for _, b in inv)),
                "overdue_balance": _money(overdue),
                "credit_available": _money(float(c[5] or 0) - sum(float(b) for _, b in inv)),
            }
            out["source"] += ", AR_INV"
        return out

    def open_invoices(args: dict[str, Any], ctx: CallContext) -> dict[str, Any]:
        as_of = _parse_iso(args.get("as_of"))
        min_days = int(args.get("min_days_overdue", 0))
        params: dict[str, Any] = {}
        where = "i.INV_STAT = 'O'"
        if args.get("customer_no") is not None:
            where += " AND i.CUST_NO = :c"
            params["c"] = int(args["customer_no"])
        rows = conn.run(
            "SELECT i.INV_NO, i.CUST_NO, c.CUST_NM, i.INV_DT, i.DUE_DT, i.INV_AMT, i.PD_AMT "
            f"FROM AR_INV i JOIN CUST_MST c ON c.CUST_NO = i.CUST_NO WHERE {where}",
            params,
        ).rows
        buckets = {"current": 0.0, "1-30": 0.0, "31-60": 0.0, "61-90": 0.0, "90+": 0.0}
        invoices = []
        for inv_no, cust_no, name, inv_dt, due_dt, amt, paid in rows:
            balance = float(amt) - float(paid)
            days = max(0, (as_of - from_ymd(due_dt)).days)
            bucket = (
                "current"
                if days == 0
                else "1-30"
                if days <= 30
                else "31-60"
                if days <= 60
                else "61-90"
                if days <= 90
                else "90+"
            )
            if days < min_days:
                continue
            buckets[bucket] += balance
            invoices.append(
                {
                    "invoice_no": inv_no,
                    "customer_no": cust_no,
                    "customer_name": name,
                    "invoice_date": from_ymd(inv_dt).isoformat(),
                    "due_date": from_ymd(due_dt).isoformat(),
                    "amount": _money(amt),
                    "paid": _money(paid),
                    "balance_due": _money(balance),
                    "days_overdue": days,
                }
            )
        invoices.sort(key=lambda i: (-i["days_overdue"], -i["balance_due"]))
        return {
            "as_of": as_of.isoformat(),
            "min_days_overdue": min_days,
            "invoice_count": len(invoices),
            "total_balance_due": _money(sum(i["balance_due"] for i in invoices)),
            "aging_buckets": {k: _money(v) for k, v in buckets.items()},
            "invoices": invoices[:max_rows],
            "source": "ORION ERP: AR_INV joined to CUST_MST",
        }

    def low_stock(args: dict[str, Any], ctx: CallContext) -> dict[str, Any]:
        sql = (
            "SELECT ITEM_NO, ITEM_DESC, QTY_OH, RORD_PT, WHSE_CD, UNIT_PRC FROM ITEM_MST "
            "WHERE QTY_OH < RORD_PT"
        )
        params = {}
        if args.get("warehouse"):
            sql += " AND WHSE_CD = :w"
            params["w"] = args["warehouse"].upper()
        rows = conn.run(sql + " ORDER BY (RORD_PT - QTY_OH) DESC", params).rows
        items = [
            {
                "item_no": r[0],
                "description": r[1],
                "on_hand": r[2],
                "reorder_point": r[3],
                "shortfall": r[3] - r[2],
                "warehouse": r[4],
                "unit_price": _money(r[5]),
            }
            for r in rows
        ]
        return {"item_count": len(items), "items": items, "source": "ORION ERP: ITEM_MST"}

    # ------------------------------------------------------------ registration

    registry.add_tool(
        Tool(
            "erp_list_tables",
            "List the ORION ERP tables your role can read, with business names and row counts. "
            "Start here before writing SQL.",
            {"type": "object", "properties": {}, "additionalProperties": False},
            list_tables,
            title="List ERP tables",
            annotations=READ_ONLY,
        )
    )
    registry.add_tool(
        Tool(
            "erp_describe_table",
            "Explain a legacy ERP table: what each cryptic column means, its type and its code values. "
            "Dates are integers in YYYYMMDD form.",
            {
                "type": "object",
                "properties": {
                    "table": {"type": "string", "description": "Table name, e.g. CUST_MST"}
                },
                "required": ["table"],
                "additionalProperties": False,
            },
            describe_table,
            title="Describe ERP table",
            annotations=READ_ONLY,
        )
    )
    registry.add_tool(
        Tool(
            "erp_query",
            "Run ONE read-only SELECT against the ORION ERP and get rows back. Guarded: writes, DDL, "
            "multiple statements and tables outside your role are rejected; results are row-limited. "
            "Prefer the curated erp_* tools when one fits.",
            {
                "type": "object",
                "properties": {
                    "sql": {"type": "string", "description": "A single SELECT statement"}
                },
                "required": ["sql"],
                "additionalProperties": False,
            },
            query,
            title="Query ERP (read-only SQL)",
            annotations=READ_ONLY,
        )
    )
    registry.add_tool(
        Tool(
            "erp_customer_summary",
            "One-call customer 360: account details, order history and (for finance) receivables. "
            "Accepts a customer number or part of the name.",
            {
                "type": "object",
                "properties": {
                    "customer": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Customer number (e.g. 100100) or name fragment",
                    }
                },
                "required": ["customer"],
                "additionalProperties": False,
            },
            customer_summary,
            title="Customer summary",
            annotations=READ_ONLY,
        )
    )
    registry.add_tool(
        Tool(
            "erp_open_invoices",
            "Open accounts-receivable invoices with aging buckets (current, 1-30, 31-60, 61-90, 90+ days "
            "past due), most overdue first. Finance role only.",
            {
                "type": "object",
                "properties": {
                    "min_days_overdue": {
                        "type": "integer",
                        "minimum": 0,
                        "default": 0,
                        "description": "Only invoices at least this many days past due",
                    },
                    "as_of": {
                        "type": "string",
                        "description": "ISO date to age against; default today",
                    },
                    "customer_no": {"type": "integer", "description": "Limit to one customer"},
                },
                "additionalProperties": False,
            },
            open_invoices,
            title="Open invoices / AR aging",
            annotations=READ_ONLY,
        )
    )
    registry.add_tool(
        Tool(
            "erp_low_stock",
            "Items whose quantity on hand is below their reorder point, biggest shortfall first.",
            {
                "type": "object",
                "properties": {
                    "warehouse": {
                        "type": "string",
                        "description": "Optional warehouse code: COL, PIT or DET",
                    }
                },
                "additionalProperties": False,
            },
            low_stock,
            title="Low stock report",
            annotations=READ_ONLY,
        )
    )
