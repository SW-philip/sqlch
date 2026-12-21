import unittest

from tests.conftest import live_display_reason


class TestLiveDisplayGuard(unittest.TestCase):
    def test_live_wayland_or_x_is_refused(self):
        self.assertIn("WAYLAND_DISPLAY=wayland-1",
                      live_display_reason({"WAYLAND_DISPLAY": "wayland-1"}))
        self.assertIn("DISPLAY=:0", live_display_reason({"DISPLAY": ":0"}))

    def test_headless_or_override_is_allowed(self):
        for flag in ("SQLCH_TEST_HEADLESS", "SQLCH_TEST_ALLOW_LIVE"):
            self.assertIsNone(live_display_reason({"WAYLAND_DISPLAY": "wayland-1", flag: "1"}))

    def test_no_display_is_left_to_gtk(self):
        self.assertIsNone(live_display_reason({}))
