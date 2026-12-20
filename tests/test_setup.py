"""Onboarding: .env handling, the Ollama address, hardware detection and install.py.

Everything is faked (commands, network, prompts): nothing is installed or downloaded.
Run: .venv/bin/python -m unittest tests.test_setup
"""
from __future__ import annotations

import io
import json
import multiprocessing
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
import hardware  # noqa: E402
import install  # noqa: E402


def _write_many(path, key, n):
    for i in range(n):
        config.write_env(Path(path), {f"{key}": str(i)})


def _hold_lock_then_die(path, ready):
    import os as _os
    with config._file_lock(Path(path)):
        ready.set()
        _os._exit(0)          # die holding the lock; the OS must release it


class EnvFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / ".env"

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse(self):
        text = ('# comment\nexport A=1\nB = "two words"\nC=\'single\'\nD=plain # trailing\nE="q\\"uote"\n'
                "not a line\n=bad\n")
        self.assertEqual(config.parse_env(text), {"A": "1", "B": "two words", "C": "single", "D": "plain",
                                                  "E": 'q"uote'})

    def test_load_does_not_override(self):
        self.path.write_text("LM_TEST_X=from_file\nLM_TEST_Y=y\n")
        with mock.patch.dict(os.environ, {"LM_TEST_X": "from_shell"}):
            config.load_env(self.path)
            self.assertEqual(os.environ["LM_TEST_X"], "from_shell")
            self.assertEqual(os.environ["LM_TEST_Y"], "y")
        os.environ.pop("LM_TEST_Y", None)

    def test_write_keeps_other_lines_and_round_trips(self):
        self.path.write_text("# my notes\nOTHER=keep\nSUBQ_API_KEY=old\n")
        values = ["abc_DEF-123", "has space", 'quote"and\\slash', "#hash", ""]
        for v in values:
            got = config.write_env(self.path, {"SUBQ_API_KEY": v})
            self.assertEqual(got["SUBQ_API_KEY"], v)
        text = self.path.read_text()
        self.assertTrue(text.startswith("# my notes\nOTHER=keep\n"))
        self.assertEqual(text.count("SUBQ_API_KEY="), 1)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        config.write_env(self.path, remove=("SUBQ_API_KEY",))
        self.assertEqual(config.read_env(self.path), {"OTHER": "keep"})

    def test_bad_keys_and_values(self):
        with self.assertRaises(config.EnvError):
            config.write_env(self.path, {"BAD KEY": "x"})
        with self.assertRaises(config.EnvError):
            config.write_env(self.path, {"K": "line\nINJECT=1"})
        for bad in ("", "a b", "a\nb", "a\x00b"):
            with self.assertRaises(config.EnvError):
                config.check_secret(bad)

    def test_threads_do_not_lose_updates(self):
        threads = [threading.Thread(target=_write_many, args=(self.path, f"K{t}", 20)) for t in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(config.read_env(self.path), {f"K{t}": "19" for t in range(4)})

    @unittest.skipIf(os.name == "nt", "fork-based check")
    def test_processes_do_not_lose_updates(self):
        ctx = multiprocessing.get_context("fork")
        procs = [ctx.Process(target=_write_many, args=(str(self.path), f"P{n}", 15)) for n in range(3)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(30)
        self.assertEqual(config.read_env(self.path), {f"P{n}": "14" for n in range(3)})

    @unittest.skipIf(os.name == "nt", "fork-based check")
    def test_a_killed_lock_holder_does_not_block(self):
        ctx = multiprocessing.get_context("fork")
        ready = ctx.Event()
        p = ctx.Process(target=_hold_lock_then_die, args=(str(self.path), ready))
        p.start()
        ready.wait(10)
        p.join(10)
        done = threading.Event()
        threading.Thread(target=lambda: (config.write_env(self.path, {"A": "1"}), done.set()), daemon=True).start()
        self.assertTrue(done.wait(5), "write_env blocked on a dead process's lock")


class OllamaHost(unittest.TestCase):
    def test_forms(self):
        h = config.ollama_host
        self.assertEqual(h(""), "http://127.0.0.1:11434")
        self.assertEqual(h("0.0.0.0"), "http://127.0.0.1:11434")
        self.assertEqual(h("0.0.0.0:9000"), "http://127.0.0.1:9000")
        self.assertEqual(h("localhost"), "http://localhost:11434")
        self.assertEqual(h("http://box:11434/"), "http://box:11434")
        self.assertEqual(h("https://ollama.example"), "https://ollama.example:443")
        self.assertEqual(h("http://[::1]:11434"), "http://[::1]:11434")

    def test_local_model_order(self):
        with mock.patch.dict(os.environ, {"LOCALMEMO_MODEL": "qwen3.5:9b"}):
            self.assertEqual(config.local_model(), "qwen3.5:9b")
        with mock.patch.dict(os.environ, {"LOCALMEMO_MODEL": ""}), \
                mock.patch.object(config, "recommendation", return_value={"model": None}):
            self.assertEqual(config.local_model(), config.FALLBACK_MODEL)
        with mock.patch.dict(os.environ, {"LOCALMEMO_MODEL": ""}), \
                mock.patch.object(config, "recommendation", side_effect=RuntimeError):
            self.assertEqual(config.local_model(), config.FALLBACK_MODEL)


def fake_run(outputs: dict):
    """subprocess.run stand-in: outputs maps the command name to stdout, or to an exception."""
    def run(argv, **kw):
        out = outputs.get(argv[0])
        if isinstance(out, BaseException):
            raise out
        if out is None:
            return subprocess.CompletedProcess(argv, 1, "", "")
        return subprocess.CompletedProcess(argv, 0, out, "")
    return run


class Hardware(unittest.TestCase):
    def rec(self, plat, mach, outputs, ram=None):
        return hardware.recommend(platform_name=plat, machine=mach, run=fake_run(outputs),
                                  ram_probe=(lambda: ram) if ram is not None or plat != "darwin" else None)

    def test_nvidia_thresholds(self):
        self.assertEqual(self.rec("linux", "x86_64", {"nvidia-smi": "16384\n"})["model"], hardware.MODEL_9B)
        self.assertEqual(self.rec("linux", "x86_64", {"nvidia-smi": "12288\n"})["model"], hardware.MODEL_9B)
        r = self.rec("linux", "x86_64", {"nvidia-smi": "8192\n4096\n"})
        self.assertEqual((r["model"], r["accelerator"], r["memory_gb"]), (hardware.MODEL_4B, "nvidia", 8.0))
        small = self.rec("linux", "x86_64", {"nvidia-smi": "4096\n"}, ram=32)
        self.assertEqual((small["model"], small["accelerator"]), (hardware.MODEL_4B, "cpu"))

    def test_apple_silicon(self):
        gb = 1024 ** 3
        self.assertEqual(self.rec("darwin", "arm64", {"sysctl": f"{16 * gb}\n"})["model"], hardware.MODEL_9B)
        self.assertEqual(self.rec("darwin", "arm64", {"sysctl": f"{8 * gb}\n"})["model"], hardware.MODEL_4B)
        self.assertIsNone(self.rec("darwin", "arm64", {"sysctl": f"{4 * gb}\n"})["model"])

    def test_intel_mac_uses_sysctl_and_the_cpu_rule(self):
        gb = 1024 ** 3
        r = self.rec("darwin", "x86_64", {"sysctl": f"{32 * gb}\n"})
        self.assertEqual((r["model"], r["accelerator"], r["memory_gb"]), (hardware.MODEL_4B, "cpu", 32.0))
        self.assertIsNone(self.rec("darwin", "x86_64", {"sysctl": f"{4 * gb}\n"})["model"])

    def test_cpu_ram_rule(self):
        self.assertEqual(self.rec("linux", "x86_64", {}, ram=16)["model"], hardware.MODEL_4B)
        self.assertIsNone(self.rec("win32", "AMD64", {}, ram=6)["model"])

    def test_linux_and_windows_ram_probes_return_numbers_or_none(self):
        v = hardware.linux_memory_gb()
        self.assertTrue(v is None or v > 0)
        self.assertIsNone(hardware.windows_memory_gb() if os.name != "nt" else None)

    def test_failing_probes_fall_through_and_never_raise(self):
        r = self.rec("linux", "x86_64", {"nvidia-smi": subprocess.TimeoutExpired("nvidia-smi", 5)}, ram=16)
        self.assertEqual(r["model"], hardware.MODEL_4B)
        r = self.rec("darwin", "arm64", {"nvidia-smi": "garbage", "sysctl": OSError("no")})
        self.assertEqual(r["model"], hardware.MODEL_4B)
        with mock.patch.object(hardware, "nvidia_vram_gb", side_effect=RuntimeError):
            self.assertEqual(hardware.recommend()["accelerator"], "unknown")

    def test_fits_gpu(self):
        post = lambda url, body, timeout: {}  # noqa: E731
        ps = lambda models: (lambda url, timeout: {"models": models})  # noqa: E731
        m = "qwen3.5:9b"
        self.assertIsNone(hardware.fits_gpu(m, "h", post, ps([])))
        self.assertIsNone(hardware.fits_gpu(m, "h", post, ps([{"name": m, "size": 0, "size_vram": 0}])))
        self.assertTrue(hardware.fits_gpu(m, "h", post, ps([{"name": m + ":latest", "size": 9, "size_vram": 9}])))
        self.assertFalse(hardware.fits_gpu(m, "h", post, ps([{"model": m, "size": 9, "size_vram": 5}])))
        self.assertIsNone(hardware.fits_gpu(m, "h", post, ps([{"name": "other", "size": 9, "size_vram": 9}])))

        def boom(*a):
            raise OSError("down")
        self.assertIsNone(hardware.fits_gpu(m, "h", boom, ps([])))


class Stream:
    def __init__(self, lines):
        self.lines = [json.dumps(x).encode() + b"\n" for x in lines]

    def __enter__(self):
        return iter(self.lines)

    def __exit__(self, *a):
        return False


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.env = self.dir / ".env"
        self.venv_root = self.dir / ".venv"
        self.pulled = []

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, *, check=False, answers=(), keys=(), models=(), ollama=True, rec=None, version=(3, 14),
             run=None, builder=None, fits=None, venv=True, pull_lines=None, dictation="n", ocr="n",
             platform_id=("linux", "x86_64"), which=None):
        if venv:
            exe = install.venv_python(self.venv_root)
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_text("")
        answers, keys = list(answers), list(keys)

        def get(url):
            if not ollama:
                raise OSError("down")
            if url.endswith("/api/version"):
                return {"version": "0.40"}
            return {"models": [{"name": m} for m in models]}

        def opener(req, timeout=0):
            body = json.loads(req.data)
            self.pulled.append(body["model"])
            return Stream(pull_lines or [{"status": "pulling"}, {"status": "success"}])

        def run_default(argv, **kw):
            if "-c" in argv:
                return subprocess.CompletedProcess(argv, 0, "3 14\n", "")
            return subprocess.CompletedProcess(argv, 0, "", "")

        self.prompts = []

        def answer(prompt):
            self.prompts.append(prompt)
            if "dictation" in prompt:
                return dictation                  # never part of the scripted answers
            if "OCR" in prompt:
                return ocr                        # nor is OCR
            return answers.pop(0) if answers else ""

        return install.Installer(
            check=check, interactive=not check, input_fn=answer,
            getpass_fn=lambda p: keys.pop(0) if keys else "", run=run or run_default, get=get, opener=opener,
            env_path=self.env, venv_root=self.venv_root,
            recommend=lambda: rec or {"model": "qwen3.5:9b", "reason": "test", "accelerator": "apple"},
            fits=fits or (lambda m, h: True), which=which or (lambda n: None), builder=builder, version=version,
            platform_id=platform_id)

    def quiet(self, inst):
        out = io.StringIO()
        with redirect_stdout(out):
            code = inst.main()
        return code, out.getvalue()

    def dictation_run(self, install_fails=False):
        """A run() that fails the dictation pip install when told to, and records every call."""
        self.calls = []

        def run(argv, **kw):
            self.calls.append(argv)
            if "-c" in argv:
                return subprocess.CompletedProcess(argv, 0, "3 14\n", "")
            if install_fails and any("requirements-dictation" in a for a in argv):
                return subprocess.CompletedProcess(argv, 1, "", "")
            return subprocess.CompletedProcess(argv, 0, "", "")
        return run

    def dictation_installs(self):
        return [a for a in self.calls if any("requirements-dictation" in x for x in a)]

    def model_downloads(self):
        return [a for a in self.calls if any(x.endswith("install_dictation.py") for x in a)]

    def test_newer_python_stops_and_names_an_installed_supported_one(self):
        code, out = self.quiet(self.make(version=(3, 15), which=lambda n: n == "python3.13"))
        self.assertEqual(code, 1)
        self.assertIn("Python 3.12–3.14", out)
        self.assertIn("python3.13 install.py", out)

    def test_newer_python_on_a_mac_without_a_supported_one_says_how_to_get_it(self):
        code, out = self.quiet(self.make(version=(3, 15), platform_id=("darwin", "arm64")))
        self.assertEqual(code, 1)
        self.assertIn("brew install python@3.14", out)

    def test_newer_python_on_windows_uses_the_py_launcher(self):
        code, out = self.quiet(self.make(version=(3, 15), platform_id=("win32", "AMD64"),
                                         which=lambda n: n == "python3.14"))
        self.assertIn("py -3.14 install.py", out)

    def test_venv_on_an_unsupported_python_is_reported_by_check(self):
        run = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "3 15\n", "")  # noqa: E731
        code, out = self.quiet(self.make(check=True, run=run, models=["qwen3.5:9b"]))
        self.assertEqual(code, 1)
        self.assertIn(".venv uses Python 3.15", out)

    def test_dictation_is_offered_on_every_supported_computer(self):
        for plat in (("linux", "x86_64"), ("linux", "aarch64"), ("win32", "AMD64"), ("win32", "ARM64"),
                     ("darwin", "arm64")):
            with self.subTest(plat=plat):
                self.quiet(self.make(models=["qwen3.5:9b"], platform_id=plat))
                self.assertTrue(any("dictation" in p for p in self.prompts))

    def test_intel_mac_is_told_before_dictation_is_offered(self):
        code, out = self.quiet(self.make(dictation="y", models=["qwen3.5:9b"], run=self.dictation_run(),
                                         platform_id=("darwin", "x86_64")))
        self.assertEqual(code, 0)
        self.assertFalse(any("dictation" in p for p in self.prompts))
        self.assertIn("not available on Intel Macs", out)
        self.assertEqual(self.dictation_installs(), [])

    def test_a_failed_dictation_install_does_not_stop_the_installer(self):
        code, out = self.quiet(self.make(dictation="y", models=["qwen3.5:9b"],
                                         run=self.dictation_run(install_fails=True)))
        self.assertEqual(code, 0)
        self.assertIn("dictation is off: its packages failed to install", out)
        self.assertEqual(self.model_downloads(), [])

    def test_dictation_installs_then_offers_the_model(self):
        code, out = self.quiet(self.make(dictation="y", models=["qwen3.5:9b"], run=self.dictation_run()))
        self.assertEqual(code, 0)
        self.assertEqual(len(self.dictation_installs()), 1)
        self.assertEqual(len(self.model_downloads()), 1)
        self.assertNotIn("dictation is off", out)

    def test_old_python_stops(self):
        code, out = self.quiet(self.make(version=(3, 11)))
        self.assertEqual(code, 1)
        self.assertIn("Python 3.12–3.14", out)

    def test_venv_paths(self):
        self.assertEqual(install.venv_python(Path("v"), "nt"), Path("v/Scripts/python.exe"))
        self.assertEqual(install.venv_python(Path("v"), "posix"), Path("v/bin/python"))

    def test_old_venv_is_reported_by_check(self):
        run = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "3 10\n", "")  # noqa: E731
        code, out = self.quiet(self.make(check=True, run=run, models=["qwen3.5:9b"]))
        self.assertEqual(code, 1)
        self.assertIn(".venv uses Python 3.10", out)

    def test_missing_ensurepip_is_a_clean_message(self):
        class Builder:
            def create(self_, path):
                Path(path).mkdir()
                raise subprocess.CalledProcessError(1, ["python", "-m", "ensurepip"])

        code, out = self.quiet(self.make(venv=False, builder=lambda: Builder()))
        self.assertEqual(code, 1)
        self.assertIn("sudo apt install python3-venv", out)
        self.assertNotIn("Traceback", out)
        self.assertFalse(self.venv_root.exists())

    def test_check_changes_nothing(self):
        self.env.write_text("OTHER=1\n")
        before = self.env.read_text()
        code, out = self.quiet(self.make(check=True, models=[]))
        self.assertEqual(code, 1)
        self.assertIn("local model qwen3.5:9b", out)
        self.assertEqual(self.env.read_text(), before)
        self.assertEqual(self.pulled, [])

    def test_ollama_missing(self):
        code, out = self.quiet(self.make(ollama=False))
        self.assertEqual(code, 1)
        self.assertIn("Ollama is not installed", out)

    def test_declining_the_pull_writes_no_model(self):
        code, out = self.quiet(self.make(answers=["n"], models=[]))
        self.assertEqual(self.pulled, [])
        self.assertNotIn("LOCALMEMO_MODEL", config.read_env(self.env))
        self.assertIn("no local model downloaded", out)

    def test_pull_the_recommended_and_save_it(self):
        code, out = self.quiet(self.make(answers=[""], models=[]))
        self.assertEqual((code, self.pulled), (0, ["qwen3.5:9b"]))
        self.assertEqual(config.read_env(self.env)["LOCALMEMO_MODEL"], "qwen3.5:9b")
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
        asked = " ".join(self.prompts)
        self.assertIn("6.6 GB", asked)
        self.assertIn("3.3 GB", asked)                     # the other size is shown too

    def test_choose_the_other_model(self):
        self.quiet(self.make(answers=["4b"], models=[]))
        self.assertEqual(self.pulled, ["qwen3.5:4b"])

    def test_9b_that_does_not_fit_offers_4b(self):
        self.quiet(self.make(answers=["", "y"], models=[], fits=lambda m, h: False))
        self.assertEqual(self.pulled, ["qwen3.5:9b", "qwen3.5:4b"])
        self.assertEqual(config.read_env(self.env)["LOCALMEMO_MODEL"], "qwen3.5:4b")

    def test_no_recommendation_defaults_to_no(self):
        rec = {"model": None, "reason": "4 GB", "accelerator": "cpu"}
        code, out = self.quiet(self.make(rec=rec, answers=[""], models=[]))
        self.assertEqual(self.pulled, [])
        self.assertEqual(code, 0)
        self.assertIn("demo works", out)

    def test_pull_error_line_stops(self):
        code, out = self.quiet(self.make(answers=[""], models=[], pull_lines=[{"error": "no space left"}]))
        self.assertEqual(code, 1)
        self.assertIn("no space left", out)
        self.assertNotIn("LOCALMEMO_MODEL", config.read_env(self.env))

    def test_enter_keeps_an_existing_key_and_other_lines(self):
        self.env.write_text("# notes\nSUBQ_API_KEY=test-existing-0123456789\nOTHER=1\n")
        self.quiet(self.make(models=["qwen3.5:9b"], keys=[""]))
        env = config.read_env(self.env)
        self.assertEqual(env["SUBQ_API_KEY"], "test-existing-0123456789")
        self.assertEqual(env["OTHER"], "1")
        self.assertIn("# notes", self.env.read_text())

    def test_new_key_is_validated_then_saved(self):
        code, out = self.quiet(self.make(models=["qwen3.5:9b"], keys=["bad key", "good-key-0123456789"]))
        self.assertIn("try again", out)
        self.assertEqual(config.read_env(self.env)["SUBQ_API_KEY"], "good-key-0123456789")
        self.assertNotIn("good-key-0123456789", out)

    def test_missing_key_is_never_required(self):
        code, out = self.quiet(self.make(check=True, models=["qwen3.5:9b"]))
        self.assertEqual(code, 0)
        self.assertIn("optional", out)


if __name__ == "__main__":
    unittest.main()
