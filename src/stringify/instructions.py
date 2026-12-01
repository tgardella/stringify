"""Human-readable winding instructions and thread length estimates."""
from __future__ import annotations

from .engine import Result
from .geometry import chord_mm


def _num(x: float) -> str:
    return f"{x:g}"


def thread_lengths_m(result: Result, wrap_allowance_mm: float = 3.0) -> list[float]:
    s = result.settings
    out = [0.0] * len(result.palette)
    for ch in result.chunks:
        for a, b in zip(ch.pins, ch.pins[1:]):
            out[ch.color_index] += chord_mm(a - 1, b - 1, s.num_pins, s.diameter_mm)
        if ch.num_lines() > 0:  # allowance per pin visit
            out[ch.color_index] += wrap_allowance_mm * len(ch.pins)
    return [mm / 1000.0 for mm in out]


def format_text(result: Result, project_name: str) -> str:
    s = result.settings
    lengths = thread_lengths_m(result)
    counts = result.lines_per_color()
    chunks = [ch for ch in result.chunks if ch.num_lines() > 0]
    lines = [
        f"Stringify — {project_name}",
        f"Board: {_num(s.diameter_mm)} mm, {s.num_pins} pins (pin 1 at top, clockwise), {s.board.capitalize()} background",
        f"Thread width: {_num(s.thread_width_mm)} mm",
        "Colors:",
    ]
    for c, n, m in zip(result.palette, counts, lengths):
        lines.append(f"  {c.name} ({c.hex}): {n} lines, ~{m:.1f} m")
    lines.append(f"Total: {result.total_lines()} lines in {len(chunks)} chunks")
    lines.append("")
    done = 0
    seen: set[int] = set()
    for i, ch in enumerate(chunks, 1):
        first, last = done + 1, done + ch.num_lines()
        verb = "continue from" if ch.color_index in seen else "start at"
        seen.add(ch.color_index)
        name = result.palette[ch.color_index].name
        lines.append(f"Chunk {i} — {name} (lines {first}–{last}, {verb} pin {ch.pins[0]})")
        lines.append(" > ".join(str(p) for p in ch.pins))
        lines.append("")  # blank line between chunks so each color change is easy to spot
        done = last
    return "\n".join(lines).rstrip("\n") + "\n"
