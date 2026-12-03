# Team 13 plan: Last call — what does it cost to get home from a night out?

**In one line:** Friday and Saturday nights, 10 pm to 5 am, in bar-heavy zones: cab vs app price, wait time, wheelchair gap and driver pay, compared with weeknights and quieter zones. Same data and stack as our proposal.

Written Sun 2026-11-29, after Prof. Han told us that four teams are using NYC taxi data. **The project is due before Dec 3, so we finish on Wed Dec 2.** Each of us picks one of the three parts in the [work split](#work-split).

## Why we're changing the angle

Prof. Han asked for "interesting and non-trivial insights that aren't already readily available on the web." Our proposal (fare and trip-duration prediction plus hourly demand per zone) is the most common use of this data. It is the same task as the Kaggle NYC Taxi Fare Prediction and NYC Taxi Trip Duration competitions and many tutorials, and the other three teams will likely do something similar.

We keep the dataset and the whole stack from the proposal (Spark, Kafka, MLflow, FastAPI, Streamlit). We change the questions.

## The new angle

We focus on the ride home from a night out: trips that start in NYC's bar-heavy zones on Friday and Saturday nights between 10 pm and 5 am. Bars in NYC close at 4 am, so the window covers last call. We compare them with two baselines at the same hours: weeknights (Sunday to Thursday) in the same zones, and Friday and Saturday nights in quieter zones.

We use three fields most analyses skip:

- `request_datetime`: when the rider asked for the car, so we can measure how long they waited
- `wav_request_flag` and `wav_match_flag`: whether the rider asked for a wheelchair-accessible vehicle (WAV), and whether they got one
- `driver_pay` next to `base_passenger_fare`: how much of the fare reaches the driver

**Bar-heavy zones** come from a second public dataset: the NY State Liquor Authority's [current active licenses][sla], which include latitude and longitude. We count on-premises licenses in each of the 263 taxi zones. On-premises licenses include restaurants, so on their own they would also pick up Midtown office areas. We therefore keep the zones with many licenses where trips from 12 am to 4 am on Saturday and Sunday are an above-average share of the zone's week. Those are calendar days, so this counts Friday and Saturday nights after midnight.

**Quieter zones** are the comparison group: zones with few on-premises licenses, below a ceiling. They exclude the airports (Newark, JFK and LaGuardia: zones 1, 132 and 138) and the two unknown zones (264 and 265). Zones between the two thresholds belong to neither group, so borderline zones don't blur the comparison. Part A proposes both lists and the thresholds on Monday after seeing the counts.

**We still process every trip, at every hour, in every zone.** Finding the bar-heavy zones needs each zone's whole week, the two baselines need every night and every zone, and the models predict any trip at any hour. It also keeps us over the size requirement. The range is **Jan 2024 – Sep 2026** (33 months). We don't cut it shorter, because 2024 alone is under the 10 GB minimum (see [size check](#size-check-done-2026-11-29)).

### Three questions

| # | Part | Question | What's already published | What our analysis adds |
|---|---|---|---|---|
| Q1 | A | How long do app riders wait around closing time in bar-heavy zones, and is the wheelchair gap wider then? | TLC's [2024 accessibility report][tlc-wav] gives company-wide shares of WAV trips arriving within 10 minutes and says a gap with non-WAV trips remains. We found no wait-time analysis by zone or by hour of the night. | Wait time by hour on Friday and Saturday nights in bar-heavy zones, against weeknights and quieter zones, WAV vs non-WAV, plus how often a WAV request ends in a non-accessible car. |
| Q2 | B | When is a cab cheaper than Uber or Lyft leaving those zones, hour by hour from 10 pm to 5 am? | A 2015 study ([MIT Technology Review][mit]) ran 2013 taxi trips through Uber's 2014 fare formula, with no surge pricing, at all hours. | Recorded fares on both sides, hour by hour on Friday and Saturday nights, against weeknights and quieter zones, plus how often a cab is even an option in each bar-heavy zone. |
| Q3 | C | When late-night fares rise above normal, how much of the extra reaches the driver? | The [UCLA Labor Center][ucla] found the platforms' share of base fares rose from 9% (Feb 2019) to 20.7% (Apr 2022), citywide and across all hours. | How much of an above-normal fare reaches the driver on Friday and Saturday nights in bar-heavy zones, against weeknights and quieter zones, by platform and hour, 2024–2026. |

**Where and when nightlife trips happen is already published.** Todd Schneider's [2015 analysis][schneider] mapped late-night taxi pickups at nightlife spots. A [Fall 2025 class project][sta9750] compared hourly rideshare trip counts in nightlife ZIP codes with other areas. It has no prices, wait times, wheelchair trips, driver pay or models. So we don't headline trip volume. Our findings are about cost, waiting and who gets paid.

**Q1 method.** Split the wait in two:
- Arrival = `on_scene_datetime − request_datetime`: the car gets there.
- Boarding = `pickup_datetime − on_scene_datetime`: the rider gets in.

Boarding can take longer for wheelchair users, so a single request-to-pickup number would mix the two. Report the total too. Bucket waits by the hour of the request, not the pickup. Drop negative waits and waits over 60 minutes (likely scheduled rides). Compare each hour from 10 pm to 5 am on Friday and Saturday nights in bar-heavy zones with the same hour on weeknights in those zones and on Friday and Saturday nights in quieter zones. A WAV request that ends in a non-accessible car is `wav_request_flag = Y` and `wav_match_flag = N`.

WAV requests are rare, so compare the zone groups as a whole, by hour, and hide any cell with too few trips. Group figures come from `gold/group_hour_waits`, computed from all trips in the group, because medians and 90th percentiles of single zones can't be combined into a group figure.

The [wait-time check](#wait-time-check-done-2026-11-29) found two data problems that shape this:
- Lyft's WAV request times are unreliable, so the wheelchair gap uses Uber trips only.
- Lyft left `on_scene_datetime` empty for regular trips in June 2024, so the arrival and boarding split uses Uber trips. Totals cover both platforms.

**Q2 method.** Compare rider cost without tips on both sides, because cash tips in cabs are not recorded.
- Yellow: `total_amount - tip_amount`, the TLC's own total. Summing the fee columns double-counts for VendorID 1 (see [contracts/README.md](contracts/README.md)).
- Ride-hail: `base_passenger_fare + tolls + bcf + sales_tax + congestion_surcharge + airport_fee + cbd_congestion_fee`

Compare Uber and Lyft separately with cabs. The comparison unit is a cell: pickup zone, drop-off zone, hour, night type and quarter. Use only cells where each mode has at least 5 trips. Do this for Friday and Saturday nights in bar-heavy zones, then for weeknights and for quieter zones. To sum up a group, weight the cell differences by a fixed set of trip counts, so groups and quarters are compared on the same mix of trips. Never average medians across cells. Report coverage: the share of trips that fall in cells meeting the rule, using `gold/pickup_hour_totals`. Also report the share of late-night trips that are cabs in each zone. Some nightlife zones, especially outside Manhattan, may have almost no late-night cabs. There the answer is "there's no cab to compare", and we report that rather than hide it. The fare models fill in routes with too few trips and power the UI. The 2026 yellow files have a new `request_source` column; check the data dictionary, since it may separate street hails from app hails.

**Q3 method.** Use the base fare (`base_passenger_fare`), not the rider's total, which also includes taxes, tolls and fees that never reach the driver.
- **Normal fare:** the route's median base fare at the same hour, on the same kind of night, in the same quarter. A computes it from all trips as `fare_p50` in `gold/route_hour_prices`. C joins it onto each trip, so the thin 2% sample only supplies individual trips, never the baseline.
- **Fare premium:** the trip's base fare minus the normal fare.
- **Pass-through:** how much driver pay rises per extra dollar of premium. Control for trip miles and minutes. NYC's minimum driver pay depends on both, so without them a slow trip would look like a higher fare being shared with the driver.

Compare Friday and Saturday nights in bar-heavy zones (`silver/night_trips`) with weeknights and with quieter zones (`silver/trips_sample`). Use the same minimum trip count for every group. Split by platform: Uber is `HV0003`, Lyft is `HV0005`. Exclude shared rides. We say "above-normal fare", not "surge" (see [limits](#limits)).

### Limits

- The data only holds completed trips, so requests that never got a car are invisible.
- Trip records don't show who was drinking. A 2 am trip from a bar-heavy zone may be a bartender or a resident going home.
- The license list is a current snapshot. Bars that closed since 2024 are missing, and newer ones are counted.
- The public data doesn't flag surge pricing, driver bonuses or premium products like Uber Black.
- Lyft's WAV request times are unreliable, so the wheelchair gap covers Uber only.
- Cash tips in cabs aren't recorded, so price comparisons leave tips out on both sides.
- The Spark cluster runs in Docker on one laptop. The same job runs unchanged on a cloud cluster.

### What stays and what changes

| Part | Proposal | Now |
|---|---|---|
| Data | Yellow, green and ride-hail, 2019–2024 | Yellow and ride-hail, Jan 2024 – Sep 2026, all hours; NY State liquor licenses to find bar-heavy zones; no green |
| Batch (Spark) | Clean, join zones, features | Same, plus wait time, rider cost without tips, driver share, the nightlife-zone table, and every late-night trip from nightlife zones |
| Streaming (Kafka + Spark) | Replay recent months, live demand per zone | Replay a Friday night from Sep 2026; live trips, wait time and price per nightlife zone in 15-minute windows |
| Model 1 | Fare and duration predictor | Fare range (10th, 50th, 90th percentile) and travel time for a cab and for an app, on any route and at any hour |
| Model 2 | Hourly demand per zone | Ride-hail wait time by zone, hour and platform |
| UI (Streamlit) | Pick two zones, see fare, time and demand | "Cab or app?" for the ride home; **"Leave now or wait?"**: typical price and wait for the same trip over the next few hours; live nightlife zone panel; one page per question |
| MLflow, FastAPI | As proposed | Same |

## Requirements check

Every item from the assignment, how we meet it, who owns it, and what goes in the report as proof. Nothing required is a stretch goal.

| Requirement | How we meet it | Owner | Proof in the report |
|---|---|---|---|
| Public dataset, at least 10 GB after decompression | NYC TLC yellow and ride-hail, Jan 2024 – Sep 2026, all hours: about 18 GB compressed, about 23 GB uncompressed. Plus NY State liquor licenses | A | Size and row-count table written by the pipeline |
| Genuinely large-scale, needs distributed processing | An estimated 700–800 million trips; 23 GB uncompressed is more than a 16 GB laptop's memory. Spark runs as a cluster (one master, two workers), not in local mode | A | Spark UI screenshots (executors, tasks, shuffle); memory estimate for one machine vs the cluster run |
| 1. Data processing (batch and/or streaming) | Both. Spark batch jobs for the history; Kafka replay and Spark Structured Streaming for live nightlife zone stats | A | Spark UI and streaming output screenshots |
| 2. Machine learning model | Fare range and travel time for cab and app; ride-hail wait time. XGBoost on Spark, compared with a simple lookup baseline | B | MLflow runs, evaluation table |
| 3. Model deployment | Models registered in MLflow with the alias `champion`; FastAPI loads them and runs in Docker | B registers, C serves | MLflow registry and FastAPI `/docs` screenshots |
| 4. Frontend / lightweight UI | Streamlit: "Cab or app?", "Leave now or wait?", live nightlife zone panel, one page per question | C | UI screenshots |
| 5. Reproducibility | Docker Compose for every service, pinned versions, `make` commands, every ETL and training run logged in MLflow, fresh-clone test on Wednesday | C leads; each part covers its own code | README steps, MLflow screenshots |
| 6. GitHub repository with README.md | One branch and PR per task, everyone commits, README with setup and findings | Everyone; C writes the README | Repo link, Contributors page |
| Prof. Han's note: non-trivial insights | Q1, Q2 and Q3 above | Q1 A, Q2 B, Q3 C | Charts and findings for each question |
| Report format, screenshots | Each section has an owner (see the work split); everyone screenshots their own part | C assembles | The report |

### Size check (done 2026-11-29)

- Ride-hail files are 458–533 MB per month in the months checked (2019-02, 2022-06, 2024-06, 2025-06, 2026-03, 2026-06, 2026-08, 2026-09). Yellow files are 60–103 MB.
- Sep 2026 uncompressed, by Parquet's own count: 0.62 GB of ride-hail trips and 0.10 GB of yellow. Over 33 months that is about 23 GB. 2024 alone would be about 8.5 GB, under the minimum.
- Sep 2026 alone holds 20,987,681 ride-hail trips and 3,876,044 yellow trips (read from the Parquet file footers).
- Sep 2026 is the latest published month (Oct 2026 is not up yet).

The pipeline logs the exact size and row count of every month it processes, which closes the open checkbox in the proposal.

### Wait-time check (done 2026-11-29)

Median minutes, all zones and hours, read from the TLC files. Uber is `HV0003`, Lyft is `HV0005`.

| Month | Platform | WAV requested | Trips | `on_scene_datetime` filled | Arrival | Boarding | Total | Pickup before request |
|---|---|---|---|---|---|---|---|---|
| Jun 2024 | Uber | No | 15,119,867 | 100% | 3.2 | 0.6 | 4.1 | 0.7% |
| Jun 2024 | Uber | Yes | 38,165 | 100% | 6.0 | 2.5 | 8.9 | 1.7% |
| Jun 2024 | Lyft | No | 4,946,920 | 0% | — | — | 4.4 | 1.4% |
| Jun 2024 | Lyft | Yes | 18,274 | 100% | −5.5 | 1.0 | −4.7 | 57.3% |
| Sep 2026 | Uber | No | 15,368,618 | 100% | 3.6 | 0.7 | 4.5 | not measured |
| Sep 2026 | Uber | Yes | 43,937 | 100% | 4.6 | 2.7 | 7.8 | not measured |
| Sep 2026 | Lyft | No | 5,550,108 | 100% | 3.5 | 0.7 | 4.7 | not measured |
| Sep 2026 | Lyft | Yes | 25,018 | 100% | −6.0 | 1.8 | −3.2 | over half (the median is negative) |

What this means:
- Splitting arrival and boarding matters. Boarding adds about 2 minutes to Uber wheelchair trips in both months.
- More than half of Lyft's WAV-request trips show the pickup before the request, so those request times can't be used for waits.
- Lyft left `on_scene_datetime` empty for regular trips in June 2024 but filled it in Sep 2026. A's data quality report checks every month.

These are citywide figures over all hours, so they are checks, not findings.

### Where Spark runs

A Spark standalone cluster in Docker Compose: one master and two workers, using the official `apache/spark:3.5.9-python3` image. Kafka runs alongside it (official `apache/kafka:4.3.2` image, no ZooKeeper needed). Both live in `compose/spark-kafka.yml`, which the main `docker-compose.yml` includes, so parts A and C never edit the same file. Anyone can start everything with one command, which also covers reproducibility.

A laptop with about 20 GB free can't hold the full ~18 GB of raw files plus outputs. So the batch job takes six months at a time (about 3.5 GB), lined up with quarters (January–June and July–December), and deletes the raw files after each batch. Each batch still runs across both workers. Every output table is keyed by month or quarter, and no quarter is split across two batches, so the batches produce the same result as one big run. If someone has cloud credits (Dataproc, EMR or Databricks), the same job can run the whole range in one go there.

Part A shares the output tables with the team through a shared Drive folder. Data never goes into git.

## Work split

Each part has its own folders, its own question and its own report sections, so each person's commits are clearly theirs.

| | A — Data processing | B — Models | C — Serving, UI and reproducibility |
|---|---|---|---|
| **Owner** | Rahil | Derek | Mansi |
| **Folders** | `ingestion/`, `etl/`, `streaming/`, `data_quality/`, `insights/q1_closing_time_waits/`, `compose/spark-kafka.yml` | `ml/`, `insights/q2_cab_or_app/` | `api/`, `ui/`, `insights/q3_driver_share/`, `docker-compose.yml` (MLflow, API and UI, plus an include of A's file), `Makefile`, `README.md` |
| **Builds** | Download script; nightlife-zone table from liquor licenses; Spark batch jobs; summary tables; late-night trips table; 2% trip sample; data quality report; Kafka replay and Spark Structured Streaming job; ETL runs logged in MLflow | Lookup baseline; fare and travel-time models for cab and app; wait-time model; MLflow tracking and registry; evaluation | FastAPI service; Streamlit app with "Cab or app?", "Leave now or wait?" and the live panel; Docker Compose for MLflow, API and UI; Makefile; README |
| **Question** | Q1: waiting at closing time | Q2: cab or app at night | Q3: the driver's share at night |
| **Report sections** | Dataset(s), Tables | Problem Statement | System Diagram; assembles the report |
| **Screenshots** | Spark UI, data quality output, streaming output | MLflow runs and registry, evaluation charts | FastAPI `/docs`, every UI page, `docker compose ps` |
| **Stretch** | Extend back to Feb 2019 | Tuning | CI on each PR |

Everyone writes the Implementation Details for their own part. We write the Team Introduction, Lessons, Future Work and Conclusion together.

Streaming sits in part A because it reuses A's wait-time and cost logic, and A can build it on Monday while the batch job runs.

The checklist for each part is in [tasks/todo.md](tasks/todo.md).

## Contracts

The shared table, Kafka, MLflow and API formats, with every column definition, are in [contracts/README.md](contracts/README.md). They let all three of us start at once. Changing one takes a quick OK from the other two in the group chat, then a PR that updates that file.

Until the full range is processed, B and C build against June 2024 (`2024-06`). A ships that month first.

## How we commit

- One branch per task, prefixed with your part: `a/batch-job`, `b/fare-model`, `c/predict-endpoint`. Open a PR into `main` and have one teammate review it. Nobody pushes to `main` directly (the only exception was the first commit, because the repo was empty).
- Before your first commit, set `git config user.email` to the email on your GitHub account. Otherwise GitHub won't count the commits as yours.
- Commit small and push at least once a day, so the history shows each person's work across the days. GitHub's Insights → Contributors page shows who built what.
- Never commit data, `mlruns/` or `.env`.
- Notebooks are fine for exploring in your `insights/` folder, but every number in the report must come from a script someone else can rerun.

## Schedule

| Day | Part A | Part B | Part C |
|---|---|---|---|
| **Sun Nov 29, tonight** | Push the repo skeleton and contracts. Spark cluster in Compose. Download liquor licenses and the taxi zone shapefile. Batch job working on 2024-06 | Python environment (PySpark, XGBoost, MLflow). Training script that reads the sample schema | Compose services for MLflow, API and UI. `/predict` returning placeholder numbers |
| **Mon Nov 30** | Propose the nightlife-zone list in the morning. Share the 2024-06 outputs by noon. Start the full run in six-month batches. While it runs: Kafka replay and the streaming job. Data quality report | Lookup baseline. First fare models on 2024-06, logged to MLflow and registered | API loads the `champion` models. "Cab or app?" page. Q3 first pass on 2024-06 |
| **Tue Dec 1** | Share the full outputs. Q1 analysis and charts. Write Dataset(s) and Tables | Retrain all models on the full sample and evaluate them against the baseline. Q2 analysis and charts | `/timeline` and the "Leave now or wait?" page. Live panel. One page per question. Q3 on the full data |
| **Wed Dec 2** | Screenshots and report sections | Screenshots, Problem Statement, model results | System Diagram, final README, screenshots; assemble the report |

**Sunday night, everyone:** agree on this plan and pick your part in the group chat, send the reply to Prof. Han, set your git email, and make your first commit.

**Wednesday, everyone:** code freeze at noon. Someone who didn't write the code runs the repo from a fresh clone, following only the README. Write the report in the afternoon and submit in the evening.

## Open decisions

1. The bar-heavy and quieter zone lists and their thresholds (A proposes them Monday morning; B and C OK them in the group chat).
2. The exact submission time and what we submit (report format, where the GitHub link goes).

## Sources

- [NYC TLC trip record data][tlc] (trip files and the taxi zone shapefile) and the [ride-hail data dictionary][hvfhs-dict]
- [NY State Liquor Authority: current active licenses][sla]
- [MIT Technology Review (2015): data mining reveals when a yellow taxi is cheaper than Uber][mit]
- [TLC FHV annual accessibility report 2024][tlc-wav]
- [UCLA Labor Center: Uber and Lyft are pocketing a larger share of passenger fares for NYC trips][ucla]
- [Todd Schneider (2015): Analyzing 1.1 billion NYC taxi and Uber trips][schneider]
- [STA 9750 Fall 2025 group project: How nightlife shapes New York City][sta9750]

[tlc]: https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page
[hvfhs-dict]: https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_hvfhs.pdf
[sla]: https://catalog.data.gov/dataset/current-liquor-authority-active-licenses
[mit]: https://www.technologyreview.com/2015/03/16/73233/data-mining-reveals-when-a-yellow-taxi-is-cheaper-than-uber/
[tlc-wav]: https://www.nyc.gov/assets/tlc/downloads/pdf/fhv_annual_accessibility_report_2024.pdf
[ucla]: https://labor.ucla.edu/press-release/ucla-labor-center-report-finds-that-uber-lyft-are-pocketing-a-larger-share-of-passenger-fares-for-nyc-trips
[schneider]: https://toddwschneider.com/posts/analyzing-1-1-billion-nyc-taxi-and-uber-trips-with-a-vengeance/
[sta9750]: https://dolmadev.github.io/STA9750-2025-FALL/Group_Project.html
