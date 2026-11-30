"""Replay a Result with the optimizer's exact coverage/composite model."""
from __future__ import annotations

import numpy as np
from PIL import Image

from .color import hex_to_linear, linear_to_srgb
from .engine import Result
from .geometry import pin_positions
from .imageprep import circle_mask
from .kernels import composite
from .raster import line_coverage


HIRES_MAX_PX = 4000


def hires_cell_mm(settings) -> float:
    """Cell size for the true-thread-width close-up: 0.25 mm, capped at HIRES_MAX_PX across."""
    return max(0.25, settings.diameter_mm / HIRES_MAX_PX)


def render_result(result: Result, cell_mm: float | None = None, upto_line: int | None = None) -> Image.Image:
    s = result.settings
    cell = s.cell_mm if cell_mm is None else cell_mm
    g = round(s.diameter_mm / cell)
    width = s.thread_width_mm / cell
    pins = pin_positions(s.num_pins, g)
    cols = [hex_to_linear(c.hex).astype(np.float32) for c in result.palette]
    canvas = np.empty((g * g, 3), np.float32)
    canvas[:] = hex_to_linear(s.board_hex()).astype(np.float32)
    drawn = 0
    for ch in result.chunks:
        for a, b in zip(ch.pins, ch.pins[1:]):
            if upto_line is not None and drawn >= upto_line:
                break
            a0, b0 = a - 1, b - 1
            lo, hi = min(a0, b0), max(a0, b0)
            idx, alpha = line_coverage(pins[lo], pins[hi], g, width)
            composite(canvas, idx, alpha, cols[ch.color_index])
            drawn += 1
    rgb = np.round(linear_to_srgb(canvas) * 255).clip(0, 255).astype(np.uint8)
    rgb[circle_mask(g) == 0] = 128
    return Image.fromarray(rgb.reshape(g, g, 3), "RGB")
