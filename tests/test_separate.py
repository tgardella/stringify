import numpy as np
import pytest
from PIL import Image

from stringify.config import Crop, Settings, SettingsError, ThreadColor
from stringify.engine import generate
from stringify.imageprep import build_target
from stringify.raster import LineCache
from stringify.separate import (
    auto_assign, photo_colors, prepare_separation, resolve_assign, separation_map,
)

RED, BLUE = ThreadColor("Red", "#D01010"), ThreadColor("Blue", "#1020D0")


def _halves(size=200):
    a = np.zeros((size, size, 3), np.uint8)
    a[:, : size // 2] = (208, 16, 16)
    a[:, size // 2:] = (16, 32, 208)
    return Image.fromarray(a)


def _settings(**kw):
    base = dict(diameter_mm=100, cell_mm=2, num_pins=60, board="white", thread_width_mm=0.8,
                target_lines=300, chunk_size=20, method="separate", sep_colors=2)
    base.update(kw)
    return Settings(**base)


def _target(s, img=None):
    return build_target(img or _halves(), Crop(100, 100, 100), s)


def test_photo_colors_deterministic_sorted_and_masked():
    s = _settings()
    t = _target(s)
    c1, l1 = photo_colors(t, 2)
    c2, l2 = photo_colors(t, 2)
    assert np.allclose(c1, c2) and np.array_equal(l1, l2)
    assert c1[0, 0] <= c1[1, 0]                       # dark -> light
    assert np.all(l1[t.weight == 0] == -1)
    assert set(np.unique(l1[t.weight > 0])) == {0, 1}


def test_photo_colors_handles_flat_image():
    s = _settings(sep_colors=4)
    t = _target(s, Image.new("RGB", (200, 200), (120, 120, 120)))
    c, l = photo_colors(t, 4)
    assert len(c) == 1 and np.all(l[t.weight > 0] == 0)


def test_auto_assign_nearest_and_board_colored_thread_wins_ties():
    s = _settings()
    c, _ = photo_colors(_target(s), 2)
    assert sorted(auto_assign(c, [RED, BLUE], "#FFFFFF")) == [0, 1]
    white = np.array([[100.0, 0.0, 0.0]])
    assert auto_assign(white, [RED], "#FFFFFF") == [-1]
    assert auto_assign(white, [RED, ThreadColor("White", "#FFFFFF")], "#FFFFFF") == [1]


def test_resolve_assign_uses_owner_choice_only_when_it_fits():
    c = np.zeros((2, 3))
    assert resolve_assign(_settings(sep_assign=[1, -1]), [RED, BLUE], c) == [1, -1]
    # wrong length or out-of-range thread -> automatic
    assert resolve_assign(_settings(sep_assign=[1]), [RED, BLUE], c) == auto_assign(c, [RED, BLUE], "#FFFFFF")
    assert resolve_assign(_settings(sep_assign=[5, 0]), [RED, BLUE], c) == auto_assign(c, [RED, BLUE], "#FFFFFF")


def test_board_assignment_paints_board_and_costs_every_thread():
    s = _settings(sep_assign=[-1, 1])            # photo colors sorted dark->light: blue, red
    t = _target(s)
    c, labels = photo_colors(t, 2)
    assign = resolve_assign(s, [RED, BLUE], c)
    sep, biases = prepare_separation(t, s, [RED, BLUE])
    board_cells = np.isin(labels, [j for j, v in enumerate(assign) if v == -1])
    assert np.allclose(sep.lin[board_cells], 1.0, atol=1e-5)      # white board
    assert np.all(biases[0][board_cells] > 0) and np.all(biases[1][board_cells] > 0)
    outside = t.weight == 0
    assert np.all(biases[0][outside] == 0)


def test_strictness_scales_the_off_area_cost():
    t = _target(_settings())
    _, b0 = prepare_separation(t, _settings(sep_strict=0.0), [RED, BLUE])
    _, b1 = prepare_separation(t, _settings(sep_strict=1.0), [RED, BLUE])
    assert b0[0].max() == 0 and b1[0].max() > 0


def _coverage_by_half(result, s):
    lc = LineCache(s.num_pins, s.grid_size(), s.width_cells(), s.effective_min_skip())
    g = s.grid_size()
    out = {}
    for ch in result.chunks:
        for a, b in zip(ch.pins, ch.pins[1:]):
            idx, alpha = lc.line(a - 1, b - 1)
            left = float(alpha[(idx % g) < g // 2].sum())
            l, r = out.get(ch.color_index, (0.0, 0.0))
            out[ch.color_index] = (l + left, r + float(alpha.sum()) - left)
    return out


def test_threads_stay_mostly_in_their_areas():
    s = _settings()
    r = generate(_target(s), s, [RED, BLUE])
    cov = _coverage_by_half(r, s)
    assert cov[0][0] > 1.5 * cov[0][1]           # red mostly on the red (left) half
    assert cov[1][1] > 1.5 * cov[1][0]           # blue mostly on the right


def test_area_assigned_to_board_gets_no_thread_of_its_own():
    s = _settings(sep_assign=[1, -1])            # blue area -> Blue, red area -> board
    r = generate(_target(s), s, [RED, BLUE])
    assert r.lines_per_color()[0] < 0.1 * r.total_lines()


def test_separation_map_reports_colors_assignment_and_image():
    s = _settings()
    m = separation_map(_target(s), s, [RED, BLUE])
    assert len(m["colors"]) == 2 and all(h.startswith("#") and len(h) == 7 for h in m["colors"])
    assert sum(m["share"]) == pytest.approx(1.0, abs=1e-3)
    assert m["assign"] == m["auto"]
    assert m["image"].size == (s.grid_size(), s.grid_size())


def test_blend_unchanged_by_separation_fields():
    s1 = _settings(method="blend", target_lines=60)
    s2 = _settings(method="blend", target_lines=60, sep_assign=[1, 0], sep_strict=1.0)
    t = _target(s1)
    assert generate(t, s1, [RED, BLUE]).to_dict()["chunks"] == generate(t, s2, [RED, BLUE]).to_dict()["chunks"]


@pytest.mark.parametrize("kw", [dict(method="weird"), dict(sep_colors=1), dict(sep_colors=11),
                                dict(sep_assign=[0, -2]), dict(sep_assign=["a"]), dict(sep_strict=1.5),
                                dict(focus=2), dict(focus_x=1.5), dict(focus_r=0)])
def test_new_settings_validated(kw):
    with pytest.raises(SettingsError):
        _settings(**kw).validate()


def test_owner_chosen_light_thread_on_dark_area_is_still_used():
    # dark navy area on a black board, owner maps it to Yellow (auto would be the board/Black)
    a = np.zeros((200, 200, 3), np.uint8)
    a[:, :100] = (10, 10, 40)
    a[:, 100:] = (220, 120, 90)
    img = Image.fromarray(a)
    yellow, salmon = ThreadColor("Yellow", "#E9C701"), ThreadColor("Salmon", "#F37059")
    s = _settings(board="black", sep_colors=2)
    t = _target(s, img)
    c, labels = photo_colors(t, 2)
    auto = auto_assign(c, [yellow, salmon], "#000000")
    assert auto[0] != 0                                   # navy isn't naturally yellow
    s2 = _settings(board="black", sep_colors=2, sep_assign=[0, 1])
    sep, _ = prepare_separation(t, s2, [yellow, salmon])
    navy = labels == 0
    assert sep.lin[navy].mean() > 0.2                     # drawn in yellow, not left black
    r = generate(t, s2, [yellow, salmon])
    assert r.lines_per_color()[0] > 0.1 * r.total_lines()
