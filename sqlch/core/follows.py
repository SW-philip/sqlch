"""Favorites, followed YouTube channels and followed podcasts: small JSON files in data_dir().

The daemon is the only writer and the only one that quarantines a corrupt
file; the gui only reads. Every write replaces the file atomically, so
the gui can read these files directly without a lock."""

import json
import logging
import threading
import time

from sqlch.core.paths import data_dir, set_aside, write_private
from sqlch.core.urlcheck import is_http

log = logging.getLogger(__name__)

FAVORITES = "favorites.json"
FOLLOWS = "youtube_follows.json"
PODCASTS = "podcast_follows.json"

_lock = threading.Lock()  # serializes read-modify-write between daemon threads


def _path(name: str):
    return data_dir() / name


def _load(path) -> list:
    """Parse the store. FileNotFoundError -> []; a bad payload raises
    ValueError; any other OSError propagates."""
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return []
    if not isinstance(data, list):
        raise ValueError(f"{path.name} does not hold a list")
    return data


def _read(name: str) -> list:
    """Read-only view for any process: never renames or writes."""
    path = _path(name)
    try:
        return _load(path)
    except (OSError, ValueError) as e:
        log.error("can't read %s: %s", path, e)
        return []


def _read_for_write(name: str) -> list:
    """Daemon-side read under _lock. Corrupt content is moved aside under a
    unique name; other I/O errors raise rather than looking like an empty store."""
    path = _path(name)
    try:
        return _load(path)
    except ValueError as e:
        log.error("%s is unreadable (%s); moved to %s", path, e, set_aside(path).name)
        return []


def _write(name: str, rows: list) -> None:
    write_private(_path(name), json.dumps(rows, indent=2))


_BOOKKEEPING = ("updated_at", "removed")  # sqlch-sync merges on these


def _plain(r: dict) -> dict:
    return {k: v for k, v in r.items() if k not in _BOOKKEEPING}


def _put(name: str, key: str, row: dict) -> None:
    """Add a row unless it is there; over the tombstone if it was removed."""
    with _lock:
        rows = _read_for_write(name)
        old = [r for r in rows if isinstance(r, dict) and r.get(key) == row[key]]
        if any(not r.get("removed") for r in old):
            return
        rows = [r for r in rows if r not in old]
        rows.append({**row, "updated_at": time.time()})
        _write(name, rows)


def _bury(name: str, key: str, value: str) -> None:
    with _lock:
        rows = _read_for_write(name)
        for r in rows:
            if isinstance(r, dict) and r.get(key) == value and not r.get("removed"):
                r.update(removed=True, updated_at=time.time())
                _write(name, rows)
                return


# ---- favorites ----

def _is_fav(r, source: str) -> bool:
    return isinstance(r, dict) and r.get("source") == source and not r.get("removed")


def list_favorites(source: str) -> list[dict]:
    return [_plain(r) for r in _read(FAVORITES) if _is_fav(r, source)]


def favorite_ids(source: str) -> set[str]:
    return {r.get("id") for r in list_favorites(source)}


def toggle_favorite(item: dict) -> bool:
    key = (item.get("source"), item.get("id"))
    if not all(key):
        raise ValueError("a favorite needs a source and an id")
    now = time.time()
    with _lock:
        rows = _read_for_write(FAVORITES)
        for i, r in enumerate(rows):
            if isinstance(r, dict) and (r.get("source"), r.get("id")) == key:
                added = bool(r.get("removed"))
                # a tombstone, not a delete: sqlch-sync can only propagate
                # an un-favorite if the row survives
                rows[i] = ({**item, "updated_at": now} if added
                           else {**r, "removed": True, "updated_at": now})
                break
        else:
            added = True
            rows.append({**item, "updated_at": now})
        _write(FAVORITES, rows)
    return added


# ---- followed youtube channels ----

def list_follows() -> list[dict]:
    return [_plain(r) for r in _read(FOLLOWS) if isinstance(r, dict) and r.get("channel_id")
            and not r.get("removed")]


def followed_ids() -> set[str]:
    return {r["channel_id"] for r in list_follows()}


def follow(channel_id: str, name: str) -> None:
    _put(FOLLOWS, "channel_id", {"channel_id": channel_id, "name": name,
                                 "last_video_id": None, "last_checked": None})


def unfollow(channel_id: str) -> None:
    _bury(FOLLOWS, "channel_id", channel_id)


def record_seen(channel_id: str, video_id: str | None, checked: float) -> None:
    with _lock:
        rows = _read_for_write(FOLLOWS)
        for r in rows:
            if isinstance(r, dict) and r.get("channel_id") == channel_id:
                r["last_video_id"] = video_id
                r["last_checked"] = checked
                _write(FOLLOWS, rows)
                return


# ---- followed podcasts ----

def _text(v) -> str | None:
    return v if isinstance(v, str) and v else None


def _strings(v) -> list[str]:
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def list_podcasts() -> list[dict]:
    return [_plain(r) for r in _read(PODCASTS) if isinstance(r, dict) and is_http(r.get("feed_url"))
            and not r.get("removed")]


def followed_feeds() -> set[str]:
    return {r["feed_url"] for r in list_podcasts()}


def follow_podcast(item: dict) -> None:
    feed = item.get("feed_url")
    if not is_http(feed):
        raise ValueError("a followed podcast needs an http(s) feed_url")
    image = item.get("image")
    row = {"feed_url": feed, "title": _text(item.get("title")),
           "artist": _text(item.get("artist")), "genre": _text(item.get("genre")),
           "providers": _strings(item.get("providers")),
           "image": image if is_http(image) else None}
    _put(PODCASTS, "feed_url", row)


def unfollow_podcast(feed_url: str) -> None:
    _bury(PODCASTS, "feed_url", feed_url)
