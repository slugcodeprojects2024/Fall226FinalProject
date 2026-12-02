"""The lookup baseline the models are compared against (Part B).

It answers "what did this route cost at this hour on this kind of night?" from
Part A's gold tables, falling back to coarser groups when a cell is missing.
It reads only gold quarters up to the training cutoff. The gold tables are
computed from all trips, so a later quarter would contain the test trips.

Coarser levels average the finer cells' medians weighted by trip count. That is
an approximation, fine for a baseline, and it is not what Q2 does.
"""

from pathlib import Path

import numpy as np
import pandas as pd

from data_prep import partitions, read_gold_quarter

# keys name columns in the gold table; the test frame uses the same names (see key_map)
PRICE_LEVELS = [
    ["mode", "pu_zone", "do_zone", "night_type", "hour"],
    ["mode", "pu_zone", "do_zone", "night_type"],
    ["mode", "pu_zone", "night_type", "hour"],
    ["mode", "night_type", "hour"],
    ["mode"],
]
DURATION_LEVELS = [
    ["pu_zone", "do_zone", "night_type", "hour"],
    ["pu_zone", "do_zone", "night_type"],
    ["pu_zone", "night_type", "hour"],
    ["night_type", "hour"],
    ["_all"],
]
WAIT_LEVELS = [
    ["mode", "pu_zone", "night_type", "hour"],
    ["mode", "night_type", "hour"],
    ["mode"],
]

KIND_SETUP = {
    "fare_yellow": ("route_hour_prices", PRICE_LEVELS, ["cost_p10", "cost_p50", "cost_p90"]),
    "fare_rideshare": ("route_hour_prices", PRICE_LEVELS, ["cost_p10", "cost_p50", "cost_p90"]),
    "duration": ("route_hour_prices", DURATION_LEVELS, ["duration_p50"]),
    "wait_rideshare": ("zone_hour_waits", WAIT_LEVELS, ["wait_p50", "wait_p90"]),
}


def weighted_table(df: pd.DataFrame, keys: list[str], values: list[str], weight: str) -> pd.DataFrame:
    parts = {}
    for v in values:
        w = df[weight].where(df[v].notna(), 0.0)
        parts[v + "__num"] = df[v].fillna(0.0) * w
        parts[v + "__den"] = w
    sums = pd.DataFrame(parts).join(df[keys]).groupby(keys).sum()
    out = pd.DataFrame({v: sums[v + "__num"] / sums[v + "__den"].replace(0, np.nan) for v in values})
    return out.reset_index()


class LookupBaseline:
    def __init__(self, data_dir: Path, kind: str, train_through: str):
        table, self.levels, self.values = KIND_SETUP[kind]
        quarters = [q for q in partitions(Path(data_dir) / "gold", table, "year_quarter") if q <= train_through]
        if not quarters:
            raise SystemExit(f"No gold/{table} quarter up to {train_through}")
        self.quarter = quarters[-1]
        gold = read_gold_quarter(Path(data_dir), table, self.quarter)
        if table == "route_hour_prices":
            if kind == "fare_yellow":
                gold = gold[gold["mode"] == "yellow"]
            elif kind == "fare_rideshare":
                gold = gold[gold["mode"].isin(["uber", "lyft"])]
        else:
            gold = gold[gold["mode"].isin(["uber", "lyft"]) & ~gold["wav_request"].fillna(False).astype(bool)]
            gold = gold.rename(columns={"request_hour": "hour"})
        gold = gold.assign(_all=1)
        self.tables = [weighted_table(gold, keys, self.values, "trips") for keys in self.levels]

    def predict(self, frame: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        """frame needs the model's columns plus bl_night and bl_hour (add_lookup_keys).
        Returns predictions (n, k) and the level that answered each row (0 = finest)."""
        keyed = pd.DataFrame({
            "mode": frame["mode"].to_numpy(), "pu_zone": frame["pu_zone"].to_numpy(),
            "do_zone": frame["do_zone"].to_numpy(), "night_type": frame["bl_night"].to_numpy(),
            "hour": frame["bl_hour"].to_numpy(), "_all": 1,
        })
        for col in ("pu_zone", "do_zone", "hour"):
            keyed[col] = pd.to_numeric(keyed[col], errors="coerce").astype("Int64")
        result = np.full((len(keyed), len(self.values)), np.nan)
        level_used = np.full(len(keyed), -1)
        for i, (keys, table) in enumerate(zip(self.levels, self.tables)):
            open_rows = np.isnan(result[:, 0])
            if not open_rows.any():
                break
            left = keyed.loc[open_rows, keys].copy()
            right = table.copy()
            for col in keys:
                if col in ("pu_zone", "do_zone", "hour"):
                    right[col] = right[col].astype("Int64")
            merged = left.merge(right, on=keys, how="left")
            found = merged[self.values].notna().all(axis=1).to_numpy()
            idx = np.flatnonzero(open_rows)[found]
            result[idx] = merged.loc[found, self.values].to_numpy()
            level_used[idx] = i
        return result, level_used
