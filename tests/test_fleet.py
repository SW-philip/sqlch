import io
import json
from unittest import mock

from sqlch_gui import fleet


def _reply(body):
    return mock.MagicMock(__enter__=lambda s: io.BytesIO(json.dumps(body).encode()),
                          __exit__=lambda *a: False)


def test_unset_bridge_never_calls_out(monkeypatch):
    monkeypatch.setattr(fleet, "BRIDGE_URL", "")
    with mock.patch("urllib.request.urlopen") as urlopen:
        assert fleet.remote_playing() is None
        assert fleet.send("surface", {"cmd": "stop"}) is None
    urlopen.assert_not_called()


def test_remote_playing_skips_self_idle_and_unreachable(monkeypatch):
    monkeypatch.setattr(fleet, "BRIDGE_URL", "http://127.0.0.1:1")
    playing = {"ok": True, "current": {"type": "station", "item": {"name": "YNOT"}}}
    body = {"self": "desktop", "hosts": {
        "desktop": playing,
        "retro": {"ok": False, "error": "timed out"},
        "pi": {"ok": True, "current": None},
        "surface": playing,
    }}
    with mock.patch("urllib.request.urlopen", return_value=_reply(body)):
        assert fleet.remote_playing() == ("surface", playing)


def test_bridge_down_is_none(monkeypatch):
    monkeypatch.setattr(fleet, "BRIDGE_URL", "http://127.0.0.1:1")
    with mock.patch("urllib.request.urlopen", side_effect=OSError("refused")):
        assert fleet.remote_playing() is None


def test_send_names_the_host(monkeypatch):
    monkeypatch.setattr(fleet, "BRIDGE_URL", "http://127.0.0.1:1")
    with mock.patch("urllib.request.urlopen", return_value=_reply({"ok": True})) as urlopen:
        assert fleet.send("surface", {"cmd": "stop"}) == {"ok": True}
    req = urlopen.call_args.args[0]
    assert req.full_url == "http://127.0.0.1:1/command"
    assert json.loads(req.data) == {"cmd": "stop", "host": "surface"}
