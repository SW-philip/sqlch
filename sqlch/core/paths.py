import fcntl
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME")
    p = Path(base) / "sqlch" if base else Path.home() / ".cache" / "sqlch"
    p.mkdir(parents=True, exist_ok=True)
    return p


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME")
    p = Path(base) / "sqlch" if base else Path.home() / ".local" / "share" / "sqlch"
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    p = Path(base) / "sqlch" if base else Path.home() / ".config" / "sqlch"
    p.mkdir(parents=True, exist_ok=True)
    return p


def runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    p = Path(base) / "sqlch"
    p.mkdir(mode=0o700, parents=True, exist_ok=True)
    # /tmp fallback: the dir may pre-exist (or be planted) with looser modes
    if p.stat().st_uid != os.getuid():
        raise PermissionError(f"{p} is owned by another user")
    os.chmod(p, 0o700)
    return p


def write_private(path: Path, text: str) -> None:
    """Atomically replace path with a 0600 file, so readers need no lock."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")  # mkstemp makes it 0600
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


@contextmanager
def locked(path: Path):
    """Hold a lock file, so the daemon, CLI and GUI take turns at
    read-change-write. Not reentrant: nesting it on one path deadlocks."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def set_aside(path: Path) -> Path:
    """Rename a corrupt file to a unique .bad name and return that name."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bad = path.with_name(f"{path.name}.{stamp}.bad")
    n = 1
    while bad.exists():
        bad = path.with_name(f"{path.name}.{stamp}-{n}.bad")
        n += 1
    os.replace(path, bad)
    return bad
