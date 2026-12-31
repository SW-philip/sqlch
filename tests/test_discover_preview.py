import unittest
from unittest import mock

import gi
gi.require_version("Gtk", "4.0")

from sqlch_gui.ui import discover

A, B = "http://a.example/s", "http://b.example/s"


class TestDiscoverPreview(unittest.TestCase):
    def setUp(self):
        self.panel = discover.DiscoverPanel(None)
        self.panel._apply_page(0, 0, [{"name": "A", "url": A}, {"name": "B", "url": B}])
        self.a, self.b = (btn for _u, btn in self.panel._preview_btns)
        self.sent = []

        def thread(target, daemon):
            return mock.Mock(start=target)
        for p in (mock.patch.object(discover.daemon, "send", self.sent.append),
                  mock.patch.object(discover.threading, "Thread", thread)):
            p.start()
            self.addCleanup(p.stop)

    def icons(self):
        return [b.get_icon_name() for b in (self.a, self.b)]

    def test_click_plays_switches_and_stops(self):
        self.a.emit("clicked")
        self.assertEqual(self.icons(), [discover.STOP_ICON, discover.PREVIEW_ICON])
        self.b.emit("clicked")
        self.assertEqual(self.icons(), [discover.PREVIEW_ICON, discover.STOP_ICON])
        self.b.emit("clicked")
        self.assertEqual(self.icons(), [discover.PREVIEW_ICON] * 2)
        self.assertEqual([(m["cmd"], m.get("url")) for m in self.sent],
                         [("preview", A), ("preview", B), ("stop_preview", None)])

    def test_follows_the_daemon_but_not_a_stale_answer(self):
        self.a.emit("clicked")
        self.panel.set_preview(None)
        self.assertEqual(self.icons()[0], discover.STOP_ICON)
        self.panel._preview_clicked -= discover.POLL_LAG + 1
        self.panel.set_preview(None)
        self.assertEqual(self.icons()[0], discover.PREVIEW_ICON)


if __name__ == "__main__":
    unittest.main()
