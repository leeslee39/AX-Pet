"""카테고리별 평가 — 아는 칸(mask=1)만 센다."""
import numpy as np

from vit.categories import CATEGORIES


def average_precision(y: np.ndarray, s: np.ndarray) -> float:
    if y.sum() == 0:
        return float("nan")
    y = y[np.argsort(-s)]
    hits = np.cumsum(y)
    return float((hits / np.arange(1, len(y) + 1))[y == 1].mean())


def best_threshold(y: np.ndarray, p: np.ndarray) -> tuple[float, float]:
    """F1 이 가장 높은 판정 기준값. 양성이 없으면 0.5."""
    if y.sum() == 0:
        return 0.5, float("nan")
    best = (0.5, -1.0)
    for t in np.linspace(0.05, 0.95, 37):
        pred = p >= t
        tp = float((pred & (y == 1)).sum())
        f1 = 2 * tp / (pred.sum() + y.sum()) if tp else 0.0
        if f1 > best[1]:
            best = (float(t), f1)
    return best


def report(y: np.ndarray, mask: np.ndarray, p: np.ndarray, verbose: bool = True) -> tuple[dict, dict]:
    """(카테고리별 지표, 판정 기준값)"""
    out, thresholds = {}, {}
    for j, c in enumerate(CATEGORIES):
        known = mask[:, j] > 0
        t, f1 = best_threshold(y[known, j], p[known, j])
        thresholds[c] = t
        out[c] = {"known": int(known.sum()), "pos": int(y[known, j].sum()),
                  "ap": average_precision(y[known, j], p[known, j]), "f1": f1, "threshold": t}
        if verbose:
            print(f"  {c:12s} 확인된 사진 {out[c]['known']:4d} (양성 {out[c]['pos']:3d})  "
                  f"AP {out[c]['ap']:.3f}  F1 {f1:.3f}  기준 {t:.2f}")
    return out, thresholds
