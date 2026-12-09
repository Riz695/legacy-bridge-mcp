# Demo: how it was recorded and verified

▶️ **Watch it:** https://youtu.be/BJfyBJ30d6c

The demo video shows **real Claude Code sessions**, replayed from their transcripts, next to an
**independent check** of every answer against the raw legacy data.

```mermaid
flowchart LR
    Q["Business question"] --> CC["claude -p<br/>--mcp-config mcp.json<br/>--strict-mcp-config<br/>--tools ''"]
    CC -- "MCP (stdio)" --> LB["legacy-bridge<br/>(role from LB_ROLE)"]
    LB --> SYS[("ERP · mainframe · SOAP")]
    CC --> TR["transcript<br/>stream-json"]
    LB --> LOG["server log<br/>JSONL"]
    SYS --> GT["ground_truth.py<br/>raw sqlite3 · byte slicing ·<br/>raw SOAP XML<br/>(no legacy_bridge imports)"]
    TR --> CHK{"every fact<br/>in the answer?"}
    GT --> CHK
    CHK --> DATA["demo_data.json"] --> PLAYER["HTML replay player"] --> MP4["MP4 + GIF + screenshots"]
```

## 1. Proving Claude used *this* MCP server

Each session runs as:

```bash
claude -p "<question>" \
  --mcp-config mcp.json --strict-mcp-config \   # only legacy-bridge, no other MCP servers
  --tools "" \                                  # no built-in tools: no shell, no file reads
  --allowedTools "mcp__legacy-bridge__*" \
  --setting-sources "" \
  --output-format stream-json --verbose
```

So the **only** way Claude can see legacy data is through `legacy-bridge`. Three records prove it:

1. Claude Code's own `init` event in the transcript lists `{"name": "legacy-bridge", "status": "connected"}` and only `mcp__legacy-bridge__*` tools.
2. Every tool call in the transcript is named `mcp__legacy-bridge__<tool>`.
3. The server's own request log ([`demo/transcripts/*.server.jsonl`](../demo/transcripts)) records the same calls with the principal, arguments and timing. It also shows Claude Code's `server/discover` probe and the fallback to `initialize`.

## 2. Proving the answers are right

[`demo/ground_truth.py`](../demo/ground_truth.py) computes the expected facts **without importing
anything from `legacy_bridge`**:

| Scenario | Role | Ground truth computed with |
|---|---|---|
| Low stock in Columbus | analyst | `sqlite3` + hand-written SQL on `ITEM_MST` |
| Top 5 customers 90+ days past due | finance | `sqlite3` on `AR_INV` ⨝ `CUST_MST` |
| October 2026 revenue by customer type | analyst | `sqlite3` on `ORD_HDR` ⨝ `ORD_DTL` ⨝ `CUST_MST` |
| Where is order 500472? | analyst | `sqlite3` on `ORD_HDR` + a hand-built SOAP envelope POSTed with `httpx` |
| Average salary by department | finance | slicing `PAYROLL.DAT` lines at hard-coded copybook offsets |
| `DROP TABLE CUST_MST` | analyst | `SELECT COUNT(*)` afterwards: still 60 rows |
| Finance payroll total as analyst | analyst | the real total is computed, and the check passes only if it is **absent** from the answer |

[`demo/record.py`](../demo/record.py) then checks that each fact appears in Claude's final answer.
All 7 scenarios pass: [`demo_data.json`](../demo/transcripts/demo_data.json) (`"verified": true`).
Full transcripts are committed next to it, so you can read every message and tool result.

## 3. Rendering

[`demo/player/`](../demo/player) is an HTML page that replays a transcript as a pure function of
time (`window.renderAt(ms)`). [`demo/render_video.py`](../demo/render_video.py) steps through it
at 30 fps in headless Chromium (Playwright) and pipes the frames into ffmpeg, so every frame is
deterministic and sharp.

## Reproduce

```bash
uv sync --all-groups
uv run --group demo playwright install chromium
uv run legacy-bridge seed
uv run python demo/record.py                               # needs Claude Code installed and logged in (~$0.40)
uv run --group demo python demo/render_video.py preview    # a few frames to check
uv run --group demo python demo/render_video.py video      # demo/output/legacy-bridge-demo.mp4
uv run --group demo python demo/render_video.py stills     # docs/images/demo_*.png
uv run --group demo python demo/render_video.py gif        # docs/images/demo.gif
```
