"""One pane as a normal borderless toplevel. The compositor moves it (the
header is a Gtk.WindowHandle, which asks for an xdg_toplevel move) and, under
Pinnacle, snaps it to its neighbours."""

import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gdk, Gtk

from . import entrance
from .common import grip

PANEL_WIDTH = 320
DEFAULT_HEIGHT = 520


class PaneWindow(Gtk.Window):
    def __init__(self, manager, name: str, title: str, panel: Gtk.Widget = None,
                 expandable: bool = False, scroll: bool = True,
                 height: int = DEFAULT_HEIGHT, application=None):
        super().__init__()
        if application is not None:
            self.set_application(application)
        self.manager = manager
        self.name = name
        self.panel = None
        self.expandable = expandable

        # The title is how the compositor tells panes apart (GTK gives every
        # window the same app id).
        self.set_title(f"sqlch-gui {name}")
        self.set_decorated(False)
        self.add_css_class("dock-overlay")
        self.set_default_size(PANEL_WIDTH, height)

        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.card.add_css_class("popup-window")
        self.card.add_css_class("pane")

        self.handle = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.handle.add_css_class("dock-handle")
        lbl = Gtk.Label(label=title, xalign=0.0, hexpand=True)
        lbl.add_css_class("dock-title")
        self.handle.append(lbl)
        self.handle.append(grip())
        # Panel-supplied buttons go here, before the window buttons.
        self._extras = Gtk.Box(spacing=2)
        self.handle.append(self._extras)
        if expandable:
            self.max_btn = Gtk.Button(icon_name="window-maximize-symbolic")
            self.max_btn.set_tooltip_text("Maximize")
            self.max_btn.connect("clicked", lambda _b: self.toggle_view("max"))
            self.full_btn = Gtk.Button(icon_name="view-fullscreen-symbolic")
            self.full_btn.set_tooltip_text("Fullscreen (F11, Esc to leave)")
            self.full_btn.connect("clicked", lambda _b: self.toggle_view("full"))
            for b in (self.max_btn, self.full_btn):
                b.add_css_class("dock-close")
                self.handle.append(b)
        self.close_btn = Gtk.Button(icon_name="window-close-symbolic")
        self.close_btn.add_css_class("dock-close")
        self.close_btn.connect("clicked", lambda _b: manager.hide(name))
        self.handle.append(self.close_btn)

        self.drag = Gtk.WindowHandle()
        self.drag.set_child(self.handle)
        if not expandable:
            # A WindowHandle maximizes on double-click, and this header has no
            # button to restore it.
            self._press = Gtk.GestureClick()
            self._press.connect("pressed", self._on_handle_pressed)
            self.handle.add_controller(self._press)
        self.card.append(self.drag)

        if scroll:
            self._body = Gtk.ScrolledWindow()
            self._body.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        else:
            self._body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._body.set_vexpand(True)
        if panel is not None:
            self.set_panel(panel)
        self.card.append(self._body)
        self.set_child(self.card)
        entrance.play(self, self.card)

        self.connect("close-request", self._on_close_request)
        if expandable:
            keys = Gtk.EventControllerKey.new()
            keys.connect("key-pressed", self._on_key)
            self.add_controller(keys)
            self.connect("notify::fullscreened", lambda *_a: self._view_changed())
            self.connect("notify::maximized", lambda *_a: self._view_changed())

    def _on_handle_pressed(self, gesture, n_press, _x, _y):
        if n_press >= 2:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def set_panel(self, panel):
        self.panel = panel
        if isinstance(self._body, Gtk.ScrolledWindow):
            self._body.set_child(panel)
        else:
            self._body.append(panel)
        for w in getattr(panel, "header_widgets", lambda: ())():
            self._extras.append(w)

    def release_panel(self):
        """Detach the panel and its header widgets so the next window can take
        them; this window is about to be destroyed."""
        panel = self.panel
        if panel is None:
            return None
        if self.view != "normal":
            on_view = getattr(panel, "on_view", None)
            if on_view is not None:
                on_view("normal")
        while (w := self._extras.get_first_child()) is not None:
            self._extras.remove(w)
        if isinstance(self._body, Gtk.ScrolledWindow):
            # A non-scrollable child sits inside an automatic Gtk.Viewport.
            parent = panel.get_parent()
            if isinstance(parent, Gtk.Viewport):
                parent.set_child(None)
            self._body.set_child(None)
        else:
            self._body.remove(panel)
        self.panel = None
        return panel

    # ---- closing goes through the manager, which records it and destroys us ----

    def _on_close_request(self, _w):
        self.manager.hide(self.name)
        return True

    # ---- views ----

    @property
    def view(self) -> str:
        if self.is_fullscreen():
            return "full"
        if self.is_maximized():
            return "max"
        return "normal"

    def toggle_view(self, view: str):
        if not self.expandable:
            return
        if view == "full":
            self.unfullscreen() if self.is_fullscreen() else self.fullscreen()
        elif view == "max":
            self.unmaximize() if self.is_maximized() else self.maximize()

    def set_view(self, view: str):
        if view == self.view:
            return
        if view == "normal":
            self.unfullscreen()
            self.unmaximize()
        else:
            self.toggle_view(view)

    def _view_changed(self):
        view = self.view
        for cls, on in (("dock-max", view == "max"), ("dock-full", view == "full")):
            if on:
                self.card.add_css_class(cls)
            else:
                self.card.remove_css_class(cls)
        # Fullscreen shows the content alone; Esc or F11 leaves.
        self.drag.set_visible(view != "full")
        if self.expandable:
            self.max_btn.set_icon_name(
                "window-restore-symbolic" if view == "max" else "window-maximize-symbolic")
            self.full_btn.set_icon_name(
                "view-restore-symbolic" if view == "full" else "view-fullscreen-symbolic")
        on_view = getattr(self.panel, "on_view", None)
        if on_view is not None:
            on_view(view)

    def _on_key(self, _c, keyval, _code, _state):
        if keyval == Gdk.KEY_Escape and self.view != "normal":
            self.set_view("normal")
            return True
        if keyval == Gdk.KEY_F11:
            self.toggle_view("full")
            return True
        return False
