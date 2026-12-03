"""The model that gets registered and served (Part B).

One generic MLflow model class covers all four registered models:
fare_yellow, fare_rideshare, duration and wait_rideshare. It takes the raw
fields the API receives and builds its own features, so the API never needs to
know the feature list.

Input columns, one row per question:
    pu_zone    taxi zone id of the pickup (1 to 263)
    do_zone    taxi zone id of the drop-off (wait_rideshare ignores it)
    pickup_ts  ISO time string in New York clock time. For wait_rideshare this
               is the time the rider wants the car.
    mode       optional: "uber" or "lyft" (rideshare models only, default "uber")

Output columns:
    fare_yellow, fare_rideshare   p10, p50, p90   rider cost without tip, dollars
    duration                      p50             travel time, minutes
    wait_rideshare                p50, p90        wait for the car, minutes

MLflow saves this file inside every registered model ("models from code"), so
keep it self contained: no imports from the rest of the repo.
"""

import json

import numpy as np
import pandas as pd
import xgboost as xgb
from mlflow.models import set_model
from mlflow.pyfunc import PythonModel

T0 = pd.Timestamp("2024-01-01")
MONTH_DAYS = 30.4375
NIGHT_HOURS = [22, 23, 0, 1, 2, 3, 4]  # 10 pm to 5 am, same as etl/batch_job.py

MODE_CODE = {"uber": 0, "lyft": 1, "yellow": 2}
NIGHT_NAME = {0: "day", 1: "weeknight", 2: "fri_sat"}

# What each model predicts and which inputs it may use. Inputs must be known
# when the rider asks, so miles, duration and wait are never inputs.
KINDS = {
    "fare_yellow": {
        "target": "rider_cost_ex_tip", "quantiles": [0.1, 0.5, 0.9],
        "output_columns": ["p10", "p50", "p90"], "time": "pickup", "route": True, "mode": False,
    },
    "fare_rideshare": {
        "target": "rider_cost_ex_tip", "quantiles": [0.1, 0.5, 0.9],
        "output_columns": ["p10", "p50", "p90"], "time": "pickup", "route": True, "mode": True,
    },
    "duration": {
        "target": "duration_min", "quantiles": [0.5],
        "output_columns": ["p50"], "time": "pickup", "route": True, "mode": False,
    },
    "wait_rideshare": {
        "target": "wait_min", "quantiles": [0.5, 0.9],
        "output_columns": ["p50", "p90"], "time": "request", "route": False, "mode": True,
    },
}

TIME_FEATURES = ["tod", "dow", "night", "t_index"]
PICKUP_FEATURES = ["pu_x", "pu_y", "pu_borough", "pu_group"]
ROUTE_FEATURES = ["do_x", "do_y", "do_borough", "dist", "manhattan"]


def feature_names(kind: str) -> list[str]:
    spec = KINDS[kind]
    names = TIME_FEATURES + PICKUP_FEATURES
    if spec["route"]:
        names = names + ROUTE_FEATURES
    if spec["mode"]:
        names = names + ["mode"]
    return names


def to_local_naive(ts) -> pd.Series:
    """Datetimes as New York clock time without a time zone, like the TLC files."""
    ts = pd.Series(pd.to_datetime(ts))
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("America/New_York").dt.tz_localize(None)
    return ts


def night_code(ts: pd.Series) -> np.ndarray:
    """0 day, 1 weeknight, 2 fri_sat. Same rule as night_type in etl/batch_job.py:
    shift back 6 hours so each night lands on the day it started."""
    shifted = ts - pd.Timedelta(hours=6)
    is_day = shifted.dt.hour < 12
    friday_or_saturday = shifted.dt.day_of_week.isin([4, 5])
    return np.where(is_day, 0, np.where(friday_or_saturday, 2, 1))


def time_index(ts: pd.Series) -> np.ndarray:
    """Months since Jan 2024, as a number the model can use as a price trend."""
    return ((ts - T0).dt.total_seconds() / (86400 * MONTH_DAYS)).to_numpy()


def build_features(frame: pd.DataFrame, kind: str, zones: pd.DataFrame, t_max: float) -> pd.DataFrame:
    """frame needs ts, pu_zone, and (for route models) do_zone and (for mode
    models) mode. zones is indexed by zone_id with x, y, borough, group.
    t_index is capped at t_max, the latest month the model saw, so a question
    about a later date is answered at the latest price level."""
    spec = KINDS[kind]
    ts = to_local_naive(frame["ts"].to_numpy())
    out = pd.DataFrame(index=range(len(frame)))
    out["tod"] = (ts.dt.hour + ts.dt.minute / 60.0).to_numpy()
    out["dow"] = ts.dt.day_of_week.to_numpy()
    out["night"] = night_code(ts)
    out["t_index"] = np.minimum(time_index(ts), t_max)

    pu = zones.reindex(pd.to_numeric(frame["pu_zone"], errors="coerce").to_numpy())
    out["pu_x"], out["pu_y"] = pu["x"].to_numpy(), pu["y"].to_numpy()
    out["pu_borough"], out["pu_group"] = pu["borough"].to_numpy(), pu["group"].to_numpy()

    if spec["route"]:
        do = zones.reindex(pd.to_numeric(frame["do_zone"], errors="coerce").to_numpy())
        out["do_x"], out["do_y"] = do["x"].to_numpy(), do["y"].to_numpy()
        out["do_borough"] = do["borough"].to_numpy()
        dx = out["do_x"] - out["pu_x"]
        dy = out["do_y"] - out["pu_y"]
        out["dist"] = np.sqrt(dx**2 + dy**2)
        out["manhattan"] = dx.abs() + dy.abs()

    if spec["mode"]:
        mode = frame["mode"].astype(str).str.lower().map(MODE_CODE).fillna(0)
        out["mode"] = mode.to_numpy()

    return out[feature_names(kind)].astype("float32")


class QuantileModel(PythonModel):
    """Loads the XGBoost booster, the zone table and the metadata saved with it."""

    def load_context(self, context):
        with open(context.artifacts["meta"]) as f:
            self.meta = json.load(f)
        self.booster = xgb.XGBRegressor()
        self.booster.load_model(context.artifacts["booster"])
        self.zones = pd.read_parquet(context.artifacts["zones"]).set_index("zone_id")

    def predict(self, context, model_input, params=None):
        df = pd.DataFrame(model_input).reset_index(drop=True)
        kind = self.meta["kind"]
        if KINDS[kind]["route"] and "do_zone" not in df:
            raise ValueError(f"{kind} needs a do_zone column")
        frame = pd.DataFrame({
            "ts": df["pickup_ts"].to_numpy(),
            "pu_zone": df["pu_zone"].to_numpy(),
            "do_zone": df["do_zone"].to_numpy() if "do_zone" in df else np.nan,
            "mode": df["mode"].to_numpy() if "mode" in df else "uber",
        })
        features = build_features(frame, kind, self.zones, self.meta["t_max"])
        raw = self.booster.predict(features, iteration_range=(0, self.meta["best_iteration"] + 1))
        raw = np.asarray(raw).reshape(len(features), -1)
        raw = np.maximum(np.sort(raw, axis=1), 0.0)  # sorted: no crossing quantiles
        return pd.DataFrame(raw, columns=self.meta["output_columns"])


set_model(QuantileModel())
