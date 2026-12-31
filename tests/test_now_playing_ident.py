import pathlib
import tempfile
import unittest
from unittest.mock import patch

import gi
gi.require_version("Gtk", "4.0")

from sqlch_gui.ui import now_playing


class TestStationIdents(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (
            patch.object(now_playing, "_HISTORY_JSON", pathlib.Path(tmp.name) / "previous.json"),
            patch.object(now_playing.metadata, "get_icy_genre", return_value=None),
            patch.object(now_playing.metadata, "get_enriched_meta", return_value=None),
            patch.object(now_playing.metadata, "run_enrich"),
            patch.object(now_playing.NowPlayingPanel, "_async_fetch_cover"),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.panel = now_playing.NowPlayingPanel(None)

    def play(self, artist=None, title=None, station="SomaFM PopTron"):
        item = {"id": station, "name": station, "frequency": 106.3}
        self.panel.update({"ok": True, "current": {"type": "station", "item": item}},
                          icy=(artist, title))

    def headline(self):
        return self.panel.header.track.get_text()

    def previous(self):
        return [(a, t) for a, t, _ in self.panel._history]

    def test_new_station_shows_its_name_until_a_track_arrives(self):
        self.play()
        self.assertEqual(self.headline(), "SomaFM PopTron")
        self.assertEqual(self.panel.header.station.get_text(), "STATION  106.3 FM")
        self.play("Tensnake", "Selfish")
        self.assertEqual(self.headline(), "Tensnake — Selfish")
        self.assertEqual(self.panel.header.station.get_text(),
                         "STATION  106.3 FM · SomaFM PopTron")
        self.assertEqual(self.previous(), [])

    def test_ident_shows_the_name_and_never_becomes_a_previous_track(self):
        self.play("ASHRR", "Fizzy")
        self.play("SomaFM Begathon", "Black Tshirt Promo 35")
        self.assertEqual(self.headline(), "SomaFM PopTron")
        self.assertEqual(self.panel.get_current_track(), (None, None))
        self.assertEqual(self.previous(), [("ASHRR", "Fizzy")])
        self.play("John Berge", "More Or Less")
        self.assertEqual(self.previous(), [("ASHRR", "Fizzy")])

    def test_track_that_resumes_after_an_ident_is_not_also_previous(self):
        self.play("ASHRR", "Fizzy")
        self.play("SomaFM", "PopTron2")
        self.play("ASHRR", "Fizzy")
        self.assertEqual(self.previous(), [])

    def test_station_name_is_escaped(self):
        self.play(station="80s & 90s <3")
        self.assertEqual(self.headline(), "80s & 90s <3")


if __name__ == "__main__":
    unittest.main()
