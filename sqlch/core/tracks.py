"""ICY title splitting and the enrichment cache key. Stdlib only: the gui env
has no requests, so it can't import these from player or enrich."""


def split_title(title: str) -> tuple[str | None, str | None]:
    """"Artist - Track" -> (artist, track); a title with no dash is all track."""
    if " - " in title:
        artist, track = title.split(" - ", 1)
    elif "-" in title:
        artist, track = title.split("-", 1)
    else:
        return None, title.strip()
    return artist.strip() or None, track.strip() or None


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


def track_key(artist: str, track: str) -> str:
    return f"{_norm(artist)}::{_norm(track)}"
