"""JSON-RPC 2.0 framing for MCP, written by hand.

MCP messages are JSON-RPC 2.0 with three MCP-specific tightenings:

* request ids are strings or integers, never ``null``;
* ``params`` (when present) is always an object, never an array;
* batching was removed in protocol revision 2025-06-18.

This module only knows about the wire format. It has no idea what any method means.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

JSONRPC_VERSION = "2.0"

# Standard JSON-RPC error codes.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
# MCP-specific: resources/read on an unknown URI.
RESOURCE_NOT_FOUND = -32002

RequestId = str | int


class JsonRpcError(Exception):
    """An error that becomes a JSON-RPC ``error`` object on the wire."""

    def __init__(
        self,
        code: int,
        message: str,
        data: Any = None,
        request_id: RequestId | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data
        self.request_id = request_id


@dataclass(frozen=True)
class Request:
    id: RequestId
    method: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Notification:
    method: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Response:
    """A response sent *to* the server (e.g. the client answering a server request)."""

    id: RequestId
    result: Any = None
    error: dict[str, Any] | None = None


Message = Request | Notification | Response


def _valid_id(value: Any) -> bool:
    # bool is a subclass of int in Python; JSON true/false is not a valid id.
    return isinstance(value, str) or (isinstance(value, int) and not isinstance(value, bool))


def parse_message(raw: str | bytes | Any) -> Message:
    """Parse one JSON-RPC message (raw text or an already-decoded value).

    Raises:
        JsonRpcError: ``PARSE_ERROR`` for invalid JSON, ``INVALID_REQUEST`` for
            anything that is valid JSON but not a valid MCP JSON-RPC message.
    """
    if isinstance(raw, str | bytes | bytearray):
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as exc:
            raise JsonRpcError(PARSE_ERROR, "Parse error", str(exc)) from exc
    else:
        data = raw

    if isinstance(data, list):
        raise JsonRpcError(INVALID_REQUEST, "Batch requests are not supported by MCP")
    if not isinstance(data, dict):
        raise JsonRpcError(INVALID_REQUEST, "Message must be a JSON object")

    raw_id = data.get("id")
    recoverable_id = raw_id if _valid_id(raw_id) else None

    if data.get("jsonrpc") != JSONRPC_VERSION:
        raise JsonRpcError(
            INVALID_REQUEST, 'Field "jsonrpc" must be "2.0"', request_id=recoverable_id
        )

    has_id = "id" in data
    if has_id and not _valid_id(raw_id):
        raise JsonRpcError(INVALID_REQUEST, "Request id must be a string or an integer")

    if "method" in data:
        method = data["method"]
        if not isinstance(method, str) or not method:
            raise JsonRpcError(
                INVALID_REQUEST,
                'Field "method" must be a non-empty string',
                request_id=recoverable_id,
            )
        params = data.get("params", {})
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise JsonRpcError(
                INVALID_REQUEST, 'Field "params" must be an object', request_id=recoverable_id
            )
        if has_id:
            return Request(id=raw_id, method=method, params=params)
        return Notification(method=method, params=params)

    if has_id and ("result" in data or "error" in data):
        return Response(id=raw_id, result=data.get("result"), error=data.get("error"))

    raise JsonRpcError(
        INVALID_REQUEST, "Message is neither a request nor a response", request_id=recoverable_id
    )


def success_response(request_id: RequestId, result: Any) -> dict[str, Any]:
    return {"jsonrpc": JSONRPC_VERSION, "id": request_id, "result": result}


def error_response(
    request_id: RequestId | None, code: int, message: str, data: Any = None
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": JSONRPC_VERSION, "id": request_id, "error": error}


def encode(message: dict[str, Any]) -> str:
    """Serialise compactly; MCP stdio framing forbids embedded newlines."""
    return json.dumps(message, separators=(",", ":"), ensure_ascii=False, default=str)
