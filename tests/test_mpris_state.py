import unittest
from unittest import mock

from sqlch.core import mpris_daemon

STATION = {"type": "station", "item": {"id": "kexp", "name": "KEXP"}}


class TestMprisState(unittest.TestCase):
    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        self.player = mock.patch.object(mpris_daemon, "player").start()
        self.transport = mock.patch.object(mpris_daemon, "transport").start()
        self.enrich = mock.patch.object(mpris_daemon, "enrich").start()
        self.enrich.enrich_track.return_value = {}
        self.mpv = {}
        mock.patch.object(mpris_daemon, "mpv_get", lambda p: self.mpv.get(p)).start()
        self.m = mpris_daemon.SQLCHMPRIS()
        self.m._emit_changed = mock.Mock()
        self.play(STATION, "Low - Lullaby")

    def play(self, current, icy=None, paused=False):
        self.player.current.return_value = current
        self.player.is_paused.return_value = paused
        self.mpv["metadata"] = {"icy-title": icy} if icy else {}
        self.m.poll()

    def test_status_follows_the_player(self):
        self.assertEqual(self.m.PlaybackStatus, "Playing")
        self.play(STATION, "Low - Lullaby", paused=True)
        self.assertEqual(self.m.PlaybackStatus, "Paused")
        self.play(None)
        self.assertEqual((self.m.PlaybackStatus, self.m.Metadata), ("Stopped", {}))

    def test_mpv_without_a_current_item_still_counts_as_playing(self):
        self.mpv["idle-active"] = False
        with mock.patch.object(mpris_daemon.library, "last_played_station", return_value=None):
            self.play(None, "Low - Lullaby")
        self.assertEqual(self.m.PlaybackStatus, "Playing")

    def test_station_track(self):
        self.assertEqual(self.m.Metadata["xesam:title"], "Lullaby")
        self.assertEqual(self.m.Metadata["xesam:artist"], ["Low"])

    def test_untitled_and_idents_show_the_station(self):
        for icy in (None, "KEXP - Listener powered"):
            self.play(STATION, icy)
            self.assertEqual(self.m.Metadata["xesam:title"], "KEXP")

    def test_item(self):
        self.play({"type": "item", "item": {"source": "local", "id": "1", "title": "T",
                                            "artist": "A", "album": "B", "art": "/x y.jpg"}})
        self.assertEqual(self.m.Metadata["xesam:title"], "T")
        self.assertEqual(self.m.Metadata["mpris:artUrl"], "file:///x%20y.jpg")

    def test_stop_goes_through_the_transport(self):
        self.m.Stop()
        self.transport.stop.assert_called_once_with()
        self.assertEqual(self.m.PlaybackStatus, "Stopped")

    def test_play_and_pause_only_toggle_when_they_should(self):
        self.m.Play()
        self.player.pause.assert_not_called()
        self.m.Pause()
        self.player.pause.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
