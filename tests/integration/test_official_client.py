"""Conformance: the official MCP Python SDK client talks to our hand-written server.

The server itself contains no SDK code. If these pass, any spec-following client
(Claude Code, Claude Desktop, MCP Inspector, ...) can use it.
"""

import json
import sys
import threading
import time

import httpx2
import pytest
import uvicorn
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.client.streamable_http import streamable_http_client

from legacy_bridge.config import Settings
from legacy_bridge.protocol.session import Principal
from legacy_bridge.security.auth import ApiKeyAuthenticator, hash_key
from legacy_bridge.server import build_runtime
from legacy_bridge.transports.http import create_http_app

EXPECTED_TOOLS = {
    "erp_list_tables",
    "erp_describe_table",
    "erp_query",
    "erp_customer_summary",
    "erp_open_invoices",
    "erp_low_stock",
    "hr_employee_lookup",
    "hr_payroll_summary",
    "shipping_track",
    "shipping_rates",
}


def env_for(sqlite_url, legacy_dir, role):
    return {
        "LB_ERP_URL": sqlite_url,
        "LB_PAYROLL_DIR": str(legacy_dir / "mainframe"),
        "LB_SHIPMENTS_PATH": str(legacy_dir / "soap_mock" / "shipments.json"),
        "LB_ROLE": role,
    }


def text_of(result):
    return result.content[0].text


# ------------------------------------------------------------------ stdio


@pytest.fixture
def stdio_params(sqlite_url, legacy_dir):
    def make(role="finance"):
        return StdioServerParameters(
            command=sys.executable,
            args=["-m", "legacy_bridge", "serve", "--transport", "stdio"],
            env=env_for(sqlite_url, legacy_dir, role),
        )

    return make


async def test_stdio_handshake_and_tool_listing(stdio_params):
    async with Client(stdio_params("admin")) as client:
        assert client.session.protocol_version in ("2025-11-25", "2025-06-18")
        tools = {t.name for t in (await client.list_tools()).tools}
        assert tools == EXPECTED_TOOLS


async def test_stdio_tool_call_erp_query(stdio_params):
    async with Client(stdio_params()) as client:
        result = await client.call_tool("erp_query", {"sql": "SELECT COUNT(*) AS n FROM CUST_MST"})
        assert not result.is_error
        assert json.loads(text_of(result))["rows"] == [[60]]


async def test_stdio_guardrail_visible_to_client(stdio_params):
    async with Client(stdio_params()) as client:
        result = await client.call_tool("erp_query", {"sql": "DROP TABLE CUST_MST"})
        assert result.is_error
        assert "read-only" in text_of(result)


async def test_stdio_rbac_hides_tools_for_analyst(stdio_params):
    async with Client(stdio_params("analyst")) as client:
        tools = {t.name for t in (await client.list_tools()).tools}
        assert "hr_payroll_summary" not in tools and "erp_open_invoices" not in tools
        result = await client.call_tool("hr_payroll_summary", {})
        assert result.is_error and "not allowed" in text_of(result)


async def test_stdio_resources_and_prompts(stdio_params):
    async with Client(stdio_params()) as client:
        uris = {str(r.uri) for r in (await client.list_resources()).resources}
        assert {"legacy://erp/schema", "legacy://mainframe/copybook/PAYROLL"} <= uris
        schema = await client.read_resource("legacy://erp/schema")
        assert "CUST_MST" in schema.contents[0].text
        prompt = await client.get_prompt("monthly_revenue_report", {"month": "2026-10"})
        assert "2026-10" in prompt.messages[0].content.text


async def test_stdio_cross_system_shipping(stdio_params):
    async with Client(stdio_params()) as client:
        result = await client.call_tool("shipping_track", {"order_no": 500450})
        assert not result.is_error
        assert json.loads(text_of(result))["tracking_number"].startswith("1ST")


# ------------------------------------------------------------------ HTTP

KEY = "lb_integration_finance"


@pytest.fixture
def http_url(sqlite_url, legacy_dir):
    settings = Settings.load(env_for(sqlite_url, legacy_dir, "finance"))
    runtime = build_runtime(settings)
    app = create_http_app(
        runtime.server, ApiKeyAuthenticator({hash_key(KEY): Principal("fred", "finance")})
    )
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    thread.join(timeout=5)
    runtime.close()


async def test_http_full_session_with_api_key(http_url):
    headers = {"Authorization": f"Bearer {KEY}"}
    async with httpx2.AsyncClient(headers=headers) as http:
        async with Client(streamable_http_client(http_url, http_client=http)) as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            assert "erp_open_invoices" in tools
            result = await client.call_tool(
                "erp_open_invoices", {"min_days_overdue": 60, "as_of": "2026-12-01"}
            )
            data = json.loads(text_of(result))
            assert data["invoice_count"] > 0


async def test_http_without_key_cannot_connect(http_url):
    async with httpx2.AsyncClient() as http:
        with pytest.raises(BaseException):  # noqa: B017 - SDK wraps the 401 in its own exception group
            async with Client(streamable_http_client(http_url, http_client=http)) as client:
                await client.list_tools()
