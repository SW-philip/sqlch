import unittest
from unittest import mock

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from sqlch_gui.ui.pane_window import PaneWindow, PANEL_WIDTH


class FakeManager:
    def __init__(self):
        self.hidden = []

    def hide(self, name):
        self.hidden.append(name)


class FakePanel(Gtk.Box):
    def __init__(self):
        super().__init__()
        self.btn = Gtk.Button(label="x")
        self.views = []

    def header_widgets(self):
        return (self.btn,)

    def on_view(self, view):
        self.views.append(view)


class TestPaneWindow(unittest.TestCase):
    def make(self, **kw):
        self.mgr = FakeManager()
        return PaneWindow(self.mgr, "radio", "RADIO", **kw)

    def test_title_is_the_compositor_handle(self):
        self.assertEqual(self.make().get_title(), "sqlch-gui radio")

    def test_borderless_and_transparent_window_class(self):
        w = self.make()
        self.assertFalse(w.get_decorated())
        self.assertTrue(w.has_css_class("dock-overlay"))
        self.assertTrue(w.card.has_css_class("popup-window"))

    def test_default_width(self):
        w = self.make()
        self.assertEqual(w.get_default_size()[0], PANEL_WIDTH)

    def test_close_button_hides_not_destroys(self):
        w = self.make()
        w.close_btn.emit("clicked")
        self.assertEqual(self.mgr.hidden, ["radio"])

    def test_close_request_hides_and_blocks_destroy(self):
        w = self.make()
        self.assertTrue(w.emit("close-request"))
        self.assertEqual(self.mgr.hidden, ["radio"])

    def test_panel_header_widgets_join_the_handle(self):
        p = FakePanel()
        w = self.make(panel=p)
        self.assertIs(p.btn.get_ancestor(Gtk.Box), w._extras)

    def test_release_panel_detaches_panel_and_header_widgets(self):
        for scroll in (True, False):
            p = FakePanel()
            w = self.make(panel=p, scroll=scroll)
            self.assertIs(w.release_panel(), p)
            self.assertIsNone(w.panel)
            self.assertIsNone(p.get_parent())
            self.assertIsNone(p.btn.get_parent())
            self.assertIsNone(w._extras.get_first_child())
            # A second window can take the same panel.
            w2 = self.make(panel=p, scroll=scroll)
            self.assertIs(p.get_ancestor(PaneWindow), w2)
            self.assertIs(p.btn.get_parent(), w2._extras)

    def test_release_panel_resets_a_full_view(self):
        p = FakePanel()
        w = self.make(panel=p, expandable=True)
        w.is_fullscreen = lambda: True
        w.release_panel()
        self.assertEqual(p.views, ["normal"])

    def test_set_panel_after_creation(self):
        w = self.make()
        p = FakePanel()
        w.set_panel(p)
        self.assertIs(w.panel, p)

    def test_only_expandable_windows_have_view_buttons(self):
        self.assertFalse(hasattr(self.make(), "full_btn"))
        self.assertTrue(hasattr(self.make(expandable=True), "full_btn"))

    def test_toggle_view_full_calls_fullscreen_then_unfullscreen(self):
        w = self.make(expandable=True)
        calls = []
        w.fullscreen = lambda: calls.append("fs")
        w.unfullscreen = lambda: calls.append("unfs")
        w.is_fullscreen = lambda: False
        w.toggle_view("full")
        w.is_fullscreen = lambda: True
        w.toggle_view("full")
        self.assertEqual(calls, ["fs", "unfs"])

    def test_non_expandable_ignores_toggle_view(self):
        w = self.make()
        calls = []
        w.fullscreen = lambda: calls.append("fs")
        w.toggle_view("full")
        self.assertEqual(calls, [])

    def test_double_click_cannot_maximize_a_pane_without_a_restore_button(self):
        w = self.make()
        states = []
        gesture = mock.Mock(set_state=states.append)
        w._on_handle_pressed(gesture, 1, 0, 0)
        self.assertEqual(states, [], "a single press must still drag")
        w._on_handle_pressed(gesture, 2, 0, 0)
        self.assertEqual(states, [Gtk.EventSequenceState.CLAIMED])
        self.assertFalse(hasattr(self.make(expandable=True), "_press"))

    def test_view_change_updates_classes_handle_and_panel(self):
        p = FakePanel()
        w = self.make(panel=p, expandable=True)
        w.is_fullscreen = lambda: True
        w.is_maximized = lambda: False
        w._view_changed()
        self.assertTrue(w.card.has_css_class("dock-full"))
        self.assertFalse(w.drag.get_visible())
        self.assertEqual(p.views[-1], "full")
        w.is_fullscreen = lambda: False
        w._view_changed()
        self.assertFalse(w.card.has_css_class("dock-full"))
        self.assertTrue(w.drag.get_visible())
        self.assertEqual(p.views[-1], "normal")
