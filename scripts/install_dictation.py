#!/usr/bin/env python3
"""One-time download of the dictation speech model, after explicit consent.

    .venv/bin/python scripts/install_dictation.py [--model small.en|base.en]

The running LocalMemo server never downloads anything. This script is the only place that does, and
only after the user types "yes" (or, with no terminal, only when LOCALMEMO_STT_ALLOW_DOWNLOAD is
exactly "1", for an installer that has already shown its own consent screen). The download is a
public model file; no audio, text or other user data is sent.

HF_HUB_OFFLINE is never set here: huggingface_hub reads it once, at import time, and setting it
would block the download after consent. Before consent the network is avoided by local_files_only.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import dictation_models  # noqa: E402


def _import_deps():
    """(snapshot_download, LocalEntryNotFoundError, WhisperModel, cache_dir); imports are lazy so
    telemetry can be switched off first and so tests can replace this function.

    snapshot_download is faster-whisper's own download_model, which fetches exactly the files the
    model needs (a plain huggingface_hub snapshot also wants files it never uses, so it never counts
    the cached model as complete)."""
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    from faster_whisper import WhisperModel
    from faster_whisper.utils import download_model as snapshot_download
    from huggingface_hub import constants
    from huggingface_hub.errors import LocalEntryNotFoundError
    return snapshot_download, LocalEntryNotFoundError, WhisperModel, constants.HF_HUB_CACHE


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", default=None)
    args = ap.parse_args(argv)
    name = args.model or os.environ.get("LOCALMEMO_STT_MODEL") or dictation_models.DEFAULT
    resolved = dictation_models.resolve(name)
    if resolved is None:
        print(f"Unknown model {name!r}. Allowed: {', '.join(dictation_models.MODELS)}.", file=sys.stderr)
        return 2
    name, repo = resolved
    try:
        snapshot_download, not_cached, whisper_model, cache = _import_deps()
    except Exception:  # noqa: BLE001
        print("Install requirements-dictation.txt first:\n"
              "  .venv/bin/pip install --only-binary=:all: -r requirements-dictation.txt", file=sys.stderr)
        return 1

    # 1. Cache check, no network.
    try:
        path = snapshot_download(repo, local_files_only=True)
    except not_cached:
        path = None
    if path is not None:
        whisper_model(path, local_files_only=True)
        print(f"{repo} is already downloaded. Dictation is ready.")
        return 0

    # 2. Consent.
    allow = os.environ.get("LOCALMEMO_STT_ALLOW_DOWNLOAD") == "1"
    if sys.stdin.isatty():
        print("Dictation needs a speech model downloaded once from Hugging Face:\n"
              f"  {repo}  (about {dictation_models.APPROX_MB[name]} MB)\n"
              f"  saved to: {cache}\n"
              "This downloads a public file. No audio, text or other user data is sent.\n"
              "After this, dictation works fully offline.")
        try:
            answer = input('Download now? Type "yes" to continue: ')
        except (EOFError, KeyboardInterrupt):
            answer = ""
        consent = answer.strip().lower() == "yes"
    else:
        consent = allow
    if not consent:
        print("Skipped. Dictation will show 'model not downloaded'.")
        return 0

    # 3. Download, then prove it loads offline.
    path = snapshot_download(repo, local_files_only=False)
    path = snapshot_download(repo, local_files_only=True)
    whisper_model(path, local_files_only=True)
    print(f"Downloaded {repo}. Dictation is ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
