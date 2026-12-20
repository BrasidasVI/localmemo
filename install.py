#!/usr/bin/env python3
"""Set up LocalMemo on this computer. Safe to run again: each step skips what is already done.

    python3 install.py           set up, asking before every download
    python3 install.py --check   only report what is missing (creates and downloads nothing)

Steps: check Python, create .venv and install requirements.txt, offer the optional extras (dictation, and
OCR for scanned or image-only PDFs and images), check Ollama, pick and pull the local model that suits this
computer (qwen3.5:4b or 9b), and optionally save a SubQ Savant API key.
Ollama itself is the one thing you install by hand: this script prints the official instructions.
Standard library only, so it runs before the virtual environment exists.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "harness"))

import config  # noqa: E402
import hardware  # noqa: E402
import platforms  # noqa: E402

# Supported Pythons: the pinned dictation packages ship ready-made builds for exactly these
# (onnxruntime 1.32.0 has none for 3.15 yet). Raise MAX_PYTHON only when every pin has a build for it.
MIN_PYTHON = (3, 12)
MAX_PYTHON = (3, 14)
# (sys.platform, platform.machine().lower()) pairs each extra has ready-made builds for (harness/platforms.py).
DICTATION_PLATFORMS = platforms.DICTATION_PLATFORMS
OCR_PLATFORMS = platforms.OCR_PLATFORMS
CHECK_OCR = ROOT / "scripts" / "check_ocr.py"
VENV = ROOT / ".venv"
OLLAMA_DOWNLOAD = "https://ollama.com/download"
OLLAMA_LINUX = "curl -fsSL https://ollama.com/install.sh | sh"
PULL_READ_TIMEOUT = 120


class Abort(Exception):
    """Stop with this message and exit code 1."""


# ---------------------------------------------------------------- helpers

def say(msg: str = "") -> None:
    print(msg, flush=True)


def ask(prompt: str, default: bool, input_fn=input) -> bool:
    suffix = " [Y/n] " if default else " [y/N] "
    answer = input_fn(prompt + suffix).strip().lower()
    return default if not answer else answer in ("y", "yes")


def venv_python(root: Path = VENV, os_name: str | None = None) -> Path:
    return root / ("Scripts/python.exe" if (os_name or os.name) == "nt" else "bin/python")


def python_version_of(exe: Path, run=subprocess.run) -> tuple[int, int] | None:
    try:
        out = run([str(exe), "-c", "import sys; print(sys.version_info[0], sys.version_info[1])"],
                  capture_output=True, text=True, timeout=30, check=False)
        major, minor = out.stdout.split()
        return int(major), int(minor)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def version_text(v) -> str:
    return ".".join(str(x) for x in v[:2])


def supported_python(v) -> bool:
    return MIN_PYTHON <= tuple(v[:2]) <= MAX_PYTHON


SUPPORTED_TEXT = f"{version_text(MIN_PYTHON)}–{version_text(MAX_PYTHON)}"


# ---------------------------------------------------------------- Ollama

def ollama_version(host: str, get=None) -> str | None:
    try:
        if get:
            return get(f"{host}/api/version").get("version", "?")
        with urllib.request.urlopen(f"{host}/api/version", timeout=3) as r:
            return json.load(r).get("version", "?")
    except Exception:  # noqa: BLE001
        return None


def ollama_models(host: str, get=None) -> list[str]:
    try:
        if get:
            data = get(f"{host}/api/tags")
        else:
            with urllib.request.urlopen(f"{host}/api/tags", timeout=5) as r:
                data = json.load(r)
        return [m.get("name") for m in data.get("models", [])]
    except Exception:  # noqa: BLE001
        return []


def ollama_instructions(platform_name: str | None = None) -> str:
    plat = platform_name or sys.platform
    if plat.startswith("linux"):
        return (f"Install Ollama with its official script (it asks for your sudo password):\n"
                f"    {OLLAMA_LINUX}\n  or see {OLLAMA_DOWNLOAD}/linux")
    return f"Download and run the Ollama installer from {OLLAMA_DOWNLOAD}"


def pull(model: str, host: str, opener=None, out=print) -> None:
    """ollama pull through its HTTP API, with progress. Raises RuntimeError on an error line."""
    opener = opener or urllib.request.urlopen
    req = urllib.request.Request(f"{host}/api/pull", json.dumps({"model": model, "stream": True}).encode(),
                                 {"Content-Type": "application/json"})
    shown = ""
    with opener(req, timeout=PULL_READ_TIMEOUT) as r:
        for raw in r:
            if not raw.strip():
                continue
            msg = json.loads(raw)
            if msg.get("error"):
                raise RuntimeError(msg["error"])
            status = msg.get("status", "")
            total, done = msg.get("total"), msg.get("completed")
            line = f"  {status}" + (f" {done * 100 // total}%" if total and done else "")
            if line != shown:
                out(line)
                shown = line
            if status == "success":
                return
    raise RuntimeError("the download ended before it finished")


# ---------------------------------------------------------------- the steps

class Installer:
    def __init__(self, check: bool, interactive: bool, input_fn=input, getpass_fn=getpass.getpass,
                 run=subprocess.run, get=None, opener=None, env_path: Path = config.ENV_PATH,
                 venv_root: Path = VENV, recommend=hardware.recommend, fits=hardware.fits_gpu,
                 which=shutil.which, builder=None, version=sys.version_info,
                 platform_id=(sys.platform, platform.machine())):
        self.check, self.interactive = check, interactive
        self.input, self.getpass, self.run, self.get, self.opener = input_fn, getpass_fn, run, get, opener
        self.env_path, self.venv_root = env_path, venv_root
        self.recommend, self.fits, self.which = recommend, fits, which
        self.builder = builder or (lambda: venv.EnvBuilder(with_pip=True))
        self.version = version
        self.platform = platform_id
        self.missing: list[str] = []          # required items still missing
        self.notes: list[str] = []            # optional items still missing

    # 1. Python
    def python(self) -> None:
        if not supported_python(self.version):
            raise Abort(f"LocalMemo needs Python {SUPPORTED_TEXT} (3.14 recommended); this is "
                        f"{version_text(self.version)}.\n" + self.python_advice())
        say(f"Python {version_text(self.version)}: OK")

    def python_advice(self) -> str:
        """How to run the installer with a supported Python: one already installed, or how to get 3.14."""
        windows = self.platform[0] == "win32"
        for minor in range(MAX_PYTHON[1], MIN_PYTHON[1] - 1, -1):
            if not windows and self.which(f"python3.{minor}"):
                return f"Python 3.{minor} is installed here. Run:\n    python3.{minor} install.py"
        if windows:
            return ("Install Python 3.14 from https://www.python.org/downloads/ , then run:\n"
                    "    py -3.14 install.py")
        if self.platform[0] == "darwin":
            return ("Install Python 3.14 (it sits alongside your other Pythons):\n"
                    "    brew install python@3.14    or the installer from https://www.python.org/downloads/\n"
                    "then run:\n    python3.14 install.py")
        return ("Install Python 3.14 from your distribution's packages or https://www.python.org/downloads/ ,"
                " then run:\n    python3.14 install.py")

    # 2. Virtual environment and packages
    def environment(self) -> None:
        exe = venv_python(self.venv_root)
        if self.venv_root.exists():
            v = python_version_of(exe, self.run)
            if v is None or not supported_python(v):
                found = version_text(v) if v else "unknown"
                if self.check or not self.interactive or not ask(
                        f".venv uses Python {found}, outside {SUPPORTED_TEXT}. Recreate it with Python "
                        f"{version_text(self.version)}?", False, self.input):
                    self.missing.append(f".venv uses Python {found}; delete .venv and run install.py again")
                    return
                shutil.rmtree(self.venv_root)
        if not self.venv_root.exists():
            if self.check:
                self.missing.append(".venv (run python3 install.py)")
                return
            say("Creating .venv ...")
            try:
                self.builder().create(self.venv_root)
            except (subprocess.CalledProcessError, OSError) as e:
                shutil.rmtree(self.venv_root, ignore_errors=True)
                if "ensurepip" in str(e) or isinstance(e, subprocess.CalledProcessError):
                    raise Abort("Python could not create a virtual environment because its venv/ensurepip "
                                "module is missing. On Debian or Ubuntu install it with:\n"
                                f"    sudo apt install python3-venv    (or python{version_text(self.version)}-venv)\n"
                                "then run install.py again.") from None
                raise Abort(f"Could not create .venv: {e}") from None
        if self.check:
            say(".venv: present")
            self._ocr_report(exe)
            return
        say("Installing Python packages (requirements.txt) ...")
        self._pip(["-r", str(ROOT / "requirements.txt")])
        if not self.interactive:
            return
        self._dictation_step(exe)
        self._ocr_step(exe)

    def _dictation_step(self, exe: Path) -> None:
        if not self.dictation_supported():
            say("Dictation: not available on Intel Macs (its speech-detection package has no build for them)."
                if self.platform[0] == "darwin" else
                "Dictation: not available on this kind of computer (its packages have no build for it).")
            return
        if ask("Install optional dictation (speak your questions; about 200 MB of "
               "packages plus a 480 MB speech model)?", False, self.input):
            self.dictation(exe)

    def ocr_supported(self) -> bool:
        return (self.platform[0], self.platform[1].lower()) in OCR_PLATFORMS

    def ocr_status(self, exe: Path) -> dict | None:
        """OCR's status as the venv's Python sees it (scripts/check_ocr.py --status), or None."""
        try:
            out = self.run([str(exe), str(CHECK_OCR), "--status"], capture_output=True, text=True, timeout=120,
                           check=False)
            st = json.loads(getattr(out, "stdout", "") or "")
            return st if isinstance(st, dict) else None
        except (OSError, ValueError, subprocess.SubprocessError):
            return None

    def _ocr_report(self, exe: Path) -> None:
        """--check: OCR is optional, so it is a note, never a missing item."""
        if not self.ocr_supported():
            self.notes.append("OCR (reading scanned or image-only PDFs and images) is not available on this "
                              "kind of computer")
            return
        st = self.ocr_status(exe)
        if st and st.get("available"):
            say("OCR: on")
        else:
            self.notes.append("OCR is off (optional): scanned or image-only PDFs and images will not be "
                              "imported. Turn it on in Settings, or run python3 install.py")

    def _ocr_step(self, exe: Path) -> None:
        """Optional, so a failure here is reported and never stops the installer."""
        if not self.ocr_supported():
            say("OCR (reading scanned or image-only PDFs and images): not available on this kind of computer.")
            return
        st = self.ocr_status(exe)
        if st and st.get("available"):
            say("OCR: on")
            return
        if not ask("Install optional OCR, so LocalMemo can read scanned PDFs, PDFs printed as images, and image "
                   "files? (about 400 MB of packages, no other downloads; you can also turn it on later in "
                   "Settings)", False, self.input):
            self.notes.append("OCR is off: scanned or image-only PDFs and images will not be imported. Turn it "
                              "on any time in Settings, or run install.py again.")
            return
        if not self._pip_ok(["--only-binary=:all:", "-r", str(ROOT / "requirements-ocr.txt")]):
            self.notes.append("OCR is off: its packages failed to install (see the messages above); turn it on "
                              "in Settings or run install.py again")
            return
        out = self.run([str(exe), str(CHECK_OCR), "--selftest"], check=False)
        if getattr(out, "returncode", 0) != 0:
            self.notes.append("OCR was installed but could not read its test image (see the message above); "
                              "run install.py again to retry")
            return
        say("OCR: on")

    def _pip(self, args: list[str]) -> None:
        if not self._pip_ok(args):
            raise Abort("pip install failed (see the messages above).")

    def _pip_ok(self, args: list[str]) -> bool:
        out = self.run([str(venv_python(self.venv_root)), "-m", "pip", "install", "--disable-pip-version-check",
                        "-q", *args], check=False)
        return getattr(out, "returncode", 0) == 0

    def dictation_supported(self) -> bool:
        return (self.platform[0], self.platform[1].lower()) in DICTATION_PLATFORMS

    def dictation(self, exe: Path) -> None:
        """Optional, so a failure here is reported and never stops the installer."""
        if not self._pip_ok(["--only-binary=:all:", "-r", str(ROOT / "requirements-dictation.txt")]):
            self.notes.append("dictation is off: its packages failed to install (see the messages above); "
                              "run install.py again to retry")
            return
        self.run([str(exe), str(ROOT / "scripts" / "install_dictation.py")], check=False)

    # 3. Ollama
    def ollama(self) -> str | None:
        host = config.ollama_host()
        v = ollama_version(host, self.get)
        if v:
            say(f"Ollama {v}: running at {host}")
            return host
        if self.which("ollama"):
            self.missing.append("Ollama is installed but not running: start the Ollama app, or run "
                                "`ollama serve` in another terminal, then run install.py again")
        else:
            self.missing.append("Ollama is not installed. " + ollama_instructions() +
                                "\n  Then run install.py again.")
        return None

    # 4-5. The model
    def model(self, host: str) -> str | None:
        rec = self.recommend()
        say(f"This computer: {rec['reason']}.")
        have = ollama_models(host, self.get)
        chosen = rec["model"]
        env = config.read_env(self.env_path)
        saved = env.get("LOCALMEMO_MODEL")
        if saved in have:
            say(f"Local model {saved}: installed (saved in .env)")
            return saved
        present = [m for m in (chosen, hardware.MODEL_4B, hardware.MODEL_9B) if m and m in have]
        if chosen and chosen in have:
            say(f"Local model {chosen}: installed")
            return chosen
        if self.check or not self.interactive:
            if present:
                say(f"Local model {present[0]}: installed")
                return present[0]
            self.missing.append(f"local model {chosen or hardware.MODEL_4B} (run python3 install.py to download it)")
            return None
        sizes = hardware.SIZES_GB
        if chosen is None:
            say("A local model is not recommended on this computer; you can still use the demo.")
            if not ask(f"Download {hardware.MODEL_4B} ({sizes[hardware.MODEL_4B]} GB) anyway?", False, self.input):
                self.notes.append("no local model: live research is off, the demo works")
                return None
            chosen = hardware.MODEL_4B
        else:
            other = hardware.MODEL_4B if chosen == hardware.MODEL_9B else hardware.MODEL_9B
            answer = self.input(f"Download {chosen} ({sizes[chosen]} GB)? [Y/n/{other.split(':')[1]}] "
                                f"({other} is {sizes[other]} GB) ").strip().lower()
            if answer in ("n", "no"):
                self.notes.append("no local model downloaded: live research is off until you run install.py again")
                return None
            if answer == other.split(":")[1]:
                chosen = other
        say(f"Downloading {chosen} through Ollama ...")
        try:
            pull(chosen, host, self.opener, say)
        except Exception as e:  # noqa: BLE001
            raise Abort(f"The download of {chosen} failed: {e}") from None
        if rec.get("accelerator") in ("nvidia", "apple"):
            fit = self.fits(chosen, host)
            if fit is False and chosen == hardware.MODEL_9B:
                say(f"{chosen} does not fit in GPU memory at LocalMemo's context size and would be slow.")
                if ask(f"Download {hardware.MODEL_4B} ({sizes[hardware.MODEL_4B]} GB) instead?", True, self.input):
                    pull(hardware.MODEL_4B, host, self.opener, say)
                    chosen = hardware.MODEL_4B
            elif fit is True:
                say(f"{chosen} fits in GPU memory: OK")
        return chosen

    # 6. Savant key
    def savant_key(self) -> str | None:
        env = config.read_env(self.env_path)
        has = bool(env.get("SUBQ_API_KEY"))
        if self.check or not self.interactive:
            if not has:
                self.notes.append("no SubQ Savant API key (optional: only to map your own client documents)")
            else:
                say("Savant API key: saved")
            return None
        say("\nA SubQ Savant API key is optional. LocalMemo uses Savant only to map your own client documents\n"
            "(after you review the redacted text). Research on the included public law works without it.")
        prompt = ("A key is already saved; press Enter to keep it, or paste a new one: " if has
                  else "Paste your Savant API key, or press Enter to skip: ")
        while True:
            key = self.getpass(prompt).strip()
            if not key:
                if not has:
                    self.notes.append("no SubQ Savant API key (optional: add it later in Settings)")
                return None
            try:
                return config.check_secret(key)
            except config.EnvError as e:
                say(f"  {e}; try again.")

    def main(self) -> int:
        try:
            self.python()
            self.environment()
            host = self.ollama()
            model = self.model(host) if host else None
            key = self.savant_key()
            updates = {}
            if model:
                updates["LOCALMEMO_MODEL"] = model
            if key:
                updates["SUBQ_API_KEY"] = key
            if updates and not self.check:
                current = config.read_env(self.env_path)
                if any(current.get(k) != v for k, v in updates.items()):
                    config.write_env(self.env_path, updates)
                    say("Saved settings to .env (readable only by you).")
        except Abort as e:
            say(f"\n{e}")
            return 1
        say()
        for n in self.notes:
            say(f"Note: {n}")
        if self.missing:
            say("Still needed:")
            for m in self.missing:
                say(f"- {m}")
            return 1
        say("Ready. Start LocalMemo with:")
        say(f"    {venv_python(self.venv_root).relative_to(ROOT) if self.venv_root.is_relative_to(ROOT) else venv_python(self.venv_root)} app/server.py")
        say("then open http://127.0.0.1:8765/")
        return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="only report what is missing; change nothing")
    args = ap.parse_args(argv)
    interactive = sys.stdin.isatty() and not args.check
    if not interactive and not args.check:
        say("No terminal: checking only (nothing is created or downloaded).")
    return Installer(check=args.check or not interactive, interactive=interactive).main()


if __name__ == "__main__":
    raise SystemExit(main())
