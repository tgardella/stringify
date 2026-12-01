import numpy as np

from stringify.raster import LineCache, line_coverage


def test_coverage_total_matches_length():
    idx, a = line_coverage((10.5, 50.5), (90.5, 50.5), 101, 0.2)
    assert abs(a.sum() - 0.2 * 80) < 0.2 * 2
    assert len(set(idx.tolist())) == len(idx)


def test_coverage_clamped_at_one():
    _, a = line_coverage((0.5, 0.5), (99.5, 99.5), 101, 5.0)
    assert a.max() <= 1.0


def test_dtypes_and_outside_dropped():
    idx, a = line_coverage((-10.0, 5.5), (20.0, 5.5), 16, 0.2)
    assert idx.dtype == np.int32 and a.dtype == np.float32
    assert idx.min() >= 0 and idx.max() < 16 * 16


def test_cache_respects_min_skip_and_symmetry():
    c = LineCache(24, 64, 0.25, 3)
    assert c.pair_index[0, 2] == -1 and c.pair_index[0, 22] == -1
    assert c.pair_index[0, 3] >= 0 and c.pair_index[0, 3] == c.pair_index[3, 0]
    assert c.pair_index[5, 5] == -1
    i, a = c.line(0, 12)
    assert len(i) > 0


def test_cache_matches_line_coverage():
    c = LineCache(24, 64, 0.25, 3)
    for a_, b_ in [(0, 12), (3, 20), (1, 7)]:  # cache stores a<b direction
        i, a = c.line(a_, b_)
        j, b = line_coverage(c.pins[a_], c.pins[b_], 64, 0.25)
        assert np.array_equal(i, j) and np.array_equal(a, b)
    i1, _ = c.line(0, 12)
    i2, _ = c.line(12, 0)
    assert set(i1.tolist()) == set(i2.tolist())
