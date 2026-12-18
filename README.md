# legacy-bridge-mcp

**An MCP server, built from scratch, that lets AI agents like Claude safely use a company's legacy systems.**

[![CI](https://github.com/Riz695/legacy-bridge-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Riz695/legacy-bridge-mcp/actions/workflows/ci.yml)
![coverage](https://img.shields.io/badge/coverage-91%25-brightgreen)
![python](https://img.shields.io/badge/python-3.12-blue)
![MCP](https://img.shields.io/badge/MCP-2024--11--05%20→%202025--11--25-6a4ce2)
![license](https://img.shields.io/badge/license-MIT-lightgrey)
[![M8ven Score](https://m8ven.ai/badge/mcp/riz695-legacy-bridge-mcp-44vptt?v=f1c0e807753a6ce84ce30110c7e8b760)](https://m8ven.ai/mcp/riz695-legacy-bridge-mcp-44vptt?s=readme)

Companies want AI agents working on their data, but that data lives in 30-year-old systems: a 1994
ERP with cryptic tables, COBOL mainframe files, SOAP web services. `legacy-bridge` is a
[Model Context Protocol](https://modelcontextprotocol.io) server that sits between the agent and
those systems. It is **read-only, role-based and auditable**, and **every line of the MCP protocol
layer is hand-written**: no MCP SDK inside the server.

▶️ **[Watch the demo video on YouTube (4 min)](https://youtu.be/BJfyBJ30d6c)** · 📸 [Screenshots](#screenshots) · 📊 [Benchmarks vs the official SDK](docs/WHY_FROM_SCRATCH.md)

[![demo](docs/images/demo.gif)](https://youtu.be/BJfyBJ30d6c)

*A real Claude Code session (left) answering through legacy-bridge, then the same question
answered straight from the raw ERP table without MCP (right). Every number matches.*

---

## What it does

| Legacy system (simulated) | What makes it "legacy" | MCP tools exposed |
|---|---|---|
| **ORION ERP** (SQLite locally, Postgres in Docker) | AS/400-era tables like `CUST_MST`, columns like `CUST_NM`, dates stored as `20261130`, one-letter status codes | `erp_customer_summary`, `erp_open_invoices`, `erp_low_stock`, `erp_list_tables`, `erp_describe_table`, `erp_query` |
| **Payroll mainframe** | Fixed-width COBOL records described by a copybook, signs "over-punched" into the last digit | `hr_employee_lookup`, `hr_payroll_summary` |
| **ShipTrack 2003** | SOAP 1.1 / XML web service with credentials in a SOAP header | `shipping_track` (joins ERP + SOAP), `shipping_rates` |

Plus MCP **resources** (`legacy://erp/schema`, `legacy://mainframe/copybook/PAYROLL`) and **prompts**
(`monthly_revenue_report`, `overdue_invoice_followup`).

## Highlights

- **Hand-written MCP protocol layer** ([`src/legacy_bridge/protocol/`](src/legacy_bridge/protocol)): JSON-RPC 2.0 framing, the initialize handshake with version negotiation (2024-11-05 to 2025-11-25), capabilities, tools, resources and prompts, about 730 lines.
- **Two transports:** stdio (for Claude Code and Claude Desktop) and Streamable HTTP with bearer API keys, session binding, an Origin allowlist and body limits.
- **Defense in depth for LLM-written SQL:** an AST-based guard (sqlglot) allows only a single bounded `SELECT` on tables the caller's role may read, *and* the database connection itself is read-only with a statement timeout.
- **Role-based access control:** `analyst`, `finance` and `admin` see different tools, tables and fields. Analysts never receive salary data.
- **Semantic layer:** translates `CUST_NM` into "customer name" and `STAT_CD = 'H'` into "credit hold", so the model can write correct SQL against a cryptic schema.
- **Test-first:** 192 tests (pytest). Every ERP test runs on both SQLite and Postgres. The **official MCP Python SDK client** is used as an independent conformance check over stdio and HTTP.
- **Honest benchmarks** against the same tools served by the official SDK: 2x faster cold start, about 35% less memory, half the dependencies, and the trade-offs that come with that. See [Why from scratch?](docs/WHY_FROM_SCRATCH.md)
- **Verified demo:** 7 real Claude Code sessions, each answer checked fact by fact against the raw legacy data ([how](docs/DEMO.md)).

## Architecture

```mermaid
flowchart LR
    subgraph Clients["AI clients"]
        CC["Claude Code"]
        CD["Claude Desktop"]
        INS["MCP Inspector / any MCP client"]
    end

    subgraph LB["legacy-bridge (this repo)"]
        direction TB
        T["Transports<br/>stdio · Streamable HTTP"]
        A["Auth + RBAC<br/>hashed API keys · roles"]
        P["MCP core (hand-written)<br/>JSON-RPC · lifecycle · dispatch"]
        G["SQL guard<br/>AST check · LIMIT · allowlist"]
        S["Semantic layer<br/>cryptic name → meaning"]
        C["Connectors<br/>SQL · COBOL copybook · SOAP"]
        T --> A --> P --> G --> C
        P --> S
    end

    subgraph Legacy["Legacy systems (simulated)"]
        ERP[("ORION ERP<br/>SQLite / Postgres")]
        MF[["Payroll mainframe<br/>PAYROLL.DAT + .CPY"]]
        SOAP{{"ShipTrack 2003<br/>SOAP 1.1"}}
    end

    CC -- "stdio" --> T
    CD -- "stdio" --> T
    INS -- "HTTP + API key" --> T
    C -- "read-only SQL" --> ERP
    C -- "fixed-width parse" --> MF
    C -- "XML over HTTP" --> SOAP
```

More diagrams (request sequence, lifecycle state machine, guardrail flowchart, RBAC matrix) are in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quickstart

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Riz695/legacy-bridge-mcp.git
cd legacy-bridge-mcp
uv sync
uv run legacy-bridge seed      # generate the fake legacy data (deterministic)
uv run pytest                  # 170+ tests on SQLite; Postgres tests skip unless configured
```

### Use it from Claude Code

```bash
claude mcp add legacy-bridge -e LB_ROLE=finance -- \
  uv run --directory /path/to/legacy-bridge-mcp legacy-bridge serve
```

Then ask: *"Which customers have invoices more than 90 days overdue?"*

### Use it from Claude Desktop

Add this to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "legacy-bridge": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/legacy-bridge-mcp", "legacy-bridge", "serve"],
      "env": { "LB_ROLE": "analyst" }
    }
  }
}
```

### Run the full "enterprise" stack (Postgres + SOAP service + HTTP server)

```bash
docker compose up --build
curl localhost:8000/healthz
```

The HTTP endpoint is `http://localhost:8000/mcp`. Demo API keys: `demo-analyst-key`,
`demo-finance-key`, `demo-admin-key` (see [`config/demo.yaml`](config/demo.yaml); only hashes are stored).

```bash
# Postgres-backed tests against the compose database
LB_TEST_POSTGRES_URL=postgresql+psycopg://orion:orion@localhost:5433/orion uv run pytest
```

## Screenshots

| | |
|---|---|
| ![proof](docs/images/demo_proof_custom_mcp.png) **Claude Code connects only to legacy-bridge.** No built-in tools, and the server log shows the handshake. | ![ar](docs/images/demo_overdue_ar_verified.png) **Finance: AR aging.** Every amount matches the raw `AR_INV` table to the cent. |
| ![sql](docs/images/demo_october_revenue_verified.png) **Free-form analytics.** Claude reads the semantic layer, writes SQL, and the guard adds a row limit. | ![soap](docs/images/demo_shipment_verified.png) **ERP + SOAP join.** The order is in SQL, the tracking is in a SOAP service. |
| ![mf](docs/images/demo_payroll_verified.png) **COBOL mainframe.** Copybook-parsed payroll, checked against hand-sliced records. | ![guard](docs/images/demo_guardrail_verified.png) **Guardrail.** `DROP TABLE` is refused and the table is untouched. |
| ![rbac](docs/images/demo_rbac_verified.png) **RBAC.** Analysts see headcount but never salaries. | ![why](docs/images/demo_why_from_scratch.png) **From scratch vs SDK.** Measured trade-offs. |

## Documentation

| Doc | What's inside |
|---|---|
| [Business use cases](docs/BUSINESS_USE_CASES.md) | Who uses this and why: finance, operations, HR, customer service, IT; ROI and rollout path |
| [Architecture](docs/ARCHITECTURE.md) | Components, request flow, diagrams, how to add a connector |
| [Protocol](docs/PROTOCOL.md) | How MCP works on the wire, as implemented here |
| [Security](docs/SECURITY.md) | Threat model, guardrails, RBAC, HTTP hardening |
| [Why from scratch?](docs/WHY_FROM_SCRATCH.md) | Pros, cons and benchmarks vs the official SDK |
| [Demo & verification](docs/DEMO.md) | How the video was recorded and how each answer was checked |

## Project layout

```
src/legacy_bridge/
  protocol/      JSON-RPC 2.0, MCP lifecycle + dispatch, tool/resource/prompt registry
  transports/    stdio, Streamable HTTP
  security/      API-key auth, RBAC, SQL guardrail
  connectors/    SQL (SQLite/Postgres), COBOL copybook parser, SOAP client, semantic layer
  tools/         ERP, HR and shipping tools
  simulators/    ShipTrack 2003 SOAP service
legacy_systems/  ERP schema, payroll copybook + data, SOAP data (generated)
tests/           unit + integration (official MCP SDK client)
benchmarks/      SDK baseline server, measurement + chart scripts
demo/            recording script, ground-truth checks, transcripts, video player
docs/            documentation and images
```

## Tech stack

Python 3.12 · JSON-RPC 2.0 / MCP (hand-written) · Starlette + Uvicorn · SQLAlchemy 2 · sqlglot ·
jsonschema · httpx · Postgres 16 · Docker Compose · GitHub Actions · pytest · ruff · Playwright
(demo rendering) · matplotlib (charts)

## License

MIT. The companies, people and data in this repo are fictional and generated.
