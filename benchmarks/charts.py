"""Render benchmark charts for the docs from benchmarks/results.json.

uv run --group bench python benchmarks/charts.py
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "images"

# Validated categorical slots 1-2 (blue, orange); text in neutral inks.
OURS, SDK = "#257de0", "#f47230"
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 11,
        "axes.edgecolor": GRID,
        "axes.labelcolor": MUTED,
        "xtick.color": MUTED,
        "ytick.color": TEXT,
        "axes.titlesize": 12.5,
        "axes.titleweight": "bold",
        "axes.titlecolor": TEXT,
        "axes.titlelocation": "left",
    }
)


def _style(ax):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)


def _pair_bars(ax, ours: float, sdk: float, unit: str, title: str, fmt: str = "{:,.0f}"):
    labels = ["from scratch", "official SDK"]
    values = [ours, sdk]
    bars = ax.barh(labels, values, color=[OURS, SDK], height=0.55)
    ax.invert_yaxis()
    top = max(values)
    for bar, v in zip(bars, values, strict=True):
        ax.text(
            bar.get_width() + top * 0.02,
            bar.get_y() + bar.get_height() / 2,
            f"{fmt.format(v)} {unit}",
            va="center",
            color=TEXT,
            fontsize=11,
        )
    ax.set_xlim(0, top * 1.35)
    ax.set_title(title, pad=10)
    _style(ax)


def overview(r: dict) -> None:
    s = r["servers"]
    ours, sdk = s["legacy-bridge (from scratch)"], s["official SDK (MCPServer)"]
    d = r["dependencies"]
    fig, axes = plt.subplots(2, 2, figsize=(11, 6.2))
    _pair_bars(
        axes[0][0],
        ours["cold_start_ms"]["median"],
        sdk["cold_start_ms"]["median"],
        "ms",
        "Cold start to first reply (lower is better)",
    )
    _pair_bars(
        axes[0][1], ours["rss_mb"], sdk["rss_mb"], "MB", "Memory, RSS (lower is better)", "{:,.1f}"
    )
    _pair_bars(
        axes[1][0],
        d["legacy-bridge (from scratch)"]["packages"],
        d["official SDK (MCPServer)"]["packages"],
        "packages",
        "Protocol dependency tree (lower is better)",
    )
    loc = r["lines_of_code"]
    vals = list(loc.values())
    _pair_bars(axes[1][1], vals[0], vals[1], "lines", "Protocol code you own (lines)")
    fig.suptitle(
        "legacy-bridge (hand-written MCP) vs official MCP Python SDK, same tools, same machine",
        x=0.01,
        ha="left",
        fontsize=13.5,
        fontweight="bold",
        color=TEXT,
    )
    fig.text(
        0.01,
        0.005,
        "Source: benchmarks/compare.py (stdio, median of 10 cold starts, 400 calls per operation). "
        "Lines exclude blanks/comments.",
        color=MUTED,
        fontsize=9,
    )
    fig.tight_layout(rect=(0, 0.03, 1, 0.95), h_pad=2.2, w_pad=3)
    fig.savefig(OUT / "bench_overview.png", dpi=160)
    plt.close(fig)


def latency(r: dict) -> None:
    s = r["servers"]
    ours = s["legacy-bridge (from scratch)"]["latency"]
    sdk = s["official SDK (MCPServer)"]["latency"]
    ops = list(ours)
    fig, ax = plt.subplots(figsize=(11, 4.6))
    h = 0.36
    ys = range(len(ops))
    b1 = ax.barh(
        [y - h / 2 - 0.01 for y in ys],
        [ours[o]["p50_ms"] for o in ops],
        height=h,
        color=OURS,
        label="legacy-bridge (from scratch)",
    )
    b2 = ax.barh(
        [y + h / 2 + 0.01 for y in ys],
        [sdk[o]["p50_ms"] for o in ops],
        height=h,
        color=SDK,
        label="official SDK (MCPServer)",
    )
    top = max(sdk[o]["p50_ms"] for o in ops)
    for bars in (b1, b2):
        for bar in bars:
            ax.text(
                bar.get_width() + top * 0.01,
                bar.get_y() + bar.get_height() / 2,
                f"{bar.get_width():.2f} ms",
                va="center",
                fontsize=10,
                color=TEXT,
            )
    ax.set_yticks(list(ys), ops)
    ax.invert_yaxis()
    ax.set_xlim(0, top * 1.2)
    ax.set_xlabel("median round-trip latency over stdio, ms (lower is better)")
    ax.set_title("Per-request latency, p50 (same SQLite ERP, same tool handlers)", pad=34)
    ax.legend(frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0), ncols=2, labelcolor=TEXT)
    _style(ax)
    fig.tight_layout()
    fig.savefig(OUT / "bench_latency.png", dpi=160)
    plt.close(fig)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    r = json.loads((ROOT / "benchmarks" / "results.json").read_text())
    overview(r)
    latency(r)
    print("charts written to", OUT)


if __name__ == "__main__":
    main()
