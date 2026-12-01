# Stringify

Turns a photo into a plan for multi-color string art: a round board with pins around the edge, and long lines of colored thread wound between them until the picture appears.

## To open Stringify

**Double-click `Stringify.command` in this folder.** The first launch sets things up (about a minute); after that it opens right away. Your browser opens to Stringify. Close the Terminal window to quit.

If it is already running, double-clicking again just opens the browser.

## What it does

You give it a photo, choose a few thread colors, and it works out the exact order of pins to wind each color around. It shows a preview, and when you approve it, gives you a numbered instruction file and a step-by-step Build mode to follow while you wind.

## The workflow

1. **New project.** Pick a photo, give it a name and press **Create project**.
2. **Frame your photo.** Drag and resize the circle over the part of the photo you want on the board.
3. **Board and thread.** Board diameter, pins, thread, and so on (see below). The defaults are a good start.
4. **Thread colors.** Pick colors from your thread inventory, or press **Suggest colors** and let it propose a palette from the photo.
5. **Generate plan.** It takes several seconds to a minute or so. You can cancel any time.
6. **Review.** Look at the preview next to the target. Change settings and generate again until you like it.
7. **Approve.** Saves the final plan and writes the instructions file (**Download instructions (.txt)** then appears).
8. **Start building** (Build mode). Walks you through the winding one pin at a time and remembers where you stopped.

## Coming back later

Each project on the **Your projects** list has buttons to pick up where you were:

- **Open** - the setup screen (photo, settings, colors).
- **Review plan** - the last generated plan, with the preview, thread totals, **Approve** and **Download instructions (.txt)**. If a plan is still being generated, it shows the progress instead.
- **Build** - appears once the plan is approved; starts Build mode.
- **Resume building** - continues Build mode where you stopped. When you have reached the end it reads **Build (done)**.

The same **Review plan** and **Build** buttons are at the top of the setup screen.

## Settings, in plain language

- **Board diameter** - width of the round board in mm.
- **Pins** - number of pins around the edge. More pins means finer detail but more winding.
- **Board background** - the color of the board behind the thread: white or black. Light areas of the photo are left as bare board when it is white (dark areas when it is black).
- **Thread width** - how thick the thread looks, in mm. Rough guide: T135 / Tex 135 is about 0.41 mm; size 277 / Tex 270 is about 0.58 mm (estimate; measure yours if you can).
- **Total lines** - the *maximum* number of lines. It may stop earlier if more lines would not improve the picture.
- **Max lines per color turn** - how the colors take turns, not how many lines each gets. The app winds up to this many lines of one color, then picks whichever color helps the picture most next (it may be the same color, which just continues). It decides each color's total from your photo and never forces a color to reach a count. Smaller = more thread changes but finer layering; larger = fewer pauses.
- **Fill density** (0–100%) - how densely the board gets covered. At 0% the app only adds a line when it makes the picture more accurate, so light areas stay sparse and it may stop before Total lines ("adding more lines wasn't improving the picture"). Raising it gives each line extra credit for covering bare board, so the piece fills in and looks fuller, at a small cost in accuracy. It only rewards covering board where the photo differs from the board, so on a black board the dark areas stay dark. Around 40–60% is a good start; near 100% the colors wash together and details fade. Total lines is still the cap, so raise it too if the plan uses every line. If a plan stops early, the review screen offers **Keep going to N lines**: it continues the same plan up to Total lines (choosing the least harmful line each time) and keeps the auto-stopped version, so you can compare them side by side and click **Use this version instead** on whichever you prefer. Approval, instructions and build mode follow the version in use.
- **Minimum pin skip** (under advanced settings) - the smallest jump allowed between pins. Raising it avoids short, boring lines along the edge. 0 = auto.
- **Cell size** (Advanced) - how big an area the planner blends together, like your eye does from across the room. Keep it at least 3x the thread width: 1.2-2 mm for 0.41 mm thread (1.5 mm is a good default). Smaller is NOT sharper: when one thread nearly fills a cell, the planner cannot make in-between tones and faces come out flat and washed out. The setup screen warns you if it is too small.
- **Lookahead** (advanced) - how many lines ahead it considers when picking each line. Higher can look better but is slower.
- **Brightness / Contrast / Gamma** (Image adjustments) - adjust the photo before it is turned into thread. The photo and a round preview update live as you drag, and "Reset adjustments" puts them back. Try more contrast for flat photos.
- **Detail focus** - spend more lines where it matters, like a face. Raise **Focus strength** (areas inside the dashed blue circle count up to 4x more, fading to normal at its edge) and/or **Detail boost** (sharpens fine detail inside the circle; the round preview shows it). Then drag the dashed circle on the photo onto the face and drag its blue handle to resize. Both at 0% = off.
- **Planner** - **Blend** (default) lets every thread go anywhere and mixes them to match the photo as closely as possible. **Color separation** is the hands-on alternative: the app splits your framed photo into a few main colors (**Photo colors**, 0 = threads + 1) and matches each to a thread or to the bare board. Change any match in the list (e.g. wall -> Board, shadows -> Black, skin -> Salmon); the round picture shows your photo re-drawn in those threads, which is what the plan aims for. **Keep threads in their areas** sets how strongly each thread stays where you put it (30% is a good start). Lines are straight, so they still cross other areas a little. Expect bolder, poster-like color areas instead of Blend's smooth mixing. The % next to each photo color is how much of the picture that color covers, not how many lines it gets. If you give an area a thread that isn't its natural match (say, dark hair -> Yellow), that area is drawn in that thread at a solid strength, keeping its light/dark detail. **Black & white** reads the photo as greys only and auto-stretches it so its darkest part is black and lightest part is white; use Black (+ Grey) on a white board, or White (+ Grey) on a black board. "Suggest colors" only picks neutral threads in this mode, and the setup screen offers a one-click switch to your neutral threads.

## Where your data lives

In a folder called `Stringify` in your home folder (`~/Stringify`): projects, your color inventory, and progress in Build mode. To use another place, set the `STRINGIFY_HOME` environment variable. Everything stays on your computer.

## The instructions file

Approving a project writes `instructions.txt` (you can also download it from the app). It lists the colors with line counts and rough thread lengths, then the pins to visit, in chunks. Pin 1 is at the top, counting clockwise. A (very short) example:

```
Stringify — My Project
Board: 500 mm, 288 pins (pin 1 at top, clockwise), White background
Thread width: 0.41 mm
Colors:
  Black (#000000): 2 lines, ~1.0 m
  Red (#CC0000): 6 lines, ~3.0 m
Total: 8 lines in 3 chunks

Chunk 1 — Red (lines 1–4, start at pin 62)
62 > 224 > 59 > 220 > 56

Chunk 2 — Black (lines 5–6, start at pin 7)
7 > 150 > 9

Chunk 3 — Red (lines 7–8, continue from pin 56)
56 > 200 > 40
```

A real plan has hundreds of lines per color and many chunks. When a color comes back later, the chunk says "continue from" the pin where that thread left off - you do not cut the thread, just carry on. Two chunks in a row are always different colors.

To remove a project, click **Delete** on its card (it asks first; this cannot be undone). Projects live in `~/Stringify/projects/`, one folder each.

Regenerating a plan clears its approval and deletes the old instructions file, so you can never download instructions for a plan that is no longer the current one. Approve again to write a new one.

## How it works

It builds a target image from your crop, then repeatedly picks the single line (between two pins) that most reduces the difference to the target. Every candidate is tried against a simulated render where threads layer over each other like real thread, and the difference is measured in CIELAB color space, which matches how eyes see color. With Color separation, the target is your photo re-drawn in the threads you assigned, and each thread pays an extra cost for crossing areas that belong to other threads. Lines are laid in chunks of one color at a time, and each thread continues from the pin where it last stopped, so you only ever hold one end of each color.

## Running it by hand

```
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
PYTHONPATH=src .venv/bin/python -m stringify
```

Options: `--port 8765`, `--home FOLDER`, `--no-browser`.

Tests: `.venv/bin/pytest`

## Speed

A 2000-line, 3-color piece (288 pins, 500 mm board, 1600x1200 photo) took about 11 seconds on the Mac it was built on (including the first-run warm-up). Timing varies by machine and settings. The test piece used 840 black, 840 red and 320 yellow lines.

## Troubleshooting

- **macOS says the file can't be opened the first time.** Gatekeeper may ask the first time you double-click: right-click `Stringify.command`, choose **Open**, then **Open** again.
- **"Python 3.11 or newer was not found".** Install Python from https://www.python.org/downloads/, then double-click again.
- **`No module named stringify` when running by hand.** With Python 3.14 on macOS, the editable install's `.pth` file can get the "hidden" flag and Python skips it. That is why the launcher sets `PYTHONPATH` to the `src` folder. Do the same by hand (as above).
- **Port in use.** Stringify uses port 8765. If something else has it, run by hand with `--port 8766`.
- **Setup keeps failing.** Delete the `.venv` folder and double-click again.
