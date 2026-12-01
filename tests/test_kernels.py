import numpy as np

from stringify.color import linear_to_lab
from stringify.kernels import (
    add_coverage,
    _lin_to_lab_px, best_any_pair, best_from_pin, composite, line_delta, total_error,
)
from stringify.raster import LineCache


def _rand(g, seed=0):
    rng = np.random.default_rng(seed)
    canvas = rng.random((g * g, 3)).astype(np.float32)
    target = linear_to_lab(rng.random((g * g, 3))).astype(np.float32)
    weight = rng.random(g * g).astype(np.float32)
    return canvas, target, weight


def test_lin_to_lab_px_matches_numpy():
    rng = np.random.default_rng(1)
    for c in rng.random((200, 3)):
        got = np.array(_lin_to_lab_px(c[0], c[1], c[2]))
        assert np.allclose(got, linear_to_lab(c), atol=1e-4)
    assert np.allclose(np.array(_lin_to_lab_px(0.0, 0.0, 0.0)), linear_to_lab(np.zeros(3)), atol=1e-4)


def test_composite_opaque_replaces():
    c = np.zeros((4, 3), np.float32)
    composite(c, np.array([1], np.int32), np.array([1.0], np.float32), np.ones(3, np.float32))
    assert np.allclose(c[1], 1) and np.allclose(c[0], 0)


def test_delta_matches_total_error_difference():
    g = 20
    canvas, target, weight = _rand(g)
    lc = LineCache(24, g, 1.0, 2)
    p = int(lc.pair_index[3, 15])
    idx, alpha = lc.idx[lc.offsets[p]:lc.offsets[p + 1]], lc.alpha[lc.offsets[p]:lc.offsets[p + 1]]
    col = np.array([0.1, 0.5, 0.9], np.float32)
    before = total_error(canvas, target, weight)
    d = line_delta(canvas, target, weight, idx, alpha, col, np.zeros(g * g, np.float32), 0.0, np.zeros(g * g, np.float32))
    composite(canvas, idx, alpha, col)
    after = total_error(canvas, target, weight)
    assert abs(after - before - d) < 1e-3 * abs(before)


def _dark_setup():
    g = 40
    lc = LineCache(24, g, 1.5, 2)
    canvas = np.ones((g * g, 3), np.float32)
    p = int(lc.pair_index[0, 12])
    target = np.tile(linear_to_lab(np.ones(3)).astype(np.float32), (g * g, 1))
    sl = slice(lc.offsets[p], lc.offsets[p + 1])
    target[lc.idx[sl]] = linear_to_lab(np.zeros(3)).astype(np.float32)
    weight = np.ones(g * g, np.float32)
    return lc, canvas, target, weight, p


def test_best_from_pin_prefers_dark_line_on_dark_target():
    lc, canvas, target, weight, p = _dark_setup()
    used = np.zeros(len(lc.pair_a), np.bool_)
    d, delta = best_from_pin(0, lc.offsets, lc.idx, lc.alpha, lc.pair_index, used,
                             canvas, target, weight, np.zeros(3, np.float32), np.zeros(len(weight), np.float32), 0.0, np.zeros(len(weight), np.float32))
    assert d == 12 and delta < 0
    a, b, delta2 = best_any_pair(lc.offsets, lc.idx, lc.alpha, lc.pair_a, lc.pair_b, used,
                                 canvas, target, weight, np.zeros(3, np.float32), np.zeros(len(weight), np.float32), 0.0, np.zeros(len(weight), np.float32))
    assert (a, b) == (0, 12) and delta2 == delta


def test_used_pairs_are_skipped():
    lc, canvas, target, weight, p = _dark_setup()
    used = np.zeros(len(lc.pair_a), np.bool_)
    used[p] = True
    col = np.zeros(3, np.float32)
    d, _ = best_from_pin(0, lc.offsets, lc.idx, lc.alpha, lc.pair_index, used, canvas, target, weight, col, np.zeros(len(weight), np.float32), 0.0, np.zeros(len(weight), np.float32))
    assert d not in (12, -1)
    a, b, _ = best_any_pair(lc.offsets, lc.idx, lc.alpha, lc.pair_a, lc.pair_b, used, canvas, target, weight, col, np.zeros(len(weight), np.float32), 0.0, np.zeros(len(weight), np.float32))
    assert (a, b) != (0, 12)


def test_none_allowed():
    lc, canvas, target, weight, p = _dark_setup()
    used = np.ones(len(lc.pair_a), np.bool_)
    col = np.zeros(3, np.float32)
    d, delta = best_from_pin(0, lc.offsets, lc.idx, lc.alpha, lc.pair_index, used, canvas, target, weight, col, np.zeros(len(weight), np.float32), 0.0, np.zeros(len(weight), np.float32))
    assert d == -1 and delta == np.inf
    a, b, delta = best_any_pair(lc.offsets, lc.idx, lc.alpha, lc.pair_a, lc.pair_b, used, canvas, target, weight, col, np.zeros(len(weight), np.float32), 0.0, np.zeros(len(weight), np.float32))
    assert (a, b) == (-1, -1) and delta == np.inf


def test_density_credit_rewards_covering_bare_board():
    g = 20
    canvas, target, weight = _rand(g)
    lc = LineCache(24, g, 1.0, 2)
    p = int(lc.pair_index[3, 15])
    idx, alpha = lc.idx[lc.offsets[p]:lc.offsets[p + 1]], lc.alpha[lc.offsets[p]:lc.offsets[p + 1]]
    col = np.array([0.1, 0.5, 0.9], np.float32)
    cov = np.zeros(g * g, np.float32)
    plain = line_delta(canvas, target, weight, idx, alpha, col, cov, 0.0, np.zeros_like(cov))
    credited = line_delta(canvas, target, weight, idx, alpha, col, cov, 100.0, np.zeros_like(cov))
    expected = 100.0 * float((weight[idx] * alpha).sum())
    assert abs((plain - credited) - expected) < 1e-3 * expected
    # once the cells are covered, the credit shrinks
    add_coverage(cov, idx, alpha)
    assert np.all(cov[idx] > 0)
    again = line_delta(canvas, target, weight, idx, alpha, col, cov, 100.0, np.zeros_like(cov))
    assert plain - again < plain - credited
