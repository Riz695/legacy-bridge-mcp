"""Wire the protocol core, connectors, tools and security into one MCP server."""

from __future__ import annotations

import json
import logging
import sys
import threading
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from legacy_bridge import __version__
from legacy_bridge.config import Settings
from legacy_bridge.connectors.mainframe import FlatFile
from legacy_bridge.connectors.semantic import CATALOG
from legacy_bridge.connectors.soap import SoapClient
from legacy_bridge.connectors.sql import SqlConnector
from legacy_bridge.legacy_data import seed_erp, seed_payroll, seed_shipments
from legacy_bridge.protocol.registry import Prompt, PromptArgument, Registry, Resource
from legacy_bridge.protocol.session import McpServer
from legacy_bridge.simulators.shiptrack import NAMESPACE
from legacy_bridge.tools.erp import register_erp_tools
from legacy_bridge.tools.hr import register_hr_tools
from legacy_bridge.tools.shipping import register_shipping_tools

SERVER_NAME = "legacy-bridge"
log = logging.getLogger("legacy_bridge")

INSTRUCTIONS = """\
legacy-bridge connects you to ACME Industrial Supply's legacy back-office systems:
- ORION ERP (1994 AS/400 heritage, SQL): customers, items/stock, sales orders, AR invoices.
  Column names are cryptic and dates are integers in YYYYMMDD form: call erp_describe_table
  before writing SQL for erp_query. Prefer curated tools (erp_customer_summary,
  erp_open_invoices, erp_low_stock) when they fit.
- Payroll mainframe (COBOL fixed-width extract): hr_employee_lookup, hr_payroll_summary.
- ShipTrack 2003 (SOAP carrier service): shipping_track, shipping_rates.
All access is read-only and limited by the caller's role. When reporting numbers, say which
system they came from."""


@dataclass
class Runtime:
    server: McpServer
    settings: Settings
    closers: ExitStack = field(default_factory=ExitStack)

    def close(self) -> None:
        self.closers.close()


def ensure_legacy_data(settings: Settings) -> None:
    """First run convenience: generate the fake legacy data if it is missing."""
    if settings.erp_url.startswith("sqlite:///"):
        db = Path(settings.erp_url.removeprefix("sqlite:///"))
        if not db.exists():
            log.info("seeding ORION ERP at %s", db)
            db.parent.mkdir(parents=True, exist_ok=True)
            seed_erp(settings.erp_url)
    if not (settings.payroll_dir / "PAYROLL.DAT").exists():
        seed_payroll(settings.payroll_dir)
    if not settings.shipments_path.exists():
        seed_shipments(settings.erp_url, settings.shipments_path)


def start_embedded_shiptrack(settings: Settings) -> tuple[str, Any]:
    """Run the ShipTrack SOAP simulator on a free local port in a background thread."""
    import uvicorn

    from legacy_bridge.simulators.shiptrack import create_app

    app = create_app(
        settings.shipments_path,
        username=settings.shiptrack_user,
        password=settings.shiptrack_password,
    )
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
    thread = threading.Thread(target=server.run, name="shiptrack-sim", daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise RuntimeError("ShipTrack simulator failed to start")
        threading.Event().wait(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]

    def stop() -> None:
        server.should_exit = True
        thread.join(timeout=5)

    return f"http://127.0.0.1:{port}/ShipTrack/Service.asmx", stop


def _schema_markdown() -> str:
    lines = ["# ORION ERP schema (semantic layer)", ""]
    for table, meta in CATALOG.items():
        lines += [f"## {table}: {meta['business_name']}", meta["description"], ""]
        for col, info in meta["columns"].items():
            codes = f"  Codes: {info['codes']}" if "codes" in info else ""
            lines.append(f"- `{col}`: {info['meaning']}{codes}")
        lines.append("")
    return "\n".join(lines)


def _register_context(registry: Registry) -> None:
    registry.add_resource(
        Resource(
            "legacy://erp/schema",
            "ORION ERP schema",
            "Every ERP table and cryptic column explained, with code values.",
            "text/markdown",
            lambda ctx: _schema_markdown(),
        )
    )
    registry.add_prompt(
        Prompt(
            "monthly_revenue_report",
            "Revenue report for one month from ORION ERP, by customer type and top customers.",
            [PromptArgument("month", "Month as YYYY-MM, e.g. 2026-10", required=True)],
            lambda a: (
                f"Build a revenue report for {a['month']} from ORION ERP. Revenue = SUM(ORD_QTY * UNIT_PRC) "
                "from ORD_DTL joined to ORD_HDR, excluding cancelled orders (ORD_STAT = 'X'). ORD_DT is an "
                "integer YYYYMMDD. Show total revenue, revenue by customer type and the top 5 customers. "
                "Use erp_describe_table first if unsure about columns."
            ),
        )
    )
    registry.add_prompt(
        Prompt(
            "overdue_invoice_followup",
            "Draft a polite collections email for a customer's overdue invoices.",
            [PromptArgument("customer", "Customer number or name", required=True)],
            lambda a: (
                f"Look up customer {a['customer']} with erp_customer_summary, then list their overdue "
                "invoices with erp_open_invoices (min_days_overdue 1). Draft a short, polite collections "
                "email quoting invoice numbers, due dates and balances exactly as returned."
            ),
        )
    )


def _make_logger(settings: Settings):
    handle = settings.log_file.open("a", encoding="utf-8") if settings.log_file else None

    def listener(event: dict[str, Any]) -> None:
        line = json.dumps(event, default=str)
        print(f"[legacy-bridge] {line}", file=sys.stderr, flush=True)
        if handle:
            handle.write(line + "\n")
            handle.flush()

    return listener, handle


def build_runtime(settings: Settings | None = None) -> Runtime:
    settings = settings or Settings.load()
    ensure_legacy_data(settings)
    registry = Registry()
    closers = ExitStack()

    erp = SqlConnector(settings.erp_url, timeout_s=settings.query_timeout_s)
    closers.callback(erp.close)

    shiptrack_url = settings.shiptrack_url
    if not shiptrack_url:
        shiptrack_url, stop = start_embedded_shiptrack(settings)
        closers.callback(stop)
    soap = SoapClient(
        shiptrack_url, NAMESPACE, settings.shiptrack_user, settings.shiptrack_password
    )
    closers.callback(soap.http.close)

    payroll = FlatFile(settings.payroll_dir / "PAYROLL.DAT", settings.payroll_dir / "PAYROLL.CPY")

    register_erp_tools(registry, erp, settings.policy, max_rows=settings.max_rows)
    register_hr_tools(registry, payroll, settings.policy)
    register_shipping_tools(registry, soap, erp)
    _register_context(registry)

    server = McpServer(
        SERVER_NAME,
        __version__,
        registry,
        authorizer=settings.policy.can_use_tool,
        instructions=INSTRUCTIONS,
    )
    listener, handle = _make_logger(settings)
    server.add_listener(listener)
    if handle:
        closers.callback(handle.close)
    return Runtime(server, settings, closers)
