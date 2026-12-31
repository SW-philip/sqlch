import io
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from sqlch.cli import main
from sqlch.core import client, library

RESULTS = [{"name": "Alpha", "url": "http://x.example/a"},
           {"name": "Beta", "url": "http://x.example/b", "tags": "jazz"}]


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(library, "data_dir", lambda: Path(tmp.name)).start()
        mock.patch.object(main.discover, "load_last_search", return_value=RESULTS).start()
        self.player = mock.patch.object(main, "player").start()
        self.call = mock.patch.object(main, "daemon_call", return_value={"ok": True}).start()

    def run_cmd(self, fn, *args):
        with redirect_stderr(io.StringIO()) as err:
            try:
                fn(list(args))
                return None, ""
            except SystemExit as e:
                return e.code, err.getvalue()


class TestPlay(Base):
    def test_number_is_a_search_result(self):
        self.run_cmd(main.play_cmd, "2")
        self.call.assert_called_once_with({"cmd": "play", "query": "beta"})
        self.assertEqual(library.find_station("beta")["url"], "http://x.example/b")

    def test_number_out_of_range(self):
        code, err = self.run_cmd(main.play_cmd, "9")
        self.assertEqual(code, 1)
        self.assertIn("no result 9", err)
        self.call.assert_not_called()

    def test_number_that_names_a_station(self):
        library.add_station(name="2", url="http://two.example/s")
        self.run_cmd(main.play_cmd, "2")
        self.call.assert_called_once_with({"cmd": "play", "query": "2"})

    def test_url(self):
        self.run_cmd(main.play_cmd, "http://new.example/live")
        sid = self.call.call_args.args[0]["query"]
        self.assertEqual(library.find_station(sid)["url"], "http://new.example/live")

    def test_not_a_stream_url(self):
        code, _ = self.run_cmd(main.play_cmd, "file:///etc/passwd")
        self.assertEqual(code, 1)
        self.call.assert_not_called()

    def test_unknown_name_is_left_to_the_daemon(self):
        self.run_cmd(main.play_cmd, "some", "station")
        self.call.assert_called_once_with({"cmd": "play", "query": "some station"})

    def test_without_a_daemon(self):
        self.call.return_value = None
        self.run_cmd(main.play_cmd, "1")
        self.assertEqual(self.player.play_station.call_args.args[0]["id"], "alpha")
        self.assertEqual(self.run_cmd(main.play_cmd, "nonsense")[0], 1)


class TestPreview(Base):
    def test_number_is_a_search_result(self):
        self.run_cmd(main.preview_cmd, "1")
        self.call.assert_called_once_with({"cmd": "preview", "url": "http://x.example/a"})

    def test_a_refusal_is_reported(self):
        self.call.return_value = {"ok": False, "error": "boom"}
        self.assertEqual(self.run_cmd(main.preview_cmd, "http://x.example/a"),
                         (1, "sqlch: boom\n"))


class TestAddStreamUrl(Base):
    def test_a_known_url_is_reused(self):
        st = library.add_station(name="Mine", url="http://x.example/a")
        self.assertEqual(library.add_stream_url("http://x.example/a")["id"], st["id"])

    def test_two_streams_on_one_host_stay_apart(self):
        urls = ["http://h.example/a", "http://h.example/b", "http://h.example/b?x=1"]
        ids = [library.add_stream_url(u)["id"] for u in urls]
        self.assertEqual(len(set(ids)), 3)
        self.assertEqual([library.find_station(i)["url"] for i in ids], urls)


class TestClient(unittest.TestCase):
    def test_a_dead_daemons_socket_counts_as_not_running(self):
        for gone in (ConnectionRefusedError, FileNotFoundError):
            with mock.patch.object(client, "send", side_effect=gone):
                self.assertIsNone(client.call({"cmd": "ping"}))


if __name__ == "__main__":
    unittest.main()
