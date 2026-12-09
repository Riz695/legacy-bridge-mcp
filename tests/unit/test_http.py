"""Streamable HTTP transport: auth, sessions, origin checks, status codes."""

import httpx
import pytest

from legacy_bridge.protocol.registry import Registry, Tool
from legacy_bridge.protocol.session import McpServer, Principal
from legacy_bridge.security.auth import ApiKeyAuthenticator, hash_key
from legacy_bridge.transports.http import create_http_app

ANALYST_KEY = "lb_analyst_test_key"
FINANCE_KEY = "lb_finance_test_key"
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}},
}
ACCEPT = {"Accept": "application/json, text/event-stream"}


def build_app(**kw):
    reg = Registry()
    reg.add_tool(Tool("whoami", "who", {"type": "object"}, lambda a, c: c.principal.role))
    server = McpServer("http-test", "1", reg)
    auth = ApiKeyAuthenticator(
        {
            hash_key(ANALYST_KEY): Principal("ann", "analyst"),
            hash_key(FINANCE_KEY): Principal("fred", "finance"),
        }
    )
    return create_http_app(server, auth, **kw)


@pytest.fixture
async def client():
    app = build_app(allowed_origins={"http://localhost:6274"})
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as c:
        yield c


def bearer(key):
    return {"Authorization": f"Bearer {key}", **ACCEPT}


async def open_session(client, key=ANALYST_KEY):
    r = await client.post("/mcp", json=INIT, headers=bearer(key))
    assert r.status_code == 200
    sid = r.headers["mcp-session-id"]
    await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={**bearer(key), "Mcp-Session-Id": sid},
    )
    return sid


# --- auth ------------------------------------------------------------------


def test_hash_key_is_sha256_hex():
    assert len(hash_key("x")) == 64


def test_authenticator_rejects_unknown_and_malformed():
    auth = ApiKeyAuthenticator({hash_key("good"): Principal("a", "analyst")})
    assert auth.authenticate("Bearer good") == Principal("a", "analyst")
    assert auth.authenticate("Bearer bad") is None
    assert auth.authenticate("Basic good") is None
    assert auth.authenticate(None) is None


async def test_missing_token_is_401_with_www_authenticate(client):
    r = await client.post("/mcp", json=INIT, headers=ACCEPT)
    assert r.status_code == 401
    assert r.headers["www-authenticate"].startswith("Bearer")


async def test_wrong_token_is_401(client):
    r = await client.post("/mcp", json=INIT, headers=bearer("nope"))
    assert r.status_code == 401


# --- sessions --------------------------------------------------------------


async def test_initialize_returns_session_id_and_json(client):
    r = await client.post("/mcp", json=INIT, headers=bearer(ANALYST_KEY))
    assert r.headers["content-type"].startswith("application/json")
    assert r.json()["result"]["serverInfo"]["name"] == "http-test"
    assert len(r.headers["mcp-session-id"]) >= 32


async def test_call_uses_principal_from_api_key(client):
    sid = await open_session(client, FINANCE_KEY)
    r = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "whoami"}},
        headers={**bearer(FINANCE_KEY), "Mcp-Session-Id": sid},
    )
    assert r.json()["result"]["content"][0]["text"] == "finance"


async def test_notification_gets_202(client):
    r = await client.post("/mcp", json=INIT, headers=bearer(ANALYST_KEY))
    sid = r.headers["mcp-session-id"]
    r = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={**bearer(ANALYST_KEY), "Mcp-Session-Id": sid},
    )
    assert r.status_code == 202 and r.content == b""


async def test_request_without_session_id_is_400(client):
    r = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        headers=bearer(ANALYST_KEY),
    )
    assert r.status_code == 400


async def test_unknown_session_is_404(client):
    r = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        headers={**bearer(ANALYST_KEY), "Mcp-Session-Id": "deadbeef"},
    )
    assert r.status_code == 404


async def test_session_cannot_be_hijacked_with_another_key(client):
    sid = await open_session(client, ANALYST_KEY)
    r = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        headers={**bearer(FINANCE_KEY), "Mcp-Session-Id": sid},
    )
    assert r.status_code == 403


async def test_delete_terminates_session(client):
    sid = await open_session(client)
    r = await client.delete("/mcp", headers={**bearer(ANALYST_KEY), "Mcp-Session-Id": sid})
    assert r.status_code == 204
    r = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "ping"},
        headers={**bearer(ANALYST_KEY), "Mcp-Session-Id": sid},
    )
    assert r.status_code == 404


async def test_get_stream_not_offered(client):
    r = await client.get("/mcp", headers=bearer(ANALYST_KEY))
    assert r.status_code == 405


# --- hardening -------------------------------------------------------------


async def test_foreign_origin_is_rejected(client):
    r = await client.post(
        "/mcp", json=INIT, headers={**bearer(ANALYST_KEY), "Origin": "http://evil.example"}
    )
    assert r.status_code == 403


async def test_allowed_origin_is_accepted(client):
    r = await client.post(
        "/mcp", json=INIT, headers={**bearer(ANALYST_KEY), "Origin": "http://localhost:6274"}
    )
    assert r.status_code == 200


async def test_unsupported_protocol_version_header_is_400(client):
    sid = await open_session(client)
    r = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "ping"},
        headers={
            **bearer(ANALYST_KEY),
            "Mcp-Session-Id": sid,
            "MCP-Protocol-Version": "1999-01-01",
        },
    )
    assert r.status_code == 400


async def test_invalid_json_body_is_400_with_parse_error(client):
    r = await client.post(
        "/mcp",
        content=b"{nope",
        headers={**bearer(ANALYST_KEY), "Content-Type": "application/json"},
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == -32700


async def test_oversized_body_is_413():
    app = build_app(max_body_bytes=100)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://x") as c:
        r = await c.post("/mcp", content=b"x" * 500, headers=bearer(ANALYST_KEY))
    assert r.status_code == 413


async def test_health_endpoint_needs_no_auth(client):
    r = await client.get("/healthz")
    assert r.status_code == 200 and r.json()["status"] == "ok"
