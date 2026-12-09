"""Measure legacy-bridge (hand-written protocol) against the official SDK baseline.

Both servers run the *same* ERP tool handlers over stdio; only the MCP layer
differs. Writes ``benchmarks/results.json``. Charts: ``benchmarks/charts.py``.

    uv run python benchmarks/compare.py
"""

from __future__ import annotations

import json
import os
import platform
import re
import statistics
import subprocess
import sys
import time
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INIT = {
    "jsonrpc": "2.0",
    "id": 0,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "bench", "version": "1"},
    },
}
SERVERS = {
    "legacy-bridge (from scratch)": [
        sys.executable,
        "-m",
        "legacy_bridge",
        "serve",
        "--transport",
        "stdio",
    ],
    "official SDK (MCPServer)": [
        sys.executable,
        str(ROOT / "benchmarks" / "sdk_baseline" / "server.py"),
    ],
}
ENV = {**os.environ, "LB_ROLE": "admin", "LB_SHIPTRACK_URL": "http://127.0.0.1:9/unused"}


class StdioPeer:
    def __init__(self, cmd: list[str]) -> None:
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=ENV,
            cwd=ROOT,
        )
        self.next_id = 1

    def send(self, msg: dict) -> None:
        self.proc.stdin.write((json.dumps(msg) + "\n").encode())
        self.proc.stdin.flush()

    def request(self, method: str, params: dict | None = None) -> dict:
        rid = self.next_id
        self.next_id += 1
        self.send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("server exited")
            msg = json.loads(line)
            if msg.get("id") == rid:
                return msg

    def initialize(self) -> None:
        self.send(INIT)
        while json.loads(self.proc.stdout.readline()).get("id") != 0:
            pass
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def rss_mb(self) -> float:
        status = Path(f"/proc/{self.proc.pid}/status").read_text()
        kb = int(re.search(r"VmRSS:\s+(\d+)", status).group(1))
        return kb / 1024

    def close(self) -> None:
        self.proc.stdin.close()
        self.proc.terminate()
        self.proc.wait(timeout=10)


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def bench_server(cmd: list[str], cold_runs: int = 10, calls: int = 400) -> dict:
    cold = []
    for _ in range(cold_runs):
        start = time.perf_counter()
        peer = StdioPeer(cmd)
        peer.initialize()
        cold.append((time.perf_counter() - start) * 1000)
        peer.close()

    peer = StdioPeer(cmd)
    peer.initialize()
    for _ in range(30):  # warm-up
        peer.request("tools/call", {"name": "erp_low_stock", "arguments": {}})
    results = {}
    for label, method, params in [
        ("ping", "ping", {}),
        ("tools/list", "tools/list", {}),
        ("tools/call erp_low_stock", "tools/call", {"name": "erp_low_stock", "arguments": {}}),
        (
            "tools/call erp_query",
            "tools/call",
            {
                "name": "erp_query",
                "arguments": {"sql": "SELECT CUST_TYP, COUNT(*) FROM CUST_MST GROUP BY CUST_TYP"},
            },
        ),
    ]:
        samples = []
        for _ in range(calls):
            t = time.perf_counter()
            resp = peer.request(method, params)
            samples.append((time.perf_counter() - t) * 1000)
            assert "result" in resp, resp
        results[label] = {
            "p50_ms": round(percentile(samples, 50), 3),
            "p95_ms": round(percentile(samples, 95), 3),
            "mean_ms": round(statistics.fmean(samples), 3),
        }
    rss = peer.rss_mb()
    peer.close()
    return {
        "cold_start_ms": {
            "median": round(statistics.median(cold), 1),
            "runs": [round(c, 1) for c in cold],
        },
        "latency": results,
        "rss_mb": round(rss, 1),
    }


def _requires(dist: str) -> list[str]:
    reqs = []
    for raw in metadata.requires(dist) or []:
        if "extra ==" in raw:
            continue
        if ";" in raw:
            marker = raw.split(";", 1)[1]
            if 'sys_platform == "win32"' in marker or 'python_version < "3.1' in marker:
                continue
        name = re.split(r"[ ;<>=!~\[(]", raw, maxsplit=1)[0]
        reqs.append(name)
    return reqs


def closure(roots: list[str]) -> dict:
    seen: dict[str, int] = {}
    stack = list(roots)
    while stack:
        name = stack.pop()
        key = name.lower().replace("_", "-")
        if key in seen:
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        size = sum((f.size or 0) for f in dist.files or [] if f.size)
        seen[key] = size
        stack.extend(_requires(name))
    return {
        "packages": len(seen),
        "size_mb": round(sum(seen.values()) / 1e6, 1),
        "names": sorted(seen),
    }


def count_loc(paths: list[Path]) -> int:
    total = 0
    for path in paths:
        files = [path] if path.is_file() else list(path.rglob("*.py"))
        for f in files:
            total += sum(
                1
                for line in f.read_text().splitlines()
                if line.strip() and not line.strip().startswith("#")
            )
    return total


def main() -> None:
    import mcp
    import mcp_types

    src = ROOT / "src" / "legacy_bridge"
    results = {
        "machine": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu": platform.processor(),
        },
        "servers": {name: bench_server(cmd) for name, cmd in SERVERS.items()},
        "dependencies": {
            # Protocol-layer dependencies only: what each approach needs to speak MCP
            # over stdio + Streamable HTTP. Connector deps (SQLAlchemy, httpx...) are shared.
            "legacy-bridge (from scratch)": closure(["jsonschema", "starlette", "uvicorn"]),
            "official SDK (MCPServer)": closure(["mcp"]),
        },
        "lines_of_code": {
            "legacy-bridge protocol layer (you maintain)": count_loc(
                [src / "protocol", src / "transports", src / "security" / "auth.py"]
            ),
            "official SDK packages (maintained upstream)": count_loc(
                [Path(mcp.__file__).parent, Path(mcp_types.__file__).parent]
            ),
        },
    }
    out = ROOT / "benchmarks" / "results.json"
    out.write_text(json.dumps(results, indent=2))
    print(json.dumps({k: v for k, v in results.items() if k != "dependencies"}, indent=2))
    for name, d in results["dependencies"].items():
        print(f"{name}: {d['packages']} packages, {d['size_mb']} MB")


if __name__ == "__main__":
    main()
