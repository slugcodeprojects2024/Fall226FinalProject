# Contracts

The formats the three parts share, so A, B and C can build at the same time. Changing anything here takes a quick OK from the other two in the group chat, then a PR that updates this file.

Once a month has been processed, Part A prints the real schema from the output Parquet files into `schema_<year-month>.md` in this folder. If that file and this one disagree, the printed schema is what the data really looks like; fix whichever is wrong.

## Where the data lives

- Tables are Parquet folders under `data/silver/<table>/` and `data/gold/<table>/`, partitioned by `year_month` or `year_quarter`.
- `data/` is gitignored. Part A shares the outputs through the team's Drive folder.

## Shared definitions

**`mode`**: `yellow`, `uber` (license `HV0003`) or `lyft` (license `HV0005`). Trips from other ride-hail licenses are dropped.

**`night_type`**:
- `fri_sat`: from 6 pm Friday or Saturday until 6 am the next morning. A 2 am Saturday trip counts as Friday night.
- `weeknight`: the same hours, starting Sunday to Thursday.
- `day`: 6 am to 6 pm.

Price tables use the pickup time; wait tables use the request time.

**Zone groups** (`zone_group`, `pu_zone_group`):
- `nightlife`: bar-heavy zones, with many on-premises liquor licenses and an above-average share of trips from 12 am to 4 am on Saturday and Sunday.
- `quieter`: few licenses, below a ceiling. Excludes the airports (zones 1, 132, 138) and the unknown zones (264, 265).
- `neither`: everything in between.

The exact thresholds are set by Part A on Monday and recorded in `gold/nightlife_zones`.

**Money columns** (dollars):
- `base_passenger_fare`: the ride-hail base fare, before taxes, tolls and fees. Null for yellow.
- `rider_cost_ex_tip`: what the rider paid, without the tip.
  - Yellow: `total_amount - tip_amount`. `total_amount` is the TLC's total charged to the rider: fare, `extra`, MTA tax, tolls, improvement surcharge, congestion surcharge, airport fee and, from 2025, the CBD fee. Adding those columns up instead counts some fees twice, because VendorID 1 also puts the congestion surcharge, airport fee and CBD fee inside `extra`.
  - Ride-hail: `base_passenger_fare + tolls + bcf + sales_tax + congestion_surcharge + airport_fee + cbd_congestion_fee`
  - A fee column that is missing (`cbd_congestion_fee` before 2025) or empty counts as 0. A missing `total_amount` or `base_passenger_fare` drops the trip.
- `tip`: tip amount. Cash tips in cabs aren't recorded.
- `driver_pay`: the ride-hail driver's pay, not counting tolls or tips. Null for yellow.

**Time columns** (minutes):
- `wait_min` = pickup − request (total wait)
- `arrival_min` = on scene − request (the car gets there)
- `boarding_min` = pickup − on scene (the rider gets in)

All three are null for yellow, null when one of their times is missing, and null when negative or over 60 minutes. The trip itself is kept; only that wait column is blanked. `on_scene_ts` is the TLC field `on_scene_datetime`, renamed.

**Percentiles** (`_p10`, `_p50`, `_p90`):
- In `route_hour_prices` they are exact. Each is an actual value from the cell (nearest rank), not an interpolation between two values.
- In the wait tables they come from Spark's `percentile_approx`, accurate to within about 0.1%, because those groups hold up to millions of trips each.

**Trips that are filtered out:**
- pickups outside the file's month
- miles of 0 or less
- duration of 0 or less, or 3 hours or more
- negative fares
- pickup or drop-off zone outside 1–263

## Tables (Part A)

1. **`gold/nightlife_zones`**: `zone_id`, `zone_name`, `borough`, `on_premises_licenses`, `late_weekend_share`, `zone_group`.
2. **`gold/route_hour_prices`**:
   - Key: `pu_zone`, `do_zone`, `night_type`, `hour` (0–23, pickup), `year_quarter`, `mode`
   - Values: `trips`, `cost_p10`, `cost_p50`, `cost_p90`, `fare_p50` (median base fare; null for yellow), `driver_pay_p50` (null for yellow), `miles_p50`, `duration_p50`
   - Computed from all trips. Only cells with at least 5 trips for that mode, the same rule for every zone group.
3. **`gold/pickup_hour_totals`**: `pu_zone`, `night_type`, `hour`, `year_quarter`, `mode`, `trips`. Counts every trip with no minimum, so B can report coverage.
4. **`gold/zone_hour_waits`**:
   - Key: `pu_zone`, `night_type`, `request_hour`, `year_quarter`, `mode`, `wav_request`
   - Values: `trips`, `wait_p50`, `wait_p90`, `arrival_p50`, `boarding_p50`, `wav_match_rate`
   - Uber and Lyft only. Lyft trips with a WAV request are left out, because their request times are unreliable (see PLAN.md, "Wait-time check"). For maps and the UI.
   - `trips` counts trips with a valid wait (between 0 and 60 minutes). `night_type` and `request_hour` follow the request time.
   - `arrival_p50` and `boarding_p50` are null where on-scene times are missing: Lyft trips without a WAV request until February 2025, and partly in March 2025 (`data_quality/README.md`, section 4).
5. **`gold/group_hour_waits`**: the same columns as `zone_hour_waits`, with `zone_group` in place of `pu_zone`, computed from all trips in each group. Q1's group comparisons use this table, never combined zone medians.
6. **`silver/night_trips`**: every trip that starts in a `nightlife` zone between 10 pm and 5 am, on every night of the week, all months. Same columns as `silver/trips_sample`. B uses it for Q2, C for Q3.
7. **`silver/trips_sample`**:
   - A 2% random sample of all trips (seed 42, so reruns match), partitioned by `year_month`.
   - Columns: `mode`, `request_ts`, `on_scene_ts`, `pickup_ts`, `dropoff_ts`, `pu_zone`, `pu_zone_group`, `do_zone`, `night_type`, `hour`, `miles`, `duration_min`, `wait_min`, `arrival_min`, `boarding_min`, `base_passenger_fare`, `rider_cost_ex_tip`, `tip`, `driver_pay`, `wav_request`, `wav_match`, `shared`.
   - B trains on it.

## Streaming (Part A)

- **Kafka topic `trips.live`**: one JSON message per trip with `mode`, `request_ts`, `pickup_ts`, `pu_zone`, `do_zone`, `miles`, `rider_cost_ex_tip`, `wav_request`. The producer replays Friday Sep 25, 2026, 6 pm to 6 am.
- **`data/live/zone_stats`**, written by the streaming job: `pu_zone`, `window_start`, `trips`, `wait_p50`, `cost_per_mile_p50`, in 15-minute windows.

## Models (Part B)

MLflow registered models `fare_yellow`, `fare_rideshare`, `duration` and `wait_rideshare`, each with the alias `champion`. The API loads `models:/<name>@champion`.

## API (Part C)

- `POST /predict` takes `{pu_zone, do_zone, pickup_ts}` and returns `{cab: {p10, p50, p90}, app: {p10, p50, p90}, app_wait_min, duration_min, cheaper: "cab" | "app", model_versions}`.
- `POST /timeline` takes the same input plus `hours` (default 4) and returns one `/predict` result per hour from `pickup_ts`. It powers "Leave now or wait?".
- `GET /zones/{id}/live` returns the latest `data/live/zone_stats` row for that zone.
