#!/usr/bin/env python
"""Q3: when the fare is above normal at night, how much of the extra reaches the driver?

    python insights/q3_driver_share/q3_driver_share.py --data-dir data

Method, as in PLAN.md:
  * Base fare only (base_passenger_fare), not the rider's total with taxes, tolls and fees.
  * Normal fare = the route's median base fare at the same hour, on the same kind of night, in the
    same quarter: fare_p50 in gold/route_hour_prices, which Part A computes from all trips. The 2%
    sample only supplies individual trips, never the baseline.
  * Premium = base fare minus normal fare.
  * Pass-through = dollars of driver pay per extra dollar of premium, from a regression of driver
    pay on the premium, trip miles, trip minutes, the route's normal fare and a quarter effect (pay
    rates change over time), run separately for each platform, group and pickup hour. The normal
    fare is a control so that cheap and pricey routes are not mixed up with the premium itself.
  * Groups: nightlife zones on Fri/Sat nights and on weeknights (silver/night_trips), and quieter
    zones on Fri/Sat nights (silver/trips_sample). Hours 10 pm to 4 am. Shared rides are excluded.
  * Every platform, group and hour needs at least --min-trips trips, the same for all groups, or the
    cell is hidden.

The regression is solved from running sums (X'X and X'y), month by month, so the 47 million trip
night_trips table never has to fit in memory. Standard errors are the classical ones.
"""

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

NIGHT_HOURS = [22, 23, 0, 1, 2, 3, 4]
HOUR_LABEL = {22: "10 pm", 23: "11 pm", 0: "12 am", 1: "1 am", 2: "2 am", 3: "3 am", 4: "4 am"}
APPS = ["uber", "lyft"]
GROUPS = {
    "nightlife_fri_sat": ("Nightlife zones, Fri/Sat nights", "Nightlife Fri/Sat", "#257de0"),
    "nightlife_weeknight": ("Nightlife zones, Sun to Thu nights", "Nightlife Sun to Thu", "#f47230"),
    "quieter_fri_sat": ("Quieter zones, Fri/Sat nights", "Quieter Fri/Sat", "#00b894"),
}
INK, INK_SOFT, GRID = "#191919", "#666666", "#e6e6e6"
COLUMNS = ["mode", "pu_zone", "pu_zone_group", "do_zone", "night_type", "hour", "miles", "duration_min",
           "base_passenger_fare", "driver_pay", "shared"]


def partitions(folder: Path, key: str) -> list[str]:
    return sorted(p.name.split("=", 1)[1] for p in folder.glob(f"{key}=*") if p.is_dir())


def quarter_of(month: str) -> str:
    return f"{month[:4]}-Q{(int(month[5:]) - 1) // 3 + 1}"


def read_month(data: Path, table: str, month: str) -> pd.DataFrame:
    df = pq.read_table(data / "silver" / table / f"year_month={month}", columns=COLUMNS).to_pandas()
    df["shared"] = df["shared"].fillna(False).astype(bool)
    return df


def month_trips(data: Path, month: str) -> pd.DataFrame:
    """Trips of one month with a `group` column, ready for the regression."""
    parts = []
    night = read_month(data, "night_trips", month)
    night = night[night["night_type"].isin(["fri_sat", "weeknight"])]
    night = night.assign(group="nightlife_" + night["night_type"])
    parts.append(night)
    sample = read_month(data, "trips_sample", month)
    quiet = sample[(sample["pu_zone_group"] == "quieter") & (sample["night_type"] == "fri_sat")]
    parts.append(quiet.assign(group="quieter_fri_sat"))
    df = pd.concat(parts, ignore_index=True)
    ok = (df["mode"].isin(APPS) & ~df["shared"] & df["hour"].isin(NIGHT_HOURS) & (df["base_passenger_fare"] > 0)
          & df["driver_pay"].notna() & (df["driver_pay"] > 0) & (df["miles"] > 0) & (df["duration_min"] > 0))
    return df[ok]


def normal_fares(data: Path, quarter: str) -> pd.DataFrame:
    prices = pq.read_table(data / "gold" / "route_hour_prices" / f"year_quarter={quarter}",
                           columns=["pu_zone", "do_zone", "night_type", "hour", "mode", "fare_p50"]).to_pandas()
    return prices[prices["mode"].isin(APPS) & prices["fare_p50"].notna()]


class Accumulator:
    """Running sums for one regression: driver_pay ~ premium + miles + minutes + normal fare + quarter effects."""

    def __init__(self, quarters: list[str]):
        self.quarters = quarters
        self.k = 4 + len(quarters)
        self.xtx = np.zeros((self.k, self.k))
        self.xty = np.zeros(self.k)
        self.yty = 0.0
        self.n = 0
        self.pay = self.fare = self.premium = 0.0
        self.positive = 0
        self.eligible = 0

    def add(self, g: pd.DataFrame, quarter: str, eligible: int):
        x = np.zeros((len(g), self.k))
        x[:, 0] = g["premium"].to_numpy()
        x[:, 1] = g["miles"].to_numpy()
        x[:, 2] = g["duration_min"].to_numpy()
        x[:, 3] = g["fare_p50"].to_numpy()
        x[:, 4 + self.quarters.index(quarter)] = 1.0
        y = g["driver_pay"].to_numpy()
        self.xtx += x.T @ x
        self.xty += x.T @ y
        self.yty += float(y @ y)
        self.n += len(g)
        self.pay += float(y.sum())
        self.fare += float(g["base_passenger_fare"].sum())
        self.premium += float(x[:, 0].sum())
        self.positive += int((x[:, 0] > 0).sum())
        self.eligible += eligible

    def solve(self) -> dict:
        used = np.diag(self.xtx) > 0
        xtx, xty = self.xtx[np.ix_(used, used)], self.xty[used]
        beta = np.linalg.solve(xtx, xty)
        ssr = max(self.yty - beta @ xty, 0.0)
        dof = max(self.n - used.sum(), 1)
        cov = (ssr / dof) * np.linalg.inv(xtx)
        return {"pass_through": float(beta[0]), "se": float(np.sqrt(cov[0, 0])),
                "per_mile": float(beta[1]), "per_minute": float(beta[2])}


def run(data: Path, min_trips: int) -> pd.DataFrame:
    months = sorted(set(partitions(data / "silver/trips_sample", "year_month"))
                    & set(partitions(data / "silver/night_trips", "year_month")))
    if not months:
        raise SystemExit(f"No months found in both silver/trips_sample and silver/night_trips under {data}")
    quarters = sorted({quarter_of(m) for m in months})
    acc: dict[tuple, Accumulator] = {}
    for month in months:
        quarter = quarter_of(month)
        trips = month_trips(data, month)
        fares = normal_fares(data, quarter)
        keys = ["pu_zone", "do_zone", "night_type", "hour", "mode"]
        eligible = trips.groupby(["mode", "group", "hour"]).size()
        joined = trips.merge(fares, on=keys, how="inner")
        joined["premium"] = joined["base_passenger_fare"] - joined["fare_p50"]
        for (mode, group, hour), g in joined.groupby(["mode", "group", "hour"]):
            a = acc.setdefault((mode, group, int(hour)), Accumulator(quarters))
            a.add(g, quarter, int(eligible.get((mode, group, hour), 0)))
        print(f"{month}: {len(trips):,} trips, {len(joined):,} with a normal fare", flush=True)

    rows = []
    for (mode, group, hour), a in sorted(acc.items()):
        hidden = a.n < min_trips
        res = a.solve() if not hidden else {"pass_through": np.nan, "se": np.nan, "per_mile": np.nan, "per_minute": np.nan}
        rows.append({
            "platform": mode, "group": group, "hour": hour, "trips": a.n, "hidden_too_few_trips": hidden,
            **res, "ci95_low": res["pass_through"] - 1.96 * res["se"], "ci95_high": res["pass_through"] + 1.96 * res["se"],
            "avg_driver_share_of_base_fare": a.pay / a.fare if a.fare else np.nan,
            "mean_premium": a.premium / a.n if a.n else np.nan,
            "share_trips_above_normal": a.positive / a.n if a.n else np.nan,
            "share_with_normal_fare": a.n / a.eligible if a.eligible else np.nan,
        })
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


def chart(res: pd.DataFrame, column: str, title: str, subtitle: str, ylabel: str, path: Path, band: bool, zero_line: bool):
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8), sharey=True, facecolor="white")
    vals = pd.concat([res[column], res["ci95_low"], res["ci95_high"]]).dropna() if band else res[column].dropna()
    lo, hi = (vals.min(), vals.max()) if len(vals) else (0.0, 1.0)
    if zero_line:
        lo, hi = min(lo, 0.0), max(hi, 0.0)
    pad = max(0.05 * (hi - lo), 0.02)
    hollow = False
    for ax, app in zip(axes, APPS):
        style(ax)
        ends = []
        for group, (label, short, color) in GROUPS.items():
            d = res[(res["platform"] == app) & (res["group"] == group)].set_index("hour").reindex(NIGHT_HOURS)
            y = d[column].to_numpy(dtype=float)
            ax.plot(range(len(NIGHT_HOURS)), y, color=color, linewidth=1.8, label=label)
            if band:
                ax.fill_between(range(len(NIGHT_HOURS)), d["ci95_low"].to_numpy(dtype=float),
                                d["ci95_high"].to_numpy(dtype=float), color=color, alpha=0.12, linewidth=0)
            for i, yy in enumerate(y):
                if not np.isnan(yy):
                    ax.plot(i, yy, "o", markersize=6.5, color=color, markeredgecolor="white", markeredgewidth=1.2, zorder=3)
            valid = d[column].dropna()
            if len(valid):
                ends.append((NIGHT_HOURS.index(int(valid.index[-1])), float(valid.iloc[-1]), short))
        placed = []
        for x, yv, short in sorted(ends, key=lambda e: e[1]):
            pos = max(yv, placed[-1] + (hi - lo + 2 * pad) * 0.07) if placed else yv
            placed.append(pos)
            ax.annotate(short, xy=(x, yv), xytext=(x + 0.25, pos), fontsize=8.5, color=INK, va="center", annotation_clip=False)
        if zero_line:
            ax.axhline(0, color=INK_SOFT, linewidth=1, linestyle=(0, (4, 3)))
        ax.set_xticks(range(len(NIGHT_HOURS)))
        ax.set_xticklabels([HOUR_LABEL[h] for h in NIGHT_HOURS], fontsize=9, color=INK)
        ax.set_xlim(-0.3, len(NIGHT_HOURS) + 1.9)
        ax.set_ylim(lo - pad, hi + pad)
        ax.set_title(app.capitalize(), fontsize=10.5, color=INK, loc="left")
    axes[0].set_ylabel(ylabel, color=INK_SOFT, fontsize=9)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, frameon=False, fontsize=9, bbox_to_anchor=(0.5, 0.045))
    hidden = res[res["hidden_too_few_trips"]]
    note = f"Cells with too few trips are not drawn ({len(hidden)} hidden)." if len(hidden) else ""
    fig.text(0.01, 0.012, note, fontsize=8, color=INK_SOFT)
    fig.suptitle(title, x=0.01, ha="left", fontsize=11.5, color=INK)
    fig.text(0.01, 0.905, subtitle, fontsize=8.5, color=INK_SOFT)
    fig.tight_layout(rect=(0, 0.1, 1, 0.9))
    fig.savefig(path, dpi=160, facecolor="white")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    ap.add_argument("--min-trips", type=int, default=1000, help="hide a platform, group and hour with fewer trips")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    res = run(Path(args.data_dir), args.min_trips)
    res.to_csv(out / "q3_pass_through.csv", index=False)
    chart(res, "pass_through", "How much of an above-normal fare reaches the driver?",
          "Extra driver pay per extra dollar of base fare above normal, holding miles and minutes fixed. "
          "Shaded band: 95% interval.",
          "Driver pay per extra $1 of fare premium", out / "q3_pass_through.png", band=True, zero_line=True)
    chart(res, "avg_driver_share_of_base_fare", "What share of the base fare goes to the driver, on average?",
          "Driver pay divided by base fare, all trips in the group and hour. Compare with the pass-through chart.",
          "Driver pay as a share of base fare", out / "q3_driver_share.png", band=False, zero_line=False)

    shown = res[~res["hidden_too_few_trips"]]
    for app in APPS:
        line = []
        for group, (label, short, _) in GROUPS.items():
            d = shown[(shown["platform"] == app) & (shown["group"] == group)]
            if len(d):
                w = d["trips"]
                line.append(f"{short} {np.average(d['pass_through'], weights=w):.2f} "
                            f"(avg share {np.average(d['avg_driver_share_of_base_fare'], weights=w):.2f})")
        print(f"{app}: pass-through, weighted over hours: " + "; ".join(line))
    print(f"Wrote tables and charts to {out}")


if __name__ == "__main__":
    main()
