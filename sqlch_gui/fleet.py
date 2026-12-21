"""Another host's playback, read through sqlch-http-bridge.

SQLCH_BRIDGE_URL points at this host's bridge (loopback). Unset, every call
is a no-op and the GUI only ever shows this host.
"""

import json
import os
import urllib.request

BRIDGE_URL = os.environ.get("SQLCH_BRIDGE_URL", "").rstrip("/")


def _call(path: str, body: dict | None = None) -> dict | None:
    if not BRIDGE_URL:
        return None
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BRIDGE_URL + path, data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=2.5) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


def remote_playing() -> tuple[str, dict] | None:
    """(host, status) of the first other host that is playing, else None."""
    fleet = _call("/fleet")
    if not fleet:
        return None
    for host, status in (fleet.get("hosts") or {}).items():
        if host != fleet.get("self") and status.get("ok") and status.get("current"):
            return host, status
    return None


def send(host: str, msg: dict) -> dict | None:
    """Run a control-socket command on another host's daemon."""
    return _call("/command", {**msg, "host": host})
