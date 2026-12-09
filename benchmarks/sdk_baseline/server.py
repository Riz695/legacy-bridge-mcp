"""The same ERP tools, served by the official MCP Python SDK (``MCPServer``).

Used only by ``benchmarks/compare.py``. The business logic (connector, SQL guard,
tool handlers) is *shared* with legacy-bridge, so any difference measured is the
protocol layer: hand-written vs SDK.

Run:  python benchmarks/sdk_baseline/server.py   (stdio)
"""

from __future__ import annotations

import os
from typing import Any

from mcp.server.mcpserver import MCPServer

from legacy_bridge.config import Settings
from legacy_bridge.connectors.sql import SqlConnector
from legacy_bridge.protocol.registry import Registry
from legacy_bridge.protocol.session import CallContext, Principal
from legacy_bridge.tools.erp import register_erp_tools

settings = Settings.load()
registry = Registry()
erp = SqlConnector(settings.erp_url, timeout_s=settings.query_timeout_s)
register_erp_tools(registry, erp, settings.policy, max_rows=settings.max_rows)
ctx = CallContext(Principal("bench", os.environ.get("LB_ROLE", "admin")))

mcp = MCPServer("legacy-bridge-sdk-baseline", version="0.1.0")


def _run(name: str, args: dict[str, Any]) -> Any:
    return registry.get_tool(name).handler(args, ctx)


@mcp.tool()
def erp_query(sql: str) -> dict:
    """Run ONE read-only SELECT against the ORION ERP."""
    return _run("erp_query", {"sql": sql})


@mcp.tool()
def erp_low_stock(warehouse: str | None = None) -> dict:
    """Items below their reorder point."""
    return _run("erp_low_stock", {"warehouse": warehouse} if warehouse else {})


@mcp.tool()
def erp_customer_summary(customer: str) -> dict:
    """Customer 360 from the ERP."""
    return _run("erp_customer_summary", {"customer": customer})


if __name__ == "__main__":
    mcp.run("stdio")
