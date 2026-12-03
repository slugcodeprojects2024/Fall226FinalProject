"""Check that the Spark cluster works end to end.

It runs a job on both workers, uses pandas and pyarrow on the executors,
writes Parquet to /data and reads it back, and checks the shared settings.

Run from the repo root:
  docker compose -f compose/spark-kafka.yml exec spark-master \
    /opt/spark/bin/spark-submit /opt/app/etl/cluster_smoke_test.py
"""
import socket

import pandas as pd
from pyspark.sql import SparkSession, functions as F

ROWS = 20_000_000
OUT = "/data/smoke_test"

spark = SparkSession.builder.appName("cluster-smoke-test").getOrCreate()

df = spark.range(0, ROWS, numPartitions=24).withColumn("zone", (F.col("id") % 263) + 1)

# Which worker ran each partition, and does pyarrow load there?
def where_and_arrow(_):
    import pyarrow
    yield (socket.gethostname(), pyarrow.__version__)

placements = df.rdd.mapPartitions(where_and_arrow).distinct().collect()
hosts = sorted({h for h, _ in placements})

# A pandas UDF goes through Arrow on the executors.
@F.pandas_udf("double")
def double_it(s: pd.Series) -> pd.Series:
    return s * 2.0

agg = df.withColumn("x", double_it(F.col("id").cast("double"))).groupBy("zone").agg(
    F.count("*").alias("trips"), F.sum("x").alias("x_sum")
)
agg.write.mode("overwrite").parquet(OUT)

back = spark.read.parquet(OUT)
total = back.agg(F.sum("trips")).first()[0]
zones = back.count()
expected_x = float(ROWS) * (ROWS - 1)  # sum of 2 * id for id in 0..ROWS-1
x_sum = back.agg(F.sum("x_sum")).first()[0]

print("\n=== cluster smoke test ===")
print(f"executor hosts:     {hosts}")
print(f"pyarrow on workers: {sorted({v for _, v in placements})}")
print(f"rows written/read:  {total:,} in {zones} zones")
print(f"session time zone:  {spark.conf.get('spark.sql.session.timeZone')}")
print(f"shuffle partitions: {spark.conf.get('spark.sql.shuffle.partitions')}")

assert len(hosts) >= 2, f"job ran on {hosts}, expected both workers"
assert total == ROWS and zones == 263, (total, zones)
assert abs(x_sum - expected_x) < 1e-6 * expected_x, (x_sum, expected_x)
assert spark.conf.get("spark.sql.session.timeZone") == "UTC"
print("PASS\n")
spark.stop()
