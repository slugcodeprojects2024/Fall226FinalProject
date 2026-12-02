#!/usr/bin/env python
"""Makes a small FAKE dataset in the exact shape of Part A's tables, so Part B's
code can be run end to end before the real outputs arrive.

    python ml/tests/make_fixture.py --out data/fake
    python ml/zone_features.py ...   (not needed: the fake zone table is written too)
    python ml/train.py --data-dir data/fake --fast

The numbers are invented. They plant a few patterns on purpose, so the code can
be checked against something it should find:
  * app fares jump on Friday and Saturday nights from nightlife zones, while
    cab fares do not (so Q2 should show the cab as cheaper there)
  * waits are longer late at night in nightlife zones
  * prices drift up over time
Never put numbers from this folder in the report.
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

NIGHT_HOURS = [22, 23, 0, 1, 2, 3, 4]
N_ZONES = 40
NIGHTLIFE = list(range(1, 7))
QUIETER = list(range(7, 23))
BOROUGH_NAMES = ["Manhattan", "Brooklyn", "Queens", "Bronx", "Staten Island"]
T0 = pd.Timestamp("2024-01-01")


def quarter_of(month: str) -> str:
    y, m = month.split("-")
    return f"{y}-Q{(int(m) - 1) // 3 + 1}"


def night_type(ts: pd.Series) -> pd.Series:
    shifted = ts - pd.Timedelta(hours=6)
    kind = np.where(shifted.dt.hour < 12, "day", np.where(shifted.dt.day_of_week.isin([4, 5]), "fri_sat", "weeknight"))
    return pd.Series(kind, index=ts.index)


def make_zones(rng):
    ids = np.arange(1, N_ZONES + 1)
    group = np.where(np.isin(ids, NIGHTLIFE), "nightlife", np.where(np.isin(ids, QUIETER), "quieter", "neither"))
    return pd.DataFrame({
        "zone_id": ids, "zone_name": [f"Fake zone {i}" for i in ids],
        "x": rng.uniform(0, 10, N_ZONES), "y": rng.uniform(0, 14, N_ZONES),
        "borough": rng.integers(0, 5, N_ZONES), "zone_group": group,
    })


def make_month(month: str, n: int, zones: pd.DataFrame, rng) -> pd.DataFrame:
    zone_weight = zones["zone_group"].map({"nightlife": 6.0, "neither": 2.0, "quieter": 1.0}).to_numpy()
    zone_weight = zone_weight / zone_weight.sum()
    pu = rng.choice(zones["zone_id"].to_numpy(), n, p=zone_weight)
    do = rng.choice(zones["zone_id"].to_numpy(), n)
    group = zones.set_index("zone_id")["zone_group"].reindex(pu).to_numpy()
    start = pd.Timestamp(month + "-01")
    seconds = (start + pd.offsets.MonthEnd(0) + pd.Timedelta(days=1) - start).total_seconds()
    pickup = start + pd.to_timedelta(rng.uniform(0, seconds, n), unit="s")
    pickup = pd.Series(pickup).dt.floor("s")
    # nightlife zones get far more late-night trips than other zones
    late_share = np.where(group == "nightlife", 0.35, 0.05)
    make_late = rng.random(n) < late_share
    late_hour = rng.choice(NIGHT_HOURS, n)
    pickup = pickup.where(~make_late, pickup.dt.normalize() + pd.to_timedelta(late_hour, unit="h")
                          + pd.to_timedelta(rng.integers(0, 3600, n), unit="s"))
    pickup = pickup.astype("datetime64[us]")

    mode = rng.choice(["uber", "lyft", "yellow"], n, p=[0.62, 0.22, 0.16])
    zi = zones.set_index("zone_id")
    dist = np.hypot(zi["x"].reindex(pu).to_numpy() - zi["x"].reindex(do).to_numpy(),
                    zi["y"].reindex(pu).to_numpy() - zi["y"].reindex(do).to_numpy())
    miles = np.maximum(0.3, dist * 1.25 + 0.4 + rng.normal(0, 0.4, n))
    hour = pickup.dt.hour.to_numpy()
    is_late = np.isin(hour, NIGHT_HOURS)
    ntype = night_type(pickup).to_numpy()
    duration = np.maximum(1.0, miles * 4.0 + 5 + rng.normal(0, 3, n)) * np.where(is_late, 0.85, 1.0)

    t = ((pickup - T0).dt.total_seconds() / (86400 * 30.4375)).to_numpy()
    hot = (group == "nightlife") & is_late
    surge = np.where(hot & (ntype == "fri_sat"), 1.35 + 0.3 * rng.random(n),
                     np.where(hot & (ntype == "weeknight"), 1.10, 1.0 + 0.05 * rng.random(n)))
    base = (2.6 + 1.5 * miles + 0.28 * duration) * (1 + 0.004 * t) * surge
    yellow_cost = (4.5 + 2.8 * miles + 0.35 * duration) * (1 + 0.002 * t) + rng.normal(0, 1.2, n)
    app_cost = base * 1.115 + 0.75 + rng.normal(0, 0.5, n)
    is_yellow = mode == "yellow"

    wait = rng.gamma(2.0, 1.6, n) + np.where(hot, 2.5, 0.0)
    wav = (~is_yellow) & (rng.random(n) < 0.01)
    wait = wait + np.where(wav, 3.0, 0.0)
    boarding = 0.6 + rng.exponential(0.4, n) + np.where(wav, 1.5, 0.0)
    shared = (~is_yellow) & (rng.random(n) < 0.03)
    lyft_wav_bad = wav & (mode == "lyft") & (rng.random(n) < 0.57)

    wait_min = np.where(is_yellow | lyft_wav_bad, np.nan, wait)
    request_ts = pickup - pd.to_timedelta(np.where(np.isnan(wait_min), 0, wait_min), unit="m")
    on_scene = pickup - pd.to_timedelta(boarding, unit="m")
    has_request = ~(is_yellow | lyft_wav_bad)
    out = pd.DataFrame({
        "mode": mode,
        "request_ts": request_ts.where(has_request, pd.NaT).astype("datetime64[us]"),
        "on_scene_ts": on_scene.where(has_request, pd.NaT).astype("datetime64[us]"),
        "pickup_ts": pickup,
        "dropoff_ts": (pickup + pd.to_timedelta(duration, unit="m")).astype("datetime64[us]"),
        "pu_zone": pu.astype("int32"),
        "pu_zone_group": group,
        "do_zone": do.astype("int32"),
        "night_type": ntype,
        "hour": hour.astype("int32"),
        "miles": miles,
        "duration_min": duration,
        "wait_min": wait_min,
        "arrival_min": np.where(np.isnan(wait_min), np.nan, np.maximum(0, wait_min - boarding)),
        "boarding_min": np.where(np.isnan(wait_min), np.nan, boarding),
        "base_passenger_fare": np.where(is_yellow, np.nan, base),
        "rider_cost_ex_tip": np.where(is_yellow, yellow_cost, app_cost),
        "tip": np.where(rng.random(n) < 0.5, rng.uniform(0, 6, n), 0.0),
        "driver_pay": np.where(is_yellow, np.nan, 0.72 * base + rng.normal(0, 0.6, n)),
        "wav_request": wav,
        "wav_match": wav & (rng.random(n) < 0.92),
        "shared": shared,
    })
    out["request_hour"] = out["request_ts"].dt.hour
    out["request_night"] = night_type(out["request_ts"].fillna(out["pickup_ts"]))
    out["year_month"] = month
    return out


def write_partitioned(df: pd.DataFrame, root: Path, key: str):
    for value, part in df.groupby(key):
        folder = root / f"{key}={value}"
        folder.mkdir(parents=True, exist_ok=True)
        part.drop(columns=key).to_parquet(folder / "part-0.parquet", index=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="data/fake")
    ap.add_argument("--months", nargs="+",
                    default=[f"2026-{m:02d}" for m in range(1, 10)])
    ap.add_argument("--trips-per-month", type=int, default=120_000)
    ap.add_argument("--sample-frac", type=float, default=0.25, help="the real sample is 2%%, too thin for a fake")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    out = Path(args.out)
    rng = np.random.default_rng(args.seed)
    zones = make_zones(rng)
    population = pd.concat([make_month(m, args.trips_per_month, zones, rng) for m in args.months], ignore_index=True)
    population["year_quarter"] = population["year_month"].map(quarter_of)

    silver_cols = [c for c in population.columns if c not in ("request_hour", "request_night", "year_quarter")]
    sample = population.sample(frac=args.sample_frac, random_state=1)[silver_cols]
    night = population[(population["pu_zone_group"] == "nightlife") & population["hour"].isin(NIGHT_HOURS)][silver_cols]
    write_partitioned(sample, out / "silver/trips_sample", "year_month")
    write_partitioned(night, out / "silver/night_trips", "year_month")

    # gold tables from ALL fake trips, like Part A's
    keys = ["pu_zone", "do_zone", "night_type", "hour", "mode", "year_quarter"]
    grouped = population.groupby(keys)
    prices = grouped.agg(
        trips=("mode", "size"),
        cost_p10=("rider_cost_ex_tip", lambda s: s.quantile(0.1)),
        cost_p50=("rider_cost_ex_tip", "median"),
        cost_p90=("rider_cost_ex_tip", lambda s: s.quantile(0.9)),
        fare_p50=("base_passenger_fare", "median"), driver_pay_p50=("driver_pay", "median"),
        miles_p50=("miles", "median"), duration_p50=("duration_min", "median"),
    ).reset_index()
    prices = prices[prices["trips"] >= 5]
    write_partitioned(prices, out / "gold/route_hour_prices", "year_quarter")

    totals = population.groupby(["pu_zone", "night_type", "hour", "mode", "year_quarter"]).size().rename("trips").reset_index()
    write_partitioned(totals, out / "gold/pickup_hour_totals", "year_quarter")

    waits_src = population[population["mode"].isin(["uber", "lyft"]) & population["wait_min"].notna()
                           & ~((population["mode"] == "lyft") & population["wav_request"])]
    waits = waits_src.groupby(["pu_zone", "request_night", "request_hour", "mode", "wav_request", "year_quarter"]).agg(
        trips=("mode", "size"), wait_p50=("wait_min", "median"), wait_p90=("wait_min", lambda s: s.quantile(0.9)),
        arrival_p50=("arrival_min", "median"), boarding_p50=("boarding_min", "median"),
        wav_match_rate=("wav_match", "mean"),
    ).reset_index().rename(columns={"request_night": "night_type"})
    waits["request_hour"] = waits["request_hour"].astype("int32")
    write_partitioned(waits, out / "gold/zone_hour_waits", "year_quarter")

    nightlife_zones = pd.DataFrame({
        "zone_id": zones["zone_id"], "zone_name": zones["zone_name"],
        "borough": zones["borough"].map(dict(enumerate(BOROUGH_NAMES))),
        "on_premises_licenses": np.where(zones["zone_group"] == "nightlife", 200, 10),
        "late_weekend_share": np.where(zones["zone_group"] == "nightlife", 0.12, 0.04),
        "zone_group": zones["zone_group"],
    })
    (out / "gold/nightlife_zones").mkdir(parents=True, exist_ok=True)
    nightlife_zones.to_parquet(out / "gold/nightlife_zones/part-0.parquet", index=False)

    (out / "ml").mkdir(parents=True, exist_ok=True)
    zones.assign(group=zones["zone_group"].map({"quieter": 0, "neither": 1, "nightlife": 2}))[
        ["zone_id", "zone_name", "x", "y", "borough", "group"]].to_parquet(out / "ml/zone_features.parquet", index=False)
    print(f"Wrote fake data to {out}: {len(sample):,} sample rows, {len(night):,} night rows, "
          f"{len(prices):,} price cells over months {args.months[0]} to {args.months[-1]}")


if __name__ == "__main__":
    main()
