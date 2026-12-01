"""Anti-aliased thread line rasterization and a per-pair line cache."""
from __future__ import annotations

import math

import numba as nb
import numpy as np

from .geometry import pin_positions

_STEP = 0.1


@nb.njit(cache=True)
def _kernel(x0, y0, x1, y1, g, width, out_idx, out_a):
    """Walk the segment in <=0.1-cell steps; return number of cells written.

    Cells are emitted in order along the line (a straight line crosses each
    convex cell once, so consecutive merging yields unique cells).
    """
    dx = x1 - x0
    dy = y1 - y0
    length = math.sqrt(dx * dx + dy * dy)
    n = int(math.ceil(length / _STEP))
    if n < 1:
        n = 1
    seg = length / n
    count = 0
    last = -1
    for k in range(n):
        t = (k + 0.5) / n
        cx = int(math.floor(x0 + dx * t))
        cy = int(math.floor(y0 + dy * t))
        if cx < 0 or cy < 0 or cx >= g or cy >= g:
            continue
        flat = cy * g + cx
        if flat != last:
            out_idx[count] = flat
            out_a[count] = 0.0
            count += 1
            last = flat
        out_a[count - 1] += seg
    for i in range(count):
        v = out_a[i] * width
        out_a[i] = 1.0 if v > 1.0 else v
    return count


@nb.njit(cache=True)
def _build(pins, g, width, pair_a, pair_b, offsets, idx, alpha, fill):
    scr_i = np.empty(2 * g + 8, np.int32)
    scr_a = np.empty(2 * g + 8, np.float32)
    pos = 0
    for p in range(pair_a.shape[0]):
        a = pair_a[p]
        b = pair_b[p]
        c = _kernel(pins[a, 0], pins[a, 1], pins[b, 0], pins[b, 1], g, width, scr_i, scr_a)
        if fill:
            for k in range(c):
                idx[pos + k] = scr_i[k]
                alpha[pos + k] = scr_a[k]
        pos += c
        offsets[p + 1] = pos


def line_coverage(p0, p1, grid_size: int, width_cells: float):
    """Flat cell indices (y*g+x) and coverage min(1, width * length-in-cell)."""
    g = int(grid_size)
    # A segment spanning far outside the grid is bounded by sample count only.
    n = int(math.ceil(math.hypot(p1[0] - p0[0], p1[1] - p0[1]) / _STEP)) + 8
    oi = np.empty(max(n, 2 * g + 8), np.int32)
    oa = np.empty(max(n, 2 * g + 8), np.float32)
    c = _kernel(float(p0[0]), float(p0[1]), float(p1[0]), float(p1[1]), g, float(width_cells), oi, oa)
    return oi[:c].copy(), oa[:c].copy()


class LineCache:
    def __init__(self, num_pins: int, grid_size: int, width_cells: float, min_skip: int):
        n = int(num_pins)
        self.num_pins = n
        self.grid_size = int(grid_size)
        self.width_cells = float(width_cells)
        self.min_skip = int(min_skip)
        self.pins = pin_positions(n, self.grid_size)

        ii, jj = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
        d = np.abs(ii - jj)
        circ = np.minimum(d, n - d)
        ok = (circ >= self.min_skip) & (ii != jj)
        self.pair_index = np.full((n, n), -1, np.int32)
        ua, ub = np.nonzero(np.triu(ok))
        p = len(ua)
        self.pair_a = ua.astype(np.int32)
        self.pair_b = ub.astype(np.int32)
        self.pair_index[ua, ub] = np.arange(p, dtype=np.int32)
        self.pair_index[ub, ua] = np.arange(p, dtype=np.int32)

        g, w = self.grid_size, self.width_cells
        offsets = np.zeros(p + 1, np.int64)
        dummy_i = np.empty(0, np.int32)
        dummy_a = np.empty(0, np.float32)
        _build(self.pins, g, w, self.pair_a, self.pair_b, offsets, dummy_i, dummy_a, False)
        self.offsets = offsets
        self.idx = np.empty(int(offsets[-1]), np.int32)
        self.alpha = np.empty(int(offsets[-1]), np.float32)
        _build(self.pins, g, w, self.pair_a, self.pair_b, np.zeros(p + 1, np.int64), self.idx, self.alpha, True)

    def line(self, a: int, b: int):
        p = int(self.pair_index[a, b])
        if p < 0:
            raise ValueError(f"pair ({a}, {b}) not allowed")
        s, e = int(self.offsets[p]), int(self.offsets[p + 1])
        return self.idx[s:e], self.alpha[s:e]
