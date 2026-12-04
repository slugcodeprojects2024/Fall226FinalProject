# Last call: what does it cost to get home from a night out?

Team 13's final project for Big Data: an end-to-end system on NYC TLC trip records (Jan 2024 to Sep 2026) plus NY State liquor licenses, which define the "nightlife" zones. We look at Friday and Saturday nights, 10 pm to 5 am, in bar-heavy zones: cab vs app price, wait time, the wheelchair gap and driver pay, compared with weeknights and quieter zones.

The system has four layers: Spark batch jobs build summary tables from the raw files, XGBoost models predict price, travel time and wait, a FastAPI service serves them, and a Streamlit app answers "Cab or app?" and "Leave now or wait?". A Kafka and Spark Structured Streaming job feeds a live zone panel by replaying one Friday night.

## Questions and findings

The charts and tables are committed under `insights/*/out/`, and the Streamlit app shows them on its Q1, Q2 and Q3 pages. Read exact numbers from those tables, because they change when the data is rebuilt.

| | Question | Where |
|---|---|---|
| Q1 | Is waiting for an app worse at closing time, and is the wheelchair gap wider then? | `insights/q1_closing_time_waits/` |
| Q2 | When is a cab cheaper than Uber or Lyft leaving bar-heavy zones? | `insights/q2_cab_or_app/` |
| Q3 | When a fare is above normal, how much of the extra reaches the driver? | `insights/q3_driver_share/` |

What the results show, in short:

- **Q1:** Friday and Saturday late-night waits are longer than weeknight waits in the same zones, and the extra time is the car arriving, not the rider boarding. Quieter zones wait about as long on Friday and Saturday, so this is a weekend effect, not a bar-zone effect. Uber wheelchair requests wait several minutes longer than other requests, and the gap does not widen at closing time. We do not report how often wheelchair requests get an accessible car: the TLC files only hold completed trips, so that rate is 100% by construction.
- **Q2:** In bar-heavy zones on Friday and Saturday nights the yellow cab is cheaper than both apps at the median in every night hour. Many nightlife zones outside Manhattan have almost no cabs, and the zone chart shows which. Yellow cabs only, because green taxis are not in the data.
- **Q3:** Only a fraction of each premium dollar reaches the driver, far less than drivers' average share of the base fare. The data does not flag surge pricing, so we say "above-normal fare", not "surge". This is an association, not a cause.
- **Models:** the fare models beat a route-and-hour lookup baseline on a held-out quarter. Duration and wait are close to ties, because the baseline already has the exact route-hour cell for almost every test row. See `data/ml/eval/eval_table.md` after training, and `ml/README.md`.

## Quick start: run the app

You need Docker Desktop (with WSL integration if you use WSL) and the shared data from the team Drive.

1. Clone the repo and go to its folder.
2. Unzip the Drive files from the repo root. Part A's zips already contain the `data/` folder, so they unzip in place; `LastCallModels.zip` holds a `models/` folder, so it goes into `data/`. Replace `~/Downloads` with wherever you saved them:
   ```
   unzip -o ~/Downloads/lastcall_2024.zip 'data/*'
   unzip -o ~/Downloads/lastcall_2025.zip 'data/*'
   unzip -o ~/Downloads/lastcall_2026-H1.zip 'data/*'
   unzip -o ~/Downloads/lastcall_2026-Q3.zip 'data/*'
   unzip -o ~/Downloads/LastCallModels.zip -d data
   unzip -o ~/Downloads/LastCallMLflow.zip -d data
   ```
   `LastCallMLflow.zip` holds the MLflow runs and registry, so http://localhost:5000 shows the experiment `nyc_last_call_models`; without it MLflow starts empty. `'data/*'` extracts only the tables: every Part A zip also carries older copies of `contracts/README.md` and `contracts/zone_groups.md`, which must not replace the repo's. Skip `lastcall_2024-06.zip`, the June 2024 test share, which `lastcall_2024.zip` replaces. You should now have `data/gold/`, `data/silver/` and `data/models/`, and no `data/data/`.
3. `make up`
4. Open http://localhost:8501 (the app), http://localhost:8000/docs (the API) and http://localhost:5000 (MLflow).
5. `make down` stops everything.

On a Mac, if `make up` stops with `ports are not available: ... 0.0.0.0:5000 ... address already in use`, macOS's AirPlay Receiver is using port 5000. Turn it off in System Settings → General → AirDrop & Handoff → AirPlay Receiver, then run `make up` again.

The first `make up` builds three images and takes 10 to 15 minutes. After that it takes seconds. `make up` starts only MLflow, the API and the UI. The Spark and Kafka cluster is separate and heavy, and starts only with the steps below.

The live zone panel needs `data/live/zone_stats`. Either unzip `lastcall_live_zone_stats.zip` from the Drive in the repo root, like the others, or run the replay yourself (see "The live panel").

## Rebuild everything from the raw files

This takes most of a day. It needs about 10 GB of memory for Docker, 6 CPUs and 30 GB or more of free disk. Part A's `compose/README.md` and `etl/README.md` have the details.

```
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-a.txt -r requirements-b.txt    # use two environments if pip reports a clash
make pipeline      # raw TLC files to silver and gold tables, 2024-Q1 to 2026-Q3, about 5 to 6 hours
make train         # zone features, four models, evaluation, export to data/models, about 25 minutes
make insights      # Q1, Q2 and Q3 charts and tables
make up
```

`python ml/export_mlflow.py --data-dir data` packs the MLflow runs and registry into `LastCallMLflow.zip` for sharing. Its paths are rewritten for the Docker MLflow service.

`make pipeline FIRSTQ=2025-Q1 LASTQ=2026-Q3` runs a smaller range, and a failed run resumes from the quarter it stopped at (the script prints the command).

Every Spark run and every training run is logged to MLflow. Open the training runs with `mlflow ui --backend-store-uri sqlite:///data/mlflow.db`.

## The live panel

```
make stream-up       # Spark and Kafka, September 2026 raw files, a fresh topic
make stream-job      # terminal 1: the Spark streaming job, leave it running
make stream-replay   # terminal 2: the producer, once the job prints "Streaming trips.live"
```

The replay covers Friday Sep 25, 2026, 6 pm to 6 am, at 60x speed, so it takes about 12 minutes. It writes `data/live/zone_stats`, and the app's "Live zone panel" page reads it. Details and the checks Part A ran are in `streaming/README.md`.

## What is where

| Folder | What | Owner |
|---|---|---|
| `ingestion/`, `etl/`, `streaming/`, `data_quality/`, `compose/` | Downloads, Spark batch jobs, zone groups, live replay, data quality report, Spark and Kafka cluster | Rahil |
| `ml/` | Baseline, four models, evaluation, model export (`ml/README.md`) | Derek |
| `api/`, `ui/`, `docker/`, `docker-compose.yml`, `Makefile` | Prediction API, Streamlit app, images, one command per stage (`api/README.md`) | Derek |
| `insights/q1_closing_time_waits/` | Q1 script and outputs | Derek, from Part A's tables |
| `insights/q2_cab_or_app/`, `insights/q3_driver_share/` | Q2 and Q3 scripts and outputs | Derek |
| `contracts/` | The table, Kafka, MLflow and API formats every part follows | all |

Other docs: [PLAN.md](PLAN.md) has the questions, the requirements check and the schedule, [contracts/README.md](contracts/README.md) the shared formats, and [tasks/todo.md](tasks/todo.md) the checklist.

## Make targets

| Command | What it does |
|---|---|
| `make up` / `make down` | Start or stop MLflow, the API and the UI |
| `make cluster` | Start the Spark cluster from `compose/spark-kafka.yml` |
| `make pipeline` | Raw files to silver and gold tables (Part A) |
| `make train` | Zone features, models, evaluation, export (Part B) |
| `make insights` | Q1, Q2 and Q3 charts and tables |
| `make stream-up`, `stream-job`, `stream-replay` | The live replay, in that order |
| `make check` | Compile every Python file as a quick syntax check |
| `make ps`, `make logs` | Container status and recent logs |

## Limits to know about

- The MLflow model registry is local to one machine, so trained models are exported to `data/models/` and shared as a zip. The API loads them from that folder by default (`MODEL_SOURCE=folder`).
- The models train with XGBoost on one machine, not on the Spark cluster as PLAN.md first said. Spark does the heavy lifting upstream and writes small Parquet tables.
- Prices are shown without tips, because cash tips in cabs are not recorded. Yellow cab cost is the TLC total minus the tip, and app cost is the base fare plus tolls and fees.
- Q3 adds a control for the route's normal fare that PLAN.md did not list. Without it the pass-through was biased toward zero.
- The main `docker-compose.yml` does not include Part A's cluster file, unlike PLAN.md. Keeping them separate lets `make up` work without the Spark services.
- Predictions are typical values from past trips, not live quotes.

Team: Derek Krause (models, serving, UI and reproducibility), Mansi Verma, Rahil Shah (data processing).
