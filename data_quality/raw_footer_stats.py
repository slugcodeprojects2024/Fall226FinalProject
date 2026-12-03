"""Null counts and min/max per column for every raw TLC trip file, from the Parquet footers.

The raw files are deleted after each batch, but every Parquet file ends with a footer that
holds, for each column, the exact null count and the min and max of every row group. This
script reads only that footer: one HTTP range request of the last 256 KB per file, one file
at a time (the TLC's CDN blocks bursts of parallel range reads). Files still in data/raw
are read locally instead.

    .venv/bin/python data_quality/raw_footer_stats.py

Reads data/raw/manifest.csv for the list of files (written by ingestion/download.py).
Writes data_quality/out/raw_column_stats.csv: kind, year_month, column, rows, nulls, min, max.
"""
from __future__ import annotations

import csv
import io
import sys
import time
from pathlib import Path

import pyarrow.parquet as pq
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ingestion"))
from download import TRIP_URL  # noqa: E402  the same URLs the download script uses

DATA = ROOT / "data"
OUT = Path(__file__).with_name("out")
TAIL = 256 * 1024


class TailFile(io.RawIOBase):
    """A read-only remote file that fetches its last TAIL bytes once and serves
    footer reads from them; any read outside the tail is a separate range request."""

    def __init__(self, url: str, size: int, session: requests.Session):
        self.url, self.size, self.s, self.pos = url, size, session, 0
        self.tail_start = max(0, size - TAIL)
        self.tail = self._get(self.tail_start, size - 1)

    def _get(self, start: int, end: int) -> bytes:
        for attempt in range(4):
            try:
                r = self.s.get(self.url, headers={"Range": f"bytes={start}-{end}"}, timeout=60)
                r.raise_for_status()
                return r.content
            except requests.RequestException:
                if attempt == 3:
                    raise
                time.sleep(5 * 2 ** attempt)

    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos

    def seek(self, off, whence=0):
        self.pos = {0: off, 1: self.pos + off, 2: self.size + off}[whence]
        return self.pos

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.size - self.pos
        end = min(self.pos + n, self.size)
        if self.pos >= self.tail_start:
            data = self.tail[self.pos - self.tail_start:end - self.tail_start]
        else:
            data = self._get(self.pos, end - 1)
        self.pos += len(data)
        return data

    def readinto(self, b):
        data = self.read(len(b))
        b[:len(data)] = data
        return len(data)


def column_stats(meta) -> list[dict]:
    rows = []
    for i in range(meta.num_columns):
        name = meta.schema.column(i).name
        nulls, lo, hi, complete = 0, None, None, True
        for g in range(meta.num_row_groups):
            st = meta.row_group(g).column(i).statistics
            if st is None or not st.has_null_count:
                complete = False
                continue
            nulls += st.null_count
            if st.has_min_max and not isinstance(st.min, (bytes, str)):
                lo = st.min if lo is None else min(lo, st.min)
                hi = st.max if hi is None else max(hi, st.max)
        rows.append({"column": name, "rows": meta.num_rows,
                     "nulls": nulls if complete else "", "min": lo, "max": hi})
    return rows


def main() -> None:
    OUT.mkdir(exist_ok=True)
    manifest = DATA / "raw" / "manifest.csv"
    if not manifest.exists():
        manifest = Path(__file__).with_name("inputs") / "manifest.csv"   # the committed copy
    with open(manifest) as f:
        files = [r for r in csv.DictReader(f) if r["kind"] in ("yellow", "fhvhv")]
    session = requests.Session()
    out = []
    for r in sorted(files, key=lambda r: (r["kind"], r["year_month"])):
        local = DATA / "raw" / r["file"]
        if local.exists():
            meta, where = pq.ParquetFile(local).metadata, "local"
        else:
            url = TRIP_URL.format(kind=r["kind"], ym=r["year_month"])
            meta, where = pq.ParquetFile(TailFile(url, int(r["bytes"]), session)).metadata, "footer"
            time.sleep(0.5)
        if meta.num_rows != int(r["rows"]):
            sys.exit(f"{r['file']}: footer says {meta.num_rows} rows, manifest {r['rows']}")
        for c in column_stats(meta):
            out.append({"kind": r["kind"], "year_month": r["year_month"], **c})
        print(f"{r['kind']} {r['year_month']}: {meta.num_rows:,} rows ({where})", flush=True)
    path = OUT / "raw_column_stats.csv"
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["kind", "year_month", "column", "rows", "nulls", "min", "max"])
        w.writeheader()
        w.writerows(out)
    print(f"wrote {path} ({len(out)} rows)")


if __name__ == "__main__":
    main()
