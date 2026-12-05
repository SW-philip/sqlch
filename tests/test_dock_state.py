# tests/test_dock_state.py
import json
import tempfile
import unittest
from pathlib import Path

from sqlch_gui.ui import dock_state


class TestState(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "windows.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_default_has_only_open_flags_and_collapsed(self):
        self.assertEqual(dock_state.default_state(), {
            "radio": {"open": False}, "playlist": {"open": False},
            "np_collapsed": False})

    def test_missing_file_gives_default(self):
        self.assertEqual(dock_state.load(self.path), dock_state.default_state())

    def test_roundtrip_with_extra_names(self):
        names = dock_state.NAMES + ("local",)
        s = dock_state.default_state(names)
        s["local"]["open"] = True
        s["np_collapsed"] = True
        dock_state.save(s, self.path)
        self.assertEqual(dock_state.load(self.path, names=names), s)

    def test_corrupt_file_gives_default(self):
        self.path.write_text("{not json")
        self.assertEqual(dock_state.load(self.path), dock_state.default_state())

    def test_non_dict_file_gives_default(self):
        self.path.write_text("[1, 2]")
        self.assertEqual(dock_state.load(self.path), dock_state.default_state())

    def test_old_file_keeps_open_flags_and_drops_placement(self):
        self.path.write_text(json.dumps({
            "radio": {"open": True, "placed": {"mode": "np", "dx": -330, "dy": 0}},
            "playlist": {"open": False, "placed": None},
            "np": {"x": 900, "y": 48}, "np_collapsed": True, "pane_h": 480}))
        s = dock_state.load(self.path)
        self.assertEqual(s, {"radio": {"open": True}, "playlist": {"open": False},
                             "np_collapsed": True})

    def test_open_must_be_exactly_true(self):
        self.path.write_text(json.dumps({"radio": {"open": "yes"}}))
        self.assertEqual(dock_state.load(self.path)["radio"], {"open": False})

    def test_radio_inherits_old_library_or_discover_open(self):
        self.path.write_text(json.dumps({"library": {"open": False},
                                         "discover": {"open": True}}))
        self.assertEqual(dock_state.load(self.path)["radio"], {"open": True})

    def test_save_is_atomic_and_creates_dirs(self):
        deep = Path(self.dir.name) / "a" / "b" / "windows.json"
        dock_state.save(dock_state.default_state(), deep)
        self.assertTrue(deep.exists())
        self.assertFalse(deep.with_suffix(".tmp").exists())
