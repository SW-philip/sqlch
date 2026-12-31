import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sqlch.core import loudness, player

URL = "http://a.example/1"
NOW = 1_800_000_000.0
SUMMARY = """[Parsed_ebur128_0] Summary:

  Integrated loudness:
    I:         {} LUFS
    Threshold: -23.0 LUFS

  True peak:
    Peak:       {} dBFS
"""


class TestLoudness(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(loudness, "data_dir", lambda: Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)

    def heard(self, *samples):
        for i, s in enumerate(samples):
            loudness.record(URL, s, NOW + i)
        return loudness.gain(URL)

    def test_unknown_station(self):
        self.assertEqual(loudness.gain(URL), loudness.UNMEASURED)
        self.assertEqual(self.heard(None), loudness.UNMEASURED)

    def test_loud_one_comes_down_by_its_average(self):
        self.assertEqual(self.heard((-6.0, 1.0), (-8.0, 0.0)), -11.0)

    def test_quiet_one_goes_up_only_as_far_as_its_peaks_allow(self):
        self.assertEqual(self.heard((-21.0, -10.0)), 3.0)
        self.assertEqual(self.heard((-21.0, -2.0)), 1.0)
        self.assertEqual(self.heard((-21.0, 0.5)), 0.0)

    def test_a_failure_keeps_what_was_known(self):
        self.assertEqual(self.heard((-8.0, 0.0), None), -10.0)

    def test_measure_reads_ffmpeg_and_ignores_silence(self):
        for level, want in (("-12.4", (-12.4, -3.0)), ("-70.0", None)):
            run = mock.Mock(return_value=mock.Mock(stderr=SUMMARY.format(level, "-3.0")))
            with mock.patch.object(loudness.subprocess, "run", run):
                self.assertEqual(loudness.measure(URL), want)
        self.assertIsNone(loudness.measure("-f lavfi"))

    def test_least_known_station_is_next_and_rests_between(self):
        data = {"a": {"samples": [[-9, 0]], "at": NOW - 7 * 3600}, "b": {"samples": [], "at": NOW, "failed": True}}
        self.assertEqual(loudness.next_url(["a", "b", "c"], data, NOW), "c")
        self.assertEqual(loudness.next_url(["a", "b"], data, NOW), "a")
        self.assertIsNone(loudness.next_url(["b"], data, NOW))

    def test_station_plays_with_its_gain(self):
        self.heard((-6.0, 0.0))
        with mock.patch.object(player, "_spawn_mpv") as spawn, mock.patch.object(player, "stop"), \
             mock.patch.object(player, "_wait_for_ipc", return_value=False), \
             mock.patch.object(player.notify, "notify"), mock.patch.object(player, "_current", None):
            player.play_station({"name": "A", "url": URL})
        self.assertEqual(spawn.call_args.kwargs["gain"], -12.0)
        self.assertIn("--replaygain-fallback=-12", player._mpv_args(URL, gain=-12.0))
