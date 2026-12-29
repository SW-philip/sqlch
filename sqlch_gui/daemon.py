"""Daemon commands, mpv properties and the sink volume."""

import json
import socket
import subprocess

from . import CONTROL_SOCK, MPV_SOCK


def send(msg: dict) -> dict | None:
    """The daemon's reply, or None if it can't be reached."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(1.5)
        s.connect(str(CONTROL_SOCK))
        s.sendall((json.dumps(msg) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
        return json.loads(data.decode("utf-8", errors="replace"))
    except Exception:
        return None
    finally:
        s.close()


def get_vol_state() -> tuple[float, bool]:
    """(volume, muted) from wpctl, or (0.0, False) if it fails."""
    try:
        r = subprocess.run(
            ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
            capture_output=True,
            text=True,
            timeout=1,
        )
        line = r.stdout.strip()
        parts = line.split()
        vol = float(parts[1]) if len(parts) >= 2 else 0.0
        muted = "[MUTED]" in line or "[BAR]" in line
        return vol, muted
    except Exception:
        return 0.0, False


def mpv_get_property(prop: str):
    if not MPV_SOCK.exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            s.connect(str(MPV_SOCK))
            s.sendall((json.dumps({"command": ["get_property", prop]}) + "\n").encode())
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
        if buf.strip():
            resp = json.loads(buf.decode())
            if resp.get("error") == "success":
                return resp.get("data")
    except Exception:
        pass
    return None


def get_stream_bitrate() -> int | None:
    """Stream bitrate in kbps, or None."""
    val = mpv_get_property("audio-bitrate")
    if val is not None:
        try:
            v = int(float(val))
            return v // 1000 if v > 1000 else v
        except (ValueError, TypeError):
            pass
    return None


def get_stream_format() -> str | None:
    """Short codec name, e.g. MP3 or AAC, or None."""
    val = mpv_get_property("audio-codec-name")
    if val:
        return str(val).upper()
    return None


def get_stream_buffer() -> int | None:
    """How full mpv's buffer is (0-100), or None."""
    val = mpv_get_property("cache-buffering-state")
    if val is not None:
        try:
            return int(val)
        except (ValueError, TypeError):
            pass
    return None
