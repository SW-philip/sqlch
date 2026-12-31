"""How loud each station is, so they can all play at one level.

Streams carry no loudness tags and broadcasters differ by some 17 dB. The daemon
listens to a minute of each library station now and then, and a station plays with
the one fixed gain that brings it to TARGET. Nothing is compressed.

Measured per host, in loudness.json, by url."""

from __future__ import annotations

import json
import logging
import re
import subprocess
import threading
import time

from sqlch.core import library
from sqlch.core.paths import data_dir, write_private
from sqlch.core.urlcheck import is_stream_url

log = logging.getLogger(__name__)

TARGET = -18.0  # LUFS; what ReplayGain brings tagged music to
CEILING = -1.0  # dBTP; a quiet station is raised no further than its peaks allow
UNMEASURED = -10.0  # dB, until a station has been listened to
SILENCE = -45.0  # LUFS; quieter than this is a dead stream, not a quiet one

SECONDS = 60
SAMPLES = 5  # averaged, since a minute may catch the news or a ballad
BETWEEN_SAMPLES = 6 * 3600
BETWEEN_CHECKS = 30 * 86400  # once a station has all its samples
RETRY = 3600
PAUSE = 30


def _path():
    return data_dir() / "loudness.json"


def load() -> dict:
    try:
        data = json.loads(_path().read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def gain(url: str) -> float:
    """dB to play url at."""
    try:
        samples = load()[url.strip()]["samples"]
        level = sum(lufs for lufs, _peak in samples) / len(samples)
        peak = max(peak for _lufs, peak in samples)
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return UNMEASURED
    return round(min(TARGET - level, max(0.0, CEILING - peak)), 1)


def measure(url: str, seconds: int = SECONDS) -> tuple[float, float] | None:
    """(integrated LUFS, true peak dBTP), or None if it can't be heard."""
    if not is_stream_url(url):
        return None
    try:
        out = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostdin", "-rw_timeout", "10000000",
             "-t", str(seconds), "-i", url.strip(), "-vn",
             "-af", "ebur128=peak=true", "-f", "null", "-"],
            capture_output=True, text=True, errors="replace", timeout=seconds + 60).stderr
    except (OSError, subprocess.TimeoutExpired):
        return None
    summary = out.rpartition("Summary:")[2]
    level = re.search(r"I:\s+(-?[\d.]+) LUFS", summary)
    peak = re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary)
    if not level or not peak or float(level[1]) < SILENCE:
        return None
    return float(level[1]), float(peak[1])


def _due(entry: dict, now: float) -> bool:
    if len(entry.get("samples") or []) >= SAMPLES:
        return now - entry.get("at", 0) > BETWEEN_CHECKS
    return now - entry.get("at", 0) > (RETRY if entry.get("failed") else BETWEEN_SAMPLES)


def next_url(urls: list[str], data: dict, now: float) -> str | None:
    """The station to listen to: the least known of those that are due."""
    due = [u for u in urls if _due(data.get(u) or {}, now)]
    return min(due, key=lambda u: len((data.get(u) or {}).get("samples") or []), default=None)


def record(url: str, sample: tuple[float, float] | None, now: float) -> None:
    data = load()
    entry = data.get(url) or {}
    samples = entry.get("samples") or []
    if sample:
        samples = (samples + [list(sample)])[-SAMPLES:]
    data[url] = {"samples": samples, "at": now, **({} if sample else {"failed": True})}
    write_private(_path(), json.dumps(data, indent=2, sort_keys=True))


def tick() -> None:
    urls = [st["url"].strip() for st in library.list_stations() if is_stream_url(st.get("url"))]
    if url := next_url(urls, load(), time.time()):
        record(url, measure(url), time.time())


def _run() -> None:
    while True:
        time.sleep(PAUSE)
        try:
            tick()
        except Exception:
            log.exception("could not measure a station")


def start() -> None:
    threading.Thread(target=_run, daemon=True, name="loudness").start()
