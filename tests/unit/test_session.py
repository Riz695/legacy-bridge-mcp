"""MCP lifecycle + method dispatch, driven exactly like a client would over the wire."""

import pytest

from legacy_bridge.protocol.jsonrpc import INVALID_PARAMS, INVALID_REQUEST, METHOD_NOT_FOUND
from legacy_bridge.protocol.registry import (
    Prompt,
    PromptArgument,
    Registry,
    Resource,
    Tool,
    ToolError,
)
from legacy_bridge.protocol.session import (
    LATEST_PROTOCOL_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
    McpServer,
    Principal,
)

ADD_SCHEMA = {
    "type": "object",
    "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
    "required": ["a", "b"],
    "additionalProperties": False,
}


def build_server(authorizer=None) -> McpServer:
    reg = Registry()

    async def add(args, ctx):
        return {"sum": args["a"] + args["b"]}

    def fail(args, ctx):
        raise ToolError("legacy system is offline")

    def crash(args, ctx):
        raise RuntimeError("secret internal detail")

    def whoami(args, ctx):
        return f"{ctx.principal.name}:{ctx.principal.role}"

    reg.add_tool(Tool("add", "Add two integers", ADD_SCHEMA, add))
    reg.add_tool(Tool("fail", "Always fails", {"type": "object"}, fail))
    reg.add_tool(Tool("crash", "Crashes", {"type": "object"}, crash))
    reg.add_tool(Tool("whoami", "Who is calling", {"type": "object"}, whoami))
    reg.add_resource(
        Resource("legacy://doc", "doc", "A document", "text/plain", lambda ctx: "hello")
    )
    reg.add_prompt(
        Prompt(
            "greet",
            "Greet someone",
            [PromptArgument("name", "Who", required=True)],
            lambda args: f"Say hi to {args['name']}",
        )
    )
    return McpServer("test-server", "0.0.1", reg, authorizer=authorizer, instructions="be nice")


async def ready_session(server=None, principal=None):
    server = server or build_server()
    session = server.new_session(principal or Principal("tester", "admin"))
    resp = await session.handle(
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {
                "protocolVersion": LATEST_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1"},
            },
        }
    )
    assert "result" in resp
    assert await session.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    return session


def req(id_, method, params=None):
    msg = {"jsonrpc": "2.0", "id": id_, "method": method}
    if params is not None:
        msg["params"] = params
    return msg


# --- lifecycle -------------------------------------------------------------


async def test_initialize_returns_server_info_and_capabilities():
    session = build_server().new_session(Principal("t", "admin"))
    resp = await session.handle(
        req(
            1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}}
        )
    )
    result = resp["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["serverInfo"] == {"name": "test-server", "version": "0.0.1"}
    assert set(result["capabilities"]) >= {"tools", "resources", "prompts"}
    assert result["instructions"] == "be nice"


async def test_unknown_protocol_version_gets_servers_latest():
    session = build_server().new_session(Principal("t", "admin"))
    resp = await session.handle(
        req(
            1, "initialize", {"protocolVersion": "1999-01-01", "capabilities": {}, "clientInfo": {}}
        )
    )
    assert resp["result"]["protocolVersion"] == LATEST_PROTOCOL_VERSION


def test_supported_versions_include_all_handshake_revisions():
    assert {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"} <= set(
        SUPPORTED_PROTOCOL_VERSIONS
    )


async def test_requests_before_initialize_are_rejected():
    session = build_server().new_session(Principal("t", "admin"))
    resp = await session.handle(req(1, "tools/list"))
    assert resp["error"]["code"] == INVALID_REQUEST


async def test_ping_allowed_before_initialize():
    session = build_server().new_session(Principal("t", "admin"))
    assert (await session.handle(req(1, "ping")))["result"] == {}


async def test_initialize_twice_is_rejected():
    session = await ready_session()
    resp = await session.handle(
        req(
            2, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}}
        )
    )
    assert resp["error"]["code"] == INVALID_REQUEST


async def test_initialize_without_protocol_version_is_invalid_params():
    session = build_server().new_session(Principal("t", "admin"))
    resp = await session.handle(req(1, "initialize", {"capabilities": {}}))
    assert resp["error"]["code"] == INVALID_PARAMS


async def test_modern_discover_probe_gets_method_not_found_so_client_falls_back():
    session = build_server().new_session(Principal("t", "admin"))
    resp = await session.handle(req(1, "server/discover", {}))
    assert resp["error"]["code"] == METHOD_NOT_FOUND


async def test_unknown_method_is_method_not_found():
    session = await ready_session()
    resp = await session.handle(req(5, "does/not/exist"))
    assert resp["error"]["code"] == METHOD_NOT_FOUND
    assert resp["id"] == 5


async def test_garbage_line_returns_parse_error_with_null_id():
    session = await ready_session()
    resp = await session.handle_raw("{oops")
    assert resp["error"]["code"] == -32700
    assert resp["id"] is None


async def test_notifications_and_client_responses_get_no_reply():
    session = await ready_session()
    assert await session.handle({"jsonrpc": "2.0", "method": "notifications/cancelled"}) is None
    assert await session.handle({"jsonrpc": "2.0", "id": 99, "result": {}}) is None


# --- tools -----------------------------------------------------------------


async def test_tools_list_exposes_name_description_and_schema():
    session = await ready_session()
    tools = (await session.handle(req(1, "tools/list")))["result"]["tools"]
    add = next(t for t in tools if t["name"] == "add")
    assert add["description"] == "Add two integers"
    assert add["inputSchema"] == ADD_SCHEMA


async def test_tools_call_success_returns_text_and_structured_content():
    session = await ready_session()
    result = (
        await session.handle(req(1, "tools/call", {"name": "add", "arguments": {"a": 2, "b": 3}}))
    )["result"]
    assert result["isError"] is False
    assert result["structuredContent"] == {"sum": 5}
    assert '"sum": 5' in result["content"][0]["text"]


async def test_tools_call_string_result_is_plain_text():
    session = await ready_session()
    result = (await session.handle(req(1, "tools/call", {"name": "whoami", "arguments": {}})))[
        "result"
    ]
    assert result["content"] == [{"type": "text", "text": "tester:admin"}]
    assert "structuredContent" not in result


async def test_tools_call_unknown_tool_is_protocol_error():
    session = await ready_session()
    resp = await session.handle(req(1, "tools/call", {"name": "nope", "arguments": {}}))
    assert resp["error"]["code"] == INVALID_PARAMS


async def test_tools_call_schema_violation_is_tool_error_the_model_can_fix():
    session = await ready_session()
    result = (await session.handle(req(1, "tools/call", {"name": "add", "arguments": {"a": "x"}})))[
        "result"
    ]
    assert result["isError"] is True
    assert "Invalid arguments" in result["content"][0]["text"]


async def test_tool_error_is_reported_with_its_message():
    session = await ready_session()
    result = (await session.handle(req(1, "tools/call", {"name": "fail", "arguments": {}})))[
        "result"
    ]
    assert result["isError"] is True
    assert result["content"][0]["text"] == "legacy system is offline"


async def test_unexpected_exception_does_not_leak_internals():
    session = await ready_session()
    result = (await session.handle(req(1, "tools/call", {"name": "crash", "arguments": {}})))[
        "result"
    ]
    assert result["isError"] is True
    assert "secret internal detail" not in result["content"][0]["text"]


async def test_tools_call_missing_name_is_invalid_params():
    session = await ready_session()
    resp = await session.handle(req(1, "tools/call", {"arguments": {}}))
    assert resp["error"]["code"] == INVALID_PARAMS


# --- authorization hook ------------------------------------------------------


async def test_authorizer_filters_tools_list_and_blocks_calls():
    def only_add(principal, tool_name):
        return tool_name == "add"

    session = await ready_session(build_server(authorizer=only_add), Principal("ann", "analyst"))
    names = [t["name"] for t in (await session.handle(req(1, "tools/list")))["result"]["tools"]]
    assert names == ["add"]
    result = (await session.handle(req(2, "tools/call", {"name": "whoami", "arguments": {}})))[
        "result"
    ]
    assert result["isError"] is True
    assert "analyst" in result["content"][0]["text"]
    assert "not allowed" in result["content"][0]["text"]


# --- resources & prompts ---------------------------------------------------


async def test_resources_list_and_read():
    session = await ready_session()
    resources = (await session.handle(req(1, "resources/list")))["result"]["resources"]
    assert resources == [
        {
            "uri": "legacy://doc",
            "name": "doc",
            "description": "A document",
            "mimeType": "text/plain",
        }
    ]
    contents = (await session.handle(req(2, "resources/read", {"uri": "legacy://doc"})))["result"][
        "contents"
    ]
    assert contents == [{"uri": "legacy://doc", "mimeType": "text/plain", "text": "hello"}]


async def test_reading_unknown_resource_is_error():
    session = await ready_session()
    resp = await session.handle(req(1, "resources/read", {"uri": "legacy://missing"}))
    assert resp["error"]["code"] == -32002


async def test_prompts_list_and_get():
    session = await ready_session()
    prompts = (await session.handle(req(1, "prompts/list")))["result"]["prompts"]
    assert prompts[0]["name"] == "greet"
    assert prompts[0]["arguments"] == [{"name": "name", "description": "Who", "required": True}]
    result = (
        await session.handle(req(2, "prompts/get", {"name": "greet", "arguments": {"name": "Bo"}}))
    )["result"]
    assert result["messages"] == [
        {"role": "user", "content": {"type": "text", "text": "Say hi to Bo"}}
    ]


@pytest.mark.parametrize(
    "params",
    [{"name": "greet", "arguments": {}}, {"name": "unknown", "arguments": {}}],
)
async def test_prompts_get_errors(params):
    session = await ready_session()
    resp = await session.handle(req(1, "prompts/get", params))
    assert resp["error"]["code"] == INVALID_PARAMS


# --- request log (shown in the demo's "server log" panel) -------------------


async def test_request_log_records_tool_calls():
    events = []
    server = build_server()
    server.add_listener(events.append)
    session = await ready_session(server)
    await session.handle(req(1, "tools/call", {"name": "add", "arguments": {"a": 1, "b": 1}}))
    call = next(e for e in events if e["method"] == "tools/call")
    assert call["tool"] == "add"
    assert call["arguments"] == {"a": 1, "b": 1}
    assert call["principal"] == "tester"
    assert call["outcome"] == "ok"
    assert call["duration_ms"] >= 0
