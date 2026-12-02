# Part B: models (Derek)

Four models that answer "what will this ride cost, take, and how long will I wait" for a pickup zone, drop-off zone and time, plus the baseline they have to beat and the evaluation. The Q2 cab vs app analysis lives in `insights/q2_cab_or_app/`.

| Model | Predicts | Trained on | Output columns |
|---|---|---|---|
| `fare_yellow` | rider cost without tip, dollars | yellow cab trips | p10, p50, p90 |
| `fare_rideshare` | rider cost without tip, dollars | Uber and Lyft trips, not shared | p10, p50, p90 |
| `duration` | trip minutes | all modes | p50 |
| `wait_rideshare` | minutes from request to pickup | Uber and Lyft, not shared, no wheelchair requests | p50, p90 |

All four read only what is known when the ride is requested: pickup zone, drop-off zone (not for waits), time of day, day of week, night type, a time trend, and zone locations. They never see real trip miles or the real drop-off time, so the same model works in the API.

## Setup

```
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-b.txt
```

Tested on Python 3.13. The training runs on one machine with XGBoost, not on the Spark cluster. Part A's Spark job does the heavy lifting and writes small Parquet tables, and these scripts read them with pyarrow.

## Run order

Put Part A's outputs under `data/` so that `data/silver/trips_sample/`, `data/silver/night_trips/`, `data/gold/...` and `data/raw/zones/taxi_zones/` exist. Run every command from the repo root.

1. Zone locations (once, after the shapefile and `gold/nightlife_zones` exist):
   `python ml/zone_features.py --data-dir data`
2. Train, evaluate, register:
   `python ml/train.py --data-dir data`
3. Evaluation table and chart (train.py already calls this at the end, rerun only to rebuild):
   `python ml/eval_report.py --eval-dir data/ml/eval`
4. Share the models with Part C (see below):
   `python ml/export_models.py --data-dir data`
5. Q2 charts:
   `python insights/q2_cab_or_app/q2_cab_vs_app.py --data-dir data`

Start with the June 2024 outputs Rahil shares first. With one month the script finds no test quarter, so it holds out the last 20% of days and prints a warning. That run only proves the pipeline works. Do not put its numbers in the report. The real run needs the full range, where 2026-Q3 is the untouched test quarter and training stops at 2026-Q2.

## What train.py does

* Time split: train through 2026-Q2, test on 2026-Q3.
* Baseline: median cost per route, hour and night type from `gold/route_hour_prices`, built only from quarters up to the training cutoff. If a cell is missing it falls back to coarser cells (a trip weighted mean of cell medians), and the evaluation table reports how often the exact cell existed.
* Training rows: the 2% sample outside late-night nightlife trips, plus 10% of `silver/night_trips`, so the models see enough of the slice we care about. At most 3 million rows (`--max-rows`).
* Two test slices, each scored for the model and the baseline: all trips in the 2% sample, and late-night trips from nightlife zones (`night_trips`).
* Scores per slice: mean absolute error of the p50, pinball loss, and the share of real values inside p10 to p90 (a calibrated range holds about 80%).
* Registers each model in MLflow as `fare_yellow`, `fare_rideshare`, `duration`, `wait_rideshare` and sets the alias `champion` if the model's error is within 5% of the baseline's (`--champion-tolerance`). `--force-champion` skips the check. If a model is not promoted, the console says why.
* Tracking store: `$MLFLOW_TRACKING_URI`, otherwise `sqlite:///data/mlflow.db`. Open it with `mlflow ui --backend-store-uri sqlite:///data/mlflow.db` for the screenshots (runs, metrics, registry).
* Writes `data/ml/eval/<model>.json`, `eval_table.md` and `eval_summary.png`.

Useful options: `--trees 400 --depth 7 --learning-rate 0.1` (defaults), `--no-register` to try things without touching the registry, `--refit-all` to refit the final model on the test quarter too after scoring.

With `--refit-all` the reported numbers still describe the model before the refit, which is the honest score. The registered model is the refit one.

Do not use `--fast` for real results. It trains 60 shallow trees on 300 thousand rows and exists only to check that the code runs in seconds.

Rough timing on a 2 core laptop at default settings is about 7 minutes per model. That is an estimate from fake data, not measured on the real tables.

## Sharing models with Part C

The MLflow registry lives in a file on the laptop that trained the models, so other laptops cannot see it. `export_models.py` copies each `champion` into `data/models/<name>/` and writes `data/models/MANIFEST.json`. Put `data/models/` in the shared Drive folder. Mansi then loads a model with no registry and no access to this repo's code:

```python
import mlflow, pandas as pd
model = mlflow.pyfunc.load_model("data/models/fare_rideshare")
model.predict(pd.DataFrame({
    "pu_zone": [237], "do_zone": [79],
    "pickup_ts": ["2026-10-03T01:30:00"],   # ISO string or datetime; no offset means New York time
    "mode": ["uber"],                        # optional: uber or lyft, defaults to uber
}))
# columns p10, p50, p90, sorted so they never cross, never below 0
```

* `fare_yellow` and `fare_rideshare` need `pu_zone`, `do_zone`, `pickup_ts`. `fare_rideshare` also takes the optional `mode`.
* `duration` takes the same columns and returns `p50`.
* `wait_rideshare` needs only `pu_zone` and `pickup_ts` (use the request time) and returns `p50` and `p90`. Mode is optional.
* Unknown or airport zone ids do not crash, they just get a rougher answer.
* Model folders must be loaded with the same major versions in `requirements-b.txt` (mlflow, xgboost, pandas, numpy).

## Files

* `model_def.py`: the feature code and the MLflow model class. It is copied into every exported model, so a loaded model needs nothing else from this folder.
* `data_prep.py`, `baseline.py`, `metrics.py`, `train.py`, `eval_report.py`, `export_models.py`, `zone_features.py`: as named.
* `tests/make_fixture.py`: builds fake data in Rahil's exact schema, with planted patterns, to test everything before the real tables arrive. Example: `python ml/tests/make_fixture.py --out /tmp/fake`, then run the commands above with `--data-dir /tmp/fake`. Never put numbers from fake data in the report, and keep the fake folder out of git.

## Limits to state in the report

* The zone location is a polygon center and distance is a straight line. It ignores one-way streets and bridges.
* Fares exclude tips. Wheelchair requests are left out of `wait_rideshare`: the API has no wheelchair input, and Lyft's wheelchair request times are not reliable.
* The test quarter is one quarter. Prices drift upward over time, so the time trend is capped at the last training month.
* Shared rides are left out of the rideshare fare model.
