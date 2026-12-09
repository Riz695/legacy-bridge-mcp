# demo/

Recorded Claude Code sessions against `legacy-bridge`, with an independent check of every answer.
Full write-up: [docs/DEMO.md](../docs/DEMO.md).

| File | What it is |
|---|---|
| `record.py` | Runs `claude -p` once per scenario with only the legacy-bridge MCP server enabled, then checks each answer against `ground_truth.py` |
| `ground_truth.py` | Computes expected facts straight from the legacy sources (raw `sqlite3`, byte offsets into `PAYROLL.DAT`, raw SOAP XML). Imports nothing from `legacy_bridge` |
| `transcripts/<id>.jsonl` | Claude Code's raw `stream-json` output for each scenario |
| `transcripts/<id>.server.jsonl` | The server's own request log for the same session |
| `transcripts/demo_data.json` | Condensed steps, final answers, ground-truth evidence and the fact-by-fact verdicts |
| `player/` | HTML replay player (`window.renderAt(ms)` draws any moment of the video) |
| `render_video.py` | Drives the player in headless Chromium: `preview`, `stills`, `gif`, `video` |

Scenarios: `low_stock`, `overdue_ar`, `october_revenue`, `shipment`, `payroll`, `guardrail`, `rbac`.
All are `"verified": true`.
