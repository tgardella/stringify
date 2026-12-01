# Stringify — Design

Date: 2026-11-30
Status: Draft for approval

## Intent

A personal, locally-run Python program that turns a photo into a **color string-art piece**:
a circular board with numbered pins, threads of a few solid colors wound pin-to-pin, that
reads as the photo from a distance. It outputs (1) a faithful preview of the finished piece
to approve, and (2) step-by-step winding instructions.

**Why:** the owner has made string art using free online generators (Petros Vrellis-style,
black-and-white). This is a passion project for their own use: they want a tool they can
**modify over time** and that gives **more control** over the process and settings than
the online tools — especially multi-color work that deliberately uses layering.

Accuracy of the result matters more than compute time. Minutes of generation are acceptable.

## Goals

- Upload an image (already color-edited by the owner); choose the circle's **position and
  size** on it interactively.
- Set parameters up front:
  - Physical **diameter** of the board (mm).
  - **Number of pins**, equally spaced. Pin 1 at 12 o'clock, numbered **clockwise**.
  - **Board background**: black or white.
  - **Thread width** (mm). Default **0.41 mm** (Tex 135 / V-138 bonded nylon). Size 277 /
    Tex 270 is ≈0.58 mm (estimate).
  - **Thread colors** for this piece (see Palette).
  - **Target total line count** (e.g. 2000) across all colors.
  - **Chunk size** — lines per color turn (fewer, bigger chunks = fewer color switches).
  - **Minimum pin skip** — don't connect pins closer than this (default ~ 1/12 of the pins
    apart; builder may tune).
  - Optional image adjustments before generation: brightness, contrast, gamma
    (this covers the "darkness/lightness threshold" wish).
- The program decides **how many lines each color gets** from the image.
- Each color is **one continuous thread**. Colors are used in **interleaved chunks**;
  switching color is a pause, not a tie-off. When a color is resumed, it continues **from
  the pin where it last stopped**. Later chunks lie on top of earlier ones, and the
  algorithm exploits that (top color covers/blends with what's beneath).
- **Preview** of the finished piece that is the same simulation the algorithm optimized,
  shown next to the original crop, before approval. The owner can tweak settings and
  regenerate.
- On approval, produce:
  - A **text file** of instructions.
  - A **build-mode UI** that shows one color chunk at a time, lets the owner step
    through pins, and **saves their place** so they can quit and resume.
- Projects are saved (image, crop, settings, result, build progress) and can be reopened.

## Non-goals (v1)

- Recoloring/posterizing the image to match thread colors (owner pre-edits the image).
- Board shapes other than a circle; uneven pin spacing.
- Modeling which side of a pin the thread wraps around, or pin diameter. Lines run
  pin-center to pin-center.
- Packaging as a double-clickable .app. Launching from a terminal is fine.
- Any cloud/online component. Everything runs locally.

## Anti-goals (would make it a failure even if it "works")

- A preview that looks better (or different) than the real thread would. The preview must
  come from the same physical model the optimizer uses, at real thread width.
- Instructions that are physically impossible: a color jumping to a pin it isn't at, or
  a chunk that doesn't start where that color last stopped.
- Code that is hard for the owner to modify: no front-end build toolchain, clear modules.

## Prior art (researched)

- **Vrellis / most online generators:** greedy B&W. From the current pin, pick the line to
  any other pin covering the most remaining darkness; subtract it; repeat.
- **Callum McDougall's multi-color generator:** splits the image into one demand map per
  thread color, then runs greedy per color, interleaving colors in blocks. Fast, but
  layering is only approximated.
- **Birsak et al. 2018 (computational string art):** global optimization with
  supersampled thread coverage. Highest quality for B&W, but ignores ordering and
  continuity, which are central here.

## Approaches considered

- **A. Per-color demand maps + greedy (McDougall-style).** Fast and proven, but each color
  is solved independently, so "white on top hides black" is only roughly captured.
- **B. Greedy against a simulated layered render (CHOSEN).** Keep a running render of the
  board with every thread composited in order. Each step picks the line that brings the
  render closest to the target image. Models layering directly, and the preview is the
  optimizer's own model. It is slower, which is acceptable.
- **C. Global optimization (Birsak-style).** Dropped: doesn't respect line order or
  one-continuous-thread-per-color.

The owner chose **B** because control and accuracy matter more than compute time.

## Design

### Physical/render model

- Work on a square **simulation grid** covering the circle. Each grid cell represents a
  patch of board about the size the eye blends when viewing from a distance.
  Default: ~1.5–2 mm per cell (e.g. 300–400 cells across a 600 mm board). This is a
  setting ("preview resolution").
- A thread line is rasterized as anti-aliased **coverage** per cell:
  `a = min(1, (thread_width / cell_size) * length_of_line_inside_cell / cell_size)`
  (or an equivalent area-coverage approximation). Nylon thread is treated as opaque.
- Compositing is "over", in order: `cell = cell * (1 - a) + thread_color * a`, in
  **linear RGB**. The canvas starts as the board color (pure black or white, or the
  owner's measured board color later).
- The target is the cropped, adjusted image, resampled to the grid, masked to the circle.

### Error metric

- Per-cell squared distance in a perceptual space (**CIELAB**, or OKLab), summed over the
  circle. An optional per-cell importance weight is a future hook (e.g. face emphasis),
  default uniform.
- Candidate score = change in total error if that line were composited now. Only cells
  under the line change, so scoring is cheap per line.

### Generation loop

```
state: canvas, per-color current pin (or none), line log, total = 0
while total < target_lines:
    choose color for next chunk:
        for each color, estimate the gain of its best next few lines (lookahead)
        from its current pin; pick the color with the best gain per line
    run a chunk: up to chunk_size lines of that color, each step:
        from the color's current pin, score all allowed destination pins
        take the best line; if it doesn't reduce error, end the chunk early
        composite it, log it, move the color's pin, total += 1
    if no color can reduce error: stop early (report it)
```

- **Allowed lines:** destination at least `min_pin_skip` pins away; no exact repeat of
  the same pin pair in the same color (builder may make this a setting).
- **First use of a color:** its starting pin is the start of its best line over all pin
  pairs.
- Line counts per color fall out of the loop (owner requirement: the program decides).
- Show progress and a live, updating preview during generation. Allow cancel.

### Palette

- **Thread inventory:** the owner saves their threads once (name + color swatch/hex) in
  the app. Stored in a local JSON file and editable in the UI.
- **Per project:** owner picks colors from inventory manually, **or** asks for a
  suggestion of k colors (k chosen by owner, e.g. 2–5). The suggester does a greedy
  forward selection over the inventory, scoring each candidate set with a fast low-res,
  low-line-count run of the real generator. Owner can then edit the suggestion.

### Outputs

- **Preview:** a high-resolution render of the line log at true thread width (for zooming
  in), plus the simulation-grid render (the "from a distance" view), side-by-side with the
  target. Stats: lines per color, number of color switches, **estimated thread length per
  color** (sum of chord lengths plus a small allowance per pin wrap).
- **Text file:** header (settings, pin count, board color, palette legend, totals),
  then numbered chunks, e.g.

  ```
  Chunk 1 — Black (lines 1–50, start at pin 2)
  2 > 175 > 26 > 30 > 37 > 29 > 28 > ...
  Chunk 2 — White (lines 51–80, start at pin 17)
  17 > 254 > 29 > 263 > 31 > ...
  Chunk 3 — Black (lines 81–130, continue from pin 112)
  112 > ...
  ```

- **Build mode (UI):** one chunk at a time. Shows the color swatch and name, which pin
  to start from, the pin sequence with the current pin highlighted, large "next pin"
  number, Next/Back controls (keyboard too), and a small circle diagram showing the
  current line. A chunk overview lets the owner jump around. Position **auto-saves** to the
  project, and reopening resumes exactly there.

### Application shape

- **Python 3.11+** backend: FastAPI + uvicorn, numpy, **numba** for the hot loops,
  Pillow and scikit-image (or equivalent) for image handling and color conversion.
- **Front end:** plain HTML/CSS/JavaScript served by the backend, with no build step so the
  owner can edit it directly. Screens: Projects → Setup (upload, circle crop with
  drag/resize, settings, palette) → Generate (progress + live preview) → Review
  (approve or tweak and regenerate) → Build mode.
- Launch with one command (e.g. `python -m stringify`), which opens the browser.
- **Project folder** on disk per piece: source image, `project.json` (crop, settings,
  palette), `result.json` (ordered line log with colors and chunk boundaries),
  `progress.json` (build position), exported `instructions.txt`, preview PNGs.
- The engine is a separate, UI-independent module (callable from a script/CLI) so the
  owner can experiment with the algorithm directly.

## Calls made during design review (not yet confirmed by owner)

- **Target line count is a maximum, not a required total.** Generation stops early if no
  line improves the image, and says so.
- **One result per project.** Regenerating after build progress exists asks for
  confirmation first. Duplicating a project keeps the old result.
- **Crop circle stays inside the image.** The UI keeps the circle within the image
  bounds.
- **Color accuracy depends on swatches.** The preview is only as accurate as the thread
  and board colors entered. The UI can sample a color from a photo of the actual spool.

## Left to the builder

- Exact rasterization/coverage method and grid default, as long as the preview and the
  optimizer use the same model.
- Lookahead depth and color-selection heuristic details; tie-breaking.
- Precomputation and caching strategy for pin-pair line pixels; numba vs. vectorized numpy.
- Default minimum pin skip and chunk size; UI layout and styling.
- Test approach (the engine's continuity/ordering invariants must be tested).
