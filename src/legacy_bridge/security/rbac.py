"""Role-based access control.

A role decides three things:

* which tools appear in ``tools/list`` and may be called;
* which legacy tables ``erp_query`` may read (enforced by the SQL guard);
* whether compensation fields from the payroll mainframe are visible.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from legacy_bridge.protocol.session import Principal

ALL_TABLES = frozenset({"CUST_MST", "ITEM_MST", "ORD_HDR", "ORD_DTL", "AR_INV"})


@dataclass(frozen=True)
class RolePolicy:
    tools: frozenset[str]
    tables: frozenset[str]
    see_compensation: bool = False

    def allows_tool(self, name: str) -> bool:
        return "*" in self.tools or name in self.tools


_ANALYST_TOOLS = {
    "erp_list_tables",
    "erp_describe_table",
    "erp_query",
    "erp_customer_summary",
    "erp_low_stock",
    "hr_employee_lookup",
    "shipping_track",
    "shipping_rates",
}

DEFAULT_POLICIES: dict[str, RolePolicy] = {
    "analyst": RolePolicy(
        tools=frozenset(_ANALYST_TOOLS),
        tables=frozenset({"CUST_MST", "ITEM_MST", "ORD_HDR", "ORD_DTL"}),
    ),
    "finance": RolePolicy(
        tools=frozenset(_ANALYST_TOOLS | {"erp_open_invoices", "hr_payroll_summary"}),
        tables=ALL_TABLES,
        see_compensation=True,
    ),
    "admin": RolePolicy(tools=frozenset({"*"}), tables=ALL_TABLES, see_compensation=True),
}


@dataclass
class Policy:
    roles: dict[str, RolePolicy] = field(default_factory=lambda: dict(DEFAULT_POLICIES))

    @classmethod
    def from_config(cls, raw: dict[str, dict[str, Any]]) -> Policy:
        roles = {
            name: RolePolicy(
                tools=frozenset(spec.get("tools", [])),
                tables=frozenset(t.upper() for t in spec.get("tables", [])),
                see_compensation=bool(spec.get("see_compensation", False)),
            )
            for name, spec in raw.items()
        }
        return cls(roles)

    def _role(self, principal: Principal) -> RolePolicy | None:
        return self.roles.get(principal.role)

    def can_use_tool(self, principal: Principal, tool: str) -> bool:
        role = self._role(principal)
        return role is not None and role.allows_tool(tool)

    def tables_for(self, principal: Principal) -> set[str]:
        role = self._role(principal)
        return set(role.tables) if role else set()

    def sees_compensation(self, principal: Principal) -> bool:
        role = self._role(principal)
        return bool(role and role.see_compensation)
