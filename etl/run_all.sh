#!/usr/bin/env bash
# Build every table for a range of quarters, one quarter at a time:
# download the raw files, run the Spark batch job, then delete the raw files.
#
#   etl/run_all.sh                   # 2024-Q1 to 2026-Q3
#   etl/run_all.sh 2025-Q1 2026-Q3   # resume from 2025-Q1
#   DRY_RUN=1 etl/run_all.sh         # print the steps without running them
#
# Needs the zone groups first (etl/README.md). On a Mac, keep it awake on
# AC power with the lid open: caffeinate -is etl/run_all.sh
set -euo pipefail
cd "$(dirname "$0")/.."

FIRST=${1:-2024-Q1}
LAST=${2:-2026-Q3}
KEEP_RAW=${KEEP_RAW:-2026-09}   # left on disk for the Kafka replay
MIN_FREE_GB=${MIN_FREE_GB:-8}   # free disk needed before each Spark run, for shuffle files
PY=.venv/bin/python
COMPOSE=(docker compose -f compose/spark-kafka.yml)

run() { echo "+ $*"; [[ -n ${DRY_RUN:-} ]] || "$@"; }
free_gb() { df -Pk . | awk 'NR == 2 { print int($4 / 1048576) }'; }
quarters() {   # every quarter from $1 to $2, like 2024-Q1
  local y=${1%-Q*} q=${1#*-Q} last_y=${2%-Q*} last_q=${2#*-Q}
  while (( y < last_y || (y == last_y && q <= last_q) )); do
    echo "$y-Q$q"
    if (( q == 4 )); then y=$((y + 1)); q=1; else q=$((q + 1)); fi
  done
}

for arg in "$FIRST" "$LAST"; do
  [[ $arg =~ ^[0-9]{4}-Q[1-4]$ ]] || { echo "Quarters look like 2024-Q1, got $arg"; exit 1; }
done
[[ -f data/gold/nightlife_zones/zones.parquet ]] || {
  echo "No zone groups yet. Build them first: see etl/README.md."; exit 1; }

run "${COMPOSE[@]}" up -d spark-master spark-worker-1 spark-worker-2 spark-history   # Kafka is only for streaming
if [[ -z ${DRY_RUN:-} ]]; then
  for _ in $(seq 30); do
    curl -s localhost:8080/json/ | grep -q '"aliveworkers" *: *2' && break
    sleep 2
  done
  curl -s localhost:8080/json/ | grep -q '"aliveworkers" *: *2' || {
    echo "The Spark workers didn't register. Check: ${COMPOSE[*]} logs"; exit 1; }
fi

qtr=""
trap 'echo "Stopped during $qtr. Fix the problem, then resume with: etl/run_all.sh $qtr $LAST"' ERR

for qtr in $(quarters "$FIRST" "$LAST"); do
  y=${qtr%-Q*}; q=${qtr#*-Q}
  months=()
  for m in $((3 * q - 2)) $((3 * q - 1)) $((3 * q)); do months+=("$(printf '%s-%02d' "$y" "$m")"); done
  echo "=== $qtr: ${months[0]} to ${months[2]}, started $(date '+%a %H:%M')"

  run "$PY" ingestion/download.py trips --start "${months[0]}" --end "${months[2]}"
  if (( $(free_gb) < MIN_FREE_GB )); then
    echo "Only $(free_gb) GB free; a quarter needs about $MIN_FREE_GB GB for Spark's shuffle files."
    echo "Free some space, then resume with: etl/run_all.sh $qtr $LAST"
    exit 1
  fi
  run "${COMPOSE[@]}" exec -T spark-master /opt/spark/bin/spark-submit \
    /opt/app/etl/batch_job.py --start "${months[0]}" --end "${months[2]}"

  for ym in "${months[@]}"; do
    if [[ $ym == "$KEEP_RAW" ]]; then echo "Keeping the $ym raw files for the Kafka replay"; continue; fi
    run "$PY" ingestion/download.py delete --start "$ym" --end "$ym"
  done
  echo "=== $qtr done $(date '+%a %H:%M'), $(free_gb) GB free"
done
echo "All quarters from $FIRST to $LAST are done."
