"""Image canvas for the viewer: display geometry, zoom and pan.

:class:`ImageView` owns everything about *how* the current photo is shown
on its canvas: the fitted size, the zoom multiplier, the pan offset and the
canvas-space box of the displayed image. It knows nothing about crop
overlays or toolbars; its owner tells it which photo (or sub-rectangle of
a photo) to draw.

RAW photos demosaic on a single worker thread (a large file takes seconds);
the canvas shows a "Developing…" placeholder until the render arrives and
``on_base_loaded`` fires. Everything else loads synchronously.
"""

from __future__ import annotations

import tkinter as tk
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageTk

from photofx.lib import rawfile, ui
from photofx.lib.catalog import Photo
from photofx.lib.edits import apply_edits
from photofx.lib.looks import apply_look
from photofx.lib.render import open_rotated

MARGIN = 30          # px around the image in the viewer
DARK = "#101010"     # window and canvas background
ZOOM_STEP = 1.25     # wheel / key zoom factor per step
ZOOM_MAX = 8.0       # zoom is at least 1.0 (fit to window)
POLL_MS = 40         # async RAW render poll interval


class ImageView:
    """The photo canvas: renders the base image fitted, zoomed and panned.

    ``base`` is the rotated, uncropped render of the current photo;
    ``img_box`` is where it ended up on the canvas, in canvas coordinates.
    """

    def __init__(self, master: tk.Misc, on_base_loaded=None):
        self.master = master
        self.canvas = tk.Canvas(master, bg=DARK, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.base: Image.Image | None = None
        self.base_key: tuple[str, int] | None = None
        self.edits: dict[str, float] = {}    # sliders shown right now
        self.look: str | None = None         # filter look shown right now
        self.disp: ImageTk.PhotoImage | None = None
        self.img_box = (0, 0, 0, 0)
        self.zoom = 1.0            # multiplier on the fit-to-window scale
        self.pan_x = 0             # image offset from centered, in canvas px
        self.pan_y = 0
        # Async RAW loading: one worker demosaics, the UI thread polls
        # _result; _gen invalidates stale work, _loading_key avoids
        # restarting a demosaic already running for this photo, and
        # _failed_key suppresses automatic retries after a failure.
        self.on_base_loaded = on_base_loaded
        self.loading = False
        self._gen = 0
        self._loading_key: tuple[str, int] | None = None
        self._failed_key: tuple[str, int] | None = None
        self._result: tuple[int, Photo, Image.Image | None] | None = None
        self._previous: tuple[Image.Image | None, tuple[str, int] | None] | None = None
        self._pool = ThreadPoolExecutor(max_workers=1)

    # ------------------------------------------------------------- loading
    @property
    def size(self) -> tuple[int, int] | None:
        """Size of the loaded base image, or None before one is loaded."""
        return self.base.size if self.base is not None else None

    def matches(self, photo: Photo) -> bool:
        """True when the loaded base is this photo at this rotation."""
        return (self.base is not None
                and self.base_key == (str(photo.path), photo.rotation))

    def load(self, photo: Photo):
        """(Re)render the photo: rotated, uncropped, full resolution.

        The base stays unedited; edits are applied at display size in
        :meth:`draw`, so moving a slider never re-decodes the file and
        the edit math runs on a small image. RAW files load on the worker
        thread unless the render can be derived from the previous base
        (a rotation-only change), which stays synchronous and fast.
        """
        key = (str(photo.path), photo.rotation)
        if self.loading and self._loading_key == key:
            return                      # this demosaic is already running
        if self._failed_key == key:
            return                      # failed already; retry on explicit action
        self._failed_key = None
        if rawfile.is_raw(photo.path) and not self._derivable(photo):
            self._load_async(photo)
        else:
            self._load_sync(photo)

    def ensure_base(self, photo: Photo) -> Image.Image:
        """The base image right now, loading synchronously when needed.

        Auto enhance needs pixels immediately; a RAW may block here for a
        demosaic — an explicit user action, not a navigation path.
        """
        if not self.matches(photo):
            self._load_sync(photo)
        return self.base

    def _derivable(self, photo: Photo) -> bool:
        """True when the base can come from rotating the previous render."""
        base, key = self._base_and_key()
        return base is not None and key is not None and key[0] == str(photo.path)

    def _base_and_key(self):
        if self.base is not None:
            return self.base, self.base_key
        return self._previous if self._previous is not None else (None, None)

    def _render_base(self, photo: Photo) -> Image.Image:
        base, key = self._base_and_key()
        if base is not None and key is not None and key[0] == str(photo.path):
            delta = photo.rotation - key[1]
            if delta:
                return base.rotate(-delta, expand=True)
            return base
        return open_rotated(photo)

    def _load_sync(self, photo: Photo):
        self._gen += 1                  # cancels any pending async load
        self.loading = False
        self._loading_key = None
        self.base = self._render_base(photo)
        self._finish_load(photo)

    def _finish_load(self, photo: Photo):
        self.base_key = (str(photo.path), photo.rotation)
        self.edits = dict(photo.edits)
        self.look = photo.filter
        self._previous = None

    def _load_async(self, photo: Photo):
        self._gen += 1
        gen = self._gen
        self.base = None
        self.base_key = None
        self.loading = True
        self._loading_key = (str(photo.path), photo.rotation)
        self.edits = dict(photo.edits)
        self.look = photo.filter
        self._pool.submit(self._work, photo, gen)
        self.canvas.after(POLL_MS, self._poll, gen)

    def _work(self, photo: Photo, gen: int):
        if gen != self._gen:
            return                      # superseded before the demosaic started
        try:
            img = self._render_base(photo)
        except Exception:
            img = None
        self._result = (gen, photo, img)

    def _poll(self, gen: int):
        if gen != self._gen:
            return
        try:
            if not self.canvas.winfo_exists():
                return
            result = self._result
            if result is None or result[0] != gen:
                self.canvas.after(POLL_MS, self._poll, gen)   # still developing
                return
            self._result = None
        except tk.TclError:
            return
        self.loading = False
        self._loading_key = None
        _, photo, img = result
        if img is None:
            # Failed develop: remember it so redraws don't retry forever,
            # and don't fire the callback (it would schedule another show).
            self.base = None
            self.base_key = None
            self._failed_key = (str(photo.path), photo.rotation)
            try:
                self.canvas.create_text(
                    max(self.canvas.winfo_width(), 100) // 2,
                    max(self.canvas.winfo_height(), 100) // 2,
                    text=f"Could not develop {photo.name}", fill="#888")
            except tk.TclError:
                pass
            return
        self.base = img
        self._finish_load(photo)
        if self.on_base_loaded is not None:
            self.on_base_loaded()

    def invalidate(self):
        """Drop the cached render so the next draw reloads the photo.

        The previous base is kept internally: a rotation-only change can
        then be derived by rotating pixels instead of re-decoding (a RAW
        demosaic costs seconds). Any pending async load is cancelled, and
        a previously failed develop may be retried once.
        """
        self._gen += 1
        self.loading = False
        self._loading_key = None
        self._failed_key = None
        self._previous = (self.base, self.base_key)
        self.base = None
        self.base_key = None

    def close(self):
        """Stop the worker thread; call when the window is destroyed."""
        self._gen += 1
        self._pool.shutdown(wait=False, cancel_futures=True)

    # -------------------------------------------------------------- drawing
    def clear(self):
        self.canvas.delete("all")

    def show_empty(self):
        self.canvas.create_text(ui.px(200), ui.px(200), text="No photo", fill="#888")

    def draw(self, sub_rect: tuple[float, float, float, float] | None = None):
        """Render the base — or a sub-rectangle of it — fitted to the canvas.

        ``sub_rect`` is [x0, y0, x1, y1] in fractions of the base image,
        used to show the applied crop. Zoom and pan stay in effect; the
        position is clamped so a panned image stays reachable.
        """
        if self.base is None:
            if self.loading:
                self.canvas.create_text(
                    max(self.canvas.winfo_width(), 100) // 2,
                    max(self.canvas.winfo_height(), 100) // 2,
                    text="Developing…", fill="#888")
            return
        cw = max(self.canvas.winfo_width(), 100)
        ch = max(self.canvas.winfo_height(), 100)
        m = ui.px(MARGIN)
        avail_w, avail_h = cw - 2 * m, ch - 2 * m
        bw, bh = self.base.size
        disp_img = self.base
        if sub_rect is not None:
            x0, y0, x1, y1 = sub_rect
            disp_img = self.base.crop(
                (int(x0 * bw), int(y0 * bh), int(x1 * bw), int(y1 * bh)))
        scale = min(avail_w / disp_img.width, avail_h / disp_img.height) * self.zoom
        dw = max(1, int(disp_img.width * scale))
        dh = max(1, int(disp_img.height * scale))

        # centered position plus pan, clamped so the image stays reachable
        ox = (cw - dw) // 2 + self.pan_x
        oy = (ch - dh) // 2 + self.pan_y
        if dw > cw:
            ox = min(0, max(cw - dw, ox))
        else:
            self.pan_x = 0
            ox = (cw - dw) // 2
        if dh > ch:
            oy = min(0, max(ch - dh, oy))
        else:
            self.pan_y = 0
            oy = (ch - dh) // 2
        self.img_box = (ox, oy, ox + dw, oy + dh)

        disp_img = disp_img.resize((dw, dh), Image.LANCZOS)
        disp_img = apply_edits(disp_img, self.edits)
        disp_img = apply_look(disp_img, self.look)
        self.disp = ImageTk.PhotoImage(disp_img)
        self.canvas.create_image(ox, oy, image=self.disp, anchor="nw")

    # ----------------------------------------------------------------- zoom
    def zoom_by(self, factor: float, cx: int | None = None,
                cy: int | None = None) -> bool:
        """Zoom by ``factor``, keeping the (cx, cy) canvas point stationary.

        Returns True when the zoom changed (it is clamped to
        [1.0, ZOOM_MAX]).
        """
        new_zoom = max(1.0, min(ZOOM_MAX, self.zoom * factor))
        if new_zoom == self.zoom:
            return False
        if cx is not None:      # keep the point under the cursor stationary
            ox, oy, ox2, oy2 = self.img_box
            dw, dh = ox2 - ox, oy2 - oy
            cw = max(self.canvas.winfo_width(), 100)
            ch = max(self.canvas.winfo_height(), 100)
            ratio = new_zoom / self.zoom
            rx = (cx - ox) / dw if dw else 0.5
            ry = (cy - oy) / dh if dh else 0.5
            self.pan_x = cx - rx * dw * ratio - (cw - dw * ratio) / 2
            self.pan_y = cy - ry * dh * ratio - (ch - dh * ratio) / 2
        self.zoom = new_zoom
        return True

    def zoom_reset(self):
        """Back to fit-to-window, centered."""
        self.zoom = 1.0
        self.pan_x = self.pan_y = 0

    def pan_by(self, dx: int, dy: int):
        """Shift the displayed image by (dx, dy), clamped to reachable edges."""
        ox, oy, ox2, oy2 = self.img_box
        dw, dh = ox2 - ox, oy2 - oy
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        nx = ox + dx
        ny = oy + dy
        if dw > cw:
            nx = min(0, max(cw - dw, nx))
        else:
            nx = (cw - dw) // 2
        if dh > ch:
            ny = min(0, max(ch - dh, ny))
        else:
            ny = (ch - dh) // 2
        if nx == ox and ny == oy:
            return
        self.canvas.move("all", nx - ox, ny - oy)
        self.img_box = (nx, ny, nx + dw, ny + dh)
        self.pan_x += nx - ox
        self.pan_y += ny - oy

    def rel(self, event) -> tuple[float, float]:
        """Event position as fractions of the displayed image."""
        ox, oy, ox2, oy2 = self.img_box
        dw = ox2 - ox
        dh = oy2 - oy
        x = (self.canvas.canvasx(event.x) - ox) / dw
        y = (self.canvas.canvasy(event.y) - oy) / dh
        return x, y
