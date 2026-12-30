"""Media source registry. Each source module is listed explicitly (no
filesystem scan) and imported defensively so one broken source cannot take
down the others."""

import importlib
import json
import logging
import os

log = logging.getLogger(__name__)

RESERVED = ("library", "discover", "np", "radio", "playlist", "accounts")
_MODULES = ("local", "video", "jellyfin", "youtube", "spotify", "podcasts")


def _offered() -> tuple[str, ...]:
    """The modules this install carries: all of them, or SQLCH_SOURCES's comma list."""
    want = os.environ.get("SQLCH_SOURCES")
    if want is None:
        return _MODULES
    names = {n.strip() for n in want.split(",") if n.strip()}
    for n in sorted(names - set(_MODULES)):
        log.warning("SQLCH_SOURCES: no source called %r", n)
    return tuple(n for n in _MODULES if n in names)


def _hidden_path():
    from sqlch.core.paths import data_dir
    return data_dir() / "hidden_sources.json"


def hidden() -> set[str]:
    """Sources switched off in the Accounts pane. They still play what is queued."""
    try:
        names = json.loads(_hidden_path().read_text())
    except (OSError, ValueError):
        return set()
    return {n for n in names if isinstance(n, str)} if isinstance(names, list) else set()


def set_hidden(name: str, hide: bool) -> None:
    from sqlch.core.paths import write_private
    names = hidden()
    (names.add if hide else names.discard)(name)
    write_private(_hidden_path(), json.dumps(sorted(names)) + "\n")


def source_config(name: str) -> dict:
    from sqlch.core import config
    return (config.load().get("sources") or {}).get(name) or {}


def safe_available(source) -> bool:
    """A source whose available() raises counts as unavailable."""
    try:
        return bool(source.available())
    except Exception:
        log.exception("source %s: available() failed", getattr(source, "NAME", source))
        return False


BROWSE = {"id": "browse", "title": "BROWSE"}
FAVORITES = {"id": "favorites", "title": "FAVORITES"}


def sections_for(source) -> list[dict]:
    """The source's own sections (BROWSE when it has none), then FAVORITES."""
    own = getattr(source, "sections", None)
    mine = [BROWSE]
    if own:
        try:
            mine = list(own())
        except Exception:
            log.exception("source %s: sections() failed", getattr(source, "NAME", source))
    return mine + [FAVORITES]


def _load(names, package=__name__) -> dict:
    registry = {}
    for n in names:
        try:
            mod = importlib.import_module(f"{package}.{n}")
            name = mod.NAME
        except Exception:
            log.exception("source %s failed to load", n)
            continue
        if name in RESERVED or name in registry:
            log.error("source %s: name %r is reserved or duplicated", n, name)
            continue
        registry[name] = mod
    return registry


# Last: source modules import source_config from this package while loading.
REGISTRY = _load(_offered())
