import json
import socket
from pathlib import Path
from typing import Any

from sqlch.core.paths import runtime_dir


def _control_sock() -> Path:
    return runtime_dir() / 'control.sock'


def send(msg: dict[str, Any], timeout: float = 1.5) -> dict[str, Any]:
    sock = _control_sock()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(sock))
        s.sendall((json.dumps(msg) + '\n').encode())
        data = b''
        while not data.endswith(b'\n'):
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
    if not data:
        return {'ok': False, 'error': 'no response'}
    return json.loads(data.decode('utf-8', errors='replace'))


def call(msg: dict[str, Any], timeout: float = 20.0) -> dict[str, Any] | None:
    """The daemon's reply, or None if it isn't running. A killed daemon leaves
    its socket behind, so only connecting tells. Starting a stream or searching
    can take seconds, hence the timeout."""
    try:
        return send(msg, timeout)
    except (FileNotFoundError, ConnectionRefusedError):
        return None
