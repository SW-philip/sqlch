"""Station curation: a station added from a search spends two weeks on
probation while the daemon samples what it plays, then becomes a preset or
goes back to being an ordinary library entry.

Two questions decide it. The gate asks whether somebody programs the station:
artists vary within a day, and the ones that come back do so at their own time
of day, the way shows do. The score asks how much of it you haven't heard.

Stdlib only, since the gui imports it. See
docs/superpowers/specs/2026-07-20-station-curation-design.md."""

from __future__ import annotations

import json
import logging
import threading
import time
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime
from typing import Callable

from sqlch.core import curation_db, icyprobe, library
from sqlch.core.paths import cache_dir
from sqlch.core.tracks import parse_icy, track_key

log = logging.getLogger(__name__)

DAY = 86400
MIN_BITRATE_KBPS = 96
PROBATION_DAYS = 14
PROBATION_SECONDS = PROBATION_DAYS * DAY
POLL_INTERVAL_SECONDS = 180

# Set against two weeks of real playlists (December 2026). Rhythm: KEXP 1.46,
# WXPN 1.48, the automated XPN2 0.90, any of them shuffled 0.90-1.06.
# Diversity: KEXP 0.91, WXPN 0.87, XPN2 0.25.
MIN_ARTIST_DIVERSITY = 0.5
MIN_RHYTHM = 1.2
MIN_DISCOVERY_YIELD = 0.3

# Less than this is too little to judge a station on.
MIN_DAY_TRACKS = 20
MIN_DAYS = 5
MIN_RECURRING_ARTISTS = 30

RHYTHM_WINDOW = 2 * 3600  # how close in time of day counts as the same slot


# ---- what the samples say ----

def _artist(probe: dict) -> str | None:
    return " ".join((probe.get("artist") or "").lower().split()) or None


def _full_days(probes: list[dict]) -> list[list[str]]:
    """The artists of each day that has enough tracks to mean something."""
    days: dict = defaultdict(list)
    for p in probes:
        if artist := _artist(p):
            days[datetime.fromtimestamp(p["observed_at"]).date()].append(artist)
    return [days[d] for d in sorted(days) if len(days[d]) >= MIN_DAY_TRACKS]


def artist_diversity(probes: list[dict]) -> float:
    """Unique artists over plays, per day, averaged. Taken over the whole
    window it would mark down any station that has regulars."""
    days = _full_days(probes)
    return sum(len(set(d)) / len(d) for d in days) / len(days) if days else 0.0


def _same_slot(a: int, b: int) -> bool:
    gap = abs(a - b) % DAY
    return min(gap, DAY - gap) <= RHYTHM_WINDOW


def _slot_chance(times: list[int]) -> float:
    """How often two random plays land in the same time slot. Counted from the
    samples: a host that sleeps at night doesn't cover the clock evenly."""
    clock = sorted(t % DAY for t in times)
    ring = [c - DAY for c in clock] + clock + [c + DAY for c in clock]
    n = len(clock)
    pairs = sum(bisect_right(ring, c + RHYTHM_WINDOW) - bisect_left(ring, c - RHYTHM_WINDOW) - 1
                for c in clock)
    return pairs / (n * (n - 1)) if n > 1 else 0.0


def rhythm(probes: list[dict]) -> tuple[float, int]:
    """(lift, artists it rests on): how much likelier than chance an artist
    heard again on another day is heard at the same time of day. Shuffles sit
    around 1, however big the pool; shows and DJs push it up."""
    plays: dict = defaultdict(list)
    for p in probes:
        if artist := _artist(p):
            plays[artist].append(p["observed_at"])
    chance = _slot_chance([t for times in plays.values() for t in times])
    rates = []
    for times in plays.values():
        pairs = [
            _same_slot(a, b)
            for i, a in enumerate(times) for b in times[i + 1:]
            if datetime.fromtimestamp(a).date() != datetime.fromtimestamp(b).date()
        ]
        if pairs:
            rates.append(sum(pairs) / len(pairs))
    if not rates or not chance:
        return 0.0, len(rates)
    return sum(rates) / len(rates) / chance, len(rates)


def discovery_yield(probes: list[dict], heard: set[tuple[str, str]]) -> float:
    """Share of the station's distinct tracks you haven't heard elsewhere."""
    tracks = {track_key(p["artist"], p["title"])
              for p in probes if p.get("artist") and p.get("title")}
    known = {track_key(a, t) for a, t in heard}
    return len(tracks - known) / len(tracks) if tracks else 0.0


def gate(probes: list[dict]) -> bool | None:
    """Whether the station sounds programmed; None when there is too little
    to tell."""
    if len(_full_days(probes)) < MIN_DAYS:
        return None
    if artist_diversity(probes) < MIN_ARTIST_DIVERSITY:
        return False
    lift, artists = rhythm(probes)
    if artists < MIN_RECURRING_ARTISTS:
        return None
    return lift >= MIN_RHYTHM


# ---- admission ----

def admission_check(url: str, tags, bitrate, *,
                    prober=icyprobe.fetch_stream_title) -> str | None:
    """Why the station can't be put on probation, or None if it can."""
    if bitrate and bitrate < MIN_BITRATE_KBPS:  # RadioBrowser says 0 for unknown
        return f"{bitrate} kbps is under the {MIN_BITRATE_KBPS} kbps floor"
    if not tags:
        return "it has no tags"
    if not prober(url):
        return "the stream sends no track titles"
    return None


def admit(station_id: str, url: str, tags, bitrate, *,
          prober=icyprobe.fetch_stream_title) -> str | None:
    """Put a newly added station on probation. Returns the reason if it wasn't."""
    reason = admission_check(url, tags, bitrate, prober=prober)
    if reason is None:
        with curation_db.session() as conn:
            start_probation(conn, station_id)
    return reason


# ---- probation ----

def start_probation(conn, station_id: str, *, now: int | None = None) -> None:
    now = int(time.time()) if now is None else now
    curation_db.clear_probes(conn, station_id)  # left from an earlier run under this id
    curation_db.set_state(conn, station_id, status="candidate",
                          probation_started_at=now,
                          probation_ends_at=now + PROBATION_SECONDS,
                          score=None, gate_passed=None)


def poll_once(conn, stations: list[dict], *, prober=icyprobe.fetch_stream_title,
              now: int | None = None) -> None:
    for st in stations:
        artist, title = parse_icy(prober(st["url"]) or "")
        if artist and title:
            curation_db.record_candidate_probe(
                conn, st["id"], artist, title,
                when=int(time.time()) if now is None else now)


def evaluate(conn, station_id: str, *, now: int | None = None) -> str | None:
    """Judge a candidate whose probation is over. Returns its new status:
    'preset', 'rejected', or 'candidate' when it gets a second (and last)
    probation. None if there was nothing to judge."""
    now = int(time.time()) if now is None else now
    state = curation_db.get_state(conn, station_id)
    if not state or state["status"] != "candidate" or now < state["probation_ends_at"]:
        return None

    probes = curation_db.get_probes(conn, station_id)
    passed = gate(probes)
    score = None
    if passed:
        score = discovery_yield(probes, curation_db.heard_pairs(conn, exclude=station_id))

    extended = state["probation_ends_at"] - state["probation_started_at"] > PROBATION_SECONDS
    ends = state["probation_ends_at"]
    if passed and score >= MIN_DISCOVERY_YIELD:
        status = "preset"
    elif passed is False or extended:
        status = "rejected"
    else:
        # a slow two weeks, or a host that was off for most of them
        status = "candidate"
        ends = now + PROBATION_SECONDS
    curation_db.set_state(conn, station_id, status=status,
                          probation_started_at=state["probation_started_at"],
                          probation_ends_at=ends, score=score, gate_passed=passed)
    return status


def report(conn, station_id: str) -> dict | None:
    """A station's curation state plus the numbers it is judged on so far."""
    state = curation_db.get_state(conn, station_id)
    if state is None:
        return None
    probes = curation_db.get_probes(conn, station_id)
    lift, artists = rhythm(probes)
    heard = curation_db.heard_pairs(conn, exclude=station_id)
    return {
        "status": state["status"],
        "days_left": days_left(state),
        "tracks_sampled": len(probes),
        "full_days": len(_full_days(probes)),
        "artist_diversity": round(artist_diversity(probes), 2),
        "rhythm": round(lift, 2),
        "recurring_artists": artists,
        "discovery_yield": round(discovery_yield(probes, heard), 2),
    }


# ---- status, for the frontends ----

def days_left(state: dict, now: float | None = None) -> int:
    if state["status"] != "candidate":
        return 0
    left = state["probation_ends_at"] - (time.time() if now is None else now)
    return max(0, -int(-left // DAY))


def states() -> dict[str, dict]:
    """Curation state by station id."""
    if not curation_db.db_path().exists():
        return {}
    try:
        with curation_db.session() as conn:
            return curation_db.all_states(conn)
    except Exception:
        log.exception("could not read curation state")
        return {}


def badge(state: dict | None) -> tuple[str, str] | None:
    """(mark, tooltip) for a station row, or None if it needs neither."""
    if state and state["status"] == "preset":
        return "◆", "Preset"
    if state and state["status"] == "candidate":
        n = days_left(state)
        return "◌", f"On probation, {n} day{'' if n == 1 else 's'} left"
    return None


# ---- what you have heard ----

def record_heard(station_id: str, icy: str) -> None:
    artist, title = parse_icy(icy)
    if not artist or not title:
        return
    with curation_db.session() as conn:
        curation_db.record_heard_track(conn, station_id, artist, title)


def seed_heard(conn) -> None:
    """Start the listening history from the enrichment cache, which holds what
    was played before curation existed. Without it every track counts as new."""
    if curation_db.heard_pairs(conn):
        return
    try:
        cache = json.loads((cache_dir() / "enriched.json").read_text())
    except (OSError, ValueError):
        return
    for key, entry in cache.items():
        artist, _, title = key.partition("::")
        if artist and title:
            curation_db.record_heard_track(conn, "", artist, title,
                                           when=int(entry.get("ts") or 0))


# ---- daemon loop ----

_VERDICTS = {
    "preset": "{} made your presets",
    "rejected": "{} didn't make your presets",
    "candidate": "{} gets two more weeks of probation",
}


def tick(conn, notify: Callable[[str], None], *, prober=icyprobe.fetch_stream_title) -> None:
    waiting = curation_db.candidate_station_ids(conn)
    if not waiting:
        return
    # a candidate deleted from the library is neither polled nor judged
    stations = [st for st in library.list_stations() if st["id"] in waiting and st["url"]]
    poll_once(conn, stations, prober=prober)
    for st in stations:
        if verdict := evaluate(conn, st["id"]):
            notify(_VERDICTS[verdict].format(st["name"]))


def run_poller(notify: Callable[[str], None]) -> None:
    with curation_db.session() as conn:
        try:
            seed_heard(conn)
        except Exception:
            log.exception("could not seed the listening history")
        while True:
            try:
                tick(conn, notify)
            except Exception:
                log.exception("curation poll failed")
            time.sleep(POLL_INTERVAL_SECONDS)


def start(notify: Callable[[str], None]) -> None:
    threading.Thread(target=run_poller, args=(notify,), daemon=True, name="curation").start()
