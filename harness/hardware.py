"""Which local model suits this computer: qwen3.5:9b, qwen3.5:4b, or none (demo only).

Standard library only. Every probe has a short timeout and falls through on any failure;
recommend() never raises.

Tested setups: 4B on an 8 GB RTX 3070, 9B on a 16 GB M5 MacBook Air.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.request

MODEL_9B = "qwen3.5:9b"
MODEL_4B = "qwen3.5:4b"
# Download sizes as Ollama lists them (ollama list on the test machine, Dec 2026).
SIZES_GB = {MODEL_4B: 3.3, MODEL_9B: 6.6}
PROBE_TIMEOUT = 5
APP_NUM_CTX = 65536          # the context size app/server.py runs the model at


def _run(argv: list[str], run=subprocess.run) -> str | None:
    if shutil.which(argv[0]) is None and run is subprocess.run:
        return None
    try:
        out = run(argv, capture_output=True, text=True, timeout=PROBE_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return out.stdout if out.returncode == 0 else None


def nvidia_vram_gb(run=subprocess.run) -> float | None:
    out = _run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"], run)
    if not out:
        return None
    sizes = []
    for line in out.splitlines():
        try:
            sizes.append(float(line.strip()) / 1024.0)       # MiB -> GiB
        except ValueError:
            continue
    return max(sizes) if sizes else None


def mac_memory_gb(run=subprocess.run) -> float | None:
    out = _run(["sysctl", "-n", "hw.memsize"], run)
    try:
        return int(out.strip()) / 1024 ** 3 if out else None
    except ValueError:
        return None


def linux_memory_gb() -> float | None:
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1024 ** 3
    except (ValueError, OSError, AttributeError):
        return None


def windows_memory_gb() -> float | None:
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
            return None
        return stat.ullTotalPhys / 1024 ** 3
    except Exception:  # noqa: BLE001
        return None


def _result(model, reason, accelerator, memory_gb) -> dict:
    return {"model": model, "reason": reason, "accelerator": accelerator,
            "memory_gb": round(memory_gb, 1) if memory_gb else None}


def _cpu_rule(ram: float | None, accelerator: str = "cpu") -> dict:
    if ram is not None and ram < 8:
        return _result(None, f"{ram:.0f} GB of memory is too little for a local model: use the demo",
                       accelerator, ram)
    return _result(MODEL_4B, "no supported GPU: the 4B model runs on the CPU and is slow"
                   + ("" if ram else " (memory size unknown)"), accelerator, ram)


def recommend(platform_name: str | None = None, machine: str | None = None, run=subprocess.run,
              ram_probe=None) -> dict:
    """{"model": "qwen3.5:9b" | "qwen3.5:4b" | None, "reason", "accelerator", "memory_gb"}."""
    try:
        plat = platform_name or sys.platform
        mach = (machine or platform.machine() or "").lower()
        vram = nvidia_vram_gb(run)
        if vram is not None:
            if vram >= 12:
                return _result(MODEL_9B, f"NVIDIA GPU with {vram:.0f} GB of memory", "nvidia", vram)
            if vram >= 6:
                return _result(MODEL_4B, f"NVIDIA GPU with {vram:.0f} GB of memory (9B needs about 12 GB)",
                               "nvidia", vram)
        if plat == "darwin":
            ram = ram_probe() if ram_probe else mac_memory_gb(run)
            if mach == "arm64":
                if ram is None:
                    return _result(MODEL_4B, "Apple Silicon (memory size unknown)", "apple", None)
                if ram >= 16:
                    return _result(MODEL_9B, f"Apple Silicon with {ram:.0f} GB of unified memory",
                                   "apple", ram)
                if ram >= 8:
                    return _result(MODEL_4B, f"Apple Silicon with {ram:.0f} GB of unified memory "
                                             "(9B needs 16 GB)", "apple", ram)
                return _result(None, f"Apple Silicon with {ram:.0f} GB: too little for a local model; "
                                     "use the demo", "apple", ram)
            return _cpu_rule(ram)
        if ram_probe:
            ram = ram_probe()
        elif plat.startswith("win"):
            ram = windows_memory_gb()
        else:
            ram = linux_memory_gb()
        return _cpu_rule(ram)
    except Exception:  # noqa: BLE001 - never raise
        return _result(MODEL_4B, "hardware could not be checked", "unknown", None)


# ---------------------------------------------------------------- does the model fit the GPU?

def _post(url: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _get(url: str, timeout: float) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def fits_gpu(model: str, host: str, post=_post, get=_get, load_timeout: float = 300) -> bool | None:
    """Load the model at the app's context size with a 1-token request, then ask Ollama where it sits.
    True: wholly in GPU memory. False: partly on the CPU (slow). None: unknown."""
    try:
        post(f"{host}/api/generate", {"model": model, "prompt": "ok", "stream": False,
                                       "options": {"num_predict": 1, "num_ctx": APP_NUM_CTX}}, load_timeout)
        running = get(f"{host}/api/ps", 10).get("models") or []
    except Exception:  # noqa: BLE001
        return None
    names = {model, model + ":latest"}
    for m in running:
        if m.get("name") in names or m.get("model") in names:
            size, vram = m.get("size") or 0, m.get("size_vram") or 0
            if size <= 0:
                return None
            return vram >= size
    return None
