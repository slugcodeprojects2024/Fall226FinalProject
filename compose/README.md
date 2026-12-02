# compose (Part A, Rahil)

The Spark standalone cluster every Spark job in this project runs on (one master, two workers and a history server), plus one Kafka broker for the streaming replay. Part C's main `docker-compose.yml` will include `spark-kafka.yml`; until then, run it on its own as shown below.

## Start and stop

From the repo root:

```bash
docker compose -f compose/spark-kafka.yml up -d --build   # first build takes a few minutes
docker compose -f compose/spark-kafka.yml up -d spark-master spark-worker-1 spark-worker-2 spark-history   # Spark only, for batch runs
docker compose -f compose/spark-kafka.yml down            # stops it; ./data stays
```

Docker Desktop needs about 10 GB of memory and 6 CPUs (Settings → Resources). Other running containers share that memory, so stop the ones you don't need before a big run.

## Check it's working

| Page | What it shows |
|---|---|
| http://localhost:8080 | Master: should list 2 ALIVE workers, 6 cores, 4 GB |
| http://localhost:18081, http://localhost:18082 | Each worker |
| http://localhost:4040 | A job while it runs (4041 and 4042 if more run at once) |
| http://localhost:18080 | History server: finished jobs, for report screenshots |

Then run the smoke test. It runs a 20-million-row job on both workers, uses pandas and pyarrow on the executors, writes Parquet to `/data` and reads it back:

```bash
docker compose -f compose/spark-kafka.yml exec spark-master \
  /opt/spark/bin/spark-submit /opt/app/etl/cluster_smoke_test.py
```

It ends with `PASS` and lists both `spark-worker-1` and `spark-worker-2` as executor hosts. Checked on 2026-11-29: it took about 20 seconds on a 16 GB MacBook.

## Running a job

```bash
docker compose -f compose/spark-kafka.yml exec spark-master \
  /opt/spark/bin/spark-submit /opt/app/<folder>/<script>.py
```

- The repo is mounted read-only at `/opt/app`, so job code is at `/opt/app/etl/...`, `/opt/app/ml/...` and so on.
- Read and write data under `/data`, which is `./data` on your machine (gitignored).
- The driver runs inside the `spark-master` container. You don't need Spark or Java installed on your machine.

## What's in this folder

| File | What it does |
|---|---|
| `spark-kafka.yml` | The services: `spark-master`, `spark-worker-1`, `spark-worker-2`, `spark-history`, and `kafka` (`apache/kafka:4.3.2`, one broker in KRaft mode, no ZooKeeper) |
| `Dockerfile.spark` | `apache/spark:3.5.9-python3` (Python 3.10, Java 11) plus the pinned packages |
| `requirements-spark.in` / `.txt` | Packages on the driver and executors: pandas 2.2.3, numpy 1.26.4, pyarrow 17.0.0, mlflow-skinny 3.18.0 |
| `spark-defaults.conf` | Settings every job gets (see below) |

## Settings every job gets

From `spark-defaults.conf`. Any job can override them with `--conf`.

- Each worker has 3 cores and 2 GB. Each executor gets 2 GB, and the driver gets 2 GB.
- `spark.sql.session.timeZone=UTC`, so TLC's New York clock times keep their recorded hours.
- `spark.sql.sources.partitionOverwriteMode=dynamic`, so rerunning a batch replaces its own partitions.
- `spark.sql.shuffle.partitions=48`, instead of Spark's default of 200, which is too many for 6 cores.
- Event logs go to `/data/spark-events` for the history server.

## Kafka

Spark jobs reach the broker as `kafka:9092` inside the Docker network; programs on your machine use `localhost:9094`. It has a 512 MB heap, makes new topics with 3 partitions, and keeps one copy of everything, since there is only one broker. `etl/run_all.sh` starts only the Spark services, so Kafka runs only when you start it. The replay and the streaming job are in [streaming/README.md](../streaming/README.md).

## Adding Python packages (Part B)

1. Add the package to `requirements-spark.in`.
2. From the repo root, run `uv pip compile compose/requirements-spark.in --python-version 3.10 --universal -o compose/requirements-spark.txt`.
3. Restart with `up -d --build`.

Keep PySpark 3.5's limits: pandas 2, numpy 1, pyarrow below 18.

## If a port is taken

The cluster uses ports 8080, 4040–4042, 18080, 18081 and 18082 on your machine, and Kafka uses 9094. If one is already in use, change the left-hand number of that port in `spark-kafka.yml`. The worker pages use 18081 and 18082 because Airflow often holds 8081.
