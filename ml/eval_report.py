#!/usr/bin/env python
"""Builds the evaluation table and chart from the JSON files train.py writes.

    python ml/eval_report.py --eval-dir data/ml/eval

Writes eval_table.md and eval_summary.png next to the JSON files. train.py calls
this at the end of every run; run it by hand to rebuild after training one model.
"""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ORDER = ["fare_yellow", "fare_rideshare", "duration", "wait_rideshare"]
SLICE_LABEL = {"overall": "all trips (2% sample)", "nightlife_late": "late night, nightlife zones"}
INK, INK_SOFT, GRID = "#191919", "#666666", "#e6e6e6"
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#a8a8a8"


def load(eval_dir: Path) -> list[dict]:
    found = {p.stem: json.loads(p.read_text()) for p in Path(eval_dir).glob("*.json")}
    return [found[k] for k in ORDER if k in found]


def write_table(runs: list[dict], path: Path):
    lines = [
        "| Model | Test slice | Test rows | Unit | Median error: model | Median error: baseline | Change | "
        "Pinball: model | Pinball: baseline | Inside p10 to p90: model | Inside p10 to p90: baseline | "
        "Baseline had the exact route-hour cell |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for run in runs:
        for name in ("overall", "nightlife_late"):
            res = run["results"].get(name)
            if not res:
                continue
            m, b = res["model"], res["baseline"]
            change = (m["mae"] - b["mae"]) / b["mae"] * 100 if b["mae"] else float("nan")
            inside_m = f"{m['inside_p10_p90']:.0%}" if "inside_p10_p90" in m else ""
            inside_b = f"{b['inside_p10_p90']:.0%}" if "inside_p10_p90" in b else ""
            lines.append(
                f"| {run['kind']} | {SLICE_LABEL[name]} | {m['n']:,} | {run['unit']} | {m['mae']:.2f} | {b['mae']:.2f} | "
                f"{change:+.0f}% | {m['pinball']:.2f} | {b['pinball']:.2f} | {inside_m} | {inside_b} | "
                f"{res['baseline_exact_cell_share']:.0%} |"
            )
    notes = [
        "",
        "Median error is the mean absolute error of the p50 prediction. Change is model versus baseline "
        "(negative is better). Pinball is the average quantile loss (lower is better). "
        "A calibrated p10 to p90 range holds about 80% of real values.",
    ]
    leaky = [run["kind"] for run in runs if run.get("baseline_leaks_test")]
    if leaky:
        notes.append(
            f"Smoke run for {', '.join(leaky)}: only one month was available, so the last 20% of its days were held "
            "out, and the baseline was built from gold tables that include those days. Do not use these rows in the "
            "report. Rerun on the full date range, where 2026-Q3 is the untouched test quarter."
        )
    path.write_text("\n".join(lines + notes) + "\n")


def style(ax):
    ax.set_facecolor("white")
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#cfcfcf")
    ax.tick_params(colors=INK_SOFT, length=0)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def bars(ax, groups, series, colors, width=0.38):
    """series: list of (label, values) with one value per group."""
    n = len(series)
    for j, ((label, values), color) in enumerate(zip(series, colors)):
        xs = [i + (j - (n - 1) / 2) * (width + 0.04) for i in range(len(groups))]
        for x, v in zip(xs, values):
            if v is None:
                continue
            ax.bar(x, v, width=width, color=color, label=label if x == xs[0] else None)
            ax.text(x, v, f"{v:.0f}%", ha="center", va="bottom", fontsize=8.5, color=INK)
    ax.set_xticks(range(len(groups)))
    ax.set_xticklabels(groups, fontsize=9, color=INK)


def write_chart(runs: list[dict], path: Path):
    fig, (left, right) = plt.subplots(1, 2, figsize=(11.5, 4.4), facecolor="white")
    style(left)
    style(right)

    names = [r["kind"] for r in runs]
    overall, night = [], []
    for run in runs:
        for store, key in ((overall, "overall"), (night, "nightlife_late")):
            res = run["results"].get(key)
            store.append(res["model"]["mae"] / res["baseline"]["mae"] * 100 if res and res["baseline"]["mae"] else None)
    bars(left, names, [("All trips", overall), ("Late night, nightlife zones", night)], [BLUE, ORANGE])
    left.axhline(100, color=INK_SOFT, linewidth=1, linestyle=(0, (4, 3)))
    left.text(len(names) - 0.5, 101, "lookup baseline = 100%", ha="right", va="bottom", fontsize=8.5, color=INK_SOFT)
    left.set_title("Median error of the model, as a share of the baseline's (lower is better)",
                   fontsize=10, color=INK, loc="left")
    left.set_ylim(0, max([v for v in overall + night if v is not None] + [100]) * 1.18)
    left.legend(frameon=False, fontsize=8.5, loc="lower left")

    fare_runs = [r for r in runs if r["kind"].startswith("fare")]
    groups, model_vals, base_vals = [], [], []
    for run in fare_runs:
        for key, label in (("overall", "all trips"), ("nightlife_late", "late night")):
            res = run["results"].get(key)
            if res and "inside_p10_p90" in res["model"]:
                groups.append(f"{run['kind']}\n{label}")
                model_vals.append(res["model"]["inside_p10_p90"] * 100)
                base_vals.append(res["baseline"]["inside_p10_p90"] * 100)
    if groups:
        bars(right, groups, [("Baseline", base_vals), ("Model", model_vals)], [GRAY, BLUE])
        right.axhline(80, color=INK_SOFT, linewidth=1, linestyle=(0, (4, 3)))
        right.text(len(groups) - 0.5, 81, "calibrated = 80%", ha="right", va="bottom", fontsize=8.5, color=INK_SOFT)
        right.set_ylim(0, 105)
        right.legend(frameon=False, fontsize=8.5, loc="lower left")
    right.set_title("Real fares inside the predicted p10 to p90 range", fontsize=10, color=INK, loc="left")
    fig.tight_layout()
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


def write_report(eval_dir) -> None:
    eval_dir = Path(eval_dir)
    runs = load(eval_dir)
    if not runs:
        print(f"No evaluation files in {eval_dir}")
        return
    write_table(runs, eval_dir / "eval_table.md")
    write_chart(runs, eval_dir / "eval_summary.png")
    print(f"Wrote {eval_dir / 'eval_table.md'} and {eval_dir / 'eval_summary.png'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval-dir", default="data/ml/eval")
    write_report(ap.parse_args().eval_dir)
