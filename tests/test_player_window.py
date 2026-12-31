import tempfile
import unittest
from pathlib import Path
from unittest import mock

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, GObject, Gtk

from sqlch_gui.ui import dock_state, window


def _drain():
    ctx = GLib.MainContext.default()
    while ctx.pending():
        ctx.iteration(False)


class TestPlayerWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # One registration per process: a second one on the same id fails.
        cls.app = Gtk.Application(application_id="dev.prepko.sqlch_gui.test",
                                  flags=Gio.ApplicationFlags.NON_UNIQUE)
        cls.app.register(None)

    def setUp(self):
        # Keep the user's real windows.json out of it.
        self.dir = tempfile.TemporaryDirectory()
        path = Path(self.dir.name) / "windows.json"
        load, save = dock_state.load, dock_state.save
        patches = [
            mock.patch.object(dock_state, "load",
                              lambda _p=None, names=dock_state.NAMES: load(path, names=names)),
            mock.patch.object(dock_state, "save", lambda state, _p=None: save(state, path)),
            # No daemon polling thread in tests.
            mock.patch.object(window.threading.Thread, "start", lambda self: None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.dir.cleanup)

        self.win = window.SqlchPopupWindow(self.app)
        self.addCleanup(self.win.destroy)

    def test_plain_toplevel(self):
        win = self.win
        self.assertEqual(win.get_title(), "sqlch-gui player")
        self.assertFalse(win.get_decorated())
        self.assertFalse(win.get_resizable())
        self.assertTrue(win.has_css_class("dock-overlay"))
        for name in ("radio", "playlist", "visualizer", "accounts"):
            self.assertIn(name, win.panes.names)

    def test_nameplate_double_click_claims_and_collapses(self):
        g = self.win._collapse_click
        states = []
        g.set_state = states.append
        with mock.patch.object(self.win.panes, "toggle_collapsed") as collapse:
            g.emit("pressed", 1, 0.0, 0.0)
            self.assertEqual((collapse.call_count, states), (0, []))   # drag stays free
            g.emit("pressed", 2, 0.0, 0.0)
        collapse.assert_called_once_with()
        self.assertEqual(states, [Gtk.EventSequenceState.CLAIMED])

    def test_toggle_pane(self):
        panes = self.win.panes
        panes.toggle("playlist")
        _drain()
        win = panes.windows["playlist"]
        self.assertTrue(win.get_visible())
        panes.toggle("playlist")
        _drain()
        self.assertNotIn("playlist", panes.windows)
        self.assertFalse(win.get_visible())
        panes.toggle("playlist")
        _drain()
        panes.shutdown()
        self.assertEqual(panes.windows, {})

    def test_card_is_inside_a_drag_handle(self):
        self.assertIsInstance(self.win.get_child(), Gtk.WindowHandle)
        self.assertIs(self.win.get_child().get_child(), self.win.card)

    def test_show_saved_runs_on_first_map_only(self):
        # Called directly: a real hide/present remap races Pinnacle's window
        # rules (rules.rs "!is_initial_configure_sent" panic).
        win = self.win
        with mock.patch.object(window.entrance, "play") as play:
            win._on_first_map(win)
        play.assert_called_once_with(win, win.card, on_open=win.panes.show_saved)
        self.assertFalse(GObject.signal_handler_is_connected(win, win._map_handler))

if __name__ == "__main__":
    unittest.main()
