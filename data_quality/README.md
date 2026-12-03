# Data quality (Part A, Rahil)

How clean the TLC trip files are, what the batch job drops and why, how far the wait and wheelchair (WAV) fields can be trusted, how big the data is at each layer, and how much memory it would take on one machine. Everything below is written by `quality_report.py`; the tables are also in `out/` as CSV.

```bash
.venv/bin/python data_quality/raw_footer_stats.py   # raw null counts from the TLC file footers (internet, about 1 minute)
.venv/bin/python data_quality/quality_report.py     # everything else, from local files (about 20 seconds)
```

To rerun it you need `.venv` (`requirements-a.txt`), the silver and gold tables (Part A's zips), and the September 2026 raw files (kept by `etl/run_all.sh`, or `.venv/bin/python ingestion/download.py trips --start 2026-09 --end 2026-09`).

**Sources, and what each one covers.** The raw files are deleted after each batch, so no single source covers everything:

| Source | Covers | Used for |
|---|---|---|
| `data/runs/batch_*.json` (batch job run records; copies in `inputs/runs/`) | every file, Jan 2024 – Sep 2026 | rows read and kept |
| `data/raw/manifest.csv` (download script; copy in `inputs/manifest.csv`) | every file | rows and bytes of the raw files |
| Parquet footers of the raw files, read over HTTP (`raw_footer_stats.py`) | Aug 2024 – Sep 2026; the Jan – Jul 2024 files carry no column statistics | nulls per column, lowest values |
| Raw files for Sep 2026, every row | one month | why rows are dropped, exact negative counts, a check of the sample |
| `silver/trips_sample`: a 2% random sample of the kept trips (seed 42) | every month | waits, `on_scene_datetime`, WAV flags by month |

## 1. Rows read and kept

The full run read **795,706,245** trip records and kept **757,282,440** (95.2%), in 11 quarterly batches that took 161 minutes in all. Kept counts are recorded per batch, not per month; rows read per month are in `out/rows_read_by_month.csv`.

| Quarter | Yellow read | Yellow kept | App read (Uber + Lyft) | Uber kept | Lyft kept | App kept | Minutes |
|---|---|---|---|---|---|---|---|
| 2024-Q1 | 9,554,778 | 95.5% | 60,303,866 | 42,730,514 | 15,224,078 | 96.1% | 15.9 |
| 2024-Q2 | 10,777,315 | 96.1% | 60,560,802 | 43,559,825 | 14,446,818 | 95.8% | 11.6 |
| 2024-Q3 | 9,689,116 | 95.2% | 57,521,114 | 41,251,872 | 13,792,130 | 95.7% | 10.7 |
| 2024-Q4 | 11,148,511 | 95.1% | 61,084,666 | 44,108,252 | 14,283,783 | 95.6% | 16.7 |
| 2025-Q1 | 11,198,026 | 92.1% | 60,282,006 | 42,346,747 | 15,395,387 | 95.8% | 14.6 |
| 2025-Q2 | 12,885,358 | 89.6% | 60,713,185 | 41,492,829 | 16,429,092 | 95.4% | 14.6 |
| 2025-Q3 | 11,724,069 | 89.0% | 58,359,114 | 39,708,271 | 15,840,719 | 95.2% | 13.7 |
| 2025-Q4 | 12,915,149 | 89.4% | 64,235,379 | 44,214,313 | 17,044,125 | 95.4% | 15.1 |
| 2026-Q1 | 11,077,206 | 94.1% | 62,874,417 | 43,438,270 | 16,764,681 | 95.8% | 16.3 |
| 2026-Q2 | 11,759,324 | 94.9% | 63,897,565 | 43,866,582 | 17,062,011 | 95.4% | 16.9 |
| 2026-Q3 | 10,742,869 | 94.1% | 62,402,410 | 43,307,406 | 16,126,156 | 95.2% | 14.4 |

- Kept by mode: Uber 470,024,881, Lyft 172,408,980, yellow 114,848,579. That is 95.6% of app rows and 93.0% of yellow rows.
- App trips keep a steady share: 95.2% (2025-Q3) to 96.1% (2024-Q1).
- Yellow trips vary more: 89.0% (2025-Q3) to 96.1% (2024-Q2). The quarters below 93% are 2025-Q1, 2025-Q2, 2025-Q3, 2025-Q4. The run records don't say which filter dropped them, and those raw files are gone; section 2 shows the reasons for one month that is still on disk.

## 2. Why rows are dropped: every row of September 2026

The batch job's filters (`etl/batch_job.py`, `clean()`), applied to every row of the two September 2026 raw files. A row can fail several checks, so the checks add up to more than the dropped total.

| File | Check | Rows | Share of the file |
|---|---|---|---|
| yellow | pickup outside the file's month | 22 | 0.001% |
| yellow | miles 0, negative or missing | 147,158 | 3.797% |
| yellow | duration not between 0 and 180 min | 49,054 | 1.266% |
| yellow | fare negative or missing | 14,190 | 0.366% |
| yellow | rider cost negative or missing | 14,697 | 0.379% |
| yellow | zone outside 1-263 | 25,940 | 0.669% |
| yellow | of which: drop-off outside NYC (zone 265) | 19,382 | 0.500% |
| yellow | fare_amount < 0 | 14,190 | 0.366% |
| yellow | total_amount < 0 | 14,688 | 0.379% |
| yellow | dropped (any of the above) | 231,464 | 5.972% |
| Uber and Lyft | not Uber or Lyft | 0 | 0.000% |
| Uber and Lyft | pickup outside the file's month | 0 | 0.000% |
| Uber and Lyft | miles 0, negative or missing | 2,793 | 0.013% |
| Uber and Lyft | duration not between 0 and 180 min | 1,409 | 0.007% |
| Uber and Lyft | fare negative or missing | 2,561 | 0.012% |
| Uber and Lyft | rider cost negative or missing | 1,079 | 0.005% |
| Uber and Lyft | zone outside 1-263 | 1,007,202 | 4.799% |
| Uber and Lyft | of which: drop-off outside NYC (zone 265) | 1,006,043 | 4.793% |
| Uber and Lyft | base_passenger_fare < 0 | 2,561 | 0.012% |
| Uber and Lyft | driver_pay < 0 | 5 | 0.000% |
| Uber and Lyft | dropped (any of the above) | 1,012,678 | 4.825% |

- **App trips:** almost every dropped trip ends outside New York City: 1,006,043 of the 1,007,202 trips with a zone outside 1–263 have drop-off zone 265, "Outside of NYC". Every other check drops at most 0.013%.
- **Yellow trips:** the main reasons are a distance of 0 (3.80%) and a duration of 0 or 3 hours or more (1.27%).
- **Negative fares** are rare and dropped: 14,190 yellow trips (0.37%) and 2,561 app trips. Negative `driver_pay` isn't a filter: 5 app trips in the month.

## 3. Nulls and negative values in every raw file

From the Parquet footers, which hold each column's exact null count and its lowest and highest value. This covers 26 months, 2024-08 to 2026-09. The files for 2024-01 to 2024-07 were written without column statistics, so they are left out here (section 4 covers them through the sample).

Columns with any nulls:

| File | Column | Months with nulls | Nulls | Share of rows |
|---|---|---|---|---|
| fhvhv | `originating_base_num` | 26 of 26 | 143,981,236 | 27.05% |
| fhvhv | `on_scene_datetime` | 10 of 26 | 35,282,382 | 6.63% |
| yellow | `request_source` | 4 of 4 | 10,486,579 | 71.92% |
| yellow | `Airport_fee` | 26 of 26 | 22,355,253 | 22.34% |
| yellow | `RatecodeID` | 26 of 26 | 22,355,253 | 22.34% |
| yellow | `congestion_surcharge` | 26 of 26 | 22,355,253 | 22.34% |
| yellow | `passenger_count` | 26 of 26 | 22,355,253 | 22.34% |
| yellow | `store_and_fwd_flag` | 26 of 26 | 22,355,253 | 22.34% |

All other columns have no nulls: 23 in the app files and 15 in the yellow files, which covers every column the batch job reads except `on_scene_datetime`.
- In the yellow files, `Airport_fee`, `RatecodeID`, `congestion_surcharge`, `passenger_count`, `store_and_fwd_flag` each have 22,355,253 nulls. The batch job uses none of them: rider cost is `total_amount - tip_amount`, which has no nulls.
- In the app files, `on_scene_datetime` is the one null column the batch job uses. Section 4 shows the nulls are Lyft trips without a wheelchair request before April 2025; from 2025-04 on, the files hold 3 nulls in all.

Months in which a money column's lowest value is negative:

| File | Column | Months with a negative value | Lowest value |
|---|---|---|---|
| fhvhv | `base_passenger_fare` | 26 of 26 | -284.06 |
| fhvhv | `driver_pay` | 26 of 26 | -105.38 |
| yellow | `extra` | 26 of 26 | -17.39 |
| yellow | `fare_amount` | 26 of 26 | -2,555.20 |
| yellow | `improvement_surcharge` | 26 of 26 | -1.00 |
| yellow | `mta_tax` | 26 of 26 | -21.74 |
| yellow | `tip_amount` | 26 of 26 | -333.33 |
| yellow | `tolls_amount` | 26 of 26 | -148.17 |
| yellow | `total_amount` | 26 of 26 | -2,560.20 |

The footers hold only the lowest value, not how many rows are negative; section 2 has the exact counts for September 2026.

## 4. Waits, `on_scene_datetime` and wheelchair requests

The wait is pickup time minus request time, in minutes, before the batch job's 0-to-60-minute rule. The sample is `silver/trips_sample` (every month, kept trips only), and each figure is checked against every kept trip of September 2026.

| Platform | WAV request | Trips in sample | `on_scene` filled: sample / Sep 2026 | Pickup before request: sample / Sep 2026 | Wait over 60 min (sample) | Median wait, min: sample / Sep 2026 |
|---|---|---|---|---|---|---|
| Lyft | no | 3,433,939 | 60.5% / 100.0% | 1.44% / 1.01% | 0.003% | 4.3 / 4.7 |
| Lyft | yes | 11,900 | 100.0% / 100.0% | 52.24% / 55.86% | 0.008% | -2.1 / -3.1 |
| Uber | no | 9,368,523 | 100.0% / 100.0% | 0.90% / 1.10% | 0.004% | 4.0 / 4.5 |
| Uber | yes | 25,391 | 100.0% / 100.0% | 2.48% / 2.64% | 0.020% | 7.9 / 7.7 |

![on_scene_datetime filled and pickups before the request, by month](out/wav_by_month.png)

- **Lyft's `on_scene_datetime` is empty for non-WAV trips until 2025-02** (0% filled from 2024-01), 84.5% filled in 2025-03, and full from 2025-04. Uber's is filled in every month (100.0% at the lowest). So the arrival and boarding split of the wait exists for Uber in every month, but for Lyft only from 2025-04. This is why the batch job's citywide wait check (in the run records) has no Lyft arrival time for the four 2024 quarters.
- **Lyft wheelchair requests have unreliable request times:** the pickup comes before the request in 52.2% of sampled trips (between 29.8% and 62.6% by month), so their median wait is negative. The batch job leaves them out of every wait table. For Uber wheelchair requests it is 2.5%, and for trips without a wheelchair request 0.9% (Uber) and 1.4% (Lyft).
- **Long waits are rare:** over 60 minutes for at most 0.020% of trips in any group. The 0-to-60-minute rule mostly removes the pickups before the request, not long waits.

**Completed wheelchair requests are always matched.** The table counts `wav_request_flag` against `wav_match_flag`: in the sample (every month, kept trips) and in every row of the September 2026 file, before any filter.

| Platform | WAV request | WAV match | Sample, every month | Sep 2026, every row |
|---|---|---|---|---|
| Uber | Y | Y | 25,391 | 43,937 |
| Uber | Y | N | 0 | 0 |
| Uber | N | Y | 891,671 | 1,821,869 |
| Uber | N | N | 8,476,852 | 13,546,749 |
| Lyft | Y | Y | 11,900 | 25,018 |
| Lyft | Y | N | 0 | 0 |
| Lyft | N | Y | 292,032 | 376,980 |
| Lyft | N | N | 3,141,907 | 5,173,128 |

A wheelchair request served by a car that isn't wheelchair-accessible appears 0 times in the sample and 0 times in September 2026. The TLC files hold only completed trips, so a request that got no accessible car, and so no trip, never appears: the match rate is 100% by construction, and it says nothing about unserved requests. The wheelchair gap shows in the waits instead (section 4). Accessible cars also serve ordinary requests (the "N, Y" rows).

## 5. Size and row counts, from raw files to gold tables

| Layer | Table | Rows | On disk | Parquet, uncompressed | Rows in the run records |
|---|---|---|---|---|---|
| raw | yellow taxi, 33 monthly files | 123,471,721 | 2.10 GB | 3.28 GB |  |
| raw | Uber and Lyft (HVFHV), 33 monthly files | 672,234,524 | 16.33 GB | 19.94 GB |  |
| silver | silver/night_trips | 43,283,150 | 1.41 GB |  | same |
| silver | silver/trips_sample | 15,139,794 | 569.0 MB |  | same |
| gold | gold/group_hour_waits | 3,564 | 129 KB |  | same |
| gold | gold/nightlife_zones | 265 | 12 KB |  |  |
| gold | gold/pickup_hour_totals | 298,156 | 1.4 MB |  | same |
| gold | gold/route_hour_prices | 14,027,929 | 229.5 MB |  | same |
| gold | gold/zone_hour_waits | 277,201 | 4.6 MB |  | same |
| live | live/zone_stats | 11,482 | 698 KB |  |  |

- **Raw:** 795,706,245 rows and 18.43 GB on disk for Jan 2024 – Sep 2026, from `data/raw/manifest.csv`, which the download script fills from each file's size and Parquet footer.
- **Silver and gold:** rows counted from the Parquet files in `data/`, size is the sum of the Parquet files. The row counts match the sum of the run records' `rows_written` for every table the batch job writes. `gold/nightlife_zones` comes from `etl/nightlife_zones.py` and `live/zone_stats` from the streaming job.
- **Reduction:** the gold tables hold 14,607,115 rows in 235.6 MB, 1.3% of the raw size. The silver tables, kept for the models and Q3, take 1.98 GB.

## 6. Memory estimate for one machine

**Method.** Load the first 1,000,000 rows of each September 2026 raw file, with every column, and measure the bytes per row in memory, with pyarrow (`Table.nbytes`) and pandas (`memory_usage(deep=True)`). Multiply by the rows of the whole range, and of the largest quarter.

| File | Columns | Bytes per row, Arrow | Bytes per row, pandas | Rows, whole range | In memory, whole range | In memory, largest quarter (2025-Q4) |
|---|---|---|---|---|---|---|
| yellow | 21 | 160 | 157 | 123,471,721 | 19.7 GB | 2.1 GB |
| Uber and Lyft | 25 | 216 | 213 | 672,234,524 | 144.9 GB | 13.8 GB |

- **The whole range needs about 165 GB in memory** (163 GB with pandas), against 16 GiB (17.2 GB) of RAM on the laptop that ran it. On disk it is 18.43 GB, and 23.2 GB as uncompressed Parquet: Parquet's dictionary and run-length encoding keep repeated values small, and decoding them in memory takes about 7 times more.
- **Even one quarter doesn't fit comfortably:** the largest, 2025-Q4, needs about 15.9 GB before any sort or join.
- **So the batch job runs on Spark, one quarter at a time.** Spark reads only the columns it needs, works through each file in partitions, and spills to disk when a stage doesn't fit in memory, so a small cluster can process data many times its memory. The cluster in `compose/spark-kafka.yml` has 2 workers with 2 GB and 3 cores each, and the full range ran in 161 minutes (section 1).

## Files

- `raw_footer_stats.py` → `out/raw_column_stats.csv`
- `quality_report.py` and `render_readme.py` → this README and the other files in `out/`: `rows_by_quarter.csv`, `rows_read_by_month.csv`, `raw_nulls_by_column.csv`, `raw_negative_money_by_column.csv`, `raw_2026-09_filters.csv`, `raw_2026-09_waits.csv`, `raw_2026-09_wav_flags.csv`, `sample_waits_by_month.csv`, `sample_waits_overall.csv`, `sample_wav_match.csv`, `sizes.csv`, `memory_per_row.csv`, `wav_by_month.png`
