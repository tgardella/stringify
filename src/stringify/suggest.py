"""Palette suggestion: greedy forward selection over a thread inventory."""
from __future__ import annotations

from dataclasses import replace
from typing import Callable

from PIL import Image

from .color import is_neutral
from .config import Crop, Settings, ThreadColor
from .engine import generate
from .imageprep import build_target


def suggest_palette(
    img: Image.Image,
    crop: Crop,
    settings: Settings,
    inventory: list[ThreadColor],
    k: int,
    progress: Callable[[int, int], None] | None = None,
) -> list[ThreadColor]:
    """Pick up to k inventory colors, greedily, by lowest trial-run final_error.

    Each round runs a fast trial generation (coarser cells, fewer lines) for every
    remaining candidate appended to the already-chosen colors. Inventory entries
    matching the board color or an earlier entry's hex are skipped; k is clamped
    to the number of eligible entries. Ties go to the earlier inventory entry.

    progress(done, total) counts trial runs; total is computed up front exactly
    (sum of the candidates evaluated in each round).
    """
    settings.validate()
    board = settings.board_hex()
    seen = {board}
    candidates: list[ThreadColor] = []
    for c in inventory:
        if settings.method == "bw" and not is_neutral(c.hex):
            continue                      # black & white uses only neutral threads
        if c.hex not in seen:
            seen.add(c.hex)
            candidates.append(c)
    k = min(k, len(candidates))
    if k <= 0:
        return []

    trial = replace(
        settings,
        cell_mm=settings.cell_mm * 3,
        target_lines=max(100, settings.target_lines // 6),
        chunk_size=max(10, settings.chunk_size // 3),
    )
    target = build_target(img, crop, trial)
    n = len(candidates)
    total = sum(n - i for i in range(k))
    done = 0
    chosen: list[ThreadColor] = []
    remaining = list(candidates)
    for _ in range(k):
        best_i, best_err = 0, float("inf")
        for i, cand in enumerate(remaining):
            err = generate(target, trial, chosen + [cand]).final_error
            if err < best_err:
                best_i, best_err = i, err
            done += 1
            if progress is not None:
                progress(done, total)
        chosen.append(remaining.pop(best_i))
    return chosen
