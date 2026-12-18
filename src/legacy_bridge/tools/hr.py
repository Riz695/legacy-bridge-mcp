"""HR tools over the payroll mainframe extract (PAYROLL.DAT + PAYROLL.CPY)."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from legacy_bridge.connectors.mainframe import FlatFile
from legacy_bridge.legacy_data import from_ymd
from legacy_bridge.protocol.registry import Registry, Resource, Tool, ToolError
from legacy_bridge.protocol.session import CallContext
from legacy_bridge.security.rbac import Policy

DEPARTMENTS = {
    "SALE": "Sales",
    "WHSE": "Warehouse",
    "FINC": "Finance",
    "ITSV": "IT Services",
    "PURC": "Purchasing",
}
STATUS = {"A": "Active", "L": "On leave", "T": "Terminated"}
READ_ONLY = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}


def _money(value: Decimal) -> float:
    return float(round(value, 2))


def register_hr_tools(registry: Registry, payroll: FlatFile, policy: Policy) -> None:
    def employee(rec: dict[str, Any], with_pay: bool) -> dict[str, Any]:
        out = {
            "emp_id": rec["EMP-ID"],
            "name": f"{rec['EMP-FIRST-NM']} {rec['EMP-LAST-NM']}",
            "department": DEPARTMENTS.get(rec["DEPT-CD"], rec["DEPT-CD"]),
            "department_code": rec["DEPT-CD"],
            "job_title": rec["JOB-TITLE"],
            "hire_date": from_ymd(rec["HIRE-DT"]).isoformat(),
            "status": STATUS.get(rec["EMP-STAT"], rec["EMP-STAT"]),
        }
        if with_pay:
            out["annual_salary"] = _money(rec["ANNUAL-SAL"])
            out["ytd_gross"] = _money(rec["YTD-GROSS"])
            out["ytd_adjustments"] = _money(rec["YTD-ADJ"])
        return out

    def lookup(args: dict[str, Any], ctx: CallContext) -> dict[str, Any]:
        term = (args.get("query") or "").strip().upper()
        if term == "*":
            term = ""
        dept = (args.get("department") or "").upper()
        if not term and not dept:
            raise ToolError("Give a query (name, job title or employee id), a department, or both.")
        with_pay = policy.sees_compensation(ctx.principal)
        hits = []
        for rec in payroll.records():
            if dept and dept not in (rec["DEPT-CD"], DEPARTMENTS.get(rec["DEPT-CD"], "").upper()):
                continue
            full = f"{rec['EMP-FIRST-NM']} {rec['EMP-LAST-NM']}"
            if (
                not term
                or (term.isdigit() and int(term) == rec["EMP-ID"])
                or (not term.isdigit() and (term in full or term in rec["JOB-TITLE"]))
            ):
                hits.append(employee(rec, with_pay))
        if not hits:
            raise ToolError(f"No employee matches query={term!r} department={dept!r}.")
        out: dict[str, Any] = {
            "match_count": len(hits),
            "employees": hits[:50],
            "source": "Mainframe PAYROLL.DAT (copybook PAYROLL.CPY)",
        }
        if not with_pay:
            out["note"] = f"Compensation fields hidden for role '{ctx.principal.role}'."
        return out

    def payroll_summary(args: dict[str, Any], ctx: CallContext) -> dict[str, Any]:
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for rec in payroll.records():
            if rec["EMP-STAT"] == "A":
                groups[rec["DEPT-CD"]].append(rec)
        departments = []
        for code in sorted(groups):
            members = groups[code]
            total = sum(r["ANNUAL-SAL"] for r in members)
            departments.append(
                {
                    "department_code": code,
                    "department": DEPARTMENTS.get(code, code),
                    "headcount": len(members),
                    "total_annual_salary": _money(total),
                    "average_salary": _money(total / len(members)),
                    "ytd_gross_paid": _money(sum(r["YTD-GROSS"] for r in members)),
                }
            )
        return {
            "total_active_headcount": sum(d["headcount"] for d in departments),
            "total_annual_salary": round(sum(d["total_annual_salary"] for d in departments), 2),
            "departments": departments,
            "source": "Mainframe PAYROLL.DAT, active employees (EMP-STAT = 'A')",
        }

    registry.add_tool(
        Tool(
            "hr_employee_lookup",
            "Find employees in the payroll mainframe by name, job title or employee id, or list a whole "
            "department. Compensation fields are included only for roles allowed to see pay.",
            {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Name, job title or employee id (omit to list a department)",
                    },
                    "department": {
                        "type": "string",
                        "description": "Optional: SALE, WHSE, FINC, ITSV, PURC",
                    },
                },
                "additionalProperties": False,
            },
            lookup,
            title="Employee lookup",
            annotations=READ_ONLY,
        )
    )
    registry.add_tool(
        Tool(
            "hr_payroll_summary",
            "Headcount and salary totals per department for active employees, from the payroll "
            "mainframe. Finance role only.",
            {"type": "object", "properties": {}, "additionalProperties": False},
            payroll_summary,
            title="Payroll summary",
            annotations=READ_ONLY,
        )
    )
    registry.add_resource(
        Resource(
            "legacy://mainframe/copybook/PAYROLL",
            "PAYROLL.CPY",
            "COBOL copybook describing the 100-byte payroll master record.",
            "text/plain",
            lambda ctx: payroll.copybook_path.read_text(),
        )
    )
