import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import numpy as np

from sqlch_gui.audio_tap import AudioTap
from sqlch_gui.ui import spectrum


RATE = 44100


def tone(freq, n=2048, amp=0.5):
    return (amp * np.sin(2 * np.pi * freq * np.arange(n) / RATE)).astype(np.float32)


class TestBandEdges(unittest.TestCase):
    def test_bands_never_empty_and_increasing(self):
        edges = spectrum.band_edges(128, RATE, 2048)
        self.assertEqual(len(edges), 129)
        self.assertTrue((np.diff(edges) >= 1).all())
        self.assertGreaterEqual(edges[0], 1)


class TestBandLevels(unittest.TestCase):
    def test_silence_is_zero(self):
        levels = spectrum.band_levels(np.zeros(2048, np.float32), RATE, 32)
        self.assertEqual(levels.shape, (32,))
        self.assertFalse(levels.any())

    def test_tone_lights_its_own_band(self):
        n = 32
        edges = spectrum.band_edges(n, RATE, 2048)
        bin_1k = round(1000 * 2048 / RATE)
        band = int(np.searchsorted(edges, bin_1k, side="right") - 1)
        levels = spectrum.band_levels(tone(1000), RATE, n)
        self.assertEqual(int(levels.argmax()), band)
        self.assertGreater(levels[band], 0.5)
        self.assertLess(levels[0], 0.2)
        self.assertLess(levels[-1], 0.2)

    def test_gain_raises_levels(self):
        quiet = spectrum.band_levels(tone(500, amp=0.01), RATE, 16)
        louder = spectrum.band_levels(tone(500, amp=0.01), RATE, 16, gain_db=12)
        self.assertGreater(louder.max(), quiet.max())

    def test_levels_stay_in_range(self):
        noise = np.random.default_rng(1).uniform(-1, 1, 2048).astype(np.float32)
        levels = spectrum.band_levels(noise, RATE, 64, gain_db=24)
        self.assertTrue(((levels >= 0) & (levels <= 1)).all())


class TestSmoother(unittest.TestCase):
    def test_rises_fast_falls_slow(self):
        s = spectrum.Smoother(1, smoothing=0.8)
        s.update(np.array([1.0]))
        up = s.levels[0]
        self.assertGreater(up, 0.5)
        s.update(np.array([0.0]))
        self.assertGreater(s.levels[0], up * 0.7)

    def test_peak_holds_then_falls_to_quiet(self):
        s = spectrum.Smoother(1, smoothing=0.5)
        s.update(np.array([1.0]))
        peak = s.peaks[0]
        for _ in range(3):
            s.update(np.array([0.0]))
        self.assertEqual(s.peaks[0], peak)
        for _ in range(200):
            s.update(np.array([0.0]))
        self.assertTrue(s.quiet())

    def test_resizes_to_target(self):
        s = spectrum.Smoother(4)
        s.update(np.ones(8))
        self.assertEqual(len(s.levels), 8)


class TestSettings(unittest.TestCase):
    def setUp(self):
        self.path = pathlib.Path(tempfile.mkdtemp()) / "sub" / "visualizer.json"

    def test_missing_gives_defaults(self):
        from sqlch_gui.ui import visualizer
        self.assertEqual(visualizer.load_settings(self.path), visualizer.DEFAULTS)

    def test_round_trip(self):
        from sqlch_gui.ui import visualizer
        s = dict(visualizer.DEFAULTS, mode="radial", bars=64, gain=6,
                 smoothing=0.5, peaks=False, color="SUN")
        visualizer.save_settings(s, self.path)
        self.assertEqual(visualizer.load_settings(self.path), s)

    def test_bad_values_sanitized(self):
        from sqlch_gui.ui import visualizer
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps(
            {"mode": "laser", "bars": 9999, "gain": "loud", "peaks": 1, "color": "RED"}))
        s = visualizer.load_settings(self.path)
        self.assertEqual(s["mode"], "bars")
        self.assertEqual(s["bars"], visualizer.LIMITS["bars"][1])
        self.assertEqual(s["gain"], visualizer.DEFAULTS["gain"])
        self.assertIs(s["peaks"], True)
        self.assertEqual(s["color"], "dusk")


FEED = ("import sys, struct; sys.stdout.buffer.write(struct.pack('<4f', 0.25, -0.5, 0.75, 1.0));"
        "sys.stdout.flush()")


class TestAudioTap(unittest.TestCase):
    def test_reads_raw_floats_into_ring(self):
        tap = AudioTap(cmd=[sys.executable, "-c", FEED])
        tap.start()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and tap.latest(1)[0] != 1.0:
            time.sleep(0.02)
        np.testing.assert_array_equal(tap.latest(4), [0.25, -0.5, 0.75, 1.0])
        tap.stop()
        self.assertFalse(tap.latest(4).any())

    def test_missing_binary_reports_error(self):
        tap = AudioTap(cmd=["/nonexistent/pw-record"])
        tap.start()
        self.assertFalse(tap.running)
        self.assertIn("pw-record", tap.error)

    def test_exit_reason_reported(self):
        tap = AudioTap(cmd=[sys.executable, "-c",
                            "import sys; sys.stderr.write('bad props\\n'); sys.exit(1)"])
        tap.start()
        tap._thread.join(3)
        self.assertEqual(tap.error, "audio capture stopped: bad props")

    @unittest.skipUnless(shutil.which("pw-record") and shutil.which("pw-cli")
                         and subprocess.run(["pw-cli", "info", "0"], capture_output=True,
                                            timeout=3).returncode == 0,
                         "needs a running PipeWire")
    def test_real_pw_record_accepts_our_arguments(self):
        tap = AudioTap()
        tap.start()
        time.sleep(0.5)
        try:
            self.assertTrue(tap.running, tap.error)
        finally:
            tap.stop()

    def test_push_keeps_newest(self):
        tap = AudioTap(cmd=["true"])
        tap.push(np.arange(10, dtype=np.float32))
        tap.push(np.array([99], dtype=np.float32))
        np.testing.assert_array_equal(tap.latest(3), [8, 9, 99])


class _FakeTap:
    rate = RATE
    error = None

    def __init__(self):
        self.started = self.stopped = 0

    def start(self):
        self.started += 1

    def stop(self):
        self.stopped += 1

    def latest(self, n):
        return tone(1000, n)


class TestVisualizerPane(unittest.TestCase):
    def setUp(self):
        import gi
        gi.require_version("Gtk", "4.0")
        from sqlch_gui.ui import visualizer
        self.v = visualizer
        self.path = pathlib.Path(tempfile.mkdtemp()) / "visualizer.json"
        self.tap = _FakeTap()
        self.pane = visualizer.VisualizerPane(tap=self.tap, settings_path=self.path)

    def test_next_mode_cycles_persists_and_syncs_dropdown(self):
        self.pane.next_mode()
        self.assertEqual(self.pane.settings["mode"], "mirror")
        self.assertEqual(self.pane.mode_dd.get_selected(), 1)
        self.assertEqual(self.v.load_settings(self.path)["mode"], "mirror")

    def test_gain_clamped(self):
        for _ in range(100):
            self.pane.nudge_gain(1)
        self.assertEqual(self.pane.settings["gain"], self.v.LIMITS["gain"][1])
        self.assertEqual(self.pane.gain_scale.get_value(), self.v.LIMITS["gain"][1])

    def test_bars_setting_resizes_smoother(self):
        self.pane.bars_scale.set_value(20)
        self.assertEqual(self.pane.settings["bars"], 20)
        self.assertEqual(len(self.pane.smoother.levels), 20)

    def test_shown_hidden_start_and_stop_capture(self):
        self.pane.on_shown()
        self.pane.on_shown()
        self.assertEqual(self.tap.started, 1)
        self.pane.on_hidden()
        self.assertEqual(self.tap.stopped, 1)

    def test_draws_every_mode(self):
        import cairo
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 100)
        cr = cairo.Context(surf)
        self.pane.smoother.update(np.linspace(0, 1, self.pane.settings["bars"]))
        for color, _c in self.v.COLORS:
            for mode, _label in self.v.MODES:
                self.pane.settings.update(mode=mode, color=color)
                cr.save()
                self.pane._draw(None, cr, 200, 100)
                cr.restore()

    def test_classic_lights_segments_on_a_dark_screen(self):
        import cairo
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, 200, 120)
        cr = cairo.Context(surf)
        self.pane.settings.update(mode="classic", color="classic", bars=8, peaks=False)
        self.pane.smoother.resize(8)
        self.pane.smoother.update(np.ones(8))
        self.pane.smoother.update(np.ones(8))
        self.pane._draw(None, cr, 200, 120)
        surf.flush()
        data = surf.get_data()
        stride = surf.get_stride()

        def px(x, y):
            b, g, r = data[y * stride + 4 * x: y * stride + 4 * x + 3]
            return r, g, b
        r, g, b = px(12, 114)           # bottom segment of the first bar: green
        self.assertGreater(g, 150)
        self.assertLess(r, 120)
        self.assertLess(max(px(0, 60)), 40)   # LCD edge stays dark

    def test_settings_button_offered_to_header(self):
        self.assertIn(self.pane.settings_btn, self.pane.header_widgets())


if __name__ == "__main__":
    unittest.main()
