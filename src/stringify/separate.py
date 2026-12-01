"""Color separation.

The photo is reduced to a few of its own main colors (k-means in CIELAB) and each photo
color is assigned to a thread or to the bare board (automatically, or by the owner). That
gives a *separated image*: every area re-drawn as board + its assigned thread, keeping the
light/dark shading inside each area. The normal layered planner then aims at that image,
with an extra cost for a thread crossing areas that belong to other threads, so each thread
stays (as far as straight lines allow) where the owner put it.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

from .color import hex_to_linear, linear_to_lab, linear_to_srgb
from .config import Settings, ThreadColor
from .imageprep import Target

# Cost (CIELAB squared-error units per unit of coverage) for a thread crossing an area that
# belongs to another thread or the board, at 100% strictness. The default strictness (30%)
# gives ~450, comparable to the error a clearly wrong color adds.
OFF_AREA_COST_MAX = 1500.0
# When the owner picks a thread for an area that isn't its natural match (e.g. near-black hair
# -> Yellow), the area's typical pixel is drawn with at least this much of that thread, keeping
# the light/dark variation around it. Otherwise a dark area mapped to a light thread on a black
# board would ask for almost none of it.
CHOSEN_MIN_COVERAGE = 0.6
KMEANS_SAMPLE = 20000
KMEANS_ITERS = 30


# ---------------------------------------------------------------- photo colors

def default_color_count(settings: Settings, palette: list[ThreadColor]) -> int:
    if settings.sep_colors:
        return int(settings.sep_colors)
    return max(2, min(10, len(palette) + 1))


def photo_colors(target: Target, k: int) -> tuple[np.ndarray, np.ndarray]:
    """K-means in Lab over the board circle. Deterministic; centres sorted dark -> light.

    Returns (centres_lab (k,3) float64, labels (g*g,) int32 with -1 outside the circle).
    """
    inside = np.nonzero(target.weight > 0)[0]
    lab = target.lab[inside].astype(np.float64)
    rng = np.random.default_rng(0)
    sample = lab if len(lab) <= KMEANS_SAMPLE else lab[rng.choice(len(lab), KMEANS_SAMPLE, replace=False)]
    k = max(1, min(int(k), len(np.unique(np.round(sample, 1), axis=0))))
    # k-means++ seeding
    centres = [sample[rng.integers(len(sample))]]
    for _ in range(1, k):
        d2 = np.min(((sample[:, None, :] - np.array(centres)[None]) ** 2).sum(-1), axis=1)
        tot = d2.sum()
        centres.append(sample[rng.choice(len(sample), p=d2 / tot)] if tot > 0 else sample[0])
    c = np.array(centres)
    for _ in range(KMEANS_ITERS):
        lbl = np.argmin(((sample[:, None, :] - c[None]) ** 2).sum(-1), axis=1)
        new = np.array([sample[lbl == j].mean(0) if np.any(lbl == j) else c[j] for j in range(k)])
        if np.allclose(new, c, atol=1e-3):
            c = new
            break
        c = new
    c = c[np.argsort(c[:, 0], kind="stable")]
    labels = np.full(target.weight.shape[0], -1, np.int32)
    labels[inside] = np.argmin(((lab[:, None, :] - c[None]) ** 2).sum(-1), axis=1)
    return c, labels


def lab_to_hex(lab: np.ndarray) -> str:
    """Approximate inverse of linear_to_lab for display swatches."""
    L, a, b = (float(v) for v in lab)
    fy = (L + 16) / 116
    fx, fz = fy + a / 500, fy - b / 200

    def finv(t):
        return t ** 3 if t ** 3 > 216 / 24389 else (116 * t - 16) / (24389 / 27)

    from .color import _M, _WHITE
    xyz = np.array([finv(fx), finv(fy), finv(fz)]) * _WHITE
    lin = np.linalg.solve(_M, xyz)
    srgb = np.clip(linear_to_srgb(np.clip(lin, 0, 1)), 0, 1)
    return "#" + "".join(f"{int(round(v * 255)):02X}" for v in srgb)


def auto_assign(centres_lab: np.ndarray, palette: list[ThreadColor], board_hex: str) -> list[int]:
    """Nearest thread (or -1 = board) for each photo color, by Lab distance."""
    # Threads come first so a thread the board's own color (e.g. Black on black) wins ties:
    # it can re-cover stray crossings from other threads in those areas.
    options = [(i, linear_to_lab(hex_to_linear(t.hex))) for i, t in enumerate(palette)]
    options.append((-1, linear_to_lab(hex_to_linear(board_hex))))
    out = []
    for c in centres_lab:
        out.append(min(options, key=lambda o: float(((c - o[1]) ** 2).sum()))[0])
    return out


def resolve_assign(settings: Settings, palette: list[ThreadColor], centres_lab: np.ndarray) -> list[int]:
    """The owner's assignment if it still fits this palette and color count, else automatic."""
    a = list(settings.sep_assign or [])
    if len(a) == len(centres_lab) and all(-1 <= v < len(palette) for v in a):
        return a
    return auto_assign(centres_lab, palette, settings.board_hex())


# ---------------------------------------------------------------- separated image

def _separate(target: Target, settings: Settings, palette: list[ThreadColor]):
    k = default_color_count(settings, palette)
    centres, labels = photo_colors(target, k)
    assign = resolve_assign(settings, palette, centres)
    owner = np.full(labels.shape[0], -2, np.int32)          # -2 outside, -1 board, else thread
    inside = labels >= 0
    owner[inside] = np.array(assign, np.int32)[labels[inside]]
    auto = auto_assign(centres, palette, settings.board_hex())
    board = hex_to_linear(settings.board_hex())
    lin = np.empty_like(target.lin)
    lin[:] = board
    for j, t in enumerate(assign):
        mine = labels == j
        if t < 0 or not mine.any():
            continue
        d = hex_to_linear(palette[t].hex) - board
        dd = float(d @ d)
        if dd < 1e-9:
            continue                                         # thread = board color
        # coverage that makes board*(1-c) + thread*c closest to the photo (linear light)
        c = ((target.lin[mine] - board) @ d) / dd
        if t != auto[j]:
            # owner's choice: show the area in this thread, keeping its shading
            centre = float(np.median(c))
            if centre < CHOSEN_MIN_COVERAGE:
                c = c + (CHOSEN_MIN_COVERAGE - centre)
        c = np.clip(c, 0.0, 1.0)
        lin[mine] = board + c[:, None] * d
    outside = owner == -2
    lin[outside] = target.lin[outside]
    sep = Target(lin=lin.astype(np.float32),
                 lab=np.asarray(linear_to_lab(lin), dtype=np.float32),
                 weight=target.weight, grid_size=target.grid_size)
    return centres, labels, assign, owner, sep


def prepare_separation(target: Target, settings: Settings,
                       palette: list[ThreadColor]) -> tuple[Target, list[np.ndarray]]:
    """The separated image to aim at, and each thread's per-cell cost for leaving its areas."""
    _, _, _, owner, sep = _separate(target, settings, palette)
    cost = OFF_AREA_COST_MAX * float(settings.sep_strict)
    biases = []
    for t in range(len(palette)):
        b = np.where((owner != t) & (owner != -2), cost, 0.0).astype(np.float32)
        biases.append(b)
    return sep, biases


def separation_map(target: Target, settings: Settings, palette: list[ThreadColor]) -> dict:
    """Everything the setup screen needs: photo colors, assignment and the separated image."""
    centres, labels, assign, owner, sep = _separate(target, settings, palette)
    g = target.grid_size
    rgb = np.round(linear_to_srgb(sep.lin) * 255).clip(0, 255).astype(np.uint8)
    rgb[owner == -2] = 128
    inside = labels >= 0
    share = np.bincount(labels[inside], minlength=len(centres)) / max(1, int(inside.sum()))
    return {
        "colors": [lab_to_hex(c) for c in centres],
        "share": [round(float(v), 4) for v in share],
        "assign": assign,
        "auto": auto_assign(centres, palette, settings.board_hex()),
        "image": Image.fromarray(rgb.reshape(g, g, 3), "RGB"),
    }
