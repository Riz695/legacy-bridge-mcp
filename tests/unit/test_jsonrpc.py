"""JSON-RPC 2.0 framing: the wire format every MCP message uses."""

import json

import pytest

from legacy_bridge.protocol.jsonrpc import (
    INVALID_REQUEST,
    PARSE_ERROR,
    JsonRpcError,
    Notification,
    Request,
    Response,
    error_response,
    parse_message,
    success_response,
)


def test_parses_request_with_params():
    msg = parse_message('{"jsonrpc": "2.0", "id": 7, "method": "tools/list", "params": {"a": 1}}')
    assert msg == Request(id=7, method="tools/list", params={"a": 1})


def test_parses_request_with_string_id_and_no_params():
    msg = parse_message({"jsonrpc": "2.0", "id": "abc", "method": "ping"})
    assert msg == Request(id="abc", method="ping", params={})


def test_parses_notification_when_id_missing():
    msg = parse_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert msg == Notification(method="notifications/initialized", params={})


def test_parses_response_from_client():
    msg = parse_message({"jsonrpc": "2.0", "id": 1, "result": {}})
    assert isinstance(msg, Response)
    assert msg.id == 1


def test_invalid_json_is_parse_error():
    with pytest.raises(JsonRpcError) as exc:
        parse_message("{not json")
    assert exc.value.code == PARSE_ERROR


@pytest.mark.parametrize(
    "payload",
    [
        {"id": 1, "method": "ping"},  # missing jsonrpc
        {"jsonrpc": "1.0", "id": 1, "method": "ping"},  # wrong version
        {"jsonrpc": "2.0", "id": 1, "method": 5},  # method not a string
        {"jsonrpc": "2.0", "id": None, "method": "ping"},  # MCP forbids null ids
        {"jsonrpc": "2.0", "id": 1.5, "method": "ping"},  # ids are strings or integers
        {"jsonrpc": "2.0", "id": True, "method": "ping"},  # bool is not an int here
        {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": [1, 2]},  # MCP params are objects
        "\"just a string\"",  # valid JSON, but not an object
        42,
    ],
)
def test_malformed_messages_are_invalid_request(payload):
    with pytest.raises(JsonRpcError) as exc:
        parse_message(payload)
    assert exc.value.code == INVALID_REQUEST


def test_batches_are_rejected():
    # JSON-RPC batching was removed from MCP in 2025-06-18.
    with pytest.raises(JsonRpcError) as exc:
        parse_message('[{"jsonrpc": "2.0", "id": 1, "method": "ping"}]')
    assert exc.value.code == INVALID_REQUEST


def test_invalid_request_error_keeps_id_when_recoverable():
    with pytest.raises(JsonRpcError) as exc:
        parse_message({"jsonrpc": "2.0", "id": 9, "method": 5})
    assert exc.value.request_id == 9


def test_success_response_shape():
    assert success_response(3, {"ok": True}) == {"jsonrpc": "2.0", "id": 3, "result": {"ok": True}}


def test_error_response_shape_with_data():
    resp = error_response(3, -32602, "bad", {"field": "x"})
    assert resp == {
        "jsonrpc": "2.0",
        "id": 3,
        "error": {"code": -32602, "message": "bad", "data": {"field": "x"}},
    }


def test_error_response_omits_data_when_none():
    resp = error_response(None, -32700, "Parse error")
    assert "data" not in resp["error"]
    assert json.dumps(resp)  # serialisable
