# Dataset(s) and Tables (Part A, for the final report)

Paste-ready text for the report's "Dataset(s)" and "Tables" sections. Every number comes from `data_quality/README.md` (written by `data_quality/quality_report.py`), the batch job's run records in `data/runs/`, or `contracts/zone_groups.md`. Rerun those scripts before pasting if the data is rebuilt.

---

## Dataset(s)

We combine four public datasets, covering January 2024 to September 2026:

| Dataset | Publisher | What we use | Size |
|---|---|---|---|
| Yellow taxi trip records, 33 monthly files | NYC Taxi & Limousine Commission (TLC) | Pickup and drop-off time and zone, distance, fare, total charged, tip | 123,471,721 trips, 2.10 GB |
| High-volume for-hire vehicle (HVFHV) trip records, 33 monthly files: Uber (license HV0003) and Lyft (HV0005) | TLC | Request, on-scene, pickup and drop-off times, zones, distance, duration, base fare and fees, tip, driver pay, wheelchair (WAV) request and match flags | 672,234,524 trips, 16.33 GB |
| Active liquor licenses, downloaded Nov 30, 2026 | NY State Liquor Authority | On-premises licenses (bars, cabarets, clubs, food and beverage businesses, restaurants) and their map points | 24,820 NYC licenses, 13,598 on-premises |
| Taxi zones: shapefile and lookup | TLC | Zone boundaries, names and boroughs, to place each license in a zone | 263 zones, plus 2 for unknown and outside NYC |

The trip records come as monthly Parquet files: 795,706,245 records and 18.43 GB on disk, 23.2 GB as uncompressed Parquet. Loaded into memory, they would take about 165 GB, against 16 GiB of RAM on the laptop that processed them. Even the largest quarter, 2025-Q4, would need about 15.9 GB. So the batch job runs on Spark, one quarter at a time, reading only the columns it needs (`data_quality/README.md`, section 6).

The HVFHV files are the only public source with the time a ride was requested, which gives the wait. They also record when the car arrived on scene, which splits the wait into arrival and boarding, and whether the rider asked for a wheelchair-accessible vehicle. The yellow taxi files give the cab price. The liquor licenses define the "nightlife" (bar-heavy) zones.

**Cleaning.** The batch job keeps a trip only if:
- it is a yellow cab, Uber or Lyft trip;
- the pickup falls in the file's month;
- the distance is above 0;
- the duration is above 0 and under 3 hours;
- the fare and the rider's cost are not negative;
- both zones are between 1 and 263.

It kept **757,282,440 trips (95.2%)**: Uber 470,024,881, Lyft 172,408,980 and yellow 114,848,579. The share kept was steady for app trips (95.2% to 96.1% per quarter). For yellow cabs it ranged from 89.0% to 96.1%, lowest in the four 2025 quarters.

We checked every row of September 2026, the one month whose raw files are still on disk:
- **App trips:** almost every dropped trip ended outside New York City (1,006,043 of 1,007,202 with a zone outside 1–263 had drop-off zone 265).
- **Yellow trips:** most were dropped for a distance of 0 (3.80%) or a duration of 0 or 3 hours or more (1.27%).

**Data quality findings that shape the analysis** (`data_quality/README.md`):
- **Only completed trips are recorded.** No completed wheelchair request got a non-accessible car: 0 cases in a 2% sample of all 33 months, and 0 in every row of September 2026. A request that found no accessible car never became a trip, so the data cannot show how often wheelchair requests go unserved. We measure the wheelchair gap through waits instead. Uber wheelchair requests had a median request-to-pickup time of 7.9 minutes in the sample, against 4.0 minutes for other Uber trips.
- **Lyft's on-scene time is missing for most of 2024 and early 2025.** For Lyft trips without a wheelchair request, `on_scene_datetime` is empty until February 2025, 84.5% filled in March 2025, and filled from April 2025. Uber's is filled in every month. So the split of the wait into arrival and boarding is for Uber only before April 2025.
- **Lyft wheelchair requests have unreliable request times.** The pickup comes before the request in 52.2% of sampled trips, so these trips are left out of every wait table. For Uber wheelchair requests it is 2.5%.
- **Waits over 60 minutes are rare:** at most 0.020% of trips in any platform and wheelchair group. Wait tables keep waits between 0 and 60 minutes.
- **Tips:** cash tips in cabs are not recorded, so prices are compared without tips. A cab costs `total_amount - tip_amount`, the TLC's total charged minus the tip. An Uber or Lyft trip costs the base fare plus tolls, fees and taxes.
- **Column completeness:** in the raw files from August 2024 on, the only column we use that has nulls is `on_scene_datetime`. All the other timestamp, zone and fare columns we read are complete. The January–July 2024 files carry no column statistics, so this check doesn't cover them.

## Tables

The Spark batch job (`etl/batch_job.py`) turns the raw files into two silver tables of single trips and four gold tables of aggregates. `etl/nightlife_zones.py` builds the zone groups, and the Spark Structured Streaming job writes the live table. The batch job ran in 11 quarterly batches, 161 minutes in all, on a Spark cluster with 2 workers of 2 GB and 3 cores each. The gold tables take 235.6 MB, 1.3% of the 18.43 GB of raw files.

| Table | One row per | Rows | Size | Used for |
|---|---|---|---|---|
| `gold/nightlife_zones` | Taxi zone: on-premises licenses, share of trips from 12 am to 4 am on Saturday and Sunday, zone group | 265 | 12 KB | The zone groups (22 nightlife, 131 quieter, 112 neither): every other table, the API's zone lists, Q2 and the models' zone features |
| `gold/route_hour_prices` | Pickup zone, drop-off zone, night type, pickup hour, quarter and mode, for cells with at least 5 trips | 14,027,929 | 229.5 MB | Rider cost (10th, 50th, 90th percentile), median base fare, driver pay, miles and duration: the models' baseline, Q2 and Q3 |
| `gold/pickup_hour_totals` | Pickup zone, night type, hour, quarter and mode | 298,156 | 1.4 MB | Trip counts with no minimum: the zone groups and coverage |
| `gold/zone_hour_waits` | Pickup zone, night type, request hour, quarter, mode and wheelchair request | 277,201 | 4.6 MB | Median and 90th-percentile wait, arrival and boarding per zone: the models' wait baseline |
| `gold/group_hour_waits` | The same, per zone group instead of zone | 3,564 | 129 KB | Q1: closing-time waits in bar-heavy zones vs quieter zones and weeknights |
| `silver/night_trips` | Trip starting in a nightlife zone between 10 pm and 5 am, any night of the week | 43,283,150 | 1.41 GB | Model training (more late-night trips) and Q3 (driver share) |
| `silver/trips_sample` | Trip, in a 2% random sample of all kept trips (seed 42) | 15,139,794 | 569.0 MB | Model training, Q3, the data quality checks |
| `live/zone_stats` | Pickup zone and 15-minute window of a replayed Friday night, from Kafka | 11,482 | 698 KB | The live zone panel |

**Definitions shared by every table** (`contracts/README.md`):
- **Night type:** `fri_sat` runs from 6 pm Friday or Saturday to 6 am the next morning, so a 2 am Saturday trip counts as Friday night. `weeknight` covers the same hours starting Sunday to Thursday, and `day` runs from 6 am to 6 pm. Price tables use the pickup time; wait tables use the request time.
- **Zone groups:** a nightlife zone has at least 102 on-premises licenses (the top 15% of zones) and a share of trips from 12 am to 4 am on Saturday and Sunday above the citywide 5.65%, measured on June 2024 trips. A quieter zone has at most 23 licenses (the bottom 50%). The airports and the two unknown zones belong to neither group.
- **Waits:** the wait is pickup minus request. Arrival is on-scene minus request, and boarding is pickup minus on-scene. A wait outside 0 to 60 minutes is left blank, but the trip is kept.
- **Percentiles:** exact in `route_hour_prices`, each an actual value from the cell. The wait tables use Spark's `percentile_approx`, accurate to about 0.1%, because their groups hold up to millions of trips. Group figures come from all trips in the group, never from combined zone medians.
- **Partitions:** every batch table is partitioned by month or quarter, so rerunning a batch replaces only its own partitions.
