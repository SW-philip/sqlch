"""ICY titles, the enrichment cache and cover art."""

import hashlib
import json
import re
import threading
import urllib.request
from pathlib import Path

from sqlch.core.tracks import parse_icy, track_key
from . import COVERS_DIR, ENRICHED_JSON
from .daemon import mpv_get_property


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


def cover_path(artist: str, title: str) -> Path:
    """Where a track's cover is kept; a live version shares the studio one's."""
    clean = _strip_live_qualifier(title)
    h = hashlib.md5(f"{artist.lower()}|{clean.lower()}".encode()).hexdigest()
    return COVERS_DIR / f"{h}.jpg"


def run_enrich(artist: str, title: str):
    if not artist or not title:
        return
    try:
        from sqlch.core.enrich import enrich_track
        threading.Thread(target=enrich_track, args=(artist, title), daemon=True).start()
    except Exception:
        pass


def get_icy_track() -> tuple[str | None, str | None]:
    """The stream's own title. Not mpv's media-title or MPRIS title: those
    fall back to the url's filename until the station sends one."""
    d = mpv_get_property("metadata") or {}
    icy = d.get("icy-title") or d.get("title")
    return parse_icy(icy) if icy else (None, None)


def get_icy_genre() -> str | None:
    d = mpv_get_property("filtered-metadata") or {}
    return d.get("icy-genre") or d.get("genre") or d.get("icy-name") or None


def get_enriched_meta(artist: str, title: str) -> dict | None:
    if not artist or not title or not ENRICHED_JSON.exists():
        return None
    try:
        data = json.loads(ENRICHED_JSON.read_text())
        # the cache is keyed by the title as sent
        return (data.get(track_key(artist, title))
                or data.get(track_key(artist, _strip_live_qualifier(title))))
    except Exception:
        return None


def get_cover_info(artist: str, title: str) -> tuple[str | None, str | None]:
    if not artist or not title:
        return None, None
    local = cover_path(artist, title)
    if local.exists():
        return str(local), "local"
    meta = get_enriched_meta(artist, title)
    if meta and meta.get("cover"):
        return meta["cover"], "remote"
    return None, None
