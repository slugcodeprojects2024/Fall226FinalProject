"""Batch job: raw TLC trip files -> the silver and gold tables in contracts/README.md.

Run it on the Spark cluster, one batch of whole quarters at a time:

    docker compose -f compose/spark-kafka.yml exec spark-master \\
        /opt/spark/bin/spark-submit /opt/app/etl/batch_job.py --start 2024-01 --end 2024-06

If data/gold/nightlife_zones exists (written by etl/nightlife_zones.py), every
trip is tagged with its pickup zone's group, and the job also writes
gold/group_hour_waits and silver/night_trips.

Each table is written partitioned by month or quarter with dynamic partition
overwrite, so rerunning a batch replaces exactly that batch's partitions. A
batch must cover whole quarters, because each quarter's percentiles are
computed in one go; --allow-partial-quarter is for tests only.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone
from functools import reduce
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession, functions as F

APP = "/opt/app"  # the repo, mounted read-only
ACCURACY = 1000  # percentile_approx: relative error about 0.1%
NIGHT_HOURS = [22, 23, 0, 1, 2, 3, 4]  # 10 pm to 5 am
ZONES = (1, 263)  # 264 and 265 are TLC's "unknown" zones

SILVER_COLUMNS = [
    "mode", "request_ts", "on_scene_ts", "pickup_ts", "dropoff_ts",
    "pu_zone", "pu_zone_group", "do_zone", "night_type", "hour",
    "miles", "duration_min", "wait_min", "arrival_min", "boarding_min",
    "base_passenger_fare", "rider_cost_ex_tip", "tip", "driver_pay",
    "wav_request", "wav_match", "shared", "year_month",
]


# ------------------------------------------------------------------ helpers

def month_range(start: str, end: str) -> list[str]:
    y, m = map(int, start.split("-"))
    y_end, m_end = map(int, end.split("-"))
    months = []
    while (y, m) <= (y_end, m_end):
        months.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    if not months:
        raise SystemExit(f"--start {start} is after --end {end}")
    return months


def quarter_of(ym: str) -> str:
    """'2024-06' -> '2024-Q2', the same format as the year_quarter column."""
    return f"{ym[:4]}-Q{(int(ym[5:]) - 1) // 3 + 1}"


def partial_quarters(months: list[str]) -> list[str]:
    by_quarter: dict[str, int] = {}
    for ym in months:
        by_quarter[quarter_of(ym)] = by_quarter.get(quarter_of(ym), 0) + 1
    return [q for q, n in by_quarter.items() if n < 3]


def git_commit() -> str:
    """Read the commit from the mounted repo; there is no git in the image."""
    try:
        head = Path(APP, ".git", "HEAD").read_text().strip()
        if not head.startswith("ref: "):
            return head[:12]
        ref = head[5:]
        ref_file = Path(APP, ".git", ref)
        if ref_file.exists():
            return ref_file.read_text().strip()[:12]
        for line in Path(APP, ".git", "packed-refs").read_text().splitlines():
            if line.endswith(ref):
                return line.split()[0][:12]
    except OSError:
        pass
    return "unknown"


def minutes_between(start: str, end: str):
    return F.expr(f"timestampdiff(SECOND, {start}, {end})") / 60.0


def valid_wait(minutes):
    """Keep a wait only if it is between 0 and 60 minutes; otherwise null."""
    return F.when((minutes >= 0) & (minutes <= 60), minutes)


def night_type(ts: str):
    """fri_sat: 6 pm Fri/Sat to 6 am next morning; weeknight: same hours from
    Sun to Thu; day: 6 am to 6 pm. Shifting back 6 hours puts each night on
    the date it started, with night hours landing at 12:00-23:59."""
    shifted = F.expr(f"{ts} - INTERVAL 6 HOURS")
    return (
        F.when(F.col(ts).isNull(), F.lit(None))
        .when(F.hour(shifted) < 12, "day")
        .when(F.dayofweek(shifted).isin(6, 7), "fri_sat")  # 6 = Friday, 7 = Saturday
        .otherwise("weeknight")
    )


def money(df: DataFrame, name: str):
    """A money column as double, 0 when missing (older files lack some fees)."""
    actual = {c.lower(): c for c in df.columns}.get(name.lower())
    return F.coalesce(F.col(actual).cast("double"), F.lit(0.0)) if actual else F.lit(0.0)


# ------------------------------------------------------------------ reading

def read_rideshare(spark: SparkSession, path: str, ym: str) -> DataFrame:
    df = spark.read.parquet(path)
    base = F.col("base_passenger_fare").cast("double")
    rider_cost = base + sum(
        (money(df, c) for c in ("tolls", "bcf", "sales_tax", "congestion_surcharge", "airport_fee", "cbd_congestion_fee")),
        F.lit(0.0),
    )
    return df.select(
        F.when(F.col("hvfhs_license_num") == "HV0003", "uber")
        .when(F.col("hvfhs_license_num") == "HV0005", "lyft").alias("mode"),
        F.col("request_datetime").cast("timestamp_ntz").alias("request_ts"),
        F.col("on_scene_datetime").cast("timestamp_ntz").alias("on_scene_ts"),
        F.col("pickup_datetime").cast("timestamp_ntz").alias("pickup_ts"),
        F.col("dropoff_datetime").cast("timestamp_ntz").alias("dropoff_ts"),
        F.col("PULocationID").cast("int").alias("pu_zone"),
        F.col("DOLocationID").cast("int").alias("do_zone"),
        F.col("trip_miles").cast("double").alias("miles"),
        (F.col("trip_time").cast("double") / 60.0).alias("duration_min"),
        base.alias("base_passenger_fare"),
        rider_cost.alias("rider_cost_ex_tip"),
        money(df, "tips").alias("tip"),
        F.col("driver_pay").cast("double").alias("driver_pay"),
        (F.col("wav_request_flag") == "Y").alias("wav_request"),
        (F.col("wav_match_flag") == "Y").alias("wav_match"),
        (F.col("shared_request_flag") == "Y").alias("shared"),
        base.alias("_fare_check"),
        F.lit(ym).alias("year_month"),
    )


def read_yellow(spark: SparkSession, path: str, ym: str) -> DataFrame:
    df = spark.read.parquet(path)
    # The TLC's own total charged to the rider, minus the tip. Adding up the fee columns
    # instead double-counts: VendorID 1 already puts the congestion surcharge, airport fee
    # and (from 2025) the CBD fee inside `extra` as well as in their own columns.
    # A missing total_amount leaves the cost null, so clean() drops the trip.
    rider_cost = F.col("total_amount").cast("double") - money(df, "tip_amount")
    no_ts, no_num, no_flag = (F.lit(None).cast(t) for t in ("timestamp_ntz", "double", "boolean"))
    return df.select(
        F.lit("yellow").alias("mode"),
        no_ts.alias("request_ts"),
        no_ts.alias("on_scene_ts"),
        F.col("tpep_pickup_datetime").cast("timestamp_ntz").alias("pickup_ts"),
        F.col("tpep_dropoff_datetime").cast("timestamp_ntz").alias("dropoff_ts"),
        F.col("PULocationID").cast("int").alias("pu_zone"),
        F.col("DOLocationID").cast("int").alias("do_zone"),
        F.col("trip_distance").cast("double").alias("miles"),
        minutes_between("tpep_pickup_datetime", "tpep_dropoff_datetime").alias("duration_min"),
        no_num.alias("base_passenger_fare"),
        rider_cost.alias("rider_cost_ex_tip"),
        money(df, "tip_amount").alias("tip"),
        no_num.alias("driver_pay"),
        no_flag.alias("wav_request"),
        no_flag.alias("wav_match"),
        no_flag.alias("shared"),
        F.col("fare_amount").cast("double").alias("_fare_check"),
        F.lit(ym).alias("year_month"),
    )


def clean(df: DataFrame, ym: str) -> DataFrame:
    """The filters in contracts/README.md."""
    return df.filter(
        F.col("mode").isNotNull()
        & (F.date_format("pickup_ts", "yyyy-MM") == ym)
        & (F.col("miles") > 0)
        & (F.col("duration_min") > 0) & (F.col("duration_min") < 180)
        & (F.col("_fare_check") >= 0) & (F.col("rider_cost_ex_tip") >= 0)
        & F.col("pu_zone").between(*ZONES) & F.col("do_zone").between(*ZONES)
    ).drop("_fare_check")


def add_derived(df: DataFrame, zones: DataFrame | None) -> DataFrame:
    df = (
        df.withColumn("wait_min", valid_wait(minutes_between("request_ts", "pickup_ts")))
        .withColumn("arrival_min", valid_wait(minutes_between("request_ts", "on_scene_ts")))
        .withColumn("boarding_min", valid_wait(minutes_between("on_scene_ts", "pickup_ts")))
        .withColumn("night_type", night_type("pickup_ts"))
        .withColumn("hour", F.hour("pickup_ts"))
        .withColumn("request_night_type", night_type("request_ts"))
        .withColumn("request_hour", F.hour("request_ts"))
        .withColumn("year_quarter", F.concat(F.year("pickup_ts"), F.lit("-Q"), F.quarter("pickup_ts")))
    )
    if zones is None:
        return df.withColumn("pu_zone_group", F.lit(None).cast("string"))
    return df.join(F.broadcast(zones), on="pu_zone", how="left")


# ------------------------------------------------------------------ tables

def pct(col: str, p):
    """Approximate percentile: for the wait tables, whose few groups hold up to
    millions of trips each."""
    return F.percentile_approx(col, p, ACCURACY)


def exact_pct(sorted_values: str, p: float):
    """Exact nearest-rank percentile from a sorted array, like percentile_approx's
    answer (an actual value, not interpolated). Null when the array is empty."""
    n = F.size(sorted_values)
    rank = (F.floor(F.lit(p) * (n - 1)) + 1).cast("int")
    return F.when(n > 0, F.element_at(sorted_values, rank))


def route_hour_prices(trips: DataFrame) -> DataFrame:
    """Millions of small cells (median about a dozen trips), so sorting each
    cell's values is far cheaper than percentile_approx's per-cell summaries,
    and exact."""
    values = {"cost": "rider_cost_ex_tip", "fare": "base_passenger_fare", "pay": "driver_pay",
              "miles": "miles", "duration": "duration_min"}
    return (
        trips.groupBy("pu_zone", "do_zone", "night_type", "hour", "year_quarter", "mode")
        .agg(F.count("*").alias("trips"),
             *[F.array_sort(F.collect_list(col)).alias(f"_{name}") for name, col in values.items()])
        .filter(F.col("trips") >= 5)
        .select(
            "pu_zone", "do_zone", "night_type", "hour", "mode", "trips",
            exact_pct("_cost", 0.1).alias("cost_p10"), exact_pct("_cost", 0.5).alias("cost_p50"),
            exact_pct("_cost", 0.9).alias("cost_p90"), exact_pct("_fare", 0.5).alias("fare_p50"),
            exact_pct("_pay", 0.5).alias("driver_pay_p50"), exact_pct("_miles", 0.5).alias("miles_p50"),
            exact_pct("_duration", 0.5).alias("duration_p50"), "year_quarter",
        )
    )


def pickup_hour_totals(trips: DataFrame) -> DataFrame:
    return trips.groupBy("pu_zone", "night_type", "hour", "mode", "year_quarter").agg(F.count("*").alias("trips"))


def wait_trips(trips: DataFrame) -> DataFrame:
    """Uber and Lyft trips with a valid wait. Lyft trips with a WAV request are
    left out: their request times are unreliable (PLAN.md, wait-time check)."""
    return trips.filter(
        F.col("mode").isin("uber", "lyft")
        & ~((F.col("mode") == "lyft") & F.col("wav_request"))
        & F.col("wait_min").isNotNull()
    )


def hour_waits(waits: DataFrame, place: str, place_alias: str) -> DataFrame:
    return (
        waits.groupBy(
            F.col(place).alias(place_alias), F.col("request_night_type").alias("night_type"),
            "request_hour", "mode", "wav_request", "year_quarter",
        )
        .agg(
            F.count("*").alias("trips"),
            pct("wait_min", [0.5, 0.9]).alias("_wait"),
            pct("arrival_min", 0.5).alias("arrival_p50"),
            pct("boarding_min", 0.5).alias("boarding_p50"),
            F.avg(F.col("wav_match").cast("double")).alias("wav_match_rate"),
        )
        .select(
            place_alias, "night_type", "request_hour", "mode", "wav_request", "trips",
            F.col("_wait")[0].alias("wait_p50"), F.col("_wait")[1].alias("wait_p90"),
            "arrival_p50", "boarding_p50", "wav_match_rate", "year_quarter",
        )
    )


# ------------------------------------------------------------------ main

def main() -> None:
    parser = argparse.ArgumentParser(description="Raw TLC files -> silver and gold tables.")
    parser.add_argument("--start", required=True, help="first month, like 2024-01")
    parser.add_argument("--end", required=True, help="last month, like 2024-06")
    parser.add_argument("--data", default="/data", help="data folder inside the cluster")
    parser.add_argument("--sample-fraction", type=float, default=0.02)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--allow-partial-quarter", action="store_true",
                        help="for tests: allow a batch that doesn't cover whole quarters")
    args = parser.parse_args()

    months = month_range(args.start, args.end)
    partial = partial_quarters(months)
    if partial and not args.allow_partial_quarter:
        raise SystemExit(
            f"Quarter(s) {', '.join(partial)} are only partly covered by {args.start}..{args.end}. "
            "Run whole quarters, or pass --allow-partial-quarter for a test run."
        )

    started = time.time()
    spark = SparkSession.builder.appName(f"batch {args.start}..{args.end}").getOrCreate()
    spark.conf.set("spark.sql.sources.partitionOverwriteMode", "dynamic")
    data = args.data.rstrip("/")

    zones_path = f"{data}/gold/nightlife_zones"
    zones = None
    if os.path.isdir(zones_path):
        zones = spark.read.parquet(zones_path).select(
            F.col("zone_id").cast("int").alias("pu_zone"), F.col("zone_group").alias("pu_zone_group")
        )

    frames, rows_read = [], {}
    for ym in months:
        for kind, reader in (("fhvhv", read_rideshare), ("yellow", read_yellow)):
            path = f"{data}/raw/{kind}/{kind}_tripdata_{ym}.parquet"
            if not os.path.exists(path):
                raise SystemExit(f"Missing {path}. Download it first: ingestion/download.py trips --start {ym} --end {ym}")
            raw = reader(spark, path, ym)
            rows_read[f"{kind} {ym}"] = raw.count()  # cheap: Parquet footers
            frames.append(clean(raw, ym))
    trips = add_derived(reduce(DataFrame.unionByName, frames), zones)

    outputs: dict[str, tuple[DataFrame, str]] = {
        "gold/route_hour_prices": (route_hour_prices(trips).repartition(8, "year_quarter"), "year_quarter"),
        "gold/pickup_hour_totals": (pickup_hour_totals(trips).repartition(1, "year_quarter"), "year_quarter"),
        "gold/zone_hour_waits": (hour_waits(wait_trips(trips), "pu_zone", "pu_zone").repartition(1, "year_quarter"), "year_quarter"),
        "silver/trips_sample": (trips.sample(fraction=args.sample_fraction, seed=args.seed).select(SILVER_COLUMNS).repartition(2, "year_month"), "year_month"),
    }
    if zones is not None:
        grouped = wait_trips(trips).filter(F.col("pu_zone_group").isNotNull())
        outputs["gold/group_hour_waits"] = (hour_waits(grouped, "pu_zone_group", "zone_group").repartition(1, "year_quarter"), "year_quarter")
        night = trips.filter((F.col("pu_zone_group") == "nightlife") & F.col("hour").isin(NIGHT_HOURS))
        outputs["silver/night_trips"] = (night.select(SILVER_COLUMNS).repartition(4, "year_month"), "year_month")

    quarters = sorted({quarter_of(ym) for ym in months})
    batch_keys = {"year_month": months, "year_quarter": quarters}
    written, timings = {}, {}
    for name, (df, partition_col) in outputs.items():
        t0 = time.time()
        df.write.mode("overwrite").partitionBy(partition_col).parquet(f"{data}/{name}")
        timings[name] = round(time.time() - t0, 1)
        written[name] = (
            spark.read.parquet(f"{data}/{name}").filter(F.col(partition_col).isin(*batch_keys[partition_col])).count()
        )
        print(f"wrote {name}: {written[name]:,} rows in {timings[name]}s", flush=True)

    # Kept trips per mode, from the totals table just written (no extra pass).
    totals = spark.read.parquet(f"{data}/gold/pickup_hour_totals").filter(F.col("year_quarter").isin(*quarters))
    rows_kept = {r["mode"]: r["n"] for r in totals.groupBy("mode").agg(F.sum("trips").alias("n")).collect()}

    # A quick check against the wait-time check in PLAN.md: citywide median waits.
    check = (
        wait_trips(trips).groupBy("mode", "wav_request")
        .agg(F.count("*").alias("trips"), pct("wait_min", 0.5).alias("wait_p50"),
             pct("arrival_min", 0.5).alias("arrival_p50"), pct("boarding_min", 0.5).alias("boarding_p50"))
        .orderBy("mode", "wav_request").collect()
    )
    wait_check = [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.asDict().items()} for r in check]

    summary = {
        "batch": f"{args.start}..{args.end}",
        "months": months,
        "partial_quarters": partial,
        "zone_groups_used": zones is not None,
        "sample_fraction": args.sample_fraction,
        "seed": args.seed,
        "git_commit": git_commit(),
        "rows_read": rows_read,
        "rows_kept_by_mode": rows_kept,
        "rows_written": written,
        "seconds_per_table": timings,
        "wait_check_citywide": wait_check,
        "seconds_total": round(time.time() - started, 1),
        "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    runs = Path(data, "runs")
    runs.mkdir(parents=True, exist_ok=True)
    summary_path = runs / f"batch_{args.start}_{args.end}_{summary['finished_at'].replace(':', '')}.json"
    summary_path.write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    log_to_mlflow(summary, summary_path)
    spark.stop()


def log_to_mlflow(summary: dict, summary_path: Path) -> None:
    """Log the run to MLflow. Uses MLFLOW_TRACKING_URI when set (Part C's
    server); until then, a local folder in /data/mlruns. Never fails the job."""
    try:
        if "MLFLOW_TRACKING_URI" not in os.environ:
            os.environ["MLFLOW_TRACKING_URI"] = "file:/data/mlruns"
            os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
        import mlflow

        mlflow.set_experiment("etl-batch")
        with mlflow.start_run(run_name=f"batch {summary['batch']}"):
            mlflow.log_params({
                "batch": summary["batch"], "months": len(summary["months"]),
                "sample_fraction": summary["sample_fraction"], "seed": summary["seed"],
                "git_commit": summary["git_commit"], "zone_groups_used": summary["zone_groups_used"],
            })
            metrics = {"seconds_total": summary["seconds_total"],
                       "rows_read": sum(summary["rows_read"].values())}
            metrics.update({f"rows_kept_{k}": v for k, v in summary["rows_kept_by_mode"].items()})
            metrics.update({f"rows_{k.replace('/', '_')}": v for k, v in summary["rows_written"].items()})
            mlflow.log_metrics(metrics)
            mlflow.log_artifact(str(summary_path))
        print(f"Logged to MLflow at {os.environ['MLFLOW_TRACKING_URI']}")
    except Exception as err:  # logging must not break the pipeline
        print(f"WARNING: could not log to MLflow ({err})")


if __name__ == "__main__":
    main()
