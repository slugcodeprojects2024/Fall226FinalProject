"""Data quality report, dataset size table and memory estimate for Part A.

    .venv/bin/python data_quality/raw_footer_stats.py   # once: raw null counts from the TLC footers
    .venv/bin/python data_quality/quality_report.py

Reads only local files:
- data/raw/manifest.csv         rows and bytes of every raw file (ingestion/download.py)
- data/runs/batch_*.json        rows read per file, rows kept per mode, rows written (etl/batch_job.py)
- data_quality/out/raw_column_stats.csv   nulls and min/max per raw column (raw_footer_stats.py)
- data/raw/*/..._2026-09.parquet   the one month of raw files still on disk (kept for the Kafka replay)
- data/silver/trips_sample      a 2% sample of the kept trips, every month
- data/silver, data/gold, data/live   for the size table

Writes data_quality/out/*.csv, data_quality/out/*.png and data_quality/README.md.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pyarrow.dataset as ds  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = Path(__file__).with_name("out")
README = Path(__file__).with_name("README.md")
# Copies of the run records and download manifest are committed in inputs/, so the report
# reruns on a machine that didn't run the batch job. data/ wins when it has them.
INPUTS = Path(__file__).with_name("inputs")
RUNS = DATA / "runs" if any((DATA / "runs").glob("batch_*.json")) else INPUTS / "runs"
MANIFEST = DATA / "raw" / "manifest.csv" if (DATA / "raw" / "manifest.csv").exists() else INPUTS / "manifest.csv"
RAW_MONTH = "2026-09"
FIRST, LAST = "2024-01", "2026-09"
APP = {"HV0003": "uber", "HV0005": "lyft"}
FEES = ["tolls", "bcf", "sales_tax", "congestion_surcharge", "airport_fee", "cbd_congestion_fee"]
GB = 1e9


def quarter(ym: str) -> str:
    y, m = ym.split("-")
    return f"{y}-Q{(int(m) - 1) // 3 + 1}"


def pct(a, b) -> float:
    return 100.0 * a / b if b else float("nan")


def md_table(df: pd.DataFrame, floatfmt: dict | None = None) -> str:
    floatfmt = floatfmt or {}
    cols = list(df.columns)
    lines = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    for _, row in df.iterrows():
        cells = []
        for c in cols:
            v = row[c]
            if isinstance(v, (float, np.floating)):
                cells.append("" if pd.isna(v) else format(v, floatfmt.get(c, ",.2f")))
            elif isinstance(v, (int, np.integer)):
                cells.append(f"{v:,}")
            else:
                cells.append(str(v))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


# ------------------------------------------------------------------ 1. rows read vs kept

def final_runs() -> list[dict]:
    """The latest run of each whole quarter from FIRST to LAST (a rerun replaces the
    earlier run's partitions, so only the latest counts). The June 2024 test runs are left out."""
    latest: dict[str, dict] = {}
    for f in sorted(RUNS.glob("batch_*.json")):
        d = json.loads(f.read_text())
        if d["partial_quarters"] or not (FIRST <= d["months"][0] and d["months"][-1] <= LAST):
            continue
        if d["batch"] not in latest or d["finished_at"] > latest[d["batch"]]["finished_at"]:
            latest[d["batch"]] = d
    return [latest[k] for k in sorted(latest)]


def rows_read_kept(runs: list[dict], manifest: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    by_month = []
    for d in runs:
        for key, n in d["rows_read"].items():
            kind, ym = key.split()
            by_month.append({"year_month": ym, "kind": kind, "rows_read": n})
    by_month = pd.DataFrame(by_month)
    check = by_month.merge(manifest[["kind", "year_month", "rows"]], on=["kind", "year_month"], how="outer")
    bad = check[check["rows_read"] != check["rows"]]
    if len(bad):
        raise SystemExit(f"run records and manifest disagree:\n{bad}")
    months = by_month.pivot(index="year_month", columns="kind", values="rows_read").reset_index()
    months.columns.name = None
    months = months.rename(columns={"yellow": "yellow_read", "fhvhv": "app_read"})

    rows = []
    for d in runs:
        read = {"yellow": 0, "fhvhv": 0}
        for key, n in d["rows_read"].items():
            read[key.split()[0]] += n
        kept = d["rows_kept_by_mode"]
        app_kept = kept["uber"] + kept["lyft"]
        rows.append({
            "quarter": quarter(d["months"][0]),
            "yellow_read": read["yellow"], "yellow_kept": kept["yellow"],
            "yellow_kept_pct": pct(kept["yellow"], read["yellow"]),
            "app_read": read["fhvhv"], "uber_kept": kept["uber"], "lyft_kept": kept["lyft"],
            "app_kept_pct": pct(app_kept, read["fhvhv"]),
            "all_kept_pct": pct(kept["yellow"] + app_kept, read["yellow"] + read["fhvhv"]),
            "minutes": round(d["seconds_total"] / 60, 1),
        })
    return pd.DataFrame(rows), months


# ------------------------------------------------------------------ 2. raw nulls and negatives (footers)

def footer_findings() -> tuple[pd.DataFrame, pd.DataFrame] | None:
    path = OUT / "raw_column_stats.csv"
    if not path.exists():
        return None
    s = pd.read_csv(path)
    # Some files were written without column statistics: count only the months that have them.
    s = s[s["nulls"].notna()].copy()
    nulls = (s.groupby(["kind", "column"])
             .agg(months_with_stats=("year_month", "nunique"), first_month=("year_month", "min"),
                  last_month=("year_month", "max"), rows=("rows", "sum"), nulls=("nulls", "sum"),
                  months_with_nulls=("nulls", lambda x: int((x > 0).sum())))
             .reset_index())
    nulls["nulls"] = nulls["nulls"].astype("int64")
    nulls["null_pct"] = 100 * nulls["nulls"] / nulls["rows"]
    nulls = nulls.sort_values(["kind", "null_pct"], ascending=[True, False])
    money = ["fare_amount", "total_amount", "extra", "mta_tax", "tip_amount", "tolls_amount",
             "improvement_surcharge", "base_passenger_fare", "driver_pay", "tips", "tolls", "bcf", "sales_tax"]
    s["min"] = pd.to_numeric(s["min"], errors="coerce")
    neg = s[s["column"].isin(money) & s["min"].notna()]
    neg = (neg.assign(negative=neg["min"] < 0)
           .groupby(["kind", "column"])
           .agg(months_with_stats=("year_month", "nunique"), months_with_negative_min=("negative", "sum"),
                lowest_value=("min", "min"))
           .reset_index())
    return nulls, neg


# ------------------------------------------------------------------ 3. one full raw month: why rows are dropped

def scan_raw_month() -> dict:
    """Every row of the 2026-09 raw files, with the batch job's filters (etl/batch_job.py, clean())."""
    start, end = pd.Timestamp(f"{RAW_MONTH}-01"), pd.Timestamp(f"{RAW_MONTH}-01") + pd.offsets.MonthBegin(1)
    res = {"fhvhv": {}, "yellow": {}}

    def add(d: dict, key, n):
        d[key] = d.get(key, 0) + int(n)

    def zones_bad(pu, do):
        return ~(pu.between(1, 263) & do.between(1, 263))

    # app trips
    f = pq.ParquetFile(DATA / "raw" / "fhvhv" / f"fhvhv_tripdata_{RAW_MONTH}.parquet")
    cols = ["hvfhs_license_num", "request_datetime", "on_scene_datetime", "pickup_datetime", "PULocationID",
            "DOLocationID", "trip_miles", "trip_time", "base_passenger_fare", "driver_pay",
            "wav_request_flag", "wav_match_flag", *FEES]
    waits = []
    for g in range(f.num_row_groups):
        df = f.read_row_group(g, columns=cols).to_pandas()
        mode = df["hvfhs_license_num"].map(APP)
        dur = df["trip_time"] / 60.0
        base = df["base_passenger_fare"]
        cost = base + df[FEES].fillna(0).sum(axis=1)
        checks = {
            "not Uber or Lyft": mode.isna(),
            "pickup outside the file's month": ~((df["pickup_datetime"] >= start) & (df["pickup_datetime"] < end)),
            "miles 0, negative or missing": ~(df["trip_miles"] > 0),
            "duration not between 0 and 180 min": ~((dur > 0) & (dur < 180)),
            "fare negative or missing": ~(base >= 0),
            "rider cost negative or missing": ~(cost >= 0),
            "zone outside 1-263": zones_bad(df["PULocationID"], df["DOLocationID"]),
        }
        dropped = np.logical_or.reduce([c.to_numpy() for c in checks.values()])
        r = res["fhvhv"]
        add(r, "rows", len(df))
        add(r, "kept", (~dropped).sum())
        for k, c in checks.items():
            add(r, k, c.sum())
        add(r, "of which: drop-off outside NYC (zone 265)", (df["DOLocationID"] == 265).sum())
        add(r, "base_passenger_fare < 0", (base < 0).sum())
        add(r, "driver_pay < 0", (df["driver_pay"] < 0).sum())
        for m in ("uber", "lyft"):
            for wr in ("Y", "N"):
                for wm in ("Y", "N"):
                    add(r, ("wav", m, wr, wm), ((mode == m) & (df["wav_request_flag"] == wr)
                                                & (df["wav_match_flag"] == wm)).sum())
        k = df[~dropped]
        w = (k["pickup_datetime"] - k["request_datetime"]).dt.total_seconds() / 60
        waits.append(pd.DataFrame({
            "mode": mode[~dropped].to_numpy(), "wav_request": (k["wav_request_flag"] == "Y").to_numpy(),
            "on_scene": k["on_scene_datetime"].notna().to_numpy(), "wait": w.to_numpy()}))
    res["fhvhv_waits"] = pd.concat(waits, ignore_index=True)

    # yellow
    f = pq.ParquetFile(DATA / "raw" / "yellow" / f"yellow_tripdata_{RAW_MONTH}.parquet")
    cols = ["tpep_pickup_datetime", "tpep_dropoff_datetime", "PULocationID", "DOLocationID",
            "trip_distance", "fare_amount", "total_amount", "tip_amount"]
    for g in range(f.num_row_groups):
        df = f.read_row_group(g, columns=cols).to_pandas()
        dur = (df["tpep_dropoff_datetime"] - df["tpep_pickup_datetime"]).dt.total_seconds() / 60
        cost = df["total_amount"] - df["tip_amount"].fillna(0)
        checks = {
            "pickup outside the file's month": ~((df["tpep_pickup_datetime"] >= start) & (df["tpep_pickup_datetime"] < end)),
            "miles 0, negative or missing": ~(df["trip_distance"] > 0),
            "duration not between 0 and 180 min": ~((dur > 0) & (dur < 180)),
            "fare negative or missing": ~(df["fare_amount"] >= 0),
            "rider cost negative or missing": ~(cost >= 0),
            "zone outside 1-263": zones_bad(df["PULocationID"], df["DOLocationID"]),
        }
        dropped = np.logical_or.reduce([c.to_numpy() for c in checks.values()])
        r = res["yellow"]
        add(r, "rows", len(df))
        add(r, "kept", (~dropped).sum())
        for k, c in checks.items():
            add(r, k, c.sum())
        add(r, "of which: drop-off outside NYC (zone 265)", (df["DOLocationID"] == 265).sum())
        add(r, "fare_amount < 0", (df["fare_amount"] < 0).sum())
        add(r, "total_amount < 0", (df["total_amount"] < 0).sum())
    return res


def drop_table(res: dict) -> pd.DataFrame:
    rows = []
    for kind, label in (("yellow", "yellow"), ("fhvhv", "Uber and Lyft")):
        r = res[kind]
        for k, v in r.items():
            if isinstance(k, tuple) or k in ("rows", "kept"):
                continue
            rows.append({"file": label, "check": k, "rows": v, "pct_of_rows": pct(v, r["rows"])})
        rows.append({"file": label, "check": "dropped (any of the above)", "rows": r["rows"] - r["kept"],
                     "pct_of_rows": pct(r["rows"] - r["kept"], r["rows"])})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ 4. waits and WAV, every month (sample)

def wait_measures(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """df has mode, wav_request, on_scene (bool), wait (minutes from request to pickup)."""
    g = df.assign(before=df["wait"] < 0, over60=df["wait"] > 60, over120=df["wait"] > 120).groupby(by)
    out = g.agg(trips=("wait", "size"), on_scene_filled=("on_scene", "mean"),
                pickup_before_request=("before", "mean"), wait_over_60=("over60", "mean"),
                wait_over_120=("over120", "mean"), wait_p50=("wait", "median"),
                wait_p99=("wait", lambda x: x.quantile(0.99))).reset_index()
    for c in ("on_scene_filled", "pickup_before_request", "wait_over_60", "wait_over_120"):
        out[c] = 100 * out[c]
    return out


def sample_waits() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    t = ds.dataset(DATA / "silver" / "trips_sample", format="parquet", partitioning="hive").to_table(
        columns=["mode", "request_ts", "on_scene_ts", "pickup_ts", "wav_request", "wav_match", "year_month"],
        filter=ds.field("mode").isin(["uber", "lyft"]))
    s = t.to_pandas()
    df = pd.DataFrame({
        "mode": s["mode"].astype(str), "wav_request": s["wav_request"].astype(bool),
        "wav_match": s["wav_match"].astype(bool), "year_month": s["year_month"].astype(str),
        "on_scene": s["on_scene_ts"].notna(),
        "wait": (s["pickup_ts"] - s["request_ts"]).dt.total_seconds() / 60})
    by_month = wait_measures(df, ["mode", "wav_request", "year_month"])
    overall = wait_measures(df, ["mode", "wav_request"])
    match = (df.groupby(["mode", "wav_request", "wav_match"]).size().rename("trips").reset_index())
    return by_month, overall, match


def wav_chart(by_month: pd.DataFrame, path: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), sharex=True)
    styles = {("uber", False): ("#1f77b4", "-"), ("uber", True): ("#1f77b4", "--"),
              ("lyft", False): ("#d62728", "-"), ("lyft", True): ("#d62728", "--")}
    for (m, w), (color, ls) in styles.items():
        d = by_month[(by_month["mode"] == m) & (by_month["wav_request"] == w)].sort_values("year_month")
        label = f"{m.capitalize()}, {'WAV request' if w else 'no WAV request'}"
        axes[0].plot(d["year_month"], d["on_scene_filled"], color=color, ls=ls, label=label)
        axes[1].plot(d["year_month"], d["pickup_before_request"], color=color, ls=ls, label=label)
    axes[0].set_title("on_scene_datetime filled (% of trips)")
    axes[1].set_title("Pickup before the request (% of trips)")
    for ax in axes:
        ticks = sorted(by_month["year_month"].unique())[::3]
        ax.set_xticks(ticks)
        ax.set_xticklabels(ticks, rotation=45, ha="right", fontsize=8)
        ax.grid(alpha=0.3)
    axes[0].set_ylim(-3, 103)
    axes[1].legend(fontsize=8)
    fig.suptitle("Uber and Lyft trips by month and WAV request (2% sample of kept trips, silver/trips_sample)")
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


# ------------------------------------------------------------------ 5. sizes and memory

def dir_bytes(path: Path) -> tuple[int, int]:
    files = [p for p in path.rglob("*.parquet")]
    return len(files), sum(p.stat().st_size for p in files)


def size_table(manifest: pd.DataFrame, runs: list[dict]) -> pd.DataFrame:
    rows = []
    for kind, label in (("yellow", "yellow taxi"), ("fhvhv", "Uber and Lyft (HVFHV)")):
        m = manifest[manifest["kind"] == kind]
        rows.append({"layer": "raw", "table": f"{label}, {len(m)} monthly files", "rows": int(m["rows"].sum()),
                     "bytes_on_disk": int(m["bytes"].sum()), "uncompressed_bytes": int(m["uncompressed_bytes"].sum()),
                     "rows_in_run_records": np.nan})
    written: dict[str, int] = {}
    for d in runs:
        for t, n in d["rows_written"].items():
            written[t] = written.get(t, 0) + n
    for layer in ("silver", "gold", "live"):
        for p in sorted((DATA / layer).iterdir()):
            if not p.is_dir() or p.name.startswith(("_", ".")):
                continue
            n = ds.dataset(p, format="parquet", partitioning="hive").count_rows()
            files, size = dir_bytes(p)
            rows.append({"layer": layer, "table": f"{layer}/{p.name}", "rows": n, "bytes_on_disk": size,
                         "uncompressed_bytes": np.nan,
                         "rows_in_run_records": written.get(f"{layer}/{p.name}", np.nan)})
    return pd.DataFrame(rows)


def memory_estimate(manifest: pd.DataFrame) -> pd.DataFrame:
    """Bytes per row in memory, measured on the first 1,000,000 rows of each 2026-09 raw file
    (all columns), times the rows of the whole range and of the largest quarter."""
    rows = []
    for kind in ("yellow", "fhvhv"):
        f = pq.ParquetFile(DATA / "raw" / kind / f"{kind}_tripdata_{RAW_MONTH}.parquet")
        batches = f.iter_batches(batch_size=1_000_000)
        import pyarrow as pa
        t = pa.Table.from_batches([next(batches)])
        arrow_per_row = t.nbytes / t.num_rows
        pdf = t.to_pandas()
        pandas_per_row = pdf.memory_usage(deep=True).sum() / len(pdf)
        m = manifest[manifest["kind"] == kind].assign(q=lambda x: x["year_month"].map(quarter))
        total = int(m["rows"].sum())
        biggest_q = m.groupby("q")["rows"].sum()
        rows.append({"file": kind, "columns": t.num_columns, "arrow_bytes_per_row": arrow_per_row,
                     "pandas_bytes_per_row": pandas_per_row, "rows_whole_range": total,
                     "largest_quarter": biggest_q.idxmax(), "rows_largest_quarter": int(biggest_q.max())})
    return pd.DataFrame(rows)


def cluster_memory() -> dict:
    text = (ROOT / "compose" / "spark-kafka.yml").read_text()
    # The workers share one environment block (a YAML anchor), so count the services.
    workers = re.findall(r"^  spark-worker-\d+:", text, flags=re.M)
    memory = re.findall(r"SPARK_WORKER_MEMORY:\s*(\d+)g", text)
    cores = re.findall(r'SPARK_WORKER_CORES:\s*"?(\d+)', text)
    return {"workers": len(workers), "gb_each": int(memory[0]) if memory else None,
            "cores_each": int(cores[0]) if cores else None}


# ------------------------------------------------------------------ main

def main() -> None:
    OUT.mkdir(exist_ok=True)
    manifest = pd.read_csv(MANIFEST)
    manifest = manifest[manifest["kind"].isin(["yellow", "fhvhv"])
                        & manifest["year_month"].between(FIRST, LAST)].copy()
    runs = final_runs()

    quarters, months = rows_read_kept(runs, manifest)
    quarters.to_csv(OUT / "rows_by_quarter.csv", index=False)
    months.to_csv(OUT / "rows_read_by_month.csv", index=False)

    footers = footer_findings()
    if footers:
        footers[0].to_csv(OUT / "raw_nulls_by_column.csv", index=False)
        footers[1].to_csv(OUT / "raw_negative_money_by_column.csv", index=False)

    raw = scan_raw_month()
    drops = drop_table(raw)
    drops.to_csv(OUT / f"raw_{RAW_MONTH}_filters.csv", index=False)
    raw_waits = wait_measures(raw["fhvhv_waits"], ["mode", "wav_request"])
    raw_waits.to_csv(OUT / f"raw_{RAW_MONTH}_waits.csv", index=False)
    raw_wav = pd.DataFrame([{"mode": k[1], "wav_request_flag": k[2], "wav_match_flag": k[3], "trips": v}
                            for k, v in raw["fhvhv"].items() if isinstance(k, tuple)])
    raw_wav.to_csv(OUT / f"raw_{RAW_MONTH}_wav_flags.csv", index=False)

    by_month, overall, match = sample_waits()
    by_month.to_csv(OUT / "sample_waits_by_month.csv", index=False)
    overall.to_csv(OUT / "sample_waits_overall.csv", index=False)
    match.to_csv(OUT / "sample_wav_match.csv", index=False)
    wav_chart(by_month, OUT / "wav_by_month.png")

    sizes = size_table(manifest, runs)
    sizes.to_csv(OUT / "sizes.csv", index=False)
    mem = memory_estimate(manifest)
    mem.to_csv(OUT / "memory_per_row.csv", index=False)

    facts = {"quarters": quarters, "months": months, "footers": footers, "raw": raw, "drops": drops,
             "raw_waits": raw_waits, "raw_wav": raw_wav, "by_month": by_month, "overall": overall,
             "match": match, "sizes": sizes, "mem": mem, "cluster": cluster_memory(), "runs": runs,
             "ram": os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")}
    README.write_text(render(facts))
    print(f"wrote {README} and {OUT}/")


def render(f: dict) -> str:
    from render_readme import render as r  # the README text lives in its own file
    return r(f)


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    main()
