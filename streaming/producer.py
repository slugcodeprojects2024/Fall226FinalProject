"""Replay one night of real trips as live events on the Kafka topic trips.live.

Reads the raw TLC files kept on disk (etl/run_all.sh keeps 2026-09), keeps the trips
picked up in the replay window, applies the batch job's filters and cost formulas
(contracts/README.md), and sends one JSON message per trip in pickup order, sped up.

Run from the repo root once Kafka is up (all the steps: streaming/README.md):
    .venv/bin/python streaming/producer.py --reset-topic --setup-only
    .venv/bin/python streaming/producer.py                 # 60x: 12 hours in 12 minutes
    .venv/bin/python streaming/producer.py --speed 0       # as fast as possible
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds
from confluent_kafka import KafkaException, Producer
from confluent_kafka.admin import AdminClient, NewTopic

REPO = Path(__file__).resolve().parents[1]
ZONES = (1, 263)
APP_FEES = ("tolls", "bcf", "sales_tax", "congestion_surcharge", "airport_fee", "cbd_congestion_fee")


def read_month(path: Path, columns: list[str], ts: str, start: datetime, end: datetime) -> pd.DataFrame:
    dataset = ds.dataset(path, format="parquet")
    have = [c for c in columns if c in dataset.schema.names]
    window = (ds.field(ts) >= pa.scalar(start, pa.timestamp("us"))) & (ds.field(ts) < pa.scalar(end, pa.timestamp("us")))
    return dataset.to_table(columns=have, filter=window).to_pandas()


def rideshare(path: Path, start: datetime, end: datetime) -> pd.DataFrame:
    cols = ["hvfhs_license_num", "request_datetime", "pickup_datetime", "PULocationID", "DOLocationID",
            "trip_miles", "trip_time", "base_passenger_fare", "wav_request_flag", *APP_FEES]
    df = read_month(path, cols, "pickup_datetime", start, end)
    base = df["base_passenger_fare"]
    fees = sum(df[c].fillna(0.0) if c in df else 0.0 for c in APP_FEES)
    return pd.DataFrame({
        "mode": df["hvfhs_license_num"].map({"HV0003": "uber", "HV0005": "lyft"}),
        "request_ts": df["request_datetime"],
        "pickup_ts": df["pickup_datetime"],
        "pu_zone": df["PULocationID"], "do_zone": df["DOLocationID"],
        "miles": df["trip_miles"],
        "duration_min": df["trip_time"] / 60.0,
        "rider_cost_ex_tip": base + fees,          # a missing base fare leaves it NaN: dropped below
        "wav_request": df["wav_request_flag"] == "Y",
        "fare_check": base,
    })


def yellow(path: Path, start: datetime, end: datetime) -> pd.DataFrame:
    cols = ["tpep_pickup_datetime", "tpep_dropoff_datetime", "PULocationID", "DOLocationID",
            "trip_distance", "fare_amount", "total_amount", "tip_amount"]
    df = read_month(path, cols, "tpep_pickup_datetime", start, end)
    return pd.DataFrame({
        "mode": "yellow",
        "request_ts": pd.NaT,
        "pickup_ts": df["tpep_pickup_datetime"],
        "pu_zone": df["PULocationID"], "do_zone": df["DOLocationID"],
        "miles": df["trip_distance"],
        "duration_min": (df["tpep_dropoff_datetime"] - df["tpep_pickup_datetime"]).dt.total_seconds() / 60.0,
        "rider_cost_ex_tip": df["total_amount"] - df["tip_amount"].fillna(0.0),   # TLC total, see contracts
        "wav_request": None,
        "fare_check": df["fare_amount"],
    })


def load_trips(data: Path, start: datetime, end: datetime) -> pd.DataFrame:
    months = sorted({start.strftime("%Y-%m"), (end - timedelta(microseconds=1)).strftime("%Y-%m")})
    frames = []
    for ym in months:
        for kind, reader in (("fhvhv", rideshare), ("yellow", yellow)):
            path = data / "raw" / kind / f"{kind}_tripdata_{ym}.parquet"
            if not path.exists():
                sys.exit(f"Missing {path}. Download it: .venv/bin/python ingestion/download.py trips --start {ym} --end {ym}")
            frame = reader(path, start, end)
            frames.append(frame[frame["pickup_ts"].dt.strftime("%Y-%m") == ym])   # as clean(): pickup in the file's month
    trips = pd.concat(frames, ignore_index=True)
    # The same filters as clean() in etl/batch_job.py.
    keep = (trips["mode"].notna() & (trips["miles"] > 0)
            & (trips["duration_min"] > 0) & (trips["duration_min"] < 180)
            & (trips["fare_check"] >= 0) & (trips["rider_cost_ex_tip"] >= 0)
            & trips["pu_zone"].between(*ZONES) & trips["do_zone"].between(*ZONES))
    return trips[keep].sort_values("pickup_ts", kind="stable").reset_index(drop=True)


def message(row) -> bytes:
    iso = lambda t: None if pd.isna(t) else t.isoformat(timespec="seconds")
    return json.dumps({
        "mode": row.mode,
        "request_ts": iso(row.request_ts),
        "pickup_ts": iso(row.pickup_ts),
        "pu_zone": int(row.pu_zone),
        "do_zone": int(row.do_zone),
        "miles": round(float(row.miles), 2),
        "rider_cost_ex_tip": round(float(row.rider_cost_ex_tip), 2),
        "wav_request": None if row.wav_request is None or pd.isna(row.wav_request) else bool(row.wav_request),
    }).encode()


def reset_topic(bootstrap: str, topic: str, partitions: int) -> None:
    admin = AdminClient({"bootstrap.servers": bootstrap})
    if topic in admin.list_topics(timeout=10).topics:
        for future in admin.delete_topics([topic], operation_timeout=30).values():
            future.result()
        for _ in range(30):   # deletion finishes in the background
            if topic not in admin.list_topics(timeout=10).topics:
                break
            time.sleep(1)
    for future in admin.create_topics([NewTopic(topic, num_partitions=partitions, replication_factor=1)]).values():
        future.result()
    print(f"Topic {topic} created with {partitions} partitions")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", default="2026-09-25 18:00", help="first pickup time to replay (NYC clock)")
    parser.add_argument("--hours", type=float, default=12, help="how many hours to replay")
    parser.add_argument("--speed", type=float, default=60, help="replay speed; 60 = one hour per minute; 0 = no waiting")
    parser.add_argument("--bootstrap", default="localhost:9094")
    parser.add_argument("--topic", default="trips.live")
    parser.add_argument("--partitions", type=int, default=3)
    parser.add_argument("--data", default=str(REPO / "data"))
    parser.add_argument("--reset-topic", action="store_true", help="delete and recreate the topic first")
    parser.add_argument("--setup-only", action="store_true", help="only (re)create the topic, send nothing")
    args = parser.parse_args()

    if args.reset_topic:
        reset_topic(args.bootstrap, args.topic, args.partitions)
    if args.setup_only:
        return

    start = datetime.fromisoformat(args.start)
    end = start + timedelta(hours=args.hours)
    trips = load_trips(Path(args.data), start, end)
    print(f"Replaying {len(trips):,} trips picked up {start:%a %b %d %H:%M} to {end:%a %H:%M} "
          f"({', '.join(f'{m} {n:,}' for m, n in trips['mode'].value_counts().items())}) at {args.speed:g}x", flush=True)

    producer = Producer({
        "bootstrap.servers": args.bootstrap,
        "enable.idempotence": True,   # a retried send never writes the same trip twice
        "linger.ms": 20,
        "queue.buffering.max.messages": 200000,
    })
    failed = []
    on_delivery = lambda err, _msg: err and failed.append(err)
    offsets = ((trips["pickup_ts"] - start).dt.total_seconds() / args.speed) if args.speed > 0 else None
    t0 = time.monotonic()
    next_report = start + timedelta(minutes=15)
    for i, row in enumerate(trips.itertuples(index=False)):
        if offsets is not None:
            wait = offsets.iat[i] - (time.monotonic() - t0)
            if wait > 0:
                producer.poll(0)
                time.sleep(wait)
        while row.pickup_ts >= next_report:
            print(f"  {next_report:%H:%M}  {i:,} trips sent", flush=True)
            next_report += timedelta(minutes=15)
        while True:
            try:
                producer.produce(args.topic, key=str(int(row.pu_zone)).encode(), value=message(row), on_delivery=on_delivery)
                break
            except BufferError:   # local queue full: let it drain
                producer.poll(0.5)
        if i % 1000 == 0:
            producer.poll(0)
    left = producer.flush(60)
    if failed or left:
        raise KafkaException(f"{len(failed)} messages failed and {left} were not delivered; first error: {failed[:1]}")
    print(f"Done: {len(trips):,} trips sent to {args.topic} in {time.monotonic() - t0:,.0f}s", flush=True)


if __name__ == "__main__":
    main()
