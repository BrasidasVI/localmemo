#!/usr/bin/env python3
"""Make app/ocr_selftest.png, the image the OCR self-test reads. Deterministic: a fixed sentence
(ocr.SELFTEST_TEXT) in Pillow's bundled scalable default font, black on white, 1600x400.

    .venv/bin/python scripts/make_ocr_selftest.py      (needs Pillow, from requirements-ocr.txt)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "harness"))
import ocr  # noqa: E402


def main() -> int:
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("L", (1600, 400), 255)
    draw = ImageDraw.Draw(im)
    font = ImageFont.load_default(size=56)
    words = ocr.SELFTEST_TEXT.split()
    half = len(words) // 2
    draw.text((80, 110), " ".join(words[:half]), fill=0, font=font)
    draw.text((80, 210), " ".join(words[half:]), fill=0, font=font)
    im.save(ocr.SELFTEST_IMAGE, optimize=True)
    print(f"wrote {ocr.SELFTEST_IMAGE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
