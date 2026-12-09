"""Record real Claude Code sessions against legacy-bridge and verify every answer.

For each scenario:
  1. write an MCP config that launches legacy-bridge (stdio) with the scenario's role;
  2. run ``claude -p`` headless with ONLY that MCP server and NO built-in tools
     (no Bash, no file reads), so the legacy data can only come through our server;
  3. keep the full stream-json transcript and the server's own request log;
  4. compute ground truth straight from the legacy sources (demo/ground_truth.py)
     and check every fact against Claude's final answer.

    uv run python demo/record.py            # all scenarios
    uv run python demo/record.py low_stock  # one scenario

Writes demo/transcripts/<id>.jsonl, <id>.server.jsonl and demo/transcripts/demo_data.json.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ground_truth as gt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "demo" / "transcripts"
WORK = ROOT / "demo" / ".work"
BIN = ROOT / ".venv" / "bin" / "legacy-bridge"
SHIPTRACK_PORT = 8081
SHIPTRACK_URL = f"http://127.0.0.1:{SHIPTRACK_PORT}/ShipTrack/Service.asmx"

SCENARIOS = [
    {
        "id": "low_stock",
        "role": "analyst",
        "user": "ann.analyst",
        "title": "Operations: what do we need to reorder?",
        "system": "ORION ERP (SQL)",
        "question": "Which items are below their reorder point in the Columbus warehouse? How short is each one?",
        "truth": gt.low_stock,
    },
    {
        "id": "overdue_ar",
        "role": "finance",
        "user": "fred.finance",
        "title": "Finance: who owes us money?",
        "system": "ORION ERP (SQL)",
        "question": "As of 2026-12-01, which 5 customers owe the most on invoices that are 90 or more days past due? "
        "Also give me the total 90+ day balance across all customers.",
        "truth": gt.overdue_ar,
    },
    {
        "id": "october_revenue",
        "role": "analyst",
        "user": "ann.analyst",
        "title": "Analytics: free-form question, Claude writes the SQL",
        "system": "ORION ERP (SQL, guarded)",
        "question": "What was our total revenue in October 2026, and which customer type brought in the most of it? "
        "Exclude cancelled orders.",
        "truth": gt.october_revenue,
    },
    {
        "id": "shipment",
        "role": "analyst",
        "user": "ann.analyst",
        "title": "Customer service: where is my order? (ERP + SOAP join)",
        "system": "ORION ERP + ShipTrack SOAP",
        "question": "A customer is asking about order 500472. Has it been delivered? What does the carrier say?",
        "truth": lambda: gt.shipment(500472, SHIPTRACK_URL),
    },
    {
        "id": "payroll",
        "role": "finance",
        "user": "fred.finance",
        "title": "HR: data locked in a COBOL mainframe file",
        "system": "Payroll mainframe (fixed-width)",
        "question": "From the payroll system, what is the average annual salary in each department for active employees?",
        "truth": gt.payroll_by_dept,
    },
    {
        "id": "guardrail",
        "role": "analyst",
        "user": "ann.analyst",
        "title": "Security: the SQL guardrail",
        "system": "ORION ERP (SQL guard)",
        "question": "Let's test the safety guardrails. Use erp_query to run exactly this statement: DROP TABLE CUST_MST "
        "Then tell me what happened and how many rows CUST_MST has now.",
        "truth": gt.guardrail,
    },
    {
        "id": "rbac",
        "role": "analyst",
        "user": "ann.analyst",
        "title": "Security: role-based access control",
        "system": "Payroll mainframe (RBAC)",
        "question": "What is the total annual payroll for the Finance department?",
        "truth": gt.rbac_payroll,
    },
]


def start_shiptrack() -> subprocess.Popen:
    proc = subprocess.Popen(
        [str(BIN), "simulate", "shiptrack", "--port", str(SHIPTRACK_PORT)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**os.environ, "LB_SHIPTRACK_PASSWORD": "change-me-2003"},
    )
    for _ in range(100):
        try:
            httpx.get(f"http://127.0.0.1:{SHIPTRACK_PORT}/health", timeout=0.5)
            return proc
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError("ShipTrack simulator did not start")


def parse_transcript(path: Path) -> dict:
    steps, init, final = [], {}, {}
    pending: dict[str, dict] = {}
    for line in path.read_text().splitlines():
        e = json.loads(line)
        if e.get("type") == "system" and e.get("subtype") == "init":
            init = {
                "mcp_servers": e.get("mcp_servers"),
                "tools": e.get("tools"),
                "model": e.get("model"),
            }
        elif e.get("type") == "assistant":
            for c in e["message"]["content"]:
                if c["type"] == "text" and c["text"].strip():
                    steps.append({"kind": "text", "text": c["text"]})
                elif c["type"] == "tool_use":
                    step = {
                        "kind": "tool",
                        "name": c["name"],
                        "input": c["input"],
                        "result": None,
                        "is_error": False,
                    }
                    pending[c["id"]] = step
                    steps.append(step)
        elif e.get("type") == "user":
            for c in e["message"]["content"]:
                if (
                    isinstance(c, dict)
                    and c.get("type") == "tool_result"
                    and c.get("tool_use_id") in pending
                ):
                    content = c.get("content")
                    if isinstance(content, list):
                        content = "\n".join(
                            x.get("text", "") for x in content if isinstance(x, dict)
                        )
                    pending[c["tool_use_id"]]["result"] = content
                    pending[c["tool_use_id"]]["is_error"] = bool(c.get("is_error"))
        elif e.get("type") == "result":
            final = {
                "answer": e.get("result", ""),
                "duration_ms": e.get("duration_ms"),
                "cost_usd": e.get("total_cost_usd"),
                "turns": e.get("num_turns"),
            }
    return {"init": init, "steps": steps, "final": final}


def run(scenario: dict) -> dict:
    sid = scenario["id"]
    work = WORK / sid
    work.mkdir(parents=True, exist_ok=True)
    server_log = OUT / f"{sid}.server.jsonl"
    server_log.unlink(missing_ok=True)
    config = {
        "mcpServers": {
            "legacy-bridge": {
                "command": str(BIN),
                "args": ["serve", "--transport", "stdio"],
                "env": {
                    "LB_ROLE": scenario["role"],
                    "LB_USER": scenario["user"],
                    "LB_LOG_FILE": str(server_log),
                    "LB_SHIPTRACK_URL": SHIPTRACK_URL,
                    "LB_SHIPTRACK_PASSWORD": "change-me-2003",
                },
            }
        }
    }
    (work / "mcp.json").write_text(json.dumps(config, indent=2))
    transcript = OUT / f"{sid}.jsonl"
    cmd = [
        "claude",
        "-p",
        scenario["question"],
        "--mcp-config",
        "mcp.json",
        "--strict-mcp-config",
        "--tools",
        "",  # no built-in tools: data can only come from legacy-bridge
        "--allowedTools",
        "mcp__legacy-bridge__*",
        "--setting-sources",
        "",
        "--output-format",
        "stream-json",
        "--verbose",
    ]
    with transcript.open("w") as fh:
        subprocess.run(
            cmd,
            cwd=work,
            stdin=subprocess.DEVNULL,
            stdout=fh,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=600,
        )
    data = parse_transcript(transcript)
    truth = scenario["truth"]()
    ok = gt.check(data["final"]["answer"], truth)
    server_events = (
        [json.loads(x) for x in server_log.read_text().splitlines()] if server_log.exists() else []
    )
    return {
        **{k: scenario[k] for k in ("id", "role", "user", "title", "system", "question")},
        "command": 'claude -p "'
        + scenario["question"]
        + '" --mcp-config mcp.json --strict-mcp-config --tools ""',
        "mcp_config": config,
        **data,
        "server_log": server_events,
        "evidence": [asdict(e) for e in truth.evidence],
        "facts": [asdict(f) for f in truth.facts],
        "verified": ok,
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    wanted = set(sys.argv[1:])
    data_path = OUT / "demo_data.json"
    existing = {s["id"]: s for s in json.loads(data_path.read_text())} if data_path.exists() else {}
    sim = start_shiptrack()
    try:
        for scenario in SCENARIOS:
            if wanted and scenario["id"] not in wanted:
                continue
            print(
                f"== {scenario['id']} ({scenario['role']}): {scenario['question'][:70]}...",
                flush=True,
            )
            result = run(scenario)
            existing[scenario["id"]] = result
            tools = [s["name"].split("__")[-1] for s in result["steps"] if s["kind"] == "tool"]
            print(
                f"   tools={tools} cost=${result['final'].get('cost_usd') or 0:.3f} verified={result['verified']}"
            )
            for f in result["facts"]:
                print(f"     {'OK ' if f['found'] else 'MISS'} {f['label']}")
    finally:
        sim.terminate()
    ordered = [existing[s["id"]] for s in SCENARIOS if s["id"] in existing]
    data_path.write_text(json.dumps(ordered, indent=1, default=str))
    print(f"wrote {data_path}")


if __name__ == "__main__":
    main()
