#!/usr/bin/env python3
"""Report whether OCR can run here, or check that it reads the bundled test image. Runs in the venv.

    .venv/bin/python scripts/check_ocr.py --status     print OCR's status as JSON; exit 0
    .venv/bin/python scripts/check_ocr.py --selftest   OCR app/ocr_selftest.png

--selftest exit codes: 0 the test words were read; 1 OCR is not available; 2 the image was read but the
words were not found; 3 OCR failed with an error. Nothing is downloaded: the models ship in the package.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "harness"))
import ocr  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--status", action="store_true")
    mode.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    st = ocr.status()
    if args.status:
        print(json.dumps(st))
        return 0
    if not st["available"]:
        print(f"OCR is not available: {st['reason']}")
        return 1
    try:
        ok, text = ocr.selftest()
    except Exception as exc:  # noqa: BLE001
        print(f"OCR failed: {type(exc).__name__}: {exc}")
        return 3
    print("OCR self-test passed" if ok else f"OCR self-test did not find the test words; it read: {text!r}")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
