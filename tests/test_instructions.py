import pytest

from stringify.config import Settings, ThreadColor
from stringify.engine import Chunk, Result
from stringify.instructions import format_text, thread_lengths_m


def _result(chunks, **kw):
    s = Settings(diameter_mm=500, num_pins=256, board="black", **kw)
    pal = [ThreadColor("Black", "#000000"), ThreadColor("White", "#FFFFFF")]
    return Result(chunks, pal, s, False, 0.0)


def test_text_format():
    r = _result([Chunk(0, [2, 175, 26]), Chunk(1, [17, 254]), Chunk(0, [26, 30])])
    t = format_text(r, "Test")
    assert t.startswith("Stringify — Test\nBoard: 500 mm, 256 pins (pin 1 at top, clockwise), Black background\n")
    assert "Thread width: 0.41 mm\n" in t
    assert "Chunk 1 — Black (lines 1–2, start at pin 2)\n2 > 175 > 26" in t
    assert "Chunk 2 — White (lines 3–3, start at pin 17)\n17 > 254" in t
    assert "Chunk 3 — Black (lines 4–4, continue from pin 26)\n26 > 30" in t
    assert "Total: 4 lines in 3 chunks" in t
    assert "  Black (#000000): 3 lines, ~" in t


def test_empty_chunks_omitted():
    r = _result([Chunk(0, [2, 3]), Chunk(1, [5])])
    t = format_text(r, "T")
    assert "Chunk 2" not in t and "in 1 chunks" in t


def test_thread_length_diameter_line():
    r = _result([Chunk(0, [1, 129])])
    assert thread_lengths_m(r) == pytest.approx([0.5 + 2 * 0.003, 0.0])


def test_blank_line_between_chunks():
    r = _result([Chunk(0, [2, 175, 26]), Chunk(1, [17, 254]), Chunk(0, [26, 30])])
    t = format_text(r, "Test")
    assert "2 > 175 > 26\n\nChunk 2 — White" in t
    assert "17 > 254\n\nChunk 3 — Black" in t
    assert t.endswith("26 > 30\n")
