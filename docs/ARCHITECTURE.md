# Architecture

`legacy-bridge` has four layers. Each one only talks to the layer below it, and each one is tested on its own.

```mermaid
flowchart TB
    subgraph L1["1 · Transports"]
        STDIO["stdio<br/>newline-delimited JSON"]
        HTTP["Streamable HTTP<br/>POST /mcp · sessions · API keys"]
    end
    subgraph L2["2 · Protocol core (hand-written)"]
        RPC["jsonrpc.py<br/>parse / validate / encode"]
        SES["session.py<br/>lifecycle · version negotiation · dispatch"]
        REG["registry.py<br/>tools · resources · prompts · JSON Schema"]
    end
    subgraph L3["3 · Security + tools"]
        AUTH["auth.py<br/>hashed API keys → Principal"]
        RBAC["rbac.py<br/>role → tools, tables, fields"]
        GUARD["sql_guard.py<br/>AST check · LIMIT · allowlist"]
        TOOLS["tools/erp.py · hr.py · shipping.py"]
    end
    subgraph L4["4 · Connectors"]
        SQL["sql.py<br/>read-only session · timeout"]
        SEM["semantic.py<br/>cryptic names → meaning"]
        MF["mainframe.py<br/>COBOL copybook parser"]
        SOAP["soap.py<br/>envelope · fault handling"]
    end
    STDIO --> RPC
    HTTP --> AUTH --> RPC
    RPC --> SES --> REG --> TOOLS
    SES -. "authorizer hook" .-> RBAC
    TOOLS --> GUARD --> SQL
    TOOLS --> SEM
    TOOLS --> MF
    TOOLS --> SOAP
```

| Path | Responsibility |
|---|---|
| `protocol/jsonrpc.py` | JSON-RPC 2.0 framing with MCP's tighter rules: no `null` ids, `params` must be an object, no batches. |
| `protocol/session.py` | `McpServer` (shared: identity, registry, authorizer) and `ServerSession` (per connection: state machine, negotiated version, principal). Dispatches every MCP method. |
| `protocol/registry.py` | `Tool`, `Resource` and `Prompt` definitions. Validates tool arguments against their JSON Schema before the handler runs. |
| `transports/stdio.py` | One JSON message per line. The handshake runs in order, then each request runs as its own task, so a slow query never blocks `ping`. |
| `transports/http.py` | Streamable HTTP: `POST` for messages, `DELETE` to end a session, `405` for `GET` (this server never pushes). Auth, Origin check, session binding. |
| `security/sql_guard.py` | Parses model-written SQL into an AST and allows only one bounded, read-only `SELECT` on allowed tables. |
| `security/rbac.py` | Roles decide visible tools, readable tables and whether pay fields are returned. |
| `connectors/sql.py` | SQLAlchemy over SQLite (`mode=ro`) or Postgres (`SET TRANSACTION READ ONLY`, `statement_timeout`). |
| `connectors/mainframe.py` | Parses `PIC X(n)`, `9(n)`, `9(n)V99` and `S9(n)V99` with over-punched signs. Rejects `COMP-3` explicitly. |
| `connectors/soap.py` | Builds SOAP 1.1 envelopes (XML-escaped), maps Faults to tool errors, turns XML into dicts. |
| `server.py` | Wires everything together and registers the request-log listener. |

## Request lifecycle: one tool call

```mermaid
sequenceDiagram
    autonumber
    participant C as Claude Code
    participant T as Transport (stdio)
    participant S as ServerSession
    participant R as RBAC
    participant Tool as erp_query handler
    participant G as SQL guard
    participant DB as ORION ERP

    C->>T: {"method":"tools/call","params":{"name":"erp_query","arguments":{"sql":"SELECT ..."}}}
    T->>S: handle_raw(line)
    S->>S: parse JSON-RPC, check state == READY
    S->>R: can_use_tool(principal, "erp_query")?
    R-->>S: yes (role analyst)
    S->>S: validate arguments against inputSchema
    S->>Tool: handler(args, ctx) in a worker thread
    Tool->>G: guard_select(sql, allowed_tables(role), max_rows)
    G-->>Tool: "SELECT ... LIMIT 201"
    Tool->>DB: execute (read-only session, 5 s timeout)
    DB-->>Tool: rows
    Tool-->>S: {"columns": [...], "rows": [...], "truncated": false}
    S-->>T: {"result":{"content":[{"type":"text",...}],"structuredContent":{...},"isError":false}}
    T-->>C: one JSON line on stdout
    S-)S: emit request-log event (principal, tool, args, outcome, ms)
```

Errors follow the MCP split:

- **Protocol errors** (bad JSON, unknown method, unknown tool) are JSON-RPC `error` objects.
- **Tool errors** (guard rejection, access denied, bad arguments, legacy system down) are normal results with `isError: true`, so the model can read the message and try again.
- **Unexpected exceptions** are logged on the server. The client only sees a generic message, so internals never leak.

## Session lifecycle

```mermaid
stateDiagram-v2
    [*] --> NEW
    NEW --> NEW: ping
    NEW --> NEW: server/discover → -32601 (client falls back)
    NEW --> INITIALIZING: initialize (version negotiated)
    NEW --> NEW: any other request → "not initialized" error
    INITIALIZING --> READY: notifications/initialized
    INITIALIZING --> INITIALIZING: requests already allowed
    READY --> READY: tools/*, resources/*, prompts/*, ping
    READY --> [*]: stdin closed / HTTP DELETE / session TTL
```

Version negotiation: if the client asks for a version the server supports (2024-11-05, 2025-03-26,
2025-06-18, 2025-11-25), the server echoes it. Otherwise it offers its latest and the client
decides. Clients that first probe the 2026 stateless protocol with `server/discover` get "method
not found" and fall back to `initialize`. Claude Code does exactly this, as the
[demo server log](../demo/transcripts/overdue_ar.server.jsonl) shows.

## SQL guardrail

```mermaid
flowchart TD
    Q["SQL written by the model"] --> P{"parses with sqlglot?"}
    P -- no --> X1["reject: could not parse"]
    P -- yes --> N{"exactly one statement?"}
    N -- no --> X2["reject: stacked statements"]
    N -- yes --> W{"any write / DDL / admin node<br/>anywhere in the tree?<br/>INSERT · UPDATE · DELETE · DROP · CREATE<br/>ALTER · PRAGMA · ATTACH · SELECT INTO ..."}
    W -- yes --> X3["reject: read-only"]
    W -- no --> S{"root is SELECT / UNION of SELECTs?"}
    S -- no --> X3
    S -- yes --> F{"dangerous function?<br/>pg_sleep · pg_read_file · load_extension ..."}
    F -- yes --> X4["reject: function not allowed"]
    F -- no --> T{"every table on the role's allowlist?<br/>(CTE names excepted, no schema-qualified names)"}
    T -- no --> X5["reject: table not available to your role"]
    T -- yes --> L["add or cap LIMIT"]
    L --> DB[("run on a read-only connection<br/>with a statement timeout")]
```

The guard is not the only wall. The connection itself cannot write, so even a guard bypass fails
at the database (`tests/unit/test_sql_connector.py::test_database_itself_refuses_writes_even_if_guard_were_bypassed`).

## Role-based access control

| Capability | analyst | finance | admin |
|---|:---:|:---:|:---:|
| `erp_list_tables`, `erp_describe_table`, `erp_query` | ✅ | ✅ | ✅ |
| `erp_customer_summary` | ✅ (no AR section) | ✅ (with AR) | ✅ |
| `erp_low_stock` | ✅ | ✅ | ✅ |
| `erp_open_invoices` | ❌ hidden | ✅ | ✅ |
| `hr_employee_lookup` | ✅ (no pay fields) | ✅ (with pay) | ✅ |
| `hr_payroll_summary` | ❌ hidden | ✅ | ✅ |
| `shipping_track`, `shipping_rates` | ✅ | ✅ | ✅ |
| Tables for `erp_query` | `CUST_MST`, `ITEM_MST`, `ORD_HDR`, `ORD_DTL` | + `AR_INV` | all |

Roles live in code ([`rbac.py`](../src/legacy_bridge/security/rbac.py)) and can be replaced from YAML
(`roles:` in [`config/demo.yaml`](../config/demo.yaml)). Over HTTP the role comes from the API key. Over stdio it
comes from `LB_ROLE`, because whoever launches the process already has local access.

## The legacy data

All data is generated by [`legacy_data.py`](../src/legacy_bridge/legacy_data.py) from a fixed seed, so docs,
tests and the video always see the same numbers.

```mermaid
erDiagram
    CUST_MST ||--o{ ORD_HDR : places
    ORD_HDR ||--|{ ORD_DTL : contains
    ITEM_MST ||--o{ ORD_DTL : "sold as"
    ORD_HDR ||--o| AR_INV : "billed by"
    CUST_MST ||--o{ AR_INV : owes
    ORD_HDR ||..o| SHIPMENT : "SHIP_TRK (in SOAP system)"
    CUST_MST {
        int CUST_NO PK
        varchar CUST_NM
        char CUST_TYP "R W G"
        numeric CR_LMT
        char STAT_CD "A I H"
        int CRT_DT "YYYYMMDD"
    }
    ORD_HDR {
        int ORD_NO PK
        int CUST_NO FK
        int ORD_DT "YYYYMMDD"
        char ORD_STAT "O S I X"
        varchar SHIP_TRK
    }
    AR_INV {
        int INV_NO PK
        int DUE_DT "YYYYMMDD"
        numeric INV_AMT
        numeric PD_AMT
        char INV_STAT "O P"
    }
```

The payroll record layout ([`PAYROLL.CPY`](../legacy_systems/mainframe/PAYROLL.CPY)):

```
EMP-ID 9(6) | LAST X(15) | FIRST X(12) | DEPT X(4) | TITLE X(20) | HIRE-DT 9(8) |
ANNUAL-SAL 9(7)V99 | YTD-GROSS 9(7)V99 | YTD-ADJ S9(5)V99 (over-punched) | STAT X | FILLER X(9)
= 100 bytes
```

## Adding a new legacy system

1. **Connector** in `connectors/`: talk to the system, return plain Python data, raise `ToolError` with a readable message on expected failures.
2. **Tools** in `tools/`: a `register_*_tools(registry, connector, policy)` function. Give every tool a precise description and a strict JSON Schema (`additionalProperties: false`), because that is what the model reads.
3. **Policy**: add the tool names to the roles that may use them.
4. **Tests first**: drive the tools through `ServerSession.handle(...)` exactly like a client would, and compute expected values independently from the raw source.
5. Wire it in `server.py`.
