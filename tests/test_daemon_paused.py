import unittest
from unittest import mock

from sqlch.core import daemon, player


class TestStatusPaused(unittest.TestCase):
    def status(self, cur, paused):
        with mock.patch.object(daemon.player, "current", return_value=cur), \
             mock.patch.object(daemon.player, "status_string", return_value=""), \
             mock.patch.object(daemon.player, "item_progress", return_value=(1.0, 2.0)), \
             mock.patch.object(daemon.player, "can_skip", return_value=False), \
             mock.patch.object(daemon.player, "timeshift", return_value=None), \
             mock.patch.object(daemon.player, "displayed_title", return_value=None), \
             mock.patch.object(daemon.player, "is_paused", return_value=paused), \
             mock.patch.object(daemon.playqueue, "read", return_value={"mode": "radio", "entries": []}), \
             mock.patch("sqlch.core.recorder.status", return_value={"active": False}):
            return daemon._handle({"cmd": "status"})

    def test_item_and_station_report_paused(self):
        self.assertIs(self.status({"type": "item", "item": {}}, True)["paused"], True)
        self.assertIs(self.status({"type": "station", "item": {}}, False)["paused"], False)

    def test_idle_has_no_paused(self):
        self.assertNotIn("paused", self.status(None, False))


class TestIsPaused(unittest.TestCase):
    def test_mpv_pause_property(self):
        with mock.patch.object(player, "_current", {"type": "station"}), \
             mock.patch.object(player, "mpv_get", return_value=True):
            self.assertTrue(player.is_paused())
        with mock.patch.object(player, "_current", {"type": "station"}), \
             mock.patch.object(player, "mpv_get", return_value=None):
            self.assertFalse(player.is_paused())

    def test_handoff_asks_the_external_player(self):
        with mock.patch.object(player, "_current", {"type": "item", "handoff": "spotify"}), \
             mock.patch.object(player.handoff, "state", return_value="paused") as st, \
             mock.patch.object(player, "mpv_get") as mpv:
            self.assertTrue(player.is_paused())
        st.assert_called_once_with("spotify")
        mpv.assert_not_called()


if __name__ == "__main__":
    unittest.main()
