"""Writes data_quality/README.md from the numbers quality_report.py computed. No number is typed in by hand."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

OUT = Path(__file__).with_name("out")


def n(x) -> str:
    return f"{int(x):,}"


def p(x, d=1) -> str:
    return f"{x:.{d}f}%"


def size(b) -> str:
    return f"{b / 1e9:.2f} GB" if b >= 1e9 else f"{b / 1e6:.1f} MB" if b >= 1e6 else f"{b / 1e3:.0f} KB"


def table(header: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def render(f: dict) -> str:
    q, drops, sizes, mem = f["quarters"], f["drops"], f["sizes"], f["mem"]
    read = int(q["yellow_read"].sum() + q["app_read"].sum())
    kept = int(q["yellow_kept"].sum() + q["uber_kept"].sum() + q["lyft_kept"].sum())
    minutes = sum(d["seconds_total"] for d in f["runs"]) / 60
    ymin, ymax = q.loc[q["yellow_kept_pct"].idxmin()], q.loc[q["yellow_kept_pct"].idxmax()]
    amin, amax = q.loc[q["app_kept_pct"].idxmin()], q.loc[q["app_kept_pct"].idxmax()]
    low_yellow = q[q["yellow_kept_pct"] < 93]["quarter"].tolist()

    s = []
    s.append(f"""# Data quality (Part A, Rahil)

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

The full run read **{n(read)}** trip records and kept **{n(kept)}** ({p(100 * kept / read)}), in {len(q)} quarterly batches that took {minutes:.0f} minutes in all. Kept counts are recorded per batch, not per month; rows read per month are in `out/rows_read_by_month.csv`.

""")
    s.append(table(
        ["Quarter", "Yellow read", "Yellow kept", "App read (Uber + Lyft)", "Uber kept", "Lyft kept", "App kept", "Minutes"],
        [[r.quarter, n(r.yellow_read), p(r.yellow_kept_pct), n(r.app_read), n(r.uber_kept), n(r.lyft_kept),
          p(r.app_kept_pct), f"{r.minutes:.1f}"] for r in q.itertuples()]))
    s.append(f"""

- Kept by mode: Uber {n(q['uber_kept'].sum())}, Lyft {n(q['lyft_kept'].sum())}, yellow {n(q['yellow_kept'].sum())}. That is {p(100 * (q['uber_kept'].sum() + q['lyft_kept'].sum()) / q['app_read'].sum())} of app rows and {p(100 * q['yellow_kept'].sum() / q['yellow_read'].sum())} of yellow rows.
- App trips keep a steady share: {p(amin.app_kept_pct)} ({amin.quarter}) to {p(amax.app_kept_pct)} ({amax.quarter}).
- Yellow trips vary more: {p(ymin.yellow_kept_pct)} ({ymin.quarter}) to {p(ymax.yellow_kept_pct)} ({ymax.quarter}). The quarters below 93% are {", ".join(low_yellow)}. The run records don't say which filter dropped them, and those raw files are gone; section 2 shows the reasons for one month that is still on disk.

## 2. Why rows are dropped: every row of September 2026

The batch job's filters (`etl/batch_job.py`, `clean()`), applied to every row of the two September 2026 raw files. A row can fail several checks, so the checks add up to more than the dropped total.

""")
    s.append(table(["File", "Check", "Rows", "Share of the file"],
                   [[r.file, r.check, n(r.rows), p(r.pct_of_rows, 3)] for r in drops.itertuples()]))
    fh, ye = f["raw"]["fhvhv"], f["raw"]["yellow"]
    out_nyc = fh["of which: drop-off outside NYC (zone 265)"]
    zone_app = fh["zone outside 1-263"]
    app_checks = drops[(drops["file"] == "Uber and Lyft") & ~drops["check"].str.startswith(("zone", "of which", "dropped", "base_", "driver_"))]
    other_max = app_checks["pct_of_rows"].max()
    s.append(f"""

- **App trips:** almost every dropped trip ends outside New York City: {n(out_nyc)} of the {n(zone_app)} trips with a zone outside 1–263 have drop-off zone 265, "Outside of NYC". Every other check drops at most {p(other_max, 3)}.
- **Yellow trips:** the main reasons are a distance of 0 ({p(100 * ye["miles 0, negative or missing"] / ye["rows"], 2)}) and a duration of 0 or 3 hours or more ({p(100 * ye["duration not between 0 and 180 min"] / ye["rows"], 2)}).
- **Negative fares** are rare and dropped: {n(ye["fare_amount < 0"])} yellow trips ({p(100 * ye["fare_amount < 0"] / ye["rows"], 2)}) and {n(fh["base_passenger_fare < 0"])} app trips. Negative `driver_pay` isn't a filter: {n(fh["driver_pay < 0"])} app trips in the month.
""")

    footers = f["footers"]
    if footers is not None:
        nulls, neg = footers
        stats = pd.read_csv(OUT / "raw_column_stats.csv")
        no_stats = sorted(stats[stats["nulls"].isna()]["year_month"].unique())
        months_stats = int(nulls["months_with_stats"].max())
        has = nulls[nulls["nulls"] > 0]
        none = nulls[nulls["nulls"] == 0]
        s.append(f"""
## 3. Nulls and negative values in every raw file

From the Parquet footers, which hold each column's exact null count and its lowest and highest value. This covers {months_stats} months, {nulls["first_month"].min()} to {nulls["last_month"].max()}. The files for {no_stats[0]} to {no_stats[-1]} were written without column statistics, so they are left out here (section 4 covers them through the sample).

Columns with any nulls:

""")
        s.append(table(["File", "Column", "Months with nulls", "Nulls", "Share of rows"],
                       [[r.kind, f"`{r.column}`", f"{r.months_with_nulls} of {r.months_with_stats}", n(r.nulls), p(r.null_pct, 2)]
                        for r in has.itertuples()]))
        same = has[(has["kind"] == "yellow")].groupby("nulls")["column"].apply(list)
        same = same[same.str.len() > 1]
        s.append(f"""

All other columns have no nulls: {len(none[none.kind == "fhvhv"])} in the app files and {len(none[none.kind == "yellow"])} in the yellow files, which covers every column the batch job reads except `on_scene_datetime`.
""")
        for count, cols in same.items():
            s.append(f"- In the yellow files, {', '.join(f'`{c}`' for c in cols)} each have {n(count)} nulls. The batch job uses none of them: rider cost is `total_amount - tip_amount`, which has no nulls.\n")
        os_ = stats[(stats["kind"] == "fhvhv") & (stats["column"] == "on_scene_datetime") & stats["nulls"].notna()]
        late = os_[os_["year_month"] >= "2025-04"]
        s.append(f"- In the app files, `on_scene_datetime` is the one null column the batch job uses. Section 4 shows the nulls are Lyft trips without a wheelchair request before April 2025; from {late['year_month'].min()} on, the files hold {n(late['nulls'].sum())} nulls in all.\n")
        s.append("\nMonths in which a money column's lowest value is negative:\n\n")
        negs = neg[neg["months_with_negative_min"] > 0]
        s.append(table(["File", "Column", "Months with a negative value", "Lowest value"],
                       [[r.kind, f"`{r.column}`", f"{r.months_with_negative_min} of {r.months_with_stats}", f"{r.lowest_value:,.2f}"]
                        for r in negs.itertuples()]))
        s.append("\n\nThe footers hold only the lowest value, not how many rows are negative; section 2 has the exact counts for September 2026.\n")

    # waits
    ov, rw, bm = f["overall"], f["raw_waits"], f["by_month"]
    both = ov.merge(rw, on=["mode", "wav_request"], suffixes=("", "_raw"))
    lyft = bm[(bm["mode"] == "lyft") & (~bm["wav_request"])].sort_values("year_month")
    empty = lyft[lyft["on_scene_filled"] < 1]["year_month"]
    full = lyft[lyft["on_scene_filled"] > 99.9]["year_month"]
    between = lyft[(lyft["on_scene_filled"] >= 1) & (lyft["on_scene_filled"] <= 99.9)]
    lw = bm[(bm["mode"] == "lyft") & (bm["wav_request"])]
    uw = bm[(bm["mode"] == "uber")]
    s.append(f"""
## 4. Waits, `on_scene_datetime` and wheelchair requests

The wait is pickup time minus request time, in minutes, before the batch job's 0-to-60-minute rule. The sample is `silver/trips_sample` (every month, kept trips only), and each figure is checked against every kept trip of September 2026.

""")
    s.append(table(
        ["Platform", "WAV request", "Trips in sample", "`on_scene` filled: sample / Sep 2026", "Pickup before request: sample / Sep 2026",
         "Wait over 60 min (sample)", "Median wait, min: sample / Sep 2026"],
        [[r.mode.capitalize(), "yes" if r.wav_request else "no", n(r.trips),
          f"{p(r.on_scene_filled)} / {p(r.on_scene_filled_raw)}", f"{p(r.pickup_before_request, 2)} / {p(r.pickup_before_request_raw, 2)}",
          p(r.wait_over_60, 3), f"{r.wait_p50:.1f} / {r.wait_p50_raw:.1f}"] for r in both.itertuples()]))
    s.append(f"""

![on_scene_datetime filled and pickups before the request, by month](out/wav_by_month.png)

- **Lyft's `on_scene_datetime` is empty for non-WAV trips until {empty.max()}** (0% filled from {empty.min()}), {", ".join(f"{p(r.on_scene_filled)} filled in {r.year_month}" for r in between.itertuples())}, and full from {full.min()}. Uber's is filled in every month ({p(uw["on_scene_filled"].min())} at the lowest). So the arrival and boarding split of the wait exists for Uber in every month, but for Lyft only from {full.min()}. This is why the batch job's citywide wait check (in the run records) has no Lyft arrival time for the four 2024 quarters.
- **Lyft wheelchair requests have unreliable request times:** the pickup comes before the request in {p(both[(both["mode"] == "lyft") & both["wav_request"]]["pickup_before_request"].iloc[0])} of sampled trips (between {p(lw["pickup_before_request"].min())} and {p(lw["pickup_before_request"].max())} by month), so their median wait is negative. The batch job leaves them out of every wait table. For Uber wheelchair requests it is {p(both[(both["mode"] == "uber") & both["wav_request"]]["pickup_before_request"].iloc[0])}, and for trips without a wheelchair request {p(both[(both["mode"] == "uber") & ~both["wav_request"]]["pickup_before_request"].iloc[0])} (Uber) and {p(both[(both["mode"] == "lyft") & ~both["wav_request"]]["pickup_before_request"].iloc[0])} (Lyft).
- **Long waits are rare:** over 60 minutes for at most {p(ov["wait_over_60"].max(), 3)} of trips in any group. The 0-to-60-minute rule mostly removes the pickups before the request, not long waits.
""")

    # WAV match
    m, rw2 = f["match"], f["raw_wav"]
    rows = []
    for mode in ("uber", "lyft"):
        for req, match in ((True, True), (True, False), (False, True), (False, False)):
            sv = m[(m["mode"] == mode) & (m["wav_request"] == req) & (m["wav_match"] == match)]["trips"].sum()
            rv = rw2[(rw2["mode"] == mode) & (rw2["wav_request_flag"] == ("Y" if req else "N"))
                     & (rw2["wav_match_flag"] == ("Y" if match else "N"))]["trips"].sum()
            rows.append([mode.capitalize(), "Y" if req else "N", "Y" if match else "N", n(sv), n(rv)])
    unmatched_s = int(m[m["wav_request"] & ~m["wav_match"]]["trips"].sum())
    unmatched_r = int(rw2[(rw2["wav_request_flag"] == "Y") & (rw2["wav_match_flag"] == "N")]["trips"].sum())
    s.append(f"""
**Completed wheelchair requests are always matched.** The table counts `wav_request_flag` against `wav_match_flag`: in the sample (every month, kept trips) and in every row of the September 2026 file, before any filter.

""")
    s.append(table(["Platform", "WAV request", "WAV match", "Sample, every month", "Sep 2026, every row"], rows))
    s.append(f"""

A wheelchair request served by a car that isn't wheelchair-accessible appears {unmatched_s} times in the sample and {unmatched_r} times in September 2026. The TLC files hold only completed trips, so a request that got no accessible car, and so no trip, never appears: the match rate is 100% by construction, and it says nothing about unserved requests. The wheelchair gap shows in the waits instead (section 4). Accessible cars also serve ordinary requests (the "N, Y" rows).
""")

    # sizes
    raw_rows = sizes[sizes["layer"] == "raw"]
    s.append("""
## 5. Size and row counts, from raw files to gold tables

""")
    srows = []
    for r in sizes.itertuples():
        check = "" if pd.isna(r.rows_in_run_records) else ("same" if int(r.rows_in_run_records) == r.rows else f"run records: {n(r.rows_in_run_records)}")
        srows.append([r.layer, r.table, n(r.rows), size(r.bytes_on_disk),
                      "" if pd.isna(r.uncompressed_bytes) else size(r.uncompressed_bytes), check])
    s.append(table(["Layer", "Table", "Rows", "On disk", "Parquet, uncompressed", "Rows in the run records"], srows))
    raw_b = int(raw_rows["bytes_on_disk"].sum())
    gold = sizes[sizes["layer"] == "gold"]
    silver = sizes[sizes["layer"] == "silver"]
    s.append(f"""

- **Raw:** {n(raw_rows["rows"].sum())} rows and {size(raw_b)} on disk for Jan 2024 – Sep 2026, from `data/raw/manifest.csv`, which the download script fills from each file's size and Parquet footer.
- **Silver and gold:** rows counted from the Parquet files in `data/`, size is the sum of the Parquet files. The row counts match the sum of the run records' `rows_written` for every table the batch job writes. `gold/nightlife_zones` comes from `etl/nightlife_zones.py` and `live/zone_stats` from the streaming job.
- **Reduction:** the gold tables hold {n(gold["rows"].sum())} rows in {size(gold["bytes_on_disk"].sum())}, {100 * gold["bytes_on_disk"].sum() / raw_b:.1f}% of the raw size. The silver tables, kept for the models and Q3, take {size(silver["bytes_on_disk"].sum())}.
""")

    # memory
    mem = mem.assign(range_gb=mem["arrow_bytes_per_row"] * mem["rows_whole_range"] / 1e9,
                     quarter_gb=mem["arrow_bytes_per_row"] * mem["rows_largest_quarter"] / 1e9,
                     pandas_range_gb=mem["pandas_bytes_per_row"] * mem["rows_whole_range"] / 1e9)
    total = mem["range_gb"].sum()
    total_pd = mem["pandas_range_gb"].sum()
    qmax = mem["quarter_gb"].sum()
    largest = mem["largest_quarter"].iloc[0]
    unc = raw_rows["uncompressed_bytes"].sum() / 1e9
    ram = f["ram"] / 1e9
    ram_gib = f["ram"] / 2**30
    c = f["cluster"]
    s.append(f"""
## 6. Memory estimate for one machine

**Method.** Load the first 1,000,000 rows of each September 2026 raw file, with every column, and measure the bytes per row in memory, with pyarrow (`Table.nbytes`) and pandas (`memory_usage(deep=True)`). Multiply by the rows of the whole range, and of the largest quarter.

""")
    s.append(table(["File", "Columns", "Bytes per row, Arrow", "Bytes per row, pandas", "Rows, whole range", "In memory, whole range",
                    f"In memory, largest quarter ({largest})"],
                   [["yellow" if r.file == "yellow" else "Uber and Lyft", r.columns, f"{r.arrow_bytes_per_row:.0f}", f"{r.pandas_bytes_per_row:.0f}",
                     n(r.rows_whole_range), f"{r.range_gb:.1f} GB", f"{r.quarter_gb:.1f} GB"] for r in mem.itertuples()]))
    s.append(f"""

- **The whole range needs about {total:.0f} GB in memory** ({total_pd:.0f} GB with pandas), against {ram_gib:.0f} GiB ({ram:.1f} GB) of RAM on the laptop that ran it. On disk it is {size(raw_b)}, and {unc:.1f} GB as uncompressed Parquet: Parquet's dictionary and run-length encoding keep repeated values small, and decoding them in memory takes about {total / unc:.0f} times more.
- **Even one quarter doesn't fit comfortably:** the largest, {largest}, needs about {qmax:.1f} GB before any sort or join.
- **So the batch job runs on Spark, one quarter at a time.** Spark reads only the columns it needs, works through each file in partitions, and spills to disk when a stage doesn't fit in memory, so a small cluster can process data many times its memory. The cluster in `compose/spark-kafka.yml` has {c["workers"]} workers with {c["gb_each"]} GB and {c["cores_each"]} cores each, and the full range ran in {minutes:.0f} minutes (section 1).
""")
    s.append("""
## Files

- `raw_footer_stats.py` → `out/raw_column_stats.csv`
- `quality_report.py` and `render_readme.py` → this README and the other files in `out/`: `rows_by_quarter.csv`, `rows_read_by_month.csv`, `raw_nulls_by_column.csv`, `raw_negative_money_by_column.csv`, `raw_2026-09_filters.csv`, `raw_2026-09_waits.csv`, `raw_2026-09_wav_flags.csv`, `sample_waits_by_month.csv`, `sample_waits_overall.csv`, `sample_wav_match.csv`, `sizes.csv`, `memory_per_row.csv`, `wav_by_month.png`
""")
    return "".join(s)
