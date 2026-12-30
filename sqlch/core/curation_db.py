"""SQLite store for station curation: what was heard, what candidates played,
and where each one stands.

SQLite connections can't be shared across threads, so callers own one from
connect() or session() and pass it in."""

from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from sqlch.core.paths import data_dir

_SCHEMA = """
CREATE TABLE IF NOT EXISTS heard_tracks (
    station_id TEXT NOT NULL,
    artist TEXT,
    title TEXT,
    first_heard_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS candidate_probes (
    station_id TEXT NOT NULL,
    artist TEXT,
    title TEXT,
    observed_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS stations_curation (
    station_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    probation_started_at INTEGER NOT NULL,
    probation_ends_at INTEGER NOT NULL,
    score REAL,
    gate_passed INTEGER
);
"""


def db_path() -> Path:
    return data_dir() / "curation.db"


def connect(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path or db_path()))
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


@contextmanager
def session(path: Path | None = None):
    conn = connect(path)
    try:
        yield conn
    finally:
        conn.close()


def record_heard_track(
    conn: sqlite3.Connection,
    station_id: str,
    artist: str | None,
    title: str | None,
    *,
    when: int | None = None,
) -> None:
    """Note a track once per station it was heard on."""
    conn.execute(
        "INSERT INTO heard_tracks (station_id, artist, title, first_heard_at) "
        "SELECT ?1, ?2, ?3, ?4 WHERE NOT EXISTS (SELECT 1 FROM heard_tracks "
        "WHERE station_id = ?1 AND artist IS ?2 AND title IS ?3)",
        (station_id, artist, title, when if when is not None else int(time.time())),
    )
    conn.commit()


def has_heard(conn: sqlite3.Connection, artist: str, title: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM heard_tracks WHERE artist = ? AND title = ? LIMIT 1",
        (artist, title),
    ).fetchone()
    return row is not None


def heard_pairs(conn: sqlite3.Connection, exclude: str | None = None) -> set[tuple[str, str]]:
    """Every (artist, title) heard, leaving out one station's own plays:
    listening to a candidate must not make its tracks count as old."""
    rows = conn.execute(
        "SELECT artist, title FROM heard_tracks "
        "WHERE artist IS NOT NULL AND title IS NOT NULL AND station_id IS NOT ?",
        (exclude,),
    ).fetchall()
    return {(r["artist"], r["title"]) for r in rows}


def record_candidate_probe(
    conn: sqlite3.Connection,
    station_id: str,
    artist: str | None,
    title: str | None,
    *,
    when: int | None = None,
) -> None:
    last = conn.execute(
        "SELECT artist, title FROM candidate_probes "
        "WHERE station_id = ? ORDER BY observed_at DESC LIMIT 1",
        (station_id,),
    ).fetchone()
    if last is not None and last["artist"] == artist and last["title"] == title:
        return
    conn.execute(
        "INSERT INTO candidate_probes (station_id, artist, title, observed_at) "
        "VALUES (?, ?, ?, ?)",
        (station_id, artist, title, when if when is not None else int(time.time())),
    )
    conn.commit()


def get_probes(conn: sqlite3.Connection, station_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT artist, title, observed_at FROM candidate_probes "
        "WHERE station_id = ? ORDER BY observed_at ASC",
        (station_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def clear_probes(conn: sqlite3.Connection, station_id: str) -> None:
    conn.execute("DELETE FROM candidate_probes WHERE station_id = ?", (station_id,))
    conn.commit()


def get_state(conn: sqlite3.Connection, station_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM stations_curation WHERE station_id = ?", (station_id,)
    ).fetchone()
    return dict(row) if row else None


def all_states(conn: sqlite3.Connection) -> dict[str, dict]:
    rows = conn.execute("SELECT * FROM stations_curation").fetchall()
    return {r["station_id"]: dict(r) for r in rows}


def set_state(
    conn: sqlite3.Connection,
    station_id: str,
    *,
    status: str,
    probation_started_at: int,
    probation_ends_at: int,
    score: float | None,
    gate_passed: bool | None,
) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO stations_curation (station_id, status, "
        "probation_started_at, probation_ends_at, score, gate_passed) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (station_id, status, probation_started_at, probation_ends_at, score, gate_passed),
    )
    conn.commit()


def candidate_station_ids(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT station_id FROM stations_curation WHERE status = 'candidate'"
    ).fetchall()
    return {r["station_id"] for r in rows}
