"""stdio transport: newline-delimited JSON-RPC over stdin/stdout."""

import asyncio
import json

from legacy_bridge.protocol.registry import Registry, Tool
from legacy_bridge.protocol.session import McpServer, Principal
from legacy_bridge.transports.stdio import run_stdio_session


class Collector:
    def __init__(self):
        self.lines: list[str] = []

    async def write_line(self, line: str) -> None:
        self.lines.append(line)


def make_session():
    reg = Registry()

    async def slow(args, ctx):
        await asyncio.sleep(0.05)
        return "slow done"

    reg.add_tool(Tool("slow", "slow tool", {"type": "object"}, slow))
    reg.add_tool(Tool("fast", "fast tool", {"type": "object"}, lambda a, c: "fast done"))
    return McpServer("s", "1", reg).new_session(Principal("p", "admin"))


def feed(*messages: str) -> asyncio.StreamReader:
    reader = asyncio.StreamReader()
    for m in messages:
        reader.feed_data((m + "\n").encode())
    reader.feed_eof()
    return reader


INIT = json.dumps(
    {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}},
    }
)


async def test_each_request_gets_one_compact_json_line():
    out = Collector()
    await run_stdio_session(make_session(), feed(INIT), out.write_line)
    assert len(out.lines) == 1
    assert "\n" not in out.lines[0]
    assert json.loads(out.lines[0])["id"] == 1


async def test_blank_lines_ignored_and_bad_json_answered():
    out = Collector()
    await run_stdio_session(make_session(), feed("", "   ", "{bad"), out.write_line)
    assert len(out.lines) == 1
    assert json.loads(out.lines[0])["error"]["code"] == -32700


async def test_notifications_produce_no_output():
    out = Collector()
    note = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
    await run_stdio_session(make_session(), feed(INIT, note), out.write_line)
    assert len(out.lines) == 1


async def test_requests_run_concurrently_so_slow_tool_does_not_block_fast_one():
    out = Collector()
    call = lambda i, name: json.dumps(  # noqa: E731
        {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name}}
    )
    await run_stdio_session(
        make_session(), feed(INIT, call(2, "slow"), call(3, "fast")), out.write_line
    )
    ids = [json.loads(line)["id"] for line in out.lines]
    assert ids == [1, 3, 2]
