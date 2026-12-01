"""Color conversions (sRGB, linear RGB, CIE Lab D65)."""
from __future__ import annotations

import numpy as np

_M = np.array([
    [0.4124564, 0.3575761, 0.1804375],
    [0.2126729, 0.7151522, 0.0721750],
    [0.0193339, 0.1191920, 0.9503041],
])
_WHITE = np.array([0.95047, 1.0, 1.08883])
_EPS = 216 / 24389
_KAPPA = 24389 / 27


def hex_to_srgb(hex: str) -> np.ndarray:
    h = hex.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float64) / 255.0


def srgb_to_linear(a) -> np.ndarray:
    a = np.asarray(a, dtype=np.float64)
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(a) -> np.ndarray:
    a = np.asarray(a, dtype=np.float64)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * np.maximum(a, 0) ** (1 / 2.4) - 0.055)


def hex_to_linear(hex: str) -> np.ndarray:
    return srgb_to_linear(hex_to_srgb(hex))


# Threads with less color than this (CIELAB chroma) count as neutral: black, white, greys.
NEUTRAL_CHROMA = 12.0


def is_neutral(hex: str) -> bool:
    _, a, b = linear_to_lab(hex_to_linear(hex))
    return float(np.hypot(a, b)) <= NEUTRAL_CHROMA


def linear_to_lab(a) -> np.ndarray:
    a = np.asarray(a, dtype=np.float64)
    t = (a @ _M.T) / _WHITE
    f = np.where(t > _EPS, np.cbrt(t), (_KAPPA * t + 16) / 116)
    L = 116 * f[..., 1] - 16
    return np.stack([L, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)
