"""Owns the pane windows: which are open, building them on first show, the
show/hide hooks, and the player's collapsed flag. Where windows sit is the
compositor's business."""

from . import dock_state
from .pane_window import DEFAULT_HEIGHT, PaneWindow

_TITLES = {"radio": "RADIO", "playlist": "PLAYLIST"}


class PaneManager:
    def __init__(self, app, player, panels, nav, on_shown, on_hidden, titles=None,
                 expandable=(), state_path=dock_state.STATE_PATH):
        self.app = app
        self.player = player
        self.nav = nav
        self._on_shown = on_shown
        self._on_hidden = on_hidden
        self._state_path = state_path
        self.names = dock_state.NAMES + tuple(n for n in panels if n not in dock_state.NAMES)
        self.titles = {**_TITLES, **(titles or {})}
        self._factories = {n: p for n, p in panels.items() if callable(p)}
        self._ready = {n: p for n, p in panels.items() if not callable(p)}
        self._expandable = set(expandable)
        self.state = dock_state.load(state_path, names=self.names)
        self.windows = {}
        self._saved_done = False
        player.now_playing.set_collapsed(self.state["np_collapsed"])
        for n in self.names:
            nav.set_open(n, self.state[n]["open"])

    def _save(self):
        dock_state.save(self.state, self._state_path)

    def panel(self, name):
        win = self.windows.get(name)
        return win.panel if win is not None else self._ready.get(name)

    def _window(self, name):
        win = self.windows.get(name)
        if win is None:
            height = self.player.get_height()
            win = PaneWindow(
                self, name, self.titles[name], self._ready.get(name),
                expandable=name in self._expandable, scroll=name not in self._expandable,
                height=height if height and height > 0 else DEFAULT_HEIGHT,
                application=self.app)
            if win.panel is None:
                win.set_panel(self._factories[name]())
            self.windows[name] = win
        return win

    def _show(self, name):
        self._window(name).present()
        self._call_hook(self._on_shown, name, "on_shown")

    def _call_hook(self, hooks, name, attr):
        hook = hooks.get(name) or getattr(self.panel(name), attr, None)
        if hook:
            hook()

    def toggle(self, name):
        if self.state[name]["open"]:
            self.hide(name)
            return
        self.state[name]["open"] = True
        self.nav.set_open(name, True)
        self._show(name)
        self._save()

    def hide(self, name):
        # Destroy rather than unmap: Pinnacle panics applying window rules to
        # a remapped toplevel (rules.rs !is_initial_configure_sent). The panel
        # outlives the window and goes into the next one.
        win = self.windows.pop(name, None)
        if win is not None:
            self._ready[name] = win.release_panel()
            win.destroy()
        self.state[name]["open"] = False
        self.nav.set_open(name, False)
        self._call_hook(self._on_hidden, name, "on_hidden")
        self._save()

    def show_saved(self):
        if self._saved_done:
            return False
        self._saved_done = True
        for n in self.names:
            if self.state[n]["open"]:
                self._show(n)
        return False

    def toggle_collapsed(self):
        self.state["np_collapsed"] = not self.state["np_collapsed"]
        self.player.now_playing.set_collapsed(self.state["np_collapsed"])
        self._save()

    def set_view(self, name, view):
        win = self.windows.get(name)
        if win is not None:
            win.set_view(view)

    def shutdown(self):
        for win in self.windows.values():
            win.destroy()
        self.windows = {}
