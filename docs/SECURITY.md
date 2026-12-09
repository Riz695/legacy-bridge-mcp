# Security model

An MCP server hands an AI model the keys to real systems. The model may be confused, may be
manipulated by a prompt injection hidden in a document or email, or may simply write a bad query.
`legacy-bridge` assumes **the model is untrusted input** and puts independent controls in its way.

## Threats and controls

| Threat | Control | Where | Tested in |
|---|---|---|---|
| Model (or injected prompt) tries to modify data | Tools are read-only by design. `erp_query` passes an AST guard. The DB session itself is read-only. | `sql_guard.py`, `connectors/sql.py` | `test_sql_guard.py`, `test_sql_connector.py` |
| Stacked queries, comment smuggling, writable CTEs, `SELECT INTO` | Parse to an AST. Exactly one statement. Reject any write/DDL/admin node anywhere in the tree. | `sql_guard.py` | `test_sql_guard.py` |
| Reading tables the user shouldn't see (incl. system catalogs) | Per-role table allowlist. Schema-qualified names are rejected. | `sql_guard.py`, `rbac.py` | `test_table_outside_allowlist_*`, `test_system_catalogs_are_blocked` |
| Dangerous functions (`pg_read_file`, `pg_sleep`, `load_extension`, ...) | Function denylist on the AST | `sql_guard.py` | `test_dangerous_functions_are_blocked` |
| Runaway queries hurting the legacy box | Forced `LIMIT`, plus a statement timeout (SQLite progress handler, Postgres `statement_timeout`) | `sql_guard.py`, `sql.py` | `test_runaway_query_times_out` |
| Over-sharing sensitive fields | RBAC strips compensation fields and hides tools per role | `rbac.py`, `tools/hr.py` | `test_analyst_sees_directory_but_not_compensation` |
| Unauthenticated HTTP access | Bearer API keys. Only SHA-256 hashes are stored. Constant-time comparison. | `auth.py` | `test_http.py` |
| Session hijacking | A session id only works with the API key that created it (`403` otherwise) | `transports/http.py` | `test_session_cannot_be_hijacked_with_another_key` |
| DNS rebinding from a browser | `Origin` allowlist (`403`). Binds to `127.0.0.1` by default. | `transports/http.py` | `test_foreign_origin_is_rejected` |
| Resource exhaustion over HTTP | Body size cap (`413`), session TTL and session cap | `transports/http.py` | `test_oversized_body_is_413` |
| Leaking internals in errors | Unexpected exceptions are logged server-side. The client gets a generic message. | `session.py` | `test_unexpected_exception_does_not_leak_internals` |
| Legacy credentials reaching the model | SOAP credentials live in server config and the SOAP header. Never in tool inputs or outputs. | `connectors/soap.py` | `test_request_envelope_escapes_xml` |
| XML injection into SOAP calls | All values are XML-escaped | `connectors/soap.py` | `test_request_envelope_escapes_xml` |

## Defense in depth for SQL

```mermaid
flowchart LR
    M["Model-written SQL"] --> W1["Wall 1<br/>RBAC: is erp_query<br/>allowed for this role?"]
    W1 --> W2["Wall 2<br/>AST guard: one SELECT,<br/>allowed tables, safe functions,<br/>LIMIT"]
    W2 --> W3["Wall 3<br/>Read-only DB session<br/>+ statement timeout"]
    W3 --> DB[("ORION ERP")]
```

If any wall fails, the next one still holds. The test
`test_database_itself_refuses_writes_even_if_guard_were_bypassed` sends an `UPDATE` straight to the
connector, skipping walls 1 and 2, and the database refuses it.

## Request log

Every request emits one structured event (JSON line on stderr, optionally also to `LB_LOG_FILE`):

```json
{"ts": 1796783345.41, "session": "stdio", "principal": "fred.finance", "role": "finance",
 "method": "tools/call", "id": 4, "tool": "erp_low_stock", "arguments": {"warehouse": "COL"},
 "outcome": "ok", "duration_ms": 4.54}
```

`outcome` is one of `ok`, `tool_error` (with the message), `rpc_error` or `internal_error`. Ship
these lines to your SIEM to see who asked what, and what was refused.

## What this project does not do (yet)

Treat these as the to-do list before production:

- **OAuth 2.1 / SSO.** API keys are fine for service-to-service. User-facing deployments should put an identity-aware gateway in front, or add the MCP authorization flow.
- **Rate limiting** per principal.
- **PII masking** beyond role-based field stripping (e.g. masking emails in free-form SQL results).
- **Secrets management.** The demo stores the SOAP password in an environment variable. Use a vault.
- **TLS** termination (use a reverse proxy).
- `xml.etree` is used for SOAP parsing. It does not expand external entities by default, but `defusedxml` is the stricter choice for untrusted XML.

## Reporting

This is a portfolio project. If you find a problem, please open a GitHub issue.
