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

## Settings, in plain language

- **Board diameter** - width of the round board in mm.
- **Pins** - number of pins around the edge. More pins means finer detail but more winding.
- **Board background** - the color of the board behind the thread (white, black, ...). Light areas of the photo are left as bare board when it is white.
- **Thread width** - how thick the thread looks, in mm. Rough guide: T135 / Tex 135 is about 0.41 mm; size 277 / Tex 270 is about 0.58 mm (estimate; measure yours if you can).
- **Total lines** - the *maximum* number of lines. It may stop earlier if more lines would not improve the picture.
- **Lines per color turn** - how many lines of one color are wound before switching to the next color.
- **Minimum pin skip** (under advanced settings) - the smallest jump allowed between pins. Raising it avoids short, boring lines along the edge. 0 = auto.
- **Cell size** (advanced) - resolution of the internal simulation in mm. Smaller is more accurate but slower.
- **Lookahead** (advanced) - how many lines ahead it considers when picking each line. Higher can look better but is slower.
- **Brightness / Contrast / Gamma** (Image adjustments) - adjust the photo before it is turned into thread. Try more contrast for flat photos.

## Where your data lives

In a folder called `Stringify` in your home folder (`~/Stringify`): projects, your color inventory, and progress in Build mode. To use another place, set the `STRINGIFY_HOME` environment variable. Everything stays on your computer.

## The instructions file

Approving a project writes `instructions.txt` (you can also download it from the app). It lists the colors with line counts and rough thread lengths, then the pins to visit, in chunks. Pin 1 is at the top, counting clockwise. Example:

```
Stringify - My Project
Board: 500 mm, 288 pins (pin 1 at top, clockwise), White background
Colors:
  Black (#000000): 840 lines, ~290.0 m
  Red (#CC0000): 840 lines, ~404.7 m
Total: 2000 lines in 34 chunks

Chunk 1 - Red (lines 1-60, start at pin 62)
62 > 224 > 59 > 220 > 56 > ...
Chunk 2 - Black (lines 61-120, start at pin 7)
```

When a color comes back later, the chunk says "continue from" the pin where that thread left off - you do not cut the thread, just carry on.

## How it works

It builds a target image from your crop, then repeatedly picks the single line (between two pins) that most reduces the difference to the target. Every candidate is tried against a simulated render where threads layer over each other like real thread, and the difference is measured in CIELAB color space, which matches how eyes see color. Lines are laid in chunks of one color at a time, and each thread continues from the pin where it last stopped, so you only ever hold one end of each color.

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
- **"Python 3 was not found".** Install Python from python.org, then double-click again.
- **`No module named stringify` when running by hand.** With Python 3.14 on macOS, the editable install's `.pth` file can get the "hidden" flag and Python skips it. That is why the launcher sets `PYTHONPATH` to the `src` folder. Do the same by hand (as above).
- **Port in use.** Stringify uses port 8765. If something else has it, run by hand with `--port 8766`.
- **Setup keeps failing.** Delete the `.venv` folder and double-click again.
