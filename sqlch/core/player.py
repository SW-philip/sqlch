from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from sqlch.core import curation, enrich, handoff, library, loudness, notify
from sqlch.core.paths import runtime_dir
from sqlch.core.tracks import parse_icy
from sqlch.core.urlcheck import is_stream_url, require_stream_url
from sqlch.sources.base import Target, make_item
from sqlch.sources.youtube import ytdlp_path


# ---- runtime + mpv plumbing ----

def mpv_socket() -> Path:
    return runtime_dir() / "mpv.sock"


def mpv_bin() -> str:
    return os.environ.get("MPV_BIN", "mpv")


def mpris_plugin() -> str | None:
    return os.environ.get("SQLCH_MPRIS_PLUGIN")


# ---- state ----

_current: dict[str, Any] | None = None
_handoff_seen_playing = False  # the current handoff item was observed playing
_item_started: float | None = None  # monotonic time play_target last started an mpv item
_target: Target | None = None  # what _current was started from, for mpv items
_queued: dict[str, Any] | None = None  # the item mpv plays next by itself, see enqueue()
_preview_timer: threading.Timer | None = None
_preview: dict[str, Any] | None = None  # url, over (the main stream); proc and ended if over
PREVIEW_GRACE = 8  # seconds a preview may take to connect
_duck_lock = threading.Lock()
_ducks = 0  # previews playing over the main stream
_duck_from = 100  # its volume before the first of them
_metadata_thread: threading.Thread | None = None
_metadata_stop = threading.Event()
# (stream position, raw icy title) per ICY change, keyed by where in the
# buffer the title arrived so it can be replayed against the playhead.
_icy_log: list[tuple[float, str]] = []
_ICY_LOG_MAX = 500


# ---- mpv IPC ----

def _mpv_ipc(cmd: dict[str, Any], timeout: float = 0.5) -> dict[str, Any] | None:
    sock = mpv_socket()
    if not sock.exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(sock))
            s.sendall((json.dumps(cmd) + "\n").encode())
            for line in s.makefile("rb"):
                resp = json.loads(line)
                if "event" not in resp:  # mpv sends events to every client, unasked
                    return resp
    except Exception:
        return None
    return None


def mpv_get(prop: str) -> Any:
    resp = _mpv_ipc({"command": ["get_property", prop]})
    if resp and resp.get("error") == "success":
        return resp.get("data")
    return None


def mpv_command(*parts: Any) -> None:
    _mpv_ipc({"command": list(parts)})


def mpv_set_userdata(key: str, value: Any) -> None:
    if value is None:
        return
    mpv_command("set_property_string", f"user-data/{key}", str(value))


def _wait_for_ipc(timeout: float = 2.0) -> bool:
    start = time.time()
    while time.time() - start < timeout:
        if mpv_socket().exists():
            if _mpv_ipc({"command": ["get_property", "pid"]}):
                return True
        time.sleep(0.05)
    return False


# ---- volume fade ----

def _fade_volume(target: int, steps: int = 20, duration: float = 1.0) -> None:
    current_vol = mpv_get("volume")
    if current_vol is None:
        return
    current_vol = float(current_vol)
    step_size = (target - current_vol) / steps
    delay = duration / steps
    for _ in range(steps):
        current_vol += step_size
        mpv_command("set_property", "volume", max(0, min(100, int(current_vol))))
        time.sleep(delay)


# ---- metadata / enrichment ----

def mpv_set_metadata(key: str, value: Any) -> None:
    if value is None:
        return
    mpv_command("set_property_string", f"metadata/{key}", str(value))


def _apply_enrichment_now(artist: str | None, track: str, station_name: str) -> None:
    meta = enrich.enrich_track(artist or "", track)
    album = meta.get("album") or station_name
    year = meta.get("year")
    genres = meta.get("genres")

    mpv_set_metadata("title", track)
    if artist:
        mpv_set_metadata("artist", artist)
    mpv_set_metadata("album", album)
    if year:
        mpv_set_metadata("date", year)
    if genres:
        mpv_set_metadata("genre", ", ".join(genres))

    mpv_set_userdata("title", track)
    if artist:
        mpv_set_userdata("artist", artist)
    mpv_set_userdata("album", album)
    if year:
        mpv_set_userdata("date", year)
    if genres:
        mpv_set_userdata("genre", ", ".join(genres))


def _log_icy(icy: str) -> None:
    ts = timeshift()
    _icy_log.append((ts["end"] if ts else 0.0, icy))
    del _icy_log[:-_ICY_LOG_MAX]


def title_at(pos: float) -> str | None:
    """Title that was playing at stream position pos. Before the first logged
    change the earliest known title is the best guess."""
    if not _icy_log:
        return None
    chosen = _icy_log[0]
    for entry in _icy_log:
        if entry[0] <= pos:
            chosen = entry
        else:
            break
    return chosen[1]


def displayed_title() -> str | None:
    ts = timeshift()
    return title_at(ts["pos"]) if ts else None


def _watch_metadata(station_name: str, station_id: str | None, stopped: threading.Event) -> None:
    last_seen: str | None = None
    _mpv_ipc({"command": ["observe_property", 1, "metadata"]})

    while not stopped.is_set():
        meta = mpv_get("metadata")
        if not meta:
            time.sleep(0.5)
            continue
        icy = meta.get("icy-title") or meta.get("title")
        if icy and icy != last_seen:
            last_seen = icy
            artist, track = parse_icy(icy)
            _log_icy(icy)
            if track:
                try:  # first: enrichment waits on the network, a track cut can't
                    from sqlch.core import recorder
                    recorder.on_track_change(artist, track)
                except Exception:
                    pass
                if station_id:
                    try:
                        curation.record_heard(station_id, icy)
                    except Exception:
                        pass
                try:
                    _apply_enrichment_now(artist, track, station_name)
                except Exception:
                    pass
        time.sleep(0.5)


# ---- process lifecycle ----

def _send_quit() -> None:
    if not mpv_socket().exists():
        return
    try:
        _mpv_ipc({"command": ["quit"]}, timeout=0.3)
    except Exception:
        pass


def _cleanup_socket() -> None:
    sock = mpv_socket()
    try:
        if sock.exists():
            sock.unlink()
    except Exception:
        pass


def _kill_existing() -> None:
    global _metadata_thread
    _metadata_stop.set()
    _send_quit()
    _cleanup_socket()
    sock = mpv_socket()
    subprocess.run(
        ["pkill", "-f", f"mpv.*{sock}"],
        stderr=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        check=False,
    )
    _metadata_thread = None


# One hour of 320 kbps is ~144 MB; forward and back together never exceed an hour.
TIMESHIFT_SECS = 3600
TIMESHIFT_BYTES = 160 * 1024 * 1024
# dB for audio without ReplayGain tags; stations have their own (loudness.py). Tagged loud masters get
# about this much taken off, so without it everything else would be far louder.
UNTAGGED_GAIN = -10
LIVE_MARGIN = 1.0  # seeking exactly to the edge stalls on a live stream
LOAD_GRACE = 3.0  # an idle mpv this long after starting an item means it failed to load
HANDOFF_END_MARGIN = 1.0  # an external player this close to the end counts as finished


def _ytdl_path(url: str) -> str | None:
    if not url.startswith(("https://www.youtube.com/", "https://youtu.be/")):
        return None
    return ytdlp_path()


def _mpv_args(url: str, *, video: bool = False, preview: bool = False,
              timeshift: bool = False, headers: tuple = (),
              start: float | None = None, gain: float = UNTAGGED_GAIN) -> list[str]:
    args: list[str] = [
        mpv_bin(),
        "--load-unsafe-playlists=no",
        f"--input-ipc-server={mpv_socket()}",
        "--idle=yes",
        "--keep-open=yes",
        "--force-window=yes" if video else "--force-window=no",
        "--no-terminal",
        "--cache=yes",
    ]
    mpris = mpris_plugin()
    if mpris:
        args.insert(2, f"--script={mpris}")
    if video:
        args += ["--wayland-app-id=sqlch-video", "--hwdec=auto-safe"]
    else:
        # prefetch opens the item enqueue() appended before the current one ends
        args += ["--no-video", "--prefetch-playlist=yes", "--replaygain=album",
                 f"--replaygain-fallback={gain:g}"]
    if preview:
        args.append("--volume=60")
    if start:
        args.append(f"--start={float(start):.1f}")
    args += [f"--http-header-fields-append={h}" for h in headers]
    ytdl = _ytdl_path(url)
    if ytdl:
        # mpv's ytdl hook only searches its own PATH, which the daemon's may lack
        args.append(f"--script-opts=ytdl_hook-ytdl_path={ytdl}")
        if video:
            # uncapped yt-dlp picks 4K/AV1, which software-decodes and drops frames on the surface
            args.append("--ytdl-format=bestvideo[height<=1080][vcodec!*=av01]+bestaudio/best[height<=1080]")
    else:
        # only youtube links need yt-dlp; don't let it chew on arbitrary hosts
        args.append("--ytdl=no")
    if timeshift:
        args += [f"--cache-secs={TIMESHIFT_SECS}",
                 f"--demuxer-max-bytes={TIMESHIFT_BYTES}",
                 f"--demuxer-max-back-bytes={TIMESHIFT_BYTES}"]
    args += ["--", url]
    return args


def _spawn_mpv(url: str, *, video: bool = False, preview: bool = False,
               timeshift: bool = False, headers: tuple = (),
               start: float | None = None, gain: float = UNTAGGED_GAIN) -> None:
    mpv_socket().parent.mkdir(parents=True, exist_ok=True)
    args = _mpv_args(url, video=video, preview=preview, timeshift=timeshift,
                     headers=headers, start=start, gain=gain)

    proc = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    # killed via its socket/pid elsewhere; without a wait() the daemon leaves a zombie
    threading.Thread(target=proc.wait, daemon=True).start()


# ---- public API ----

def stop(notify_user: bool = True) -> None:
    global _current, _target, _queued, _preview, _preview_timer
    if _preview_timer:
        _preview_timer.cancel()
        _preview_timer = None
    _end_ducked()
    _preview = None
    from sqlch.core import recorder
    recorder.stop()  # no-op {'ok': False} when idle
    if _current and _current.get("handoff"):
        handoff.stop(_current["handoff"])
    _kill_existing()
    _current = _target = _queued = None
    if notify_user:
        notify.notify("sqlch", "Playback stopped")


def pause() -> None:
    if _current and _current.get("handoff"):
        handoff.toggle(_current["handoff"])
        return
    if not mpv_socket().exists():
        return
    mpv_command("cycle", "pause")


def is_paused() -> bool:
    if _current and _current.get("handoff"):
        return handoff.state(_current["handoff"]) == "paused"
    return mpv_get("pause") is True


def play_station(station: dict[str, Any]) -> None:
    global _current, _metadata_thread, _metadata_stop

    url = station.get("url")
    if not url:
        notify.notify("sqlch error", "Station missing URL")
        return
    if not is_stream_url(url):
        notify.notify("sqlch error", "Station URL is not a stream address")
        return

    stop(notify_user=False)
    notify.notify("sqlch", f"NOW PLAYING\n{station.get('name', 'Unknown Station')}")
    _icy_log.clear()
    _spawn_mpv(url, timeshift=True, gain=loudness.gain(url))
    _current = {"type": "station", "item": station}

    sid = station.get("id")
    if sid is not None:
        library.record_play(sid)

    if _wait_for_ipc():
        # its own event: clearing a shared one could revive the last station's watcher
        _metadata_stop = threading.Event()
        _metadata_thread = threading.Thread(
            target=_watch_metadata,
            args=(station.get("name", "Station"), sid, _metadata_stop),
            daemon=True,
        )
        _metadata_thread.start()


def _announce(target: Target, item: dict[str, Any]) -> dict[str, Any]:
    """Notify that an item plays; return it with the target's art filled in."""
    meta = target.meta or {}
    notify.notify("sqlch", f"NOW PLAYING\n{meta.get('title') or item.get('title', '')}")
    if meta.get("art") and not item.get("art"):
        item = {**item, "art": meta["art"]}
    return item


def play_target(target: Target, item: dict[str, Any], start: float | None = None) -> None:
    global _current, _target, _item_started, _handoff_seen_playing
    stop(notify_user=False)
    item = _announce(target, item)
    if target.handoff:
        _handoff_seen_playing = False
        handoff.play(target.handoff, target.url, target.context)
        _current = {"type": "item", "item": item, "handoff": target.handoff}
        return
    extra = {"headers": target.headers} if target.headers else {}
    if start:
        extra["start"] = start
    _spawn_mpv(target.url, video=target.video, **extra)
    _current = {"type": "item", "item": item}
    _target = target
    _item_started = time.monotonic()


# ---- gapless: the next item, handed to the running mpv ----

def _same_mpv(a: Target, b: Target) -> bool:
    """Whether one mpv process can play both. Headers are set for the whole
    process, so a mismatch would send one server's auth to another."""
    return (a.headers == b.headers
            and not any(t.video or t.handoff or _ytdl_path(t.url) for t in (a, b)))


def enqueue(target: Target, item: dict[str, Any], tag: Any) -> bool:
    """Have mpv go on to target when the playing item ends. False when this
    pair needs a fresh mpv instead."""
    global _queued
    if _target is None or not _same_mpv(_target, target):
        return False
    # --start is process-wide too: undo a resume point given for the first item.
    # "none", not 0: any seek drops the ~0.2 s of the old item still in the
    # audio buffer.
    resp = _mpv_ipc({"command": ["loadfile", target.url, "append", -1, {"start": "none"}]})
    if not resp or resp.get("error") != "success":
        return False
    _queued = {"id": resp["data"]["playlist_entry_id"], "target": target,
               "item": item, "tag": tag}
    return True


def queued() -> Any:
    """The tag of the item mpv plays next, or None."""
    return _queued["tag"] if _queued else None


def dequeue() -> None:
    """Take the queued item back, unless mpv is already playing it."""
    global _queued
    if _queued is None:
        return
    mpv_command("playlist-clear")  # keeps the entry that is playing
    if not _on_queued():
        _queued = None


def _on_queued() -> bool:
    return any(e.get("current") and e.get("id") == _queued["id"]
               for e in mpv_get("playlist") or [])


def follow_queued() -> bool:
    """Catch up once mpv has moved on to the queued item."""
    global _current, _target, _queued, _item_started
    if _queued is None or not _on_queued():
        return False
    q = _queued
    _current = {"type": "item", "item": _announce(q["target"], q["item"])}
    _target, _queued = q["target"], None
    _item_started = time.monotonic()
    mpv_command("playlist-clear")  # drops the finished entry
    return True


def seek(pos: float) -> None:
    if _current and _current.get("handoff"):
        handoff.seek(_current["handoff"], float(pos))
        return
    mpv_command("seek", float(pos), "absolute")


def timeshift() -> dict[str, float] | None:
    """Playhead and buffered span of the radio buffer, in mpv stream seconds."""
    state = mpv_get("demuxer-cache-state") or {}
    ranges = state.get("seekable-ranges") or []
    pos = mpv_get("time-pos")
    if not ranges or pos is None:
        return None
    r = ranges[-1]
    return {"pos": float(pos), "start": float(r["start"]), "end": float(r["end"])}


def seek_relative(delta: float) -> None:
    if _current and _current.get("type") == "item":
        pos, dur = item_progress()
        if pos is not None and dur:
            seek(min(max(pos + delta, 0.0), dur))
        return
    ts = timeshift()
    if ts is None:
        return
    target = min(max(ts["pos"] + delta, ts["start"]), ts["end"] - LIVE_MARGIN)
    seek(target)


def can_skip() -> bool:
    """Whether the playing item has an external player with its own queue."""
    return bool(_current and _current.get("handoff"))


def skip(forward: bool) -> None:
    if can_skip():
        handoff.skip(_current["handoff"], forward)


def go_live() -> None:
    ts = timeshift()
    if ts is not None:
        seek(ts["end"] - LIVE_MARGIN)


def item_progress() -> tuple[float | None, float | None]:
    if _current and _current.get("handoff"):
        return handoff.progress(_current["handoff"])
    return mpv_get("time-pos"), mpv_get("duration")


def _advance_queue(name: str) -> bool:
    from sqlch.sources import source_config
    val = source_config(name).get("advance_queue", True)
    return val if isinstance(val, bool) else True


def playback_ended() -> bool:
    """True once the playing item has reached its end. mpv runs with
    keep-open, so it parks at EOF rather than exiting; an external player
    is judged by its progress, or by stopping after it was seen playing
    (autoplay off)."""
    global _handoff_seen_playing
    if _current and _current.get("handoff"):
        name = _current["handoff"]
        if not _advance_queue(name):
            return False
        pos, dur, state = handoff.snapshot(name)
        num = isinstance(pos, (int, float)) and isinstance(dur, (int, float))
        # Stopped right after play() is a startup race, not an end.
        if state == "playing" or (num and pos > 0):
            _handoff_seen_playing = True
        if num and dur > 0 and pos >= dur - HANDOFF_END_MARGIN:
            return True
        return state == "stopped" and _handoff_seen_playing
    return mpv_get("eof-reached") is True


def playback_failed() -> bool:
    """True when an mpv item never loaded (404, expired url, missing file):
    with --idle=yes mpv just sits idle, so eof-reached never turns true."""
    if not _current or _current.get("type") != "item" or _current.get("handoff"):
        return False
    if not _item_started or time.monotonic() - _item_started < LOAD_GRACE:
        return False
    return mpv_get("idle-active") is True


def previewing() -> str | None:
    """The url being previewed."""
    return _preview["url"] if _preview else None


def _end_ducked() -> None:
    """End a preview that plays over the main stream; its thread fades that back up."""
    global _preview
    with _duck_lock:
        if not _preview or not _preview["over"]:
            return
        _preview["ended"] = True
        proc, _preview = _preview["proc"], None
    if proc:
        proc.terminate()


def stop_preview() -> None:
    if not _preview:
        return
    if _preview["over"]:
        _end_ducked()
    else:
        stop(notify_user=False)


def _ducked_preview(me: dict, duration: int, first: bool) -> None:
    global _ducks, _preview
    try:
        if first:
            _fade_volume(20, steps=20, duration=1.0)
        with _duck_lock:
            if me["ended"]:
                return
            me["proc"] = proc = subprocess.Popen(
                [
                    "ffplay",
                    "-nodisp",
                    "-autoexit",
                    "-loglevel", "quiet",
                    "-t", str(duration),
                    "-af", f"volume={loudness.gain(me['url']):g}dB",
                    "-i", me["url"],
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        try:
            # -t counts what was played, so a stream that never answers would hang
            proc.wait(timeout=duration + PREVIEW_GRACE)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    except OSError:
        notify.notify("sqlch error", "Previewing over a stream needs ffplay")
    finally:
        with _duck_lock:
            if _preview is me:
                _preview = None
            _ducks -= 1
            last = not _ducks
        if last:
            _fade_volume(_duck_from, steps=20, duration=1.0)


def preview(url: str, duration: int = 10) -> None:
    """Play url for a while, over the main stream if there is one. Replaces the
    preview before it."""
    global _preview, _preview_timer, _ducks, _duck_from

    url = require_stream_url(url)

    if _current is not None and mpv_socket().exists():
        with _duck_lock:
            first = not _ducks
            if first:
                vol = mpv_get("volume")
                _duck_from = 100 if vol is None else round(vol)
            _ducks += 1  # before the old one ends, so the stream stays down between them
        _end_ducked()
        me = {"url": url, "over": True, "proc": None, "ended": False}
        with _duck_lock:
            _preview = me
        threading.Thread(target=_ducked_preview, args=(me, duration, first), daemon=True).start()

    else:
        stop(notify_user=False)
        _spawn_mpv(url, preview=True, gain=loudness.gain(url))
        _preview = {"url": url, "over": False}

        _preview_timer = threading.Timer(duration, stop)
        _preview_timer.daemon = True
        _preview_timer.start()


def _follow_handoff() -> None:
    """An external player carries on by itself (autoplay, skips in its own UI);
    re-resolve whatever track it reports so the state follows it."""
    global _current
    cur = _current
    if not cur or not cur.get("handoff"):
        return
    item = cur["item"]
    uri = handoff.track_uri(cur["handoff"])
    tid = uri.rsplit(":", 1)[-1] if uri else None
    if not tid or tid in (item.get("id"), cur.get("tried")):
        return
    from sqlch import sources
    src = sources.REGISTRY.get(item.get("source"))
    marked = _current = {**cur, "tried": tid}  # a failed lookup is not retried on every poll
    if src is None:
        return
    try:
        meta = src.resolve({**item, "id": tid}).meta or {}
    except Exception:
        return
    if _current is not marked:
        return  # playback changed while the lookup ran
    new = make_item(item["source"], tid, meta.get("title") or tid, artist=meta.get("artist"),
                    album=meta.get("album"), art=meta.get("art"))
    _current = {**marked, "item": new}


def current() -> dict[str, Any] | None:
    _follow_handoff()
    return _current


def now_playing_info() -> dict:
    """What is playing, with live ICY artist and track for a station."""
    _follow_handoff()
    if not mpv_socket().exists() and not (_current and _current.get("handoff")):
        return {"status": "stopped"}

    if _current and _current.get("type") == "item":
        it = _current["item"]
        info = {"status": "playing", "station": str(it.get("source") or "").upper()}
        if it.get("artist"):
            info["artist"] = it["artist"]
        info["track"] = it.get("title")
        return info

    station_name = None
    if _current:
        station_name = _current.get("item", {}).get("name")
    if not station_name:
        st = library.last_played_station()
        if st:
            station_name = st.get("name")

    meta = mpv_get("metadata") or {}
    icy = meta.get("icy-title") or meta.get("title")

    info: dict = {"status": "playing", "station": station_name}
    if icy:
        artist, track = parse_icy(icy)
        info["artist"] = artist
        info["track"] = track
    return info


def status_string(info: dict | None = None) -> str:
    info = info or now_playing_info()
    if info["status"] == "stopped":
        return "Not playing"
    lines = []
    if info.get("station"):
        lines.append(f"\u266b {info['station']}")
    if info.get("track"):
        artist = info.get("artist")
        track = info["track"]
        lines.append(f"  {artist} \u2014 {track}" if artist else f"  {track}")
    return "\n".join(lines) if lines else "Playing"
