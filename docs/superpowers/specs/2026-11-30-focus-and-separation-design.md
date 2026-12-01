# Detail Focus and Color Separation — Design

Date: 2026-11-30
Status: Approved; built (see Implementation notes)

## Why

The owner is building color portraits and wants (a) more lines and detail on the face/center,
and (b) a second, more hands-on way to generate color plans, like tools they've used before:
reduce the photo to the thread colors, let them choose which thread covers which part of the
picture, plan each color against its own layer, and alternate the colors so they blend. Both
are **additions**: the current "Blend" planner stays the default and is unchanged when the
new controls are off.

## Feature 1 — Detail focus

**What the owner sees.** A dashed "focus" circle on the cropper (drag to move, drag its handle
to resize; it stays inside the board circle), and two sliders:

- **Focus strength** (0–100%, default 0 = off): how much more the planner cares about getting
  things right inside the focus circle. At 100%, cells at the focus centre count 4x, fading
  smoothly to 1x at and beyond the focus edge (Gaussian-like falloff so there is no visible seam).
- **Detail boost** (0–100%, default 0): sharpens fine detail (local contrast / unsharp mask)
  inside the focus area only, before planning. Shown live in the setup previews.

**How it works.** The planner already scores every line with a per-cell weight (currently 1
inside the circle, 0 outside). Focus multiplies that weight; detail boost changes the target
image. Applies to both planners. Stored in the project settings (so the result snapshot,
review images and regenerations stay consistent).

## Feature 3 — Color separation planner

**What the owner sees.** A new "Planner" choice: **Blend (current)** or **Color separation**.
With Color separation:

1. The app reduces the framed photo to a small set of its own main colors (k-means in CIELAB,
   number of photo colors selectable, default = number of threads + 1, max 10).
2. Each photo color is matched to the nearest thread — or to "board" (no thread) — and shown
   as a row: photo swatch → dropdown (any palette thread or Board). The owner can change any
   row. ("These beige wall tones → Board", "this shadow → Black", "skin → Salmon".)
3. A **separation map** preview shows every area painted in the thread it's assigned to, and
   updates as rows change.

**How lines are planned.**

- Each thread gets its own layer: for every cell assigned to that thread, a *desired coverage*
  between 0 and 1 = how far the photo color is from the board toward that thread color (so
  shading inside a region is kept, not flattened to solid).
- Each layer is planned with the classic residual method: pick the line from the thread's
  current pin that covers the most remaining desired coverage (weighted by focus), with a
  penalty for covering cells that don't want that thread; subtract what the line covers; repeat.
- Lines are split between threads in proportion to how much coverage each layer wants, and the
  threads take turns in chunks (Max lines per color turn), interleaved evenly so they blend.
  Each thread is still one continuous string continuing from its last pin.
- Fill density and Total lines work as before (density raises how much coverage is aimed for).

**What stays the same.** The result has the same format, so the review screen, instructions
file and build mode work unchanged. The "Finished piece from a distance" preview is still
rendered with the true layered thread model, so it honestly shows how the real piece will look
(including later threads covering earlier ones), even though this planner doesn't optimise for
that directly.

**Storage.** Settings gain `method` ("blend" | "separate"), `sep_colors` (number of photo
colors) and `sep_assign` (thread index per photo color, -1 = board; empty = automatic). Photo
colors are computed deterministically (seeded, sorted dark→light) so assignments stay valid;
if the count changes, assignments reset to automatic.

## Non-goals (this round)

- Black-and-white planner (later).
- Painting a freehand importance mask; detecting faces automatically.
- Optimising the color-separation plan for occlusion (that's what Blend does).

## Approaches considered

- *Focus:* automatic face detection (extra dependency, wrong for non-faces) vs. a circle the
  owner places — **circle chosen**: simple, works for any photo.
- *Separation targets:* hard posterize (solid regions, loses shading) vs. Floyd–Steinberg
  dithering into threads (noisy at string resolution) vs. **per-region desired coverage
  (chosen)**: keeps shading and gives the owner the photo-color → thread control they asked for.
- *Interleaving:* fixed light→dark order vs. **proportional round-robin (chosen)**: spreads each
  color across the whole build so they blend, matching tools the owner has used.

## Plan of work

1. Detail focus engine + tests; prototype on the owner's photo.
2. Color separation engine + tests; prototype comparison against Blend on the owner's photo.
3. UI: focus circle and sliders; planner choice; photo-color → thread table; separation map.
4. README, review, PR.

## Implementation notes (decided while building)

- **Separation planning changed after prototyping.** The per-thread residual planner described
  above was built and tested on the owner's photo first, and it looked bad: straight lines from
  the rim must cross other areas, and with each layer planned on its own nothing re-covered
  those crossings, so a haze of the big-area thread covered everything. The shipped version
  builds the *separated image* (each area re-drawn as board + its assigned thread, keeping its
  shading) and runs the existing layered Blend optimiser on it, with a per-thread cost for
  covering cells owned by other threads/the board (`sep_strict`, default 30%). Turn order is
  therefore picked by the optimiser's lookahead (still interleaved chunks, continuous threads),
  not the proportional round-robin. The review "as the optimizer sees it" image shows the
  separated image.
- Auto-matching prefers a thread over "Board" on ties, so e.g. Black on a black board owns the
  dark areas and can re-cover stray crossings there.
- Focus: weight = 1 + 3 x strength x (1 - d^2)^2 inside the focus circle; detail boost is an
  unsharp mask (radius ~g/160 cells, amount 1.5 x detail) faded by the same bump.
