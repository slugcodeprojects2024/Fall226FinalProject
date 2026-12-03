# Team 13 checklist (due before Dec 3)

The reasons, contracts, requirements check and schedule are in [PLAN.md](../PLAN.md). Tick items off in the same PR that does the work. Stretch items start only once all your other items work.

## Everyone, Sunday night (Nov 29)

- [ ] Agree on the angle and the three questions, and each pick a part in the group chat
- [ ] Send the reply to Prof. Han
- [ ] Set `git config user.email` to your GitHub email
- [ ] First commit: a README in your own folder with your plan

## Part A: Data processing (owner: Rahil)

Sunday
- [x] Repo skeleton: `.gitignore` (data/, mlruns/, .env), `contracts/`, README stub, folders for each part
- [x] Spark cluster in `compose/spark-kafka.yml`: one master, two workers (`apache/spark:3.5.9-python3`)
- [x] Download the liquor licenses and the taxi zone shapefile
- [x] Download script: a range of months, in batches, deletes raw files once processed
- [x] Batch Spark job → `gold/route_hour_prices` (with `fare_p50`), `gold/pickup_hour_totals`, `gold/zone_hour_waits`, `gold/group_hour_waits`, `silver/trips_sample` (with `base_passenger_fare` and `on_scene_ts`); waits bucketed by request hour; logs size and rows per month and the run itself to MLflow

Monday
- [x] `gold/nightlife_zones`: on-premises licenses per zone and each zone's share of trips from 12 am to 4 am on Saturday and Sunday; bar-heavy and quieter groups (quieter: below a license ceiling, no airports or unknown zones); post both lists and the thresholds in the group chat in the morning
- [x] Share the 2024-06 outputs with B and C by noon
- [x] Print the final June 2024 schema from the output Parquet files into `contracts/` and send it to Derek
- [x] Run Jan 2024 – Sep 2026 in quarterly batches on the cluster (`etl/run_all.sh`), adding `silver/night_trips`
- [x] Kafka in `compose/spark-kafka.yml` (`apache/kafka:4.3.2`); producer that replays a Friday night from Sep 2026 to `trips.live`
- [x] Spark Structured Streaming job → `live/zone_stats` in 15-minute windows
- [x] Data quality report: rows per month, nulls, negative fares, wait outliers; for each platform, WAV flag and month, how full `on_scene_datetime` is and the share of pickups before the request (`data_quality/README.md`)

Tuesday
- [x] Share the full outputs (Drive folder)
- [x] Size and row-count table for the whole range, plus the memory estimate for one machine (`data_quality/README.md`)
- [x] Q1 charts from `gold/group_hour_waits`: arrival, boarding and total wait by request hour, 10 pm to 5 am, on Friday and Saturday nights in bar-heavy zones vs weeknights and quieter zones; WAV vs non-WAV (Uber only); WAV requests that got a non-accessible car (dropped: the TLC files hold only completed trips, so every completed WAV request shows an accessible car; the README explains this under Q1)
- [x] Write Dataset(s) and Tables (`report/datasets_and_tables.md`)
- [ ] Stretch: run Feb 2019 – Dec 2023 overnight

Wednesday
- [ ] Screenshots: Spark UI (executors, tasks, shuffle), data quality output, streaming output

## Part B: Models (owner: Derek)

Sunday
- [ ] Environment: PySpark, XGBoost, MLflow
- [ ] Training script that reads `silver/trips_sample` and runs on the Spark cluster

Monday
- [ ] Baseline: median cost per route, hour and night type from `gold/route_hour_prices`
- [ ] `fare_yellow` and `fare_rideshare` (10th, 50th, 90th percentile) on 2024-06; log to MLflow; register as `champion`

Tuesday
- [ ] Retrain on the full sample, adding `duration` and `wait_rideshare` (without Lyft WAV requests); register all four as `champion`
- [ ] Evaluate against the baseline, overall and for late-night trips: error, and how often the real fare falls inside the 10th–90th range
- [ ] Q2 charts: hour by hour, 10 pm to 5 am, on Friday and Saturday nights, where a cab is cheaper than Uber and than Lyft and by how much, vs weeknights and quieter zones; cells with 5+ trips per mode, fixed weights, coverage from `gold/pickup_hour_totals`; share of late-night trips that are cabs in each bar-heavy zone
- [ ] Stretch: tuning

Wednesday
- [ ] Write Problem Statement and the model results
- [ ] Screenshots: MLflow runs and registry, evaluation charts

## Part C: Serving, UI and reproducibility (owner: Mansi)

Sunday
- [ ] `docker-compose.yml` services for MLflow, API and UI, with an `include` of `compose/spark-kafka.yml`
- [ ] `POST /predict` returning placeholder numbers

Monday
- [ ] API loads the `champion` models from MLflow
- [ ] "Cab or app?" page: pick a pickup zone, a drop-off zone and a time; see cab vs app price, travel time and app wait
- [ ] Q3 first pass on 2024-06

Tuesday
- [ ] `POST /timeline` and the "Leave now or wait?" page: price and wait for the same trip over the next few hours
- [ ] `GET /zones/{id}/live` and a live nightlife zone panel
- [ ] One page per question (Q1, Q2, Q3) with the charts
- [ ] Q3: join `fare_p50` onto each trip; pass-through of the base-fare premium to driver pay, controlling for miles and minutes; Friday and Saturday nights in bar-heavy zones vs weeknights (`silver/night_trips`) and quieter zones (`silver/trips_sample`), by platform, with the same minimum trip count for every group
- [ ] Makefile: `make up`, `make pipeline`, `make train`, `make stream`
- [ ] Stretch: CI (lint and tests on each PR)

Wednesday
- [ ] System Diagram and final README
- [ ] Screenshots: FastAPI `/docs`, every UI page, `docker compose ps`
- [ ] Assemble the report

## Wednesday Dec 2, everyone

- [ ] Code freeze at noon
- [ ] Someone who didn't write the code runs the repo from a fresh clone, following only the README
- [ ] Every number in the report comes from a script in the repo
- [ ] Every row of the requirements check in PLAN.md has its proof in the report
- [ ] Lessons, Future Work and Conclusion written together
- [ ] Submit the report and the GitHub link
