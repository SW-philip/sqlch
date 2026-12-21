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

    def test_toggle_again_destroys_the_window_and_keeps_the_panel(self):
        # Never remap a window: Pinnacle panics re-ruling a remapped toplevel.
        m = self.make()
        m.toggle("radio")
        win = m.windows["radio"]
        panel = win.panel
        m.toggle("radio")
        self.assertNotIn("radio", m.windows)
        self.assertIsNone(win.get_application())
        self.assertFalse(self.nav.open["radio"])
        self.assertEqual(self.hidden, ["radio"])
        m.toggle("radio")
        self.assertIsNot(m.windows["radio"], win)
        self.assertIs(m.windows["radio"].panel, panel)
        self.assertTrue(m.windows["radio"].get_visible())
        self.assertEqual(self.built, ["radio"])       # not rebuilt
        self.assertEqual(self.shown, ["radio", "radio"])

    def test_hidden_panel_is_still_reachable(self):
        m = self.make()
        m.toggle("playlist")
        panel = m.panel("playlist")
        m.toggle("playlist")
        self.assertIs(m.panel("playlist"), panel)

    def test_header_widgets_are_not_duplicated_across_hide_show(self):
        btn = Gtk.Button()

        class Panel(Gtk.Box):
            def header_widgets(self):
                return (btn,)

        self.nav = FakeNav()
        self.player = FakePlayer()
        m = PaneManager(None, self.player, panels={"radio": Panel}, nav=self.nav,
                        on_shown={}, on_hidden={}, state_path=self.path)
        for _ in range(2):
            m.toggle("radio")
            m.toggle("radio")
        m.toggle("radio")
        extras = m.windows["radio"]._extras
        self.assertIs(btn.get_parent(), extras)
        self.assertIs(extras.get_first_child(), btn)
        self.assertIsNone(btn.get_next_sibling())

    def test_show_saved_runs_once(self):
        m = self.make()
        m.toggle("radio")
        again = self.make()
        self.shown.clear()
        self.assertFalse(again.show_saved())          # safe as an idle callback
        again.show_saved()
        self.assertEqual(self.shown, ["radio"])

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
        self.assertIsInstance(m.windows["local"]._body, Gtk.Box)   # scroll=False
        m.toggle("radio")
        self.assertFalse(m.windows["radio"].expandable)
        self.assertIsInstance(m.windows["radio"]._body, Gtk.ScrolledWindow)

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
        self.assertEqual(self.hidden, [])              # no hide hooks
