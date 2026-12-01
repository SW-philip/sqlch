"""One docked window: a transparent output-sized overlay holding an
OverlayCard (see overlay_card.py for why the surface never moves).

An expandable window can also be maximized (the card fills the overlay, which
stays inside other panels' exclusive zones) or fullscreen (the overlay also
covers those zones and the header auto-hides). Both move to the OVERLAY
layer. The
DockManager owns the view; the window only applies it."""

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Gtk4LayerShell', '1.0')
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell

from .dock import Rect
from .overlay_card import OverlayCard, grip

PANEL_WIDTH = 320
FADE_MS = 160
HEADER_HIDE_MS = 2200
VIEWS = ("normal", "max", "full")


class DockedWindow(Gtk.Window):
    def __init__(self, manager, name: str, title: str, panel: Gtk.Widget = None,
                 expandable: bool = False, scroll: bool = True):
        super().__init__()
        self.manager = manager
        self.name = name
        self._fade_id = None
        self._hide_id = 0
        self.panel = None
        self._pointer = None
        self.view = "normal"
        self.expandable = expandable

        self.set_title(f"sqlch-gui {name}")
        self.set_decorated(False)
        self.add_css_class("dock-overlay")
        Gtk4LayerShell.init_for_window(self)
        Gtk4LayerShell.set_layer(self, Gtk4LayerShell.Layer.TOP)
        Gtk4LayerShell.set_namespace(self, f"sqlch-gui-{name}")
        for edge in (Gtk4LayerShell.Edge.TOP, Gtk4LayerShell.Edge.LEFT,
                     Gtk4LayerShell.Edge.RIGHT, Gtk4LayerShell.Edge.BOTTOM):
            Gtk4LayerShell.set_anchor(self, edge, True)
        # 0 (not -1): laid out inside other panels' exclusive zones, the same
        # origin Now Playing's margins are measured from.
        Gtk4LayerShell.set_exclusive_zone(self, 0)
        Gtk4LayerShell.set_keyboard_mode(self, Gtk4LayerShell.KeyboardMode.ON_DEMAND)

        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.card.add_css_class("popup-window")

        self.handle = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.handle.add_css_class("dock-handle")
        lbl = Gtk.Label(label=title, xalign=0.0, hexpand=True)
        lbl.add_css_class("dock-title")
        self.close_btn = Gtk.Button(icon_name="window-close-symbolic")
        self.close_btn.add_css_class("dock-close")
        self.close_btn.connect("clicked", lambda _b: manager.toggle(name))
        self.handle.append(lbl)
        self.handle.append(grip())
        # Panel-supplied buttons go here, before the window buttons.
        self._extras = Gtk.Box(spacing=2)
        self.handle.append(self._extras)
        buttons = [self.close_btn]
        if expandable:
            self.max_btn = Gtk.Button(icon_name="window-maximize-symbolic")
            self.max_btn.set_tooltip_text("Maximize (double-click the title)")
            self.max_btn.connect("clicked", lambda _b: self.toggle_view("max"))
            self.full_btn = Gtk.Button(icon_name="view-fullscreen-symbolic")
            self.full_btn.set_tooltip_text("Fullscreen (F11, Esc to leave)")
            self.full_btn.connect("clicked", lambda _b: self.toggle_view("full"))
            for b in (self.max_btn, self.full_btn):
                b.add_css_class("dock-close")
                self.handle.append(b)
            buttons += [self.max_btn, self.full_btn]
        self.handle.append(self.close_btn)
        self.card.append(self.handle)

        if scroll:
            self._body = Gtk.ScrolledWindow()
            self._body.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        else:
            self._body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._body.set_vexpand(True)
        if panel is not None:
            self.set_panel(panel)
        self.card.append(self._body)

        self.overlay = OverlayCard(
            self, self.card, self.handle,
            on_drag=lambda r: manager.magnet_for(name, r),
            on_drop=lambda r: manager.commit_drag(name, r),
            on_drag_start=lambda: manager.drag_started(name),
            on_double_click=(lambda: self.toggle_view("max")) if expandable else None,
            exclude=tuple(buttons) + (self._extras,))
        self.overlay.rect = Rect(0, 0, PANEL_WIDTH, 0)

        if expandable:
            keys = Gtk.EventControllerKey.new()
            keys.connect("key-pressed", self._on_key)
            self.add_controller(keys)
            motion = Gtk.EventControllerMotion.new()
            motion.connect("motion", self._on_motion)
            self.card.add_controller(motion)

    def set_panel(self, panel):
        self.panel = panel
        if isinstance(self._body, Gtk.ScrolledWindow):
            self._body.set_child(panel)
        else:
            self._body.append(panel)
        for w in getattr(panel, "header_widgets", lambda: ())():
            self._extras.append(w)

    @property
    def rect(self) -> Rect:
        return self.overlay.rect

    def place(self, rect: Rect):
        self.overlay.place(rect)

    def flash(self):
        self.overlay.flash()

    # --- views ---

    def toggle_view(self, view: str):
        if self.expandable:
            self.manager.set_view(self.name, "normal" if self.view == view else view)

    def apply_view(self, view: str):
        """Layer, exclusive zone, keyboard and chrome for a view; the manager
        places the card afterwards."""
        self.view = view
        full = view == "full"
        # OVERLAY stacks an expanded window above Now Playing (both TOP
        # otherwise); remapping to restack would recreate the layer surface.
        Gtk4LayerShell.set_layer(
            self, Gtk4LayerShell.Layer.TOP if view == "normal" else Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_exclusive_zone(self, -1 if full else 0)
        # Exclusive while fullscreen, so Esc works without a click first.
        Gtk4LayerShell.set_keyboard_mode(
            self, Gtk4LayerShell.KeyboardMode.EXCLUSIVE if full
            else Gtk4LayerShell.KeyboardMode.ON_DEMAND)
        for cls, on in (("dock-max", view == "max"), ("dock-full", full)):
            if on:
                self.card.add_css_class(cls)
            else:
                self.card.remove_css_class(cls)
        if self.expandable:
            self.max_btn.set_icon_name(
                "window-restore-symbolic" if view == "max" else "window-maximize-symbolic")
            self.full_btn.set_icon_name(
                "view-restore-symbolic" if full else "view-fullscreen-symbolic")
        self._cancel_hide()
        self.handle.set_visible(True)
        if full:
            self._schedule_hide()
        on_view = getattr(self.panel, "on_view", None)
        if on_view is not None:
            on_view(view)

    def _on_key(self, _c, keyval, _code, _state):
        if keyval == Gdk.KEY_Escape and self.view != "normal":
            self.manager.set_view(self.name, "normal")
            return True
        if keyval == Gdk.KEY_F11:
            self.toggle_view("full")
            return True
        return False

    def _on_motion(self, _c, x, y):
        # Relayouts send motion with the pointer at rest; only a real move
        # brings the header back.
        moved = self._pointer is not None and (abs(x - self._pointer[0]) > 2
                                               or abs(y - self._pointer[1]) > 2)
        self._pointer = (x, y)
        if moved and self.view == "full":
            self.handle.set_visible(True)
            self._schedule_hide()

    def _schedule_hide(self):
        self._cancel_hide()
        self._hide_id = GLib.timeout_add(HEADER_HIDE_MS, self._hide_header)

    def _cancel_hide(self):
        if self._hide_id:
            GLib.source_remove(self._hide_id)
            self._hide_id = 0

    def _hide_header(self):
        self._hide_id = 0
        if self.view == "full":
            self.handle.set_visible(False)
        return GLib.SOURCE_REMOVE

    # --- fade (sequential: a window is fully out before another fades in) ---

    def _fade(self, target: float, on_done=None):
        if self._fade_id:
            self.remove_tick_callback(self._fade_id)
        if target == 0.0 and not self.get_mapped():
            # No frame clock ticks before first map, so on_done would never run.
            self._fade_id = None
            self.set_opacity(target)
            if on_done:
                on_done()
            return
        start, t0 = self.get_opacity(), None

        def tick(_w, clock):
            nonlocal t0
            now = clock.get_frame_time()
            t0 = now if t0 is None else t0
            k = min(1.0, (now - t0) / (FADE_MS * 1000))
            self.set_opacity(start + (target - start) * k)
            if k >= 1.0:
                self._fade_id = None
                if on_done:
                    on_done()
                return False
            return True

        self._fade_id = self.add_tick_callback(tick)

    # Closing hides the card and leaves the surface mapped (see
    # OverlayCard.set_shown); only the first open maps it.

    def fade_in(self):
        if not self.get_visible() or not self.overlay.shown:
            self.set_opacity(0.0)
        self.overlay.set_shown(True)
        self.set_visible(True)
        self._fade(1.0)

    def fade_out(self, on_done=None):
        def done():
            self.overlay.set_shown(False)
            if on_done:
                on_done()
        self._fade(0.0, done)
