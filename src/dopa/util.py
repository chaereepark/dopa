"""Small helpers shared by every module: time, atomic writes, a cross-process lock."""
import datetime as dt
import hashlib
import json
import os
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


def now() -> dt.datetime:
    return dt.datetime.now().astimezone()


def iso(t: dt.datetime | None = None) -> str:
    return (t or now()).isoformat(timespec="seconds")


def parse_ts(s: str | None) -> dt.datetime | None:
    """ISO date-time (Z or offset), or a bare date (local midnight)."""
    if not s:
        return None
    s = s.strip().replace("Z", "+00:00")
    try:
        t = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    return t if t.tzinfo else t.astimezone()


def short_hash(*parts: str, n: int = 10) -> str:
    return hashlib.sha1("\x1f".join(parts).encode()).hexdigest()[:n]


def _umask() -> int:
    m = os.umask(0)
    os.umask(m)
    return m


def write_atomic(path: Path, text: str, mode: int | None = None):
    """mode: fixed permissions (e.g. 0o600 for secrets), set before the file appears."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
        else:
            try:  # mkstemp makes 0600; keep the file's own mode (shared vaults)
                os.chmod(tmp, path.stat().st_mode & 0o777)
            except FileNotFoundError:
                os.chmod(tmp, 0o666 & ~_umask())
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:  # Windows: the target is open in another program (Obsidian, sync)
                if attempt == 19:
                    raise
                time.sleep(0.1)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def write_json(path: Path, data, mode: int | None = None):
    write_atomic(path, json.dumps(data, ensure_ascii=False, indent=1), mode)


class Busy(Exception):
    """Another process holds the lock."""


def _try_lock(f) -> bool:
    if sys.platform == "win32":
        import msvcrt  # noqa: PLC0415
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl  # noqa: PLC0415
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


@contextmanager
def file_lock(path: Path, timeout: float = 0):
    """Exclusive lock across processes and threads (each call opens its own handle, so it is not re-entrant).
    Waits up to `timeout` seconds, then raises Busy."""
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    try:
        deadline = time.monotonic() + timeout
        while not _try_lock(f):
            if time.monotonic() >= deadline:
                raise Busy(str(path))
            time.sleep(0.02)
        yield
    finally:
        f.close()
