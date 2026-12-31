import pytest

from sqlch.core.tracks import is_station_ident


@pytest.mark.parametrize("artist, title, station", [
    ("SomaFM", "PopTron2", "SomaFM PopTron"),
    ("SomaFM Begathon", "Black Tshirt Promo 35", "SomaFM PopTron"),
    ("90s90s", "DIGITAL WEB", "90s90s"),
    ("Big R Radio", "We’ll be right back after this message", "Big R Radio - 80s & 90s"),
    ("Adwtag_60000", "Big R Radio - We’ll be right back", "Something Else"),
    (None, "SomaFM PopTron", "SomaFM PopTron"),
])
def test_idents(artist, title, station):
    assert is_station_ident(artist, title, station)


@pytest.mark.parametrize("artist, title, station", [
    ("Tensnake", "Selfish", "SomaFM PopTron"),
    ("The Cure", "Lullaby", "The Cure Radio"),
    ("Radio Free Alice", "Lunch Money", "Radio Caprice - Alt Country"),
    ("Radiohead", "Blow Out", "Radio Paradise"),
    ("Urban Verbs", "Subways", "Urban"),
    ("beabadoobee", "Radio", "XPN Radio"),
    (None, "Lullaby", "YNOT Radio"),
    ("Tensnake", "Selfish", None),
])
def test_tracks(artist, title, station):
    assert not is_station_ident(artist, title, station)
