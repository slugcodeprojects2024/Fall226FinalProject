#!/usr/bin/env python
"""Pack the MLflow runs and registry into one zip that works on another machine.

    python ml/export_mlflow.py --data-dir data            # writes LastCallMLflow.zip

Training logs to a SQLite file (data/mlflow.db) and stores each run's files under mlruns/
in the repo, with absolute paths on the machine that trained. Those paths do not exist on
another laptop or inside the MLflow container, so a plain copy of the database shows the runs
but cannot open their artifacts.

This script copies the database, rewrites every stored path to /data/mlartifacts (where the
Docker MLflow service sees data/mlartifacts), and zips that copy with the artifact files.
Your own data/mlflow.db and mlruns/ are never changed.

To use the zip on another machine, from the repo root:

    unzip LastCallMLflow.zip -d data/
    make up                                  # MLflow at http://localhost:5000

The unzip replaces data/mlflow.db, so do it on a clone that has no runs of its own.
"""

import argparse
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path

TARGET = "/data/mlartifacts"  # where the MLflow container sees data/mlartifacts


def text_columns(con: sqlite3.Connection):
    for (table,) in con.execute("select name from sqlite_master where type = 'table'").fetchall():
        for _, col, ctype, *_ in con.execute(f'pragma table_info("{table}")').fetchall():
            if ctype.upper() in ("", "TEXT") or ctype.upper().startswith(("VARCHAR", "NVARCHAR", "CLOB")):
                yield table, col


def find_root(con: sqlite3.Connection) -> str:
    """The folder that holds one sub-folder per experiment, from the stored artifact locations."""
    roots = set()
    for (loc,) in con.execute("select artifact_location from experiments where artifact_location is not null"):
        loc = loc.removeprefix("file://").removeprefix("file:")
        if not loc.startswith("/"):
            raise SystemExit(f"Experiment artifact location {loc!r} is not an absolute path; paste it to Derek's helper.")
        roots.add(loc.rstrip("/").rsplit("/", 1)[0])
    if len(roots) != 1:
        raise SystemExit(f"Expected one artifact root, found {sorted(roots)}.")
    return roots.pop()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--artifacts", default=None, help="artifact folder on this machine (default: the root stored in the database)")
    ap.add_argument("--out", default="LastCallMLflow.zip")
    args = ap.parse_args()

    db = Path(args.data_dir) / "mlflow.db"
    if not db.exists():
        raise SystemExit(f"{db} not found")

    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "mlflow.db"
        shutil.copy(db, copy)
        con = sqlite3.connect(copy)
        root = find_root(con)
        art = Path(args.artifacts) if args.artifacts else Path(root)
        if not art.exists():
            raise SystemExit(f"Artifact folder {art} not found. Pass the folder with --artifacts.")

        changed = 0
        for table, col in text_columns(con):
            cur = con.execute(f'update "{table}" set "{col}" = replace("{col}", ?, ?) where "{col}" like ?',
                              (root, TARGET, f"%{root}%"))
            changed += cur.rowcount
        con.commit()
        left = sum(con.execute(f'select count(*) from "{t}" where "{c}" like ?', (f"%{root}%",)).fetchone()[0]
                   for t, c in text_columns(con))
        n_runs = con.execute("select count(*) from runs").fetchone()[0]
        n_models = con.execute("select count(*) from registered_models").fetchone()[0]
        con.execute("vacuum")
        con.close()
        if left:
            raise SystemExit(f"{left} values still hold the old path {root}. Nothing was written.")

        out = Path(args.out)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copy, "mlflow.db")
            files = [p for p in sorted(art.rglob("*")) if p.is_file()]
            for p in files:
                z.write(p, Path("mlartifacts") / p.relative_to(art))

    mb = out.stat().st_size / 1e6
    print(f"{n_runs} runs and {n_models} registered models. Rewrote {changed} stored paths from {root} to {TARGET}.")
    print(f"Packed {len(files)} artifact files. Wrote {out} ({mb:.1f} MB).")
    print("On another machine: unzip it into data/ and run make up.")


if __name__ == "__main__":
    main()
