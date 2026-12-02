"""Streaming job: trips.live -> data/live/zone_stats, per pickup zone in 15-minute windows.

Reads the JSON trip events that streaming/producer.py sends to Kafka and writes, for
each pickup zone and 15-minute window of pickup time: trips, the median wait (Uber
and Lyft, with the batch job's rules) and the median cost per mile. Columns follow
contracts/README.md, "Streaming".

Run it on the Spark cluster before or while the producer runs:

    docker compose -f compose/spark-kafka.yml exec spark-master /opt/spark/bin/spark-submit \\
        --packages org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.9 \\
        --conf spark.jars.ivy=/data/.ivy2 \\
        /opt/app/streaming/zone_stats_stream.py

A window is written once the watermark passes its end: when a trip picked up more
than --late-minutes after the window closed has arrived. The last windows of the
night stay open until later trips arrive, so they are written only if the stream
keeps going. Stop the job with Ctrl-C; the checkpoint lets it carry on from there.
"""
from __future__ import annotations

import argparse

from pyspark.sql import SparkSession, functions as F, types as T

ACCURACY = 1000  # percentile_approx: relative error about 0.1%, as in the batch job

EVENT = T.StructType([
    T.StructField("mode", T.StringType()),
    T.StructField("request_ts", T.StringType()),
    T.StructField("pickup_ts", T.StringType()),
    T.StructField("pu_zone", T.IntegerType()),
    T.StructField("do_zone", T.IntegerType()),
    T.StructField("miles", T.DoubleType()),
    T.StructField("rider_cost_ex_tip", T.DoubleType()),
    T.StructField("wav_request", T.BooleanType()),
])


def main() -> None:
    parser = argparse.ArgumentParser(description="trips.live -> data/live/zone_stats")
    parser.add_argument("--bootstrap", default="kafka:9092", help="Kafka inside the Docker network")
    parser.add_argument("--topic", default="trips.live")
    parser.add_argument("--data", default="/data", help="data folder inside the cluster")
    parser.add_argument("--window", default="15 minutes")
    parser.add_argument("--late-minutes", type=int, default=10,
                        help="how late (in pickup time) a trip may arrive and still count")
    parser.add_argument("--trigger-seconds", type=int, default=10)
    parser.add_argument("--console", action="store_true", help="also print each finished window")
    args = parser.parse_args()

    spark = (
        SparkSession.builder.appName("zone_stats stream")
        .config("spark.sql.shuffle.partitions", "6")   # one per core: small state, low latency
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")

    trips = (
        spark.readStream.format("kafka")
        .option("kafka.bootstrap.servers", args.bootstrap)
        .option("subscribe", args.topic)
        .option("startingOffsets", "earliest")
        .option("failOnDataLoss", "false")   # the producer may delete and recreate the topic
        .load()
        .select(F.from_json(F.col("value").cast("string"), EVENT).alias("t"))
        .select("t.*")
        .withColumn("pickup_ts", F.to_timestamp("pickup_ts"))
        .withColumn("request_ts", F.to_timestamp("request_ts"))
        .filter(F.col("pickup_ts").isNotNull() & F.col("pu_zone").isNotNull())
    )

    wait_min = F.expr("timestampdiff(SECOND, request_ts, pickup_ts)") / 60.0
    # The batch job's wait rules (zone_hour_waits): Uber and Lyft only, 0 to 60 minutes,
    # Lyft trips with a WAV request left out because their request times are unreliable.
    has_wait = (
        F.col("mode").isin("uber", "lyft")
        & ~((F.col("mode") == "lyft") & F.coalesce(F.col("wav_request"), F.lit(False)))
        & wait_min.between(0, 60)
    )
    stats = (
        trips
        .withColumn("wait_min", F.when(has_wait, wait_min))
        .withColumn("cost_per_mile", F.when(F.col("miles") > 0, F.col("rider_cost_ex_tip") / F.col("miles")))
        .withWatermark("pickup_ts", f"{args.late_minutes} minutes")
        .groupBy(F.window("pickup_ts", args.window), "pu_zone")
        .agg(
            F.count("*").alias("trips"),
            F.percentile_approx("wait_min", 0.5, ACCURACY).alias("wait_p50"),
            F.percentile_approx("cost_per_mile", 0.5, ACCURACY).alias("cost_per_mile_p50"),
        )
        .select(
            "pu_zone",
            F.col("window.start").cast("timestamp_ntz").alias("window_start"),   # NYC clock, like the batch tables
            "trips",
            F.round("wait_p50", 2).alias("wait_p50"),
            F.round("cost_per_mile_p50", 2).alias("cost_per_mile_p50"),
        )
    )

    out = f"{args.data}/live/zone_stats"
    query = (
        stats.writeStream.format("parquet")
        .outputMode("append")   # each window once, when the watermark passes its end
        .option("path", out)
        .option("checkpointLocation", f"{args.data}/live/_checkpoints/zone_stats")
        .trigger(processingTime=f"{args.trigger_seconds} seconds")
        .queryName("zone_stats")
        .start()
    )
    if args.console:
        (stats.writeStream.format("console").outputMode("append")
         .option("checkpointLocation", f"{args.data}/live/_checkpoints/zone_stats_console")
         .option("truncate", "false").option("numRows", 50)
         .trigger(processingTime=f"{args.trigger_seconds} seconds").start())
    print(f"Streaming {args.topic} from {args.bootstrap} to {out}", flush=True)
    spark.streams.awaitAnyTermination()
    query.stop()


if __name__ == "__main__":
    main()
