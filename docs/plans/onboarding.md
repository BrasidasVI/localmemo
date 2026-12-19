# Plan: LocalMemo as a local-only chat, with easy onboarding

## Context

LocalMemo is public (`BrasidasVI/localmemo`). The owner has clarified what the product is:

> LocalMemo works like any AI chatbot, but the model driving the chat is the local model. The only other AI model it ever calls is Savant, to map a matter's files. Hooking a cloud model into developing the memo would break the product's promise.

The repo does not match that yet:

1. **Cloud readers are built into the app.** `POST /api/ask` requires at least one reader (`app/server.py:704-707`: Sonnet or Opus through the `claude` CLI, or Savant). `list_runs()` hides runs with no reader files (`app/server.py:154-157`). The Ask view refuses to submit without a reader (`AskChatView.tsx:140-149`). The readers were a simulation: AI stand-ins for a lawyer, used to evaluate memos. They belong in a separate evaluation repo. A user who wants a second opinion copies the question and memo into any chat app they like.
2. **Follow-ups go to the reader, not the user.** The follow-up engine already exists: `memo_pipeline.supplement()` (`harness/memo_pipeline.py:470`) resolves a named provision or a quoted search term deterministically, and the local model fills its form. Today only a reader can trigger it (`memo_dialogue.dialogue`). The user should drive it from the chat.
3. **Fresh-clone hurdles:**
   - `documents/` is git-ignored (`.gitignore:8`), so live research has no source text.
   - The model choice (4B vs 9B) is hard-coded to `qwen3.5:4b` in three places (`settings.ts:14`, `server.py:708`, `matters.py:48`).
   - Ollama and the model are installed by hand.
   - The Savant key needs `set -a && . ./.env`.
   - Dictation (an optional user feature) needs the system `ffmpeg` command (`app/dictation.py:135,173`).

Goal: a README that leads with the demo video and the story, then **install Ollama, clone, run one script, open the app**. Everything after that happens in a chat with the local model.

## Decisions (final, owner)

1. **No cloud readers in LocalMemo.** The reader-simulation code moves to a sister repo, prepared **locally only** at `~/Documents/localmemo-eval` with its own commits; the owner creates the GitHub repo and pushes. Moving out: `harness/memo_dialogue.py`, `memo_judge.py`, `grade_neon.py`, `handoff_pack.py`, `collect_replies.py`, `run_agents.py`, `run_baseline.py`, and the prompt packs `handoff/cross/`, `handoff/fresh/`.
2. **Evaluation evidence stays in LocalMemo**: `results/`, `handoff/grading/`, `handoff/replies/`, `handoff/REPLIES.md`, `demo/`, `docs/RESEARCH.md`, and the README's metric tables. The README says the readers were AI stand-ins for a lawyer and links to the sister repo for the code that ran them. The demo keeps its recorded reader rounds, labelled as evaluation.
3. **The local model drives the chat.** After a memo, the user's next messages are follow-ups. The local pipeline fetches what they ask for, or researches the follow-up question and extends the memo. No cloud model touches a memo.
4. **Savant is called only to map a matter's files.** The public-law maps are committed, so research on public law needs no key. Building the map for a client matter keeps the existing review-and-approve gate (`docs/plans/redaction-review.md`).
5. **Each memo gets a "Copy question + memo" button** for pasting into any chat app.
6. Ollama and the Qwen models are not put in the repo. Ollama is the one user-installed prerequisite. The Claude CLI is not mentioned anywhere in setup.
7. ffmpeg is not shipped. Dictation switches to PyAV, which is already pinned in `requirements-dictation.txt`.
8. The extracted public-law text is committed.
9. Python version: the owner suggested pinning 3.14 unless there's a better option. Proposal: the minimum is the oldest of 3.12/3.13/3.14 on which the full suite (including `requirements-dictation.txt` installed with `--only-binary=:all:`) passes, checked in official `python:<v>-slim` Docker images. Document "tested on 3.14".
10. The README video is a placeholder until the video is rendered.
11. Branch `claude/onboarding-setup`, local commits only. Nothing is pushed or merged without the owner.

## Out of scope (next plan)

**Asking questions over a client matter** (`app/web/BACKEND_TODO.md` §4–5). The owner's intended flow is: the user creates a matter and asks a question. If the matter has no map, or a file was added since the last map, the review-and-approve step runs, then Savant maps it, then the local model researches. That needs `/api/ask` to accept matter IDs, citations across multiple files, and placeholder restoration in memos. It gets its own plan after this one. This plan only prepares for it: the chat and follow-up code takes a generic document handle, not a public-law ID, and the README describes matter questions as "coming next".

Also out of scope: desktop packaging, rendering the video, and pushing or publishing.

## Constraints

- `app/server.py` stays stdlib-only and bound to 127.0.0.1. New POST routes reuse the existing Host/Origin checks and body-size limits.
- Nothing is downloaded without an explicit user action. Model pulls show the size and need a click or a `y`.
- The Savant key is never shown, logged or sent to the browser.
- `install.py` uses only the standard library and runs on Linux, macOS and Windows.
- No `sudo`, no system package installs. Print the official instruction instead.
- `tests/test_public_docs.py` keeps passing. Its harness index check means every moved or new module updates `harness/README.md`.
- `app/web/dist/` is rebuilt with the project's build script and committed.

## Step 0: checks before coding

| Check | Why |
|---|---|
| Verify `maps/*.index-thes.json` node offsets against `documents/.extracted/*.txt` (slice a sample of nodes and compare labels) | Committed text must match the indexes |
| Scan the three `.txt` files directly against `HOME_PATH_RE` and `SECRET_PATTERNS` | `test_public_docs.py:199-200` skips files over 5 MB, and all three are larger |
| Run the suite in `python:3.12/3.13/3.14-slim`, with `requirements.txt` and `requirements-dictation.txt` (`--only-binary=:all:`) | Sets the Python minimum (decision 9) |
| PyAV 19.1.0 decodes webm/opus, ogg/opus and mp4/aac from bytes | It replaces ffmpeg for the three `DEMUXERS` types |
| List every import of the modules being moved (`tests/test_memo_pipeline.py`, `tests/test_loop.py`, `app/server.py:42`, `scripts/build_demo_answers.py`, `docs/RESEARCH.md`) | No dangling imports after the move |
| Check Node/pnpm and Playwright are available to rebuild `dist/` and take screenshots | Verification depends on them |
| Check the README's figures against the repo: token sizes (`matters.py:63-80` says 1.64M FAR, 1.55M CAA, 1.98M Corporations Act, not the video's 1.4/1.4/2M), the video's "16/18 wrong without the map" and "4 right / 4 partial / 10 wrong", and the 4B partial count (README says 4; `results/summary.json` says 5) | The README must state only what the repo supports |

## Step 1: move the reader simulation to `~/Documents/localmemo-eval`

- New local repo with the modules and prompt packs from decision 1, plus the minimal shared modules they import, copied with their test files. Its README explains what the readers simulated and links back to LocalMemo. MIT licence, matching.
- In LocalMemo, delete the moved files and update `harness/README.md`, `docs/RESEARCH.md` reproducibility commands (link to the sister repo) and `handoff/` links (`test_markdown_links_resolve` must pass).
- `app/server.py`: remove `import memo_dialogue`, `READERS`, reader execution in `start_job`, and `claude_cli` in `environment()`. `item_detail()` and `list_runs()` keep *reading* recorded reader files, so the demo and old runs still show them, labelled "Evaluation reader". The UI never offers a reader for a new question.
- `scripts/build_demo_answers.py`: if it imports moved code, it moves too (the committed `demo/answers.json` stays).

## Step 2: chat with the local model

- `POST /api/ask {doc, question, model?}` with no readers. It builds the memo with `memo_pipeline.build` and saves the run in a new layout `runs/<stamp>-chat/<model>/<qid>/` (`memo.md`, `question.json`, `state.json`, `trace.jsonl`). `list_runs()` includes `*-chat` runs as well as `*-memo-dialogue` ones, and no longer requires reader files.
- `POST /api/chat/<run>/<model>/<qid>/followup {message}` → job, with progress over the existing `GET /api/jobs/<id>/events`:
  - **Step A:** reuse `supplement()`'s parsing (named references via `references_in`, quoted search terms, pointers). If the message names provisions or quoted terms, run `supplement()` with those requests against the saved state and append the result as a numbered section in `followups.jsonl` and `memo.md`.
  - **Step B:** otherwise treat the message as a new research question on the same document. Run `memo_pipeline.build` for it with the already-read forms seeded from `state.json`, and append it as a new memo section.
  - All verbatim quoting rules apply unchanged: Python verifies quotes and strips commentary. The local model still never applies law to facts.
  - One job per conversation at a time (409 if one is busy). Messages are capped by the existing JSON body limit.
- UI (`ChatThread.tsx`, `AskChatView.tsx`):
  - The composer stays active after a memo.
  - Each follow-up shows as a user bubble, then the fetched or added memo section with clickable citations.
  - The memo shows "0 characters sent — nothing left this computer".
  - Each memo has a **Copy question + memo** button. It copies the question, the memo and one line: "Answer using only the quoted provisions; ask for any provision you need by its reference."
  - Remove the reader picker and "No reader backend is configured".
- Tests: the route (no readers needed, 409, unknown run 404); classification into Step A or B with the model faked (`harness/fake_model.py`); `list_runs()` with `*-chat` runs; and the pure TS helper for the copy text, tested with `node --test` (same pattern as `app/web/tests/hash-route.test.mjs`).

## Step 3: commit the public-law text

- `.gitignore`: replace `documents/` with `documents/*`, `!documents/.extracted/`, `documents/.extracted/*`, then allowlist `!documents/.extracted/README.md` and the three `.txt` files by name.
- Add `.gitattributes` with `documents/.extracted/*.txt -text`, so Git never converts line endings and Windows checkouts keep the offsets the indexes use.
- `documents/.extracted/README.md`: source of each file, extraction date and tool, and the CC BY 4.0 "adapted (format conversion only)" note for the Corporations Act. Update `THIRD_PARTY_NOTICES.md` to match.

## Step 4: dictation without ffmpeg

- `app/dictation.py` `decode()`:
  - `av.open(io.BytesIO(body), format=demuxer)` and require an audio stream.
  - Resample with `av.AudioResampler(format="flt", layout="mono", rate=16000)`. It returns a list of frames; flush with `resample(None)` at the end. Concatenate into a 1-D float32 array.
  - Stop decoding as soon as `MAX_SECONDS` is passed (413), and cap the number of packets read so a corrupt stream can't loop.
  - Map `av.error.FFmpegError`, `ValueError` and `OSError` to 400 "audio could not be read". Call `av.logging.set_level(av.logging.PANIC)` so no libav messages reach the logs.
- `start()` checks `import av` (injectable for tests) and drops the `which("ffmpeg")` check. `R_NO_FFMPEG` goes away.
- `tests/test_dictation.py`: change skip guards to numpy and av. Generate test audio in memory with PyAV (sine wave per container; over-length; garbage bytes) instead of committing fixtures. Keep `test_log_hygiene`.
- `app/README.md`: remove ffmpeg.

## Step 5: hardware detection (`harness/hardware.py`, stdlib only)

`recommend() -> {"model": "qwen3.5:4b" | "qwen3.5:9b" | None, "reason", "accelerator", "memory_gb"}`

- **NVIDIA** (`nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits`, MiB / 1024, largest GPU): ≥ 12 GB → 9B; ≥ 6 GB → 4B; < 6 GB → fall through to the CPU rule.
- **Apple Silicon** (`sys.platform == "darwin"` and `platform.machine() == "arm64"`, `sysctl -n hw.memsize`): ≥ 16 GB → 9B; ≥ 8 GB → 4B.
- **Otherwise:** system RAM via `os.sysconf` (Linux/macOS) or `GlobalMemoryStatusEx` through `ctypes` (Windows). ≥ 8 GB → 4B with "no supported GPU: it runs on the CPU and is slow"; less → `None` ("demo only").
- Every probe has a short timeout and falls through on any failure. It never raises.
- `fits_gpu(model, host)`: a 1-token request (`num_predict` 1, `num_ctx` 65536), then `/api/ps` `size_vram == size`. Used only by `install.py` after a pull, skipped on CPU-only machines. If 9B doesn't fit, offer 4B.
- Added to `harness/README.md`. Unit tests with faked commands: thresholds, darwin/arm64 guard, fall-through, never raising.

## Step 6: one default model everywhere

- `harness/config.py` (stdlib):
  - `load_env(path)`: parses `KEY=VALUE`, comments, optional `export `, matching quotes. It does not override variables already set.
  - `local_model()`: `LOCALMEMO_MODEL`, else the cached `hardware.recommend()["model"]`, else `qwen3.5:4b`.
- `app/server.py` calls `load_env` **before** importing harness modules. `harness/matters.py` resolves the names model at call time (`SAVANT_NAMES_MODEL` → `config.local_model()`), not at import.
- `harness/build_map.py` and `map_private_test.py` call `load_env` too, so docs can drop `set -a`.
- `settings.ts`: `localModel` defaults to `""` (meaning "use the server's default") and is only saved when the user picks one in Settings. `AskChatView` omits `model` when it's empty.
- `environment()` adds `default_model`, `recommendation` (cached per process), `ollama: "running" | "not_running"` (normalised `OLLAMA_HOST`), and `documents` (all three files present). `SettingsView.tsx:117` uses `env.ollama` instead of `localModels.length > 0`.

## Step 7: `install.py` (repo root, stdlib only)

Named `install.py` so packaging tools don't treat it as a setuptools `setup.py`.

1. Check the Python version against the minimum from Step 0. If it's too old, print the python.org link and exit 1.
2. Create `.venv` and install `requirements.txt` with `[venv_python, "-m", "pip", "install", ...]`. `venv_python` is `.venv/Scripts/python.exe` on Windows and `.venv/bin/python` elsewhere. Ask before installing `requirements-dictation.txt` (with `--only-binary=:all:`) and before running `scripts/install_dictation.py` (which has its own consent).
3. **Ollama:** check `/api/version`. If unreachable and `which ollama` finds nothing, print the official per-OS instruction (macOS/Windows download page; the Linux `install.sh` one-liner, noting it asks for sudo) and exit 1 with "run install.py again afterwards". If installed but not running, say how to start it.
4. **Model:** show `recommend()` and the reason. If the model is `None`, say "demo only" and offer 4B anyway (default No). Otherwise ask "Pull qwen3.5:9b (6.6 GB)? [Y/n/other]". Pull via `/api/pull`, show progress, stop on an NDJSON `error`, and skip if already present. Then run `fits_gpu`.
5. Save `LOCALMEMO_MODEL` to `.env`.
6. **Savant key:** explain that it's only needed to map your own client documents, and that public law works without it. Read it with `getpass` (Enter skips). Reject whitespace and control characters.
7. Write `.env` atomically: a temporary file opened with mode 0600, fsync, `os.replace`, keeping other lines. On Windows, rely on the user-profile ACL.
8. Print how to start the server and the URL.

- **Re-running:** each step skips what's done.
- **`--check` (and any run without a terminal):** reads only, creates and downloads nothing, reports every missing item, exits non-zero if something required is missing.
- **`tests/test_install.py`:** version gate, venv path per OS, consent declined (no pull), `--check` makes no changes, `.env` keeps other lines and is 0600, model `None` branch, NDJSON error. All with mocked `urllib`, `subprocess`, `input`, `getpass` and `isatty`.

## Step 8: setup checklist in the app

- `POST /api/setup/pull {model}`:
  - Allowlist `qwen3.5:4b` / `qwen3.5:9b` (400 otherwise).
  - One pull at a time: 409 with the active job ID if busy.
  - Returns 202 `{job}`. Progress goes over the existing `GET /api/jobs/<id>/events`, so it survives leaving the Settings page.
  - NDJSON `error` lines end the job as failed. The lock is released in `finally`.
- `POST /api/setup/key {key}`: rejects whitespace and control characters (400). Writes `.env` atomically (Step 7 helper, shared in `harness/config.py`), sets `os.environ` and returns `{savant: true}`. `DELETE /api/setup/key` removes it from both and returns `{savant: false}`. The key never appears in a response or log.
- **Setup card** at the top of `SettingsView.tsx`, also linked from `LaunchScreen.tsx` ("Set up live research") and from the Ask view when something is missing. Rows:
  - Ollama (status, official download link)
  - local model (recommendation and reason, Pull button with size and progress)
  - public documents (present or missing)
  - Savant key, labelled "optional: only for mapping your own client documents"
- Hidden in demo scope (demo stays read-only).
- The row-state logic lives in a pure zero-import TS module tested with `node --test`. Python tests cover the routes: allowlist, 409, key never echoed, `.env` mode, `os.environ` cleared on delete.

## Step 9: README rewrite

1. Title, one-line pitch, **video placeholder**: an HTML comment saying where the GitHub-uploaded MP4 URL goes, so `test_markdown_links_resolve` has no broken link.
2. **Why LocalMemo:** reliability, privacy, context size. The "directions for a child" analogy explains why the output is quoted provisions, not conclusions.
3. **How it works:** Savant maps once (only cloud call), then a chat with the local model: memo, follow-ups, Copy button. Diagram updated: no reader box; "you, or any chat app you paste into". Token sizes as verified in Step 0.
4. **Is your data safe?** Placeholders, review before sending, zero data retention + DPA, mapping is the only time data leaves.
5. **Results:** the simple version first (figures verified in Step 0), then the existing table, with metric tags kept and the partial count corrected. State plainly that the readers were AI stand-ins for a lawyer used to evaluate the memos, and link to `localmemo-eval`.
6. **Installation:** prerequisites (Python ≥ minimum, Ollama; Savant key optional, client matters only), hardware → model table, then four steps: install Ollama, clone, `python3 install.py`, start the server. Then "try the demo with nothing installed" and troubleshooting.
7. **Coming next:** questions over your own client matters (map on first question, re-map when files change).
8. Worked example, repository map (add `install.py`, `harness/hardware.py`, `harness/config.py`, `documents/.extracted/`; drop moved modules), credits.

`app/README.md` and `docs/RESEARCH.md`: drop `set -a`, ffmpeg and reader instructions, and link to the sister repo.

## Verification

- Full suite on the chosen minimum Python and on 3.14 (Docker), plus the sister repo's tests in its own folder.
- **Fresh clone** of the branch into the scratchpad:
  - `install.py --check` creates nothing and reports correctly.
  - Then create the venv, start the server on another port and check: `/api/env`, a demo item, a citation click, one live 4B question, one follow-up naming a provision (Step A), and one free-text follow-up (Step B).
  - Confirm nothing was sent off the machine (trace and network log).
- **Dictation:** Chromium with a fake audio device records webm through the app; transcription works with `ffmpeg` removed from `PATH`.
- **Screenshots (Playwright):** the chat with a follow-up, the Copy button, and the Setup card in each state (Ollama down, model missing, pulling, ready; key absent and present). The key appears in no response body or log.
- `tests/test_public_docs.py` passes: links, metrics, hygiene, harness index.
