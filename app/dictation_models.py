"""Speech models LocalMemo dictation may use. Standard library only.

Both the running server (dictation.py) and the one-time installer (scripts/install_dictation.py)
read this table, so a request or an environment variable can never name an arbitrary repository
or path.
"""
from __future__ import annotations

MODELS = {"small.en": "Systran/faster-whisper-small.en",
          "base.en": "Systran/faster-whisper-base.en"}
DEFAULT = "small.en"

# Approximate download sizes shown in the consent prompt (small.en measured on this machine, 464 MiB).
APPROX_MB = {"small.en": 480, "base.en": 150}


def resolve(name: str | None) -> tuple[str, str] | None:
    """(short name, Hugging Face repo id) for an allowed name; None for an unknown one."""
    name = (name or "").strip() or DEFAULT
    repo = MODELS.get(name)
    return (name, repo) if repo else None
