# Plan: dictation in LocalMemo

> **Step 0 findings (implementation).** The assumptions held: `server.py` already used `ThreadingHTTPServer` and one POST route; ffmpeg 8.0.1 has the needed demuxers; `small.en` was cached; Node 22 runs the `.ts` tests. One change: `scripts/install_dictation.py` uses faster-whisper's own `download_model` rather than `huggingface_hub.snapshot_download`, because the plain snapshot never counted the cached model as complete. Measured: model load 2.6 s, peak RSS 640 MB.


Status: draft for review, revision 4. Nothing is implemented yet.

## Revision notes

Everything resolved in revision 3 still holds: consent at install time, Step 0, the POST gate, the ffmpeg hardening, the no-disk-write test, the session generation, status polling, loading at start, the hallucination filter, pinning, Alt+M and the ffmpeg fixtures. This revision resolves the objections from the latest review:

| Objection | Where it is resolved |
|---|---|
| Step 0 does not check the server class, the other POST routes, the error helper, or several paths | Step 0, rows 0.2–0.4 and 0.11–0.16. Step 2 switches to `ThreadingHTTPServer` if needed. The gate keeps every existing route. |
| `Content-Length` handling (missing, negative, not a number, chunked) | "HTTP API → Request validation order", with unit tests |
| Install script: `HF_HUB_OFFLINE` read once at import time, `base.en` cannot be installed, invalid model name | "Install-time model download" and "Model allowlist" (a shared stdlib module) |
| No browser unit tests; Chromium scenario 2 is flawed | "Browser → pure core" plus browser unit tests (rationale under "Tests"). Scenario 2 is rewritten with a held transcribe request. |
| Model load and environment changes at import time | `DictationService`, started only from the server's startup entry point |
| A single prompt term is dropped as a hallucination | The prompt-echo filter needs the whole prompt, or at least two distinct terms in a row |
| UI gaps: `off` state, disabled buttons, error recovery, cursor, AudioContext, Alt+M guards | "Browser" section |
| `% 4` check, `-sn -dn`, `language="en"`, open patch too broad, log hygiene, AST scan too narrow | "Audio decoding" and "Tests" |
| Rollout gate; Linux-only pins; `--only-binary` in the README | "Rollout gate" and "Packaging" |

## Goal

A lawyer presses a microphone button in the "Ask a legal question" box, speaks the question, and sees the text appear in that box. They can edit it and then send it as usual.

The speech is turned into text **on this computer**. No audio and no transcript goes anywhere else, because the question may describe a private matter.

## Where this comes from

`~/Documents/erpnext-ai-assistant` already has dictation:

- a browser recorder: `desk_dictation/public/js/recorder.js`
- a speech server: `stt/server.py`, which runs faster-whisper.

Both paths are confirmed in Step 0.16. We reuse their ideas and port a smaller version. We do not import that repo or depend on it.

What we keep:

- **Recording in pieces.** A piece is cut at the first pause after 20 s, or at 120 s regardless. The next piece starts before the previous one stops, so no words are lost at the cut.
- **Pause detection from the microphone level.** The noise floor follows background noise: it drops at once and rises slowly.
- **Automatic stop after 60 s without speech.** A piece that transcribes to no words also counts as silence.
- **Server side:**
  - faster-whisper with `vad_filter=True`, `condition_on_previous_text=False` and `language="en"`
  - one transcription at a time
  - size and length limits
  - a static `initial_prompt`.

What we drop, and why:

- **The IndexedDB audio store.** It protects phones on a bad signal. Here the server is on `127.0.0.1`, and keeping private audio on disk in the browser is a liability. Pieces stay in memory only.
- **Retry backoff, the shelf for unreadable pieces, cross-tab locks and the wake lock.** None of them is needed here.
- **ERPNext task records, providers and cloud options.** There is one provider, and it is local.

## Constraints (from this repo and the owner)

- Audio and transcripts never leave the machine. There is no cloud speech option, not even as a fallback.
- The running server never downloads anything. The only download is the model: it is fetched once at install time, and only after explicit consent.
- `app/server.py` listens on `127.0.0.1` only and rejects foreign Host headers. POSTs also reject foreign `Origin` headers. The new endpoints pass the same checks.
- No `sudo`, no workaround installs, no `--break-system-packages`, and no private venvs. Dependencies go in the project `.venv` through `pip` and a requirements file, as `GEMINI.md` describes. If something needs `sudo`, stop and give the owner the exact command.
- `app/server.py` stays runnable with the standard library alone. Dictation is optional.
- Ollama (Qwen3.5 4B) uses about 6.4 of the 8 GB of GPU memory, so speech runs on the CPU (4 cores).
- Do not edit tracked Ladderly files. Do not commit or push; the owner asks for that. The branch is `harness-test1`.
- Never print or log audio, transcripts or the `.env` key. Logs record sizes and timings only.
- The question box stays a plain `<textarea>`. Dictated text is editable and is never sent automatically.

## Step 0: check the plan's assumptions (before any code)

Every check is read-only. Results go into a "Step 0 findings" note at the top of this plan. If an assumption is wrong, the affected step is adjusted before work starts.

| # | Assumption | How it is checked | If it is wrong |
|---|---|---|---|
| 0.1 | The composer in `AskChatView.tsx` is a `<form>` around a `<textarea>` with a Ctrl/Cmd+Enter send handler | Find the file (`rg -l AskChatView app/web/src`) and read it. Note the send function, the matter-switch/navigation path and the path of the textarea's ref. | Adapt the insertion point. The design stays the same. |
| 0.2 | `app/server.py` uses `ThreadingHTTPServer` | Read the `serve`/`main` entry point and the server class | Step 2 switches to `http.server.ThreadingHTTPServer` with `daemon_threads = True`. First, review `/api/ask` and any module-level state for thread safety. If any of it is unsafe, add a `threading.Lock` around it, so `/api/ask` keeps its current one-at-a-time behaviour. Note the decision in the findings. |
| 0.3 | `Handler._host_ok` exists, and `do_POST` checks Host and then Origin | Read `do_GET`, `do_POST`, `_host_ok` and the Origin check. Record the exact allowed origins. | Build the gate in Step 2 |
| 0.4 | We know every existing POST route and the JSON error helper | List every path that `do_POST` matches, for example `/api/ask` and any matter or settings routes. Record the error helper's name and response shape, and the startup entry point (`main()` or `if __name__ == "__main__"`). | The refactor keeps every listed route and the existing error shape. New endpoints use the same helper. |
| 0.5 | `app/web/src/hooks/` and `app/web/src/lib/` exist | `ls` | Create them, or follow the convention the project already uses |
| 0.6 | Python tests use `unittest`, and pytest is absent | `.venv/bin/python -m unittest discover tests` passes; `import pytest` fails | New tests are `unittest` only. pytest is not added. |
| 0.7 | `ffmpeg` is installed with the `matroska,webm`, `mov,mp4,...` and `ogg` demuxers | `command -v ffmpeg`, `ffmpeg -version`, `ffmpeg -demuxers` | The owner runs `sudo apt install ffmpeg`. Dictation stays `unavailable` until then. |
| 0.8 | `small.en` is cached as `models--Systran--faster-whisper-small.en` | `ls` and `du -sh` in the Hugging Face cache, which gives the real size for the prompt. Also check whether `base.en` is cached. | The consent flow fetches the model (Step 3) |
| 0.9 | Headless Chromium is available | `command -v chromium chromium-browser google-chrome`; `pnpm -C app/web ls playwright @playwright/test`; `ls ~/.cache/ms-playwright` | Ask the owner to choose: (a) `@playwright/test` as a devDependency plus `pnpm exec playwright install chromium`, or (b) a distro Chromium, which the owner installs with `sudo`. Steps 1–5 go ahead and Step 6 waits. |
| 0.10 | Speech samples exist | There is no "Teddy voice". Check `command -v piper espeak-ng`. | By default, the owner records five WAVs (16 kHz mono), each one an `eval/` question. They go in `tests/fixtures/dictation/` and stay untracked. Local TTS is used only if it already exists, and the report says it was used. |
| 0.11 | `docs/ui-brief.md` lists composer controls | Read it | Leave it unchanged and say so in Step 7 |
| 0.12 | `.venv` runs Python 3.14.4, and pip can reach PyPI | `.venv/bin/python -V`; `.venv/bin/pip --version` | Report to the owner. Do not change the interpreter. |
| 0.13 | `SettingsView.tsx` exists, and the place for a read-only row is clear | `rg -l SettingsView app/web/src`; read the file | Put the row in whatever view shows app settings and status. Note the path. |
| 0.14 | `app/web/package.json` has `typecheck` and `build` scripts; the server serves `app/web/dist/`; the Vite dev proxy forwards `/api` | Read `package.json`, `vite.config.*` and the static-file branch in `server.py` | Use the scripts that exist. If the dev proxy does not forward `/api/dictation/*`, extend it in the same way as `/api/ask`. |
| 0.15 | A JS unit test runner is available | Check `package.json` for `vitest`/`jest`. Run `node --version`: Node ≥ 22.18 runs `.ts` with `node --test` and no flags. | If neither is available, stop and ask the owner: add `vitest` as a devDependency (`pnpm -C app/web add -D vitest`), or skip the browser unit tests. |
| 0.16 | `app/README.md`, `eval/`, `recorder.js` and `stt/server.py` exist | `ls` each | Adapt the doc target and sample source. If the ERPNext files are missing, port from the behaviour described in this plan. |

## Design

### Model allowlist (`app/dictation_models.py`, new, standard library only)

```python
MODELS = {"small.en": "Systran/faster-whisper-small.en",
          "base.en":  "Systran/faster-whisper-base.en"}
DEFAULT = "small.en"
def resolve(name: str | None) -> tuple[str, str] | None  # None for an unknown name
```

Both `app/dictation.py` and `scripts/install_dictation.py` use it. A request can never choose a model or a path.

### Speech engine (`app/dictation.py`, new)

**`DictationService`.** All state lives in one service object. Importing the module has no side effects: it starts no thread, changes no environment variable and imports nothing heavy. The service is created and started only from the startup entry point in `server.py` (found in Step 0.4). Tests create their own instances with a fake transcriber.

`start()` runs these checks in order, and the first one that fails sets the state:

1. `LOCALMEMO_DICTATION=off` gives state `off`.
2. `dictation_models.resolve(LOCALMEMO_STT_MODEL or DEFAULT)` returns `None` gives `unavailable`, reason "unknown model name".
3. `shutil.which("ffmpeg")` is `None` gives `unavailable`, reason "ffmpeg not installed".
4. Set `HF_HUB_OFFLINE=1` and `HF_HUB_DISABLE_TELEMETRY=1`, then import `faster_whisper` and `numpy` inside a `try`. A failure gives `unavailable`, reason "install the dictation extra". This happens only in the server process.
5. Set the state to `loading`, then start a daemon thread that calls `WhisperModel(repo_id, device="cpu", compute_type="int8", cpu_threads=4, local_files_only=True)`. If the model is not cached, the state becomes `unavailable` with the reason "model not downloaded; run scripts/install_dictation.py". If it loads, the state becomes `ready`.

The model loads in the background at server start and never on first use. Expected RAM is about 1 GB; Step 3 measures it and the README states the measured figure. `server.py` imports `dictation.py` inside a `try`, so a broken import never stops the server.

**Audio decoding** uses the system `ffmpeg`. PyAV is installed as a dependency of faster-whisper but is never used to decode.

```
ffmpeg -nostdin -hide_banner -loglevel error -protocol_whitelist pipe
       -f <demuxer from Content-Type> -i pipe:0
       -t 200.5 -vn -sn -dn -ac 1 -ar 16000 -f f32le pipe:1
```

- It runs as `subprocess.run(argv, input=body, stdout=PIPE, stderr=DEVNULL, timeout=30)`.
- Forcing the demuxer and setting `-protocol_whitelist pipe` stop the HLS, concat and similar demuxers from opening files or URLs named inside the input.
- A non-zero exit, a timeout, or `len(stdout) % 4 != 0` gives 400 "audio could not be read". stderr is never echoed.
- `np.frombuffer(stdout, np.float32)` turns the output into samples. More than 200 × 16000 samples gives 413. `-t 200.5` caps the output at about 12.8 MB.
- Under 0.1 s of audio returns `""` without calling the model.

**Concurrency.** One lock covers transcription. A second request waits up to 20 s, then gets 503 "busy". This works only because the server is threaded (Step 0.2).

**Vocabulary hint.** The `initial_prompt` is static text, never built from the matter: "Federal Acquisition Regulation, FAR, Corporations Act 2001, Consolidated Appropriations Act 2021, section 292A, NAICS". The prompt terms are the comma-separated items.

**Filtering hallucinations.**

- Drop a segment when both `no_speech_prob > 0.6` and `avg_logprob < -1.0`.
- Normalise the joined text: lower case, punctuation removed, spaces collapsed. Replace it with `""` only when it is one of these:
  - the whole normalised prompt
  - two or more *distinct* prompt terms in a row, with no other words
  - exactly one phrase from a fixed filler list ("thank you", "thanks for watching", "you", "bye", "okay").
- One prompt term on its own, such as "section 292A", is kept, because a user may dictate exactly that.
- `""` counts as silence for the 60 s automatic stop.

### Install-time model download (owner's decision)

The owner decided: the model is downloaded once at install time, behind an explicit consent prompt. Nothing is downloaded silently, no user data is sent, and the running server never downloads.

**Entry point.** `scripts/install_dictation.py [--model small.en|base.en]`. The default is `LOCALMEMO_STT_MODEL`, or `small.en` if that is unset. The documented install, identical for the packaged install and the MacBook demo, is:

```
.venv/bin/pip install --only-binary=:all: -r requirements-dictation.txt
.venv/bin/python scripts/install_dictation.py
```

**Environment.** The script sets only `HF_HUB_DISABLE_TELEMETRY=1`, before it imports `huggingface_hub`. It never sets `HF_HUB_OFFLINE`, because `huggingface_hub` reads that once at import time, and setting it would block the download after consent. Offline behaviour before consent comes from `local_files_only=True` alone.

**Behaviour.**

1. An unknown `--model` prints the allowed names and exits with code 2. If `huggingface_hub` or `faster_whisper` cannot be imported, the script prints "install requirements-dictation.txt first" and exits with code 1. Nothing is downloaded in either case.
2. **Cache check (no network):** `snapshot_download(repo_id, local_files_only=True)`.
   - If it succeeds, load `WhisperModel(path, local_files_only=True)`, print "already downloaded" and exit 0. There is no prompt.
   - `LocalEntryNotFoundError` means the model is not cached; go on to step 3.
3. **Prompt.** The path shown is `huggingface_hub.constants.HF_HUB_CACHE`, which respects `HF_HOME` and `HF_HUB_CACHE`. The size is the figure measured in Step 0.8, held in a per-model table in the script.
   ```
   Dictation needs a speech model downloaded once from Hugging Face:
     Systran/faster-whisper-small.en  (about 480 MB)
     saved to: <HF_HUB_CACHE>
   This downloads a public file. No audio, text or other user data is sent.
   After this, dictation works fully offline.
   Download now? Type "yes" to continue:
   ```
4. **Consent.** Only `yes` counts: trimmed, any case. Then run `snapshot_download(repo_id, local_files_only=False)` and check the result again with `local_files_only=True` and a model load. Any other answer, EOF or Ctrl+C prints "Skipped. Dictation will show 'model not downloaded'." and exits 0.
5. **No terminal.** If stdin is not a TTY, there is no prompt and no download, unless `LOCALMEMO_STT_ALLOW_DOWNLOAD` is exactly `"1"`. That value is the non-interactive "yes", for installers that show their own consent screen first. The server ignores this variable.

**If the user declines:** the app runs normally, and the button and Settings show "unavailable: model not downloaded". Running the script again offers the download again.

### HTTP API (`app/server.py`)

**Threading.** The server is a `ThreadingHTTPServer`, kept as is or switched in Step 2 according to Step 0.2. This lets status polling and the 503 "busy" reply work while a transcription runs.

**One gate for all POSTs:**

1. Host check (`_host_ok`)
2. Origin check (the existing rule)
3. Dispatch through a table of every route recorded in Step 0.4, plus `/api/dictation/transcribe`. Anything else gets 404.

All errors use the existing JSON error helper. `GET /api/dictation/status` uses the same Host check as the other GETs.

**`GET /api/dictation/status`** returns `{state: "ready"|"loading"|"unavailable"|"off", model, reason}`. `reason` is a fixed string, never an exception message.

**Request validation order for `POST /api/dictation/transcribe`.** Every check runs before the body is read:

1. The gate (403).
2. The service state is not `ready`: 503 with `state` and `reason`.
3. `Content-Type`: take the part before `;`, strip it and lower-case it. It must be one of `audio/webm`, `audio/ogg` or `audio/mp4`, otherwise 415. The value selects the demuxer.
4. Any `Transfer-Encoding` header (including `chunked`): 411.
5. `Content-Length` missing: 411. Not made of decimal digits only (so negatives, signs and spaces are rejected) or too long to parse: 400. Over `15 * 1024 * 1024`: 413. `0`: `{"text": ""}`.
6. Read exactly `n` bytes with `rfile.read(n)`. A short read gives 400.

When the server rejects a request before reading its body, it sets `self.close_connection = True`, so unread bytes cannot corrupt a kept-alive connection. The body exists only in memory and reaches `ffmpeg` through stdin.

**Responses.**

- Success: `{"text": "..."}`
- 400: unreadable audio or a bad length
- 403: foreign Host or Origin
- 411: no length given
- 413: too large or too long
- 415: wrong type
- 503: loading, unavailable, off or busy

All responses carry `Cache-Control: no-store`.

### Browser (`app/web/src`)

**`lib/dictationCore.ts` (new, pure).** No DOM and no imports, so it runs under `node --test` or vitest.

- `insertDictated(value, selStart, selEnd, text) → {value, caret}` inserts at the selection.
  - It adds one space before the text if the character before it is not whitespace and the position is not 0.
  - It adds one space after the text if the character after it is not whitespace and the text does not end the box.
  - It never doubles spaces. It returns the new caret, which is the end of the inserted text.
- `createSegmenter(opts)` is the pause, cut and silence state machine. Each `tick(level, nowMs)` returns `"none" | "cut" | "autostop"`. The rules:
  - the noise floor drops at once and rises slowly
  - cut at the first pause after 20 s, or at 120 s regardless
  - `markEmptyPiece()` counts a piece that transcribed to no words as silence
  - automatic stop after 60 s without speech
  - `silenceSeconds` is exposed for the countdown.
- `createPieceQueue()` holds the ordered pieces and tags each one with a generation. `accept(gen)` is false for an old generation.

**`lib/dictation.ts` (new).** The browser shell around the pure core: `createDictation({onText, onState, onError})` with `start()` and `stop({discard})`.

- State is `idle | starting | recording | transcribing`, plus `seconds` and `silenceSeconds`. It uses `getUserMedia`, `MediaRecorder`, an `AudioContext` and an `AnalyserNode`.
- Each `start()` starts a new generation and creates a new `AbortController`. Every fetch carries that controller's signal. `onText` fires once per piece, in order, and only while the piece's generation is current.
- `stop({discard: false})`, used by the button and the automatic stop, records the final piece and still transcribes the queued pieces.
- `stop({discard: true})`, used by Send, navigation, matter switches and unmount, does all of the following:
  - aborts the in-flight fetch
  - clears the queue
  - stops the tracks
  - closes the `AudioContext`
  - bumps the generation.
- Every route to `idle` closes the `AudioContext` and stops the tracks.
- **Transcription error.** A non-2xx response or a network error other than an abort calls `onError` with a short fixed message ("Couldn't transcribe that part; please try again"). The rest of the session is then dropped (equivalent to `stop({discard: true})`) and the state returns to `idle`. Text already in the box is kept, and nothing is retried. A 503 "busy" shows "Dictation is busy; try again in a moment".

**`hooks/useDictationStatus.ts` (new).** One shared status source, a small module-level store with subscribers.

- It fetches `/api/dictation/status` once, on the first subscribe.
- While the state is `loading`, it fetches again every 2 s, and stops at `ready`, `unavailable` or `off`. The timer stops when nothing is subscribed.
- `refresh()` lets a click fetch the status again at once.
- Both `AskChatView` and `SettingsView` subscribe, so Settings also moves on from `loading`.

**`hooks/useDictation.ts` (new).** Ties `createDictation` to the textarea.

- It tracks the saved selection on `select`, `keyup`, `click` and `blur`.
- When text arrives, it uses `insertDictated` at the saved selection, or at the end if the box has not been focused since dictation started. It moves the saved selection to the returned caret, so the next piece follows the previous one.
- If the user edits or moves the caret between pieces, the next piece goes where the user left the caret.
- It calls `stop({discard: true})` on unmount and on a matter switch.

**`AskChatView.tsx`.** A mic button next to Send. It uses `aria-disabled` rather than `disabled`, so it stays focusable, its tooltip still shows, and a click can still refresh the status.

| State | Look | Click |
|---|---|---|
| ready / idle | microphone icon, "Dictate (Alt+M)" | `start()` |
| recording | stop-square, red pulse, elapsed time; once silence reaches 30 s, a countdown to the automatic stop | `stop({discard:false})` |
| transcribing | spinner | ignored |
| loading | dimmed, "Speech model is loading…" | `refresh()`; starts if the state is now `ready` |
| unavailable | dimmed, tooltip with the reason | `refresh()`, then the reason appears in the one-line message |
| off | button not shown | — |

Other behaviour:

- **Microphone problems.** A refused or missing microphone, and any transcription error, show one line under the box (`role="status"`). The line clears on the next start.
- **Send and navigation.** Both call `stop({discard: true})` first, then go ahead as usual. Ctrl/Cmd+Enter still sends.
- **Alt+M** (Option+M on a Mac).
  - It works only while the textarea has focus.
  - The handler requires `event.code === "KeyM" && event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.repeat`, then calls `preventDefault()` and toggles dictation.
  - Ctrl+Shift+M is not used, because Firefox and Chrome already use it.
- **Accessibility.** `aria-label`, `aria-pressed`, and an `aria-live="polite"` region for state changes.

**`SettingsView.tsx`.** A read-only "Dictation" row from `useDictationStatus`: ready, loading, unavailable (with the reason) or "Turned off (LOCALMEMO_DICTATION=off)", plus the model name and "Speech is transcribed on this computer. Audio is not saved."

**Build.** `pnpm build` (the existing `tsc --noEmit && vite build`) regenerates `app/web/dist/`.

### Packaging and docs

**`requirements-dictation.txt` (new).** It starts as `faster-whisper==1.2.1`, `numpy` and `huggingface_hub`, which are listed because they are imported directly. After Step 3:

- Every package the install added (from the before/after `pip freeze` diff) gets an exact `==` pin. That includes `ctranslate2`, `onnxruntime`, `av`, `tokenizers`, `huggingface_hub`, `numpy` and their dependencies.
- The diff is reviewed for platform-specific packages. Anything only needed on Linux, such as an `nvidia-*` or `triton` wheel, gets a `; sys_platform == "linux"` marker. A version without a macOS arm64 wheel for cp314 is recorded in the findings and reported, not silently kept. The check uses `pip download --only-binary=:all: --platform macosx_14_0_arm64 --python-version 3.14 --no-deps -d <tmp> <pkg>==<ver>` for each pin, into a temporary directory that is deleted afterwards.
- `requirements.txt` is unchanged.

**`app/README.md`, "Dictation" section.**

- the two install commands, word for word as above, including `--only-binary=:all:`
- the consent prompt
- `--model base.en`
- `LOCALMEMO_STT_ALLOW_DOWNLOAD=1` as the non-interactive "yes" for installers
- `LOCALMEMO_STT_MODEL` and its allowed values
- `LOCALMEMO_DICTATION=off` as the kill switch
- `ffmpeg` as a system requirement (`apt install ffmpeg` / `brew install ffmpeg`)
- the measured RAM and speed
- the privacy statement
- the note on desktop-shell microphone permission (out of scope here).

**`docs/ui-brief.md`.** One line for the mic button and Alt+M, if Step 0.11 allows it.

## Steps

0. Check every row of the Step 0 table and record the findings.
1. Add `app/dictation_models.py` and `app/dictation.py` (the `DictationService`), with their unit tests.
2. In `server.py`:
   - Switch to `ThreadingHTTPServer` if Step 0.2 requires it.
   - Refactor `do_POST` into gate-then-dispatch, keeping every recorded route.
   - Add the two endpoints and the validation order.
   - Start `DictationService` from the startup entry point only.

   Test with `unittest` and `http.client` against an in-process server that uses a fake transcriber.
3. Dependencies and model:
   - `.venv/bin/pip install --only-binary=:all: -r requirements-dictation.txt`. If a package has no wheel, stop and report.
   - Pin the packages and review them for macOS.
   - Write `scripts/install_dictation.py` and run it. It should say "already downloaded".
   - Confirm `small.en` loads offline.
   - Measure RAM, load time, and the time for a 20 s piece.
4. Add `lib/dictationCore.ts` with its unit tests, then `lib/dictation.ts`, the two hooks, the button and the Settings row.
5. Run `pnpm typecheck`, `pnpm build` and the browser unit tests.
6. Run the end-to-end check in Chromium (Step 0.9).
7. Update the README and `ui-brief`.
8. Go through the rollout gate below and report to the owner.

## Tests

**Why the tests are split this way.** The logic most likely to be wrong is pure: the segmenter, the queue and generations, and cursor insertion. It is unit-tested without a browser, so it is covered even if Chromium is not available. Only what needs real browser APIs is tested end to end: `MediaRecorder`, the fake microphone, fetch aborts and the wiring to the textarea. The server is tested with the real `ffmpeg` and a fake model. The real model is exercised only in the Step 3 measurement and the accuracy check.

Python tests use `unittest` (`.venv/bin/python -m unittest discover tests`). Every test that touches `HF_HUB_*` or `LOCALMEMO_*` saves `os.environ` in `setUp` and restores it in `tearDown`. No test calls `DictationService.start()` with the real loader.

**`tests/test_dictation.py`.**

- **Service.**
  - Status in each state: ready, loading, `unavailable` (import, model not downloaded, unknown model name, `ffmpeg` missing), off.
  - Importing `app.dictation` starts no thread and leaves `os.environ` unchanged.
  - When `ffmpeg` is missing or the state is off, the loader thread never starts.
  - `WhisperModel` is constructed with `local_files_only=True`.
  - The transcribe call passes `language="en"`.
- **Hallucinations** (with a fake model):
  - the whole prompt gives `""`
  - "far section 292a" (two distinct terms) gives `""`
  - "section 292A" on its own is kept
  - "Thank you." gives `""`
  - a segment with `no_speech_prob=0.9, avg_logprob=-1.5` is dropped
  - a sentence with a filler word inside it is kept.
- **Decoding with the real `ffmpeg`.** Fixtures are made in memory with `-f lavfi -i sine=d=1` and `sine=d=201`, encoded to WebM/Opus and to fragmented MP4.
  - The 1 s clips decode.
  - The 201 s clip gives 413.
  - Garbage bytes give 400, with no stderr text in the body.
  - A patched `subprocess.run` that returns 7 bytes gives 400 (the `% 4` check).
  - A patched timeout gives 400.
  - All of these are skipped with a clear message if `ffmpeg` is missing.
- **The `ffmpeg` argument list** contains `-nostdin`, `-protocol_whitelist pipe`, a forced `-f`, `-t 200.5`, `-vn -sn -dn`, and only `pipe:0` and `pipe:1`. `stderr=DEVNULL` and `timeout=30`.
- **Request validation:**
  - Content-Length missing: 411
  - `Transfer-Encoding: chunked`: 411
  - `-1`: 400
  - `abc`: 400
  - over 15 MiB: 413, and the body is never read (`rfile.read` is not called)
  - `0`: `{"text": ""}`
  - a body shorter than the declared length: 400
  - `text/plain`: 415
  - `Audio/WebM; codecs=opus`: accepted
  - state `loading`: 503, before the body is read.
- **Gate.**
  - A foreign Host gives 403. A foreign Origin on the transcribe endpoint gives 403.
  - Every POST route recorded in Step 0.4 still answers as before.
  - The existing `/api/ask` gate test passes.
  - An unknown POST path with a valid Host and Origin gives 404.
- **Concurrency.**
  - With a blocking fake model, the model never runs twice at once. The second request gets 503 after a wait patched to 0.5 s.
  - `GET /api/dictation/status` answers while a transcription is blocked, which proves the server is threaded.
- **No disk writes during a request.**
  - `tempfile.mkstemp`, `NamedTemporaryFile`, `TemporaryFile` and `mkdtemp` raise if called.
  - `builtins.open` and `os.open` are wrapped to raise only for write, create or append modes and flags (`w`, `a`, `x`, `+`, `O_WRONLY`, `O_RDWR`, `O_CREAT`, `O_APPEND`), except for `os.devnull`. Read-only opens pass through.
  - The `runs/` listing is the same before and after.
- **Log hygiene.** A fake model returns the sentinel `SENTINEL-7f3a-transcript`, and the request body contains the bytes `SENTINEL-AUDIO`. Root logging is captured with `assertLogs`/a handler at DEBUG, along with `sys.stdout` and `sys.stderr`. Neither sentinel appears in the captured output, and the request still succeeds.

**`tests/test_install_dictation.py`.** `snapshot_download` and `WhisperModel` are patched in every case.

- Cache check: the first call always has `local_files_only=True`. When it raises `LocalEntryNotFoundError` and the user declines, no call with `local_files_only=False` is made.
- Answering "no", an empty answer, or EOF: no download, exit 0, "Skipped".
- Not a TTY, variable unset: no prompt, no download.
- Not a TTY with `LOCALMEMO_STT_ALLOW_DOWNLOAD=true`: no download, because only `"1"` counts.
- "yes": one download call with `local_files_only=False` and the right `repo_id`, then a check with `local_files_only=True`.
- `LOCALMEMO_STT_ALLOW_DOWNLOAD=1` and not a TTY: download, with no prompt.
- `--model base.en` uses `Systran/faster-whisper-base.en`. `--model large` exits 2 with no call.
- Already cached: no prompt, no download.
- The prompt contains the repo, the size, `HF_HUB_CACHE` and "No audio, text or other user data is sent".
- The script never sets `HF_HUB_OFFLINE`.
- An AST scan of `app/dictation.py`, `app/dictation_models.py` and `app/server.py` finds none of `snapshot_download`, `hf_hub_download`, `download_model` or `LOCALMEMO_STT_ALLOW_DOWNLOAD`, as names, attributes or strings.

**Browser unit tests** (`app/web/src/lib/dictationCore.test.ts`, run with `node --test` or vitest, per Step 0.15):

- `insertDictated`:
  - into an empty box
  - at the end
  - in the middle, with a space on each side
  - after an existing trailing space (no double space)
  - a selection is replaced
  - two pieces in a row land in order through the returned caret.
- Segmenter, driven by synthetic levels and timestamps:
  - no cut before 20 s
  - a cut at the first pause after 20 s
  - a forced cut at 120 s
  - an automatic stop after 60 s of low level
  - `markEmptyPiece` counts towards the automatic stop
  - the noise floor drops at once and rises slowly
  - `silenceSeconds` reaches 30 for the countdown.
- Queue: results are delivered in order even when they complete out of order, and results from an old generation are rejected after a bump.

**Chromium end-to-end** (Step 6). The fake microphone plays an owner WAV.

1. Dictating gives text in the box. 5 s later, no `/api/ask` request has been made.
2. **Send during a transcription.**
   1. `page.route("**/api/dictation/transcribe")` holds the request without answering.
   2. Type "draft", start dictation, wait 3 s, then click the mic to stop. The final piece is uploaded.
   3. Wait until the held request is seen, then press Send.
   4. Release the route with `{"text":"STALE"}`.
   5. Check: the request failed with an abort (`requestfailed`), "STALE" never appears in the box within 10 s, and the sent question is "draft".
3. **Send while recording, before any cut.** No transcribe request is made afterwards, and the box stays empty for 10 s.
4. A held request answered with 500 shows the one-line error, keeps the existing text, and returns the button to idle.
5. Alt+M with the textarea focused toggles recording. Alt+Shift+M does nothing.
6. When the status is mocked as `loading` and then `ready`, the button becomes enabled without a reload, and Settings updates too.
7. The request log shows that only `127.0.0.1` was contacted.

Alt+M is also checked once by hand in Firefox.

**Accuracy spot check.** Run the five WAVs from Step 0.10 and report the word error rate against the `eval/` text (labelled as synthesised speech, if TTS was used). This is reported, not used as a gate.

## Rollout gate

Before the owner commits on `harness-test1`, merges, or copies the work to the MacBook demo, all of these must hold:

- Every Python `unittest` passes, the old ones and the new ones.
- `pnpm typecheck`, `pnpm build` and the browser unit tests pass.
- Chromium scenarios 1–7 pass, or Step 6 is explicitly waiting on the owner's Step 0.9 choice, which is stated in the report.
- The Step 3 measurements are recorded in the README.
- The pins pass the macOS wheel check, or each exception is listed.
- `git status` shows no tracked Ladderly files changed and no WAVs or model files staged.

On the MacBook, run the same two install commands and then repeat scenario 1 by hand. `LOCALMEMO_DICTATION=off` is the immediate kill switch at any point: the button disappears and the rest of the app is unaffected.

## Risks and open questions

1. **CPU speed.** Not yet measured on the demo machine or the MacBook Air; Step 3 measures it. If transcription is slower than real time, the text lags and the spinner shows it. `base.en` is the fallback: `install_dictation.py --model base.en` with `LOCALMEMO_STT_MODEL=base.en`.
2. **Accents and legal terms.** `small.en` is weaker than `large-v3` on rare words. The prompt helps a little.
3. **Browser support.** Chrome, Edge and Firefox record WebM/Opus. Safari records fragmented MP4, which is covered by a fixture. Non-fragmented MP4 gives 400, and no target browser produces it.
4. **Python 3.14 wheels.** If a wheel is missing on Linux or macOS, dictation stays `unavailable` there and the owner decides what to do.
5. **Memory on the Mac.** The 9B model plus Whisper together has not been tested. Step 3 gives Whisper's share.
6. **Threading change.** If Step 0.2 finds a single-threaded server, switching to `ThreadingHTTPServer` changes how `/api/ask` runs. The review and lock in Step 0.2, plus the existing tests, cover this.
7. **End-to-end tool.** Step 6 may wait on the owner's choice. The browser unit tests still cover the core logic.

## Out of scope

- Voice commands
- Text to speech
- Dictating into other input boxes
- Speaker identification
- Saving audio
- Languages other than English
- Cloud speech services
- Microphone permission for a desktop shell (Tauri/Electron)
