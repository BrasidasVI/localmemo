"""Dictation: the speech service and its HTTP endpoints. Real PyAV decoding; the Whisper model is fake.

All test audio is made in memory with PyAV (no system ffmpeg, no committed fixtures).

Run: .venv/bin/python -m unittest discover tests
"""
from __future__ import annotations

import builtins
import http.client
import io
import json
import logging
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "harness"))

import dictation  # noqa: E402
import dictation_models  # noqa: E402

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except Exception:  # noqa: BLE001
    HAVE_NUMPY = False

try:
    import av  # noqa: F401
    HAVE_AV = True
except Exception:  # noqa: BLE001
    HAVE_AV = False
SENTINEL_TEXT = "SENTINEL-7f3a-transcript"
SENTINEL_AUDIO = b"SENTINEL-AUDIO"


# (container, codec, options) per kind; the browser sends webm/opus, ogg/opus or mp4/aac.
KINDS = {"webm": ("webm", "libopus", {}), "ogg": ("ogg", "libopus", {}), "mp4": ("mp4", "aac", {}),
         "fmp4": ("mp4", "aac", {"movflags": "frag_keyframe+empty_moov"})}


def make_audio(seconds: float, kind: str = "webm") -> bytes:
    """A 440 Hz tone encoded in memory with PyAV."""
    import numpy as np
    fmt, codec, opts = KINDS[kind]
    rate = 48000
    buf = io.BytesIO()
    with av.open(buf, "w", format=fmt, options=opts) as c:
        stream = c.add_stream(codec, rate=rate)
        stream.codec_context.layout = "mono"
        stream.codec_context.bit_rate = 16000
        size = stream.codec_context.frame_size or 960
        total = int(rate * seconds)
        for start in range(0, total, size):
            n = min(size, total - start)
            t = (np.arange(start, start + n) / rate).astype(np.float32)
            frame = av.AudioFrame.from_ndarray((0.3 * np.sin(2 * np.pi * 440 * t)).reshape(1, -1),
                                               format="flt", layout="mono")
            frame.sample_rate = rate
            for packet in stream.encode(frame):
                c.mux(packet)
        for packet in stream.encode(None):
            c.mux(packet)
    return buf.getvalue()


def video_only() -> bytes:
    """A webm with a video stream and no audio."""
    import numpy as np
    buf = io.BytesIO()
    with av.open(buf, "w", format="webm") as c:
        stream = c.add_stream("libvpx", rate=10)
        stream.width, stream.height, stream.pix_fmt = 32, 32, "yuv420p"
        for _ in range(3):
            frame = av.VideoFrame.from_ndarray(np.zeros((32, 32, 3), dtype=np.uint8), format="rgb24")
            for packet in stream.encode(frame):
                c.mux(packet)
        for packet in stream.encode(None):
            c.mux(packet)
    return buf.getvalue()


class Seg:
    def __init__(self, text, no_speech_prob=0.0, avg_logprob=-0.2):
        self.text, self.no_speech_prob, self.avg_logprob = text, no_speech_prob, avg_logprob


class FakeModel:
    def __init__(self, segments=None, delay=0.0):
        self.segments = segments if segments is not None else [Seg("Does the rule apply?")]
        self.delay = delay
        self.calls = []
        self.running = 0
        self.max_running = 0
        self._guard = threading.Lock()

    def transcribe(self, audio, **kw):
        with self._guard:
            self.running += 1
            self.max_running = max(self.max_running, self.running)
        self.calls.append(kw)
        try:
            if self.delay:
                time.sleep(self.delay)
            return iter(self.segments), None
        finally:
            with self._guard:
                self.running -= 1


def ready_service(model=None, environ=None):
    svc = dictation.DictationService(environ={} if environ is None else environ)
    model = model or FakeModel()
    svc.start(loader=lambda repo: model)
    svc.thread.join(5)
    assert svc.status()["state"] == "ready", svc.status()
    return svc, model


FAKE_AV = mock.Mock()         # for state tests that never decode


class EnvCase(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)


class ServiceStates(EnvCase):
    def test_import_has_no_side_effects(self):
        before_env, before_threads = dict(os.environ), threading.active_count()
        import importlib
        importlib.reload(dictation)
        self.assertEqual(dict(os.environ), before_env)
        self.assertEqual(threading.active_count(), before_threads)

    def test_off(self):
        svc = dictation.DictationService(environ={"LOCALMEMO_DICTATION": "off"})
        loader = mock.Mock()
        svc.start(loader=loader)
        self.assertEqual(svc.status()["state"], "off")
        loader.assert_not_called()
        self.assertIsNone(svc.thread)

    def test_unknown_model(self):
        svc = dictation.DictationService(environ={"LOCALMEMO_STT_MODEL": "large-v3"})
        svc.start(loader=mock.Mock())
        self.assertEqual(svc.status()["state"], "unavailable")
        self.assertEqual(svc.status()["reason"], dictation.R_UNKNOWN_MODEL)

    def test_av_missing_never_starts_the_loader(self):
        svc = dictation.DictationService(environ={})
        loader = mock.Mock()
        with mock.patch.dict(sys.modules, {"av": None}):         # import av raises ImportError
            svc.start(loader=loader, np_module=object())
        self.assertEqual(svc.status()["reason"], dictation.R_NO_PACKAGE)
        loader.assert_not_called()
        self.assertIsNone(svc.thread)

    def test_start_quiets_libav_logging(self):
        fake_av = mock.Mock()
        fake_av.logging.PANIC = 0
        svc = dictation.DictationService(environ={})
        svc.start(loader=lambda repo: FakeModel(), np_module=object(), av_module=fake_av)
        svc.thread.join(5)
        fake_av.logging.set_level.assert_called_once_with(0)

    def test_import_needs_no_av(self):
        import importlib
        with mock.patch.dict(sys.modules, {"av": None, "numpy": None, "faster_whisper": None}):
            mod = importlib.reload(dictation)
            self.assertTrue(hasattr(mod, "DictationService"))
        importlib.reload(dictation)

    def test_package_missing(self):
        svc = dictation.DictationService(environ={})
        real_import = builtins.__import__

        def fake_import(name, *a, **k):
            if name in ("faster_whisper", "numpy", "av"):
                raise ImportError(name)
            return real_import(name, *a, **k)

        with mock.patch("builtins.__import__", fake_import):
            svc.start()
        self.assertEqual(svc.status()["reason"], dictation.R_NO_PACKAGE)

    def test_model_not_downloaded(self):
        svc = dictation.DictationService(environ={})

        def loader(repo):
            raise type("LocalEntryNotFoundError", (Exception,), {})("secret path /home/x")

        svc.start(loader=loader, np_module=object(), av_module=FAKE_AV)
        svc.thread.join(5)
        self.assertEqual(svc.status()["state"], "unavailable")
        self.assertEqual(svc.status()["reason"], dictation.R_NOT_DOWNLOADED)
        self.assertNotIn("secret", json.dumps(svc.status()))

    def test_loading_then_ready(self):
        gate = threading.Event()
        svc = dictation.DictationService(environ={})
        svc.start(loader=lambda repo: (gate.wait(5), FakeModel())[1], np_module=object(), av_module=FAKE_AV)
        self.assertEqual(svc.status()["state"], "loading")
        gate.set()
        svc.thread.join(5)
        self.assertEqual(svc.status()["state"], "ready")

    def test_model_is_loaded_with_the_allowlisted_repo(self):
        seen = []
        svc = dictation.DictationService(environ={"LOCALMEMO_STT_MODEL": "base.en"})
        svc.start(loader=lambda repo: seen.append(repo) or FakeModel(), np_module=object(), av_module=FAKE_AV)
        svc.thread.join(5)
        self.assertEqual(seen, ["Systran/faster-whisper-base.en"])

    def test_real_loader_is_offline(self):
        fake_module = mock.Mock()
        with mock.patch.dict(sys.modules, {"faster_whisper": fake_module}):
            dictation._real_loader("Systran/faster-whisper-small.en")
        kwargs = fake_module.WhisperModel.call_args.kwargs
        self.assertIs(kwargs["local_files_only"], True)
        self.assertEqual(kwargs["device"], "cpu")


@unittest.skipUnless(HAVE_NUMPY and HAVE_AV, "needs numpy and av (requirements-dictation.txt)")
class Transcribing(EnvCase):
    def test_text_and_arguments(self):
        svc, model = ready_service()
        self.assertEqual(svc.transcribe(make_audio(1), "audio/webm"), "Does the rule apply?")
        kw = model.calls[0]
        self.assertEqual(kw["language"], "en")
        self.assertTrue(kw["vad_filter"])
        self.assertFalse(kw["condition_on_previous_text"])
        self.assertEqual(kw["initial_prompt"], dictation.PROMPT)

    def test_every_container_decodes_to_16k_mono_float32(self):
        svc, _ = ready_service()
        for kind, ctype in (("webm", "audio/webm"), ("ogg", "audio/ogg"), ("mp4", "audio/mp4"),
                            ("fmp4", "audio/mp4")):
            with self.subTest(kind=kind):
                audio = svc.decode(make_audio(1, kind), ctype)
                self.assertEqual(audio.ndim, 1)
                self.assertEqual(str(audio.dtype), "float32")
                self.assertAlmostEqual(len(audio) / dictation.SAMPLE_RATE, 1.0, delta=0.1)

    def test_fragmented_mp4(self):
        svc, _ = ready_service()
        self.assertEqual(svc.transcribe(make_audio(1, "fmp4"), "audio/mp4"), "Does the rule apply?")

    def test_too_short_returns_empty_without_the_model(self):
        svc, model = ready_service()
        self.assertEqual(svc.transcribe(make_audio(0.05), "audio/webm"), "")
        self.assertEqual(model.calls, [])

    def test_over_200_seconds_is_413(self):
        svc, _ = ready_service()
        with self.assertRaises(dictation.DictationError) as cm:
            svc.transcribe(make_audio(201), "audio/webm")
        self.assertEqual(cm.exception.status, 413)

    def test_packet_cap_is_400(self):
        svc, _ = ready_service()
        with mock.patch.object(dictation, "MAX_PACKETS", 5):
            with self.assertRaises(dictation.DictationError) as cm:
                svc.decode(make_audio(1), "audio/webm")
        self.assertEqual((cm.exception.status, cm.exception.message), (400, "audio could not be read"))

    def test_no_audio_stream_is_400(self):
        svc, _ = ready_service()
        with self.assertRaises(dictation.DictationError) as cm:
            svc.decode(video_only(), "audio/webm")
        self.assertEqual((cm.exception.status, cm.exception.message), (400, "no audio stream"))

    def test_garbage_is_400_without_stderr_text(self):
        svc, _ = ready_service()
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            with self.assertRaises(dictation.DictationError) as cm:
                svc.transcribe(b"this is not audio at all" * 20, "audio/webm")
        self.assertEqual(cm.exception.status, 400)
        self.assertEqual(cm.exception.message, "audio could not be read")
        self.assertEqual(err.getvalue(), "")

    def test_zero_frames_is_an_empty_array(self):
        svc, model = ready_service()
        # A recording cut off right after its header: an audio stream with no packets.
        full = make_audio(1, "webm")
        empty = full[:full.find(bytes.fromhex("1F43B675")) + 4]      # up to the first Cluster id
        audio = svc.decode(empty, "audio/webm")
        self.assertEqual(len(audio), 0)
        self.assertEqual(svc.transcribe(empty, "audio/webm"), "")
        self.assertEqual(model.calls, [])

    def test_never_two_transcriptions_at_once(self):
        model = FakeModel(delay=0.4)
        svc, _ = ready_service(model)
        audio = make_audio(1)
        results, errors = [], []

        def run():
            try:
                results.append(svc.transcribe(audio, "audio/webm"))
            except dictation.DictationError as e:
                errors.append(e.status)

        with mock.patch.object(dictation, "BUSY_WAIT", 0.1):
            threads = [threading.Thread(target=run) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(10)
        self.assertEqual(model.max_running, 1)
        self.assertEqual((len(results), errors), (1, [503]))


class Hallucinations(unittest.TestCase):
    def test_clean_text(self):
        c = dictation.clean_text
        self.assertEqual(c(dictation.PROMPT), "")
        self.assertEqual(c("far section 292a"), "")                 # two distinct prompt terms, nothing else
        self.assertEqual(c("section 292A"), "section 292A")         # one term on its own is kept
        self.assertEqual(c("Thank you."), "")
        self.assertEqual(c("Does section 292A apply to us?"), "Does section 292A apply to us?")
        self.assertEqual(c("Okay, so what about the FAR threshold?"), "Okay, so what about the FAR threshold?")
        self.assertEqual(c("   "), "")

    @unittest.skipUnless(HAVE_NUMPY and HAVE_AV, "needs numpy and av (requirements-dictation.txt)")
    def test_segments_with_no_speech_are_dropped(self):
        model = FakeModel([Seg("ghost words", no_speech_prob=0.9, avg_logprob=-1.5), Seg("real words")])
        svc, _ = ready_service(model)
        self.assertEqual(svc.transcribe(make_audio(1), "audio/webm"), "real words")
        model2 = FakeModel([Seg("unsure but speech", no_speech_prob=0.9, avg_logprob=-0.3)])
        svc2, _ = ready_service(model2)
        self.assertEqual(svc2.transcribe(make_audio(1), "audio/webm"), "unsure but speech")


@unittest.skipUnless(HAVE_NUMPY and HAVE_AV, "needs numpy and av (requirements-dictation.txt)")
class Http(EnvCase):
    """The real request handler on a real socket, with a fake model."""

    @classmethod
    def setUpClass(cls):
        import server
        cls.server_mod = server
        cls.model = FakeModel([Seg(SENTINEL_TEXT)])
        cls.svc, _ = ready_service(cls.model)
        server.DICTATION = cls.svc
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.audio = make_audio(1)

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.server_mod.DICTATION = None

    def request(self, method, path, body=None, headers=None, raw_headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        everything = {**(headers or {}), **(raw_headers or {})}
        conn.putrequest(method, path, skip_host="Host" in everything, skip_accept_encoding=True)
        for k, v in everything.items():
            conn.putheader(k, v)
        conn.endheaders()
        if body:
            conn.send(body)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, (json.loads(data) if data and resp.getheader("Content-Type", "").startswith("application/json") else data)

    def post(self, body=b"", ctype="audio/webm", length="auto", extra=None, path="/api/dictation/transcribe"):
        headers = {"Content-Type": ctype, **(extra or {})}
        if length == "auto":
            headers["Content-Length"] = str(len(body))
        elif length is not None:
            headers["Content-Length"] = length
        return self.request("POST", path, body, headers)

    def test_status(self):
        status, data = self.request("GET", "/api/dictation/status")
        self.assertEqual((status, data["state"]), (200, "ready"))
        self.assertEqual(data["model"], "small.en")

    def test_success(self):
        status, data = self.post(self.audio)
        self.assertEqual((status, data), (200, {"text": SENTINEL_TEXT}))

    def test_content_type_with_codecs_and_case(self):
        status, data = self.post(self.audio, ctype="Audio/WebM; codecs=opus")
        self.assertEqual(status, 200)

    def test_wrong_type_is_415(self):
        self.assertEqual(self.post(b"hello", ctype="text/plain")[0], 415)

    def test_missing_length_is_411(self):
        self.assertEqual(self.post(b"", length=None)[0], 411)

    def test_chunked_is_411(self):
        self.assertEqual(self.post(b"", length=None, extra={"Transfer-Encoding": "chunked"})[0], 411)

    def test_bad_lengths_are_400(self):
        for bad in ("-1", "abc", "1.5", "+5", "99999999999999999999"):
            self.assertEqual(self.post(b"", length=bad)[0], 400, bad)

    def test_over_limit_is_413_and_the_body_is_never_read(self):
        # No body is sent. If the server tried to read the declared length it would wait, not answer.
        started = time.time()
        status, _ = self.post(b"", length=str(15 * 1024 * 1024 + 1))
        self.assertEqual(status, 413)
        self.assertLess(time.time() - started, 3)

    def test_zero_length_is_empty_text(self):
        self.assertEqual(self.post(b"", length="0"), (200, {"text": ""}))

    def test_short_body_is_400(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        conn.putrequest("POST", "/api/dictation/transcribe", skip_accept_encoding=True)
        for k, v in {"Content-Type": "audio/webm", "Content-Length": "5000"}.items():
            conn.putheader(k, v)
        conn.endheaders()
        conn.send(b"only a few bytes")
        conn.sock.shutdown(1)               # no more bytes are coming
        resp = conn.getresponse()
        self.assertEqual(resp.status, 400)
        conn.close()

    def test_not_ready_is_503_before_the_body_is_read(self):
        original = self.server_mod.DICTATION
        loading = dictation.DictationService(environ={})
        loading._set("loading")
        self.server_mod.DICTATION = loading
        try:
            status, data = self.post(self.audio)
        finally:
            self.server_mod.DICTATION = original
        self.assertEqual((status, data["state"]), (503, "loading"))

    def test_foreign_host_is_403(self):
        status, _ = self.request("GET", "/api/dictation/status", raw_headers={"Host": "evil.example"})
        self.assertEqual(status, 403)
        status, _ = self.post(self.audio, extra={"Host": "evil.example"})
        self.assertEqual(status, 403)

    def test_foreign_origin_is_403(self):
        status, _ = self.post(self.audio, extra={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        status, _ = self.post(self.audio, extra={"Origin": "http://127.0.0.1:5175"})
        self.assertEqual(status, 200)

    def test_unknown_post_path_is_404(self):
        self.assertEqual(self.post(b"{}", ctype="application/json", path="/api/nope")[0], 404)

    def test_ask_route_still_validates_as_before(self):
        status, data = self.post(b"{}", ctype="application/json", path="/api/ask")
        self.assertEqual(status, 400)
        self.assertIn("choose a document", data["error"])

    def test_status_answers_while_a_transcription_is_blocked(self):
        slow = FakeModel([Seg("slow")], delay=1.0)
        svc, _ = ready_service(slow)
        original = self.server_mod.DICTATION
        self.server_mod.DICTATION = svc
        try:
            t = threading.Thread(target=lambda: self.post(self.audio))
            t.start()
            time.sleep(0.3)
            started = time.time()
            status, data = self.request("GET", "/api/dictation/status")
            self.assertEqual(status, 200)
            self.assertLess(time.time() - started, 0.8)     # not queued behind the transcription
            t.join(10)
        finally:
            self.server_mod.DICTATION = original

    def test_no_disk_writes_during_a_request(self):
        runs_before = sorted(p.name for p in (ROOT / "runs").glob("*")) if (ROOT / "runs").exists() else []
        write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND
        real_open, real_os_open = builtins.open, os.open

        def guard_open(file, mode="r", *a, **k):
            if file != os.devnull and any(c in str(mode) for c in "wax+"):
                raise AssertionError(f"write open during request: {file!r} {mode!r}")
            return real_open(file, mode, *a, **k)

        def guard_os_open(path, flags, *a, **k):
            if path != os.devnull and flags & write_flags:
                raise AssertionError(f"write os.open during request: {path!r}")
            return real_os_open(path, flags, *a, **k)

        def boom(*a, **k):
            raise AssertionError("temporary file during request")

        with mock.patch("tempfile.mkstemp", boom), mock.patch("tempfile.NamedTemporaryFile", boom), \
                mock.patch("tempfile.TemporaryFile", boom), mock.patch("tempfile.mkdtemp", boom), \
                mock.patch("builtins.open", guard_open), mock.patch("os.open", guard_os_open):
            status, data = self.post(self.audio)
        self.assertEqual(status, 200)
        runs_after = sorted(p.name for p in (ROOT / "runs").glob("*")) if (ROOT / "runs").exists() else []
        self.assertEqual(runs_before, runs_after)

    def test_log_hygiene(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        root = logging.getLogger()
        old_level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        out, err = io.StringIO(), io.StringIO()
        try:
            with mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
                status, data = self.post(SENTINEL_AUDIO + self.audio)
        finally:
            root.removeHandler(handler)
            root.setLevel(old_level)
        self.assertIn(status, (200, 400))      # sentinel bytes in front make the audio unreadable: still no leak
        captured = stream.getvalue() + out.getvalue() + err.getvalue()
        self.assertNotIn(SENTINEL_TEXT, captured)
        self.assertNotIn("SENTINEL-AUDIO", captured)
        status, data = self.post(self.audio)
        self.assertEqual(data["text"], SENTINEL_TEXT)


class Allowlist(unittest.TestCase):
    def test_resolve(self):
        self.assertEqual(dictation_models.resolve(None), ("small.en", "Systran/faster-whisper-small.en"))
        self.assertEqual(dictation_models.resolve("base.en")[1], "Systran/faster-whisper-base.en")
        self.assertIsNone(dictation_models.resolve("../../etc"))
        self.assertIsNone(dictation_models.resolve("Systran/faster-whisper-large-v3"))


class NoDownloadInTheServer(unittest.TestCase):
    """The running server never downloads: none of these names appears in its dictation code."""

    FORBIDDEN = ("snapshot_download", "hf_hub_download", "download_model", "LOCALMEMO_STT_ALLOW_DOWNLOAD")

    def test_ast_scan(self):
        import ast
        for name in ("dictation.py", "dictation_models.py", "server.py"):
            tree = ast.parse((ROOT / "app" / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                seen = []
                if isinstance(node, ast.Name):
                    seen.append(node.id)
                elif isinstance(node, ast.Attribute):
                    seen.append(node.attr)
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    seen.append(node.value)
                elif isinstance(node, (ast.ImportFrom, ast.Import)):
                    seen += [a.name for a in node.names]
                for text in seen:
                    for bad in self.FORBIDDEN:
                        # Docstrings may name the installer; code may not.
                        if bad in text and not (isinstance(node, ast.Constant) and len(text) > 80):
                            self.fail(f"{name} mentions {bad}")


if __name__ == "__main__":
    unittest.main()
