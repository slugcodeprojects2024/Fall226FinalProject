#!/usr/bin/env python
"""Copies the `champion` version of each model out of MLflow into plain folders.

    python ml/export_models.py --data-dir data

Writes data/models/<name>/ for each model and data/models/MANIFEST.json. Put
data/models/ in the team Drive folder; Part C's API can then load a model with

    mlflow.pyfunc.load_model("data/models/fare_rideshare")

instead of the registry, which only exists on the laptop that trained it.
"""

import argparse
import json
import os
import shutil
from pathlib import Path

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

import mlflow
from mlflow import MlflowClient

NAMES = ["fare_yellow", "fare_rideshare", "duration", "wait_rideshare"]

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--tracking-uri", default=None)
    args = ap.parse_args()
    data = Path(args.data_dir)
    mlflow.set_tracking_uri(args.tracking_uri or os.environ.get("MLFLOW_TRACKING_URI")
                            or f"sqlite:///{(data / 'mlflow.db').resolve()}")
    client = MlflowClient()
    out = data / "models"
    out.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for name in NAMES:
        try:
            version = client.get_model_version_by_alias(name, "champion")
        except Exception:
            print(f"{name}: no champion alias, skipped")
            continue
        target = out / name
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)
        mlflow.artifacts.download_artifacts(artifact_uri=f"models:/{name}@champion", dst_path=str(target))
        # download_artifacts may nest the model one folder down; flatten it
        nested = [p for p in target.iterdir() if p.is_dir()]
        if not (target / "MLmodel").exists() and len(nested) == 1 and (nested[0] / "MLmodel").exists():
            for item in nested[0].iterdir():
                shutil.move(str(item), str(target / item.name))
            nested[0].rmdir()
        manifest[name] = {"version": version.version, "run_id": version.run_id, "folder": name}
        print(f"{name}: version {version.version} -> {target}")
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2))
    print(f"Wrote {out / 'MANIFEST.json'}")
