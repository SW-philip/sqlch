"""GTK4 frontend for the sqlch daemon."""

import os
from pathlib import Path

XDG_RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp")  # as in sqlch.core.paths
XDG_CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
XDG_DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
XDG_STATE = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))

CONTROL_SOCK = XDG_RUNTIME / "sqlch" / "control.sock"
MPV_SOCK = XDG_RUNTIME / "sqlch" / "mpv.sock"
CACHE_DIR = XDG_CACHE / "sqlch"
COVERS_DIR = CACHE_DIR / "covers"
ENRICHED_JSON = CACHE_DIR / "enriched.json"
LIBRARY_JSON = XDG_DATA / "sqlch" / "library.json"
FREQ_CACHE_JSON = XDG_DATA / "sqlch" / "freq_cache.json"
