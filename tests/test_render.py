import numpy as np
import pytest
from PIL import Image

from stringify.config import Crop, Settings, ThreadColor
from stringify.engine import generate
from stringify.imageprep import build_target, circle_mask
from stringify.render import render_result

BLACK = ThreadColor("Black", "#000000")
RED = ThreadColor("Red", "#FF0000")


@pytest.fixture(scope="module")
def run():
    s = Settings(diameter_mm=120, cell_mm=2, num_pins=60, target_lines=150, chunk_size=20)
    a = np.zeros((100, 100, 3), np.uint8)
    a[:, 50:] = (255, 0, 0)
    t = build_target(Image.fromarray(a), Crop(50, 50, 50), s)
    frames = []
    r = generate(t, s, [BLACK, RED], progress=lambda n, f: frames.append(f))
    return s, r, frames[-1]


def test_render_matches_engine_canvas(run):
    s, r, final = run
    img = render_result(r)
    g = s.grid_size()
    assert img.size == (g, g)
    out = np.asarray(img).astype(int)
    inside = circle_mask(g).reshape(g, g) > 0
    assert np.abs(out - final.astype(int))[inside].max() <= 1
    assert (out[~inside] == 128).all()


def test_upto_line(run):
    _, r, _ = run
    a = np.asarray(render_result(r, upto_line=0))
    assert len(np.unique(a.reshape(-1, 3), axis=0)) <= 2
    assert not np.array_equal(a, np.asarray(render_result(r)))


def test_hires_render_size(run):
    _, r, _ = run
    assert render_result(r, cell_mm=0.5).size == (round(120 / 0.5),) * 2


def test_hires_cell_capped():
    from stringify.render import hires_cell_mm
    assert hires_cell_mm(Settings(diameter_mm=500)) == 0.25
    assert hires_cell_mm(Settings(diameter_mm=2000)) == 0.5
    assert round(2000 / hires_cell_mm(Settings(diameter_mm=2000))) == 4000
