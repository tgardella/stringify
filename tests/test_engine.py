import json

import numpy as np
import pytest
from PIL import Image

from stringify.color import hex_to_linear, linear_to_srgb
from stringify.config import Crop, Settings, SettingsError, ThreadColor
from stringify.engine import Chunk, Result, generate
from stringify.imageprep import build_target
from stringify.kernels import total_error

BLACK = ThreadColor("Black", "#000000")
RED = ThreadColor("Red", "#FF0000")
WHITE = ThreadColor("White", "#FFFFFF")


def _small(**kw):
    base = dict(diameter_mm=120, cell_mm=2, num_pins=60, target_lines=150, chunk_size=20)
    return Settings(**{**base, **kw})


def _target(settings, kind="mixed"):
    img = Image.new("RGB", (100, 100), "white")
    if kind == "mixed":
        a = np.zeros((100, 100, 3), np.uint8)
        a[:, 50:] = (255, 0, 0)
        img = Image.fromarray(a)
    return build_target(img, Crop(50, 50, 50), settings)


def _board_error(target, settings):
    g = settings.grid_size()
    canvas = np.empty((g * g, 3), np.float32)
    canvas[:] = hex_to_linear(settings.board_hex()).astype(np.float32)
    return total_error(canvas, target.lab, target.weight)


@pytest.fixture(scope="module")
def mixed():
    s = _small()
    t = _target(s)
    return s, t, generate(t, s, [BLACK, RED])


def test_chunks_continue_from_last_pin(mixed):
    _, _, r = mixed
    assert len({ch.color_index for ch in r.chunks}) == 2
    last = {}
    for ch in r.chunks:
        assert len(ch.pins) >= 2
        if ch.color_index in last:
            assert ch.pins[0] == last[ch.color_index]
        last[ch.color_index] = ch.pins[-1]


def test_respects_min_skip_no_repeats_and_numbering(mixed):
    s, _, r = mixed
    n, skip = s.num_pins, s.effective_min_skip()
    seen = {0: set(), 1: set()}
    for ch in r.chunks:
        for p in ch.pins:
            assert isinstance(p, int) and 1 <= p <= n
        for a, b in zip(ch.pins, ch.pins[1:]):
            d = abs(a - b)
            assert min(d, n - d) >= skip
            key = (min(a, b), max(a, b))
            assert key not in seen[ch.color_index]
            seen[ch.color_index].add(key)


def test_total_lines_capped_and_error_decreases(mixed):
    s, t, r = mixed
    assert r.total_lines() == sum(len(ch.pins) - 1 for ch in r.chunks)
    assert r.total_lines() <= 150
    assert r.total_lines() == 150 and not r.stopped_early
    assert sum(r.lines_per_color()) == r.total_lines()
    assert r.final_error < _board_error(t, s)


def test_validates_settings():
    s = _small(board="grey")
    with pytest.raises(SettingsError):
        generate(_target(_small()), s, [BLACK])


def test_stops_early_on_blank_target():
    s = _small()
    r = generate(_target(s, "white"), s, [BLACK, RED])
    assert r.total_lines() == 0 and r.stopped_early and r.chunks == []


def test_board_colored_thread_gets_zero_lines():
    s = _small()
    r = generate(_target(s), s, [WHITE, BLACK])
    lpc = r.lines_per_color()
    assert lpc[0] == 0 and lpc[1] > 0


def test_duplicate_palette_colors_ok():
    s = _small(target_lines=60)
    r = generate(_target(s), s, [BLACK, BLACK])
    assert r.total_lines() > 0
    assert len(r.lines_per_color()) == 2


def test_cancel_returns_partial():
    s = _small()
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        return calls["n"] > 30

    r = generate(_target(s), s, [BLACK, RED], cancel=cancel)
    assert r.stopped_early
    assert 0 < r.total_lines() < 150


def test_progress_frames(mixed):
    s, t, _ = mixed
    frames = []
    r = generate(t, s, [BLACK, RED], progress=lambda n, f: frames.append((n, f.copy())), preview_every=50)
    g = s.grid_size()
    counts = [n for n, _ in frames]
    assert counts[:3] == [50, 100, 150]
    assert counts[-1] == r.total_lines()
    last = frames[-1][1]
    assert last.shape == (g, g, 3) and last.dtype == np.uint8
    # Final frame is the final canvas: rebuild it by replaying the plan.
    from stringify.kernels import composite
    from stringify.raster import LineCache
    lc = LineCache(s.num_pins, g, s.width_cells(), s.effective_min_skip())
    canvas = np.empty((g * g, 3), np.float32)
    canvas[:] = hex_to_linear(s.board_hex()).astype(np.float32)
    for ch in r.chunks:
        col = hex_to_linear(r.palette[ch.color_index].hex).astype(np.float32)
        for a, b in zip(ch.pins, ch.pins[1:]):
            idx, alpha = lc.line(a - 1, b - 1)
            composite(canvas, idx, alpha, col)
    expect = np.round(linear_to_srgb(canvas) * 255).clip(0, 255).astype(np.uint8).reshape(g, g, 3)
    assert np.array_equal(last, expect)
    assert r.final_error == pytest.approx(total_error(canvas, t.lab, t.weight))


def test_deterministic(mixed):
    s, t, r = mixed
    assert generate(t, s, [BLACK, RED]) == r


def test_result_roundtrip(mixed):
    _, _, r = mixed
    d = json.loads(json.dumps(r.to_dict()))
    assert d["palette"][0] == {"name": "Black", "hex": "#000000"}
    assert Result.from_dict(d) == r


def test_chunk_and_result_helpers():
    r = Result(chunks=[Chunk(0, [1, 10, 20]), Chunk(1, [5, 30]), Chunk(0, [20, 40])],
               palette=[BLACK, RED, WHITE], settings=_small(), stopped_early=False, final_error=1.0)
    assert r.lines_per_color() == [3, 1, 0]
    assert r.total_lines() == 4


def _assert_no_adjacent_same_color_and_continuous(r):
    for prev, cur in zip(r.chunks, r.chunks[1:]):
        assert prev.color_index != cur.color_index
    last = {}
    for ch in r.chunks:
        assert len(ch.pins) >= 2
        if ch.color_index in last:
            assert ch.pins[0] == last[ch.color_index]
        last[ch.color_index] = ch.pins[-1]


def test_same_color_rounds_merge_into_one_chunk():
    # a single color wins every round: the chunk_size-limited rounds must merge into one chunk
    s = _small(chunk_size=20, target_lines=150)
    r = generate(_target(s), s, [BLACK])
    assert r.total_lines() > 20
    assert len(r.chunks) == 1
    assert r.chunks[0].num_lines() == r.total_lines()
    _assert_no_adjacent_same_color_and_continuous(r)


def test_adjacent_chunks_never_share_color(mixed):
    _, _, r = mixed
    _assert_no_adjacent_same_color_and_continuous(r)
    s = _small(chunk_size=5, target_lines=200)
    r2 = generate(_target(s), s, [BLACK, RED, WHITE])
    _assert_no_adjacent_same_color_and_continuous(r2)


def _gray_target(settings):
    img = Image.new("RGB", (100, 100), (150, 150, 150))
    return build_target(img, Crop(50, 50, 50), settings)


def test_density_adds_lines_and_keeps_continuity():
    plain_s = _small(target_lines=2000, board="white")
    dense_s = _small(target_lines=2000, board="white", density=0.6)
    t = _gray_target(plain_s)
    plain = generate(t, plain_s, [BLACK])
    dense = generate(t, dense_s, [BLACK])
    assert dense.total_lines() > plain.total_lines()
    # thread still continuous and no repeated pair within the colour
    seen = set()
    for a, b in zip(dense.chunks[0].pins, dense.chunks[0].pins[1:]):
        key = (min(a, b), max(a, b))
        assert key not in seen
        seen.add(key)
    for prev, nxt in zip(dense.chunks, dense.chunks[1:]):
        assert prev.color_index != nxt.color_index


def test_density_zero_matches_default():
    s = _small()
    t = _target(s)
    a = generate(t, s, [BLACK, RED])
    b = generate(t, _small(density=0.0), [BLACK, RED])
    assert a.to_dict() == b.to_dict()


@pytest.mark.parametrize("bad", [-0.1, 1.5])
def test_density_validated(bad):
    with pytest.raises(SettingsError):
        _small(density=bad).validate()


def test_density_does_not_fill_areas_that_match_the_board():
    # all-black photo on a black board: nothing to fill, even at high density
    from stringify.imageprep import build_target
    from stringify.config import Crop
    from PIL import Image
    s = _small(board="black", density=1.0, target_lines=200)
    t = build_target(Image.new("RGB", (100, 100), "black"), Crop(50, 50, 50), s)
    r = generate(t, s, [ThreadColor("White", "#FFFFFF")])
    assert r.total_lines() == 0


def test_force_continues_to_target_and_keeps_the_auto_stopped_start():
    s = _small(target_lines=600, board="white")
    t = build_target(Image.new("RGB", (100, 100), (200, 200, 200)), Crop(50, 50, 50), s)
    auto = generate(t, s, [BLACK])
    assert auto.stopped_early and auto.total_lines() < 600
    full = generate(t, s, [BLACK], resume=auto, force=True)
    assert full.total_lines() == 600 and full.extended_from == auto.total_lines()
    # the continued plan starts with exactly the auto-stopped plan's lines
    flat = lambda r: [(c.color_index, p) for c in r.chunks for p in c.pins]
    assert flat(full)[:len(flat(auto))] == flat(auto)
    # pins stay continuous and no pair repeats within a color
    seen = set()
    for ch in full.chunks:
        for a, b in zip(ch.pins, ch.pins[1:]):
            key = (ch.color_index, min(a, b), max(a, b))
            assert key not in seen
            seen.add(key)
    assert Result.from_dict(json.loads(json.dumps(full.to_dict()))).extended_from == auto.total_lines()
