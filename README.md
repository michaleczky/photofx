# photofx

A lightweight photo catalog and editor built with Python, tkinter and
Pillow. Only the features you actually use for cataloging and culling
photos — nothing else. Two small applications share one non-destructive
library:

- **photofx** — the thumbnail grid app for browsing and culling
  (`python -m photofx`)
- **photofx.viewer** — the single-photo viewer with crop, rotate, flag and
  delete, usable standalone (`python -m photofx.viewer [folder]`)

## Install

photofx is a Python application: it needs **Python 3.10+** with tkinter,
and installs from the [releases page](https://github.com/michaleczky/photofx/releases).
After installing, two commands are available: `photofx` (the thumbnail
grid) and `photofx-viewer` (the single-photo viewer).

### Windows

Easiest — the installer, no Python needed:

1. Download `photofx-...-setup.exe` from the
   [releases page](https://github.com/michaleczky/photofx/releases)
   and run it. It installs for the current user only: no admin rights,
   no UAC prompt, Start-menu entries for both apps, and an optional
   desktop icon.
2. The last page of the installer offers to launch photofx; or start it
   from the Start menu.

Note: the installer is unsigned, so Windows SmartScreen may warn about
an unknown publisher — choose **More info** and then **Run anyway**.

If you already have Python 3.10+ (from
[python.org](https://www.python.org/downloads/), tkinter included),
you can instead install the wheel with pip:

```powershell
py -m pip install https://github.com/michaleczky/photofx/releases/download/v0.1.1/photofx-0.1.1-py3-none-any.whl
photofx
```

### macOS

1. Install Python from [python.org](https://www.python.org/downloads/) —
   the python.org installer includes tkinter (Homebrew's Python needs an
   extra `brew install python-tk`).
2. In Terminal:

   ```bash
   python3 -m pip install https://github.com/michaleczky/photofx/releases/download/v0.1.1/photofx-0.1.1-py3-none-any.whl
   photofx
   ```

### Linux

tkinter is a distro package, and newer distros block system-wide pip
installs — so install into a virtual environment:

```bash
sudo apt install python3 python3-tk python3-venv      # Debian/Ubuntu
# Fedora: sudo dnf install python3 python3-tkinter
python3 -m venv ~/.venvs/photofx
~/.venvs/photofx/bin/pip install https://github.com/michaleczky/photofx/releases/download/v0.1.1/photofx-0.1.1-py3-none-any.whl
~/.venvs/photofx/bin/photofx
```

The commands above install release v0.1.1 — check the releases page for
newer versions. For development, see
[Install from source](#install-from-source) below.

```
photofx/
├── lib/        # shared code used by both applications
│   ├── catalog.py   # sidecar JSON metadata, folder scan, trash, RAW pairing
│   ├── rawfile.py   # RAW decoding (rawpy/LibRaw), previews, container EXIF
│   ├── render.py    # EXIF/rotate/crop/edit pipeline, thumbnail caches, worker
│   ├── edits.py     # edit sliders: exposure, contrast, WB, saturation, Auto
│   ├── looks.py     # named filter looks (mono, sepia, ...) as per-channel LUTs
│   ├── exif.py      # file and EXIF metadata for the info pane
│   ├── icons.py     # toolbar icons
│   └── ops.py       # shared operations (rotation + crop remap, delete)
├── app/        # the grid application
│   ├── main.py      # the window: folder, filters, selection operations
│   ├── grid.py      # thumbnail grid: layout, events, cell patching
│   ├── selection.py # selection state: click/ctrl/shift/drag semantics
│   ├── thumbs.py    # thumbnail sourcing: cache, background worker, pump
│   ├── cells.py     # painting of one grid cell (badges, captions)
│   ├── filters.py   # named photo filters
│   └── bars.py      # toolbar and status bar
└── viewer/     # the viewer application
    ├── viewer.py    # the window: photo list, actions, event wiring
    ├── view.py      # image canvas: fit/zoom/pan rendering, async RAW develop
    ├── crop.py      # crop state: ratios, draft rect, drag geometry
    ├── enhance.py   # the enhance pane: sectioned sliders, Auto, Reset
    ├── filters.py   # the filters pane: look tiles with live previews
    ├── info.py      # the info pane: file and EXIF metadata rows
    └── bars.py      # the bottom toolbar and the crop toolbar
```

### RAW support (optional)

RAW decoding needs [rawpy](https://github.com/letmaik/rawpy) (LibRaw),
which is not installed by default:

```bash
pip install photofx[raw]     # from a release wheel
# or, from source: pip install rawpy
```

Without it photofx works exactly as before; a folder containing RAW files
shows a one-time warning that those files are hidden and how to enable
them. Supported formats: CR2, CR3, NEF, ARW, DNG, RAF, ORF, RW2, PEF, SRW.

## Features

- **Browse**: scrollable thumbnail grid for a folder (scanned recursively).
- **RAW files** (optional, see above): decoded with LibRaw, with the same
  non-destructive sidecar edits as JPEGs. Thumbnails come from the
  embedded JPEG preview (a half-size demosaic when there is none); the
  viewer develops the full image on a background thread behind a
  "Developing…" placeholder, and rotation reuses the developed pixels
  instead of re-decoding. When a folder holds both `IMG_0001.CR2` and
  `IMG_0001.JPG`, only the RAW is shown — RAW wins, the JPEG is ignored,
  not deleted, and the two never share flags or edits.
- **Multi-select**: click, Ctrl-click to add/remove, Shift-click for ranges,
  Ctrl+A for all. Every operation applies to the whole selection.
- **Rotate**: 90° right per click, stored as metadata, never touching the file.
- **Crop**: interactive crop in the viewer — drag to draw a rect, drag inside
  to move it, drag edges/corners to resize. Rule-of-thirds guides included.
  In crop mode a second toolbar appears above the main one with crop ratios
  (original, 4:3, 16:9, 1:1), an orientation swap, and apply/clear.
- **Enhance** (viewer, `e`): a pane on the right edge with sliders with
  live preview, grouped into Light and Color sections. Light holds
  exposure, shadows (lift dark areas without touching highlights),
  contrast and dehaze (cut rain/fog haze: midtone contrast plus color,
  negative adds haze); Color holds white balance (temp/tint), saturation
  and vibrance (boosts muted colors more than saturated ones, so skin
  tones and already-vivid colors are protected). Auto suggests all of
  these from the image itself (white balance, exposure, contrast,
  shadows, dehaze, vibrance) and replaces the current edit values with
  its suggestions; Reset clears all enhancements. The pane's visibility
  is remembered between sessions. Edits apply to thumbnails too.
- **Info** (viewer, `i`): a pane in the same right-hand column as
  Enhance, shown below it when both are open, with the important facts
  about the current photo: file name, format, dimensions, size,
  modified date, and the camera data from EXIF (camera model, date
  taken, exposure, aperture, ISO, focal length, lens) when present.
  For RAW files the dimensions and exposure fields come from LibRaw,
  which reads every container including CR3. The pane's visibility is
  remembered between sessions.
- **Filters** (viewer, `f`): a pane between Enhance and Info with named
  looks — Mono, Sepia, Noir, Vivid, Fade, Golden, Arctic — each shown as
  a small live preview of the current photo. Hovering a tile previews
  the look on the big image, clicking stores it; the Original tile
  clears it. The look is applied on top of the enhance edits and shows
  in the grid thumbnails too. The pane's visibility is remembered
  between sessions.
- **Export** (`Ctrl+E`): writes the selected photos with every edit baked
  in — crop, rotation, enhance sliders and the filter look, at full
  resolution, EXIF kept (orientation dropped, the pixels are upright) and
  the ICC profile preserved. In the viewer, Export asks for a file
  (JPEG/PNG/TIFF/WebP); in the grid it exports the whole selection to a
  folder as `<stem>-edit.jpg`. Existing files are never overwritten — a
  name collision becomes `-edit-1`, `-edit-2`, ... — and the original and
  its sidecar are never touched. RAW exports carry the standard camera
  EXIF read from the container and are always tagged sRGB (the demosaic
  output); when the container yields no EXIF (e.g. CR3) and `exiftool`
  is on PATH, it backfills the EXIF after the save.
- **Update check**: on startup both apps quietly look for a newer
  GitHub release in the background, never blocking startup. When one
  is found a dialog offers to open the download page in the browser;
  nothing is downloaded or applied automatically.
- **Flag**: pick (★) / reject (✕) / clear.
- **Filter**: picks / rejected / without rejects / unflagged.
- **Delete**: moves photos (and their sidecars) into a `.photofx_trash` folder
  inside the scanned folder. Nothing is destroyed; restore by moving files back.
- **Non-destructive**: originals are *never* modified. Rotation, crop, edits
  and flags live in a JSON sidecar next to each image (`IMG_0001.jpg.json`).
- **Hidden & excluded files**: files whose name starts with `.` are never
  shown. Add your own exclusion regexes to the `exclude` list in the settings
  file (`~/.config/photofx/settings.json`) and photos matching them are hidden
  from the grid, e.g. `{"folder": "...", "exclude": ["^screenshot", "_thumb$"]}`.
- **Fast thumbnails**: rendered in parallel on background threads and cached
  on disk in `.photofx_cache/thumbs` inside the photo folder. Folders you
  have opened once display their thumbnails almost instantly at startup;
  cache entries are keyed by mtime/rotation/crop/edits/filter, so edits
  always re-render.

- **HiDPI displays**: the UI scales with the display DPI (quarter steps,
  1.0 at 96 DPI) — thumbnails, icons, paddings and window sizes grow on
  high-density screens, while text scales through Tk's point sizes.
  Override the detection with the `PHOTOFX_SCALE` environment variable,
  e.g. `PHOTOFX_SCALE=1.5`.

## Install from source

From source (the .venv workflow the launcher scripts use):

```bash
cd photofx
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m photofx
```

Or install it as a package — this also creates the `photofx` and
`photofx-viewer` commands (windowed on Windows, plain scripts elsewhere):

```bash
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/photofx          # the grid app
.venv/bin/photofx-viewer   # the single-photo viewer
```

Packaging is declared in `pyproject.toml` (PEP 621); the version lives
in `photofx/__init__.py` (`__version__`) and is picked up dynamically at
build time. Build a distributable wheel with
`pip wheel --no-deps -w dist .`.

(Or run with any Python ≥ 3.10 that has
`tkinter` and Pillow installed: `python3 -m photofx`.)

### Windowed launchers (.pyw)

- `photofx.pyw` — grid application
- `viewer.pyw [folder]` — viewer application

On Windows these run under pythonw with no console window; on Linux they
are plain executable scripts (double-clickable if you associate `.pyw`
with your Python). If the interpreter that starts them lacks Pillow, they
re-exec themselves with `.venv`'s Python, so desktop launchers work
without any shell setup.

## Usage

1. The app opens your **Pictures** folder by default (the folder picker
   only appears when it doesn't exist). The last folder you open is
   remembered and restored on the next launch; **Open folder...** starts
   the dialog at the current folder.
2. Select photos (click / Ctrl / Shift / Ctrl+A).
3. Use the toolbar, the right-click context menu, or keyboard shortcuts.

### Keyboard shortcuts (main window)

| Key | Action |
| --- | --- |
| `P` / `X` / `U` | pick / reject / clear flag |
| `[` / `]` | rotate left / right |
| `Ctrl+E` | export selection to a folder |
| `Delete` | move selection to `.photofx_trash` |
| arrows | move selection |
| `Ctrl+A` / `Esc` | select all / clear selection |
| double-click | open in viewer |

### Viewer

Run it standalone with `python -m photofx.viewer [folder]` — without an
argument it opens the last used folder, or your Pictures directory on
first launch (a folder picker only appears when neither exists). The
folder shown is remembered for the next launch. Or open it from the grid
app by double-clicking a photo.

- `←`/`→` navigate, `P`/`X`/`U` flag, `[`/`]` rotate, `Ctrl+E` export
(what the canvas shows, baked into a new file), `Delete` delete.
`+`/`-` zoom in/out (also the mouse wheel), `0` fit to window; drag the
image to pan while zoomed in. `E`/`F`/`I` toggle the Enhance / Filters /
Info panes on the right edge. The **Pick**/**Reject** buttons are
toggles: clicking one sets it and clears the other, clicking it again
clears the flag. **Original** shows the uncropped photo.
**Crop** toggles the crop overlay; drag to draw, then **Apply crop**
(or `Enter`). `Esc` leaves crop mode without applying. While cropping, a
toolbar above the main one holds the crop tools: ratio buttons (original,
4:3, 16:9, 1:1 — click the active one again for a free crop),
**Orientation** to flip the ratio between landscape and portrait, and
apply/clear. The chosen ratio constrains the overlay while you drag.

## Sidecar format

```json
{
  "flag": "pick",
  "rotation": 90,
  "crop": [0.1, 0.2, 0.8, 0.9]
}
```

- `flag`: `"pick"`, `"reject"` or `null`
- `rotation`: degrees clockwise (0/90/180/270), applied after the EXIF
  orientation
- `crop`: `[x0, y0, x1, y1]` in fractions of the *rotated* image
- `edits`: nonzero edit sliders, e.g. `{"exposure": 0.5, "temp": 10}`
- `filter`: the name of a filter look, e.g. `"sepia"` (see
  `photofx/lib/looks.py`); absent means no look

Deleting the sidecar file resets the photo to its original state.

## Running the tests

```bash
.venv/bin/pip install -r requirements-dev.txt

.venv/bin/python -m pytest tests/ -m "not gui"   # headless loop (~5 s, 225 tests)
.venv/bin/python -m pytest tests/               # the whole suite (~1 min, 291 tests)
```

Tests are grouped by markers, so you can run just the layer you are
working on:

- `-m "not gui"` — headless unit tests for the shared library only
  (catalog, render, rawfile, ops, edits, looks, exif, export, update, settings).
- `-m gui` — the tkinter tests: `test_app.py` (grid app), `test_viewer.py`
  (viewer app), `test_ui.py` (theme/widgets). These need an X display and
  are skipped automatically when none is available. Window boots are
  expensive, so they are written as chained scenario tests: one window per
  test, then a sequence of user actions with assertions along the way.
- `-m "not slow"` — everything except the subprocess launch smoke tests,
  which sleep a fixed few seconds per boot.
- RAW tests skip when rawpy is missing; with it installed they generate
  synthetic DNG fixtures on the fly (`tests/dngfactory.py`), so no binary
  sample files are checked in. `requirements-dev.txt` includes rawpy, so
  dev and CI runs cover the RAW paths.
- Markers compose: `pytest -m "gui and not slow"`, and every group can
  also be run by file, e.g. `pytest tests/test_viewer.py -k Crop`.
- On Linux, run the gui layer on a virtual display — no windows on your
  desktop, and `-n` parallelism actually pays off (the real display
  server serializes Tk calls):

  ```bash
  sudo apt-get install xvfb            # pytest-xdist is in requirements-dev.txt
  xvfb-run -a .venv/bin/python -m pytest -q -m gui -n 4   # ~15 s
  ```

The suite also runs in GitHub Actions on every push and pull request
(`.github/workflows/tests.yml`): the headless layer directly, the gui
tests under Xvfb — the gui leg takes about 13 s on the runner, the
whole workflow about a minute.

## Icon credits

Toolbar icons in `photofx/icons/` come from IconArchive:

- **wefunction woofunction** set (folder, star, close) — GPL,
  https://www.iconarchive.com/show/woofunction-icons-by-wefunction.html
- **Koloria** set by GraphicRating (prev, next, zoom in, zoom out, trash) —
  free for commercial use,
  https://www.iconarchive.com/show/koloria-icons-by-graphicrating.2.html
- **Farm-Fresh** web icons by FatCow (crop) — free for commercial use,
  https://www.iconarchive.com/show/farm-fresh-icons-by-fatcow.html
- **Oxygen** set by oxygen-icons.org (rotate) — LGPL,
  https://www.iconarchive.com/show/oxygen-icons-by-oxygen-icons.org.html
