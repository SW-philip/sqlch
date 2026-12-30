"""ICY title splitting and the enrichment cache key. Stdlib only: the gui env
has no requests, so it can't import these from player or enrich."""

import html
import re


def split_title(title: str) -> tuple[str | None, str | None]:
    """"Artist - Track" -> (artist, track); a title with no dash is all track."""
    if " - " in title:
        artist, track = title.split(" - ", 1)
    elif "-" in title:
        artist, track = title.split("-", 1)
    else:
        return None, title.strip()
    return artist.strip() or None, track.strip() or None


def _parse_iheart(title: str) -> tuple[str | None, str | None]:
    """iHeart wraps titles in tracking attrs: Artist - text="Song" song_spot="M" ..."""
    spot = re.search(r'song_spot="(\w)"', title)
    if spot and spot.group(1).upper() != "M":
        return None, None  # promo/ad spot, not music
    song_m = re.search(r'text="([^"]*)"', title)
    artist_m = re.match(r'^(.*?)\s*-\s*text=', title)
    song = song_m.group(1).strip() if song_m else ""
    artist = artist_m.group(1).strip() if artist_m else ""
    if not artist and not song:
        return None, None
    return artist or None, song or None


def parse_icy(title: str) -> tuple[str | None, str | None]:
    if not title:
        return None, None
    title = html.unescape(title)
    if "song_spot=" in title:
        return _parse_iheart(title)
    return split_title(title)


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


def track_key(artist: str, track: str) -> str:
    return f"{_norm(artist)}::{_norm(track)}"
