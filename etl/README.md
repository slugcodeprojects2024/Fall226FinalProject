# etl (Part A, Rahil)

Spark batch jobs that build the silver and gold tables in [contracts/README.md](../contracts/README.md), plus the bar-heavy and quieter zone groups.

| Script | Where it runs | What it does |
|---|---|---|
| `batch_job.py` | Spark cluster | Raw TLC files → `gold/route_hour_prices`, `gold/pickup_hour_totals`, `gold/zone_hour_waits`, `silver/trips_sample`, plus `gold/group_hour_waits` and `silver/night_trips` once zone groups exist |
| `nightlife_zones.py` | Your machine (`.venv`) | Liquor licenses + zone shapefile + `gold/pickup_hour_totals` → `gold/nightlife_zones` and [contracts/zone_groups.md](../contracts/zone_groups.md) |
| `print_schema.py` | Your machine (`.venv`) | Reads the output Parquet files → `contracts/schema_<month>.md` |
| `cluster_smoke_test.py` | Spark cluster | Checks the cluster end to end (see `compose/README.md`) |
| `run_all.sh` | Your machine | Runs the three steps below for every quarter from 2024-Q1 to 2026-Q3, one quarter at a time. Resume with `etl/run_all.sh <quarter> 2026-Q3` |

## Order for a new month range

```bash
# 1. raw files (ingestion/README.md)
.venv/bin/python ingestion/download.py trips --start 2024-01 --end 2024-06

# 2. batch job on the cluster, whole quarters at a time
docker compose -f compose/spark-kafka.yml exec spark-master \
  /opt/spark/bin/spark-submit /opt/app/etl/batch_job.py --start 2024-01 --end 2024-06

# 3. free the disk
.venv/bin/python ingestion/download.py delete --start 2024-01 --end 2024-06
```

The zone groups only need to be built once, from the first month processed:

```bash
.venv/bin/python etl/nightlife_zones.py
```

After that, every batch tags trips with them automatically.

## What the batch job guarantees

- **Rerun-safe.** Every table is partitioned by `year_month` or `year_quarter`, with dynamic partition overwrite, so rerunning a batch replaces exactly its own partitions.
- **Whole quarters only.** A batch must cover whole quarters, because each quarter's percentiles are computed in one go. `--allow-partial-quarter` exists for test runs, such as the single-month June 2024 run.
- **A record of every run.** Each run writes a JSON summary to `data/runs/`: rows read per file, rows kept per mode, rows written per table, timings, git commit, and a citywide wait check. It's also logged to MLflow. Until Part C's MLflow server exists, set `MLFLOW_TRACKING_URI` to point at it; otherwise runs go to a local folder, `data/mlruns`.
- **One time zone setting.** TLC timestamps are read as plain New York clock times (`timestamp_ntz`), so hours never shift with the time zone.
