#!/usr/bin/env python
"""Q2: when is a cab cheaper than Uber or Lyft leaving bar-heavy zones, hour by hour?

    python insights/q2_cab_or_app/q2_cab_vs_app.py --data-dir data

Reads Part A's gold tables only (gold/route_hour_prices, gold/pickup_hour_totals,
gold/nightlife_zones), so every number comes from all trips, not the 2% sample.
Writes CSV tables and three charts to insights/q2_cab_or_app/out/.

Method, as in PLAN.md:
  * A cell is one pickup zone, drop-off zone, hour, night type and quarter. It counts
    only if cab AND the app each have at least 5 trips in it (Part A's table rule).
  * Uber and Lyft are compared with cabs separately.
  * The gap of a cell is app median cost minus cab median cost (rider cost without
    tip). Positive means the cab is cheaper. Cells are combined by a weighted average
    of these gaps, weight = the cell's cab trips plus app trips. Medians of different
    cells are never averaged into a group median.
  * Different zone groups ride different routes, so the headline gap is distance
    adjusted: gaps are averaged within distance bands, then the bands are combined
    with the same city-wide band weights for every group, night type and hour.
  * Friday/Saturday against weeknights uses only cells present in both, weighted by
    the Friday/Saturday trips, so a change in route mix cannot look like a price change.
  * Coverage is the share of trips that fall in cells meeting the rule.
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
BAND_EDGES = [0, 1, 2, 4, 8, np.inf]
BAND_NAMES = ["under 1 mi", "1 to 2 mi", "2 to 4 mi", "4 to 8 mi", "8 mi or more"]
NO_CAB_SHARE = 0.01  # a nightlife zone with under 1% cab trips has "no cab to compare"
MIN_CELLS = 10  # an hour backed by fewer comparable cells is drawn hollow and flagged thin
KEYS = ["pu_zone", "do_zone", "night_type", "hour", "year_quarter"]

INK, INK_SOFT, GRID = "#191919", "#666666", "#e6e6e6"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"  # categorical slots 1 to 3, validated together


# ------------------------------------------------------------------ loading

def quarters_available(data_dir: Path) -> list[str]:
    folder = data_dir / "gold/route_hour_prices"
    return sorted(p.name.split("=", 1)[1] for p in folder.glob("year_quarter=*"))


def read_gold(data_dir: Path, table: str, quarters: list[str], columns: list[str]) -> pd.DataFrame:
    parts = []
    for q in quarters:
        df = pq.read_table(data_dir / "gold" / table / f"year_quarter={q}", columns=columns).to_pandas()
        df["year_quarter"] = q
        parts.append(df)
    return pd.concat(parts, ignore_index=True)


def build_cells(prices: pd.DataFrame, zone_group: pd.Series) -> pd.DataFrame:
    """One row per matched cab/app cell, for Uber and Lyft."""
    prices = prices[prices["hour"].isin(NIGHT_HOURS) & prices["night_type"].isin(["fri_sat", "weeknight"])].copy()
    prices["group"] = prices["pu_zone"].map(zone_group)
    prices = prices[prices["group"].isin(["nightlife", "quieter"])]
    cab = prices[prices["mode"] == "yellow"].rename(
        columns={"trips": "cab_trips", "cost_p50": "cab_p50", "cost_p90": "cab_p90", "miles_p50": "miles"}
    ).drop(columns="mode")
    pieces = []
    for app in ("uber", "lyft"):
        a = prices[prices["mode"] == app].rename(
            columns={"trips": "app_trips", "cost_p50": "app_p50", "cost_p90": "app_p90"}
        ).drop(columns=["mode", "miles_p50"])
        cells = cab.merge(a, on=KEYS + ["group"])
        cells["app"] = app
        pieces.append(cells)
    cells = pd.concat(pieces, ignore_index=True)
    cells["gap_p50"] = cells["app_p50"] - cells["cab_p50"]
    cells["gap_p90"] = cells["app_p90"] - cells["cab_p90"]
    cells["weight"] = cells["cab_trips"] + cells["app_trips"]
    cells["band"] = pd.cut(cells["miles"], BAND_EDGES, labels=BAND_NAMES, right=False)
    return cells


# ------------------------------------------------------------------ summaries

def summarize(cells: pd.DataFrame, totals: pd.DataFrame) -> pd.DataFrame:
    """Gap by group, night type, hour and app: raw and distance adjusted, plus coverage."""
    cells = cells.dropna(subset=["band"]).copy()
    cells["wg50"] = cells["weight"] * cells["gap_p50"]
    cells["wg90"] = cells["weight"] * cells["gap_p90"]
    cells["w_cheaper"] = cells["weight"] * (cells["gap_p50"] > 0)
    by = ["group", "night_type", "hour", "app"]

    band_agg = cells.groupby(by + ["band"], observed=True).agg(
        w=("weight", "sum"), wg50=("wg50", "sum"), wg90=("wg90", "sum")).reset_index()
    band_agg["g50"], band_agg["g90"] = band_agg["wg50"] / band_agg["w"], band_agg["wg90"] / band_agg["w"]
    # the same city-wide band mix for every group, night type and hour (per app)
    band_w = cells.groupby(["app", "band"], observed=True)["weight"].sum().rename("bw").reset_index()
    band_agg = band_agg.merge(band_w, on=["app", "band"])
    band_agg["a50"], band_agg["a90"] = band_agg["bw"] * band_agg["g50"], band_agg["bw"] * band_agg["g90"]
    adjusted = band_agg.groupby(by).agg(bw=("bw", "sum"), a50=("a50", "sum"), a90=("a90", "sum")).reset_index()
    adjusted["gap_p50_adj"], adjusted["gap_p90_adj"] = adjusted["a50"] / adjusted["bw"], adjusted["a90"] / adjusted["bw"]

    raw = cells.groupby(by).agg(
        n_cells=("weight", "size"), trips_in_cells=("weight", "sum"), wg50=("wg50", "sum"), wg90=("wg90", "sum"),
        w_cheaper=("w_cheaper", "sum"), cab_trips=("cab_trips", "sum"), app_trips=("app_trips", "sum")).reset_index()
    raw["gap_p50"], raw["gap_p90"] = raw["wg50"] / raw["trips_in_cells"], raw["wg90"] / raw["trips_in_cells"]
    raw["share_cab_cheaper_p50"] = raw["w_cheaper"] / raw["trips_in_cells"]

    out = raw.merge(adjusted[by + ["gap_p50_adj", "gap_p90_adj"]], on=by)
    # coverage: matched trips over all trips in that group, night type, hour and mode
    all_trips = totals.rename(columns={"mode": "app"})
    out = out.merge(all_trips[all_trips["app"].isin(["uber", "lyft"])].rename(columns={"trips": "all_app_trips"}),
                    on=by, how="left")
    cab_totals = totals[totals["mode"] == "yellow"].rename(columns={"trips": "all_cab_trips"}).drop(columns="mode")
    out = out.merge(cab_totals, on=["group", "night_type", "hour"], how="left")
    out["thin"] = out["n_cells"] < MIN_CELLS
    out["coverage_app"] = out["app_trips"] / out["all_app_trips"]
    out["coverage_cab"] = out["cab_trips"] / out["all_cab_trips"]
    cols = ["group", "night_type", "hour", "app", "n_cells", "trips_in_cells", "gap_p50", "gap_p50_adj",
            "gap_p90", "gap_p90_adj", "share_cab_cheaper_p50", "thin", "coverage_app", "coverage_cab"]
    return out[cols].sort_values(["app", "group", "night_type", "hour"]).reset_index(drop=True)


def matched_night_vs_week(cells: pd.DataFrame) -> pd.DataFrame:
    """Friday/Saturday against weeknights on the very same cells, same weights."""
    keys = ["group", "app", "pu_zone", "do_zone", "hour", "year_quarter"]
    fs = cells[cells["night_type"] == "fri_sat"][keys + ["gap_p50", "gap_p90", "weight"]]
    wk = cells[cells["night_type"] == "weeknight"][keys + ["gap_p50", "gap_p90"]]
    both = fs.merge(wk, on=keys, suffixes=("_fri_sat", "_weeknight"))
    rows = []
    for (g, app, h), d in both.groupby(["group", "app", "hour"]):
        w = d["weight"]
        rows.append({
            "group": g, "app": app, "hour": h, "n_cells": len(d),
            "gap_p50_fri_sat": np.average(d["gap_p50_fri_sat"], weights=w),
            "gap_p50_weeknight": np.average(d["gap_p50_weeknight"], weights=w),
            "gap_p90_fri_sat": np.average(d["gap_p90_fri_sat"], weights=w),
            "gap_p90_weeknight": np.average(d["gap_p90_weeknight"], weights=w),
        })
    return pd.DataFrame(rows)


def cab_share_by_zone(totals_by_zone: pd.DataFrame, zones: pd.DataFrame) -> pd.DataFrame:
    """Cab share of late-night trips in each nightlife zone."""
    t = totals_by_zone[totals_by_zone["hour"].isin(NIGHT_HOURS) & totals_by_zone["night_type"].isin(["fri_sat", "weeknight"])]
    t = t.merge(zones[zones["zone_group"] == "nightlife"][["zone_id", "zone_name", "borough"]],
                left_on="pu_zone", right_on="zone_id")
    pivot = t.pivot_table(index=["zone_id", "zone_name", "borough", "night_type"], columns="mode",
                          values="trips", aggfunc="sum", fill_value=0).reset_index()
    for col in ("yellow", "uber", "lyft"):
        if col not in pivot:
            pivot[col] = 0
    pivot["all_trips"] = pivot["yellow"] + pivot["uber"] + pivot["lyft"]
    pivot["cab_share"] = pivot["yellow"] / pivot["all_trips"]
    pivot["no_cab_to_compare"] = pivot["cab_share"] < NO_CAB_SHARE
    return pivot.rename(columns={"yellow": "cab_trips", "uber": "uber_trips", "lyft": "lyft_trips"}).sort_values(
        ["night_type", "cab_share"], ascending=[True, False]).reset_index(drop=True)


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
    for x, y, text, color in sorted(ends, key=lambda e: e[1]):
        pos = max(y, placed[-1] + gap) if placed else y
        placed.append(pos)
        ax.annotate(text, xy=(x, y), xytext=(x + 0.25, pos), fontsize=8.5, color=INK, va="center",
                    annotation_clip=False)


SERIES = [
    ("nightlife", "fri_sat", "Nightlife zones, Fri/Sat nights", "Nightlife Fri/Sat", BLUE),
    ("nightlife", "weeknight", "Nightlife zones, Sun to Thu nights", "Nightlife Sun to Thu", ORANGE),
    ("quieter", "fri_sat", "Quieter zones, Fri/Sat nights", "Quieter Fri/Sat", AQUA),
]


def gap_chart(summary: pd.DataFrame, column: str, title: str, path: Path, quarters: list[str]):
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8), sharey=True, facecolor="white")
    span = f"quarter {quarters[0]}" if quarters[0] == quarters[-1] else f"quarters {quarters[0]} to {quarters[-1]}"
    lo = min(0.0, summary[column].min()) if len(summary) else 0.0
    hi = max(0.0, summary[column].max()) if len(summary) else 1.0
    pad = max(0.5, (hi - lo) * 0.12)
    missing, thin_seen = set(), False
    for ax, app in zip(axes, ("uber", "lyft")):
        style(ax)
        ends = []
        for group, night, label, short, color in SERIES:
            d = summary[(summary["app"] == app) & (summary["group"] == group) & (summary["night_type"] == night)]
            d = d.set_index("hour").reindex(NIGHT_HOURS)
            y = d[column].to_numpy(dtype=float)
            ax.plot(range(len(NIGHT_HOURS)), y, color=color, linewidth=1.8, label=label)
            thin = d["thin"].fillna(True).to_numpy(dtype=bool)
            for i, (yy, is_thin) in enumerate(zip(y, thin)):
                if np.isnan(yy):
                    continue
                ax.plot(i, yy, marker="o", markersize=6.5, color=color, markeredgecolor=color if is_thin else "white",
                        markeredgewidth=1.4 if is_thin else 1.2, markerfacecolor="white" if is_thin else color, zorder=3)
                thin_seen = thin_seen or is_thin
            last = d[column].dropna()
            if len(last):
                ends.append((NIGHT_HOURS.index(int(last.index[-1])), float(last.iloc[-1]), short, color))
            else:
                missing.add(label)
        ax.axhline(0, color=INK_SOFT, linewidth=1, linestyle=(0, (4, 3)))
        ax.set_xticks(range(len(NIGHT_HOURS)))
        ax.set_xticklabels([HOUR_LABEL[h] for h in NIGHT_HOURS], fontsize=9, color=INK)
        ax.set_xlim(-0.3, len(NIGHT_HOURS) + 1.9)
        ax.set_ylim(lo - pad, hi + pad)
        ax.set_title(f"{app.capitalize()} compared with yellow cab", fontsize=10.5, color=INK, loc="left")
        end_labels(ax, ends, (hi + pad) - (lo - pad))
    axes[0].set_ylabel("App price minus cab price, dollars", color=INK_SOFT, fontsize=9)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, frameon=False, fontsize=9, bbox_to_anchor=(0.5, 0.045))
    notes = []
    if thin_seen:
        notes.append(f"Hollow dots: fewer than {MIN_CELLS} comparable route cells, read with care.")
    for label in sorted(missing):
        notes.append(f"{label}: no hour has a route with 5 or more cab and app trips, so nothing is drawn.")
    fig.text(0.01, 0.012, "  ".join(notes), fontsize=8, color=INK_SOFT)
    fig.suptitle(title, x=0.01, ha="left", fontsize=11.5, color=INK)
    fig.text(0.01, 0.905, f"Rider cost without tip, distance adjusted, by hour of pickup, {span}. "
             "Above 0 the cab is cheaper, below 0 the app is cheaper.",
             fontsize=8.5, color=INK_SOFT)
    fig.tight_layout(rect=(0, 0.1, 1, 0.9))
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


def cab_share_chart(share: pd.DataFrame, path: Path):
    d = share[share["night_type"] == "fri_sat"].sort_values("cab_share")
    fig, ax = plt.subplots(figsize=(8.5, max(3.2, 0.34 * len(d) + 1.4)), facecolor="white")
    style(ax)
    ax.yaxis.grid(False)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.barh(d["zone_name"], d["cab_share"] * 100, color=BLUE, height=0.62)
    for y, v in enumerate(d["cab_share"] * 100):
        ax.text(v + 0.3, y, f"{v:.1f}%", va="center", fontsize=8.5, color=INK)
    ax.set_xlabel("Cab share of all trips, Fri/Sat nights, 10 pm to 5 am", color=INK_SOFT, fontsize=9)
    ax.set_title("How often is a cab even an option in each nightlife zone?", fontsize=10.5, color=INK, loc="left")
    ax.tick_params(axis="y", labelsize=8.5, colors=INK)
    fig.tight_layout()
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


# ------------------------------------------------------------------ main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--quarters", nargs="+", default=None, help="default: the last 4 quarters available")
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    args = ap.parse_args()
    data = Path(args.data_dir)
    available = quarters_available(data)
    if not available:
        raise SystemExit(f"No gold/route_hour_prices under {data}")
    quarters = args.quarters or available[-4:]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    zones = pd.read_parquet(data / "gold/nightlife_zones")
    zone_group = zones.set_index("zone_id")["zone_group"]
    prices = read_gold(data, "route_hour_prices", quarters,
                       ["pu_zone", "do_zone", "night_type", "hour", "mode", "trips", "cost_p50", "cost_p90", "miles_p50"])
    totals_zone = read_gold(data, "pickup_hour_totals", quarters, ["pu_zone", "night_type", "hour", "mode", "trips"])
    totals_zone["group"] = totals_zone["pu_zone"].map(zone_group)
    totals = totals_zone[totals_zone["group"].isin(["nightlife", "quieter"])].groupby(
        ["group", "night_type", "hour", "mode"], as_index=False)["trips"].sum()

    cells = build_cells(prices, zone_group)
    summary = summarize(cells, totals)
    matched = matched_night_vs_week(cells)
    share = cab_share_by_zone(totals_zone.groupby(["pu_zone", "night_type", "hour", "mode"], as_index=False)["trips"].sum(), zones)

    summary.to_csv(out / "q2_gap_by_hour.csv", index=False)
    matched.to_csv(out / "q2_matched_fri_sat_vs_weeknight.csv", index=False)
    share.to_csv(out / "q2_cab_share_by_zone.csv", index=False)
    gap_chart(summary, "gap_p50_adj", "When is the cab cheaper? Median fare gap by hour", out / "q2_gap_p50.png", quarters)
    gap_chart(summary, "gap_p90_adj", "When is the cab cheaper? Gap in the pricey fares (90th percentile)", out / "q2_gap_p90.png", quarters)
    cab_share_chart(share, out / "q2_cab_share_by_zone.png")

    print(f"Quarters: {', '.join(quarters)}   cells compared: {len(cells):,}")
    for app in ("uber", "lyft"):
        d = summary[(summary["app"] == app) & (summary["group"] == "nightlife") & (summary["night_type"] == "fri_sat")]
        cheaper = d[d["gap_p50_adj"] > 0]["hour"].tolist()
        cov = d["coverage_app"].mean()
        print(f"{app}: on Fri/Sat nights in nightlife zones the cab is cheaper at the median in "
              f"{len(cheaper)} of {len(d)} hours {sorted(cheaper, key=NIGHT_HOURS.index)}; "
              f"{cov:.0%} of app trips are in comparable cells")
    none = share[(share["night_type"] == "fri_sat") & share["no_cab_to_compare"]]["zone_name"].tolist()
    print(f"Nightlife zones with almost no cabs on Fri/Sat nights: {none or 'none'}")
    print(f"Wrote tables and charts to {out}")


if __name__ == "__main__":
    main()
