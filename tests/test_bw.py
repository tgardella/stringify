import numpy as np
from PIL import Image

from stringify.color import is_neutral
from stringify.config import Crop, Settings, ThreadColor
from stringify.engine import generate
from stringify.imageprep import build_target
from stringify.suggest import suggest_palette


def _img():
    a = np.zeros((120, 120, 3), np.uint8)
    a[:, :60] = (220, 120, 90)      # warm skin-ish
    a[:, 60:] = (30, 40, 120)       # dark blue
    return Image.fromarray(a)


def test_is_neutral():
    assert is_neutral("#000000") and is_neutral("#FFFFFF") and is_neutral("#8F8F8F")
    assert not is_neutral("#F37059") and not is_neutral("#3B0274")


def test_bw_target_is_grey_and_levels_stretched():
    crop = Crop(60, 60, 60)
    s_col = Settings(diameter_mm=60, cell_mm=1)
    s_bw = Settings(diameter_mm=60, cell_mm=1, method="bw")
    col, bw = build_target(_img(), crop, s_col), build_target(_img(), crop, s_bw)
    inside = bw.weight > 0
    assert np.allclose(bw.lab[inside, 1:], 0, atol=0.5)                 # no color left
    # the two halves keep their order but now span black..white
    assert bw.lab[inside, 0].min() < 1 and bw.lab[inside, 0].max() > 99
    left = bw.lab[:, 0].reshape(60, 60)[30, 10]
    right = bw.lab[:, 0].reshape(60, 60)[30, 50]
    assert left > right and col.lab[:, 0].reshape(60, 60)[30, 10] > col.lab[:, 0].reshape(60, 60)[30, 50]


def test_bw_levels_leave_flat_image_alone():
    s = Settings(diameter_mm=60, cell_mm=1, method="bw")
    t = build_target(Image.new("RGB", (60, 60), (128, 128, 128)), Crop(30, 30, 30), s)
    assert np.allclose(t.lab[t.weight > 0, 0], 53.6, atol=1.0)


def test_bw_plan_runs_with_neutral_threads():
    s = Settings(diameter_mm=60, cell_mm=1.5, num_pins=48, method="bw", board="white",
                 target_lines=80, thread_width_mm=0.6)
    t = build_target(_img(), Crop(60, 60, 60), s)
    r = generate(t, s, [ThreadColor("Black", "#000000"), ThreadColor("Grey", "#8F8F8F")])
    assert r.total_lines() > 0 and r.settings.method == "bw"


def test_suggest_in_bw_only_picks_neutral_threads():
    s = Settings(diameter_mm=60, cell_mm=1.5, num_pins=48, method="bw", board="white",
                 target_lines=60, thread_width_mm=0.6)
    inv = [ThreadColor("Red", "#C01010"), ThreadColor("Black", "#000000"),
           ThreadColor("Salmon", "#F37059"), ThreadColor("Grey", "#8F8F8F")]
    out = suggest_palette(_img(), Crop(60, 60, 60), s, inv, 3)
    assert out and all(is_neutral(c.hex) for c in out)
