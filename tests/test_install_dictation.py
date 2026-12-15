"""scripts/install_dictation.py: consent before any download. The network and the model are patched."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
spec = importlib.util.spec_from_file_location("install_dictation", ROOT / "scripts" / "install_dictation.py")
inst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inst)


class NotCached(Exception):
    pass


class Run(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)
        os.environ.pop("LOCALMEMO_STT_ALLOW_DOWNLOAD", None)
        os.environ.pop("LOCALMEMO_STT_MODEL", None)
        self.calls = []
        self.cached = False

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def snapshot(self, repo, local_files_only):
        self.calls.append((repo, local_files_only))
        if local_files_only and not self.cached:
            raise NotCached()
        if not local_files_only:
            self.cached = True
        return "/cache/snapshot"

    def run_main(self, argv=(), tty=False, answer=None):
        whisper = mock.Mock()
        deps = (self.snapshot, NotCached, whisper, "/cache/hub")
        out, err = io.StringIO(), io.StringIO()
        stdin = mock.Mock()
        stdin.isatty.return_value = tty
        inputs = mock.Mock(side_effect=answer if isinstance(answer, BaseException) else None,
                           return_value=answer if not isinstance(answer, BaseException) else None)
        with mock.patch.object(inst, "_import_deps", return_value=deps), \
                mock.patch.object(sys, "stdin", stdin), mock.patch("builtins.input", inputs), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = inst.main(list(argv))
        self.whisper, self.inputs = whisper, inputs
        return code, out.getvalue(), err.getvalue()

    def downloads(self):
        return [c for c in self.calls if c[1] is False]

    def test_cache_check_always_comes_first_and_is_offline(self):
        self.run_main(tty=True, answer="no")
        self.assertEqual(self.calls[0], ("Systran/faster-whisper-small.en", True))

    def test_declining_makes_no_download(self):
        for answer in ("no", "", "y", "yes please", EOFError(), KeyboardInterrupt()):
            self.calls.clear()
            code, out, _ = self.run_main(tty=True, answer=answer)
            self.assertEqual(code, 0, answer)
            self.assertEqual(self.downloads(), [], answer)
            self.assertIn("Skipped", out)

    def test_yes_downloads_once_then_checks_offline(self):
        for answer in ("yes", "  YES  "):
            self.calls.clear()
            self.cached = False
            code, out, _ = self.run_main(tty=True, answer=answer)
            self.assertEqual(code, 0)
            self.assertEqual(self.downloads(), [("Systran/faster-whisper-small.en", False)])
            self.assertEqual(self.calls[-1], ("Systran/faster-whisper-small.en", True))
            self.whisper.assert_called_once_with("/cache/snapshot", local_files_only=True)
            self.assertIn("Dictation is ready", out)

    def test_no_terminal_no_variable_no_prompt_no_download(self):
        code, out, _ = self.run_main(tty=False)
        self.assertEqual((code, self.downloads()), (0, []))
        self.inputs.assert_not_called()

    def test_only_the_exact_value_one_counts(self):
        for value in ("true", "yes", "0", ""):
            os.environ["LOCALMEMO_STT_ALLOW_DOWNLOAD"] = value
            self.calls.clear()
            self.run_main(tty=False)
            self.assertEqual(self.downloads(), [], value)

    def test_variable_one_without_terminal_downloads_with_no_prompt(self):
        os.environ["LOCALMEMO_STT_ALLOW_DOWNLOAD"] = "1"
        code, _, _ = self.run_main(tty=False)
        self.assertEqual(code, 0)
        self.assertEqual(len(self.downloads()), 1)
        self.inputs.assert_not_called()

    def test_already_cached_means_no_prompt_and_no_download(self):
        self.cached = True
        code, out, _ = self.run_main(tty=True, answer="yes")
        self.assertEqual((code, self.downloads()), (0, []))
        self.inputs.assert_not_called()
        self.assertIn("already downloaded", out)

    def test_base_en_and_unknown_model(self):
        self.run_main(["--model", "base.en"], tty=True, answer="yes")
        self.assertEqual(self.downloads(), [("Systran/faster-whisper-base.en", False)])
        self.calls.clear()
        code, _, err = self.run_main(["--model", "large"], tty=True, answer="yes")
        self.assertEqual((code, self.calls), (2, []))
        self.assertIn("small.en", err)

    def test_environment_variable_picks_the_model(self):
        os.environ["LOCALMEMO_STT_MODEL"] = "base.en"
        self.run_main(tty=True, answer="no")
        self.assertEqual(self.calls[0][0], "Systran/faster-whisper-base.en")

    def test_prompt_text(self):
        self.inputs = None
        out = io.StringIO()
        with mock.patch.object(inst, "_import_deps", return_value=(self.snapshot, NotCached, mock.Mock(), "/cache/hub")), \
                mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda: True)), \
                mock.patch("builtins.input", return_value="no"), contextlib.redirect_stdout(out):
            inst.main([])
        text = out.getvalue()
        for needle in ("Systran/faster-whisper-small.en", "480 MB", "/cache/hub",
                       "No audio, text or other user data is sent"):
            self.assertIn(needle, text)

    def test_missing_packages(self):
        err = io.StringIO()
        with mock.patch.object(inst, "_import_deps", side_effect=ImportError("x")), contextlib.redirect_stderr(err):
            self.assertEqual(inst.main([]), 1)
        self.assertIn("requirements-dictation.txt", err.getvalue())

    def test_the_script_never_sets_hf_hub_offline(self):
        source = (ROOT / "scripts" / "install_dictation.py").read_text(encoding="utf-8")
        self.assertNotIn('"HF_HUB_OFFLINE"', source)
        self.assertNotIn("'HF_HUB_OFFLINE'", source)
        os.environ.pop("HF_HUB_OFFLINE", None)
        self.run_main(tty=True, answer="no")
        self.assertNotIn("HF_HUB_OFFLINE", os.environ)


if __name__ == "__main__":
    unittest.main()
