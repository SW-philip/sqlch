from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

import requests

from sqlch.core import spoti
from sqlch.core.paths import cache_dir, locked, write_private
from sqlch.core.tracks import track_key

log = logging.getLogger(__name__)

CACHE_TTL = 60 * 60 * 24 * 30  # 30 days
RETRY_AFTER = 60 * 60  # when Spotify failed, rather than found nothing

# a result with more of these filled in replaces one with fewer
_QUALITY_FIELDS = ('album', 'year', 'cover', 'genres', 'isrc')


def _cache_file() -> Path:
    return cache_dir() / "enriched.json"


def _now() -> int:
    return int(time.time())


def _empty_result(artist: str, track: str) -> dict[str, Any]:
    return {
        'artist': artist,
        'track': track,
        'album': None,
        'year': None,
        'cover': None,
        'genres': [],
        'tracklist': [],
        'duration_ms': None,
        'source': 'unknown',
        'ts': _now(),
    }


def _quality_score(result: dict[str, Any]) -> int:
    return sum(bool(result.get(f)) for f in _QUALITY_FIELDS)


def _is_stale(result: dict[str, Any]) -> bool:
    return (_now() - result.get('ts', 0)) > CACHE_TTL


def _load_cache() -> dict[str, Any]:
    try:
        return json.loads(_cache_file().read_text())
    except Exception:
        return {}


def _save_cache(db: dict[str, Any]) -> None:
    write_private(_cache_file(), json.dumps(db, indent=2))


def _enrich_musicbrainz(artist: str, track: str) -> dict[str, Any]:
    base = _mb_base_url()
    result: dict[str, Any] = {}
    try:
        r = requests.get(
            f'{base}/recording/',
            params={
                'query': f'artist:"{artist}" AND recording:"{track}"',
                'fmt': 'json',
                'limit': 1,
            },
            headers={'User-Agent': 'sqlch/1.0'},
            timeout=8,
        )
        r.raise_for_status()
        data = r.json()
        recs = data.get('recordings') or []
        if not recs:
            return result

        rec = recs[0]
        releases = rec.get('releases') or []
        if releases:
            rel = releases[0]
            result['album'] = rel.get('title')
            if rel.get('date'):
                result['year'] = rel['date'].split('-')[0]

        genres = _mb_genres_for_recording(rec.get('id'))
        if genres:
            result['genres'] = genres

        if rec.get('length'):
            result['duration_ms'] = rec['length']

        result['source'] = 'musicbrainz'

    except Exception:
        pass

    return result


_UUID = re.compile(r"^[0-9a-fA-F-]{36}$")


def _mb_base_url() -> str:
    return os.environ.get("SQLCH_MUSICBRAINZ_BASE", "https://musicbrainz.org/ws/2")


def _mb_genres_for_recording(recording_id: str | None) -> list:
    """The recording's five most-voted genres, falling back to its tags."""
    if not recording_id or not _UUID.match(recording_id):
        return []
    try:
        base = _mb_base_url()
        r = requests.get(
            f'{base}/recording/{recording_id}',
            params={'fmt': 'json', 'inc': 'tags+genres'},
            headers={'User-Agent': 'sqlch/1.0'},
            timeout=8,
        )
        r.raise_for_status()
        data = r.json()

        genres_with_votes = [
            g for g in (data.get('genres') or data.get('tags') or [])
            if g.get('count', 0) > 0
        ]
        genres_with_votes.sort(key=lambda g: g.get('count', 0), reverse=True)
        return [g['name'] for g in genres_with_votes[:5]]

    except Exception:
        return []


def enrich_track(artist: str, track: str) -> dict[str, Any]:
    """Track metadata from the cache, else Spotify, else MusicBrainz. One
    lookup at a time: the daemon and the GUI ask about the same track at once,
    and whoever waited finds it cached."""
    with locked(cache_dir() / "enriched.lock"):
        return _enrich_track(artist, track)


def _enrich_track(artist: str, track: str) -> dict[str, Any]:
    db = _load_cache()
    key = track_key(artist, track)
    cached = db.get(key)

    # Entries cached before tracklists carried duration_ms are refetched
    # rather than served for the rest of their TTL.
    cached_tracklist = cached.get('tracklist') if cached else None
    if (
        cached
        and not _is_stale(cached)
        and cached_tracklist is not None
        and (not cached_tracklist or 'duration_ms' in cached_tracklist[0])
    ):
        cached['source'] = 'cache'
        return cached

    base = _empty_result(artist, track)

    sp, failed = None, False
    try:
        sp = spoti.enrich(artist, track)
    except Exception as e:
        failed = True
        log.warning("spotify lookup failed: %s", e)
    if sp:
        base.update({
            'artist':    sp['artist'],
            'track':     sp['track'],
            'album':     sp.get('album'),
            'year':      sp.get('year'),
            'cover':     sp.get('art_url'),
            'genres':    sp.get('genres', []),
            'album_id':  sp.get('album_id'),
            'tracklist': sp.get('tracklist', []),
            'duration_ms': sp.get('duration_ms'),
            'source':    'spotify',
        })
    else:
        mb = _enrich_musicbrainz(artist, track)
        for k, v in mb.items():
            if v is not None:
                base[k] = v

    base['ts'] = _now() - (CACHE_TTL - RETRY_AFTER if failed else 0)

    if cached is None or _quality_score(base) >= _quality_score(cached):
        db[key] = base
        _save_cache(db)
    else:
        # keep the richer entry, but reset its TTL so we don't retry every time
        cached['ts'] = _now()
        db[key] = cached
        _save_cache(db)
        cached['source'] = 'cache'
        return cached

    return base
