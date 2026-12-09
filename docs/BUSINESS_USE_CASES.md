# Business use cases

## The problem companies have

Most mid-size and large companies run on systems that are 15 to 40 years old: an ERP on an AS/400
or an early SQL database, payroll on a mainframe, partner integrations over SOAP. They are reliable
and paid for, and replacing them is a multi-year, multi-million-dollar project. Meanwhile:

- **Answers are slow.** Questions like "who owes us money?" or "where is this order?" need a report
  request to IT or someone who knows the green screens. Turnaround is hours to days.
- **Knowledge is concentrated.** The meaning of `STAT_CD = 'H'` or the offsets in a COBOL copybook
  lives in the heads of a few people close to retirement.
- **AI pilots stall.** Teams want LLM assistants on company data, but giving a model raw database
  credentials is unacceptable to security, and writing a custom integration per question doesn't scale.

## What an MCP server changes

The [Model Context Protocol](https://modelcontextprotocol.io) is an open standard for connecting AI
applications to tools and data. Build **one** MCP server in front of the legacy systems, and every
MCP-capable client (Claude Desktop, Claude Code, IDE agents, internal chat apps) can use them,
within limits IT controls.

```mermaid
flowchart LR
    subgraph Before
        U1["Business user"] -- "ticket" --> IT1["IT / report writer"] -- "SQL, COBOL, SOAP" --> L1[("Legacy systems")]
        L1 -- "report, days later" --> U1
    end
    subgraph After
        U2["Business user"] -- "plain-English question" --> AI["AI assistant"]
        AI -- "MCP: typed, read-only,<br/>role-checked tools" --> B["legacy-bridge"] --> L2[("Legacy systems")]
        B -- "answer in seconds,<br/>with source + audit log" --> AI
    end
```

## Use cases by department

Each use case below is runnable in this repo. The "Demo" column points to a recorded, verified Claude Code session.

### 1. Finance: collections and AR aging

| | |
|---|---|
| **Question** | "Which customers owe the most on invoices 90+ days past due?" |
| **Today** | AR specialist runs an aging report in the ERP, exports to Excel, pivots by customer. 30 to 60 minutes. |
| **With legacy-bridge** | `erp_open_invoices` returns aging buckets and per-invoice balances. The model ranks customers and can draft polite collection emails (`overdue_invoice_followup` prompt). |
| **Controls** | Only the `finance` role sees `AR_INV`. Analysts get "not allowed". |
| **Demo** | [overdue_ar](../demo/transcripts/overdue_ar.jsonl): $68,584.31 across 15 customers, verified to the cent. |

### 2. Operations: inventory and reordering

| | |
|---|---|
| **Question** | "What's below its reorder point in Columbus, and how short are we?" |
| **Today** | Warehouse lead checks a green-screen inquiry per item or waits for the nightly report. |
| **With legacy-bridge** | `erp_low_stock` lists items under their reorder point, biggest shortfall first, per warehouse. |
| **Value** | Fewer stock-outs. Buyers act the same day. |
| **Demo** | [low_stock](../demo/transcripts/low_stock.jsonl) |

### 3. Analytics: ad-hoc questions nobody built a report for

| | |
|---|---|
| **Question** | "What was revenue in October, and which customer type brought in the most?" |
| **Today** | A request to the BI team, which needs someone who knows the schema. |
| **With legacy-bridge** | The model reads the **semantic layer** (`erp_describe_table` explains that `ORD_DT` is an integer `YYYYMMDD` and `ORD_STAT = 'X'` means cancelled), then writes SQL. The **guardrail** makes it read-only and row-limited. |
| **Value** | Self-service analytics on a schema no new hire can read. |
| **Demo** | [october_revenue](../demo/transcripts/october_revenue.jsonl): 6 tool calls, $59,351.46, verified. |

### 4. Customer service: "where is my order?"

| | |
|---|---|
| **Question** | "Has order 500472 been delivered? What does the carrier say?" |
| **Today** | The agent looks up the order in the ERP, copies the tracking number, opens the carrier portal or calls them. |
| **With legacy-bridge** | `shipping_track` joins the two systems in one call: tracking number from ERP SQL, live status from the SOAP service. |
| **Value** | Shorter calls, and proactive outreach on delivery exceptions. |
| **Demo** | [shipment](../demo/transcripts/shipment.jsonl): finds the failed delivery ("consignee closed") and notices the order was already invoiced. |

### 5. HR: questions answered from mainframe payroll

| | |
|---|---|
| **Question** | "Average salary by department for active employees?" |
| **Today** | A batch job or a mainframe programmer. |
| **With legacy-bridge** | The copybook parser turns fixed-width records into clean numbers. `hr_payroll_summary` aggregates them. |
| **Controls** | Pay fields are stripped for non-finance roles. The [rbac demo](../demo/transcripts/rbac.jsonl) shows an analyst asking for the Finance payroll total and getting headcount only. |
| **Demo** | [payroll](../demo/transcripts/payroll.jsonl) |

### 6. IT and security: safe by construction

| | |
|---|---|
| **Concern** | "What if the model, or a prompt injection in some document, tries to delete data?" |
| **Answer** | Three independent walls: (1) tools are typed and read-only by design, (2) LLM-written SQL passes an AST guard, (3) the DB connection cannot write. Every call is logged with the principal, tool, arguments, outcome and duration. |
| **Demo** | [guardrail](../demo/transcripts/guardrail.jsonl): `DROP TABLE CUST_MST` is blocked and the table still has 60 rows. |

## Industries where this pattern fits

| Industry | Typical legacy system | Example question |
|---|---|---|
| Manufacturing / distribution | AS/400 ERP (JD Edwards World, BPCS, custom RPG) | "Which open orders are blocked by low stock?" |
| Insurance | Mainframe policy admin (COBOL/CICS) | "Show the claim history for policy X" |
| Banking / credit unions | Core banking on mainframe, SOAP partner APIs | "Summarize this member's relationship" (read-only) |
| Healthcare | HL7/SOAP interfaces, older EHR databases | "Which referrals are pending more than 14 days?" |
| Government / utilities | COBOL batch, flat-file extracts | "How many permits were issued per district last quarter?" |
| Logistics | EDI and SOAP carrier services | "Which shipments have exceptions today?" |

## Why build it in-house (and not buy)

- **The systems are custom.** No vendor connector knows what `CUST_TYP = 'G'` means at *your* company. The semantic layer is your institutional knowledge, written down.
- **Security review is easier.** A small, auditable server with few dependencies, read-only by construction, often gets approved where a third-party SaaS connector would not. See [Why from scratch?](WHY_FROM_SCRATCH.md)
- **One integration, many clients.** MCP is supported by a growing list of AI clients, so the same server keeps working as tools change.

## Rough value estimate (illustrative)

For a company with 20 people who each spend 3 hours a week waiting on or building legacy reports:

| | |
|---|---|
| Hours per year | 20 × 3 × 48 = **2,880 hours** |
| At a loaded cost of $60/hour | **≈ $173,000 per year** |
| If self-service removes even half | **≈ $86,000 per year**, before counting faster collections and fewer stock-outs |

Building and hardening a server like this is a few engineer-weeks. The numbers above are a model
for discussion, not a measured result.

## Rollout path

```mermaid
flowchart LR
    A["1 · Read-only pilot<br/>one system, curated tools,<br/>finance or ops team"] --> B["2 · Semantic layer<br/>document the schema with<br/>the people who know it"]
    B --> C["3 · Free-form SQL<br/>erp_query behind the guard,<br/>analyst role"]
    C --> D["4 · More systems<br/>mainframe, SOAP, files"]
    D --> E["5 · Production<br/>HTTP + SSO/OAuth, central logs,<br/>rate limits, monitoring"]
```
