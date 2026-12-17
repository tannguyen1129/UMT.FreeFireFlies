"""Persistence-guided corrections. No outcome is accepted by the prediction API."""

import numpy as np

GRID = np.arange(21) / 20
BASES = {"M4": "A1", "M3": "A2", "M6": "A3"}
WEEK = 168


def group(p, m, prev):
    return np.where(np.isfinite(prev), 2 * (p >= 35) + ((m - p) * (p - prev) > 0), -1)


def fit(p, m, y, prev):
    """Arrays are hour x node x horizon. Include only matured OOF outcomes."""
    if (
        p.shape != m.shape
        or m.shape != y.shape
        or p.shape != prev.shape
        or p.ndim != 3
        or p.shape[-1] != 3
    ):
        raise ValueError("unaligned observations")
    if not all(np.isfinite(a).all() for a in [p, m, y]):
        raise ValueError("non-finite observations")
    losses = np.stack(
        [abs(p[:, :, 1:] + a * (m[:, :, 1:] - p[:, :, 1:]) - y[:, :, 1:]) for a in GRID]
    )
    common = int(losses.mean((1, 2, 3)).argmin())
    result = {
        "A": {"default": [0.0, GRID[common], GRID[common]]},
        "B1": {"default": [0.0]},
        "B2": {"default": [0.0], "groups": {}},
        "C": {"default": [0.0, 0.0, 0.0], "groups": {}},
    }
    for h in [1, 2]:
        loss = losses[:, :, :, h - 1]
        base = loss.mean((1, 2))
        alpha = GRID[base.argmin()]
        result["B1"]["default"].append(alpha)
        result["B2"]["default"].append(alpha)
        g = group(p[:, :, h], m[:, :, h], prev[:, :, h])
        for i in range(4):
            mask = g == i
            count = mask.sum(1)
            valid = count > 0
            n = int(valid.sum())
            total = ((loss * mask).sum(2)[:, valid] / count[valid]).sum(1)
            # Prior is the unconditional, horizon-specific MAE curve (72 hourly equivalents).
            b = GRID[(total + 72 * base).argmin()] if n >= 24 else alpha
            risk = (total[-1] - total[0]) / (n + 72)
            key = f"{h + 1}:{i}"
            result["B2"]["groups"][key] = {"n_hours": n, "alpha": b}
            result["C"]["groups"][key] = {
                "n_hours": n,
                "risk": risk,
                "alpha": float(n >= 24 and risk < -0.1),
            }
    return result


def predict(config, p, m=None, prev=None):
    """Inputs end in [1h,2h,3h]. A missing current value must not be imputed."""
    p = np.asarray(p, dtype=float)
    if p.ndim == 0 or p.shape[-1] != 3 or not np.isfinite(p).all() or np.any(p < 0):
        raise ValueError("invalid persistence")
    if m is None:
        return p.copy(), np.zeros_like(p)
    m = np.asarray(m, dtype=float)
    if m.shape != p.shape:
        raise ValueError("unaligned candidate")
    prev = np.full_like(p, np.nan) if prev is None else np.asarray(prev, dtype=float)
    if prev.shape != p.shape:
        raise ValueError("unaligned history")
    weights = np.asarray(config["default"], dtype=float)
    if weights.shape != (3,) or weights[0] != 0:
        raise ValueError("invalid 1h rule")
    a = np.broadcast_to(weights, p.shape).copy()
    ok = np.isfinite(m) & (m >= 0)
    m = np.where(ok, m, p)
    g = group(p, m, prev)
    for key, stats in config.get("groups", {}).items():
        h, k = map(int, key.split(":"))
        if h not in (2, 3) or k not in range(4):
            raise ValueError("invalid context")
        a[..., h - 1] = np.where(g[..., h - 1] == k, stats["alpha"], a[..., h - 1])
    if not np.isfinite(a).all() or (a < 0).any() or (a > 1).any():
        raise ValueError("invalid alpha")
    a[~ok] = 0
    return p + a * (m - p), a


def folds(n):
    if n < 2 * WEEK or n % WEEK:
        raise ValueError("need complete weeks")
    for start in range(WEEK, n, WEEK):
        yield slice(0, start - 3), slice(start, start + WEEK)
