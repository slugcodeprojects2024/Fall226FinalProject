"""Download Part A's raw data into data/raw/ and keep a manifest of it.

Trip files (TLC, one Parquet file per month and kind):
    python ingestion/download.py trips --start 2024-06 --end 2024-06
Reference files (taxi zones and the NY State liquor license list):
    python ingestion/download.py reference
Free disk once a batch has been processed (the manifest keeps the sizes):
    python ingestion/download.py delete --start 2024-01 --end 2024-06

Files are downloaded to a .part file and renamed only when complete, so an
interrupted run never leaves a half file that looks finished. Trip files that
are already present at the right size are skipped.

data/raw/manifest.csv records every file's size, uncompressed size and row
count, even after the file itself is deleted. The dataset size table in the
report is built from it.
"""
from __future__ import annotations

import argparse
import csv
import shutil
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq
import requests

REPO = Path(__file__).resolve().parents[1]
RAW = REPO / "data" / "raw"
MANIFEST = RAW / "manifest.csv"

TRIP_URL = "https://d37ci6vzurychx.cloudfront.net/trip-data/{kind}_tripdata_{ym}.parquet"
KINDS = ("fhvhv", "yellow")
REFERENCE = {
    "zones/taxi_zone_lookup.csv": "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv",
    "zones/taxi_zones.zip": "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zones.zip",
    "licenses/sla_active_licenses.csv": "https://data.ny.gov/api/views/9s3h-dpkz/rows.csv?accessType=DOWNLOAD",
}
FIELDS = ["file", "kind", "year_month", "bytes", "uncompressed_bytes", "rows", "downloaded_at", "deleted_at"]

GB = 1024**3
CHUNK = 8 * 1024 * 1024
TIMEOUT = (15, 120)  # seconds to connect, seconds between bytes


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def month_range(start: str, end: str) -> list[str]:
    """'2024-11', '2025-02' -> ['2024-11', '2024-12', '2025-01', '2025-02']."""
    try:
        y, m = map(int, start.split("-"))
        y_end, m_end = map(int, end.split("-"))
        if not (1 <= m <= 12 and 1 <= m_end <= 12):
            raise ValueError
    except ValueError:
        sys.exit(f"Months must look like 2024-06, got {start!r} and {end!r}")
    if (y, m) > (y_end, m_end):
        sys.exit(f"--start {start} is after --end {end}")
    months = []
    while (y, m) <= (y_end, m_end):
        months.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months


# ---------------------------------------------------------------- manifest

def read_manifest() -> dict[str, dict]:
    if not MANIFEST.exists():
        return {}
    with MANIFEST.open(newline="") as f:
        return {row["file"]: row for row in csv.DictReader(f)}


def write_manifest(rows: dict[str, dict]) -> None:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    tmp = MANIFEST.with_suffix(".csv.tmp")
    with tmp.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for key in sorted(rows):
            writer.writerow({k: rows[key].get(k, "") for k in FIELDS})
    tmp.replace(MANIFEST)


def record(manifest: dict[str, dict], path: Path, kind: str, year_month: str = "", **columns) -> None:
    """Add or update one file's row in the manifest and save it."""
    key = str(path.relative_to(RAW))
    entry = manifest.get(key, {})
    entry.update(file=key, kind=kind, year_month=year_month, deleted_at="", **columns)
    manifest[key] = entry
    write_manifest(manifest)


# ---------------------------------------------------------------- download

def remote_size(url: str) -> int | None:
    """Size from a HEAD request; None if the file isn't published (403/404)."""
    resp = requests.head(url, allow_redirects=True, timeout=TIMEOUT)
    if resp.status_code in (403, 404):
        return None
    resp.raise_for_status()
    length = resp.headers.get("Content-Length")
    return int(length) if length else -1  # -1: exists, size unknown


def check_disk(needed_bytes: int, min_free_gb: float) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(RAW).free
    if free - max(needed_bytes, 0) < min_free_gb * GB:
        sys.exit(
            f"Stopping: {free / GB:.1f} GB free, and this file needs {needed_bytes / GB:.2f} GB "
            f"while keeping {min_free_gb:g} GB spare. Delete processed months first "
            f"(python ingestion/download.py delete ...)."
        )


def download(url: str, dest: Path, expected: int, min_free_gb: float, label: str) -> float:
    """Stream url to dest via dest.part. Returns seconds taken."""
    check_disk(expected, min_free_gb)
    size = f"{expected / 1e6:,.0f} MB" if expected > 0 else "size unknown"
    print(f"{label}: downloading {size} ...", flush=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    for attempt in range(1, 4):
        started = time.monotonic()
        try:
            with requests.get(url, stream=True, timeout=TIMEOUT) as resp:
                resp.raise_for_status()
                with part.open("wb") as f:
                    for chunk in resp.iter_content(CHUNK):
                        f.write(chunk)
            got = part.stat().st_size
            if expected > 0 and got != expected:
                raise IOError(f"got {got:,} bytes, expected {expected:,}")
            part.replace(dest)
            return time.monotonic() - started
        except (requests.RequestException, IOError) as err:
            part.unlink(missing_ok=True)
            if attempt == 3:
                raise
            print(f"    attempt {attempt} failed ({err}); retrying in {10 * attempt}s")
            time.sleep(10 * attempt)
    raise AssertionError("unreachable")


def parquet_stats(path: Path) -> tuple[int, int]:
    """Row count and uncompressed size, read from the Parquet footer only."""
    meta = pq.ParquetFile(path).metadata
    uncompressed = sum(
        meta.row_group(i).column(j).total_uncompressed_size
        for i in range(meta.num_row_groups)
        for j in range(meta.num_columns)
    )
    return meta.num_rows, uncompressed


def safe_unzip(zip_path: Path, target: Path) -> list[str]:
    """Extract files flat into target, ignoring folders inside the zip.

    Using only each member's base name means no member can write outside
    target, whatever paths the zip contains.
    """
    target.mkdir(parents=True, exist_ok=True)
    names = []
    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.infolist():
            name = Path(member.filename).name
            if member.is_dir() or not name or name.startswith("."):
                continue
            with zf.open(member) as src, (target / name).open("wb") as dst:
                shutil.copyfileobj(src, dst)
            names.append(name)
    return names


# ---------------------------------------------------------------- commands

def cmd_trips(args) -> int:
    rows = read_manifest()
    failures = []
    for ym in month_range(args.start, args.end):
        for kind in args.kinds:
            url = TRIP_URL.format(kind=kind, ym=ym)
            dest = RAW / kind / f"{kind}_tripdata_{ym}.parquet"
            label = f"{kind:6} {ym}"
            try:
                expected = remote_size(url)
                if expected is None:
                    print(f"{label}: not published yet")
                    failures.append(label)
                    continue
                if dest.exists() and dest.stat().st_size == expected:
                    secs = None
                else:
                    secs = download(url, dest, expected, args.min_free_gb, label)
                n_rows, uncompressed = parquet_stats(dest)
            except Exception as err:  # keep going; report at the end
                print(f"{label}: FAILED ({err})")
                failures.append(label)
                continue
            size = dest.stat().st_size
            entry = rows.get(str(dest.relative_to(RAW)), {})
            record(
                rows, dest, kind, ym,
                bytes=size, uncompressed_bytes=uncompressed, rows=n_rows,
                downloaded_at=entry.get("downloaded_at") if secs is None and entry.get("downloaded_at") else now(),
            )
            how = "already here" if secs is None else f"{secs:.0f}s, {size / 1e6 / max(secs, 0.1):.0f} MB/s"
            print(f"{label}: {size / 1e6:,.0f} MB, {uncompressed / 1e9:.2f} GB uncompressed, {n_rows:,} rows ({how})")
    if failures:
        print(f"\nNot downloaded: {', '.join(failures)}")
        return 1
    return 0


def cmd_reference(args) -> int:
    rows = read_manifest()
    for rel, url in REFERENCE.items():
        dest = RAW / rel
        if dest.exists() and not args.refresh:
            print(f"{rel}: already here (use --refresh to download again)")
            continue
        expected = remote_size(url)
        if expected is None:
            print(f"{rel}: FAILED (not available at {url})")
            return 1
        secs = download(url, dest, expected, args.min_free_gb, rel)
        extra = {"bytes": dest.stat().st_size, "downloaded_at": now()}
        if dest.suffix == ".csv":
            with dest.open(newline="", encoding="utf-8") as f:
                extra["rows"] = sum(1 for _ in csv.reader(f)) - 1
            note = f"{extra['rows']:,} rows"
        else:
            files = safe_unzip(dest, dest.with_suffix(""))
            note = f"unzipped {len(files)} files to {dest.with_suffix('').relative_to(REPO)}"
        record(rows, dest, "reference", **extra)
        print(f"{rel}: {extra['bytes'] / 1e6:,.1f} MB, {note} ({secs:.0f}s)")
    return 0


def cmd_delete(args) -> int:
    rows = read_manifest()
    freed = 0
    for ym in month_range(args.start, args.end):
        for kind in args.kinds:
            dest = RAW / kind / f"{kind}_tripdata_{ym}.parquet"
            if not dest.exists():
                continue
            freed += dest.stat().st_size
            dest.unlink()
            key = str(dest.relative_to(RAW))
            if key in rows:
                rows[key]["deleted_at"] = now()
            print(f"{kind:6} {ym}: deleted")
    write_manifest(rows)
    print(f"Freed {freed / GB:.2f} GB. The manifest keeps their sizes and row counts.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (("trips", "download monthly trip files"), ("delete", "delete monthly trip files")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--start", required=True, help="first month, like 2024-01")
        p.add_argument("--end", required=True, help="last month, like 2024-06")
        p.add_argument("--kinds", nargs="+", choices=KINDS, default=list(KINDS))
        p.add_argument("--min-free-gb", type=float, default=5.0,
                       help="stop before a download would leave less than this much disk free")

    p = sub.add_parser("reference", help="download taxi zones and liquor licenses")
    p.add_argument("--refresh", action="store_true", help="download again even if present")
    p.add_argument("--min-free-gb", type=float, default=5.0)

    args = parser.parse_args()
    return {"trips": cmd_trips, "reference": cmd_reference, "delete": cmd_delete}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
