import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sqlch.core import enrich
from sqlch_gui import metadata


class TestEnrich(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(mock.patch.stopall)
        self.dir = Path(tmp.name)
        mock.patch.object(enrich, "cache_dir", lambda: self.dir).start()
        self.spotify = mock.patch.object(enrich.spoti, "enrich", return_value=None).start()
        self.mb = mock.patch.object(enrich, "_enrich_musicbrainz",
                                    return_value={"album": "A", "source": "musicbrainz"}).start()

    def test_a_spotify_error_falls_back_to_musicbrainz(self):
        self.spotify.side_effect = RuntimeError("429")
        self.assertEqual(enrich.enrich_track("X", "Y")["album"], "A")

    def test_and_spotify_is_asked_again_in_an_hour(self):
        self.spotify.side_effect = RuntimeError("429")
        enrich.enrich_track("X", "Y")
        enrich.enrich_track("X", "Y")
        self.assertEqual(self.spotify.call_count, 1)
        later = enrich._now() + enrich.RETRY_AFTER + 5
        with mock.patch.object(enrich, "_now", return_value=later):
            enrich.enrich_track("X", "Y")
        self.assertEqual(self.spotify.call_count, 2)

    def test_the_gui_finds_a_live_version(self):
        enrich.enrich_track("X", "Song (Live at KEXP)")
        with mock.patch.object(metadata, "ENRICHED_JSON", self.dir / "enriched.json"):
            self.assertEqual(metadata.get_enriched_meta("X", "Song (Live at KEXP)")["album"], "A")


if __name__ == "__main__":
    unittest.main()
