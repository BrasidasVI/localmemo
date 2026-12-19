"""Shared local settings: the .env file, the Ollama address and the default local model.

Standard library only, so install.py can use it before the virtual environment exists.

- load_env(path): read KEY=VALUE lines into os.environ without overriding what is already set.
- write_env(path, updates, remove): change keys in place, keeping every other line, under a lock
  that both install.py and the server take, then replace the file atomically with mode 0600.
- ollama_host(): OLLAMA_HOST normalised to a full http://host:port URL.
- local_model(): LOCALMEMO_MODEL, else the hardware recommendation, else qwen3.5:4b.
"""
from __future__ import annotations

import os
import re
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
FALLBACK_MODEL = "qwen3.5:4b"
OLLAMA_DEFAULT_PORT = 11434

_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")
_BAD_VALUE = re.compile(r"[\x00-\x1f\x7f]")
_write_lock = threading.Lock()
_recommendation: dict | None = None


class EnvError(ValueError):
    """A key or value that cannot be stored in .env."""


# ---------------------------------------------------------------- reading

def _unquote(raw: str) -> str:
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        inner = raw[1:-1]
        if raw[0] == '"':
            inner = re.sub(r'\\(["\\])', r"\1", inner)
        return inner
    # Unquoted: a " #" starts a comment.
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def parse_env(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = _LINE.match(line)
        if m:
            out[m.group(1)] = _unquote(m.group(2))
    return out


def read_env(path: Path = ENV_PATH) -> dict[str, str]:
    try:
        return parse_env(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def load_env(path: Path = ENV_PATH) -> dict[str, str]:
    """Put .env's values into os.environ. A variable already set (by the shell) wins."""
    values = read_env(path)
    for k, v in values.items():
        os.environ.setdefault(k, v)
    return values


# ---------------------------------------------------------------- writing

def _quote(value: str) -> str:
    if value and re.fullmatch(r"[A-Za-z0-9_./:@+\-]+", value):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def check_value(value: str) -> str:
    if not isinstance(value, str) or _BAD_VALUE.search(value):
        raise EnvError("value contains control characters")
    return value


def check_secret(value: str) -> str:
    """An API key: non-empty, no whitespace, no control characters."""
    if not isinstance(value, str) or not value or re.search(r"\s", value) or _BAD_VALUE.search(value):
        raise EnvError("the key must be one line with no spaces")
    return value


@contextmanager
def _file_lock(path: Path):
    """An OS advisory lock on a sibling .lock file. The OS drops it when the process ends, even after a
    crash or kill, so a stale lock never blocks the next write."""
    lock_path = Path(str(path) + ".lock")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def write_env(path: Path = ENV_PATH, updates: dict[str, str] | None = None,
              remove: tuple[str, ...] | list[str] = ()) -> dict[str, str]:
    """Set or remove keys, keeping every other line (and comments) as it was. Returns the new values."""
    updates = dict(updates or {})
    for k, v in updates.items():
        if not _KEY.match(k):
            raise EnvError(f"bad key {k!r}")
        check_value(v)
    path = Path(path)
    with _write_lock, _file_lock(path):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            lines = []
        out, written = [], set()
        for line in lines:
            m = _LINE.match(line) if not line.lstrip().startswith("#") else None
            key = m.group(1) if m else None
            if key in remove:
                continue
            if key in updates:
                if key not in written:
                    out.append(f"{key}={_quote(updates[key])}")
                    written.add(key)
                continue
            out.append(line)
        for k, v in updates.items():
            if k not in written:
                out.append(f"{k}={_quote(v)}")
        fd, tmp = tempfile.mkstemp(prefix=".env.", dir=str(path.parent))
        try:
            os.chmod(tmp, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write("\n".join(out) + ("\n" if out else ""))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    return read_env(path)


# ---------------------------------------------------------------- Ollama and the model

def ollama_host(raw: str | None = None) -> str:
    """OLLAMA_HOST as Ollama itself accepts it ("0.0.0.0", "host:port", "http://host") turned into a URL
    this machine can call."""
    raw = (raw if raw is not None else os.environ.get("OLLAMA_HOST", "")).strip().rstrip("/")
    if not raw:
        return f"http://127.0.0.1:{OLLAMA_DEFAULT_PORT}"
    if "://" not in raw:
        raw = "http://" + raw
    u = urlsplit(raw)
    host = u.hostname or "127.0.0.1"
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    if ":" in host:
        host = f"[{host}]"
    port = u.port or (443 if u.scheme == "https" else OLLAMA_DEFAULT_PORT)
    path = u.path.rstrip("/")
    return f"{u.scheme}://{host}:{port}{path}"


def recommendation() -> dict:
    """hardware.recommend(), worked out once per process."""
    global _recommendation
    if _recommendation is None:
        import hardware
        _recommendation = hardware.recommend()
    return _recommendation


def local_model() -> str:
    chosen = (os.environ.get("LOCALMEMO_MODEL") or "").strip()
    if chosen:
        return chosen
    try:
        return recommendation().get("model") or FALLBACK_MODEL
    except Exception:  # noqa: BLE001 - a broken probe must never stop the app
        return FALLBACK_MODEL
