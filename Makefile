# Last call: one command per stage. Run from the repo root.
#   make up         start MLflow, the API and the UI        http://localhost:8501 (UI), :8000/docs (API), :5000 (MLflow)
#   make cluster    start Part A's Spark cluster (needs compose/spark-kafka.yml from Part A)
#   make pipeline   raw TLC files to the silver and gold tables (Part A, takes hours)
#   make train      zone features, models, evaluation and the export for the API (Part B)
#   make insights   the Q1, Q2 and Q3 charts
#   make stream     how to run the live replay (three steps: stream-up, stream-job, stream-replay)
#   make down       stop everything
# Override the defaults like this: make pipeline FIRSTQ=2025-Q1 LASTQ=2026-Q3

PY      ?= .venv/bin/python
DATA    ?= data
FIRSTQ  ?= 2024-Q1
LASTQ   ?= 2026-Q3
CLUSTER  = docker compose -f compose/spark-kafka.yml
SUBMIT   = $(CLUSTER) exec -T spark-master /opt/spark/bin/spark-submit

.PHONY: up down cluster pipeline train insights stream stream-up stream-job stream-replay check logs ps

up:
	docker compose up -d --build mlflow api ui
	@echo "UI http://localhost:8501   API docs http://localhost:8000/docs   MLflow http://localhost:5000"

cluster:
	@[ -f compose/spark-kafka.yml ] || { echo "compose/spark-kafka.yml is missing. It comes from Part A's branch a/spark-cluster."; exit 1; }
	$(CLUSTER) up -d --build spark-master spark-worker-1 spark-worker-2 spark-history

# Part A's steps, as in etl/README.md. The first quarter runs once to write the totals the zone
# groups need, then etl/run_all.sh builds every quarter from FIRSTQ to LASTQ with the zone groups.
# The full range takes about 5 to 6 hours and needs the disk space and Docker memory in compose/README.md.
pipeline: cluster
	$(PY) ingestion/download.py reference
	$(PY) ingestion/download.py trips --start 2024-01 --end 2024-03
	$(SUBMIT) /opt/app/etl/batch_job.py --start 2024-01 --end 2024-03
	$(PY) etl/nightlife_zones.py
	bash etl/run_all.sh $(FIRSTQ) $(LASTQ)

train:
	$(PY) ml/zone_features.py --data-dir $(DATA)
	$(PY) ml/train.py --data-dir $(DATA)
	$(PY) ml/export_models.py --data-dir $(DATA)

insights:
	@for f in insights/q1_*/*.py; do [ -f "$$f" ] && $(PY) "$$f" --data-dir $(DATA) || true; done
	$(PY) insights/q2_cab_or_app/q2_cab_vs_app.py --data-dir $(DATA)
	$(PY) insights/q3_driver_share/q3_driver_share.py --data-dir $(DATA)

# The live replay, as in streaming/README.md. Run the three steps in this order,
# the last two in separate terminals. The replay at the default 60x speed takes about 12 minutes.
stream:
	@echo "1) make stream-up       Spark and Kafka up, Sep 2026 raw files, fresh topic and output"
	@echo "2) make stream-job      terminal 1: the Spark streaming job (leave it running)"
	@echo "3) make stream-replay   terminal 2: the producer, once the job prints 'Streaming trips.live'"
	@echo "Result: data/live/zone_stats, which the UI's live zone panel reads."

stream-up:
	$(CLUSTER) up -d --build
	$(PY) ingestion/download.py trips --start 2026-09 --end 2026-09
	rm -rf data/live/zone_stats data/live/_checkpoints
	$(PY) streaming/producer.py --reset-topic --setup-only

stream-job:
	$(CLUSTER) exec spark-master /opt/spark/bin/spark-submit \
	  --packages org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.9 \
	  --conf spark.jars.ivy=/data/.ivy2 \
	  /opt/app/streaming/zone_stats_stream.py

stream-replay:
	$(PY) streaming/producer.py

check:
	$(PY) -m compileall -q api ui ml insights

ps:
	docker compose ps

logs:
	docker compose logs --tail=50 api ui mlflow

down:
	docker compose down
	@[ -f compose/spark-kafka.yml ] && $(CLUSTER) down || true
