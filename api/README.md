# Part C: API, UI and running the system

| Piece | Where | Port |
|---|---|---|
| MLflow tracking and registry | `docker/mlflow.Dockerfile` | http://localhost:5000 |
| Prediction API (FastAPI) | `api/` | http://localhost:8000/docs |
| Streamlit app | `ui/` | http://localhost:8501 |
| Spark cluster, Kafka | `compose/spark-kafka.yml` (Part A) | 8080, 18080 and others |

## Run it

1. Have the models: `data/models/` with the four folders from `python ml/export_models.py --data-dir data` (see `ml/README.md`). Also have `data/gold/nightlife_zones` so the zone lists fill.
2. `make up`, then open http://localhost:8501.
3. `make insights` writes the charts the Q1, Q2 and Q3 pages show. Reload the page to see them.
4. `make down` stops everything.

`make up` does not need Part A's Spark file. The Spark and Kafka services live in `compose/spark-kafka.yml` and start only with `make cluster` or the `make stream-*` steps.

Docker Desktop needs WSL integration turned on if you use WSL. `make up` starts only MLflow, the API and the UI. Start the heavy Spark services with `make cluster` only when you need them.

Without Docker, run the pieces directly from the repo root:

```
MODELS_DIR=data/models DATA_DIR=data uvicorn api.main:app --port 8000
API_URL=http://localhost:8000 streamlit run ui/app.py
```

## API

- `GET /health`: model versions and the number of zones loaded.
- `GET /zones?group=nightlife`: zone ids, names, boroughs and groups.
- `POST /predict` with `{"pu_zone": 79, "do_zone": 237, "pickup_ts": "2026-10-03T01:30:00"}` returns the cab price range, the app price range (the cheaper of Uber and Lyft, plus both separately), app wait, travel time and which is cheaper. Times are New York time. For the wait, `pickup_ts` is the moment you request the ride.
- `POST /timeline` takes the same input plus `hours` and returns `{"timeline": [...]}`, one `/predict` result per hourly start.
- `GET /zones/{id}/live` returns the latest 15 minute window from `data/live/zone_stats`, or 404 when the streaming job has not written any.

`/predict` follows the contract in `contracts/README.md`. It adds `uber`, `lyft`, `app_platform` and `pickup_ts`, because the contract has one `app` range and there are two apps.

## Where the models come from

`MODEL_SOURCE=folder` (the default) loads `data/models/<name>`, so any laptop with the folder can serve. `MODEL_SOURCE=registry` loads `models:/<name>@champion` from the MLflow tracking server, which only works where the MLflow database and its artifacts are reachable at the same paths they were logged from.

## Limits

- Prices and waits are typical values for past trips, not live quotes or surge prices.
- Cabs are yellow cabs only. There is no cab wait estimate, because the data records when a cab trip started, not when it was hailed.
- The live panel shows a replayed night, not real traffic.
