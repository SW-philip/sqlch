from __future__ import annotations

import json
import os
from pathlib import Path

import requests

from sqlch.core.paths import cache_dir


def _last_search_path() -> Path:
    return cache_dir() / "last_search.json"


def _base_url() -> str:
    return os.environ.get(
        "SQLCH_RADIOBROWSER_BASE", "https://de1.api.radio-browser.info/json"
    )


# ---- public API ----

def search(query: str, limit: int = 10) -> list[dict]:
    params = {
        "name": query,
        "limit": limit,
        "hidebroken": "true",
        "order": "votes",
        "reverse": "true",
    }
    r = requests.get(f"{_base_url()}/stations/search", params=params, timeout=8)
    r.raise_for_status()

    results: list[dict] = []
    for st in r.json():
        results.append(
            {
                "name": st.get("name"),
                "url": st.get("url_resolved"),
                "tags": st.get("tags"),
                "country": st.get("country"),
                "codec": st.get("codec"),
                "bitrate": st.get("bitrate"),
                "stationuuid": st.get("stationuuid"),
            }
        )
    return results


def split_tags(tags) -> list[str]:
    """RadioBrowser's comma-separated tags as a list."""
    if isinstance(tags, str):
        tags = tags.split(",")
    return [t.strip() for t in tags or [] if t.strip()]


def save_last_search(results: list[dict]) -> None:
    path = _last_search_path()
    path.write_text(json.dumps(results, indent=2))


def load_last_search() -> list[dict]:
    path = _last_search_path()
    try:
        return json.loads(path.read_text())
    except Exception:
        return []
