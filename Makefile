# Last call: one command per stage. Run from the repo root.
#   make up         start MLflow, the API and the UI        http://localhost:8501 (UI), :8000/docs (API), :5000 (MLflow)
#   make cluster    start Part A's Spark and Kafka services
#   make pipeline   raw TLC files to the silver and gold tables (Part A)
#   make train      zone features, models, evaluation and the export for the API (Part B)
#   make insights   the Q1, Q2 and Q3 charts
#   make stream     the Kafka replay and the streaming job (Part A)
#   make down       stop everything
# Override the defaults like this: make pipeline START=2024-07 END=2024-12

PY      ?= .venv/bin/python
DATA    ?= data
START   ?= 2024-01
END     ?= 2024-06
CLUSTER  = docker compose -f compose/spark-kafka.yml
SUBMIT   = $(CLUSTER) exec spark-master /opt/spark/bin/spark-submit

.PHONY: up down cluster pipeline train insights stream check logs ps

up:
	docker compose up -d --build mlflow api ui
	@echo "UI http://localhost:8501   API docs http://localhost:8000/docs   MLflow http://localhost:5000"

cluster:
	@[ -f compose/spark-kafka.yml ] || { echo "compose/spark-kafka.yml is missing. It comes from Part A's branch a/spark-cluster."; exit 1; }
	$(CLUSTER) up -d --build spark-master spark-worker-1 spark-worker-2 spark-history

# Part A's steps, in order. The batch job runs twice: the first run writes the totals the zone
# picker needs, the second tags every trip with its zone group and writes night_trips.
# A batch must cover whole quarters. See ingestion/README.md and etl/batch_job.py.
pipeline: cluster
	$(PY) ingestion/download.py reference
	$(PY) ingestion/download.py trips --start $(START) --end $(END)
	$(SUBMIT) /opt/app/etl/batch_job.py --start $(START) --end $(END)
	$(PY) etl/nightlife_zones.py
	$(SUBMIT) /opt/app/etl/batch_job.py --start $(START) --end $(END)

train:
	$(PY) ml/zone_features.py --data-dir $(DATA)
	$(PY) ml/train.py --data-dir $(DATA)
	$(PY) ml/export_models.py --data-dir $(DATA)

insights:
	@for f in insights/q1_*/*.py; do [ -f "$$f" ] && $(PY) "$$f" --data-dir $(DATA) || true; done
	$(PY) insights/q2_cab_or_app/q2_cab_vs_app.py --data-dir $(DATA)
	$(PY) insights/q3_driver_share/q3_driver_share.py --data-dir $(DATA)

# The Kafka producer and the streaming job land in Part A's branch a/streaming.
# Replace the two lines below with the commands from streaming/README.md.
stream:
	@echo "The streaming job is not merged yet (branch a/streaming). Put its commands here."

check:
	$(PY) -m compileall -q api ui ml insights

ps:
	docker compose ps

logs:
	docker compose logs --tail=50 api ui mlflow

down:
	docker compose down
	@[ -f compose/spark-kafka.yml ] && $(CLUSTER) down || true
