import unittest
from unittest import mock

from sqlch.tui import app as tui

STATIONS = [{"id": "kexp", "name": "KEXP", "url": "http://x.example/k"},
            {"id": "wxpn", "name": "WXPN", "url": "http://x.example/w"}]
FOUND = [{"name": "One", "url": "http://x.example/1"}, {"name": "Two", "url": "http://x.example/2"}]


class TestTui(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        self.sent = []
        self.running = True
        mock.patch.object(tui.client, "call", self.call).start()
        self.player = mock.patch.object(tui, "player").start()
        self.player.now_playing_info.return_value = {"status": "stopped"}
        mock.patch.object(tui.library, "list_stations", return_value=STATIONS).start()
        mock.patch.object(tui.library, "add_discovered_station",
                          side_effect=lambda st: {**st, "id": st["name"].lower()}).start()
        mock.patch.object(tui.curation, "states", return_value={}).start()
        mock.patch.object(tui, "rb_search", return_value=FOUND).start()

    def call(self, msg, timeout=None):
        if not self.running:
            return None
        if msg["cmd"] != "status":
            self.sent.append(msg)
        return {"ok": True, "now": {"status": "stopped"}}

    async def press(self, pilot, widget, *keys):
        self.sent.clear()
        widget.focus()
        await pilot.press(*keys)
        await pilot.pause(0.2)
        return self.sent

    async def test_keys_drive_the_daemon(self):
        app = tui.SQLCH()
        async with app.run_test() as pilot:
            await self.press(pilot, app.search, "o")
            await pilot.pause(1.0)
            self.assertEqual(app.results.option_count, 2)
            self.assertEqual(await self.press(pilot, app.results, "home", "down", "enter"),
                             [{"cmd": "play", "query": "two"}])
            self.assertEqual(await self.press(pilot, app.results, "space"), [{"cmd": "pause"}])
            self.assertEqual(app.results.selected, [])
            await self.press(pilot, app.results, "x")
            self.assertEqual(app.results.selected, ["http://x.example/2"])
            self.assertEqual((await self.press(pilot, app.results, "p"))[0]["url"],
                             "http://x.example/2")
            self.assertEqual(await self.press(pilot, app.library_view, "down", "down", "enter"),
                             [{"cmd": "play", "query": "wxpn"}])
            self.assertEqual(await self.press(pilot, app.library_view, "s"), [{"cmd": "stop"}])
            self.player.stop.assert_not_called()

    async def test_without_a_daemon_it_plays_by_itself(self):
        self.running = False
        app = tui.SQLCH()
        async with app.run_test() as pilot:
            await self.press(pilot, app.library_view, "down", "down", "enter")
            self.player.play_station.assert_called_once_with(STATIONS[1])


if __name__ == "__main__":
    unittest.main()
