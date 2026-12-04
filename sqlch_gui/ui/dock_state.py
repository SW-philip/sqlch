"""Persisted open/closed state for the Radio, Playlist and source panes, plus
whether the player is collapsed. Window positions belong to the compositor."""

import json
from pathlib import Path

from .. import XDG_STATE

STATE_PATH = XDG_STATE / "sqlch-gui" / "windows.json"
NAMES = ("radio", "playlist")


def default_state(names=NAMES) -> dict:
    state = {n: {"open": False} for n in names}
    state["np_collapsed"] = False
    return state


def load(path: Path = STATE_PATH, names=NAMES) -> dict:
    state = default_state(names)
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return state
    if not isinstance(raw, dict):
        return state
    for name in names:
        entry = raw.get(name)
        if isinstance(entry, dict):
            state[name] = {"open": entry.get("open") is True}
    if "radio" in names and "radio" not in raw:
        # Library and Discover used to be separate windows; Radio inherits
        # whichever was open.
        old = [raw.get(n) for n in ("library", "discover") if isinstance(raw.get(n), dict)]
        if old:
            state["radio"] = {"open": any(o.get("open") is True for o in old)}
    state["np_collapsed"] = raw.get("np_collapsed") is True
    return state


def save(state: dict, path: Path = STATE_PATH) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(path)
