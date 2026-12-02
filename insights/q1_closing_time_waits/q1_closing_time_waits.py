#!/usr/bin/env python
"""Q1: is waiting for an Uber or Lyft worse around closing time in bar-heavy zones?

    python insights/q1_closing_time_waits/q1_closing_time_waits.py --data-dir data

Reads Part A's gold/group_hour_waits only. Group figures there are computed from all
trips in each zone group, so no medians of single zones are ever combined.
Writes CSV tables and four charts to insights/q1_closing_time_waits/out/.

Method, as in PLAN.md:
  * Waits are bucketed by the hour of the REQUEST, 10 pm to 5 am.
  * Three groups are compared hour by hour: bar-heavy zones on Friday/Saturday nights,
    bar-heavy zones on weeknights (Sunday to Thursday), quieter zones on Friday/Saturday nights.
  * Total wait (request to pickup) is shown for Uber and Lyft. The split into the car
    arriving and the rider boarding uses Uber only, because Lyft left the on-scene time
    empty for regular trips in some months.
  * The wheelchair gap uses Uber only, because Lyft's wheelchair request times are unreliable.
  * Regular rides are the rides without a wheelchair request. Wheelchair requests are rare,
    so any group and hour with too few of them is not drawn.
  * The share of wheelchair requests matched with an accessible car is only drawn with --wav-match,
    because the gold table reports exactly 100% in every cell. Check that with Part A before using it.
  * Quarters are combined with a trips-weighted average of each quarter's group median.
    This approximates the median over all four quarters, because Part A stores medians per
    quarter, not raw waits. The per-quarter numbers are in q1_wait_by_hour_quarter.csv.
"""

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

NIGHT_HOURS = [22, 23, 0, 1, 2, 3, 4]  # 10 pm to 5 am, in this order on the charts
HOUR_LABEL = {22: "10 pm", 23: "11 pm", 0: "12 am", 1: "1 am", 2: "2 am", 3: "3 am", 4: "4 am"}
MIN_TRIPS = 200  # a group and hour with fewer regular rides is not drawn
MIN_WAV_TRIPS = 100  # a group and hour with fewer wheelchair requests is not drawn
METRICS = ["wait_p50", "wait_p90", "arrival_p50", "boarding_p50", "wav_match_rate"]

INK, INK_SOFT, GRID = "#191919", "#666666", "#e6e6e6"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"  # same slots as the Q2 and Q3 charts

SERIES = [
    ("nightlife", "fri_sat", "Nightlife zones, Fri/Sat nights", "Nightlife Fri/Sat", BLUE),
    ("nightlife", "weeknight", "Nightlife zones, Sun to Thu nights", "Nightlife Sun to Thu", ORANGE),
    ("quieter", "fri_sat", "Quieter zones, Fri/Sat nights", "Quieter Fri/Sat", AQUA),
]


# ------------------------------------------------------------------ loading

def quarters_available(data_dir: Path) -> list[str]:
    folder = data_dir / "gold/group_hour_waits"
    return sorted(p.name.split("=", 1)[1] for p in folder.glob("year_quarter=*"))


def read_waits(data_dir: Path, quarters: list[str]) -> pd.DataFrame:
    parts = []
    for q in quarters:
        df = pq.read_table(data_dir / "gold/group_hour_waits" / f"year_quarter={q}").to_pandas()
        df["year_quarter"] = q
        parts.append(df)
    df = pd.concat(parts, ignore_index=True)
    df["wav_request"] = df["wav_request"].fillna(False).astype(bool)
    df["request_hour"] = df["request_hour"].astype(int)
    keep = df["request_hour"].isin(NIGHT_HOURS) & df["night_type"].isin(["fri_sat", "weeknight"])
    keep &= df["zone_group"].isin(["nightlife", "quieter"]) & df["mode"].isin(["uber", "lyft"])
    return df[keep].copy()


def combine(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Trips-weighted average of each quarter's median. A missing value is skipped, not counted as zero."""
    rows = []
    for key, d in df.groupby(by):
        row = dict(zip(by, key if isinstance(key, tuple) else (key,)))
        row["trips"] = int(d["trips"].sum())
        for m in METRICS:
            ok = d[m].notna() & (d["trips"] > 0)
            row[m] = float(np.average(d.loc[ok, m], weights=d.loc[ok, "trips"])) if ok.any() else np.nan
        rows.append(row)
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ charts

def style(ax):
    ax.set_facecolor("white")
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#cfcfcf")
    ax.tick_params(colors=INK_SOFT, length=0)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def end_labels(ax, ends, y_range):
    """Direct labels just right of each line's last point, nudged apart so they do not overlap."""
    gap = y_range * 0.075
    placed = []
    for x, y, text in sorted(ends, key=lambda e: e[1]):
        pos = max(y, placed[-1] + gap) if placed else y
        placed.append(pos)
        ax.annotate(text, xy=(x, y), xytext=(x + 0.25, pos), fontsize=8.5, color=INK, va="center",
                    annotation_clip=False)


def panel_chart(panels, series, title, subtitle, ylabel, path, note, zero_floor=True, percent=False):
    """panels: list of (panel title, DataFrame with columns key, hour, value). series: (key, label, short, color)."""
    n = len(panels)
    fig, axes = plt.subplots(1, n, figsize=(12.5 if n == 1 else 6.25 * n, 4.8), sharey=True, facecolor="white", squeeze=False)
    axes = axes[0]
    values = pd.concat([p[1]["value"] for p in panels]).dropna()
    hi = float(values.max()) if len(values) else 1.0
    lo = 0.0 if zero_floor else (float(values.min()) if len(values) else 0.0)
    pad = max(0.02 if percent else 0.5, (hi - lo) * 0.12)
    missing = set()
    for ax, (panel_title, data) in zip(axes, panels):
        style(ax)
        ends = []
        for key, label, short, color in series:
            d = data[data["key"] == key].set_index("hour").reindex(NIGHT_HOURS)
            y = d["value"].to_numpy(dtype=float)
            ax.plot(range(len(NIGHT_HOURS)), y, color=color, linewidth=1.8, label=label)
            for i, yy in enumerate(y):
                if not np.isnan(yy):
                    ax.plot(i, yy, marker="o", markersize=6.5, color=color, markeredgecolor="white",
                            markeredgewidth=1.2, zorder=3)
            last = d["value"].dropna()
            if len(last):
                ends.append((NIGHT_HOURS.index(int(last.index[-1])), float(last.iloc[-1]), short))
            else:
                missing.add(label)
        ax.set_xticks(range(len(NIGHT_HOURS)))
        ax.set_xticklabels([HOUR_LABEL[h] for h in NIGHT_HOURS], fontsize=9, color=INK)
        ax.set_xlim(-0.3, len(NIGHT_HOURS) + 1.9)
        ax.set_ylim(lo, hi + pad) if zero_floor else ax.set_ylim(lo - pad, hi + pad)
        if percent:
            ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v * 100:.0f}%"))
        ax.set_title(panel_title, fontsize=10.5, color=INK, loc="left")
        end_labels(ax, ends, (hi + pad) - lo)
    axes[0].set_ylabel(ylabel, color=INK_SOFT, fontsize=9)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=len(series), frameon=False, fontsize=9,
               bbox_to_anchor=(0.5, 0.045))
    notes = [note] + [f"{label}: too few trips, not drawn." for label in sorted(missing)]
    fig.text(0.01, 0.012, "  ".join(notes), fontsize=8, color=INK_SOFT)
    fig.suptitle(title, x=0.01, ha="left", fontsize=11.5, color=INK)
    fig.text(0.01, 0.905, subtitle, fontsize=8.5, color=INK_SOFT)
    fig.tight_layout(rect=(0, 0.1, 1, 0.9))
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


def long_for(table: pd.DataFrame, value: str, min_trips: int, extra: pd.Series | None = None) -> pd.DataFrame:
    """Turn the combined table into key, hour, value rows, hiding thin cells."""
    t = table.copy()
    t["key"] = t["zone_group"] + "|" + t["night_type"]
    t["value"] = t[value].where(t["trips"] >= min_trips)
    return t[["key", "request_hour", "value"]].rename(columns={"request_hour": "hour"})


# ------------------------------------------------------------------ main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--quarters", nargs="+", default=None, help="default: the last 4 quarters available")
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    ap.add_argument("--wav-match", action="store_true",
                    help="also draw the share of wheelchair requests matched with an accessible car. Off by default: "
                         "the gold table currently reports exactly 100% in every cell, which needs checking with Part A first.")
    args = ap.parse_args()
    data = Path(args.data_dir)
    available = quarters_available(data)
    if not available:
        raise SystemExit(f"No gold/group_hour_waits under {data}")
    quarters = args.quarters or available[-4:]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    span = f"quarter {quarters[0]}" if quarters[0] == quarters[-1] else f"quarters {quarters[0]} to {quarters[-1]}"

    waits = read_waits(data, quarters)
    by = ["zone_group", "night_type", "request_hour", "mode", "wav_request"]
    combined = combine(waits, by)
    combined.sort_values(by).to_csv(out / "q1_wait_by_hour.csv", index=False)
    per_quarter = combine(waits, by + ["year_quarter"])
    per_quarter.sort_values(by + ["year_quarter"]).to_csv(out / "q1_wait_by_hour_quarter.csv", index=False)

    keys = [f"{g}|{n}" for g, n, *_ in SERIES]
    series = [(f"{g}|{n}", label, short, color) for g, n, label, short, color in SERIES]
    combined["gk"] = combined["zone_group"] + "|" + combined["night_type"]
    regular = combined[~combined["wav_request"]]

    def panel(mode: str, value: str, name: str):
        d = regular[(regular["mode"] == mode) & regular["gk"].isin(keys)]
        return name, long_for(d, value, MIN_TRIPS)

    thin_note = f"Hours with fewer than {MIN_TRIPS} regular rides in a group are not drawn."
    for value, tag, what in (("wait_p50", "p50", "Median"), ("wait_p90", "p90", "Pricey end (90th percentile)")):
        panel_chart(
            [panel("uber", value, "Uber"), panel("lyft", value, "Lyft")], series,
            f"Is waiting worse at closing time? {what} wait by hour" if tag == "p50"
            else "Is waiting worse at closing time? The long waits (90th percentile)",
            f"Minutes from request to pickup, regular rides, by hour of request, {span}. "
            "Each line is a group of zones and nights, computed from all trips.",
            "Wait, minutes", out / f"q1_total_wait_{tag}.png", thin_note)

    panel_chart(
        [panel("uber", "arrival_p50", "Uber: the car arrives (request to on scene)"),
         panel("uber", "boarding_p50", "Uber: the rider boards (on scene to pickup)")], series,
        "Where does the waiting happen? Median minutes by step, Uber",
        f"Regular rides, by hour of request, {span}. Uber only, because Lyft's on-scene times are missing in some months.",
        "Minutes", out / "q1_uber_arrival_boarding.png", thin_note)

    uber = combined[(combined["mode"] == "uber") & combined["gk"].isin(keys)]
    nf = uber[(uber["zone_group"] == "nightlife") & (uber["night_type"] == "fri_sat")].copy()
    nf["key"] = np.where(nf["wav_request"], "wav", "regular")
    nf["value"] = nf["wait_p50"].where(nf["trips"] >= np.where(nf["wav_request"], MIN_WAV_TRIPS, MIN_TRIPS))
    gap_panel = ("Wait: wheelchair requests and other rides, nightlife zones, Fri/Sat nights",
                 nf[["key", "request_hour", "value"]].rename(columns={"request_hour": "hour"}))
    wav = uber[uber["wav_request"]]
    match_panel = ("Wheelchair requests that got an accessible car, by group", long_for(wav, "wav_match_rate", MIN_WAV_TRIPS))
    # the two panels use different series and scales, so they are drawn as two single-panel charts
    panel_chart([gap_panel], [("wav", "Wheelchair request", "Wheelchair request", ORANGE),
                              ("regular", "Other rides", "Other rides", BLUE)],
                "Is the wheelchair gap wider at closing time? Median wait, Uber",
                f"Minutes from request to pickup, by hour of request, {span}. Uber only.",
                "Wait, minutes", out / "q1_uber_wheelchair_wait.png",
                f"Hours with fewer than {MIN_WAV_TRIPS} wheelchair requests are not drawn.")
    match_png = out / "q1_uber_wheelchair_match.png"
    if args.wav_match:
        panel_chart([match_panel], series,
                    "Do wheelchair requests get an accessible car? Share matched, Uber",
                    f"Share of wheelchair requests that ended in an accessible car, by hour of request, {span}.",
                    "Share matched", match_png,
                    f"Hours with fewer than {MIN_WAV_TRIPS} wheelchair requests are not drawn.", percent=True)
    elif match_png.exists():
        match_png.unlink()

    # console summary
    def peak(mode: str, group: str, night: str):
        d = regular[(regular["mode"] == mode) & (regular["zone_group"] == group) & (regular["night_type"] == night)
                    & (regular["trips"] >= MIN_TRIPS)].set_index("request_hour")["wait_p50"]
        return d

    for mode in ("uber", "lyft"):
        a, b, c = peak(mode, "nightlife", "fri_sat"), peak(mode, "nightlife", "weeknight"), peak(mode, "quieter", "fri_sat")
        if a.empty:
            print(f"{mode}: no hour with enough regular rides in nightlife zones on Fri/Sat nights")
            continue
        worst = int(a.idxmax())
        print(f"{mode}: median wait on Fri/Sat nights in nightlife zones peaks at {HOUR_LABEL[worst]} "
              f"({a[worst]:.1f} min); same hour on weeknights {b.get(worst, float('nan')):.1f} min, "
              f"quieter zones Fri/Sat {c.get(worst, float('nan')):.1f} min")
    print(f"Wrote tables and charts to {out}")


if __name__ == "__main__":
    main()
