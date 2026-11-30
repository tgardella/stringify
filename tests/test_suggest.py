import numpy as np
from PIL import Image

from stringify.config import Crop, Settings, ThreadColor
from stringify.suggest import suggest_palette

BLACK = ThreadColor("Black", "#000000")
WHITE = ThreadColor("White", "#FFFFFF")
RED = ThreadColor("Red", "#FF0000")
GREEN = ThreadColor("Green", "#00FF00")
BLUE = ThreadColor("Blue", "#0000FF")
CROP = Crop(50, 50, 50)


def _s(**kw):
    base = dict(diameter_mm=120, cell_mm=2, num_pins=60, target_lines=150, chunk_size=20)
    return Settings(**{**base, **kw})


def _img(rgb):
    return Image.fromarray(np.full((100, 100, 3), rgb, np.uint8))


def test_picks_red_for_red_image():
    inv = [RED, GREEN, BLUE, BLACK]
    assert suggest_palette(_img((255, 0, 0)), CROP, _s(), inv, 1) == [RED]


def test_k_clamped_and_no_duplicates():
    inv = [RED, GREEN, BLUE, ThreadColor("Red2", "#ff0000")]
    out = suggest_palette(_img((200, 50, 50)), CROP, _s(), inv, 10)
    assert len(out) == 3
    assert len({c.hex for c in out}) == 3


def test_skips_board_color():
    inv = [WHITE, BLACK, RED]
    out = suggest_palette(_img((250, 250, 250)), CROP, _s(), inv, 3)
    assert WHITE not in out and len(out) == 2
    out = suggest_palette(_img((10, 10, 10)), CROP, _s(board="black"), inv, 3)
    assert BLACK not in out


def test_k_nonpositive_and_progress():
    assert suggest_palette(_img((255, 0, 0)), CROP, _s(), [RED], 0) == []
    calls = []
    suggest_palette(_img((255, 0, 0)), CROP, _s(), [RED, GREEN, BLUE], 2,
                    progress=lambda d, t: calls.append((d, t)))
    assert calls[-1] == (5, 5) and [d for d, _ in calls] == [1, 2, 3, 4, 5]
