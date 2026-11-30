from stringify.geometry import chord_mm, pin_positions


def test_pin0_top_and_clockwise():
    p = pin_positions(4, 101)
    assert p[0][1] < p[2][1]
    assert p[1][0] > p[3][0]


def test_chord_diameter():
    assert abs(chord_mm(0, 2, 4, 500) - 500) < 1e-6


def test_shape_and_radius():
    p = pin_positions(8, 100)
    assert p.shape == (8, 2)
    assert abs(p[0][0] - 50) < 1e-9 and abs(p[0][1] - 0.5) < 1e-9
