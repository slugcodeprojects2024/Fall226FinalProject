"""Reads Part A's tables and builds the training and test frames (Part B).

Tables are Parquet folders partitioned by year_month or year_quarter, as in
contracts/README.md. The partition column is not read from the files; this
module adds it from the folder name.
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from model_def import KINDS, NIGHT_HOURS, NIGHT_NAME, night_code, to_local_naive

SILVER_COLUMNS = [
    "mode", "request_ts", "pickup_ts", "pu_zone", "pu_zone_group", "do_zone", "hour",
    "duration_min", "wait_min", "rider_cost_ex_tip", "wav_request", "shared",
]
FRAC_OF_MONTH_FOR_TEST_WHEN_NO_TEST_QUARTER = 0.2


def month_to_quarter(month: str) -> str:
    year, m = month.split("-")
    return f"{year}-Q{(int(m) - 1) // 3 + 1}"


def partitions(data_dir: Path, table: str, key: str) -> list[str]:
    folder = Path(data_dir) / table
    if not folder.exists():
        return []
    return sorted(p.name.split("=", 1)[1] for p in folder.glob(f"{key}=*") if p.is_dir())


def read_partition(data_dir: Path, table: str, key: str, value: str, columns=None) -> pd.DataFrame:
    df = pq.read_table(Path(data_dir) / table / f"{key}={value}", columns=columns).to_pandas()
    df[key] = value
    for flag in ("shared", "wav_request", "wav_match"):
        if flag in df.columns:
            df[flag] = df[flag].fillna(False).astype(bool)
    return df


def read_gold_quarter(data_dir: Path, table: str, quarter: str) -> pd.DataFrame:
    return read_partition(data_dir, f"gold/{table}", "year_quarter", quarter)


def load_zone_table(data_dir: Path) -> pd.DataFrame:
    path = Path(data_dir) / "ml" / "zone_features.parquet"
    if not path.exists():
        raise SystemExit(f"{path} not found. Run: python ml/zone_features.py --data-dir {data_dir}")
    return pd.read_parquet(path).set_index("zone_id")


# ------------------------------------------------------------ frames per model

def kind_mask(df: pd.DataFrame, kind: str) -> pd.Series:
    """Which trips a model learns from."""
    ok = df["rider_cost_ex_tip"].notna() if kind.startswith("fare") else df[KINDS[kind]["target"]].notna()
    if kind == "fare_yellow":
        return ok & (df["mode"] == "yellow") & (df["rider_cost_ex_tip"] > 0)
    if kind == "fare_rideshare":
        return ok & df["mode"].isin(["uber", "lyft"]) & ~df["shared"] & (df["rider_cost_ex_tip"] > 0)
    if kind == "duration":
        return ok & ~df["shared"] & (df["duration_min"] > 0)
    if kind == "wait_rideshare":
        # No wheelchair requests: /predict has no wheelchair input, and Lyft's
        # wheelchair request times are unreliable (PLAN.md, wait-time check).
        return ok & df["mode"].isin(["uber", "lyft"]) & ~df["shared"] & ~df["wav_request"] & df["request_ts"].notna()
    raise ValueError(kind)


def prepare(df: pd.DataFrame, kind: str, is_slice: bool) -> pd.DataFrame:
    """Keep the trips the model uses, with the columns the feature builder wants.
    `slice` marks trips that start in a nightlife zone between 10 pm and 5 am."""
    spec = KINDS[kind]
    d = df.loc[kind_mask(df, kind)]
    ts = d["request_ts"] if spec["time"] == "request" else d["pickup_ts"]
    out = pd.DataFrame({
        "ts": ts.to_numpy(), "pu_zone": d["pu_zone"].to_numpy(), "do_zone": d["do_zone"].to_numpy(),
        "mode": d["mode"].to_numpy(), "y": d[spec["target"]].to_numpy(dtype="float64"),
        "slice": (d["pu_zone_group"].eq("nightlife") & d["hour"].isin(NIGHT_HOURS)).to_numpy()
        if not is_slice else True,
    })
    needed = ["ts", "y", "pu_zone"] + (["do_zone"] if spec["route"] else [])
    return out.dropna(subset=needed).reset_index(drop=True)


def add_lookup_keys(frame: pd.DataFrame) -> pd.DataFrame:
    """night_type and hour from the same timestamp the model uses, so the lookup
    baseline and the model are asked the same question."""
    ts = to_local_naive(frame["ts"].to_numpy())
    frame = frame.copy()
    frame["bl_night"] = pd.Series(night_code(ts)).map(NIGHT_NAME).to_numpy()
    frame["bl_hour"] = ts.dt.hour.to_numpy()
    return frame


def load_frames(data_dir, kind, test_quarter, night_frac, max_rows, eval_night_cap, seed):
    """Returns a dict:
        pool          training-style rows for every month: the 2% sample without
                      its late-night nightlife trips, plus a night_frac share of
                      silver/night_trips (all of those trips). Capped per month.
        eval_overall  the random 2% sample rows of the test period, as drawn
        eval_night    late-night nightlife trips of the test period
        split         description of how train and test were separated
    Without any month in test_quarter (for example when only June 2024 is
    processed), the last 20% of days of the latest month are held out instead.
    """
    data_dir = Path(data_dir)
    months = partitions(data_dir, "silver/trips_sample", "year_month")
    if not months:
        raise SystemExit(f"No months under {data_dir}/silver/trips_sample. Ask Rahil for the outputs.")
    night_months = set(partitions(data_dir, "silver/night_trips", "year_month"))
    test_months = [m for m in months if month_to_quarter(m) == test_quarter]
    rng = np.random.default_rng(seed)
    cap_per_month = max(1, max_rows // len(months))

    pool, eval_overall, eval_night = [], [], []
    for m in months:
        in_test = m in test_months
        is_last = m == months[-1]
        sample = prepare(read_partition(data_dir, "silver/trips_sample", "year_month", m, SILVER_COLUMNS), kind, False)
        parts = [sample[~sample["slice"]]]
        if in_test or (not test_months and is_last):
            eval_overall.append(sample.assign(month=m))
        if m in night_months:
            night = prepare(read_partition(data_dir, "silver/night_trips", "year_month", m, SILVER_COLUMNS), kind, True)
            if in_test or (not test_months and is_last):
                keep = rng.random(len(night)) < min(1.0, eval_night_cap / max(1, len(night)))
                eval_night.append(night[keep].assign(month=m))
            parts.append(night[rng.random(len(night)) < night_frac])
        month_pool = pd.concat(parts, ignore_index=True)
        if len(month_pool) > cap_per_month:
            month_pool = month_pool.sample(cap_per_month, random_state=seed)
        pool.append(month_pool.assign(month=m))

    pool = pd.concat(pool, ignore_index=True)
    eval_overall = pd.concat(eval_overall, ignore_index=True)
    eval_night = pd.concat(eval_night, ignore_index=True) if eval_night else eval_overall.iloc[0:0]

    if test_months:
        split = {"mode": "test_quarter", "test_quarter": test_quarter, "test_months": test_months, "cut_date": None}
        pool["is_test"] = pool["month"].isin(test_months)
    else:
        last = months[-1]
        dates = np.sort(to_local_naive(eval_overall["ts"].to_numpy()).dt.normalize().unique())
        # eval_overall holds the whole last month here, so its dates give the cut.
        cut = pd.Timestamp(dates[int(len(dates) * (1 - FRAC_OF_MONTH_FOR_TEST_WHEN_NO_TEST_QUARTER))])
        split = {"mode": "day_holdout", "test_quarter": None, "test_months": [last], "cut_date": str(cut.date())}
        pool_ts = to_local_naive(pool["ts"].to_numpy())
        pool["is_test"] = ((pool["month"] == last).to_numpy() & (pool_ts >= cut).to_numpy())
        for name in ("eval_overall", "eval_night"):
            frame = eval_overall if name == "eval_overall" else eval_night
            keep = (to_local_naive(frame["ts"].to_numpy()) >= cut).to_numpy()
            if name == "eval_overall":
                eval_overall = frame[keep].reset_index(drop=True)
            else:
                eval_night = frame[keep].reset_index(drop=True)
    return {"pool": pool, "eval_overall": eval_overall, "eval_night": eval_night, "split": split}
