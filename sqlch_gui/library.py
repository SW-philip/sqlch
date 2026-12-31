"""The GUI's side of the station library: edits, groups, favorites and the FM
frequency every station is given."""

import functools
import json
import random
import re
import time

from sqlch.core.library import bury
from sqlch.core.paths import locked, write_private
from . import FREQ_CACHE_JSON, LIBRARY_JSON

_KNOWN_FREQUENCIES: dict[str, float] = {
    "wxpn": 88.5,
    "wrti": 90.1,
    "whyy": 90.9,
    "wmmr": 93.3,
    "wip": 94.1,
    "wusl": 98.9,
    "wmgk": 102.9,
    "wnrw": 105.7,
}

_PHILLY_FREQ_POOL: list[float] = [
    88.1, 88.5, 88.9, 89.3, 89.7, 90.1, 90.5, 90.9, 91.3, 91.7,
    92.1, 92.5, 92.9, 93.3, 93.7, 94.1, 94.5, 94.9, 95.3, 95.7,
    96.1, 96.5, 96.9, 97.3, 97.7, 98.1, 98.5, 98.9, 99.3, 99.7,
    100.1, 100.5, 100.9, 101.1, 101.5, 101.9, 102.1, 102.5, 102.9, 103.3,
    103.9, 104.5, 105.3, 106.1, 106.5, 107.1, 107.9,
]


def _load_library() -> dict:
    if not LIBRARY_JSON.exists():
        return {"stations": []}
    try:
        return json.loads(LIBRARY_JSON.read_text())
    except Exception:
        return {"stations": []}


def _save_library(data: dict):
    LIBRARY_JSON.parent.mkdir(parents=True, exist_ok=True)
    write_private(LIBRARY_JSON, json.dumps(data, indent=2))


def _locked(fn):
    """The daemon and CLI edit library.json too (sqlch/core/library.py), under
    this lock."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with locked(LIBRARY_JSON.parent / "library.lock"):
            return fn(*args, **kwargs)
    return wrapper


def _load_freq_cache() -> dict[str, float]:
    if not FREQ_CACHE_JSON.exists():
        return {}
    try:
        return json.loads(FREQ_CACHE_JSON.read_text())
    except Exception:
        return {}


def _save_freq_cache(cache: dict[str, float]):
    FREQ_CACHE_JSON.parent.mkdir(parents=True, exist_ok=True)
    FREQ_CACHE_JSON.write_text(json.dumps(cache, indent=2))


def _assign_frequency(station_id: str) -> float | None:
    for k, v in _KNOWN_FREQUENCIES.items():
        if k in station_id.lower():
            return v

    cache = _load_freq_cache()
    if station_id in cache:
        return cache[station_id]

    lib = _load_library()
    used = {s.get("frequency") for s in lib.get("stations", []) if s.get("frequency")}

    for f in _PHILLY_FREQ_POOL:
        if f not in used:
            cache[station_id] = f
            _save_freq_cache(cache)
            return f

    f = round(random.uniform(87.5, 108.0), 1)
    cache[station_id] = f
    _save_freq_cache(cache)
    return f


def get_station_list() -> list[dict]:
    """Every station, with a frequency and defaults for whatever is missing."""
    lib = _load_library()
    stations = lib.get("stations", [])
    for s in stations:
        if not s.get("frequency"):
            s["frequency"] = _assign_frequency(s["id"])
        s.setdefault("group", "Unsorted")
        s.setdefault("favorite", False)
    return stations


def station_id(name: str, url: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]", "", name.lower().replace(" ", "_"))
    return slug or "station_" + str(abs(hash(url)) % 10000)


@_locked
def add_url(name: str, url: str) -> str | None:
    """Add a station. Returns an error message, or None when it worked."""
    if not name or not url:
        return "Name and URL are required"
    sid = station_id(name, url)

    lib = _load_library()
    if any(s["id"] == sid for s in lib["stations"]):
        return f"Station '{name}' already exists"

    freq = _assign_frequency(sid)
    new_station = {
        "id": sid,
        "name": name,
        "url": url,
        "frequency": freq,
        "group": "Unsorted",
        "added_at": int(time.time()),
    }
    lib["stations"].append(new_station)
    lib.get("removed", {}).pop(sid, None)
    _save_library(lib)
    return None


@_locked
def update(station_id: str, name: str, url: str) -> bool:
    lib = _load_library()
    for s in lib["stations"]:
        if s["id"] == station_id:
            s["name"] = name
            s["url"] = url
            s["updated_at"] = int(time.time())  # sqlch-sync: the newest edit wins
            _save_library(lib)
            return True
    return False


@_locked
def remove(station_id: str) -> bool:
    lib = _load_library()
    if not any(s["id"] == station_id for s in lib["stations"]):
        return False
    bury(lib, station_id)
    _save_library(lib)
    return True


@_locked
def set_frequency(station_id: str, new_freq: float) -> bool:
    lib = _load_library()
    for s in lib["stations"]:
        if s["id"] == station_id:
            s["frequency"] = round(float(new_freq), 1)
            s["updated_at"] = int(time.time())  # sqlch-sync: the newest edit wins
            _save_library(lib)
            cache = _load_freq_cache()
            cache[station_id] = s["frequency"]
            _save_freq_cache(cache)
            return True
    return False


@_locked
def set_group(station_id: str, group: str) -> bool:
    lib = _load_library()
    for s in lib["stations"]:
        if s["id"] == station_id:
            s["group"] = group.strip() if group.strip() else "Unsorted"
            s["updated_at"] = int(time.time())  # sqlch-sync: the newest edit wins
            _save_library(lib)
            return True
    return False


@_locked
def set_favorite(station_id: str, is_favorite: bool) -> bool:
    lib = _load_library()
    for s in lib["stations"]:
        if s["id"] == station_id:
            s["favorite"] = bool(is_favorite)
            s["updated_at"] = int(time.time())  # sqlch-sync: the newest edit wins
            _save_library(lib)
            return True
    return False


@_locked
def backfill_freqs():
    """Give every station that lacks one a frequency."""
    lib = _load_library()
    changed = False
    for station in lib["stations"]:
        if station.get("frequency") is None:
            freq = _assign_frequency(station["id"])
            if freq is not None:
                station["frequency"] = freq
                changed = True
    if changed:
        _save_library(lib)


def get_collapsed_groups() -> list[str]:
    return list(_load_library().get("collapsed_groups", []))


@_locked
def set_collapsed_groups(names: list[str]):
    lib = _load_library()
    lib["collapsed_groups"] = list(names)
    _save_library(lib)
