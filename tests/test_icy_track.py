from unittest.mock import patch

from sqlch_gui import metadata


def _track(props):
    with patch.object(metadata, "mpv_get_property", return_value=props):
        return metadata.get_icy_track()


def test_track_comes_from_the_icy_title():
    assert _track({"icy-title": "Tensnake - Selfish"}) == ("Tensnake", "Selfish")


def test_no_track_until_the_station_sends_one():
    """mpv's MPRIS title is the url's filename until then ("poptron-128-mp3"),
    which must not be read as artist and title."""
    with patch("subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = "poptron-128-mp3\n"
        assert _track(None) == (None, None)
        assert _track({"icy-name": "PopTron", "icy-br": "128"}) == (None, None)
