import unittest
from unittest import mock

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from sqlch_gui.ui import entrance


class FakeCard:
    def __init__(self):
        self.classes, self.tick = set(), None

    def add_css_class(self, c):
        self.classes.add(c)

    def remove_css_class(self, c):
        self.classes.discard(c)

    def add_tick_callback(self, fn):
        self.tick = fn


class TestEntrance(unittest.TestCase):
    def play(self, animations=True, mapped=True):
        card, opened, timers = FakeCard(), mock.Mock(), {}
        window = mock.Mock(**{"get_mapped.return_value": mapped})
        settings = mock.Mock(**{"get_property.return_value": animations})
        for p in (mock.patch.object(Gtk.Settings, "get_default", return_value=settings),
                  mock.patch.object(entrance.GLib, "timeout_add", side_effect=timers.__setitem__),
                  mock.patch.object(entrance.GLib, "idle_add", side_effect=lambda f: timers.__setitem__(0, f))):
            p.start()
            self.addCleanup(p.stop)
        entrance.play(window, card, on_open=opened)
        return card, opened, timers

    def test_unlit_until_drawn_then_cleans_up(self):
        card, opened, timers = self.play()
        self.assertEqual(card.classes, {entrance.UNLIT})
        while card.tick(None, None):
            pass
        self.assertEqual(card.classes, {entrance.ARRIVING})
        timers[entrance.OPEN_MS]()
        opened.assert_called_once_with()
        timers[entrance.TOTAL_MS]()
        self.assertEqual(card.classes, set())

    def test_animations_off(self):
        card, opened, timers = self.play(animations=False)
        self.assertEqual(card.classes, set())
        timers[0]()
        opened.assert_called_once_with()

    def test_closed_before_it_opened(self):
        card, opened, timers = self.play(mapped=False)
        while card.tick(None, None):
            pass
        timers[entrance.OPEN_MS]()
        opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
