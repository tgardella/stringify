"""Pin layout geometry."""
from __future__ import annotations

import math

import numpy as np


def pin_positions(num_pins: int, grid_size: int) -> np.ndarray:
    """(N,2) float64 (x, y) in cell units; pin 0 at top, clockwise on screen."""
    c = grid_size / 2
    r = grid_size / 2 - 0.5
    ang = 2 * np.pi * np.arange(num_pins) / num_pins
    return np.stack([c + r * np.sin(ang), c - r * np.cos(ang)], axis=1).astype(np.float64)


def chord_mm(a: int, b: int, num_pins: int, diameter_mm: float) -> float:
    d = abs(a - b) % num_pins
    return diameter_mm * abs(math.sin(math.pi * d / num_pins))
