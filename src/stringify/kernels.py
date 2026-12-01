"""Numba hot loops: line compositing and CIELAB error-delta scoring."""
from __future__ import annotations

import math

import numpy as np
from numba import njit, prange

from .color import _EPS, _KAPPA, _M, _WHITE


@njit(cache=True, inline="always")
def _f(t):
    if t > _EPS:
        return math.pow(t, 1.0 / 3.0)
    return (_KAPPA * t + 16.0) / 116.0


@njit(cache=True)
def _lin_to_lab_px(r, g, b):
    x = (_M[0, 0] * r + _M[0, 1] * g + _M[0, 2] * b) / _WHITE[0]
    y = (_M[1, 0] * r + _M[1, 1] * g + _M[1, 2] * b) / _WHITE[1]
    z = (_M[2, 0] * r + _M[2, 1] * g + _M[2, 2] * b) / _WHITE[2]
    fx = _f(x)
    fy = _f(y)
    fz = _f(z)
    return 116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)


@njit(cache=True)
def composite(canvas, idx, alpha, color_lin):
    for k in range(idx.shape[0]):
        i = idx[k]
        a = alpha[k]
        for c in range(3):
            canvas[i, c] = canvas[i, c] * (1.0 - a) + color_lin[c] * a


@njit(cache=True)
def add_coverage(cov, idx, alpha):
    """Track how much of each cell is covered by thread (0 = bare board, 1 = fully covered)."""
    for k in range(idx.shape[0]):
        i = idx[k]
        cov[i] = cov[i] + alpha[k] * (1.0 - cov[i])


@njit(cache=True)
def _sqerr(r, g, b, t):
    L, A, B = _lin_to_lab_px(r, g, b)
    return (L - t[0]) ** 2 + (A - t[1]) ** 2 + (B - t[2]) ** 2


@njit(cache=True)
def line_delta(canvas, target_lab, weight, idx, alpha, color_lin, cov, lam, bias):
    """Change in weighted CIELAB error if this line were added, minus `lam` x the bare
    board it would cover (density credit; lam = 0 is pure accuracy), plus `bias` per unit
    of coverage (a per-cell cost for this thread, used by color separation; zeros = none)."""
    total = 0.0
    cr = np.float64(color_lin[0])
    cg = np.float64(color_lin[1])
    cb = np.float64(color_lin[2])
    for k in range(idx.shape[0]):
        i = idx[k]
        a = np.float64(alpha[k])
        r0 = np.float64(canvas[i, 0])
        g0 = np.float64(canvas[i, 1])
        b0 = np.float64(canvas[i, 2])
        t = target_lab[i]
        new = _sqerr(r0 * (1 - a) + cr * a, g0 * (1 - a) + cg * a, b0 * (1 - a) + cb * a, t)
        cur = _sqerr(r0, g0, b0, t)
        total += weight[i] * (new - cur - lam * a * (1.0 - cov[i]) + a * bias[i])
    return total


@njit(cache=True)
def best_from_pin(pin, offsets, idx, alpha, pair_index, used, canvas, target_lab, weight, color_lin, cov, lam, bias):
    best_d = -1
    best = np.inf
    for d in range(pair_index.shape[1]):
        p = pair_index[pin, d]
        if p < 0 or used[p]:
            continue
        s = offsets[p]
        e = offsets[p + 1]
        v = line_delta(canvas, target_lab, weight, idx[s:e], alpha[s:e], color_lin, cov, lam, bias)
        if v < best:
            best = v
            best_d = d
    return best_d, best


@njit(cache=True, parallel=True)
def best_any_pair(offsets, idx, alpha, pair_a, pair_b, used, canvas, target_lab, weight, color_lin, cov, lam, bias):
    n = pair_a.shape[0]
    deltas = np.full(n, np.inf)
    for p in prange(n):
        if not used[p]:
            s = offsets[p]
            e = offsets[p + 1]
            deltas[p] = line_delta(canvas, target_lab, weight, idx[s:e], alpha[s:e], color_lin, cov, lam, bias)
    best_p = -1
    best = np.inf
    for p in range(n):  # sequential scan: ties resolve to the lowest index
        if deltas[p] < best:
            best = deltas[p]
            best_p = p
    if best_p < 0:
        return -1, -1, np.inf
    return pair_a[best_p], pair_b[best_p], best


@njit(cache=True)
def total_error(canvas, target_lab, weight):
    total = 0.0
    for i in range(canvas.shape[0]):
        total += weight[i] * _sqerr(
            np.float64(canvas[i, 0]), np.float64(canvas[i, 1]), np.float64(canvas[i, 2]), target_lab[i])
    return total


@njit(cache=True)
def best_from_pin_norm(pin, offsets, idx, alpha, pair_index, used, canvas, target_lab, weight,
                       color_lin, cov, lam, bias, lensum):
    """Like best_from_pin, but ranks lines by error change per unit of thread laid
    (delta / coverage), so when every line makes things worse it picks the least harmful
    one for its length instead of the shortest one. Returns (dest, raw delta)."""
    best_d = -1
    best = np.inf
    best_raw = np.inf
    for d in range(pair_index.shape[1]):
        p = pair_index[pin, d]
        if p < 0 or used[p] or lensum[p] <= 0:
            continue
        s = offsets[p]
        e = offsets[p + 1]
        v = line_delta(canvas, target_lab, weight, idx[s:e], alpha[s:e], color_lin, cov, lam, bias)
        if v / lensum[p] < best:
            best = v / lensum[p]
            best_raw = v
            best_d = d
    return best_d, best_raw


@njit(cache=True, parallel=True)
def best_any_pair_norm(offsets, idx, alpha, pair_a, pair_b, used, canvas, target_lab, weight,
                       color_lin, cov, lam, bias, lensum):
    n = pair_a.shape[0]
    score = np.full(n, np.inf)
    for p in prange(n):
        if not used[p] and lensum[p] > 0:
            s = offsets[p]
            e = offsets[p + 1]
            score[p] = line_delta(canvas, target_lab, weight, idx[s:e], alpha[s:e], color_lin,
                                  cov, lam, bias) / lensum[p]
    best_p = -1
    best = np.inf
    for p in range(n):
        if score[p] < best:
            best = score[p]
            best_p = p
    if best_p < 0:
        return -1, -1, np.inf
    return pair_a[best_p], pair_b[best_p], best
