# ingestion (Part A, Rahil)

`download.py` puts the raw data in `data/raw/` and keeps `data/raw/manifest.csv`: one row per file with its size, uncompressed size and row count. The manifest keeps those rows after a trip file is deleted, so the dataset size table in the report can be built from it at the end.

## Commands

Run from the repo root with Part A's environment (`.venv`, see `requirements-a.txt`):

```bash
# Monthly trip files, ride-hail (fhvhv) and yellow. Add --kinds fhvhv to fetch one kind.
.venv/bin/python ingestion/download.py trips --start 2024-01 --end 2024-06

# Taxi zone lookup, zone shapefile (unzipped) and the NY State liquor license list.
.venv/bin/python ingestion/download.py reference            # --refresh to download again

# After a batch has been processed, free the disk. The manifest keeps the numbers.
.venv/bin/python ingestion/download.py delete --start 2024-01 --end 2024-06
```

## What lands where

| Path | What |
|---|---|
| `data/raw/fhvhv/fhvhv_tripdata_YYYY-MM.parquet` | Uber and Lyft trips |
| `data/raw/yellow/yellow_tripdata_YYYY-MM.parquet` | Yellow cab trips |
| `data/raw/zones/taxi_zone_lookup.csv` | Zone ID, borough and zone name |
| `data/raw/zones/taxi_zones/` | Zone shapefile (from `taxi_zones.zip`) |
| `data/raw/licenses/sla_active_licenses.csv` | NY State liquor licenses: a snapshot as of the download date in the manifest |
| `data/raw/manifest.csv` | `file`, `kind`, `year_month`, `bytes`, `uncompressed_bytes`, `rows`, `downloaded_at`, `deleted_at` |

## How it behaves

- **Safe downloads.** Each file is downloaded to a `.part` file, its size is checked against the server's, and only then is it renamed. A failed download is retried up to 3 times.
- **Reruns are cheap.** Trip files already on disk at the right size are skipped, and so are reference files unless you pass `--refresh`.
- **It won't fill the disk.** It stops before a download would leave less than 5 GB free; change that with `--min-free-gb`.
- **Missing months are reported.** A month TLC hasn't published yet is listed at the end, and the command exits with code 1.
- **Zip extraction is safe.** Only each file's base name is used, so nothing in the zip can be written outside `data/raw/zones/taxi_zones/`.

## Checked on 2026-11-29

| File | Size | Uncompressed | Rows |
|---|---|---|---|
| `fhvhv` 2024-06 | 484 MB | 0.59 GB | 20,123,226 |
| `yellow` 2024-06 | 60 MB | 0.09 GB | 3,539,193 |
| `taxi_zone_lookup.csv` | 12 KB | | 265 |
| `sla_active_licenses.csv` | 12.3 MB | | 58,827 |

The ride-hail count matches the June 2024 total in PLAN.md's wait-time check (Uber plus Lyft). I also tested the "not published" message (2026-10), the low-disk stop, invalid months, and deleting a file and downloading it again.
