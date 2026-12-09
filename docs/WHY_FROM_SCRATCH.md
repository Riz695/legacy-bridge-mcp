# Why build the MCP protocol layer from scratch?

**Short answer:** to understand MCP at the wire level, and to show what you gain and lose by owning
the protocol layer instead of depending on the official SDK. For most production teams the
**official SDK is the right default**. This page explains when it isn't, with measurements.

"From scratch" here means the **protocol layer**: JSON-RPC parsing, the MCP lifecycle, version
negotiation, capability exchange, dispatch, and both transports. Ordinary libraries are still
used where they are not MCP-specific: Starlette/Uvicorn for HTTP, `jsonschema` for argument
validation, SQLAlchemy for databases.

## Pros

| Benefit | Why it matters |
|---|---|
| **Wire-level understanding** | When Claude Code sends `server/discover` before `initialize`, or a client sends a `null` id, I know exactly what the spec says and what the server does. Debugging any MCP integration becomes much easier. |
| **Small dependency tree** | 12 packages vs 25 for the protocol layer (measured below). Banks, insurers, hospitals and government agencies review every dependency. Fewer packages mean a faster security review and a smaller supply-chain attack surface. |
| **Full control of security hooks** | Auth, RBAC, session binding and request logging sit exactly where I want them in the request path, without working around framework abstractions. |
| **Auditable** | About 730 lines of protocol code. A security reviewer can read all of it in an afternoon. |
| **Performance headroom** | Measured: about 2x faster cold start, about 35% less memory, and lower per-request overhead. That matters for serverless or per-user process spawning. |
| **Portability** | The protocol core has no async framework dependency beyond `asyncio`, so it could be ported to restricted runtimes. |

## Cons

| Cost | Mitigation in this repo |
|---|---|
| **You track the spec yourself.** MCP moves fast. The 2026-07-28 revision adds a stateless `server/discover` era that this server does not implement yet. | The server answers `server/discover` with "method not found", which is the documented signal for clients to fall back to the handshake. Claude Code does this. |
| **Missing features.** No sampling, elicitation, roots, progress notifications, server-initiated SSE streams, or a built-in OAuth 2.1 authorization server. | Documented. The HTTP transport uses API keys. OAuth would sit in front (gateway) or be added later. |
| **More code to own.** Every bug in the protocol layer is your bug. | 192 tests, plus **conformance tests that drive the server with the official SDK client** over stdio and HTTP. |
| **Risk of subtle spec deviations** | Same conformance tests, plus real Claude Code sessions in the demo. |
| **Onboarding** | New team members know the SDK. They don't know this code. |

## When to choose which

```mermaid
flowchart TD
    A["Building an MCP server"] --> B{"Strict dependency / supply-chain<br/>review? (finance, health, gov)"}
    B -- yes --> S["Consider a minimal hand-written<br/>protocol layer + conformance tests"]
    B -- no --> C{"Need sampling, elicitation,<br/>OAuth, server push?"}
    C -- yes --> SDK["Use the official SDK"]
    C -- no --> D{"Unusual runtime or transport,<br/>or very tight startup / memory budget?"}
    D -- yes --> S
    D -- no --> SDK
```

## Measured comparison

Both servers serve **the same ERP tools with the same handler code** over stdio. The only difference
is the MCP layer: hand-written (`legacy-bridge`) vs the official Python SDK's `MCPServer`
([baseline source](../benchmarks/sdk_baseline/server.py)). To be conservative, legacy-bridge loads
all 10 tools, resources and prompts, while the SDK baseline loads only 3 tools.

![overview](images/bench_overview.png)

![latency](images/bench_latency.png)

### Table view

| Metric | legacy-bridge (from scratch) | official SDK (MCPServer) |
|---|---:|---:|
| Cold start to first `initialize` reply (median of 10) | **417 ms** | 811 ms |
| Memory (RSS) after 1,600+ calls | **59.9 MB** | 93.0 MB |
| `ping` p50 | **0.07 ms** | 0.55 ms |
| `tools/list` p50 | **0.16 ms** | 0.56 ms |
| `tools/call erp_low_stock` p50 | **0.55 ms** | 1.45 ms |
| `tools/call erp_query` p50 / p95 | **1.42 / 1.66 ms** | 2.66 / 4.61 ms |
| Protocol-layer packages (transitive) | **12** (4.1 MB) | 25 (14.4 MB) |
| Protocol code you maintain | 732 lines | 0 (30,361 lines maintained upstream) |

Raw numbers: [`benchmarks/results.json`](../benchmarks/results.json). Machine: Linux, Python 3.12.
Reproduce:

```bash
uv run python benchmarks/compare.py
uv run --group bench python benchmarks/charts.py
```

### Reading the numbers honestly

- Sub-millisecond differences don't matter next to a database round-trip or an LLM call that takes
  seconds. The latency gap is a nice-to-have, not a reason on its own.
- The cold-start and memory gaps matter when you spawn **one server process per user or per
  session**, which is common with stdio servers.
- The SDK does much more: typed models, both protocol eras, OAuth, sampling. Part of its cost buys
  features this server doesn't have.
- **The dependency count is the strongest argument in regulated environments.** The SDK's tree
  includes pydantic, an HTTP client, JWT, OpenTelemetry and SSE libraries that each need review.

## What I learned building it

- **The lifecycle is small but strict.** `initialize` → response → `notifications/initialized`,
  and nothing else before it except `ping`.
- **Two kinds of errors.** Protocol errors are JSON-RPC errors. Tool failures are *results* with
  `isError: true`, so the model can read them and recover. Getting this wrong makes agents brittle.
- **Tool descriptions and schemas are the real prompt.** Claude chose curated tools over raw SQL
  because the descriptions said "prefer these", and wrote correct SQL because `erp_describe_table`
  explained `YYYYMMDD` integers.
- **Real clients probe.** Claude Code sends `server/discover` first, a 2026-era method. A server that
  crashed or hung on unknown methods would break. Answering `-32601` is all it takes.
