"""Playing-state indicator: a little EQ that bobs on a timer. Decorative; the
visualizer is the one that listens to the audio."""

import math
import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gtk, GLib
from .. import palette
from .drawing import rgb, rounded_rect


class EqStrip(Gtk.DrawingArea):
    FRAME_MS = 80

    def __init__(self, n_beads: int = 7, width: int = 68, height: int = 18):
        super().__init__()
        self.n_beads = n_beads
        self.set_size_request(width, height)
        self._phase = 0.0
        self._running = False
        self._timer_id = None
        self.set_draw_func(self._on_draw)
        self.set_visible(False)
        self.connect("destroy", lambda *_: self.set_active(False))

    def set_active(self, active: bool):
        if active == self._running:
            return
        self._running = active
        self.set_visible(active)
        if active and self._timer_id is None:
            self._timer_id = GLib.timeout_add(self.FRAME_MS, self._tick)
        elif not active and self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None
            self._phase = 0.0
            self.queue_draw()

    def _tick(self) -> bool:
        self._phase += 0.35
        self.queue_draw()
        return self._running

    def _on_draw(self, area, cr, width, height, user_data=None):
        # NIGHT: the text color of the active station row this sits on
        colors = palette.load()
        r, g, b = rgb(colors.get('NIGHT', '#232136'))

        n = self.n_beads
        gap = 3.0
        bead_w = (width - gap * (n - 1)) / n

        for i in range(n):
            if self._running:
                level = 0.35 + 0.65 * abs(math.sin(self._phase + i * 0.8))
            else:
                level = 0.12
            bead_h = max(3.0, height * level)
            x = i * (bead_w + gap)
            y = height - bead_h
            cr.set_source_rgba(r, g, b, 0.85)
            rounded_rect(cr, x, y, bead_w, bead_h, 4.0)
            cr.fill()
