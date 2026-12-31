import threading
import time
import unittest
from unittest import mock

from sqlch.core import player


class FakeProc:
    def __init__(self, args, **_kw):
        self.url, self.done = args[-1], threading.Event()

    def wait(self, timeout=None):
        self.done.wait(5)

    def terminate(self):
        self.done.set()


def wait_for(cond):
    end = time.monotonic() + 3
    while not cond() and time.monotonic() < end:
        time.sleep(0.005)
    return cond()


class TestPreviewOverAStream(unittest.TestCase):
    def setUp(self):
        self.procs, self.fades = [], []

        def popen(args, **kw):
            self.procs.append(FakeProc(args, **kw))
            return self.procs[-1]
        for p in (mock.patch.object(player, "_current", {"type": "station"}),
                  mock.patch.object(player, "_preview", None),
                  mock.patch.object(player, "_ducks", 0),
                  mock.patch.object(player, "mpv_socket", return_value=mock.Mock(**{"exists.return_value": True})),
                  mock.patch.object(player, "mpv_get", return_value=70),
                  mock.patch.object(player, "_fade_volume", lambda to, **_k: self.fades.append(to)),
                  mock.patch.object(player.subprocess, "Popen", popen)):
            p.start()
            self.addCleanup(p.stop)

    def settle(self):
        for p in self.procs:
            p.done.set()
        self.assertTrue(wait_for(lambda: player._ducks == 0 and self.fades[-1:] == [70]))

    def test_the_next_replaces_it_without_the_stream_coming_up(self):
        player.preview("http://a.example/1")
        self.assertTrue(wait_for(lambda: len(self.procs) == 1))
        player.preview("http://a.example/2")
        self.assertTrue(wait_for(lambda: len(self.procs) == 2))
        self.assertTrue(self.procs[0].done.is_set())
        self.assertFalse(self.procs[1].done.is_set())
        self.assertEqual(player.previewing(), "http://a.example/2")
        self.assertEqual(self.fades, [20])
        self.settle()
        self.assertIsNone(player.previewing())
        self.assertEqual(self.fades, [20, 70])

    def test_stopping_it_brings_the_stream_back(self):
        player.preview("http://a.example/1")
        self.assertTrue(wait_for(lambda: len(self.procs) == 1))
        player.stop_preview()
        self.assertIsNone(player.previewing())
        self.assertTrue(self.procs[0].done.is_set())
        self.settle()

    def test_stopped_while_fading_never_plays(self):
        gate = threading.Event()
        with mock.patch.object(player, "_fade_volume",
                               lambda to, **_k: (gate.wait(3), self.fades.append(to))):
            player.preview("http://a.example/1")
            player.stop_preview()
            gate.set()
            self.settle()
        self.assertEqual(self.procs, [])


if __name__ == "__main__":
    unittest.main()
