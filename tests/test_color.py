import numpy as np
from stringify.color import hex_to_srgb, hex_to_linear, linear_to_lab, linear_to_srgb, srgb_to_linear


def test_lab_of_white_and_black():
    assert np.allclose(linear_to_lab(np.array([1.0, 1, 1])), [100, 0, 0], atol=0.1)
    assert np.allclose(linear_to_lab(np.array([0.0, 0, 0])), [0, 0, 0], atol=0.1)


def test_srgb_linear_roundtrip():
    x = np.linspace(0, 1, 11)
    assert np.allclose(linear_to_srgb(srgb_to_linear(x)), x, atol=1e-6)


def test_hex():
    assert np.allclose(hex_to_srgb("#FF8000"), [1, 128 / 255, 0])
    assert np.allclose(hex_to_linear("#FFFFFF"), [1, 1, 1])
