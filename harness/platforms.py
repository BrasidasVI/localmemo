"""Which kinds of computer the optional extras can be installed on. Standard library only, imports nothing
from the project, so install.py can use it before the virtual environment exists.

A platform is (sys.platform, platform.machine().lower()).
"""
from __future__ import annotations

import platform
import sys

# The pinned dictation packages ship ready-made builds for these. Intel Macs have none (onnxruntime stopped
# making them).
DICTATION_PLATFORMS = frozenset({("linux", "x86_64"), ("linux", "aarch64"), ("win32", "amd64"),
                                 ("win32", "arm64"), ("darwin", "arm64")})

# Every pin in requirements-ocr.txt has a wheel for Python 3.12-3.14 on these (checked against PyPI).
# Windows on ARM is missing: no pyclipper release has ever shipped a win_arm64 wheel.
OCR_PLATFORMS = DICTATION_PLATFORMS - {("win32", "arm64")}


def current_platform(plat: str | None = None, machine: str | None = None) -> tuple[str, str]:
    return (plat or sys.platform, (machine or platform.machine()).lower())
