"""RadioBrowser lookups by name and by tag."""

import json
import urllib.parse
import urllib.request

_RB_API = "de1.api.radio-browser.info"


def _with_params(url: str, **params: object) -> str:
    sep = "&" if "?" in url else "?"
    return url + sep + urllib.parse.urlencode(params)


def _fetch_stations(url: str, limit: int, offset: int = 0) -> list[dict]:
    url = _with_params(url, limit=limit, offset=offset)
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "sqlch-gui/1.0"}
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        return [
            {
                "name": item.get("name", "Unknown").strip(),
                "url": item.get("url_resolved", item.get("url", "")),
                "favicon": item.get("favicon", ""),
                "tags": item.get("tags", ""),
                "country": item.get("countrycode", ""),
                "bitrate": item.get("bitrate"),
            }
            for item in raw[:limit]
        ]
    except Exception:
        return []


def search(query: str, limit: int = 25, offset: int = 0) -> list[dict]:
    """Look a station up by name in the RadioBrowser directory."""
    if not query.strip():
        return []
    url = (
        f"https://{_RB_API}/json/stations/byname/"
        f"{urllib.parse.quote(query, safe='')}?hidebroken=true&order=name"
    )
    return _fetch_stations(url, limit, offset)


def search_by_tag(tag: str, limit: int = 25, offset: int = 0) -> list[dict]:
    """Look stations up by genre/tag, most-voted first."""
    tag = tag.strip().lower()
    if not tag:
        return []
    # lowercased above: bytag is case-sensitive and the directory's tags are lowercase
    url = (
        f"https://{_RB_API}/json/stations/bytag/{urllib.parse.quote(tag, safe='')}"
        "?order=votes&reverse=true&hidebroken=true"
    )
    return _fetch_stations(url, limit, offset)
