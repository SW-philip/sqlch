from __future__ import annotations

import functools
import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse

from sqlch.core.paths import data_dir, locked, write_private
from sqlch.core.urlcheck import require_stream_url

LIBRARY_VERSION = 1


def _library_path() -> Path:
    return data_dir() / "library.json"


# ---- helpers ----

def _now() -> int:
    return int(time.time())


def _write(path: Path, data: dict):
    write_private(path, json.dumps(data, indent=2, sort_keys=True))


def _locked(fn):
    """The GUI edits library.json too (sqlch_gui/library.py), under this lock."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with locked(data_dir() / "library.lock"):
            return fn(*args, **kwargs)
    return wrapper


def _normalize_id(name: str) -> str:
    s = name.lower().strip()
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"[\s_-]+", "-", s)
    return s.strip("-")


def bury(lib: dict, station_id: str) -> None:
    """Take a station out, leaving a marker for sqlch-sync: without one it would
    come back from the other host."""
    lib["stations"] = [st for st in lib["stations"] if st["id"] != station_id]
    lib.setdefault("removed", {})[station_id] = _now()


def _default_library() -> dict:
    return {"version": LIBRARY_VERSION, "stations": []}


def _normalize_station(st: dict) -> dict:
    st = dict(st)
    st.setdefault("id", _normalize_id(st.get("name", "unknown")))
    st.setdefault("name", "Unknown")
    st.setdefault("category", None)
    st.setdefault("url", None)
    st.setdefault("tags", [])
    st.setdefault("notes", None)
    st.setdefault("added_at", _now())
    st.setdefault("last_played", None)
    st.setdefault("play_count", 0)
    st.setdefault("rb_uuid", None)
    st.setdefault("source", {"type": "manual", "origin": "user"})
    st.setdefault(
        "stream",
        {
            "codec": None,
            "bitrate": None,
            "country": None,
            "validated": False,
            "last_checked": None,
        },
    )
    return st


def next_station(current_id: str) -> dict | None:
    stations = list_stations()
    ids = [s["id"] for s in stations]
    if current_id not in ids:
        return stations[0] if stations else None
    idx = (ids.index(current_id) + 1) % len(stations)
    return stations[idx]


def prev_station(current_id: str) -> dict | None:
    stations = list_stations()
    ids = [s["id"] for s in stations]
    if current_id not in ids:
        return stations[-1] if stations else None
    idx = (ids.index(current_id) - 1) % len(stations)
    return stations[idx]


def last_played_station() -> dict | None:
    stations = list_stations()
    played = [s for s in stations if s.get("last_played")]
    return max(played, key=lambda s: s["last_played"]) if played else None


# ---- public API ----

def load() -> dict:
    path = _library_path()

    if not path.exists():
        lib = _default_library()
        _write(path, lib)
        return lib

    try:
        lib = json.loads(path.read_text())
    except Exception:
        lib = _default_library()

    lib.setdefault("version", LIBRARY_VERSION)
    lib.setdefault("stations", [])
    lib["stations"] = [_normalize_station(st) for st in lib["stations"]]

    return lib


def save(lib: dict):
    _write(_library_path(), lib)


def list_stations(category: str | None = None) -> list[dict]:
    lib = load()
    stations = lib["stations"]
    if category:
        stations = [st for st in stations if st.get("category") == category]
    return stations


def find_station(query: str) -> dict | None:
    q = query.lower()
    lib = load()

    for st in lib["stations"]:
        if st["id"] == q or st["name"].lower() == q:
            return st

    for st in lib["stations"]:
        if q in st["name"].lower():
            return st

    return None


@_locked
def add_station(
    *,
    name: str,
    url: str,
    category: str | None = None,
    tags: list[str] | None = None,
    stream: dict | None = None,
    source: dict | None = None,
    allow_existing: bool = False,
) -> dict:
    url = require_stream_url(url)
    lib = load()
    station_id = _normalize_id(name)

    existing = next((s for s in lib["stations"] if s["id"] == station_id), None)
    if existing:
        if allow_existing:
            return existing
        raise ValueError(
            f"Station ID collision: '{station_id}'. Rename the station or edit the existing one."
        )

    st = _normalize_station(
        {
            "id": station_id,
            "name": name,
            "url": url,
            "category": category,
            "tags": tags or [],
            "stream": stream or {},
            "source": source or {"type": "manual", "origin": "user"},
            "added_at": _now(),
        }
    )

    lib["stations"].append(st)
    lib.get("removed", {}).pop(station_id, None)
    save(lib)
    return st


@_locked
def update_station(station_id: str, updates: dict) -> dict:
    lib = load()

    for i, st in enumerate(lib["stations"]):
        if st["id"] == station_id:
            updates = dict(updates)
            updates.pop("id", None)
            if updates.get("url") is not None:
                updates["url"] = require_stream_url(updates["url"])
            st.update(updates, updated_at=_now())
            lib["stations"][i] = _normalize_station(st)
            save(lib)
            return lib["stations"][i]

    raise KeyError(f"Station '{station_id}' not found")


@_locked
def remove_station(station_id: str) -> bool:
    lib = load()
    if not any(st["id"] == station_id for st in lib["stations"]):
        return False

    bury(lib, station_id)
    save(lib)
    return True


@_locked
def record_play(station_id: str):
    lib = load()

    for st in lib["stations"]:
        if st["id"] == station_id:
            st["last_played"] = _now()
            st["play_count"] += 1
            save(lib)
            return


def add_discovered_station(st: dict) -> dict:
    """Add a station dict returned by RadioBrowser discovery to the library."""
    tags = st.get("tags") or ""
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]

    return add_station(
        name=st.get("name") or "Unknown",
        url=st["url"],
        tags=tags,
        stream={
            "codec": st.get("codec"),
            "bitrate": st.get("bitrate"),
            "country": st.get("country"),
            "validated": False,
            "last_checked": None,
        },
        source={"type": "radiobrowser", "origin": st.get("stationuuid")},
        allow_existing=True,
    )


def add_stream_url(url: str) -> dict:
    """The station for a bare stream URL, added under its host's name if new."""
    url = require_stream_url(url)
    stations = list_stations()
    for st in stations:
        if st["url"] == url:
            return st
    u = urlparse(url)
    host = u.netloc.rpartition("@")[2]
    taken = {st["id"] for st in stations}
    names = [host, f"{host} {u.path.strip('/').replace('/', ' ')}".strip()]
    names += [f"{names[1]} {n}" for n in range(2, len(stations) + 3)]
    name = next(n for n in names if _normalize_id(n) not in taken)
    return add_station(name=name, url=url)
