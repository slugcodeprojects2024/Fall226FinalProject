#!/usr/bin/env python
"""Train, evaluate and register the Part B models.

    python ml/train.py --data-dir data

For each model (fare_yellow, fare_rideshare, duration, wait_rideshare) it:
  1. builds the training rows from silver/trips_sample plus a share of silver/night_trips,
  2. trains XGBoost quantile models (p10, p50, p90; duration p50; wait p50, p90),
  3. scores them on the test quarter against the lookup baseline, overall and for
     late-night trips from nightlife zones,
  4. logs everything to MLflow and registers the model with the alias `champion`.

See ml/README.md for the options and what each output means.
"""

import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

import mlflow
import numpy as np
import pandas as pd
import xgboost as xgb
from mlflow import MlflowClient
from mlflow.models import ModelSignature
from mlflow.types.schema import ColSpec, Schema

import model_def
from baseline import LookupBaseline
from data_prep import add_lookup_keys, load_frames, load_zone_table, month_to_quarter
from eval_report import write_report
from metrics import score
from model_def import KINDS, build_features, feature_names, time_index, to_local_naive

ALL_MODELS = list(KINDS)


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data-dir", default="data", help="folder with silver/, gold/ and ml/zone_features.parquet")
    p.add_argument("--models", nargs="+", default=ALL_MODELS, choices=ALL_MODELS)
    p.add_argument("--train-through", default="2026-Q2", help="last quarter used for training")
    p.add_argument("--test-quarter", default="2026-Q3", help="quarter held out for testing")
    p.add_argument("--night-frac", type=float, default=0.10, help="share of night_trips added to training")
    p.add_argument("--max-rows", type=int, default=3_000_000, help="cap on training rows, spread evenly over months")
    p.add_argument("--eval-night-cap", type=int, default=100_000, help="max night_trips rows per test month")
    p.add_argument("--trees", type=int, default=400)
    p.add_argument("--depth", type=int, default=7)
    p.add_argument("--learning-rate", type=float, default=0.1)
    p.add_argument("--fast", action="store_true", help="small and quick, for checking that everything runs")
    p.add_argument("--no-register", action="store_true", help="log runs but do not register models")
    p.add_argument("--champion-tolerance", type=float, default=0.05,
                   help="set the champion alias if the model's median error is at most this much worse than the "
                        "baseline's (default 5%%); the table still reports the exact numbers")
    p.add_argument("--force-champion", action="store_true", help="set the alias whatever the comparison says")
    p.add_argument("--refit-all", action="store_true",
                   help="after testing, retrain on all months including the test quarter and register that model")
    p.add_argument("--tracking-uri", default=None, help="default: $MLFLOW_TRACKING_URI or sqlite in --data-dir")
    p.add_argument("--experiment", default="nyc_last_call_models")
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()
    if args.fast:
        args.trees, args.depth, args.max_rows = 60, 6, 300_000
    return args


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return "unknown"


def fit(kind, X, y, args, n_trees=None, early_stopping=True):
    qs = KINDS[kind]["quantiles"]
    model = xgb.XGBRegressor(
        objective="reg:quantileerror",
        quantile_alpha=np.array(qs) if len(qs) > 1 else qs[0],
        tree_method="hist", n_estimators=n_trees or args.trees, learning_rate=args.learning_rate,
        max_depth=args.depth, min_child_weight=5, subsample=0.8, colsample_bytree=0.8,
        early_stopping_rounds=25 if early_stopping else None, random_state=args.seed,
    )
    if early_stopping:
        val = np.random.default_rng(args.seed).random(len(X)) < 0.03
        model.fit(X[~val], y[~val], eval_set=[(X[val], y[val])], verbose=False)
        best = int(model.best_iteration)
    else:
        model.fit(X, y, verbose=False)
        best = model.n_estimators - 1
    return model, best


def predict(model, best_iteration, X) -> np.ndarray:
    raw = np.asarray(model.predict(X, iteration_range=(0, best_iteration + 1))).reshape(len(X), -1)
    return np.maximum(np.sort(raw, axis=1), 0.0)


def t_max_of(frame) -> float:
    return float(np.nanmax(time_index(to_local_naive(frame["ts"].to_numpy()))))


def register(kind, model, best_iteration, zones, meta, args, results):
    example = pd.DataFrame({
        "pu_zone": [79], "do_zone": [230], "pickup_ts": ["2026-09-26T02:30:00"], "mode": ["uber"],
    })
    # mode is optional for every model; do_zone is optional only where the model ignores it
    signature = ModelSignature(inputs=Schema([
        ColSpec("long", "pu_zone"),
        ColSpec("long", "do_zone", required=KINDS[kind]["route"]),
        ColSpec("string", "pickup_ts"),
        ColSpec("string", "mode", required=False),
    ]))
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        model.save_model(tmp / "booster.ubj")
        (tmp / "meta.json").write_text(json.dumps(meta, indent=2))
        zones.reset_index().to_parquet(tmp / "zones.parquet")
        info = mlflow.pyfunc.log_model(
            name="model",
            python_model=str(Path(model_def.__file__).resolve()),
            artifacts={"booster": str(tmp / "booster.ubj"), "meta": str(tmp / "meta.json"),
                       "zones": str(tmp / "zones.parquet")},
            input_example=example,
            signature=signature,
            pip_requirements=[f"xgboost=={xgb.__version__}", f"mlflow=={mlflow.__version__}",
                              "pandas", "numpy", "pyarrow"],
            registered_model_name=None if args.no_register else kind,
        )
    if args.no_register:
        return None, "not registered (--no-register)"
    version = str(info.registered_model_version)
    overall = results.get("overall")
    ratio = overall["model"]["mae"] / overall["baseline"]["mae"] if overall and overall["baseline"]["mae"] else 1.0
    if ratio <= 1 + args.champion_tolerance or args.force_champion:
        MlflowClient().set_registered_model_alias(kind, "champion", version)
        note = "" if ratio <= 1 else f" (WARNING: median error is {ratio - 1:.1%} worse than the baseline's)"
        return version, f"champion set{note}"
    return version, (f"NOT promoted: median error is {ratio - 1:.0%} worse than the baseline's, more than the "
                     f"{args.champion_tolerance:.0%} allowed (see --champion-tolerance, --force-champion)")


def train_one(kind, args, zones):
    started = time.time()
    spec = KINDS[kind]
    print(f"\n=== {kind}: loading rows", flush=True)
    frames = load_frames(args.data_dir, kind, args.test_quarter, args.night_frac, args.max_rows,
                         args.eval_night_cap, args.seed)
    pool, split = frames["pool"], frames["split"]
    train = pool[(~pool["is_test"]) & (pool["month"].map(month_to_quarter) <= args.train_through)]
    if len(train) == 0:
        raise SystemExit(f"{kind}: no training rows up to {args.train_through}")
    t_max = t_max_of(train)
    print(f"{kind}: {len(train):,} training rows over {train['month'].nunique()} months; "
          f"test split: {split['mode']}", flush=True)

    X = build_features(train, kind, zones, t_max)
    y = train["y"].to_numpy()
    model, best = fit(kind, X, y, args)

    baseline = LookupBaseline(args.data_dir, kind, args.train_through)
    baseline_leaks = split["mode"] == "day_holdout"
    results = {}
    for name, frame in (("overall", frames["eval_overall"]), ("nightlife_late", frames["eval_night"])):
        if len(frame) == 0:
            continue
        pred_model = predict(model, best, build_features(frame, kind, zones, t_max))
        pred_base, level = baseline.predict(add_lookup_keys(frame))
        answered = level >= 0
        y_true = frame["y"].to_numpy()
        results[name] = {
            "model": score(y_true[answered], pred_model[answered], spec["quantiles"]),
            "baseline": score(y_true[answered], pred_base[answered], spec["quantiles"]),
            "baseline_exact_cell_share": float((level == 0).mean()),
            "baseline_unanswered_share": float((~answered).mean()),
        }
        m, b = results[name]["model"], results[name]["baseline"]
        print(f"{kind} [{name}] n={m['n']:,}  MAE model {m['mae']:.3f} vs baseline {b['mae']:.3f}  "
              f"pinball {m['pinball']:.3f} vs {b['pinball']:.3f}", flush=True)

    final_model, final_best, final_t_max, rows_used = model, best, t_max, len(train)
    if args.refit_all:
        everything = pool
        final_t_max = t_max_of(everything)
        final_model, final_best = fit(kind, build_features(everything, kind, zones, final_t_max),
                                      everything["y"].to_numpy(), args, n_trees=best + 1, early_stopping=False)
        rows_used = len(everything)

    meta = {
        "kind": kind, "quantiles": spec["quantiles"], "output_columns": spec["output_columns"],
        "features": feature_names(kind), "t_max": final_t_max, "best_iteration": int(final_best),
        "train_through": args.train_through, "test_quarter": args.test_quarter,
        "refit_all": bool(args.refit_all), "training_rows": int(rows_used), "git_commit": git_commit(),
    }
    with mlflow.start_run(run_name=kind):
        mlflow.log_params({
            "kind": kind, "train_through": args.train_through, "test_quarter": args.test_quarter,
            "split_mode": split["mode"], "night_frac": args.night_frac, "max_rows": args.max_rows,
            "training_rows": rows_used, "trees_used": final_best + 1, "depth": args.depth,
            "learning_rate": args.learning_rate, "baseline_quarter": baseline.quarter,
            "refit_all": args.refit_all, "features": ",".join(feature_names(kind)),
        })
        mlflow.set_tags({"baseline_leaks_test": str(baseline_leaks), "git_commit": meta["git_commit"]})
        for name, res in results.items():
            short = "night" if name == "nightlife_late" else "overall"
            for who in ("model", "baseline"):
                mlflow.log_metrics({
                    f"{short}_{who}_mae": res[who]["mae"], f"{short}_{who}_medae": res[who]["medae"],
                    f"{short}_{who}_pinball": res[who]["pinball"],
                })
                if "inside_p10_p90" in res[who]:
                    mlflow.log_metric(f"{short}_{who}_inside_p10_p90", res[who]["inside_p10_p90"])
        mlflow.log_dict({"split": split, "results": results}, "eval.json")
        version, status = register(kind, final_model, final_best, zones, meta, args, results)
        if version:
            mlflow.set_tag("registered_version", version)

    out = Path(args.data_dir) / "ml" / "eval"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{kind}.json").write_text(json.dumps({
        "kind": kind, "meta": meta, "split": split, "baseline_quarter": baseline.quarter,
        "baseline_leaks_test": baseline_leaks, "results": results, "registry": status,
        "unit": "minutes" if kind in ("duration", "wait_rideshare") else "dollars",
    }, indent=2))
    print(f"{kind}: {status}; finished in {time.time() - started:.0f}s", flush=True)


def main():
    args = parse_args()
    data_dir = Path(args.data_dir)
    uri = args.tracking_uri or os.environ.get("MLFLOW_TRACKING_URI") or f"sqlite:///{(data_dir / 'mlflow.db').resolve()}"
    mlflow.set_tracking_uri(uri)
    mlflow.set_experiment(args.experiment)
    print(f"MLflow tracking: {uri}")
    zones = load_zone_table(data_dir)
    for kind in args.models:
        train_one(kind, args, zones)
    write_report(data_dir / "ml" / "eval")


if __name__ == "__main__":
    main()
