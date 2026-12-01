"""Image loading, circular crop and target building."""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageDraw, ImageOps

from .color import linear_to_lab, srgb_to_linear
from .config import Crop, Settings


def load_image(path_or_bytes) -> Image.Image:
    """Load an image as RGB, applying EXIF orientation; alpha goes onto white."""
    if isinstance(path_or_bytes, (bytes, bytearray, memoryview)):
        img = Image.open(io.BytesIO(bytes(path_or_bytes)))
    else:
        img = Image.open(Path(path_or_bytes))
    img.load()
    img = ImageOps.exif_transpose(img)
    if img.mode == "P":
        img = img.convert("RGBA")
    elif img.mode in ("LA", "PA"):
        img = img.convert("RGBA")
    elif img.mode == "I;16":
        img = Image.fromarray((np.asarray(img, dtype=np.float32) / 257.0)
                              .clip(0, 255).astype(np.uint8))
    if img.mode == "RGBA":
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.getchannel("A"))
        return bg
    return img.convert("RGB")


def clamp_crop(crop: Crop, width: int, height: int) -> Crop:
    """Keep the crop circle fully inside the image."""
    r = max(1.0, min(float(crop.r), min(width, height) / 2))
    cx = min(max(float(crop.cx), r), width - r)
    cy = min(max(float(crop.cy), r), height - r)
    return Crop(cx, cy, r)


def adjust(rgb: np.ndarray, brightness: float, contrast: float, gamma: float) -> np.ndarray:
    x = (rgb - 0.5) * contrast + 0.5 + brightness
    x = np.clip(x, 0.0, 1.0)
    return x ** gamma


@dataclass
class Target:
    lin: np.ndarray     # (g*g, 3) float32 linear RGB
    lab: np.ndarray     # (g*g, 3) float32
    weight: np.ndarray  # (g*g,) float32
    grid_size: int


def circle_mask(g: int) -> np.ndarray:
    ys, xs = np.mgrid[0:g, 0:g]
    d2 = (xs + 0.5 - g / 2) ** 2 + (ys + 0.5 - g / 2) ** 2
    return (d2 <= (g / 2 - 0.5) ** 2).astype(np.float32).ravel()


# At 100% focus strength the centre of the focus circle counts this many times more.
FOCUS_MAX_BOOST = 3.0


def focus_mask(g: int, fx: float, fy: float, fr: float) -> np.ndarray:
    """Smooth 0..1 bump: 1 at the focus centre, falling to 0 at the focus circle's edge.

    fx, fy are the centre in board-radius units (-1..1), fr the radius as a fraction of
    the board radius. Returns a (g, g) float array.
    """
    R = g / 2 - 0.5
    cx, cy, rad = g / 2 + fx * R, g / 2 + fy * R, max(fr * R, 1e-6)
    ys, xs = np.mgrid[0:g, 0:g]
    d2 = ((xs + 0.5 - cx) ** 2 + (ys + 0.5 - cy) ** 2) / rad ** 2
    return np.clip(1.0 - d2, 0.0, 1.0) ** 2


def focus_weight(settings: Settings) -> np.ndarray:
    """Per-cell importance: 1 across the board, up to 1 + 3x at the focus centre."""
    g = settings.grid_size()
    w = circle_mask(g)
    if settings.focus > 0:
        m = focus_mask(g, settings.focus_x, settings.focus_y, settings.focus_r).ravel()
        w = w * (1.0 + FOCUS_MAX_BOOST * settings.focus * m).astype(np.float32)
    return w


def detail_boost(rgb: np.ndarray, mask: np.ndarray, amount: float) -> np.ndarray:
    """Unsharp mask (local contrast) applied in proportion to `mask` (g, g). rgb is sRGB 0..1."""
    g = rgb.shape[0]
    img = Image.fromarray(np.round(np.clip(rgb, 0, 1) * 255).astype(np.uint8))
    radius = max(1.0, g / 160)      # ~2-3 cells at typical board sizes
    blur = np.asarray(img.filter(ImageFilter.GaussianBlur(radius)), dtype=np.float64) / 255.0
    sharp = rgb + 1.5 * amount * mask[..., None] * (rgb - blur)
    return np.clip(sharp, 0.0, 1.0)


BW_CLIP_PCT = 1.0   # black & white auto-levels: this % of the circle is allowed to clip at each end


def bw_levels(lin: np.ndarray, inside: np.ndarray) -> np.ndarray:
    """Black & white: keep only lightness, then stretch it so the darkest ~1% of the circle
    is black and the lightest ~1% white (classic auto-levels, done on CIELAB L*)."""
    y = lin @ np.array([0.2126729, 0.7151522, 0.0721750])
    L = np.where(y > 216 / 24389, 116 * np.cbrt(y) - 16, y * 24389 / 27)
    lo, hi = np.percentile(L[inside], [BW_CLIP_PCT, 100 - BW_CLIP_PCT]) if inside.any() else (0, 100)
    if hi - lo > 1.0:
        L = np.clip((L - lo) / (hi - lo) * 100.0, 0.0, 100.0)
    f = (L + 16) / 116
    y = np.where(f ** 3 > 216 / 24389, f ** 3, L * 27 / 24389)
    return np.repeat(y[:, None], 3, axis=1).astype(np.float32)


def build_target(img: Image.Image, crop: Crop, settings: Settings) -> Target:
    g = settings.grid_size()
    c = clamp_crop(crop, img.width, img.height)
    small = img.convert("RGB").resize(
        (g, g), Image.LANCZOS,
        box=(c.cx - c.r, c.cy - c.r, c.cx + c.r, c.cy + c.r),
        reducing_gap=3.0,
    )
    rgb = np.asarray(small, dtype=np.float64) / 255.0
    rgb = adjust(rgb, settings.brightness, settings.contrast, settings.gamma)
    if settings.detail > 0:
        rgb = detail_boost(rgb, focus_mask(g, settings.focus_x, settings.focus_y, settings.focus_r),
                           settings.detail)
    lin = srgb_to_linear(rgb).astype(np.float32).reshape(g * g, 3)
    if settings.method == "bw":
        lin = bw_levels(lin, circle_mask(g) > 0)
    lab = np.asarray(linear_to_lab(lin), dtype=np.float32).reshape(g * g, 3)
    return Target(lin=lin, lab=lab, weight=focus_weight(settings), grid_size=g)


def cropped_preview(img: Image.Image, crop: Crop, size_px: int) -> Image.Image:
    c = clamp_crop(crop, img.width, img.height)
    sq = img.convert("RGB").resize(
        (size_px, size_px), Image.LANCZOS,
        box=(c.cx - c.r, c.cy - c.r, c.cx + c.r, c.cy + c.r),
        reducing_gap=3.0,
    )
    mask = Image.new("L", (size_px * 4, size_px * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size_px * 4 - 1, size_px * 4 - 1), fill=255)
    mask = mask.resize((size_px, size_px), Image.LANCZOS)
    out = Image.new("RGB", (size_px, size_px), (128, 128, 128))
    out.paste(sq, mask=mask)
    return out
