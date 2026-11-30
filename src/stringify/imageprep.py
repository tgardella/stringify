"""Image loading, circular crop and target building."""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps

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


def _circle_weight(g: int) -> np.ndarray:
    ys, xs = np.mgrid[0:g, 0:g]
    d2 = (xs + 0.5 - g / 2) ** 2 + (ys + 0.5 - g / 2) ** 2
    return (d2 <= (g / 2 - 0.5) ** 2).astype(np.float32).ravel()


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
    lin = srgb_to_linear(rgb).astype(np.float32).reshape(g * g, 3)
    lab = np.asarray(linear_to_lab(lin), dtype=np.float32).reshape(g * g, 3)
    return Target(lin=lin, lab=lab, weight=_circle_weight(g), grid_size=g)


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
