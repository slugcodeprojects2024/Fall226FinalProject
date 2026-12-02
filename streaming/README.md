# streaming (Part A, Rahil)

Replays a real Friday night as live trip events and turns them into live zone stats:

1. `producer.py` (your machine) reads the kept raw files for Sep 2026 and sends every trip picked up on Friday Sep 25, 2026, 6 pm to 6 am, to the Kafka topic `trips.live`, one JSON message per trip, in pickup order. By default it runs at 60x, so the 12-hour night takes about 12 minutes.
2. `zone_stats_stream.py` (Spark cluster) reads `trips.live` with Spark Structured Streaming and writes `data/live/zone_stats`: for each pickup zone and 15-minute window, `trips`, `wait_p50` and `cost_per_mile_p50`.

The message and table formats are in [contracts/README.md](../contracts/README.md), "Streaming".

## What each part does

**Producer.** It applies the batch job's filters and cost formulas, so live numbers match the batch tables: the same three modes; trips with 0 miles, a duration of 0 or 3 hours or more, a negative fare or a zone outside 1–263 are dropped; and `rider_cost_ex_tip` is `total_amount - tip_amount` for yellow and the base fare plus fees for Uber and Lyft. Yellow messages have `request_ts` and `wav_request` set to null. The message key is the pickup zone.

**Streaming job.**
- Groups trips by pickup zone and 15-minute window of **pickup time** (event time), not arrival time. The windows come out the same at any replay speed, and after a pause.
- `wait_p50` uses the batch job's wait rules: Uber and Lyft only, 0 to 60 minutes. Lyft trips with a WAV request are left out. It is null when a window has only yellow trips.
- `cost_per_mile_p50` is the median of `rider_cost_ex_tip / miles` over all three modes.
- Medians come from `percentile_approx`, like the wait tables.
- Each window is written once, when it is complete (append mode). A window counts as complete once a trip picked up more than 10 minutes after the window's end arrives (the watermark). So the last window of the night, 5:45 to 6 am, stays open and isn't written: nothing later arrives to close it.
- `window_start` is a New York clock time with no zone, like the batch tables.
- It covers every pickup zone. Join with `gold/nightlife_zones` to keep only the bar-heavy ones.

## Run it

Plug the Mac in and keep the lid open. A sleeping Mac stalls the producer, and messages time out.

```bash
# 1. Spark and Kafka
docker compose -f compose/spark-kafka.yml up -d

# 2. Raw files for Sep 2026, if they're not in data/raw (etl/run_all.sh keeps them)
.venv/bin/python ingestion/download.py trips --start 2026-09 --end 2026-09

# 3. A fresh start: empty topic, no old output
rm -rf data/live/zone_stats data/live/_checkpoints
.venv/bin/python streaming/producer.py --reset-topic --setup-only

# 4. Terminal 1: the streaming job (the first run downloads the Kafka connector into data/.ivy2)
docker compose -f compose/spark-kafka.yml exec spark-master /opt/spark/bin/spark-submit \
  --packages org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.9 \
  --conf spark.jars.ivy=/data/.ivy2 \
  /opt/app/streaming/zone_stats_stream.py

# 5. Terminal 2, once terminal 1 prints "Streaming trips.live ...": the replay
caffeinate -is .venv/bin/python streaming/producer.py
```

While it runs, the Spark UI at http://localhost:4040 has a **Structured Streaming** tab with input and processing rates, for the report screenshots. Add `--console` to the streaming job to also print each finished window. Stop the job with Ctrl-C in terminal 1.

Producer options: `--speed 0` sends as fast as possible, `--speed 600` replays the night in about 1 minute, and `--start` and `--hours` pick another night (its month's raw files must be in `data/raw`).

## Check the output

```bash
.venv/bin/python -c "
import pandas as pd
d = pd.read_parquet('data/live/zone_stats')
print(d.groupby('window_start')['trips'].agg(zones='count', trips='sum'))"
```

The trips in each window should add up to the producer's counts. It prints the running total at every 15 minutes of pickup time, so the difference between two printed totals is one window's trips.

## Checked (Dec 2, 2026)

A full replay at 60x, compared with the same numbers computed directly from the raw files:

- **Every trip arrived.** The producer sent 494,415 trips (Uber 295,846, Lyft 114,292, yellow 84,277) in 720 seconds, and the topic held exactly 494,415 messages.
- **Every count matched.** `zone_stats` had 47 windows, 6:00 pm to 5:30 am, and 11,482 zone-and-window rows with no duplicates. Each row's `trips` matched the raw files exactly, 490,973 in total. The 5:45 am window (3,442 trips) stayed open, as described above.
- **Medians were close.** Null waits matched in every row. For cells with 20 or more trips, `wait_p50` and `cost_per_mile_p50` were a median 0.1% from the exact median, and 95% were within about 4%: `percentile_approx` returns an actual trip's value, not the midpoint of the two middle trips.
- **Pause-safe.** An earlier run was cut short when the Mac slept and some messages timed out. The producer now uses idempotent sends, so a retried send is never written twice.
