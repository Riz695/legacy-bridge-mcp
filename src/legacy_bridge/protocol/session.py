"""The MCP server core: lifecycle state machine and method dispatch.

``McpServer`` holds what is shared (identity, registry, authorization policy).
``ServerSession`` holds per-connection state (has the client initialized? which
protocol version was agreed? who is calling?). Transports create one session
per connection and feed it decoded messages; the session returns the response
dict to send back, or ``None`` for notifications.

Lifecycle (handshake era, protocol revisions 2024-11-05 .. 2025-11-25)::

    NEW --initialize--> INITIALIZING --notifications/initialized--> READY
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from legacy_bridge.protocol.jsonrpc import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    RESOURCE_NOT_FOUND,
    JsonRpcError,
    Notification,
    Request,
    Response,
    error_response,
    parse_message,
    success_response,
)
from legacy_bridge.protocol.registry import Registry, ToolError

logger = logging.getLogger("legacy_bridge.session")

# Oldest -> newest. All are negotiated with the initialize handshake.
SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = (
    "2024-11-05",
    "2025-03-26",
    "2025-06-18",
    "2025-11-25",
)
LATEST_PROTOCOL_VERSION = SUPPORTED_PROTOCOL_VERSIONS[-1]


@dataclass(frozen=True)
class Principal:
    """Who is on the other end of the connection, and their role."""

    name: str
    role: str


@dataclass
class CallContext:
    principal: Principal
    session_id: str | None = None


Authorizer = Callable[[Principal, str], bool]
Listener = Callable[[dict[str, Any]], None]


class State(Enum):
    NEW = "new"
    INITIALIZING = "initializing"
    READY = "ready"


class McpServer:
    def __init__(
        self,
        name: str,
        version: str,
        registry: Registry,
        *,
        authorizer: Authorizer | None = None,
        instructions: str | None = None,
    ) -> None:
        self.name = name
        self.version = version
        self.registry = registry
        self.authorizer: Authorizer = authorizer or (lambda principal, tool: True)
        self.instructions = instructions
        self._listeners: list[Listener] = []

    def new_session(self, principal: Principal, session_id: str | None = None) -> ServerSession:
        return ServerSession(self, principal, session_id)

    def add_listener(self, listener: Listener) -> None:
        """Subscribe to one event per handled request (used for logs and the demo panel)."""
        self._listeners.append(listener)

    def emit(self, event: dict[str, Any]) -> None:
        for listener in self._listeners:
            try:
                listener(event)
            except Exception:  # a broken listener must never break the protocol
                logger.exception("request listener failed")


class ServerSession:
    def __init__(self, server: McpServer, principal: Principal, session_id: str | None) -> None:
        self.server = server
        self.principal = principal
        self.session_id = session_id
        self.state = State.NEW
        self.protocol_version: str | None = None
        self.client_info: dict[str, Any] = {}

    # ------------------------------------------------------------------ entry points

    async def handle_raw(self, line: str | bytes) -> dict[str, Any] | None:
        """Handle one undecoded message (one stdio line or one HTTP body)."""
        try:
            message = parse_message(line)
        except JsonRpcError as exc:
            return error_response(exc.request_id, exc.code, exc.message, exc.data)
        return await self._dispatch(message)

    async def handle(self, message: Any) -> dict[str, Any] | None:
        """Handle one decoded JSON value."""
        try:
            parsed = parse_message(message)
        except JsonRpcError as exc:
            return error_response(exc.request_id, exc.code, exc.message, exc.data)
        return await self._dispatch(parsed)

    # ------------------------------------------------------------------ dispatch

    async def _dispatch(self, message: Request | Notification | Response) -> dict[str, Any] | None:
        if isinstance(message, Response):
            return None  # this server never sends requests, so nothing to correlate
        if isinstance(message, Notification):
            self._on_notification(message)
            return None

        started = time.perf_counter()
        event: dict[str, Any] = {
            "ts": time.time(),
            "session": self.session_id,
            "principal": self.principal.name,
            "role": self.principal.role,
            "method": message.method,
            "id": message.id,
        }
        try:
            result = await self._on_request(message, event)
            response = success_response(message.id, result)
            if isinstance(result, dict) and result.get("isError"):
                event["outcome"] = "tool_error"
                event["error"] = result["content"][0]["text"]
            else:
                event.setdefault("outcome", "ok")
        except JsonRpcError as exc:
            response = error_response(message.id, exc.code, exc.message, exc.data)
            event["outcome"] = "rpc_error"
            event["error"] = exc.message
        except Exception:
            logger.exception("internal error handling %s", message.method)
            response = error_response(message.id, INTERNAL_ERROR, "Internal error")
            event["outcome"] = "internal_error"
        event["duration_ms"] = round((time.perf_counter() - started) * 1000, 2)
        self.server.emit(event)
        return response

    def _on_notification(self, note: Notification) -> None:
        if note.method == "notifications/initialized" and self.state is State.INITIALIZING:
            self.state = State.READY
        # notifications/cancelled, roots changes etc. need no action for this server.

    async def _on_request(self, request: Request, event: dict[str, Any]) -> Any:
        method = request.method
        if method == "initialize":
            return self._initialize(request.params)
        if method == "ping":
            return {}
        handlers = {
            "tools/list": self._tools_list,
            "tools/call": self._tools_call,
            "resources/list": self._resources_list,
            "resources/read": self._resources_read,
            "resources/templates/list": lambda params, event: {"resourceTemplates": []},
            "prompts/list": self._prompts_list,
            "prompts/get": self._prompts_get,
        }
        handler = handlers.get(method)
        if handler is None:
            # Includes 2026-era "server/discover": method-not-found tells modern
            # clients to fall back to the initialize handshake.
            raise JsonRpcError(METHOD_NOT_FOUND, f"Method not found: {method}")
        if self.state is State.NEW:
            raise JsonRpcError(INVALID_REQUEST, "Server not initialized: send 'initialize' first")
        result = handler(request.params, event)
        if inspect.isawaitable(result):
            result = await result
        return result

    # ------------------------------------------------------------------ lifecycle

    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        if self.state is not State.NEW:
            raise JsonRpcError(INVALID_REQUEST, "Session already initialized")
        requested = params.get("protocolVersion")
        if not isinstance(requested, str):
            raise JsonRpcError(INVALID_PARAMS, "initialize requires a string 'protocolVersion'")

        # Version negotiation: echo the client's version if we speak it,
        # otherwise offer our latest and let the client decide.
        self.protocol_version = (
            requested if requested in SUPPORTED_PROTOCOL_VERSIONS else LATEST_PROTOCOL_VERSION
        )
        self.client_info = params.get("clientInfo") or {}
        self.state = State.INITIALIZING

        result: dict[str, Any] = {
            "protocolVersion": self.protocol_version,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
                "prompts": {"listChanged": False},
            },
            "serverInfo": {"name": self.server.name, "version": self.server.version},
        }
        if self.server.instructions:
            result["instructions"] = self.server.instructions
        return result

    # ------------------------------------------------------------------ tools

    def _allowed(self, tool_name: str) -> bool:
        return self.server.authorizer(self.principal, tool_name)

    def _tools_list(self, params: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
        tools = [t.describe() for t in self.server.registry.tools() if self._allowed(t.name)]
        return {"tools": tools}

    async def _tools_call(self, params: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str):
            raise JsonRpcError(INVALID_PARAMS, "tools/call requires a string 'name'")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise JsonRpcError(INVALID_PARAMS, "'arguments' must be an object")
        event["tool"] = name
        event["arguments"] = arguments

        tool = self.server.registry.get_tool(name)
        if tool is None:
            raise JsonRpcError(INVALID_PARAMS, f"Unknown tool: {name}")

        if not self._allowed(name):
            return _tool_error(
                f"Access denied: role '{self.principal.role}' is not allowed to use tool '{name}'."
            )

        problems = tool.validation_errors(arguments)
        if problems:
            return _tool_error("Invalid arguments: " + "; ".join(problems))

        ctx = CallContext(principal=self.principal, session_id=self.session_id)
        try:
            if inspect.iscoroutinefunction(tool.handler):
                value = await tool.handler(arguments, ctx)
            else:
                # Legacy drivers block; keep the event loop free for other sessions.
                value = await asyncio.to_thread(tool.handler, arguments, ctx)
        except ToolError as exc:
            return _tool_error(str(exc))
        except Exception:
            logger.exception("tool %s crashed", name)
            return _tool_error(
                f"Tool '{name}' failed unexpectedly. The error was logged on the server."
            )
        return _tool_result(value)

    # ------------------------------------------------------------------ resources

    def _resources_list(self, params: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
        return {"resources": [r.describe() for r in self.server.registry.resources()]}

    def _resources_read(self, params: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
        uri = params.get("uri")
        if not isinstance(uri, str):
            raise JsonRpcError(INVALID_PARAMS, "resources/read requires a string 'uri'")
        event["uri"] = uri
        resource = self.server.registry.get_resource(uri)
        if resource is None:
            raise JsonRpcError(RESOURCE_NOT_FOUND, "Resource not found", {"uri": uri})
        text = resource.reader(CallContext(self.principal, self.session_id))
        return {"contents": [{"uri": uri, "mimeType": resource.mime_type, "text": text}]}

    # ------------------------------------------------------------------ prompts

    def _prompts_list(self, params: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
        return {"prompts": [p.describe() for p in self.server.registry.prompts()]}

    def _prompts_get(self, params: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        prompt = self.server.registry.get_prompt(name) if isinstance(name, str) else None
        if prompt is None:
            raise JsonRpcError(INVALID_PARAMS, f"Unknown prompt: {name}")
        args = params.get("arguments") or {}
        missing = [a.name for a in prompt.arguments if a.required and a.name not in args]
        if missing:
            raise JsonRpcError(INVALID_PARAMS, f"Missing required prompt arguments: {missing}")
        text = prompt.render(args)
        return {
            "description": prompt.description,
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
        }


def _tool_error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _tool_result(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        return {"content": [{"type": "text", "text": value}], "isError": False}
    text = json.dumps(value, indent=2, default=str)
    result: dict[str, Any] = {"content": [{"type": "text", "text": text}], "isError": False}
    if isinstance(value, dict):
        # Typed copy of the same data for clients that consume structured output.
        result["structuredContent"] = json.loads(text)
    return result
