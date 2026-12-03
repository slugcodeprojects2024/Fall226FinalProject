"""Write the real schema of every output table to contracts/schema_<month>.md.

It reads the Parquet files themselves, so the document shows what is actually
on disk rather than what the contract says should be there.

Run locally from the repo root after the batch job:
    .venv/bin/python etl/print_schema.py --month 2024-06
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.dataset as ds

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data"
TABLES = [
    ("gold/nightlife_zones", None),
    ("gold/route_hour_prices", "year_quarter"),
    ("gold/pickup_hour_totals", "year_quarter"),
    ("gold/zone_hour_waits", "year_quarter"),
    ("gold/group_hour_waits", "year_quarter"),
    ("silver/night_trips", "year_month"),
    ("silver/trips_sample", "year_month"),
]


def quarter_of(ym: str) -> str:
    return f"{ym[:4]}-Q{(int(ym[5:]) - 1) // 3 + 1}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--month", required=True, help="the processed month, like 2024-06")
    args = parser.parse_args()
    quarter = quarter_of(args.month)

    lines = [
        f"# Output schema for {args.month}",
        "",
        f"Printed from the Parquet files by `etl/print_schema.py` on "
        f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. Column meanings are in [README.md](README.md).",
        "",
        f"Quarter tables show partition `{quarter}`. If only {args.month} has been processed, that quarter holds just this one month.",
        "",
        "| Table | Partition shown | Rows | Size on disk |",
        "|---|---|---|---|",
    ]
    details = []
    for name, part in TABLES:
        path = DATA / name
        if not path.exists():
            lines.append(f"| `{name}` | | not written yet | |")
            continue
        dataset = ds.dataset(path, format="parquet", partitioning="hive" if part else None)
        value = {"year_month": args.month, "year_quarter": quarter}.get(part)
        rows = dataset.count_rows(filter=ds.field(part) == value) if part else dataset.count_rows()
        files = [Path(f) for f in dataset.files]
        size = sum(f.stat().st_size for f in files if (not part or f"{part}={value}" in str(f)))
        lines.append(f"| `{name}` | {f'{part}={value}' if part else 'all'} | {rows:,} | {size / 1e6:,.1f} MB |")
        details += ["", f"## `{name}`", "", "| Column | Type |", "|---|---|"]
        details += [f"| `{field.name}` | {field.type} |" for field in dataset.schema]
    (REPO / "contracts" / f"schema_{args.month}.md").write_text("\n".join(lines + details) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
