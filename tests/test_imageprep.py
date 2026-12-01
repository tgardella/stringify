import io
import time

import numpy as np
from PIL import Image

from stringify.config import Crop, Settings
from stringify.imageprep import (
    adjust, build_target, clamp_crop, cropped_preview, load_image,
)


def test_exif_rotation_applied(tmp_path):
    img = Image.new("RGB", (20, 10), "blue")
    exif = Image.Exif()
    exif[0x0112] = 6
    p = tmp_path / "a.jpg"
    img.save(p, exif=exif)
    assert load_image(p).size == (10, 20)
    assert load_image(str(p)).size == (10, 20)
    assert load_image(p.read_bytes()).size == (10, 20)


def test_rgba_and_grayscale_become_rgb():
    for mode in ("RGBA", "L", "LA", "P", "CMYK"):
        buf = io.BytesIO()
        Image.new(mode, (8, 8)).save(buf, "PNG" if mode != "CMYK" else "TIFF")
        assert load_image(buf.getvalue()).mode == "RGB"


def test_transparent_composited_on_white():
    buf = io.BytesIO()
    Image.new("RGBA", (4, 4), (0, 0, 0, 0)).save(buf, "PNG")
    assert load_image(buf.getvalue()).getpixel((1, 1)) == (255, 255, 255)


def test_clamp_crop_inside():
    c = clamp_crop(Crop(5, 5, 100), 300, 200)
    assert c.r == 100 and c.cx >= 100 and c.cy >= 100
    c = clamp_crop(Crop(150, 100, 500), 300, 200)
    assert c.r == 100 and c.cx == 150 and c.cy == 100
    assert clamp_crop(Crop(1, 1, 0), 10, 10).r == 1


def test_target_shape_and_mask():
    t = build_target(Image.new("RGB", (400, 300), "red"), Crop(200, 150, 150),
                     Settings(diameter_mm=100, cell_mm=2))
    g = 50
    assert t.grid_size == g
    assert t.lin.shape == (g * g, 3) and t.lab.shape == (g * g, 3)
    assert t.lin.dtype == np.float32 and t.weight.dtype == np.float32
    assert t.weight[0] == 0 and t.weight[g * g // 2 + g // 2] == 1
    assert np.allclose(t.lin[g * g // 2 + g // 2], [1, 0, 0], atol=1e-3)


def test_adjust_identity():
    x = np.random.rand(4, 4, 3)
    assert np.allclose(adjust(x, 0, 1, 1), x)


def test_cropped_preview():
    p = cropped_preview(Image.new("RGB", (400, 300), "red"), Crop(200, 150, 100), 64)
    assert p.mode == "RGB" and p.size == (64, 64)
    assert p.getpixel((0, 0)) == (128, 128, 128)
    assert p.getpixel((32, 32)) == (255, 0, 0)


def test_large_image_fast():
    img = Image.new("RGB", (4000, 3000), "green")
    t0 = time.time()
    build_target(img, Crop(2000, 1500, 1400), Settings())
    assert time.time() - t0 < 3
