"""ICY titles, the enrichment cache and cover art."""

import hashlib
import html
import json
import re
import subprocess
import threading
import urllib.request
from pathlib import Path

from sqlch.core.tracks import split_title, track_key
from . import COVERS_DIR, ENRICHED_JSON
from .daemon import mpv_get_property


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


def download_cover(url: str, dest_path: Path) -> bool:
    try:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "sqlch-gui/1.0"})
        with urllib.request.urlopen(req, timeout=3) as response:
            dest_path.write_bytes(response.read())
        return True
    except Exception:
        return False


def _strip_live_qualifier(title: str) -> str:
    if not title:
        return ""
    return re.sub(
        r"\s*[\(\[][^\]\)]*live[^\]\)]*[\)\]]", "", title, flags=re.IGNORECASE
    ).strip()


def _resolve_cover_entry(artist: str, title: str) -> str | None:
    if not artist or not title:
        return None
    clean_t = _strip_live_qualifier(title)
    h = hashlib.md5(f"{artist.lower()}|{clean_t.lower()}".encode()).hexdigest()
    local_path = COVERS_DIR / f"{h}.jpg"
    if local_path.exists():
        return str(local_path)
    return None


def run_enrich(artist: str, title: str):
    if not artist or not title:
        return
    try:
        from sqlch.core.enrich import enrich_track
        threading.Thread(target=enrich_track, args=(artist, title), daemon=True).start()
    except Exception:
        pass


def _mpv_track() -> tuple[str | None, str | None]:
    d = mpv_get_property("metadata") or {}
    icy = d.get("icy-title") or d.get("title")
    return parse_icy(icy) if icy else (None, None)


def _playerctl_track() -> tuple[str | None, str | None]:
    try:
        r = subprocess.run(
            ["playerctl", "-p", "mpv", "metadata", "--format", "{{title}}"],
            capture_output=True,
            text=True,
            timeout=0.5,
        )
        if r.returncode == 0 and r.stdout.strip():
            return parse_icy(r.stdout.strip())
    except Exception:
        pass
    return None, None


def get_icy_track() -> tuple[str | None, str | None]:
    a, t = _mpv_track()
    if a or t:
        return a, t
    return _playerctl_track()


def get_icy_genre() -> str | None:
    d = mpv_get_property("filtered-metadata") or {}
    return d.get("icy-genre") or d.get("genre") or d.get("icy-name") or None


def get_enriched_meta(artist: str, title: str) -> dict | None:
    if not artist or not title or not ENRICHED_JSON.exists():
        return None
    try:
        data = json.loads(ENRICHED_JSON.read_text())
        return data.get(track_key(artist, _strip_live_qualifier(title)))
    except Exception:
        return None


def get_cover_info(artist: str, title: str) -> tuple[str | None, str | None]:
    local = _resolve_cover_entry(artist, title)
    if local:
        return local, "local"
    meta = get_enriched_meta(artist, title)
    if meta and meta.get("cover"):
        return meta["cover"], "remote"
    return None, None
