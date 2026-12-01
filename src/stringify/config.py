"""Settings and thread color definitions."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, fields

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class SettingsError(ValueError):
    """Raised when settings are invalid."""


@dataclass
class ThreadColor:
    name: str
    hex: str

    def __post_init__(self) -> None:
        if not isinstance(self.hex, str) or not _HEX_RE.match(self.hex):
            raise ValueError(f"invalid hex color: {self.hex!r} (expected #RRGGBB)")
        self.hex = self.hex.upper()


@dataclass
class Crop:
    """Circular crop in source-image pixels."""
    cx: float
    cy: float
    r: float


@dataclass
class Settings:
    diameter_mm: float = 500.0
    num_pins: int = 288
    board: str = "white"
    thread_width_mm: float = 0.41
    cell_mm: float = 1.75
    target_lines: int = 2000
    chunk_size: int = 60
    min_pin_skip: int = 0
    brightness: float = 0.0
    contrast: float = 1.0
    gamma: float = 1.0
    lookahead: int = 3
    density: float = 0.0   # 0..1: extra credit for covering bare board (fuller look)
    # Detail focus: a circle in crop-relative units (centre -1..1 of the board radius, radius 0..1)
    focus: float = 0.0      # 0..1 strength; 0 = off
    focus_x: float = 0.0
    focus_y: float = 0.0
    focus_r: float = 0.5
    detail: float = 0.0     # 0..1 local-contrast boost inside the focus area
    # Planner: "blend" (layered optimiser), "separate" (per-thread colour separation) or
    # "bw" (black & white: the photo is read as greys, for black/white/grey threads)
    method: str = "blend"
    sep_colors: int = 0     # photo colours for separation; 0 = threads + 1
    sep_assign: list = field(default_factory=list)  # thread index per photo colour, -1 = board; [] = auto
    sep_strict: float = 0.3  # 0..1 how strongly each thread is kept inside its assigned areas

    def grid_size(self) -> int:
        return round(self.diameter_mm / self.cell_mm)

    def width_cells(self) -> float:
        return self.thread_width_mm / self.cell_mm

    def effective_min_skip(self) -> int:
        if self.min_pin_skip == 0:
            return max(1, self.num_pins // 12)
        return self.min_pin_skip

    def board_hex(self) -> str:
        return "#000000" if self.board == "black" else "#FFFFFF"

    def validate(self) -> None:
        if self.board not in ("black", "white"):
            raise SettingsError("board must be 'black' or 'white'")
        if self.num_pins < 3:
            raise SettingsError("num_pins must be >= 3")
        for name in ("diameter_mm", "thread_width_mm", "cell_mm"):
            if not getattr(self, name) > 0:
                raise SettingsError(f"{name} must be > 0")
        for name in ("target_lines", "chunk_size"):
            if getattr(self, name) < 1:
                raise SettingsError(f"{name} must be >= 1")
        if self.min_pin_skip < 0:
            raise SettingsError("min_pin_skip must be >= 0")
        if self.lookahead < 1:
            raise SettingsError("lookahead must be >= 1")
        if self.effective_min_skip() > self.num_pins // 2:
            raise SettingsError("min_pin_skip too large: no legal line exists")
        if not self.gamma > 0:
            raise SettingsError("gamma must be > 0")
        if not self.contrast > 0:
            raise SettingsError("contrast must be > 0")
        if not 0 <= self.density <= 1:
            raise SettingsError("density must be between 0 and 1")
        if not -1 <= self.brightness <= 1:
            raise SettingsError("brightness must be in [-1, 1]")
        if self.grid_size() < 2:
            raise SettingsError("grid too small")
        for name in ("focus", "detail", "sep_strict"):
            if not 0 <= getattr(self, name) <= 1:
                raise SettingsError(f"{name} must be between 0 and 1")
        if not (-1 <= self.focus_x <= 1 and -1 <= self.focus_y <= 1):
            raise SettingsError("focus centre must be inside the board")
        if not 0.05 <= self.focus_r <= 1:
            raise SettingsError("focus_r must be between 0.05 and 1")
        if self.method not in ("blend", "separate", "bw"):
            raise SettingsError("method must be 'blend', 'separate' or 'bw'")
        if self.sep_colors != 0 and not 2 <= self.sep_colors <= 10:
            raise SettingsError("sep_colors must be 0 (auto) or 2-10")
        if not isinstance(self.sep_assign, list) or not all(
                isinstance(v, int) and not isinstance(v, bool) and v >= -1 for v in self.sep_assign):
            raise SettingsError("sep_assign must be a list of thread numbers (-1 = board)")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Settings":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})
