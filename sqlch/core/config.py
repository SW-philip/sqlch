import json
from pathlib import Path

from sqlch.core.paths import config_dir


def config_path() -> Path:
    return config_dir() / 'sqlch.json'


def load() -> dict:
    p = config_path()
    if not p.exists():
        p.write_text('{}\n')  # a file to edit
        return {}
    try:
        return json.loads(p.read_text())
    except Exception:
        return {}
