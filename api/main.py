"""Part C: the prediction API.

    uvicorn api.main:app --port 8000

Loads the four models from Part B and answers three questions:
  POST /predict         one trip: cab vs app price range, travel time, app wait
  POST /timeline        the same trip over the next few hours ("Leave now or wait?")
  GET  /zones/{id}/live the latest 15-minute window from the streaming job

Settings, as environment variables:
  MODEL_SOURCE    folder (default) loads data/models/<name>, the folders ml/export_models.py
                  writes. registry loads models:/<name>@champion from MLflow.
  MODELS_DIR      where the model folders are (default data/models)
  DATA_DIR        where data/gold and data/live are (default data)
  MLFLOW_TRACKING_URI   only for MODEL_SOURCE=registry

The contract (contracts/README.md) says /predict returns one `app` price range. There are two
apps, so `app` is the one with the lower median price, and `uber` and `lyft` are returned too.
`pickup_ts` is New York time. For the wait time it is read as the moment you request the ride.
"""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

MODEL_NAMES = ["fare_yellow", "fare_rideshare", "duration", "wait_rideshare"]
APPS = ["uber", "lyft"]

MODEL_SOURCE = os.environ.get("MODEL_SOURCE", "folder").lower()
MODELS_DIR = Path(os.environ.get("MODELS_DIR", "data/models"))
DATA_DIR = Path(os.environ.get("DATA_DIR", "data"))

state: dict = {"models": {}, "versions": {}, "zones": pd.DataFrame()}


# ------------------------------------------------------------------ loading

def load_models() -> tuple[dict, dict]:
    import mlflow

    models, versions = {}, {}
    manifest = {}
    if MODEL_SOURCE == "folder":
        manifest_path = MODELS_DIR / "MANIFEST.json"
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text())
    for name in MODEL_NAMES:
        if MODEL_SOURCE == "registry":
            models[name] = mlflow.pyfunc.load_model(f"models:/{name}@champion")
            client = mlflow.MlflowClient()
            versions[name] = int(client.get_model_version_by_alias(name, "champion").version)
        elif MODEL_SOURCE == "folder":
            models[name] = mlflow.pyfunc.load_model(str(MODELS_DIR / name))
            versions[name] = manifest.get(name, {}).get("version")
        else:
            raise RuntimeError(f"MODEL_SOURCE must be folder or registry, not {MODEL_SOURCE!r}")
    return models, versions


def load_zones() -> pd.DataFrame:
    path = DATA_DIR / "gold" / "nightlife_zones"
    if not path.exists():
        return pd.DataFrame(columns=["zone_id", "zone_name", "borough", "zone_group"])
    zones = pd.read_parquet(path)
    keep = [c for c in ["zone_id", "zone_name", "borough", "zone_group"] if c in zones.columns]
    return zones[keep].sort_values("zone_id").reset_index(drop=True)


@asynccontextmanager
async def lifespan(_: FastAPI):
    state["models"], state["versions"] = load_models()
    state["zones"] = load_zones()
    yield


app = FastAPI(title="Last call API", version="1.0", lifespan=lifespan,
              description="Cab or app? price range, travel time and app wait for a night out ride home.")


# ------------------------------------------------------------------ schemas

class TripIn(BaseModel):
    pu_zone: int = Field(ge=1, le=263, description="pickup taxi zone id", examples=[79])
    do_zone: int = Field(ge=1, le=263, description="drop-off taxi zone id", examples=[237])
    pickup_ts: datetime = Field(description="when you ride, New York time", examples=["2026-10-03T01:30:00"])


class TimelineIn(TripIn):
    hours: int = Field(default=4, ge=1, le=12, description="how many hourly starts to price")


class Range(BaseModel):
    p10: float
    p50: float
    p90: float


class AppResult(Range):
    wait_p50_min: float
    wait_p90_min: float


class PredictOut(BaseModel):
    pickup_ts: datetime
    cab: Range
    app: Range
    app_platform: str
    app_wait_min: float
    duration_min: float
    cheaper: str
    uber: AppResult
    lyft: AppResult
    model_versions: dict


class TimelineOut(BaseModel):
    timeline: list[PredictOut]


# ------------------------------------------------------------------ prediction

def _frame(pu, do, times, mode=None) -> pd.DataFrame:
    frame = pd.DataFrame({"pu_zone": pu, "do_zone": do, "pickup_ts": [t.isoformat() for t in times]})
    if mode is not None:
        frame["mode"] = mode
    return frame


def _range(row) -> dict:
    return {"p10": round(float(row["p10"]), 2), "p50": round(float(row["p50"]), 2), "p90": round(float(row["p90"]), 2)}


def predict_many(pu_zone: int, do_zone: int, times: list[datetime]) -> list[dict]:
    """One call per model for all start times, then split the answers by time."""
    if not state["models"]:
        raise HTTPException(503, "models are not loaded")
    n = len(times)
    models = state["models"]
    cab = models["fare_yellow"].predict(_frame([pu_zone] * n, [do_zone] * n, times))
    duration = models["duration"].predict(_frame([pu_zone] * n, [do_zone] * n, times))
    apps = {}
    for platform in APPS:
        fare = models["fare_rideshare"].predict(_frame([pu_zone] * n, [do_zone] * n, times, [platform] * n))
        wait = models["wait_rideshare"].predict(
            pd.DataFrame({"pu_zone": [pu_zone] * n, "pickup_ts": [t.isoformat() for t in times], "mode": [platform] * n}))
        apps[platform] = (fare, wait)

    results = []
    for i, t in enumerate(times):
        per_app = {}
        for platform, (fare, wait) in apps.items():
            per_app[platform] = {**_range(fare.iloc[i]),
                                 "wait_p50_min": round(float(wait.iloc[i]["p50"]), 1),
                                 "wait_p90_min": round(float(wait.iloc[i]["p90"]), 1)}
        best = min(APPS, key=lambda p: per_app[p]["p50"])
        cab_range = _range(cab.iloc[i])
        results.append({
            "pickup_ts": t,
            "cab": cab_range,
            "app": {k: per_app[best][k] for k in ("p10", "p50", "p90")},
            "app_platform": best,
            "app_wait_min": per_app[best]["wait_p50_min"],
            "duration_min": round(float(duration.iloc[i]["p50"]), 1),
            "cheaper": "cab" if cab_range["p50"] <= per_app[best]["p50"] else "app",
            "uber": per_app["uber"],
            "lyft": per_app["lyft"],
            "model_versions": state["versions"],
        })
    return results


# ------------------------------------------------------------------ routes

@app.get("/health")
def health():
    return {"status": "ok", "model_source": MODEL_SOURCE, "model_versions": state["versions"],
            "zones": int(len(state["zones"]))}


@app.get("/zones")
def zones(group: str | None = Query(default=None, description="nightlife, quieter or neither")):
    z = state["zones"]
    if group:
        z = z[z["zone_group"] == group]
    return z.astype(object).where(z.notna(), None).to_dict(orient="records")


@app.post("/predict", response_model=PredictOut)
def predict(trip: TripIn):
    return predict_many(trip.pu_zone, trip.do_zone, [trip.pickup_ts])[0]


@app.post("/timeline", response_model=TimelineOut)
def timeline(req: TimelineIn):
    times = [req.pickup_ts + timedelta(hours=k) for k in range(req.hours)]
    return {"timeline": predict_many(req.pu_zone, req.do_zone, times)}


@app.get("/zones/{zone_id}/live")
def zone_live(zone_id: int):
    path = DATA_DIR / "live" / "zone_stats"
    if not path.exists():
        raise HTTPException(404, "no live data yet: the streaming job has not written data/live/zone_stats")
    stats = pd.read_parquet(path)
    stats = stats[stats["pu_zone"] == zone_id]
    if stats.empty:
        raise HTTPException(404, f"no live rows for zone {zone_id}")
    latest = stats.sort_values("window_start").iloc[-1]
    out = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in latest.to_dict().items()}
    for k, v in out.items():
        if isinstance(v, float) and pd.isna(v):
            out[k] = None
    return out
