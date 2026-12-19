# Plan: easier onboarding for a fresh clone

## Context

LocalMemo is public (`BrasidasVI/localmemo`). On a fresh clone, demo mode works with nothing installed, but the jump from demo to live research has five manual hurdles. The README only partly documents them:

1. `documents/` is git-ignored (`.gitignore:5`). Live research reads `documents/.extracted/<doc_id>.txt` (`harness/run_local.py:788`, `harness/run_branches.py:155`), and no committed script recreates those files. A cloner cannot ask a live question even with Ollama and a key.
2. The cloner has to work out which local model to pull. 4B is tested on an 8 GB RTX 3070 and 9B on a 16 GB M5 MacBook Air. The UI default is hard-coded to `qwen3.5:4b` (`app/web/src/lib/settings.ts:14`, `app/server.py:708`).
3. Ollama and the model must be installed by hand.
4. The Savant key works only if the cloner knows to run `set -a && . ./.env && set +a` before starting the server.
5. Dictation (an optional user feature that turns speech into a question) needs the system `ffmpeg` command (`app/dictation.py:135,173`), which means a separate OS-level install.

The goal is a README that leads with the demo video and story, plus an install path of: **install Ollama, clone, run one script, open the app**. Anything still missing can be fixed from inside the app.

## Decisions (final, owner)

1. The Qwen models and Ollama are **not** put in the repo (multi-GB, per-OS native programs). Ollama remains the one prerequisite the user installs, from its official installer.
2. The Claude CLI is removed from the README's install steps. Claude readers still work when `claude` is present (`app/server.py:426` already detects it); they are simply not documented as part of setup.
3. ffmpeg is not shipped. Dictation stops needing it (step 2).
4. The extracted public-law text is committed (public domain / CC BY 4.0, already credited in `THIRD_PARTY_NOTICES.md`).
5. Python version: the owner suggested pinning 3.14 unless there is a better option. Drafter's proposal (open to review): the minimum is the **oldest version on which the full test suite passes**. Check 3.12, 3.13 and 3.14 using the official `python:<v>-slim` Docker images (no host interpreter installs). Document "tested on 3.14". If only 3.14 passes, the minimum is 3.14.
6. The README shows the demo video near the top. The final video is not rendered yet, so this work adds a clearly marked placeholder. The owner uploads the video later.
7. Work happens on local branch `claude/onboarding-setup`. Local commits are fine. Nothing is pushed or merged without the owner's say-so.

## Constraints

- `app/server.py` stays stdlib-only and bound to 127.0.0.1. New POST routes get the same Host/Origin protections as existing POST routes.
- The server never downloads anything without an explicit user action. A model pull is a user-pressed button with the size shown, matching the consent pattern of `scripts/install_dictation.py`.
- The Savant key is never shown, logged or sent to the browser. Only a boolean `savant: true/false` is exposed (as today in `environment()`).
- The setup script uses only the standard library, so it runs before the venv exists.
- Nothing here asks for `sudo` or installs system packages. Where something is missing, the script prints the official install link or command and stops.
- Existing `tests/test_public_docs.py` checks (metric tags, link resolution, secret hygiene) keep passing. README metric numbers stay inside their `<!-- metric:... -->` tags.
- `app/web/dist/` is rebuilt with the project's build script and committed if the frontend changes.

## Step 0: checks before coding

| Check | Why |
|---|---|
| Confirm the committed indexes/maps (`maps/*.index*.json`) were built from the current `documents/.extracted/*.txt` (line counts / any recorded hash) | Committed text must match the offsets the indexes point at |
| Run `tests/test_public_docs.py::test_repo_wide_secret_and_path_hygiene` with the 21 MB of text staged | It scans the repo; make sure legal text does not trip secret patterns or slow it badly |
| Run the suite on python:3.12-slim, 3.13-slim and 3.14-slim (Docker, repo mounted read-only, `pip install -r requirements.txt`) | Decides the Python minimum (decision 5) |
| Confirm PyAV 19.1.0 (already pinned in `requirements-dictation.txt`) decodes webm/opus, ogg/opus and mp4/aac from bytes | It replaces ffmpeg for exactly the three types in `DEMUXERS` |

## Step 1: commit the public-law text

- `.gitignore`: change `documents/` to `documents/*` plus `!documents/.extracted/`, so the source PDFs/XML stay ignored and the three `.txt` files are tracked (6.2, 8.4 and 6.6 MB; each far under GitHub's 100 MB file limit).
- Add `documents/.extracted/README.md`, recording the source of each file (GovInfo, FAR XML, Federal Register of Legislation), the date extracted, the extraction tool (pypdf / XML text), and an "adapted from" note for the CC BY 4.0 Corporations Act text.
- Update `THIRD_PARTY_NOTICES.md` to say the extracted text is redistributed, with changes noted (format conversion only).
- Effect: `environment()`, item views, citation clicks and live questions work on a fresh clone (this also removes the fresh-clone 500 noted in `docs/plans/demo-mode.md`).

## Step 2: dictation without ffmpeg

- `app/dictation.py`: replace the `subprocess` ffmpeg call in `decode()` with PyAV. Use `av.open(io.BytesIO(body), format=demuxer)` and `av.AudioResampler(format="flt", layout="mono", rate=16000)`, concatenating frames into a float32 numpy array.
- Keep the in-memory-only behaviour (no temp files) and the 415/400/413 errors. Stop decoding as soon as the length passes `MAX_SECONDS`, which replaces the old `-t 200.5` cap. The subprocess timeout disappears; the length cap plus the existing request body limit bound the work.
- Start-up check: `R_NO_FFMPEG` becomes "PyAV not installed" (folded into `R_NO_PACKAGE`). Drop the `which("ffmpeg")` check.
- Tests: update `tests/test_dictation.py` to cover decoding a small committed fixture per container type, the over-length 413, and garbage-bytes 400.
- Docs: remove ffmpeg from `app/README.md` → Dictation.

## Step 3: shared hardware detection (`harness/hardware.py`, stdlib only)

`recommend() -> {"model": "qwen3.5:4b"|"qwen3.5:9b"|None, "reason": str, "accelerator": str, "memory_gb": float}`

- NVIDIA: `nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits` (largest GPU). ≥ 12 GB → 9B, ≥ 6 GB → 4B.
- Apple Silicon: `sysctl -n hw.memsize` and `uname -m == arm64`. ≥ 16 GB → 9B, ≥ 8 GB → 4B.
- Otherwise (CPU only, AMD, Intel Mac, unknown): 4B with the reason "no supported GPU found; it will run on the CPU and be slow". With < 8 GB system RAM → `None` ("demo mode only").
- Every probe is wrapped: a missing tool or a parse failure falls through to the next rule and never raises.
- Optional verification after the model is pulled: reuse `harness/probe_ctx.py` logic to confirm the chosen model sits fully in GPU memory at `num_ctx` 65536 (the size `app/server.py:310` uses). If 9B does not fit, recommend 4B. Run only by the setup script, never at server start.
- Unit tests with the probe commands faked (thresholds, fall-through, never raising).

## Step 4: `install.py` (repo root, stdlib only)

Named `install.py`, not `setup.py`, so packaging tools don't mistake it for a setuptools script.

1. Check `sys.version_info` against the minimum from Step 0. If it's too old, print the python.org link and stop.
2. Create `.venv` if it's missing and install `requirements.txt`. Ask before installing the optional `requirements-dictation.txt` and before running `scripts/install_dictation.py` (it has its own consent step).
3. Ollama: check `GET $OLLAMA_HOST/api/version`. If it's unreachable, check `which ollama`. If it's not installed, print the official per-OS instruction (macOS/Windows: download page; Linux: the official `install.sh` one-liner, noting that it asks for sudo) and stop with "re-run install.py afterwards". If it's installed but not running, say how to start it.
4. Model: print `hardware.recommend()` and its reason. Ask "Pull qwen3.5:9b (6.6 GB)? [Y/n]", with an option to choose the other model. Pull through `POST /api/pull` with streamed progress. Skip if the model is already present.
5. Save the choice as `LOCALMEMO_MODEL=<model>` in `.env`.
6. Savant key: if `SUBQ_API_KEY` is not in `.env`, explain that it's needed only to map new or private documents and for Savant as a reader, then prompt with `getpass` (Enter skips). Write `.env` with mode 0600, preserving existing lines.
7. Print the finish line: `.venv/bin/python app/server.py` → http://127.0.0.1:8765/.

Re-running is safe: every step skips what is already done. Non-interactive mode (no TTY) never downloads, and only reports what's missing.

## Step 5: the server reads `.env` itself

- At start-up, `app/server.py` loads `.env` (simple `KEY=VALUE` parser, stdlib) into `os.environ` without overriding variables already set. This removes the `set -a` instruction from all docs.
- `environment()` adds:
  - `default_model`: `LOCALMEMO_MODEL`, or `hardware.recommend()["model"]`, or `qwen3.5:4b`
  - `recommendation`: model + reason
  - `ollama`: `"running" | "not_running"`
  - `documents`: whether all three extracted files are present
- `start_job` falls back to `default_model` instead of the hard-coded `qwen3.5:4b` (`app/server.py:708`). The browser's saved `localModel` still wins if the user changed it in Settings.

## Step 6: setup checklist in the app

- New routes:
  - `POST /api/setup/pull {model}`: allowlist `qwen3.5:4b`, `qwen3.5:9b`. It proxies Ollama's streaming `/api/pull` as server-sent progress events, with one pull at a time.
  - `POST /api/setup/key {key}`: writes/replaces `SUBQ_API_KEY` in `.env` (mode 0600), sets it in `os.environ` and returns only `{savant: true}`.
  - `DELETE /api/setup/key`: removes it.
- UI:
  - A **Setup** card at the top of `SettingsView.tsx`, also linked from `LaunchScreen.tsx` ("Set up live research") and from the Ask view whenever something is missing.
  - Rows: Ollama (running / not running, with the official download link), local model (recommended model and why, Pull button with size and progress), Savant key (Add / Replace / Remove; password field; "only needed for…" explanation), public documents (present / missing).
  - When `claude_cli` is false, the default reader becomes Savant if a key is set (adjusting `settings.ts` `defaultReader` resolution). Claude readers are hidden rather than shown as broken.
- Tests: Python tests for the routes (allowlist, key never echoed, `.env` permissions, no override of an existing env var), and the existing frontend test setup for the checklist states.

## Step 7: README rewrite

Order:
1. Title, one-line pitch, **video** (placeholder block: a thumbnail link plus a comment saying where the GitHub-uploaded MP4 URL goes).
2. *Why LocalMemo*: reliability, privacy, context size; the "directions for a child" analogy (why the output is quotes, not conclusions).
3. *How it works*: existing Savant section and diagram, plus the token-size comparison from the video (FAR 1.4M, CAA 1.4M, Corporations Act 2M, ~1M for other frontier models, 4M for Savant).
4. *Is the data safe?*: redaction placeholders, review before sending, zero data retention + DPA, mapping is the only time data leaves.
5. *Results*: the video's simple version first (16/18 wrong without the map; 4 right / 4 partial / 10 wrong for memos alone; 49/54 with readers, 0 wrong), then the existing detailed table with its metric tags unchanged.
6. *Installation*:
   - prerequisites table (Python ≥ minimum, Ollama, optional Savant key)
   - hardware → model table
   - the four steps (install Ollama, clone, `python3 install.py`, start the server)
   - "try the demo with nothing installed"
   - troubleshooting (Ollama not running, `OLLAMA_HOST`, `SAVANT_NAMES_MODEL`, the key is only needed for…)
7. Worked example, repository map (add `install.py`, `documents/.extracted/`), credits.

`app/README.md` drops `set -a` and ffmpeg. `docs/RESEARCH.md` reproducibility drops `set -a`.

## Verification

- Full unit suite on the chosen minimum Python and on 3.14.
- **Fresh-clone test:** `git clone` the branch into the scratchpad, run `install.py` in non-interactive mode (reports Ollama present, model present, key missing), start the server on another port, and check `/api/env`, an item view, a citation click and one live 4B question end to end with a non-Savant reader skipped. Confirm nothing is downloaded without consent.
- Dictation: record one sample in Chromium (webm) through the app with Playwright's fake audio device, and confirm transcription works with `ffmpeg` hidden from `PATH`.
- Setup card: Playwright screenshot in each state (Ollama down, model missing, pulling, ready; key absent/present). Confirm the key never appears in any response body or log.
- `tests/test_public_docs.py` passes (links, metrics, hygiene).

## Out of scope

- Desktop packaging (PyInstaller / Tauri / keychain): later, as in `app/README.md` "Path to a desktop program".
- Asking questions over client matters (`app/web/BACKEND_TODO.md` §4).
- Rendering or uploading the demo video.
- Pushing, merging or publishing.
