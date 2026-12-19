# Plan: LocalMemo as a local-only chat, with easy onboarding

## Context

LocalMemo is public (`BrasidasVI/localmemo`). The owner has clarified what the product is:

> LocalMemo works like any AI chatbot, but the model driving the chat is the local model. The only other AI model it ever calls is Savant, to map a matter's files. Hooking a cloud model into developing the memo would break the product's promise.

The repo does not match that yet:

1. **Cloud readers are built into the app.**
   - `POST /api/ask` requires at least one reader (`app/server.py:704-707`). A reader is Sonnet or Opus through the `claude` CLI, or Savant.
   - `list_runs()` hides runs that have no reader files (`app/server.py:154-157`).
   - The Ask view will not submit without a reader (`AskChatView.tsx:140-149`).
   - The fallback UI (`app/static/index.html:46-50`, `app/static/app.js`) shows reader checkboxes.
   - The readers were a simulation: AI stand-ins for a lawyer, used to evaluate memos. They belong in a separate evaluation repo. A user who wants a second opinion copies the question and memo into any chat app.
2. **Follow-ups go to the reader, not the user.**
   - The follow-up engine already exists: `memo_pipeline.supplement()` (`harness/memo_pipeline.py:470`) resolves a named provision or a quoted search term, and the local model fills its form.
   - Today only a reader can trigger it (`memo_dialogue.dialogue`). The user should drive it from the chat.
   - The chat UI renders only reader rounds (`ChatThread.tsx:101-110, 263-444`).
   - The "% sent" badges count memo length as data that left the machine (`ChatThread.tsx:185`, `ChatHeader.tsx:136`, `InspectorPanel.tsx`). After this change that figure would be wrong.
3. **A fresh clone has these hurdles:**
   - `documents/` is git-ignored (`.gitignore:8`), so live research has no source text.
   - The model choice (4B or 9B) is hard-coded as `qwen3.5:4b` in three places: `settings.ts:14`, `server.py:708` and `matters.py:48`. It is also bound into function defaults at import time (`matters.py:617, 766`).
   - Ollama and the model are installed by hand.
   - The Savant key needs `set -a && . ./.env`.
   - Dictation, an optional user feature, needs the system `ffmpeg` command (`app/dictation.py:135,173`).

Goal: a README that leads with the demo video and the story, then four steps: **install Ollama, clone, run one script, open the app**. Everything after that happens in a chat with the local model.

## Decisions (final, owner)

1. **No cloud readers in LocalMemo.** The reader-simulation code moves to a sister repo.
   - The sister repo is prepared **locally only**, at `~/Documents/localmemo-eval`, with its own commits. The owner creates the GitHub repo and pushes.
   - Moving out: `harness/memo_dialogue.py`, `memo_judge.py`, `grade_neon.py`, `handoff_pack.py`, `collect_replies.py`, `run_agents.py` and `run_baseline.py`, plus the prompt packs `handoff/cross/` and `handoff/fresh/`.
2. **The evaluation evidence stays in LocalMemo.**
   - What stays: `results/`, `handoff/grading/`, `handoff/replies/`, `handoff/REPLIES.md`, `demo/`, `docs/RESEARCH.md` and the README's metric tables.
   - The README says the readers were AI stand-ins for a lawyer, and links to the sister repo for the code that ran them.
   - The demo keeps its recorded reader rounds, labelled as evaluation.
3. **The local model drives the chat.** After a memo, the user's next messages are follow-ups. The local pipeline either fetches what they ask for, or researches the follow-up question and extends the memo. No cloud model touches a memo.
4. **Savant is called only to map a matter's files.**
   - The public-law maps are committed, so research on public law needs no key.
   - Building the map for a client matter keeps the existing review-and-approve gate (`docs/plans/redaction-review.md`).
5. **Each memo gets a "Copy question + memo" button**, for pasting into any chat app.
6. **Ollama and the Qwen models are not put in the repo.** Ollama is the only prerequisite the user installs. The Claude CLI is not mentioned anywhere in setup.
7. **ffmpeg is not shipped.** Dictation switches to PyAV, which is already pinned in `requirements-dictation.txt`.
8. **The extracted public-law text is committed.**
9. **Python version.** The owner suggested pinning 3.14 unless there is a better option.
   - Proposal: the minimum is the oldest of 3.12, 3.13 and 3.14 on which the full suite passes, checked in the official `python:<v>-slim` Docker images. "The full suite" includes `requirements-dictation.txt` installed with `--only-binary=:all:`.
   - The docs say "tested on 3.14".
10. **The README video is a placeholder** until the video is rendered.
11. **Branch `claude/onboarding-setup`, local commits only.** Nothing is pushed or merged without the owner.

## Out of scope (next plan)

**Asking questions over a client matter** (`app/web/BACKEND_TODO.md` §4–5).
- The owner's intended flow:
  1. The user creates a matter and asks a question.
  2. If the matter has no map, or a file was added since the last map, the review-and-approve step runs.
  3. Savant maps the matter.
  4. The local model researches.
- That needs three things: `/api/ask` accepting matter IDs, citations across multiple files, and placeholder restoration in memos. It gets its own plan after this one.
- This plan only prepares for it:
  - The chat and follow-up code takes a generic document handle, not a public-law ID.
  - The README describes matter questions as "coming next".

Also out of scope: desktop packaging, rendering the video, and pushing or publishing.

## Constraints

- `app/server.py` stays stdlib-only and bound to 127.0.0.1. Existing routes and `#item=` links stay unchanged.
- Every new POST route goes through `_read_json_body()`, so it gets the existing Host/Origin checks, Content-Length checks and body-size limits.
- Nothing is downloaded without an explicit user action. Model pulls show the size and need a click or a `y`.
- The Savant key is never shown, logged or sent to the browser.
- `install.py` uses only the standard library and runs on Linux, macOS and Windows.
- No `sudo` and no system package installs. Where one is needed, print the official instruction instead.
- Optional dependencies stay lazy. `app/server.py:47` imports `dictation` even when `av`, `numpy` and `faster_whisper` are not installed. So `app/dictation.py` keeps its rule of no heavy imports and no side effects at import time (`app/dictation.py:6-7`, `tests/test_dictation.py:92-97`).
- `tests/test_public_docs.py` keeps passing. Its harness index check means every moved or new module updates `harness/README.md`.
- `app/web/dist/` is rebuilt with the project's build script and committed.

## Step 0: checks before coding

| Check | Why |
|---|---|
| Check `maps/*.index-thes.json` node offsets against `documents/.extracted/*.txt`: slice a sample of nodes and compare their labels | The committed text must match the indexes |
| Scan the three `.txt` files directly against `HOME_PATH_RE` and `SECRET_PATTERNS` | `test_public_docs.py:199-200` skips files over 5 MB, and all three are larger |
| Run the suite in `python:3.12-slim`, `3.13-slim` and `3.14-slim`, with `requirements.txt` and `requirements-dictation.txt` (`--only-binary=:all:`) | Sets the Python minimum (decision 9) |
| Check that PyAV 19.1.0 decodes webm/opus, ogg/opus, mp4/aac and fragmented mp4 from bytes | PyAV replaces ffmpeg for the `DEMUXERS` types |
| List every use of the modules being moved: `grep -rn` for `memo_dialogue`, `md\.`, `memo_judge`, `run_baseline`, `READERS` and the other moved names across `app/`, `harness/`, `tests/`, `scripts/`, `docs/` and `app/static/`. Known so far: `app/server.py:42,61,155,213,280,337`, `tests/test_memo_pipeline.py:6,34-36`, `harness/build_map.py:689`, `docs/RESEARCH.md` | No dangling imports or instructions after the move |
| Read the state contract of `memo_pipeline.build()` and `supplement()` (`memo_pipeline.py:163, 249-293, 398-482`): the keys of the state dict (`listing`, `forms[*].node`, `done`, …) and how `requested_text()`, `_phrase_window()` and `search_request()` use the raw request text | `state.json` and the follow-up requests must match what `supplement()` reads |
| Check that Node, pnpm and Playwright are available to rebuild `dist/` and take screenshots | Verification depends on them |
| Check the README's figures against the repo:<br>• Token sizes: `matters.py:63-80` gives 1.64M (FAR), 1.55M (CAA) and 1.98M (Corporations Act); the video says 1.4M, 1.4M and 2M.<br>• The video's "16/18 wrong without the map" and "4 right / 4 partial / 10 wrong".<br>• The 4B partial count: the README says 4, `results/summary.json` says 5. | The README must state only what the repo supports |

## Step 1: move the reader simulation to `~/Documents/localmemo-eval`

**The sister repo**
- It holds the modules and prompt packs from decision 1, plus the minimal shared modules they import, copied with their tests.
- That includes `test_parse_requests`, moved out of `tests/test_memo_pipeline.py`.
- Its README explains what the readers simulated and links back to LocalMemo. It uses the MIT licence, matching LocalMemo.

**Cleanup in LocalMemo**
- Delete the moved files.
- Remove `import memo_dialogue` and `test_parse_requests` from `tests/test_memo_pipeline.py`.
- Update `harness/README.md`.
- In `docs/RESEARCH.md`, point the reproducibility commands to the sister repo.
- Update the links in `handoff/`. `test_markdown_links_resolve` must pass.
- `harness/build_map.py:689` currently tells users to run `run_baseline.py --extract-only`. Change it to point at the committed `documents/.extracted/`, and to the sister repo for re-extraction.
- `scripts/build_demo_answers.py` has no harness imports, so it **stays** in LocalMemo unchanged. The committed `demo/answers.json` stays too.
- **Delete `app/static/`**, the old fallback UI with reader checkboxes, and its route in `server.py`. The React app in `app/web/dist/` is the only UI. If Step 0 finds a test or doc that relies on `app/static/`, update it.

**`app/server.py` changes**
- Replace `import memo_dialogue as md` with direct imports: `import build_map as bm` and `import run_local as rl`.
  - `_savant_client()` (`:337`) uses `bm.BASE_URL` instead of `md.mj.bm.BASE_URL`.
  - `start_job()` (`:280`) uses `rl.ollama_show` instead of `md.rl.ollama_show`.
- Replace `READERS` with a read-only constant: `RECORDED_READERS = ("sonnet", "savant", "opus")`.
  - It is used only by `list_runs()` and `item_detail()` to read recorded reader files in `demo/` and archived `*-memo-dialogue` runs.
  - The UI labels those files "Evaluation reader".
  - `tests/test_demo.py:68-81` keeps passing.
- Remove reader execution from `start_job`, and remove `claude_cli` from `environment()`. The UI never offers a reader for a new question.

## Step 2: chat with the local model

### Storage layout and schemas

Each chat run lives in `runs/<stamp>-chat/<model>/<qid>/`:

- **`question.json`**: `{doc, question, model, created}`.
- **`memo.md`**: the rendered memo. Follow-up sections are appended as `## Follow-up N`.
- **`state.json`**: stores the pipeline state in the exact shape `memo_pipeline` produces and `supplement()` reads, with chat bookkeeping added:
  ```
  {"version":1,
   "doc": <handle>,
   "listing": <as returned by build()>,
   "forms":   [<build()/supplement() form dicts, keyed by "node">],   # merged across sections
   "done":    [<node indices>],
   "sections":[{"n":0,"kind":"memo"|"fetch"|"research","question":str,
                "build":{stats as results.jsonl today},
                "nodes":[<node indices this section added>]}]}
  ```
  - Form dicts keep `memo_pipeline`'s own keys (`node`, label, quotes, …). They are not renamed.
  - Raw form `text` is stripped when written, the same way `forms.json` is today. If `supplement()` needs it, it is re-sliced from the document by `node` on load.
  - Step 0 confirms the exact key list, and a round-trip test guards it: build → save → load → `supplement()`.
  - `item_detail()` derives `units` from `forms`, grouped by `sections[*].nodes`, and `build` from `sections[0].build`.
- **`followups.jsonl`**: one line per follow-up: `{n, message, kind:"fetch"|"research", requests:[str], section_md, created, chars_sent:0}`.
- **`trace.jsonl`**: as today.

### Routes

**`POST /api/ask {doc, question, model?}`**
- Goes through `_read_json_body()`, replacing the hand-rolled body read at `server.py:701-709`. Readers are not accepted.
- Runs `memo_pipeline.build`, then writes the layout above.

**`list_runs()` and `item_detail()`**
- `list_runs()` includes `*-chat` runs as well as `*-memo-dialogue` ones, and no longer requires reader files.
- `item_detail()` returns `sent_total` for **every** item:
  - `0` for `*-chat` runs;
  - for `*-memo-dialogue` runs and demo items, the sum of the recorded reader rounds' `prompt_chars`.
- For `*-chat` runs, `item_detail()` also reads `state.json` and `followups.jsonl` and returns:
  - `followups: [...]`
  - `active_job: <id>|null`, so the UI can reconnect to the SSE stream after a reload

**`POST /api/chat/<run>/<model>/<qid>/followup {message}`**
- Starts a job and returns 202 `{job}`. Progress goes over the existing `GET /api/jobs/<id>/events`.
- Guards:
  - Each path segment must match `_SAFE`.
  - The resolved path must lie inside `RUNS` and the run name must end in `-chat`. This makes `demo/` and archived `*-memo-dialogue` runs impossible to change (403).
  - `state.json` must exist (404 otherwise).
  - The message must be non-empty after stripping (400), and is capped by the JSON body limit.
  - Only one job per conversation runs at a time. A second request gets 409 with the active job ID. The lock is released in `finally`.

### Choosing between fetch (Step A) and research (Step B)

`classify(doc, message) -> ("fetch", requests) | ("research", None)` is a pure function in `harness/chat.py`.

**The gate.** A line counts as a fetch request when either of these is true:
- `memo_pipeline.references_in(doc, line, None, groups=True)` is non-empty. It returns node indices; here it is used only as a yes/no test.
- `_QUOTED.search(line)` matches.

The `resolve_pointer()` → `doc.search()` fallback is **never** used for classification. It matches almost any English sentence, so it would send free-text questions to fetch.

**The requests.**
- Split the message into non-empty lines.
- Every line that passes the gate is passed to `supplement()` **verbatim**, up to 10 lines.
- Keeping the whole line keeps what `supplement()` depends on:
  - quote marks, for `_QUOTED`;
  - subsection suffixes like `52.204-25(d)`, for `requested_text()`;
  - the surrounding words, for `_phrase_window()` in long sections like FAR 2.101;
  - scopes like "in Part 52", for `search_request()`.

**The choice.**
- If any line passed the gate, the follow-up is fetch.
- Otherwise it is research.
- A message that mixes a reference with a new question is fetched, using the lines that passed.
- Below the composer, the UI explains: "Name a provision or put a term in quotes to fetch it; ask anything else to research it."

**Step A (fetch)**
1. Load `state.json` into the state dict (`listing`, `forms`, `done`, …).
2. Run `supplement()` with the verbatim request lines.
3. Append the new forms and nodes to `forms` and `done`. Record a `fetch` section, and append to `followups.jsonl` and `memo.md`.

**Step B (research)**
1. Run a **fresh** `memo_pipeline.build()` for the follow-up question on the same document. Earlier forms are not reused, because their relevance was judged against a different question.
2. Append the rendered section as a `research` section.
3. Merge its forms into `forms` (deduplicated by `node`, keeping both answers' quotes) and its nodes into `done`. Keep the original `listing`, and store the new build's stats in the section.

**Both steps**
- All the verbatim quoting rules apply unchanged: Python checks the quotes and strips commentary.
- The local model still never applies the law to the facts.

### UI

**`ChatThread.tsx`**
- For `*-chat` runs (and any item without readers), render `item.memo` with `LegalMarkdown` and clickable citations.
- Then render each follow-up as a user bubble followed by its `section_md`, with clickable citations.
- Reader rounds still render for demo and archived runs, under an "Evaluation reader" label.
- On load, if `active_job` is set, reconnect to its events.

**Composer**
- It stays active after a memo.
- It is disabled while a follow-up job is running.

**Data-sent figures**
- `ChatThread.tsx:185`, `ChatHeader.tsx:136` and `InspectorPanel.tsx:297-317, 405-417, 505-551` compute the figure from the server's `sent_total`, which every item now has, not from `memoPct`.
- When it is 0, every badge, bar and audit view shows "0 characters sent — nothing left this computer", and the "4. Readers" pipeline stage is hidden.
- When it is above 0 (recorded evaluation runs), the existing figures stay, labelled "sent to evaluation readers".

**Copy question + memo**
- Each memo has a **Copy question + memo** button.
- It copies the question, the memo and any follow-ups, plus one line: "Answer using only the quoted provisions; ask for any provision you need by its reference."
- The text is built by a pure, zero-import helper in `app/web/src/lib/copyText.ts`.

**Stale copy to remove**
- The reader picker.
- "No reader backend is configured".
- The reader and data-sent wording in `AskChatView.tsx:254` and `SettingsView.tsx:58-68, 355-363`.

### Tests

- **Routes:**
  - `/api/ask` works with no readers.
  - Each new route rejects an oversized body (413) and a bad Origin.
  - The follow-up route: 409 when busy, 404 for an unknown run, 403 for a `demo/` or `*-memo-dialogue` target, and 403/400 for path traversal.
- **`classify()`:**
  - a named reference;
  - a subsection reference, where the request keeps `(d)`;
  - a quoted term, where the request keeps its quotes;
  - a part-scoped quoted search, where the request keeps "in Part 52";
  - a mixed multi-line message, where only the gated lines are sent, verbatim;
  - more than 10 gated lines (capped);
  - a plain sentence, which is research even though `doc.search` would match it.
- **Steps A and B:**
  - Run with a fake `rb.Model` / `chat_fn` in the style of `FakeNames` (`tests/test_matters.py:28`). Not `harness/fake_model.py`, which fakes a different API.
  - The round-trip test: `build()` → write `state.json` → load → `supplement()` succeeds and resolves `52.204-25(d)` and a quoted FAR 2.101 term.
  - The merged state is correct, and `followups.jsonl` matches its schema.
- **`list_runs()` and `item_detail()`:**
  - a `*-chat` run with follow-ups (`sent_total` 0);
  - a demo item that still lists its recorded readers and has the right non-zero `sent_total`;
  - an archived `*-memo-dialogue` item with `sent_total` present.
- **`copyText`:** tested with `node --test`, following `app/web/tests/hash-route.test.mjs`.

## Step 3: commit the public-law text

- **`.gitignore`:** replace `documents/` with these lines:
  ```
  documents/*
  !documents/.extracted/
  documents/.extracted/*
  ```
  then allowlist `!documents/.extracted/README.md` and the three `.txt` files by name. Also add `.env.lock` (see Step 6).
- **`.gitattributes`:** add `documents/.extracted/*.txt -text`, so Git never converts line endings and Windows checkouts keep the offsets the indexes use.
- **`documents/.extracted/README.md`:** the source of each file, the extraction date and tool, and the CC BY 4.0 note for the Corporations Act ("adapted (format conversion only)").
- **`THIRD_PARTY_NOTICES.md`:** update to match.

## Step 4: dictation without ffmpeg

### Imports stay lazy

- `app/dictation.py` does **not** import `av` at module level, and does nothing to it at import time.
- `DictationService.start()` imports `av` lazily, alongside `faster_whisper` and `numpy`, unless tests inject an `av_module`.
- Right after `av` loads, `start()` calls `av_module.logging.set_level(av_module.logging.PANIC)`. This silences libav's C stderr output and the Python `libav.*` loggers.
- `start()` stores the module on the service, and `decode()` uses that stored module.
- The `which("ffmpeg")` check and `R_NO_FFMPEG` are removed. If `av` is missing, `start()` reports the existing "dictation not installed" reason.

### `decode()`

**Opening the stream**
- Open with `with av.open(io.BytesIO(body), format=demuxer) as c:`.
- Take `c.streams.audio[0]`, or fail with 400 "no audio stream".
- Demux only that stream (`c.demux(stream)`), matching ffmpeg's `-vn -sn -dn`.

**Resampling**
- Use `av.AudioResampler(format="flt", layout="mono", rate=16000)`.
- For each decoded frame, `resample()` returns a list of frames. Convert each with `to_ndarray()`, which gives shape `(1, N)`, then `.reshape(-1)`.
- Flush with `resample(None)` at the end.
- Join the chunks into a 1-D `float32` array. If there are no chunks, return an empty `float32` array; the existing "no speech" path handles it, and `np.concatenate([])` is never called.

**Limits**
- Stop as soon as the decoded duration passes `MAX_SECONDS` (413).
- Cap the number of packets read (`MAX_PACKETS`, about 50 per second × `MAX_SECONDS` × 2), so a corrupt stream can't loop. Passing the cap returns 400.

**Errors**
- `av.error.FFmpegError`, `ValueError` and `OSError` all return 400 "audio could not be read".

### `tests/test_dictation.py`

**Import tests:** the existing tests (`:92-97`) keep passing. Importing `app/dictation.py` with `av` blocked (`sys.modules["av"] = None`) succeeds and imports nothing heavy.

**Skip guards:** the PyAV tests skip only when numpy or av is missing.

**Removed:** the ffmpeg-specific tests: `which('ffmpeg')`, `subprocess.run` flags and the ffmpeg fragmented-MP4 path (`:111, 173, 194-224`).

**New PyAV tests**, with all audio generated in memory by PyAV (no committed fixtures):
- a sine wave in webm/opus, ogg/opus, mp4/aac, and fragmented mp4 (`movflags=frag_keyframe+empty_moov`);
- a container with no audio stream;
- audio longer than the limit (413);
- the packet cap enforced, using a patched small cap;
- garbage bytes (400);
- a zero-frame stream (empty array, no exception);
- `start()` with an injected fake `av_module` calls `logging.set_level(PANIC)`;
- `start()` with `av` missing reports "not installed".

**`test_log_hygiene`** is kept and extended: after `start()`, bad input sends nothing to captured stderr or the `libav` loggers.

### Docs

Remove ffmpeg from `app/README.md`.

## Step 5: hardware detection (`harness/hardware.py`, stdlib only)

`recommend() -> {"model": "qwen3.5:4b" | "qwen3.5:9b" | None, "reason", "accelerator", "memory_gb"}`

**Probe order**
1. **NVIDIA:** `nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits`. Convert MiB to GB (÷ 1024) and use the largest GPU.
   - ≥ 12 GB → 9B.
   - ≥ 6 GB → 4B.
   - < 6 GB → fall through to the system-RAM rule.
2. **macOS (all Macs):** read memory with `sysctl -n hw.memsize`. `os.sysconf('SC_PHYS_PAGES')` does not work on macOS.
   - Apple Silicon (`platform.machine() == "arm64"`): ≥ 16 GB → 9B; ≥ 8 GB → 4B; < 8 GB → `None`.
   - Intel Mac: the CPU rule below.
3. **Other systems:** read system RAM.
   - Linux: `os.sysconf('SC_PHYS_PAGES') * os.sysconf('SC_PAGE_SIZE')`.
   - Windows: `GlobalMemoryStatusEx` through `ctypes`.

**CPU rule:** ≥ 8 GB → 4B, with the reason "no supported GPU: it runs on the CPU and is slow". Less than 8 GB → `None` ("demo only").

**Failure handling:** every probe has a short timeout and falls through on any failure. `recommend()` never raises.

**`fits_gpu(model, host)`**
1. Send a 1-token request (`num_predict` 1, `num_ctx` 65536), with a cold-load timeout of 300 s.
2. Read `/api/ps` and find the entry whose `name` or `model` equals `model`, or `model + ":latest"`.
3. It fits only if that entry exists, `size > 0`, and `size_vram == size`. A missing or zero-size entry counts as "unknown", not "fits".

`install.py` uses it only after a pull, and skips it on CPU-only machines. If 9B doesn't fit, it offers 4B.

**Index:** add `harness/hardware.py` to `harness/README.md`.

**Tests** (unit tests with faked commands):
- the thresholds;
- the Apple Silicon path, the Intel Mac path (sysctl RAM goes to the CPU rule) and the `< 8 GB` path;
- Linux and Windows RAM;
- falling through when probes fail, and never raising;
- `fits_gpu` with a missing entry, a zero size, a `:latest` name match, and a partial VRAM fit.

## Step 6: one default model everywhere

### `harness/config.py` (stdlib only)

**`load_env(path)`**
- Parses `KEY=VALUE` lines, comments, an optional `export ` prefix and matching quotes.
- Does not override variables that are already set.

**`write_env(path, updates, remove=())`**
- **Locking.** An in-process `threading.Lock`, plus an OS advisory lock on a sibling file `.env.lock`:
  - `fcntl.flock(LOCK_EX)` on POSIX;
  - `msvcrt.locking(LK_LOCK, 1)` on Windows.
  - The OS releases the lock when the process exits, even after a crash or `SIGKILL`, so a stale lock can never block `.env` writes. The lock file itself is harmless if left behind, and it is git-ignored (Step 3).
  - The lock covers read-modify-write, so `install.py` and the server cannot lose each other's updates.
- Reads the file and keeps unrelated lines and comments unchanged.
- Quotes values so they read back identically. Keys are rejected if they contain whitespace or control characters.
- Writes a temporary file with mode 0600, fsyncs it, then `os.replace`. On Windows it relies on the user-profile ACL.

**`ollama_host()`**
- Normalises `OLLAMA_HOST`: adds a default scheme and port, maps `0.0.0.0` to `127.0.0.1`, and strips trailing slashes.
- Replaces the separate copies in `server.py:280, 372` and `matters.py:622`. `hardware.py` and `install.py` use it too.

**`local_model()`**
- Returns `LOCALMEMO_MODEL`, else the cached `hardware.recommend()["model"]`, else `qwen3.5:4b`.

**Tests:**
- `load_env` parsing;
- `write_env` keeping other lines, quoted values reading back identically, and mode 0600;
- two threads, and two processes, writing at once without losing an update;
- a lock held by a process that is then killed does not block the next write;
- `ollama_host()` with and without a scheme, port, trailing slash, and `0.0.0.0`.

### Wiring

- `app/server.py` calls `load_env` **before** importing harness modules.
- In `harness/matters.py`, `ollama_names_model()` and `run_prepare()` (`:617, 766`) get default arguments of `None`. They resolve `SAVANT_NAMES_MODEL or config.local_model()` at call time, so `matter_hash()` and the loaded model always match. `DEFAULT_NAMES_MODEL` is removed as an import-time binding.
- `harness/build_map.py` and `map_private_test.py` also call `load_env`, so the docs can drop `set -a`.

### Frontend settings

**`settings.ts`**
- Bump the storage version and migrate:
  - drop `defaultReader`;
  - set `localModel` to `""` ("use the server's default") unless the user explicitly picked a model.
- Old installs stored `"qwen3.5:4b"` automatically, so the migration treats a stored `"qwen3.5:4b"` with no `localModelExplicit` flag as `""`. `localModelExplicit` is set only when the user picks a model in Settings.
- `AskChatView` leaves out `model` when it is empty.

**`SettingsView.tsx`**
- The model `<select>` gets a first option: "Recommended (server default: <default_model>)".
- It is `disabled={!ollamaOnline || localModels.length === 0}`.
- `ollamaOnline` comes from `env.ollama === "running"`, replacing `localModels.length > 0` at `:117`.

**`ChatSidebar.tsx:86`**
- Replace `m.startsWith('qwen3.5')` with `env.ollama === "running"` plus a check that the active model (explicit, or `env.default_model`) is in `env.local_models`.

### `environment()` schema

```
{default_model: str,
 recommendation: {model, reason, accelerator, memory_gb},   # cached per process
 ollama: "running" | "not_running",
 local_models: [str],
 documents: {ready: bool, missing: [str]},
 savant: bool,
 active_pull_job: str | null,
 ...existing fields minus claude_cli}
```

## Step 7: `install.py` (repo root, stdlib only)

It is named `install.py` so packaging tools don't treat it as a setuptools `setup.py`.

1. **Python version.** Check against the minimum from Step 0. If it's too old, print the python.org link and exit 1.
2. **Virtual environment.**
   - If `.venv` exists, check its Python version. If it is below the minimum, say so and offer to recreate it; the default is No, and `--check` only reports.
   - Create it with `venv.EnvBuilder(with_pip=True)`.
   - If that fails because `ensurepip` is missing (Debian/Ubuntu without `python3-venv`), catch the error. Remove the half-made `.venv`, print the official fix for that distro (`sudo apt install python3-venv`, or `python3.X-venv`), say "run install.py again afterwards", and exit 1. No traceback.
   - Install `requirements.txt` with `[venv_python, "-m", "pip", "install", ...]`. `venv_python` is `.venv/Scripts/python.exe` on Windows and `.venv/bin/python` elsewhere.
   - Ask before installing `requirements-dictation.txt` (with `--only-binary=:all:`), and before running `scripts/install_dictation.py`, which has its own consent.
3. **Ollama.**
   - Check `config.ollama_host()` + `/api/version`.
   - If it's unreachable and `which ollama` finds nothing: print the official instruction for the OS (the download page on macOS and Windows; on Linux, the `install.sh` one-liner, noting that it asks for sudo). Then exit 1 with "run install.py again afterwards".
   - If Ollama is installed but not running, say how to start it.
4. **Model.**
   - Show `recommend()` and its reason.
   - The prompt shows both sizes: "Pull qwen3.5:9b (6.6 GB)? [Y/n/4b]", with the 4B size taken from the same table that is verified in Step 0. Other models are not offered.
   - If the recommendation is `None`, say "demo only" and offer 4B anyway; the default is No.
   - Skip the pull if the model is already present.
   - Pull with `/api/pull`, with a per-read socket timeout. Show progress, and stop on an NDJSON `error`.
   - Then run `fits_gpu`.
5. **Save the model.** Write `LOCALMEMO_MODEL` to `.env` only if a model is present after step 4. If the user declined, or nothing was pulled, leave it unset.
6. **Savant key.**
   - Explain that it's needed only to map your own client documents, and that public law works without it.
   - If `SUBQ_API_KEY` is already in `.env`, say "a key is already saved; Enter keeps it". Enter never deletes it.
   - Read the key with `getpass`. Reject whitespace and control characters.
7. **Write `.env`** with `config.write_env`.
8. **Finish.** Print how to start the server, and the URL.

**Re-running:** each step skips what's already done.

**`--check`** (also used for any run without a terminal):
- It only reads. It creates and downloads nothing.
- It reports every missing item, including a `.venv` that is too old.
- It exits non-zero if something required is missing. A missing Savant key is never "required".

**`tests/test_install.py`**
- Uses mocked `urllib`, `subprocess`, `venv`, `input`, `getpass` and `isatty`.
- Covers:
  - the version gate, and the `.venv` version on re-run;
  - the venv path on each OS, and a missing `ensurepip` (clean message, no `.venv` left behind);
  - consent declined (no pull and no `LOCALMEMO_MODEL` written);
  - `--check` making no changes;
  - `.env` keeping other lines, quoted values reading back identically, and mode 0600;
  - Enter keeping an existing key;
  - the model-`None` branch;
  - an NDJSON error;
  - the prompt showing both sizes.

## Step 8: setup checklist in the app

### `POST /api/setup/pull {model}`

- Uses `_read_json_body()`.
- Allowlist: `qwen3.5:4b` and `qwen3.5:9b`. Anything else gets 400.
- One pull at a time: 409 with the active job ID if one is running.
- Returns 202 `{job}`. The job ID is also exposed as `environment().active_pull_job`, so Settings can reconnect to `GET /api/jobs/<id>/events` after the user navigates away and back.
- `/api/pull` uses a per-read socket timeout. An NDJSON `error` line, or a timeout, ends the job as failed. The lock is released in `finally`.
- On completion the frontend invalidates the `['env']` query.

### `/api/setup/key`

**`POST /api/setup/key {key}`**
- Uses `_read_json_body()`.
- Rejects whitespace and control characters (400).
- Writes with `config.write_env`, which holds the shared lock, sets `os.environ`, and returns `{savant: true}`.

**`DELETE /api/setup/key`**
- Removes the key from `.env` and from `os.environ`, and returns `{savant: false}`.

The key never appears in a response or a log.

### Setup card

**Placement:** at the top of `SettingsView.tsx`.

**Links to it:**
- `LaunchScreen.tsx` gets an `onSetup` prop, wired in `App.tsx` to open Settings. It shows "Set up live research".
- The Ask view links to it when something **required** is missing: Ollama not running, the model missing, or the documents missing. A missing Savant key never blocks the Ask view and never triggers this prompt.

**Rows:**
- Ollama: its status, and the official download link.
- Local model: the recommendation and reason, and a Pull button showing the size and progress.
- Public documents: present or missing, using `documents.missing`.
- Savant key: labelled "optional: only for mapping your own client documents".

**Demo scope:** hidden, so the demo stays read-only.

### Tests

- **Row states:** the logic lives in a pure, zero-import TS module (`setupRows.ts`), tested with `node --test`. It includes "Savant missing is not a blocker".
- **Python route tests:**
  - the allowlist;
  - 409 when a pull is running, and `active_pull_job` being set and then cleared;
  - an NDJSON error ending the job;
  - the key never echoed in any response;
  - `.env` mode 0600;
  - `os.environ` cleared on delete.

## Step 9: README rewrite

1. **Opening:** the title, a one-line pitch, and a **video placeholder**. The placeholder is an HTML comment saying where the GitHub-uploaded MP4 URL goes, so `test_markdown_links_resolve` finds no broken link.
2. **Why LocalMemo:** reliability, privacy and context size. The "directions for a child" analogy explains why the output is quoted provisions, not conclusions.
3. **How it works:**
   - Savant maps the documents once; that is the only cloud call.
   - Then the user chats with the local model: the memo, follow-ups (name a provision or put a term in quotes to fetch it; ask anything else to research it), and the Copy button.
   - Updated diagram: no reader box; "you, or any chat app you paste into".
   - Token sizes as checked in Step 0.
4. **Is your data safe?**
   - Placeholders replace names.
   - The user reviews everything before it is sent.
   - Savant has zero data retention and a DPA.
   - Mapping is the only time data leaves the computer.
5. **Results:**
   - The simple version first, using figures checked in Step 0.
   - Then the existing table, keeping the metric tags and correcting the partial count.
   - State plainly that the readers were AI stand-ins for a lawyer, used to evaluate the memos, and link to `localmemo-eval`.
6. **Installation:**
   - Prerequisites: Python at or above the minimum, and Ollama. The Savant key is optional and only for client matters.
   - A table matching hardware to model.
   - Four steps: install Ollama, clone, run `python3 install.py`, start the server.
   - Then "try the demo with nothing installed", and troubleshooting, including the Debian `python3-venv` case.
7. **Coming next:** questions over your own client matters (mapped on the first question, re-mapped when files change).
8. **Reference:**
   - The worked example.
   - The repository map: add `install.py`, `harness/hardware.py`, `harness/config.py`, `harness/chat.py` and `documents/.extracted/`; drop the moved modules and `app/static/`.
   - Credits.

**`app/README.md` and `docs/RESEARCH.md`:** drop the `set -a`, ffmpeg and reader instructions, and link to the sister repo.

## Verification

**Automated tests**
- The full Python suite on the chosen minimum Python and on 3.14, in Docker.
- The suite also runs once in a venv **without** `requirements-dictation.txt`, to confirm the server and the dictation module import cleanly with no `av`.
- The sister repo's tests, run in its own folder.
- Frontend: `node --test app/web/tests/*.test.mjs`, then `pnpm build`.
- Confirm the rebuilt `app/web/dist/` is committed with no other changes.

**Fresh clone of the branch, in the scratchpad**
1. `install.py --check` creates nothing and reports correctly.
2. Create the venv and start the server on another port.
3. Check each of these:
   - `/api/env` matches the Step 6 schema;
   - a demo item, still showing its "Evaluation reader" rounds and its non-zero `sent_total`;
   - a citation click;
   - one live 4B question;
   - one follow-up that names a subsection, e.g. `52.204-25(d)` (fetch, and the slice is correct);
   - one quoted-term follow-up (fetch);
   - one free-text follow-up (research);
   - a reload while a follow-up is running reconnects to it;
   - a follow-up POST aimed at a demo run returns 403.
4. Confirm nothing was sent off the machine (the trace and the network log), and that every badge on the chat run reads "0 characters sent".

**Dictation**
- Chromium with a fake audio device records webm through the app.
- Transcription works with `ffmpeg` removed from `PATH`.

**Screenshots (Playwright)**
- the chat with a fetch follow-up and a research follow-up;
- the Copy button and the copied text;
- the Inspector showing 0 characters sent;
- the Setup card in each state: Ollama down, model missing, pulling (leave Settings, come back, progress resumes), and ready; the key absent and present.

The key appears in no response body and no log.

**Docs check:** `tests/test_public_docs.py` passes: links, metrics, hygiene and the harness index.
