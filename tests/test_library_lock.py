"""The GUI and the daemon edit one library.json; neither may lose the other's change."""

import json
import multiprocessing
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sqlch.core import library as core
from sqlch_gui import library as gui

N = 40


def _core_adds(d):
    with mock.patch.object(core, "data_dir", lambda: Path(d)):
        for i in range(N):
            core.add_station(name=f"core {i}", url=f"http://c.example/{i}")


def _gui_adds(d):
    with mock.patch.object(gui, "LIBRARY_JSON", Path(d) / "library.json"), \
            mock.patch.object(gui, "FREQ_CACHE_JSON", Path(d) / "freq.json"):
        for i in range(N):
            gui.add_url(f"gui {i}", f"http://g.example/{i}")


class TestSharedLibrary(unittest.TestCase):
    def test_simultaneous_edits_all_survive(self):
        ctx = multiprocessing.get_context("spawn")
        with tempfile.TemporaryDirectory() as d:
            procs = [ctx.Process(target=f, args=(d,)) for f in (_core_adds, _gui_adds)]
            for p in procs:
                p.start()
            for p in procs:
                p.join(60)
            self.assertEqual([p.exitcode for p in procs], [0, 0])
            stations = json.loads((Path(d) / "library.json").read_text())["stations"]
        self.assertEqual(len(stations), 2 * N)


if __name__ == "__main__":
    unittest.main()
