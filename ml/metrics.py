"""Error measures for quantile predictions (Part B)."""

import numpy as np


def score(y: np.ndarray, pred: np.ndarray, quantiles: list[float]) -> dict:
    """y is (n,), pred is (n, k) with one column per quantile.

    mae / medae        error of the median prediction, in dollars or minutes
    pinball            average quantile loss over all predicted quantiles (lower is better)
    share_below        for each quantile q, the share of real values at or below the
                       prediction; a calibrated model gives about q
    inside_p10_p90     share of real values between the p10 and p90 predictions
                       (about 0.80 for a calibrated model); fare models only
    """
    y = np.asarray(y, dtype="float64")
    pred = np.asarray(pred, dtype="float64")
    i50 = quantiles.index(0.5)
    err = y - pred[:, i50]
    pinball = [
        float(np.mean(np.maximum(q * (y - pred[:, i]), (q - 1) * (y - pred[:, i]))))
        for i, q in enumerate(quantiles)
    ]
    out = {
        "n": int(len(y)),
        "mae": float(np.mean(np.abs(err))),
        "medae": float(np.median(np.abs(err))),
        "pinball": float(np.mean(pinball)),
        "share_below": {str(q): float(np.mean(y <= pred[:, i])) for i, q in enumerate(quantiles)},
    }
    if 0.1 in quantiles and 0.9 in quantiles:
        lo, hi = pred[:, quantiles.index(0.1)], pred[:, quantiles.index(0.9)]
        out["inside_p10_p90"] = float(np.mean((y >= lo) & (y <= hi)))
        out["mean_width"] = float(np.mean(hi - lo))
    return out
