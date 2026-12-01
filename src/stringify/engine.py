"""Layered greedy generation: interleaved per-color chunks of continuous thread."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .color import hex_to_linear, linear_to_lab, linear_to_srgb
from .config import Settings, ThreadColor
from .imageprep import Target
from .kernels import add_coverage, best_any_pair, best_from_pin, composite, total_error
from .raster import LineCache


@dataclass
class Chunk:
    color_index: int
    pins: list[int] = field(default_factory=list)  # 1-based; pins[0] is the start pin

    def num_lines(self) -> int:
        return max(0, len(self.pins) - 1)


@dataclass
class Result:
    chunks: list[Chunk]
    palette: list[ThreadColor]
    settings: Settings
    stopped_early: bool
    final_error: float

    def lines_per_color(self) -> list[int]:
        out = [0] * len(self.palette)
        for ch in self.chunks:
            out[ch.color_index] += ch.num_lines()
        return out

    def total_lines(self) -> int:
        return sum(ch.num_lines() for ch in self.chunks)

    def to_dict(self) -> dict:
        return {
            "chunks": [{"color_index": ch.color_index, "pins": list(ch.pins)} for ch in self.chunks],
            "palette": [{"name": c.name, "hex": c.hex} for c in self.palette],
            "settings": self.settings.to_dict(),
            "stopped_early": self.stopped_early,
            "final_error": self.final_error,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Result":
        return cls(
            chunks=[Chunk(int(c["color_index"]), [int(p) for p in c["pins"]]) for c in d["chunks"]],
            palette=[ThreadColor(c["name"], c["hex"]) for c in d["palette"]],
            settings=Settings.from_dict(d["settings"]),
            stopped_early=bool(d["stopped_early"]),
            final_error=float(d["final_error"]),
        )


# Density credit, in CIELAB-error units per fully covered cell. 0..1 is mapped
# quadratically so the low end gives fine control; tuned on real portraits.
DENSITY_SCALE = 10000.0


def density_lambda(density: float) -> float:
    return DENSITY_SCALE * float(density) ** 2


# Fill density only rewards covering board where the photo actually differs from the board:
# cells within this CIELAB distance of the board color earn proportionally less credit, so on
# a black board dark areas are left dark instead of being filled with thread.
DENSITY_FULL_DE = 25.0


def _uncovered_need(target: Target, board_hex: str) -> np.ndarray:
    """Initial coverage per cell: 1 where the photo matches the board (nothing to fill)."""
    board = linear_to_lab(hex_to_linear(board_hex))
    de = np.sqrt(((target.lab - board) ** 2).sum(axis=1))
    return (1.0 - np.clip(de / DENSITY_FULL_DE, 0.0, 1.0)).astype(np.float32)


def _frame(canvas: np.ndarray, g: int) -> np.ndarray:
    srgb = linear_to_srgb(canvas)
    return np.round(srgb * 255).clip(0, 255).astype(np.uint8).reshape(g, g, 3)


class _State:
    """Line cache + target arrays shared by the lookahead and the chunk runner."""

    def __init__(self, lc: LineCache, target: Target, lam: float = 0.0, board_hex: str | None = None):
        self.lc = lc
        self.lam = float(lam)
        self.cov = (np.zeros(target.weight.shape[0], np.float32) if board_hex is None
                    else _uncovered_need(target, board_hex))
        self.lab = target.lab
        self.weight = target.weight

    def any_pair(self, used, canvas, col, bias):
        lc = self.lc
        a, b, d = best_any_pair(lc.offsets, lc.idx, lc.alpha, lc.pair_a, lc.pair_b,
                                used, canvas, self.lab, self.weight, col, self.cov, self.lam, bias)
        return int(a), int(b), float(d)

    def from_pin(self, pin, used, canvas, col, bias):
        lc = self.lc
        dest, d = best_from_pin(pin, lc.offsets, lc.idx, lc.alpha, lc.pair_index,
                                used, canvas, self.lab, self.weight, col, self.cov, self.lam, bias)
        return int(dest), float(d)

    def draw(self, a, b, used, canvas, col):
        lc = self.lc
        p = int(lc.pair_index[a, b])
        s, e = int(lc.offsets[p]), int(lc.offsets[p + 1])
        composite(canvas, lc.idx[s:e], lc.alpha[s:e], col)
        add_coverage(self.cov, lc.idx[s:e], lc.alpha[s:e])
        used[p] = True

    def lookahead_gain(self, pos, used, canvas, col, n, bias) -> float:
        """Mean error reduction per line of a greedy `n`-line run on scratch copies.

        Stops at the first line that would not reduce error; -inf if none does.
        """
        canvas = canvas.copy()
        used = used.copy()
        real_cov, self.cov = self.cov, self.cov.copy()
        try:
            return self._lookahead(pos, used, canvas, col, n, bias)
        finally:
            self.cov = real_cov

    def _lookahead(self, pos, used, canvas, col, n, bias) -> float:
        total = 0.0
        found = 0
        for _ in range(n):
            if pos is None:
                a, b, d = self.any_pair(used, canvas, col, bias)
                if a < 0 or not d < 0:
                    break
            else:
                b, d = self.from_pin(pos, used, canvas, col, bias)
                if b < 0 or not d < 0:
                    break
                a = pos
            self.draw(a, b, used, canvas, col)
            total += d
            found += 1
            pos = b
        if found == 0:
            return -math.inf
        return -total / found


def generate(
    target: Target,
    settings: Settings,
    palette: list[ThreadColor],
    progress: Callable[[int, np.ndarray], None] | None = None,
    cancel: Callable[[], bool] | None = None,
    preview_every: int = 50,
) -> Result:
    settings.validate()
    if not palette:
        raise ValueError("palette must contain at least one color")
    g = settings.grid_size()
    if target.grid_size != g:
        raise ValueError(f"target grid {target.grid_size} != settings grid {g}")
    if settings.method == "separate":
        # aim at the photo re-drawn in the assigned threads; keep each thread in its areas
        from .separate import prepare_separation
        target, biases = prepare_separation(target, settings, palette)
    else:
        biases = [np.zeros(target.weight.shape[0], np.float32) for _ in palette]

    lc = LineCache(settings.num_pins, g, settings.width_cells(), settings.effective_min_skip())
    st = _State(lc, target, density_lambda(settings.density), settings.board_hex())
    n_pairs = lc.pair_a.shape[0]
    cols = [hex_to_linear(c.hex).astype(np.float32) for c in palette]
    canvas = np.empty((g * g, 3), np.float32)
    canvas[:] = hex_to_linear(settings.board_hex()).astype(np.float32)
    pos: list[int | None] = [None] * len(palette)
    used = [np.zeros(n_pairs, np.bool_) for _ in palette]
    exhausted: set[int] = set()
    chunks: list[Chunk] = []
    total = 0
    stopped_early = False
    cancelled = False

    def cancelled_now() -> bool:
        return cancel is not None and bool(cancel())

    def line_done() -> None:
        if progress is not None and preview_every > 0 and total % preview_every == 0:
            progress(total, _frame(canvas, g))

    while total < settings.target_lines:
        if cancelled_now():
            cancelled = True
            break
        best_c, best_gain = -1, 0.0
        for c in range(len(palette)):
            if c in exhausted:
                continue
            gain = st.lookahead_gain(pos[c], used[c], canvas, cols[c], settings.lookahead, biases[c])
            if gain > best_gain:
                best_c, best_gain = c, gain
        if best_c < 0:
            stopped_early = True
            break

        c, col = best_c, cols[best_c]
        budget = min(settings.chunk_size, settings.target_lines - total)
        chunk = None
        if pos[c] is None:
            a, b, d = st.any_pair(used[c], canvas, col, biases[c])
            if a >= 0 and d < 0:
                st.draw(a, b, used[c], canvas, col)
                chunk = Chunk(c, [a + 1, b + 1])
                pos[c] = b
                total += 1
                line_done()
        else:
            chunk = Chunk(c, [pos[c] + 1])
        if chunk is not None:
            while chunk.num_lines() < budget:
                if cancelled_now():
                    cancelled = True
                    break
                dest, d = st.from_pin(pos[c], used[c], canvas, col, biases[c])
                if dest < 0 or not d < 0:
                    break
                st.draw(pos[c], dest, used[c], canvas, col)
                chunk.pins.append(dest + 1)
                pos[c] = dest
                total += 1
                line_done()

        if chunk is not None and chunk.num_lines() > 0:
            if chunks and chunks[-1].color_index == c:
                # same color won again: extend the previous chunk (it ended at pos[c])
                chunks[-1].pins.extend(chunk.pins[1:])
            else:
                chunks.append(chunk)
            exhausted.clear()
        else:
            exhausted.add(c)
        if cancelled:
            break

    if cancelled:
        stopped_early = True
    if progress is not None:
        progress(total, _frame(canvas, g))
    return Result(
        chunks=chunks,
        palette=list(palette),
        settings=Settings.from_dict(settings.to_dict()),
        stopped_early=stopped_early,
        final_error=float(total_error(canvas, target.lab, target.weight)),
    )
