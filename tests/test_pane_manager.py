# tests/test_pane_manager.py
import tempfile
import unittest
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from sqlch_gui.ui import dock_state
from sqlch_gui.ui.pane_manager import PaneManager


class FakeNP:
    def __init__(self):
        self.collapsed = None

    def set_collapsed(self, c):
        self.collapsed = c


class FakePlayer:
    def __init__(self):
        self.now_playing = FakeNP()

    def get_height(self):
        return 600


class FakeNav:
    def __init__(self):
        self.open = {}

    def set_open(self, name, is_open):
        self.open[name] = is_open


class TestPaneManager(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "windows.json"
        self.shown, self.hidden = [], []
        self.built = []

    def tearDown(self):
        self.dir.cleanup()

    def make(self, expandable=()):
        def factory(name):
            def build():
                self.built.append(name)
                return Gtk.Label(label=name)
            return build

        self.nav = FakeNav()
        self.player = FakePlayer()
        return PaneManager(
            None, self.player,
            panels={"radio": factory("radio"), "playlist": factory("playlist"),
                    "local": factory("local")},
            nav=self.nav,
            on_shown={"radio": lambda: self.shown.append("radio")},
            on_hidden={"radio": lambda: self.hidden.append("radio")},
            titles={"local": "LOCAL"}, expandable=expandable, state_path=self.path)

    def test_nothing_is_built_until_opened(self):
        self.make()
        self.assertEqual(self.built, [])

    def test_toggle_opens_builds_once_and_marks_nav(self):
        m = self.make()
        m.toggle("radio")
        self.assertEqual(self.built, ["radio"])
        self.assertTrue(m.windows["radio"].get_visible())
        self.assertTrue(self.nav.open["radio"])
        self.assertEqual(self.shown, ["radio"])
        self.assertTrue(m.state["radio"]["open"])

    def test_toggle_again_hides_but_keeps_the_window(self):
        m = self.make()
        m.toggle("radio")
        win = m.windows["radio"]
        m.toggle("radio")
        self.assertIs(m.windows["radio"], win)
        self.assertFalse(win.get_visible())
        self.assertFalse(self.nav.open["radio"])
        self.assertEqual(self.hidden, ["radio"])
        m.toggle("radio")
        self.assertEqual(self.built, ["radio"])       # not rebuilt
        self.assertEqual(self.shown, ["radio", "radio"])

    def test_pane_window_close_goes_through_hide(self):
        m = self.make()
        m.toggle("radio")
        m.windows["radio"].close_btn.emit("clicked")
        self.assertFalse(m.state["radio"]["open"])
        self.assertFalse(self.nav.open["radio"])

    def test_state_is_saved_and_restored(self):
        m = self.make()
        m.toggle("playlist")
        again = self.make()
        self.assertTrue(again.state["playlist"]["open"])
        self.assertTrue(self.nav.open["playlist"])
        self.assertEqual(again.windows, {})            # nothing shown yet
        again.show_saved()
        self.assertTrue(again.windows["playlist"].get_visible())
        self.assertNotIn("radio", again.windows)

    def test_collapsed_flag_roundtrip(self):
        m = self.make()
        m.toggle_collapsed()
        self.assertTrue(self.player.now_playing.collapsed)
        self.assertTrue(dock_state.load(self.path, names=m.names)["np_collapsed"])
        self.make()
        self.assertTrue(self.player.now_playing.collapsed)

    def test_new_pane_takes_the_players_height(self):
        m = self.make()
        m.toggle("radio")
        self.assertEqual(m.windows["radio"].get_default_size()[1], 600)

    def test_titles_and_expandable(self):
        m = self.make(expandable=("local",))
        m.toggle("local")
        self.assertEqual(m.windows["local"].get_title(), "sqlch-gui local")
        self.assertTrue(m.windows["local"].expandable)
        self.assertFalse(m.windows["radio"].expandable if "radio" in m.windows else False)

    def test_panel_lookup(self):
        m = self.make()
        self.assertIsNone(m.panel("radio"))
        m.toggle("radio")
        self.assertIsNotNone(m.panel("radio"))

    def test_shutdown_destroys_all_windows(self):
        m = self.make()
        m.toggle("radio")
        win = m.windows["radio"]
        m.shutdown()
        self.assertEqual(m.windows, {})
        self.assertIsNone(win.get_application())
