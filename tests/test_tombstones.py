"""What sqlch-sync needs left behind to carry a removal to the other host."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sqlch.core import follows
from sqlch.core import library as core
from sqlch_gui import library as gui


class TestTombstones(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for p in (mock.patch.object(core, "data_dir", lambda: self.dir),
                  mock.patch.object(follows, "data_dir", lambda: self.dir),
                  mock.patch.object(gui, "LIBRARY_JSON", self.dir / "library.json"),
                  mock.patch.object(gui, "FREQ_CACHE_JSON", self.dir / "freq.json")):
            p.start()
            self.addCleanup(p.stop)

    def lib(self):
        return json.loads((self.dir / "library.json").read_text())

    def test_both_sides_mark_a_removed_station_and_unmark_a_returning_one(self):
        gui.add_url("One", "http://a.example/1")
        self.assertIn("added_at", self.lib()["stations"][0])
        gui.remove("one")
        self.assertEqual((self.lib()["stations"], list(self.lib()["removed"])), ([], ["one"]))
        core.add_station(name="One", url="http://a.example/1")
        self.assertEqual(self.lib()["removed"], {})
        core.remove_station("one")
        self.assertEqual(list(self.lib()["removed"]), ["one"])
        self.assertFalse(gui.remove("one"))
        gui.add_url("One", "http://a.example/1")
        self.assertEqual(self.lib()["removed"], {})

    def test_edits_are_dated(self):
        gui.add_url("One", "http://a.example/1")
        gui.set_favorite("one", True)
        self.assertIn("updated_at", self.lib()["stations"][0])

    def test_unfollowed_channel_and_podcast_leave_a_marker(self):
        follows.follow("UC1", "Chan")
        follows.follow_podcast({"feed_url": "http://p.example/f", "title": "Pod"})
        follows.unfollow("UC1")
        follows.unfollow_podcast("http://p.example/f")
        self.assertEqual((follows.list_follows(), follows.list_podcasts()), ([], []))
        for name in (follows.FOLLOWS, follows.PODCASTS):
            self.assertTrue(json.loads((self.dir / name).read_text())[0]["removed"])
        follows.follow("UC1", "Chan")
        follows.follow_podcast({"feed_url": "http://p.example/f", "title": "Pod"})
        self.assertEqual((len(follows.list_follows()), len(follows.list_podcasts())), (1, 1))
