"""Streamable HTTP transport (MCP 2025-03-26 and later), hand-rolled on Starlette.

One endpoint, ``/mcp``:

* ``POST``   one JSON-RPC message. Requests get ``application/json`` back;
  notifications and client responses get ``202 Accepted``.
* ``GET``    would open a server-to-client SSE stream. This server never
  initiates messages, so it answers ``405`` as the spec allows.
* ``DELETE`` ends the session named by ``Mcp-Session-Id``.

Security controls, in the order they run:

1. ``Origin`` allowlist (blocks DNS-rebinding attacks from browsers);
2. bearer API key -> ``Principal`` (401 + ``WWW-Authenticate`` otherwise);
3. body size cap (413);
4. session binding: a session id only works with the key that created it (403);
5. ``MCP-Protocol-Version`` header must be a version this server speaks (400).
"""

from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass, field

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from legacy_bridge.protocol.jsonrpc import INVALID_REQUEST, PARSE_ERROR, error_response
from legacy_bridge.protocol.session import (
    SUPPORTED_PROTOCOL_VERSIONS,
    McpServer,
    Principal,
    ServerSession,
)
from legacy_bridge.security.auth import ApiKeyAuthenticator

SESSION_HEADER = "mcp-session-id"
VERSION_HEADER = "mcp-protocol-version"


@dataclass
class _Entry:
    session: ServerSession
    principal: Principal
    last_seen: float = field(default_factory=time.monotonic)


class SessionStore:
    def __init__(self, ttl_s: float, max_sessions: int) -> None:
        self.ttl_s = ttl_s
        self.max_sessions = max_sessions
        self._entries: dict[str, _Entry] = {}

    def _evict(self) -> None:
        now = time.monotonic()
        for sid in [s for s, e in self._entries.items() if now - e.last_seen > self.ttl_s]:
            del self._entries[sid]
        while len(self._entries) >= self.max_sessions:
            oldest = min(self._entries, key=lambda s: self._entries[s].last_seen)
            del self._entries[oldest]

    def create(self, server: McpServer, principal: Principal) -> tuple[str, ServerSession]:
        self._evict()
        sid = secrets.token_urlsafe(32)
        session = server.new_session(principal, session_id=sid)
        self._entries[sid] = _Entry(session, principal)
        return sid, session

    def get(self, sid: str) -> _Entry | None:
        entry = self._entries.get(sid)
        if entry is None or time.monotonic() - entry.last_seen > self.ttl_s:
            self._entries.pop(sid, None)
            return None
        entry.last_seen = time.monotonic()
        return entry

    def delete(self, sid: str) -> bool:
        return self._entries.pop(sid, None) is not None


def _rpc_error(status: int, code: int, message: str, request_id=None, headers=None) -> JSONResponse:
    return JSONResponse(
        error_response(request_id, code, message), status_code=status, headers=headers
    )


def create_http_app(
    server: McpServer,
    authenticator: ApiKeyAuthenticator,
    *,
    allowed_origins: set[str] | None = None,
    max_body_bytes: int = 1_000_000,
    session_ttl_s: float = 1800,
    max_sessions: int = 1000,
) -> Starlette:
    sessions = SessionStore(session_ttl_s, max_sessions)
    origins = allowed_origins or set()

    def guard(request: Request) -> Response | Principal:
        origin = request.headers.get("origin")
        if origin is not None and origin not in origins:
            return _rpc_error(403, INVALID_REQUEST, f"Origin {origin} is not allowed")
        principal = authenticator.authenticate(request.headers.get("authorization"))
        if principal is None:
            return _rpc_error(
                401,
                INVALID_REQUEST,
                "Missing or invalid API key",
                headers={"WWW-Authenticate": 'Bearer realm="legacy-bridge"'},
            )
        return principal

    def find_session(request: Request, principal: Principal) -> Response | _Entry:
        sid = request.headers.get(SESSION_HEADER)
        if not sid:
            return _rpc_error(400, INVALID_REQUEST, "Missing Mcp-Session-Id header")
        entry = sessions.get(sid)
        if entry is None:
            return _rpc_error(404, INVALID_REQUEST, "Unknown or expired session")
        if entry.principal != principal:
            return _rpc_error(403, INVALID_REQUEST, "Session belongs to a different API key")
        return entry

    async def post(request: Request) -> Response:
        checked = guard(request)
        if isinstance(checked, Response):
            return checked
        principal = checked

        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > max_body_bytes:
            return _rpc_error(413, INVALID_REQUEST, "Request body too large")
        body = await request.body()
        if len(body) > max_body_bytes:
            return _rpc_error(413, INVALID_REQUEST, "Request body too large")
        try:
            message = json.loads(body)
        except ValueError:
            return _rpc_error(400, PARSE_ERROR, "Parse error")

        is_initialize = isinstance(message, dict) and message.get("method") == "initialize"
        headers: dict[str, str] = {}
        if is_initialize:
            sid, session = sessions.create(server, principal)
            headers["Mcp-Session-Id"] = sid
        else:
            version = request.headers.get(VERSION_HEADER)
            if version is not None and version not in SUPPORTED_PROTOCOL_VERSIONS:
                return _rpc_error(
                    400, INVALID_REQUEST, f"Unsupported MCP-Protocol-Version {version}"
                )
            found = find_session(request, principal)
            if isinstance(found, Response):
                return found
            session = found.session

        response = await session.handle(message)
        if response is None:
            return Response(status_code=202, headers=headers)
        return JSONResponse(response, headers=headers)

    async def get(request: Request) -> Response:
        checked = guard(request)
        if isinstance(checked, Response):
            return checked
        return Response(status_code=405, headers={"Allow": "POST, DELETE"})

    async def delete(request: Request) -> Response:
        checked = guard(request)
        if isinstance(checked, Response):
            return checked
        found = find_session(request, checked)
        if isinstance(found, Response):
            return found
        sessions.delete(request.headers[SESSION_HEADER])
        return Response(status_code=204)

    async def health(request: Request) -> Response:
        return JSONResponse({"status": "ok", "server": server.name, "version": server.version})

    return Starlette(
        routes=[
            Route("/mcp", post, methods=["POST"]),
            Route("/mcp", get, methods=["GET"]),
            Route("/mcp", delete, methods=["DELETE"]),
            Route("/healthz", health, methods=["GET"]),
        ]
    )
