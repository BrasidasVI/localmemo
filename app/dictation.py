"""Dictation: speech to text on this computer. Nothing here sends audio or text anywhere.

The browser sends short WebM / Ogg / MP4 audio pieces to POST /api/dictation/transcribe. The system
`ffmpeg` decodes them in memory (never to disk) and faster-whisper turns them into text on the CPU.

Importing this module has no side effects: no thread, no environment change, no heavy import. A
`DictationService` is created and started only from the server's startup entry point. The package
is optional; without it the rest of the app works and the status says why dictation is off.
The running server never downloads anything: the model is fetched once, after consent, by
scripts/install_dictation.py.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading

import dictation_models

PROMPT = ("Federal Acquisition Regulation, FAR, Corporations Act 2001, "
          "Consolidated Appropriations Act 2021, section 292A, NAICS")
PROMPT_TERMS = [t.strip() for t in PROMPT.split(",")]
FILLERS = {"thank you", "thanks for watching", "you", "bye", "okay"}

DEMUXERS = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4"}
SAMPLE_RATE = 16000
MAX_SECONDS = 200
MIN_SAMPLES = 1600           # under 0.1 s
FFMPEG_TIMEOUT = 30
BUSY_WAIT = 20               # seconds a second request waits for the model
NO_SPEECH_PROB = 0.6
AVG_LOGPROB = -1.0

R_NOT_DOWNLOADED = "model not downloaded; run scripts/install_dictation.py"
R_NO_PACKAGE = "install the dictation extra (requirements-dictation.txt)"
R_NO_FFMPEG = "ffmpeg not installed"
R_UNKNOWN_MODEL = "unknown model name"
R_LOAD_FAILED = "speech model failed to load"
R_OFF = "turned off (LOCALMEMO_DICTATION=off)"


class DictationError(Exception):
    """An error the HTTP layer reports with this status and this fixed message."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _normalise(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split())


_NORM_TERMS = [_normalise(t) for t in PROMPT_TERMS]
_NORM_PROMPT = _normalise(PROMPT)


def _only_prompt_terms(norm: str) -> int:
    """How many distinct prompt terms `norm` is made of, with no other words; 0 if anything else."""
    words = norm.split()
    best = 0

    def walk(i: int, used: frozenset) -> None:
        nonlocal best
        if i == len(words):
            best = max(best, len(used))
            return
        for term in _NORM_TERMS:
            tw = term.split()
            if words[i:i + len(tw)] == tw:
                walk(i + len(tw), used | {term})

    walk(0, frozenset())
    return best


def clean_text(text: str) -> str:
    """Drop what Whisper makes up for near-silence: the prompt echoed back, or a stock filler phrase.

    One prompt term on its own ("section 292A") is kept: a user may dictate exactly that."""
    text = text.strip()
    norm = _normalise(text)
    if not norm:
        return ""
    if norm == _NORM_PROMPT or norm in FILLERS or _only_prompt_terms(norm) >= 2:
        return ""
    return text


def _real_loader(repo_id: str):
    from faster_whisper import WhisperModel
    return WhisperModel(repo_id, device="cpu", compute_type="int8", cpu_threads=4,
                        local_files_only=True)


class DictationService:
    def __init__(self, environ=None, which=shutil.which):
        self._environ = os.environ if environ is None else environ
        self._which = which
        self._lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._model = None
        self._np = None
        self._ffmpeg: str | None = None
        self.state = "unavailable"
        self.reason = "not started"
        self.model_name = dictation_models.DEFAULT
        self.thread: threading.Thread | None = None

    # ------------------------------------------------------------ status
    def status(self) -> dict:
        with self._state_lock:
            return {"state": self.state, "model": self.model_name, "reason": self.reason}

    def _set(self, state: str, reason: str = "") -> None:
        with self._state_lock:
            self.state, self.reason = state, reason

    # ------------------------------------------------------------ start
    def start(self, loader=None, np_module=None) -> None:
        """Run the start-up checks in order. The first that fails sets the state.

        `loader(repo_id)` and `np_module` are for tests; the real ones are imported here, in the
        server process only."""
        env = self._environ
        if (env.get("LOCALMEMO_DICTATION") or "").strip().lower() == "off":
            return self._set("off", R_OFF)
        resolved = dictation_models.resolve(env.get("LOCALMEMO_STT_MODEL"))
        if resolved is None:
            return self._set("unavailable", R_UNKNOWN_MODEL)
        self.model_name, repo_id = resolved
        self._ffmpeg = self._which("ffmpeg")
        if not self._ffmpeg:
            return self._set("unavailable", R_NO_FFMPEG)
        if loader is None:
            # Offline by default: the server never downloads. Set before huggingface_hub is imported.
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
            try:
                import faster_whisper  # noqa: F401
                import numpy
            except Exception:  # noqa: BLE001 - any import problem means "not installed"
                return self._set("unavailable", R_NO_PACKAGE)
            np_module, loader = numpy, _real_loader
        elif np_module is None:
            try:
                import numpy as np_module
            except Exception:  # noqa: BLE001
                return self._set("unavailable", R_NO_PACKAGE)
        self._np = np_module
        self._set("loading", "")
        self.thread = threading.Thread(target=self._load, args=(loader, repo_id),
                                       name="dictation-load", daemon=True)
        self.thread.start()

    def _load(self, loader, repo_id: str) -> None:
        try:
            self._model = loader(repo_id)
        except Exception as e:  # noqa: BLE001 - only a fixed reason is shown, never the message
            missing = "LocalEntryNotFound" in type(e).__name__ or "not found" in str(e).lower()
            return self._set("unavailable", R_NOT_DOWNLOADED if missing else R_LOAD_FAILED)
        self._set("ready", "")

    # ------------------------------------------------------------ transcribe
    def decode(self, body: bytes, content_type: str):
        """Audio bytes to float32 samples at 16 kHz, in memory only."""
        demuxer = DEMUXERS.get(content_type)
        if demuxer is None or not self._ffmpeg:
            raise DictationError(415, "unsupported audio type")
        argv = [self._ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
                "-protocol_whitelist", "pipe", "-f", demuxer, "-i", "pipe:0",
                "-t", "200.5", "-vn", "-sn", "-dn", "-ac", "1", "-ar", str(SAMPLE_RATE),
                "-f", "f32le", "pipe:1"]
        try:
            proc = subprocess.run(argv, input=body, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, timeout=FFMPEG_TIMEOUT)
        except (subprocess.TimeoutExpired, OSError):
            raise DictationError(400, "audio could not be read") from None
        if proc.returncode != 0 or len(proc.stdout) % 4 != 0:
            raise DictationError(400, "audio could not be read")
        audio = self._np.frombuffer(proc.stdout, self._np.float32)
        if len(audio) > MAX_SECONDS * SAMPLE_RATE:
            raise DictationError(413, "recording too long")
        return audio

    def transcribe(self, body: bytes, content_type: str) -> str:
        if self.state != "ready":
            raise DictationError(503, self.reason or self.state)
        audio = self.decode(body, content_type)
        if len(audio) < MIN_SAMPLES:
            return ""
        if not self._lock.acquire(timeout=BUSY_WAIT):
            raise DictationError(503, "busy")
        try:
            segments, _info = self._model.transcribe(
                audio, language="en", initial_prompt=PROMPT, beam_size=5, vad_filter=True,
                condition_on_previous_text=False)
            kept = []
            for seg in segments:
                if (getattr(seg, "no_speech_prob", 0.0) > NO_SPEECH_PROB
                        and getattr(seg, "avg_logprob", 0.0) < AVG_LOGPROB):
                    continue
                kept.append(seg.text.strip())
        finally:
            self._lock.release()
        return clean_text(" ".join(t for t in kept if t))
