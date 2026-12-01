"""Visualizer pane: spectrum bars, mirrored bars, waveform or radial, drawn
from the AudioTap. The settings strip (right-click or the gear) changes the
look; the canvas itself takes scroll for gain, double-click and F for
fullscreen, M for the next mode. Capture runs only while the pane is mapped."""

import json
import math
from pathlib import Path

import cairo
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk

from .. import XDG_STATE, palette
from ..audio_tap import AudioTap
from .spectrum import Smoother, band_levels

SETTINGS_PATH = XDG_STATE / "sqlch-gui" / "visualizer.json"

MODES = (("bars", "Bars"), ("mirror", "Mirror"), ("wave", "Wave"), ("radial", "Radial"),
         ("classic", "Classic"), ("scope", "Scope"))
WAVE_MODES = ("wave", "scope")
LCD_MODES = ("classic", "scope")
COLORS = (("dusk", "Dusk"), ("classic", "Classic"), ("MOON", "Moon"), ("SUN", "Sun"),
          ("FLARE", "Flare"), ("SPOT", "Spot"))
DUSK_STOPS = ("MOON", "SUN", "FLARE")
# Winamp's stock analyzer ramp, bottom to top. Deliberately not the palette:
# it's the one color choice that is meant to look like 1998.
CLASSIC_STOPS = ("#29ce10", "#7bd610", "#d6b521", "#de8c18", "#ef3110")
CLASSIC_LCD, CLASSIC_DOT, CLASSIC_PEAK = "#000000", "#1c1c24", "#c6c6d6"
FFT_SIZE = 2048
WAVE_SIZE = 1024

DEFAULTS = {"mode": "bars", "bars": 48, "gain": 0, "smoothing": 0.7,
            "peaks": True, "color": "dusk"}
LIMITS = {"bars": (8, 128), "gain": (-12, 24), "smoothing": (0.0, 0.95)}


def load_settings(path: Path = SETTINGS_PATH) -> dict:
    s = dict(DEFAULTS)
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return s
    if not isinstance(raw, dict):
        return s
    if raw.get("mode") in dict(MODES):
        s["mode"] = raw["mode"]
    if raw.get("color") in dict(COLORS):
        s["color"] = raw["color"]
    if isinstance(raw.get("peaks"), bool):
        s["peaks"] = raw["peaks"]
    for key, (lo, hi) in LIMITS.items():
        v = raw.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = min(hi, max(lo, v))
            s[key] = int(v) if isinstance(DEFAULTS[key], int) else float(v)
    return s


def save_settings(s: dict, path: Path = SETTINGS_PATH) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(s))
    tmp.replace(path)


def _rgb(hex_val: str) -> tuple[float, float, float]:
    h = hex_val.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


class VisualizerPane(Gtk.Box):
    def __init__(self, tap=None, settings_path: Path = SETTINGS_PATH):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add_css_class("vis-pane")
        self.set_vexpand(True)
        self._path = settings_path
        self.settings = load_settings(settings_path)
        self.tap = tap or AudioTap()
        self.smoother = Smoother(self.settings["bars"], self.settings["smoothing"])
        self._tick_id = None
        self._colors = None
        self._lcd_key = None
        self._lcd_pattern = None

        self.canvas = Gtk.DrawingArea()
        self.canvas.add_css_class("vis-canvas")
        self.canvas.set_vexpand(True)
        self.canvas.set_hexpand(True)
        self.canvas.set_content_height(160)
        self.canvas.set_focusable(True)
        self.canvas.set_draw_func(self._draw)
        self.canvas.set_tooltip_text(
            "Scroll: gain · Double-click / F: fullscreen · M: mode · Right-click: settings")
        self.append(self.canvas)

        self.status = Gtk.Label(xalign=0.5)
        self.status.add_css_class("meta-genre")
        self.status.set_visible(False)
        self.append(self.status)

        self.settings_btn = Gtk.ToggleButton(icon_name="emblem-system-symbolic")
        self.settings_btn.add_css_class("dock-close")
        self.settings_btn.set_tooltip_text("Visualizer settings")
        self.revealer = Gtk.Revealer()
        self.revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self.revealer.set_child(self._build_settings())
        self.settings_btn.connect(
            "toggled", lambda b: self.revealer.set_reveal_child(b.get_active()))
        self.append(self.revealer)

        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self._on_scroll)
        self.canvas.add_controller(scroll)

        click = Gtk.GestureClick.new()
        click.set_button(0)
        click.connect("pressed", self._on_click)
        self.canvas.add_controller(click)

        keys = Gtk.EventControllerKey.new()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

        self.connect("map", lambda _w: self.on_shown())
        self.connect("unmap", lambda _w: self.on_hidden())

    # --- header integration (DockedWindow puts these in its handle) ---

    def header_widgets(self):
        return (self.settings_btn,)

    def on_view(self, view):
        # The usage hint would sit over the picture when expanded.
        self.canvas.set_has_tooltip(view == "normal")

    # --- settings strip ---

    def _build_settings(self):
        grid = Gtk.Grid(column_spacing=8, row_spacing=4)
        grid.add_css_class("vis-settings")

        def row(i, label, widget):
            lbl = Gtk.Label(label=label, xalign=0.0)
            lbl.add_css_class("vis-label")
            grid.attach(lbl, 0, i, 1, 1)
            widget.set_hexpand(True)
            grid.attach(widget, 1, i, 1, 1)

        self.mode_dd = Gtk.DropDown.new_from_strings([label for _k, label in MODES])
        self.mode_dd.set_selected([k for k, _l in MODES].index(self.settings["mode"]))
        self.mode_dd.connect("notify::selected", lambda d, _p: self.set_setting(
            "mode", MODES[d.get_selected()][0]))
        row(0, "MODE", self.mode_dd)

        self.color_dd = Gtk.DropDown.new_from_strings([label for _k, label in COLORS])
        self.color_dd.set_selected([k for k, _l in COLORS].index(self.settings["color"]))
        self.color_dd.connect("notify::selected", lambda d, _p: self.set_setting(
            "color", COLORS[d.get_selected()][0]))
        row(1, "COLOR", self.color_dd)

        self.bars_scale = self._scale("bars", 1, 0)
        row(2, "BARS", self.bars_scale)
        self.gain_scale = self._scale("gain", 1, 0)
        row(3, "GAIN", self.gain_scale)
        self.smooth_scale = self._scale("smoothing", 0.05, 2)
        row(4, "EASE", self.smooth_scale)

        self.peaks_sw = Gtk.Switch(active=self.settings["peaks"], halign=Gtk.Align.START)
        self.peaks_sw.connect("notify::active", lambda s, _p: self.set_setting(
            "peaks", s.get_active()))
        row(5, "PEAKS", self.peaks_sw)
        return grid

    def _scale(self, key, step, digits):
        lo, hi = LIMITS[key]
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
        scale.set_digits(digits)
        scale.set_draw_value(True)
        scale.set_value_pos(Gtk.PositionType.RIGHT)
        scale.set_value(self.settings[key])
        conv = int if isinstance(DEFAULTS[key], int) else float
        scale.connect("value-changed",
                      lambda s: self.set_setting(key, conv(round(s.get_value(), digits))))
        return scale

    def set_setting(self, key, value):
        if self.settings.get(key) == value:
            return
        self.settings[key] = value
        if key == "bars":
            self.smoother.resize(value)
        elif key == "smoothing":
            self.smoother.smoothing = value
        save_settings(self.settings, self._path)
        self.canvas.queue_draw()

    def _sync_controls(self):
        self.mode_dd.set_selected([k for k, _l in MODES].index(self.settings["mode"]))
        self.gain_scale.set_value(self.settings["gain"])

    def next_mode(self):
        keys = [k for k, _l in MODES]
        self.set_setting("mode", keys[(keys.index(self.settings["mode"]) + 1) % len(keys)])
        self._sync_controls()

    def nudge_gain(self, delta):
        lo, hi = LIMITS["gain"]
        self.set_setting("gain", int(min(hi, max(lo, self.settings["gain"] + delta))))
        self._sync_controls()

    # --- input ---

    def _window_call(self, method, *args):
        root = self.get_root()
        fn = getattr(root, method, None)
        if fn is not None:
            fn(*args)

    def _on_scroll(self, _c, _dx, dy):
        self.nudge_gain(-1 if dy > 0 else 1)
        return True

    def _on_click(self, gesture, n_press, _x, _y):
        self.canvas.grab_focus()
        button = gesture.get_current_button()
        if button == Gdk.BUTTON_SECONDARY:
            self.settings_btn.set_active(not self.settings_btn.get_active())
        elif button == Gdk.BUTTON_PRIMARY and n_press == 2:
            self._window_call("toggle_view", "full")

    def _on_key(self, _c, keyval, _code, _state):
        name = Gdk.keyval_name(keyval) or ""
        if name in ("f", "F"):
            self._window_call("toggle_view", "full")
        elif name in ("m", "M"):
            self.next_mode()
        elif name == "Up":
            self.nudge_gain(1)
        elif name == "Down":
            self.nudge_gain(-1)
        elif name in ("s", "S"):
            self.settings_btn.set_active(not self.settings_btn.get_active())
        else:
            return False
        return True

    # --- lifecycle ---

    def on_shown(self):
        if self._tick_id is not None:
            return
        self._colors = None
        self.tap.start()
        if self.tap.error:
            self._show_status(self.tap.error)
        self._tick_id = self.canvas.add_tick_callback(self._tick)

    def on_hidden(self):
        if self._tick_id is not None:
            self.canvas.remove_tick_callback(self._tick_id)
            self._tick_id = None
        self.tap.stop()
        self.smoother.resize(self.settings["bars"])

    def _show_status(self, text):
        self.status.set_text(text)
        self.status.set_visible(bool(text))

    def _tick(self, _w, _clock):
        if (self.tap.error or "") != self.status.get_text():
            self._show_status(self.tap.error or "")
        if self.settings["mode"] not in WAVE_MODES:
            levels = band_levels(self.tap.latest(FFT_SIZE), self.tap.rate,
                                 self.settings["bars"], self.settings["gain"])
            self.smoother.update(levels)
            if self.smoother.quiet() and not levels.any():
                return True   # silence: nothing moved, skip the redraw
        self.canvas.queue_draw()
        return True

    # --- drawing ---

    def _palette(self):
        if self._colors is None:
            self._colors = palette.load()
        return self._colors

    def _stops(self):
        """Hex colors low to high for the chosen color; one entry = solid."""
        key = self.settings["color"]
        colors = self._palette()
        if key == "classic":
            return CLASSIC_STOPS
        if key == "dusk":
            return tuple(colors.get(k, "#9ccfd8") for k in DUSK_STOPS)
        return (colors.get(key, "#9ccfd8"),)

    def _source(self, cr, height, top=0.0, mirrored=False):
        """Color ramp from `height` (low) up to `top`; mirrored runs low at
        the middle out to high at both edges, for the scope."""
        stops = self._stops()
        if len(stops) == 1:
            cr.set_source_rgb(*_rgb(stops[0]))
            return
        grad = cairo.LinearGradient(0, height, 0, top)
        last = len(stops) - 1
        for i, hexv in enumerate(stops):
            if mirrored:
                grad.add_color_stop_rgb(0.5 + 0.5 * i / last, *_rgb(hexv))
                grad.add_color_stop_rgb(0.5 - 0.5 * i / last, *_rgb(hexv))
            else:
                grad.add_color_stop_rgb(i / last, *_rgb(hexv))
        cr.set_source(grad)

    def _peak_rgb(self):
        if self.settings["color"] == "classic":
            return _rgb(CLASSIC_PEAK)
        return _rgb(self._palette().get("LIGHT", "#e0def4"))

    def _lcd(self, cr, width, height):
        """The dark dot-grid screen the classic modes sit on."""
        if self.settings["color"] == "classic":
            bg, dot = _rgb(CLASSIC_LCD), _rgb(CLASSIC_DOT)
        else:
            colors = self._palette()
            bg, dot = _rgb(colors.get("UMBRA", "#0f0e17")), _rgb(colors.get("FADE", "#393552"))
        key = (bg, dot)
        if self._lcd_key != key:
            tile = cairo.ImageSurface(cairo.FORMAT_RGB24, 3, 3)
            tc = cairo.Context(tile)
            tc.set_source_rgb(*bg)
            tc.paint()
            tc.set_source_rgb(*dot)
            tc.rectangle(1, 1, 1, 1)
            tc.fill()
            self._lcd_pattern = cairo.SurfacePattern(tile)
            self._lcd_pattern.set_extend(cairo.EXTEND_REPEAT)
            self._lcd_key = key
        r = min(8.0, width / 8, height / 8)
        cr.new_sub_path()
        cr.arc(width - r, r, r, -math.pi / 2, 0)
        cr.arc(width - r, height - r, r, 0, math.pi / 2)
        cr.arc(r, height - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.set_source(self._lcd_pattern)
        cr.fill_preserve()
        cr.clip()

    def _draw(self, _area, cr, width, height):
        mode = self.settings["mode"]
        if mode in LCD_MODES:
            self._lcd(cr, width, height)
            pad = max(3.0, min(width, height) * 0.03)
            cr.translate(pad, pad)
            width, height = width - 2 * pad, height - 2 * pad
        if mode == "wave":
            self._draw_wave(cr, width, height)
        elif mode == "scope":
            self._draw_wave(cr, width, height, mirrored=True)
        elif mode == "classic":
            self._draw_classic(cr, width, height)
        elif mode == "radial":
            self._draw_radial(cr, width, height)
        else:
            self._draw_bars(cr, width, height, mirror=mode == "mirror")

    def _draw_bars(self, cr, width, height, mirror):
        levels, peaks = self.smoother.levels, self.smoother.peaks
        n = len(levels)
        if n == 0:
            return
        gap = max(1.0, width / n * 0.22)
        bw = (width - gap * (n - 1)) / n
        mid = height / 2
        self._source(cr, height)
        for i, lv in enumerate(levels):
            x = i * (bw + gap)
            if mirror:
                h = max(1.0, lv * mid)
                cr.rectangle(x, mid - h, bw, 2 * h)
            else:
                h = max(1.0, lv * height)
                cr.rectangle(x, height - h, bw, h)
        cr.fill()
        if not self.settings["peaks"]:
            return
        cap = max(1.5, min(3.0, height / 80))
        cr.set_source_rgb(*self._peak_rgb())
        for i, pk in enumerate(peaks):
            if pk <= 0.01:
                continue
            x = i * (bw + gap)
            if mirror:
                cr.rectangle(x, mid - pk * mid - cap, bw, cap)
                cr.rectangle(x, mid + pk * mid, bw, cap)
            else:
                cr.rectangle(x, height - pk * height - cap, bw, cap)
        cr.fill()

    def _draw_classic(self, cr, width, height):
        """Segmented LED bars: the ramp is fixed to the screen, so a bar's
        top segment shows how loud it is; peak caps hang, then fall."""
        levels, peaks = self.smoother.levels, self.smoother.peaks
        n = len(levels)
        if n == 0 or width <= 0 or height <= 0:
            return
        gap = max(1.0, width / n * 0.18)
        bw = (width - gap * (n - 1)) / n
        segs = int(max(8, min(48, height // 6)))
        pitch = height / segs
        seg_h = max(1.0, pitch * 0.72)
        for i, lv in enumerate(levels):
            x = i * (bw + gap)
            for k in range(int(round(lv * segs))):
                cr.rectangle(x, height - (k + 1) * pitch + (pitch - seg_h), bw, seg_h)
        self._source(cr, height)
        cr.fill()
        if not self.settings["peaks"]:
            return
        cr.set_source_rgb(*self._peak_rgb())
        cap = max(1.0, seg_h * 0.5)
        for i, pk in enumerate(peaks):
            if pk <= 0.01:
                continue
            k = min(segs - 1, int(pk * segs))
            cr.rectangle(i * (bw + gap), height - (k + 1) * pitch + (pitch - seg_h), bw, cap)
        cr.fill()

    def _draw_wave(self, cr, width, height, mirrored=False):
        samples = self.tap.latest(WAVE_SIZE)
        k = 10 ** (self.settings["gain"] / 20.0)
        mid = height / 2
        step = width / max(1, len(samples) - 1)
        if mirrored:
            # Faint center line, like the scope's resting trace.
            cr.set_source_rgba(*self._peak_rgb(), 0.15)
            cr.set_line_width(1.0)
            cr.move_to(0, mid)
            cr.line_to(width, mid)
            cr.stroke()
        cr.set_line_width(max(1.5, height / 120))
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        for i, s in enumerate(samples):
            y = mid - max(-1.0, min(1.0, float(s) * k)) * mid * 0.95
            if i == 0:
                cr.move_to(0, y)
            else:
                cr.line_to(i * step, y)
        self._source(cr, height, mirrored=mirrored)
        cr.stroke()

    def _draw_radial(self, cr, width, height):
        levels, peaks = self.smoother.levels, self.smoother.peaks
        n = len(levels)
        if n == 0:
            return
        cx, cy = width / 2, height / 2
        r0 = min(width, height) * 0.18
        span = min(width, height) / 2 - r0 - 4
        cr.set_line_width(max(1.5, 2 * math.pi * r0 / n * 0.6))
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        self._source(cr, height)
        # Mirrored around the vertical axis so lows sit at the top.
        for i, lv in enumerate(levels):
            for sign in (1, -1):
                a = -math.pi / 2 + sign * (i + 0.5) / n * math.pi
                r1 = r0 + max(1.0, lv * span)
                cr.move_to(cx + r0 * math.cos(a), cy + r0 * math.sin(a))
                cr.line_to(cx + r1 * math.cos(a), cy + r1 * math.sin(a))
        cr.stroke()
        if self.settings["peaks"]:
            cr.set_source_rgb(*self._peak_rgb())
            for i, pk in enumerate(peaks):
                if pk <= 0.01:
                    continue
                for sign in (1, -1):
                    a = -math.pi / 2 + sign * (i + 0.5) / n * math.pi
                    r = r0 + pk * span + 3
                    cr.arc(cx + r * math.cos(a), cy + r * math.sin(a), 1.5, 0, 2 * math.pi)
                    cr.fill()

    def reload_palette(self):
        self._colors = None
        self.canvas.queue_draw()
