# MCP on the wire, as implemented here

This page walks through the bytes a client and `legacy-bridge` exchange. Everything here is handled
by [`src/legacy_bridge/protocol/`](../src/legacy_bridge/protocol).

## Framing

- **stdio:** one JSON object per line, UTF-8, no embedded newlines. stdout carries protocol messages only. All logs go to stderr.
- **Streamable HTTP:** one JSON object per `POST /mcp` body. Requests get `application/json` back. Notifications get `202 Accepted` with no body.

## JSON-RPC 2.0 rules (with MCP's tightenings)

| Rule | Error if broken |
|---|---|
| Body must be valid JSON | `-32700 Parse error` (id `null`) |
| `"jsonrpc": "2.0"` | `-32600 Invalid Request` |
| `id` is a string or integer, never `null`, never a float or bool | `-32600` |
| `params`, if present, is an object | `-32600` |
| Batches (JSON arrays) are not allowed since 2025-06-18 | `-32600` |
| Unknown method | `-32601 Method not found` |
| Bad parameters (e.g. unknown tool name) | `-32602 Invalid params` |
| Unknown resource URI | `-32002 Resource not found` |

## A complete session

```text
→ {"jsonrpc":"2.0","id":"server-discover-probe-1","method":"server/discover","params":{...}}
← {"jsonrpc":"2.0","id":"server-discover-probe-1","error":{"code":-32601,"message":"Method not found: server/discover"}}
   (client falls back to the classic handshake)

→ {"jsonrpc":"2.0","id":0,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"claude-code","version":"..."}}}
← {"jsonrpc":"2.0","id":0,"result":{"protocolVersion":"2025-11-25",
     "capabilities":{"tools":{"listChanged":false},"resources":{"subscribe":false,"listChanged":false},"prompts":{"listChanged":false}},
     "serverInfo":{"name":"legacy-bridge","version":"0.1.0"},
     "instructions":"legacy-bridge connects you to ACME Industrial Supply's legacy back-office systems: ..."}}

→ {"jsonrpc":"2.0","method":"notifications/initialized"}
   (no response: it's a notification)

→ {"jsonrpc":"2.0","id":1,"method":"tools/list"}
← {"jsonrpc":"2.0","id":1,"result":{"tools":[{"name":"erp_low_stock","title":"Low stock report",
     "description":"Items whose quantity on hand is below their reorder point, biggest shortfall first.",
     "inputSchema":{"type":"object","properties":{"warehouse":{"type":"string",...}},"additionalProperties":false},
     "annotations":{"readOnlyHint":true,"destructiveHint":false,"idempotentHint":true,"openWorldHint":false}}, ...]}}

→ {"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"erp_low_stock","arguments":{"warehouse":"COL"}}}
← {"jsonrpc":"2.0","id":4,"result":{"content":[{"type":"text","text":"{\n  \"item_count\": 3, ..."}],
     "structuredContent":{"item_count":3,"items":[...]},"isError":false}}

→ {"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"erp_query","arguments":{"sql":"DROP TABLE CUST_MST"}}}
← {"jsonrpc":"2.0","id":5,"result":{"content":[{"type":"text",
     "text":"Blocked: 'DROP' is not allowed. This connection is read-only: only SELECT queries are permitted."}],"isError":true}}
```

## Version negotiation

The server speaks `2024-11-05`, `2025-03-26`, `2025-06-18` and `2025-11-25`. If the client's
requested version is in that list the server echoes it. Otherwise the server answers with its
latest, and the client decides whether to continue. Over HTTP, the `MCP-Protocol-Version` header on
later requests must be one of these versions, or the server answers `400`.

## Methods implemented

| Method | Notes |
|---|---|
| `initialize` | Once per session. A second call is `-32600`. |
| `ping` | Allowed before initialization. |
| `tools/list` | Filtered by the caller's role. |
| `tools/call` | Role check, then JSON Schema validation, then handler (sync handlers run in a worker thread). |
| `resources/list`, `resources/read`, `resources/templates/list` | Read-only context (schema docs, copybook). |
| `prompts/list`, `prompts/get` | Required arguments are enforced. |
| `notifications/initialized`, `notifications/cancelled` | Accepted. |
| `server/discover` (2026 era) | `-32601` so the client falls back to `initialize`. |

## Streamable HTTP specifics

| Request | Response |
|---|---|
| `POST /mcp` with `initialize` | `200` + `Mcp-Session-Id` header |
| `POST /mcp` later, with the `Mcp-Session-Id` header | `200` JSON, or `202` for notifications |
| Missing `Mcp-Session-Id` | `400` |
| Unknown or expired session | `404` (client should re-initialize) |
| Session id used with a different API key | `403` |
| Missing or invalid `Authorization: Bearer` | `401` + `WWW-Authenticate` |
| `Origin` not on the allowlist | `403` |
| Body over 1 MB | `413` |
| `GET /mcp` | `405`: this server never pushes messages |
| `DELETE /mcp` | `204`: session ended |

Try it with curl against `docker compose up`:

```bash
H=(-H "Authorization: Bearer demo-finance-key" -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream")
curl -si "${H[@]}" localhost:8000/mcp \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl"}}}'
# copy the mcp-session-id header value into SID, then:
curl -s "${H[@]}" -H "Mcp-Session-Id: $SID" localhost:8000/mcp \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"erp_customer_summary","arguments":{"customer":"100100"}}}'
```
