"""stdio transport.

The client launches the server as a subprocess. Each JSON-RPC message is one
line of UTF-8 JSON on stdin (client -> server) or stdout (server -> client).
stdout is reserved for protocol traffic: all logging goes to stderr.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Awaitable, Callable

from legacy_bridge.protocol.jsonrpc import encode
from legacy_bridge.protocol.session import ServerSession

WriteLine = Callable[[str], Awaitable[None]]

# Lines can carry large tool results; asyncio's 64 KiB default is too small.
MAX_LINE_BYTES = 16 * 1024 * 1024


async def run_stdio_session(
    session: ServerSession, reader: asyncio.StreamReader, write_line: WriteLine
) -> None:
    """Serve one session until EOF.

    Initialization messages are handled in order. After that, every request
    runs as its own task, so a slow legacy query never blocks ``ping`` or a
    fast lookup. Responses are written as they complete.
    """
    write_lock = asyncio.Lock()
    tasks: set[asyncio.Task[None]] = set()

    async def process(line: bytes) -> None:
        response = await session.handle_raw(line)
        if response is not None:
            async with write_lock:
                await write_line(encode(response))

    while True:
        line = await reader.readline()
        if not line:
            break
        if not line.strip():
            continue
        if session.protocol_version is None:
            await process(line)  # keep the handshake strictly ordered
            continue
        task = asyncio.create_task(process(line))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    if tasks:
        await asyncio.gather(*tasks)


async def serve_stdio(session: ServerSession) -> None:
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=MAX_LINE_BYTES)
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)

    stdout = sys.stdout.buffer

    async def write_line(text: str) -> None:
        stdout.write(text.encode("utf-8") + b"\n")
        stdout.flush()

    await run_stdio_session(session, reader, write_line)
