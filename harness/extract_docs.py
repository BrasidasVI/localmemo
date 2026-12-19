#!/usr/bin/env python3
"""Extract the text of the public-law source files into documents/.extracted/<doc_id>.txt.

The extracted text is committed, so a fresh clone does not need this. Run it only to rebuild the text
from the original files (git-ignored), which must be placed at the paths listed in
eval/baseline_questions.json under "documents". The committed maps and indexes store character offsets
into these files: re-extracting with a different tool or source version means rebuilding them too
(harness/build_index.py).

Usage: python harness/extract_docs.py [--only far,caa2021] [--force]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import fetch  # noqa: E402

EXTRACT_DIR = ROOT / "documents" / ".extracted"
SPECS = ROOT / "eval" / "baseline_questions.json"


def extract_file(path: Path) -> str:
    body = path.read_bytes()
    fmt = fetch.detect_format("", body)
    policy = fetch.Policy(deadline=3600)
    if fmt == "pdf":
        text, _pages = fetch.extract_pdf(body, policy, time.monotonic())
        return text
    if fmt == "zip":
        text, _members = fetch.extract_zip(body, policy, time.monotonic())
        return text
    if fmt in fetch.BINARY_FORMATS:
        raise SystemExit(f"{path} is a binary file that cannot be read as text")
    return fetch._decode_and_extract(body, "", fmt)


def document_text(doc_id: str, spec: dict, force: bool = False) -> str:
    """The extracted text of every file of a document, in the listed order. The committed copy is used
    unless force is set or a source file is newer than it."""
    cache = EXTRACT_DIR / f"{doc_id}.txt"
    files = [ROOT / f for f in spec["files"]]
    if cache.exists() and not force and not any(f.exists() for f in files):
        return cache.read_text(encoding="utf-8")
    for f in files:
        if not f.exists():
            raise SystemExit(f"Missing document file: {f}")
    newest = max(f.stat().st_mtime for f in files)
    if cache.exists() and not force and cache.stat().st_mtime >= newest:
        return cache.read_text(encoding="utf-8")
    EXTRACT_DIR.mkdir(parents=True, exist_ok=True)
    parts = []
    for f in files:
        t0 = time.monotonic()
        print(f"  extracting {f.relative_to(ROOT)} ...", flush=True)
        parts.append(extract_file(f))
        print(f"    {len(parts[-1].split()):,} words in {time.monotonic() - t0:.0f} s", flush=True)
    text = "\n\n".join(parts)
    cache.write_bytes(text.encode("utf-8"))      # LF exactly as extracted, on every OS
    return text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", help="comma-separated document ids")
    ap.add_argument("--force", action="store_true", help="re-extract even if the text is up to date")
    args = ap.parse_args(argv)
    docs = json.loads(SPECS.read_text(encoding="utf-8"))["documents"]
    wanted = [d.strip() for d in args.only.split(",")] if args.only else list(docs)
    for doc_id in wanted:
        if doc_id not in docs:
            raise SystemExit(f"Unknown document {doc_id!r}; known: {', '.join(docs)}")
        print(f"Document {doc_id}:", flush=True)
        text = document_text(doc_id, docs[doc_id], force=args.force)
        print(f"  {len(text.split()):,} words, {len(text):,} characters", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
