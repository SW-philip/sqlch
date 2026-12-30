"""The preload against a real mpv: what it plays, and what sqlch thinks it plays."""

import os
import shutil
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

from sqlch.core import player
from sqlch.sources.base import Target

MPV = shutil.which(os.environ.get("MPV_BIN", "mpv"))


def until(check, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.05)
    return False


class TestSameMpv(unittest.TestCase):
    def test_only_plain_audio_with_the_same_headers(self):
        a = Target("/m/a.flac")
        auth = Target("https://jf/1", headers=("Authorization: X",))
        self.assertTrue(player._same_mpv(a, Target("/m/b.flac")))
        self.assertTrue(player._same_mpv(auth, auth._replace(url="https://jf/2")))
        for b in (auth, Target("/v/b.mkv", video=True), Target("spotify:x", handoff="spotify")):
            self.assertFalse(player._same_mpv(a, b), b)
            self.assertFalse(player._same_mpv(b, a), b)


@unittest.skipUnless(MPV, "needs mpv")
class TestRealMpv(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        fake = self.dir / "mpv"
        fake.write_text(f'#!/bin/sh\nexec {MPV} --no-config --ao=null "$@"\n')
        fake.chmod(0o755)
        for p in (mock.patch.object(player, "mpv_socket", lambda: self.dir / "mpv.sock"),
                  mock.patch.object(player, "mpv_bin", lambda: str(fake)),
                  mock.patch.object(player, "mpris_plugin", lambda: None),
                  mock.patch.object(player.notify, "notify")):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(player.stop, notify_user=False)

    def wav(self, name, secs):
        with wave.open(str(self.dir / name), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(bytes(int(16000 * secs)))
        return Target(str(self.dir / name)), {"source": "local", "id": name, "title": name}

    def play(self, name, secs, **kw):
        player.play_target(*self.wav(name, secs), **kw)
        self.assertTrue(until(lambda: player.item_progress()[1]))

    def test_goes_on_in_the_same_process_from_the_start(self):
        self.play("a.wav", 21, start=19.5)
        pid = player.mpv_get("pid")
        self.assertTrue(player.enqueue(*self.wav("b.wav", 30), "tag"))
        self.assertEqual(player.queued(), "tag")
        self.assertFalse(player.follow_queued())
        self.assertTrue(until(player.follow_queued))
        self.assertEqual(player.current()["item"]["id"], "b.wav")
        self.assertIsNone(player.queued())
        self.assertEqual(player.mpv_get("pid"), pid)
        self.assertLess(player.item_progress()[0], 5)  # not at a.wav's --start
        self.assertEqual(len(player.mpv_get("playlist")), 1)

    def test_a_dequeued_item_is_not_played(self):
        self.play("a.wav", 2)
        player.enqueue(*self.wav("b.wav", 30), "tag")
        player.dequeue()
        self.assertIsNone(player.queued())
        self.assertTrue(until(player.playback_ended))
        self.assertEqual(player.current()["item"]["id"], "a.wav")

    def test_dequeue_after_the_switch_keeps_the_item_to_follow(self):
        self.play("a.wav", 1)
        player.enqueue(*self.wav("b.wav", 30), "tag")
        self.assertTrue(until(player._on_queued))
        player.dequeue()
        self.assertEqual(player.queued(), "tag")
        self.assertTrue(player.follow_queued())

    def test_a_missing_next_file_leaves_mpv_idle(self):
        self.play("a.wav", 1)
        player.enqueue(Target(str(self.dir / "gone.wav")), {"id": "gone"}, "tag")
        with mock.patch.object(player, "LOAD_GRACE", 0):
            self.assertTrue(until(player.playback_failed))
        self.assertFalse(player.follow_queued())


if __name__ == "__main__":
    unittest.main()
