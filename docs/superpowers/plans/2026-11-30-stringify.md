# Stringify Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a local Python app that turns a photo into a multi-color string-art plan: an accurate layered preview, a text instruction file, and a resumable build-mode UI.

**Architecture:** A UI-independent engine package (`stringify.engine`) simulates the board as a grid of cells. Threads are composited "over" in linear RGB with anti-aliased coverage. Lines are chosen greedily to minimize CIELAB error, in interleaved color chunks with each color's thread continuing from its last pin. A FastAPI server wraps the engine and project storage. A plain HTML/JS front end (no build step) provides setup, review and build screens.

**Tech Stack:** Python 3.11+, numpy, numba, Pillow, FastAPI, uvicorn, python-multipart, pytest, httpx (for FastAPI TestClient). Front end: vanilla HTML/CSS/JS.

**Spec:** `docs/superpowers/specs/2026-11-30-stringify-design.md`

## Global Constraints

- All code, docs and data live in this repo (`/Users/tony/Desktop/projects/stringify`, remote `github.com/tgardella/stringify`). Nothing goes to any other repo.
- Python ≥ 3.11. No front-end build toolchain; static files are served as-is.
- Pins are **numbered 1..N, pin 1 at 12 o'clock, clockwise**, in every user-facing output. Engine internals use 0-based indices and convert at the boundary (`Chunk.pins` is 1-based).
- Board background is exactly `"black"` (#000000) or `"white"` (#FFFFFF).
- Default thread width **0.41 mm** (Tex 135 / V-138). The UI hint mentions size 277 / Tex 270 ≈ 0.58 mm (estimate).
- Default min pin skip = `num_pins // 12` when the setting is 0 (auto).
- Default simulation cell size **1.75 mm** (spec range 1.5–2 mm).
- Compositing: `cell = cell*(1-a) + color*a` in **linear RGB**. Coverage `a = min(1, width_cells * length_in_cell_cells)`. Threads are opaque.
- Error: squared CIELAB (D65) distance, summed over cells inside the circle, with a per-cell weight (uniform = 1 inside, 0 outside).
- The **preview must use the same raster + composite model** as the optimizer. The hi-res preview is the same model at a finer cell size, never a separate drawing routine.
- Target line count is a **maximum**. Generation stops early when no color can reduce error, and reports `stopped_early`.
- No exact repeat of the same unordered pin pair within the same color.
- Each chunk of a color after the first starts at the pin where that color's previous chunk ended.
- Data home: `$STRINGIFY_HOME`, default `~/Stringify/` (contains `inventory.json` and `projects/<id>/`). It is not in the repo.

## Review Focus

1. **Phone photos with EXIF rotation, alpha channels, grayscale or 12+ MP size** → the crop must match what the user saw, with orientation applied, converted to RGB, and quick to process. Test in Task 3.
2. **Settings with no legal lines** (e.g. 10 pins with skip 6) or nonsense values (0 pins, negative width) → a clear validation error, never a crash or hang. Test in Task 1.
3. **A palette color identical to the board color, or duplicate colors** → generation still completes; a board-colored thread simply gets no lines and is reported with 0 lines. Test in Task 5.
4. **Regenerating after build progress exists** → the server refuses with 409 unless confirmed, and on confirm resets progress. Test in Task 9.
5. **Quitting mid-build and reopening the app** → build mode resumes at the exact chunk/step, and progress survives server restart. Tests in Tasks 8 and 9.

---

## File Structure

```
pyproject.toml                 package metadata, deps, pytest config
README.md                      how to install/run, short algorithm overview
src/stringify/
  __init__.py
  __main__.py                  `python -m stringify`: start server, open browser
  config.py                    Settings, ThreadColor, Crop, SettingsError
  color.py                     hex/sRGB/linear/Lab conversions
  geometry.py                  pin positions, chord lengths
  raster.py                    line coverage rasterization + LineCache
  imageprep.py                 load (EXIF), crop circle, adjust, build Target
  kernels.py                   numba hot loops (composite, delta, best line)
  engine.py                    generate() loop, Chunk, Result
  render.py                    render canvas from a Result at any cell size -> PIL
  instructions.py              text file, thread length estimates
  suggest.py                   palette suggestion from inventory
  storage.py                   inventory + project folders + progress persistence
  server.py                    FastAPI app, background jobs
  static/index.html, style.css, app.js, setup.js, review.js, build.js
tests/
  test_config.py test_color.py test_geometry.py test_raster.py test_imageprep.py
  test_kernels.py test_engine.py test_render.py test_instructions.py
  test_suggest.py test_storage.py test_server.py
```

---

### Task 1: Project scaffold, config, color, geometry

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `src/stringify/__init__.py`, `src/stringify/config.py`, `src/stringify/color.py`, `src/stringify/geometry.py`
- Test: `tests/test_config.py`, `tests/test_color.py`, `tests/test_geometry.py`

**Interfaces:**
- Produces:
  - `config.ThreadColor(name: str, hex: str)` dataclass (hex `"#RRGGBB"`, validated, upper-cased).
  - `config.Crop(cx: float, cy: float, r: float)` dataclass in source-image pixels.
  - `config.Settings` dataclass with fields and defaults: `diameter_mm=500.0, num_pins=288, board="white", thread_width_mm=0.41, cell_mm=1.75, target_lines=2000, chunk_size=60, min_pin_skip=0, brightness=0.0, contrast=1.0, gamma=1.0, lookahead=3`. Methods: `grid_size() -> int` (= `round(diameter_mm / cell_mm)`), `width_cells() -> float` (= `thread_width_mm / cell_mm`), `effective_min_skip() -> int`, `board_hex() -> str`, `validate() -> None` (raises `SettingsError`), `to_dict() -> dict`, `Settings.from_dict(d) -> Settings` (ignores unknown keys, defaults for missing ones).
  - `config.SettingsError(ValueError)`.
  - `color.hex_to_srgb(hex) -> np.ndarray[3] float in 0..1`, `srgb_to_linear(a)`, `linear_to_srgb(a)`, `linear_to_lab(a: (...,3)) -> (...,3)` (D65), `hex_to_linear(hex)`.
  - `geometry.pin_positions(num_pins: int, grid_size: int) -> np.ndarray[(N,2)] float64` as (x, y) in cell units. Circle center `(g/2, g/2)`, radius `g/2 - 0.5`. Index 0 is at top (min y), increasing clockwise on screen (x increases first).
  - `geometry.chord_mm(a: int, b: int, num_pins: int, diameter_mm: float) -> float` (0-based indices).

- [ ] **Step 1: Write failing tests**

```python
# tests/test_config.py
def test_defaults_and_derived():
    s = Settings()
    assert s.grid_size() == round(500 / 1.75)
    assert s.effective_min_skip() == 288 // 12
    assert abs(s.width_cells() - 0.41 / 1.75) < 1e-9
    assert s.board_hex() == "#FFFFFF"
def test_roundtrip_ignores_unknown():
    s = Settings.from_dict({**Settings(num_pins=200).to_dict(), "bogus": 1})
    assert s.num_pins == 200
@pytest.mark.parametrize("kw", [dict(num_pins=2), dict(thread_width_mm=0), dict(board="red"),
    dict(num_pins=10, min_pin_skip=6), dict(target_lines=0), dict(chunk_size=0), dict(cell_mm=-1)])
def test_invalid_settings_raise(kw):
    with pytest.raises(SettingsError): Settings(**kw).validate()
def test_threadcolor_validates_hex():
    assert ThreadColor("Red", "#ff0000").hex == "#FF0000"
    with pytest.raises(ValueError): ThreadColor("Bad", "red")

# tests/test_color.py
def test_lab_of_white_and_black():
    assert np.allclose(linear_to_lab(np.array([1.0,1,1])), [100,0,0], atol=0.1)
    assert np.allclose(linear_to_lab(np.array([0.0,0,0])), [0,0,0], atol=0.1)
def test_srgb_linear_roundtrip():
    x = np.linspace(0,1,11); assert np.allclose(linear_to_srgb(srgb_to_linear(x)), x, atol=1e-6)

# tests/test_geometry.py
def test_pin0_top_and_clockwise():
    p = pin_positions(4, 101)
    assert p[0][1] < p[2][1]           # pin 0 at top
    assert p[1][0] > p[3][0]           # pin 1 at right (clockwise on screen)
def test_chord_diameter():
    assert abs(chord_mm(0, 2, 4, 500) - 500) < 1e-6
```

A valid-skip rule: `min_pin_skip` must satisfy `effective_min_skip() <= num_pins // 2`. Otherwise no line is legal, so raise. `num_pins` ≥ 3. Positive width, cell, diameter, lines and chunk. `gamma > 0`, `contrast > 0`, `-1 ≤ brightness ≤ 1`.

- [ ] **Step 2: Run tests, verify they fail.** Run: `pytest -q` → Expected: import errors.
- [ ] **Step 3: Implement** `pyproject.toml` (src layout, deps listed in Tech Stack, `[project.scripts] stringify = "stringify.__main__:main"`, pytest `testpaths=["tests"]`), `.gitignore` (venv, `__pycache__`, `.pytest_cache`, numba cache), and the three modules. Lab uses the standard sRGB→XYZ matrix with the D65 white (0.95047, 1.0, 1.08883).
- [ ] **Step 4: Run tests.** Run: `python -m venv .venv && .venv/bin/pip install -e '.[dev]' && .venv/bin/pytest -q` → Expected: all pass.
- [ ] **Step 5: Commit** `feat: scaffold package with settings, color and geometry`

---

### Task 2: Line rasterization and LineCache

**Files:**
- Create: `src/stringify/raster.py`
- Test: `tests/test_raster.py`

**Interfaces:**
- Consumes: `geometry.pin_positions`.
- Produces:
  - `raster.line_coverage(p0: (x,y), p1: (x,y), grid_size: int, width_cells: float) -> tuple[np.ndarray[int32], np.ndarray[float32]]`: flat cell indices (`y*g + x`) and coverage `a = min(1, width_cells * length_in_cell)`. Length is accumulated by sampling the segment at ≤0.1-cell steps. Cells outside the grid are dropped.
  - `raster.LineCache(num_pins, grid_size, width_cells, min_skip)` with attributes `pins: (N,2)`, `pair_index: int32[N,N]` (−1 if the pair is disallowed, i.e. circular distance < min_skip or a==b; symmetric), `offsets: int64[P+1]`, `idx: int32[total]`, `alpha: float32[total]`, `pair_a/pair_b: int32[P]`. Method `line(a, b) -> (idx, alpha)` (views).

- [ ] **Step 1: Write failing tests**

```python
def test_coverage_total_matches_length():
    idx, a = line_coverage((10.5, 50.5), (90.5, 50.5), 101, 0.2)
    assert abs(a.sum() - 0.2 * 80) < 0.2 * 2
    assert len(set(idx.tolist())) == len(idx)
def test_coverage_clamped_at_one():
    _, a = line_coverage((0.5, 0.5), (99.5, 99.5), 101, 5.0)
    assert a.max() <= 1.0
def test_cache_respects_min_skip_and_symmetry():
    c = LineCache(24, 64, 0.25, 3)
    assert c.pair_index[0, 2] == -1 and c.pair_index[0, 22] == -1
    assert c.pair_index[0, 3] >= 0 and c.pair_index[0, 3] == c.pair_index[3, 0]
    i, a = c.line(0, 12); assert len(i) > 0
```

- [ ] **Step 2: Run, verify fail.** `pytest tests/test_raster.py -q`
- [ ] **Step 3: Implement.** Build the cache with a numba-jitted per-line routine (`cache=True`) so 288 pins builds in a few seconds at most.
- [ ] **Step 4: Run, verify pass.**
- [ ] **Step 5: Commit** `feat: anti-aliased line coverage and line cache`

---

### Task 3: Image preparation

**Files:**
- Create: `src/stringify/imageprep.py`
- Test: `tests/test_imageprep.py`

**Interfaces:**
- Consumes: `Settings`, `Crop`, `color.*`.
- Produces:
  - `imageprep.load_image(path_or_bytes) -> PIL.Image` (RGB, with EXIF orientation applied via `ImageOps.exif_transpose`; alpha composited onto white).
  - `imageprep.clamp_crop(crop: Crop, width: int, height: int) -> Crop` (keeps the circle fully inside the image: `r ≤ min(w,h)/2`, center shifted inward).
  - `imageprep.adjust(rgb: np.ndarray (H,W,3) srgb 0..1, brightness, contrast, gamma) -> same` (order: contrast around 0.5, then brightness add, clip, then `x ** gamma`).
  - `@dataclass Target(lin: (g*g,3) float32 linear RGB, lab: (g*g,3) float32, weight: (g*g,) float32, grid_size: int)` — weight 1 for cell centers inside the circle radius, else 0.
  - `imageprep.build_target(img: PIL.Image, crop: Crop, settings: Settings) -> Target` (crop the square bounding box, resize to `g×g` with LANCZOS, adjust, convert).
  - `imageprep.cropped_preview(img, crop, size_px) -> PIL.Image` (square crop with the outside of the circle masked, for the review screen).

- [ ] **Step 1: Write failing tests**

```python
def test_exif_rotation_applied(tmp_path):  # 20x10 image saved with EXIF orientation=6
    ...; assert load_image(p).size == (10, 20)
def test_rgba_and_grayscale_become_rgb(): ...  # mode == "RGB"
def test_clamp_crop_inside():
    c = clamp_crop(Crop(5, 5, 100), 300, 200)
    assert c.r == 100 and c.cx >= 100 and c.cy >= 100
def test_target_shape_and_mask():
    t = build_target(Image.new("RGB", (400, 300), "red"), Crop(200,150,150), Settings(diameter_mm=100, cell_mm=2))
    g = 50; assert t.lin.shape == (g*g, 3) and t.weight[0] == 0 and t.weight[g*g//2 + g//2] == 1
def test_adjust_identity():
    x = np.random.rand(4,4,3); assert np.allclose(adjust(x, 0, 1, 1), x)
def test_large_image_fast():  # 4000x3000 builds a target in < 3 s
```

- [ ] **Step 2: Run, verify fail.** **Step 3: Implement.** **Step 4: Run, verify pass.**
- [ ] **Step 5: Commit** `feat: image loading, circle crop and target building`

---

### Task 4: Numba kernels

**Files:**
- Create: `src/stringify/kernels.py`
- Test: `tests/test_kernels.py`

**Interfaces:**
- Consumes: `LineCache` arrays, `Target` arrays.
- Produces (all `@njit(cache=True)`; `canvas` is `float32[(g*g,3)]` linear RGB):
  - `composite(canvas, idx, alpha, color_lin) -> None` (in place).
  - `line_delta(canvas, target_lab, weight, idx, alpha, color_lin) -> float` = Σ w·(‖lab(new)−t‖² − ‖lab(cur)−t‖²) over the line's cells (needs an njit `_lin_to_lab_px`).
  - `best_from_pin(pin, offsets, idx, alpha, pair_index, used, canvas, target_lab, weight, color_lin) -> (int dest, float delta)` — `used: bool[P]` is this color's used-pair mask; returns `(-1, inf)` if no allowed pair.
  - `best_any_pair(offsets, idx, alpha, pair_a, pair_b, used, canvas, target_lab, weight, color_lin) -> (int a, int b, float delta)`.
  - `total_error(canvas, target_lab, weight) -> float`.

- [ ] **Step 1: Write failing tests**

```python
def test_composite_opaque_replaces():
    c = np.zeros((4,3), np.float32); composite(c, np.array([1],np.int32), np.array([1.0],np.float32), np.ones(3,np.float32))
    assert np.allclose(c[1], 1) and np.allclose(c[0], 0)
def test_delta_matches_total_error_difference():  # random canvas/target, random line
    before = total_error(...); d = line_delta(...); composite(...); assert abs(total_error(...) - before - d) < 1e-3 * abs(before)
def test_best_from_pin_prefers_dark_line_on_dark_target():
    # white canvas, target black only along the 0->12 chord of a 24-pin cache; best dest from 0 is 12
def test_used_pairs_are_skipped(): ...  # mark (0,12) used -> dest != 12
```

- [ ] **Step 2: Run, verify fail.** **Step 3: Implement.** **Step 4: Run, verify pass.**
- [ ] **Step 5: Commit** `feat: numba compositing and line scoring kernels`

---

### Task 5: Generation engine

**Files:**
- Create: `src/stringify/engine.py`
- Test: `tests/test_engine.py`

**Interfaces:**
- Consumes: `Settings`, `ThreadColor`, `Target`, `LineCache`, kernels.
- Produces:
  - `@dataclass Chunk(color_index: int, pins: list[int])` — **1-based** pin numbers; `pins[0]` is the start pin; lines = `len(pins) - 1`.
  - `@dataclass Result(chunks: list[Chunk], palette: list[ThreadColor], settings: Settings, stopped_early: bool, final_error: float)` with `lines_per_color() -> list[int]`, `total_lines() -> int`, `to_dict()`, `Result.from_dict(d)`.
  - `engine.generate(target: Target, settings: Settings, palette: list[ThreadColor], progress: Callable[[int, np.ndarray], None] | None = None, cancel: Callable[[], bool] | None = None, preview_every: int = 50) -> Result`. `progress(lines_done, canvas_srgb_uint8 (g,g,3))` is called every `preview_every` lines and at the end. When `cancel()` returns True the loop stops and returns the partial result (`stopped_early=True`).

Loop (implements spec "Generation loop"):

```
canvas = board color everywhere; pos[c] = None; used[c] = zeros(P)
while total < target_lines:
    for each color c: gain[c] = -(sum of deltas of a greedy lookahead of `lookahead`
        lines on a scratch copy of canvas starting at pos[c], or from best_any_pair if pos[c] is None)
        divided by number of lines actually found
    pick c with max gain; if gain <= 0 for all: stopped_early = True; break
    start = pos[c] or a from best_any_pair; open Chunk(c, [start+1])
    repeat up to min(chunk_size, target_lines - total):
        dest, d = best_from_pin(...); if dest < 0 or d >= 0: break
        composite; used[c][pair]=True; append dest+1; pos[c]=dest; total+=1
    if a chunk has 0 lines: mark c exhausted for this round (don't pick it again until another color adds lines)
```

When `pos[c]` is None and `best_any_pair` gives (a, b), the chunk starts at `a` and its first line is a→b.

- [ ] **Step 1: Write failing tests**

```python
def _small(**kw): return Settings(diameter_mm=120, cell_mm=2, num_pins=60, target_lines=150, chunk_size=20, **kw)
def test_chunks_continue_from_last_pin():
    r = generate(mixed_target, _small(), [ThreadColor("Black","#000000"), ThreadColor("Red","#FF0000")])
    last = {}
    for ch in r.chunks:
        if ch.color_index in last: assert ch.pins[0] == last[ch.color_index]
        last[ch.color_index] = ch.pins[-1]
def test_respects_min_skip_no_repeats_and_numbering(): ...  # all pins in 1..60, circular dist >= skip, no repeated pair per color
def test_total_lines_capped_and_error_decreases(): ...  # total <= 150, final_error < initial error
def test_stops_early_on_blank_target(): ...  # white target, white board -> 0 lines, stopped_early True
def test_board_colored_thread_gets_zero_lines(): ...  # white thread on white board -> lines_per_color()[i] == 0
def test_duplicate_palette_colors_ok(): ...
def test_cancel_returns_partial(): ...
def test_result_roundtrip(): ...  # Result.from_dict(r.to_dict()) == r
```

- [ ] **Step 2: Run, verify fail.** **Step 3: Implement.** **Step 4: Run, verify pass.**
- [ ] **Step 5: Commit** `feat: layered greedy generation engine with color chunks`

---

### Task 6: Rendering, instructions and thread lengths

**Files:**
- Create: `src/stringify/render.py`, `src/stringify/instructions.py`
- Test: `tests/test_render.py`, `tests/test_instructions.py`

**Interfaces:**
- Consumes: `Result`, `LineCache`, `composite`, `geometry.chord_mm`.
- Produces:
  - `render.render_result(result: Result, cell_mm: float | None = None, upto_line: int | None = None) -> PIL.Image` — replays chunks in order with the **same** LineCache/composite model at `cell_mm` (default `settings.cell_mm`). The area outside the circle is drawn neutral gray (#808080). Hi-res preview = `cell_mm=0.25`.
  - `instructions.thread_lengths_m(result, wrap_allowance_mm: float = 3.0) -> list[float]` (per color: sum of chords plus allowance per pin visit, in meters).
  - `instructions.format_text(result: Result, project_name: str) -> str`.

Exact text format:

```
Stringify — <project_name>
Board: <diameter> mm, <num_pins> pins (pin 1 at top, clockwise), <Black|White> background
Thread width: <w> mm
Colors:
  Black (#000000): 812 lines, ~214.3 m
  ...
Total: 2000 lines in 37 chunks

Chunk 1 — Black (lines 1–50, start at pin 2)
2 > 175 > 26 > 30 > ...
Chunk 2 — White (lines 51–80, start at pin 17)
...
Chunk 3 — Black (lines 81–130, continue from pin 112)
```

"start at pin" = first chunk of that color; "continue from pin" = later chunks. Chunks with 0 lines are omitted.

- [ ] **Step 1: Write failing tests**

```python
def test_render_matches_engine_canvas():  # render_result(r) at settings.cell_mm equals engine's final canvas (max abs diff <= 1/255)
def test_hires_render_size():  # render_result(r, cell_mm=0.25).size == (round(d/0.25),)*2
def test_text_format():  # hand-built Result with chunks [Black 2>175>26, White 17>254, Black 26>30]
    t = format_text(r, "Test")
    assert "Chunk 1 — Black (lines 1–2, start at pin 2)\n2 > 175 > 26" in t
    assert "Chunk 3 — Black (lines 4–4, continue from pin 26)\n26 > 30" in t
def test_thread_length_diameter_line():  # one chord across a 500 mm board -> 0.5 m + 2*0.003
```

- [ ] **Step 2: Run, verify fail.** **Step 3: Implement.** **Step 4: Run, verify pass.**
- [ ] **Step 5: Commit** `feat: result rendering, instruction text and thread lengths`

---

### Task 7: Palette suggestion

**Files:**
- Create: `src/stringify/suggest.py`
- Test: `tests/test_suggest.py`

**Interfaces:**
- Consumes: `generate`, `build_target`, `Settings`.
- Produces: `suggest.suggest_palette(img, crop, settings, inventory: list[ThreadColor], k: int, progress: Callable[[int,int],None] | None = None) -> list[ThreadColor]`. Greedy forward selection: at each of k rounds, add the inventory color whose fast trial run gives the lowest `final_error`. The trial uses `cell_mm = settings.cell_mm * 3`, `target_lines = max(100, settings.target_lines // 6)` and `chunk_size = max(10, settings.chunk_size // 3)`. Colors equal to the board color are skipped. `k` is clamped to the inventory size.

- [ ] **Step 1: Write failing tests**

```python
def test_picks_red_for_red_image():  # inventory [Red, Green, Blue, Black], white board, red image, k=1 -> [Red]
def test_k_clamped_and_no_duplicates(): ...
def test_skips_board_color(): ...  # White in inventory with white board never chosen
```

- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5: Commit** `feat: palette suggestion from thread inventory`

---

### Task 8: Storage (inventory, projects, progress)

**Files:**
- Create: `src/stringify/storage.py`
- Test: `tests/test_storage.py`

**Interfaces:**
- Produces `storage.Store(home: Path | None = None)` (default `$STRINGIFY_HOME` or `~/Stringify`), with:
  - `load_inventory() -> list[ThreadColor]` (if no file, seeds: Black #000000, White #FFFFFF, Red #D7262E, Yellow #F5D000, Blue #1F4FB4, Green #1E8C3A, Orange #F07F1A, Purple #6A3A9A); `save_inventory(list)`.
  - `create_project(name: str, image_bytes: bytes, filename: str) -> str` (id = slug + short random; folder holds `source.<ext>` and `project.json` with `name`, `crop` (default: largest centered circle), `settings`, `palette` (default `[Black]` if board white else `[White]`), `approved: false`).
  - `list_projects() -> list[dict]` (id, name, approved, updated), `get_project(id) -> dict`, `update_project(id, patch: dict) -> dict`, `duplicate_project(id) -> str`, `source_path(id) -> Path`.
  - `save_result(id, result: Result)`, `load_result(id) -> Result | None`; saving a result sets `approved: false`.
  - `load_progress(id) -> {"chunk": int, "step": int}` (default `{0,0}`), `save_progress(id, p)`, `has_progress(id) -> bool` (true if not at 0/0), `reset_progress(id)`.
  - `export_outputs(id)` writes `instructions.txt`, `preview.png` (sim grid) and `preview_hires.png` into the project folder, and sets `approved: true`.
  - All JSON writes are atomic (write a temp file, then `os.replace`).

- [ ] **Step 1: Write failing tests** (use `tmp_path` as home): inventory seed and roundtrip; create → get has default crop inside the image; update → persists across a new `Store(tmp_path)` instance; progress persists across instances; `save_result` resets `approved`; duplicate copies the result but not the progress; `export_outputs` creates the three files.
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5: Commit** `feat: local storage for inventory, projects and build progress`

---

### Task 9: FastAPI server and background jobs

**Files:**
- Create: `src/stringify/server.py`
- Test: `tests/test_server.py`

**Interfaces:**
- Consumes: Store, imageprep, generate, suggest, render, instructions.
- Produces `server.create_app(store: Store) -> FastAPI`. Jobs run in a `ThreadPoolExecutor(max_workers=1)`; job dict `{id, kind, state: "running"|"done"|"cancelled"|"error", done, total, message}`. Routes:

| Method & path | Behavior |
|---|---|
| `GET/PUT /api/inventory` | list of `{name, hex}` |
| `GET/POST /api/projects` | list; create from multipart `file` + `name` → `{id}` |
| `GET/PUT /api/projects/{id}` | project JSON; PUT patch validates settings (`400` with message on `SettingsError`) and clamps the crop |
| `POST /api/projects/{id}/duplicate` | `{id}` |
| `GET /api/projects/{id}/image` | source image (EXIF-corrected JPEG) |
| `POST /api/projects/{id}/generate?confirm=false` | `409 {"detail":"progress_exists"}` if progress exists and not confirm; else resets progress and starts the job → `{job_id}` |
| `POST /api/projects/{id}/suggest` body `{k}` | job; the result palette goes in `job["palette"]` |
| `GET /api/jobs/{job_id}` / `POST .../cancel` | status / cancel |
| `GET /api/jobs/{job_id}/preview.png` | latest live canvas |
| `GET /api/projects/{id}/result` | Result dict + `lines_per_color` + `thread_lengths_m` |
| `GET /api/projects/{id}/preview.png?hires=0\|1` | rendered result |
| `GET /api/projects/{id}/target.png` | cropped + adjusted target preview |
| `POST /api/projects/{id}/approve` | `export_outputs` |
| `GET /api/projects/{id}/instructions.txt` | download |
| `GET/PUT /api/projects/{id}/progress` | `{chunk, step}` |
| `GET /` and `/static/*` | front end |

A finished generate job saves the result through `Store.save_result`.

- [ ] **Step 1: Write failing tests** with `TestClient` and a tmp Store, using a tiny image and small settings: create → generate → poll until done → result has chunks; 409 when progress exists and `confirm` is false, then 200 with `confirm=true` and progress reset to 0/0; invalid settings PUT → 400; progress PUT/GET roundtrip survives `create_app` on a new app with the same store home; approve → instructions download contains "Chunk 1".
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5: Commit** `feat: FastAPI server with generation and suggestion jobs`

---

### Task 10: Front end — projects, setup, cropper, palette

**Files:**
- Create: `src/stringify/static/index.html`, `style.css`, `app.js` (hash router + API helper), `setup.js`
- Test: manual checklist (below), plus `tests/test_server.py::test_static_index_served`.

**Behavior:**
- `#/` Projects list: new project (upload + name), open, duplicate.
- `#/p/<id>/setup`:
  - **Cropper:** a canvas showing the image, a circle overlay that is dragged to move, resized by dragging its edge handle or the mouse wheel, and kept inside the image. The pin ring is drawn with pin 1 marked.
  - **Settings form** for every `Settings` field, with units. The thread width hint reads "T135 ≈ 0.41 mm · size 277 ≈ 0.58 mm (est.)". The board is a black/white toggle. "Advanced" (cell size, lookahead, min skip) is collapsed.
  - **Palette panel:** inventory swatches to toggle into the palette, plus an inventory editor (add/edit/delete name + color picker, and "pick color from photo" via eyedropper on an uploaded spool photo). A "Suggest k colors" button runs the suggest job and fills the palette, which stays editable.
  - **Generate button.** On 409 it shows a confirm dialog: "You have build progress on this project. Regenerating will reset it. Continue?"
- Autosave the setup to `PUT /api/projects/{id}` (debounced 500 ms). Show server validation errors inline.

- [ ] **Step 1: Add the failing test** `test_static_index_served` (GET `/` returns 200 and contains `id="app"`).
- [ ] **Step 2: Implement the files.**
- [ ] **Step 3: Manual check:** run `python -m stringify`, upload a phone photo, drag/resize the circle (it can't leave the image), change settings, add an inventory color, suggest 3 colors.
- [ ] **Step 4: Commit** `feat: setup UI with circle cropper and palette`

---

### Task 11: Front end — generate & review

**Files:**
- Create: `src/stringify/static/review.js`; Modify: `app.js` (routes)

**Behavior:** `#/p/<id>/review`:
- While running: a progress bar (lines done / target), a live preview image refreshed every 1 s from `/api/jobs/{id}/preview.png`, and a Cancel button.
- When done: side-by-side **target** and **simulated "from a distance"** views. A **hi-res zoomable** view (pan/zoom on an `<img>` of `preview.png?hires=1`). A stats table: lines per color, length in meters, number of chunks/color switches, and a stopped-early notice.
- Buttons: "Tweak settings" (→ setup), "Regenerate", and **"Approve"**, which calls approve and offers the `instructions.txt` download and "Start building".

- [ ] **Step 1: Implement.**
- [ ] **Step 2: Manual check:** generate a 2000-line, 3-color piece. The live preview updates and the final views and stats appear. Approve downloads a text file in the spec format.
- [ ] **Step 3: Commit** `feat: generation progress and review/approve UI`

---

### Task 12: Front end — build mode

**Files:**
- Create: `src/stringify/static/build.js`; Modify: `app.js`

**Behavior:** `#/p/<id>/build`:
- **Header:** chunk X of Y, color swatch + name, and "Start at pin N" or "Continue from pin N".
- **Large current → next pin display.** Below it, the chunk's sequence with done pins dimmed and the current pin highlighted.
- **A small circle diagram** with all pins, the current line drawn in the thread color, and the lines done so far drawn faintly.
- **Controls:** Next / Back (buttons + → / ← / space keys), "Next chunk", and a chunk overview drawer to jump to any chunk.
- **At the end of a chunk:** a "Pause this color — next: <color>, continue from pin N" card.
- **Progress** is saved via `PUT /progress` on every step (debounced 300 ms) and reloaded on open. The projects list shows "Resume building" when progress exists.

- [ ] **Step 1: Implement.**
- [ ] **Step 2: Manual check:** step through, close the browser and stop the server, restart, and confirm it resumes at the same step. The keyboard controls work.
- [ ] **Step 3: Commit** `feat: resumable build mode`

---

### Task 13: Launcher, README, end-to-end check, push

**Files:**
- Create: `src/stringify/__main__.py`, `README.md`, `Stringify.command`

**Interfaces:** `__main__.main()` parses `--port` (default 8765), `--home` and `--no-browser`, starts uvicorn with `create_app(Store(home))` and opens `http://127.0.0.1:<port>/`. It binds only to 127.0.0.1.

- [ ] **Step 0: Double-click launcher** `Stringify.command` (repo root, `chmod +x`, committed with the executable bit). The owner opens the app months apart and must not need to remember any steps. Behavior: `cd` to the script's own directory. If `.venv` is missing, or `pyproject.toml` is newer than `.venv/.installed`, create the venv with `python3 -m venv .venv`, run `pip install -e .`, and touch `.venv/.installed`, printing "First-time setup, this takes a minute…". If `python3` is not found, print how to install it (python.org) and wait for Enter. Otherwise, run `.venv/bin/python -m stringify`, which opens the browser. If the port is already in use (the app is already running), just open the browser to it. Print "Close this window to quit Stringify." Manual check: delete `.venv`, double-click the file in Finder, and confirm setup runs and the browser opens. Double-click it a second time while it's running and confirm it just opens the browser.
- [ ] **Step 1: Write README** (top section: "To open: double-click `Stringify.command`". Then the manual install with venv + `pip install -e .`, running `python -m stringify`, where data lives, a short explanation of the algorithm and of the settings, plus thread sizes).
- [ ] **Step 2: Full test run.** `pytest -q` → all pass.
- [ ] **Step 3: End-to-end smoke:** run the app, then do the full flow with a real photo at 288 pins / 2000 lines / 3 colors. Record the generation time in the README.
- [ ] **Step 4: Commit and push** `git push -u origin build-v1`, then open a PR to `main` on `tgardella/stringify`.
