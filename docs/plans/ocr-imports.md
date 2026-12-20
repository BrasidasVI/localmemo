# Plan: read image-only PDFs and images with optional local OCR

## Context

Case files are added to a matter by `matters.add_file()` (`harness/matters.py`), which calls `extract_text()` before anything is written. PDFs are read with pypdf, which only returns a PDF's text layer. A PDF with no text layer is refused with `422 "no extractable text (scanned PDF? OCR is not supported)"`. Image files are refused with 415.

The owner hit this with real files. They had printed documents with Windows' "Microsoft: Print To PDF". Four of those PDFs (12 pages in all) have **no font resources on any page**: each page is one or more embedded images, and pypdf extracts 0 characters. Two other PDFs, from Docusign, have a normal text layer and import fine.

Claude and other chat apps can read these files because they give page images to a large vision model. LocalMemo cannot do that. Its output is verbatim quotes checked against the source text, so the source text must be read once, faithfully, when the file comes in. E-discovery and document-management tools handle scanned files the same way.

**Spike, already done.** RapidOCR 3.10.1 (onnxruntime 1.32.0, PP-OCRv6 small models) was run on one of the owner's failing PDFs on the dev machine (Linux x86_64, CPU only, Python 3.14). Pages were rendered at 300 DPI with pypdfium2. Results:
- 4–6 s per page;
- correct reading order;
- every line had a confidence of 0.91 or higher.

The detection, classification and recognition models are **bundled in the `rapidocr` wheel** (`rapidocr/models/*.onnx`, about 33 MB), so OCR ran without downloading anything. With its dependencies, the OCR extra takes about 400 MB in a fresh venv. Most of that is opencv-python-headless, shapely, onnxruntime and numpy; numpy and onnxruntime are shared with dictation.

**Decisions already made with the owner (final):**
1. Engine: **RapidOCR**, not Tesseract and not the local Qwen model.
   - Tesseract is a system binary that needs `apt`, `brew` or `winget`, so the app cannot install it from a web page. RapidOCR installs with pip into `.venv`.
   - A vision LLM can produce plausible but invented text, which would become the "source" that quotes are checked against.
2. OCR is an **optional** extra, offered in `install.py` and installable later from the app's Settings.
3. While OCR is off, an image-only file is refused with a message that says why and links straight to the OCR section of Settings.
4. These image files are accepted: `.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff` (multi-page) and `.webp`.
5. Mixed PDFs are handled **page by page**: text-layer pages keep pypdf's text, and only the image pages are OCR'd.
6. The local Qwen model is used only as a **checker** after OCR. It flags lines that look garbled and never edits the text.
7. OCR runs as a **background job** with page progress. Text PDFs and other formats still import immediately, as today.
8. Out of scope:
   - `harness/fetch.py` (URL fetching) keeps refusing scanned PDFs;
   - English only;
   - no change to toast duration (another session owns that).

**Rollout.** Work happens on branch `feature/ocr-imports` from `main` (d852830). Nothing is pushed or merged without the owner's say-so. `app/server.py` stays standard-library only and listens on 127.0.0.1 only. OCR packages (rapidocr, pypdfium2, numpy, Pillow, onnxruntime) are imported lazily, only inside `harness/ocr.py`. The base `requirements.txt` gains nothing.

## Pre-implementation verification (do this first)

Stop and report if any check fails.

1. `git status` is clean on `feature/ocr-imports`, and HEAD is d852830.
2. Baseline:
   - `.venv/bin/python -m unittest discover -s tests` runs 365 tests, OK (1 skipped);
   - `cd app/web && pnpm install --frozen-lockfile && pnpm build` succeeds (`app/web/pnpm-lock.yaml`; `app/server.py:678` names pnpm);
   - `app/web/dist/` is tracked by git, so a rebuild is part of the diff.
3. `harness/matters.py`:
   - `add_file` returns the 3-tuple `(file, matter, duplicate)`;
   - `extract_text` joins PDF pages with `"\n"` (line 412). Note exactly which normalisation it applies, because it is factored out below;
   - `ACTIVE`, `lock`, `_locks`, `_refuse_if_active`, `to_wire`, `EXTENSIONS`, `file_ext` and `remove_file` exist and work as described;
   - `recover_stale() -> int` (line 332) returns the count of stale mapping matters it reset. `tests/test_matters.py:190-192` asserts that count, and `app/server.py:1042-1044` prints it;
   - `delete(mid)` (322–329) checks only `ACTIVE`, removes the directory and pops `_locks[mid]`;
   - `ollama_names_model()` resolves `SAVANT_NAMES_MODEL`, then `config.local_model()`;
   - matter ids come from a random generator and are never reused.
4. `harness/run_branches.py`:
   - the signature is `Model.chat(self, system: str, user: str, json_mode: bool, max_tokens: int, think: bool = False, timeout: float = 1800, temperature: float = 0.0) -> str` (354–362), and `json_mode` sets Ollama `format="json"`;
   - `strip_json()` returns `{}` for anything that is not a JSON object (72–82);
   - `harness/name_classify.py:72` is the reference call;
   - tests fake the model with a `.chat()` class like `FakeNames` (`tests/test_matters.py:30-45`). `harness/fake_model.py` (SubQ Responses fake) is not used here.
5. `app/server.py`:
   - `_post_files` (905–918) takes **one file per request** and checks `ACTIVE` before reading the body, then reads up to 50 MB;
   - `_post_files` returns 201 `CREATED` for a new file and 200 `OK` for a duplicate (`tests/test_matters.py:745`), with body `{"duplicate", "file", "matter"}`;
   - `MatterError` extras are already serialised into the error JSON (846–850, 970–973);
   - the `start_pull` / `/api/setup/pull` job pattern emits SSE `progress` / `done` / `error`;
   - the active pull job is reported as `active_pull_job` by `GET /api/env` (`environment()` at line 648);
   - `_post_map` drains an optional small body (926–930);
   - `do_GET` (696–740) serves only JSON and indexed text, with no raw-file route.
6. Web app:
   - `useMattersStore` (`app/web/src/lib/matters.ts:242-312`) follows mapping over SSE;
   - `api()`, `addFiles()` and `reportUploads()` (166–180, 207–218, 338–357) drop extra error fields and treat every 2xx as extracted;
   - `addFiles()` is called from `MatterDetailView.tsx:107` and `App.tsx:346` (MatterDialog);
   - the map button reads "Redact and review", "Re-map" or "Retry" (`MatterDetailView.tsx:457-460`), and `busy` (line 96) also disables uploads and removals;
   - `accept=` attributes are in `MatterDialog.tsx`, `MatterDetailView.tsx` and `AskChatView.tsx:314`, and `MatterDialog.tsx:161` lists the formats in text;
   - `SettingsView.tsx:161,455` hides setup and dictation controls when `scope === "demo"`;
   - the `#settings` hash route is in `app/web/src/lib/hash-route.ts`;
   - `JobEvent` (`app/web/src/lib/types.ts:144`) uses `done` and `error`.
7. `install.py`:
   - lines 24–28 add `ROOT / "harness"` to `sys.path` and import the stdlib-only `config` and `hardware` modules (`harness/` has no `__init__.py`);
   - `environment()` (194–205) returns early on `self.check` (line 196) and when `not self.dictation_supported()` (line 204).
8. `tests/test_setup.py:249-261`: the fake subprocess answers any argv containing `-c` with `"3 14\n"`, and prompts not containing "dictation" pop scripted answers.
9. **Wheel coverage.** For every package and pin in the resolved `requirements-ocr.txt`, check every Python version (3.12, 3.13, 3.14) on every platform tuple in `DICTATION_PLATFORMS`. A binary wheel must exist on PyPI for each combination. Check with `pip download --only-binary=:all: --no-deps --python-version X --platform <tag> -d <tmpdir>`, and record the result in the PR description.
   - `OCR_PLATFORMS` is the subset where every package has wheels (for example, win32/arm64 drops out if opencv-python-headless or pyclipper lack wheels there).
   - If that subset differs from `DICTATION_PLATFORMS`, report it to the owner before going on: it is a scope change.
   - **Result (checked against PyPI):** every pin has wheels for Python 3.12–3.14 on every platform except **win32/arm64**: no pyclipper release has ever shipped a Windows-ARM wheel. The owner accepted the gap, so `OCR_PLATFORMS` = `DICTATION_PLATFORMS` minus `("win32", "arm64")`.

## Design

### 1. `requirements-ocr.txt` (new)

Pinned and installed with `--only-binary=:all:`, like dictation. It includes:
- `rapidocr==3.10.1`
- `pypdfium2==5.15.2`
- `onnxruntime==1.32.0`, the same pin as dictation
- `Pillow`
- every transitive dependency, pinned: opencv-python-headless, shapely, pyclipper, omegaconf, colorlog, and requests with its dependencies

Where a package is also in `requirements-dictation.txt` (numpy, protobuf, flatbuffers, packaging, PyYAML, tqdm), use **the same version**, so the two extras never fight. Resolve the final pin set in a fresh venv. Then check that `pip install -r requirements-dictation.txt -r requirements-ocr.txt` succeeds and `pip check` is clean.

### 2. Platforms: one shared definition

Create a new module, `harness/platforms.py`. It uses only the standard library and imports nothing from the project. It defines:
- `DICTATION_PLATFORMS`, moved here unchanged;
- `OCR_PLATFORMS`, as verified in pre-check 9;
- `current_platform()`.

`install.py` already puts `harness/` on `sys.path` and imports `config` and `hardware` directly. It now also runs `import platforms` and uses `platforms.DICTATION_PLATFORMS` / `platforms.OCR_PLATFORMS`. `harness/ocr.py` imports it the same way (`import platforms`). Existing references to `install.DICTATION_PLATFORMS` keep working through a re-export in `install.py`.

### 3. `harness/ocr.py` (new)

At module level, only the standard library, `platforms` and pypdf are imported. pypdf is a base dependency, so page classification works with OCR off. rapidocr, pypdfium2, numpy and Pillow are imported only inside the functions that need them.

**`status() -> dict`**

Returns `{"available": bool, "reason": str | None, "platform_supported": bool}`. OCR is available when:
- the platform is in `OCR_PLATFORMS`;
- `importlib.util.find_spec` finds `rapidocr`, `pypdfium2`, `PIL` and `onnxruntime`;
- the bundled det, cls and rec `.onnx` files exist under rapidocr's package directory (located from `find_spec`'s origin, without importing it).

**Nothing is cached.** `find_spec` and `Path.is_file()` are sub-millisecond, so every call re-evaluates. This also means tests that patch the platform or model paths always see their patch. `status()` never imports the heavy packages.

**Offline guarantee.** The engine is built with explicit paths to the bundled model files. If any file is missing, the engine refuses to build. RapidOCR's own download code must never run during an import. A test asserts this by patching the downloader to raise.

**`class Engine`**
- One process-wide instance, built lazily and guarded by a lock. One OCR runs at a time, so a laptop stays usable.
- rapidocr's logger is set to WARNING.
- If the build fails on import, the file fails with "OCR could not start: <reason>. Restart LocalMemo; if that does not help, turn OCR on again in Settings."

**`ocr_image(np_image) -> list[Line]`**
- `Line = (text, score, box)`.
- Boxes are joined into lines in reading order: sort by top, merge boxes whose vertical centres overlap, then sort left to right.
- The output is one text line per visual line. A blank line marks a paragraph break where the vertical gap exceeds 1.5× the median line height.

**`pdf_pages(data) -> list[PageInfo]`** (pypdf only)

For each page it returns pypdf's text, normalised with the shared helper (§4), plus `has_image` and `needs_ocr`.
- `has_image` comes from a **recursive** walk of `/Resources /XObject`. The walk descends into `/Form` XObjects and stops at cycles by tracking visited indirect-object ids. Print-to-PDF often nests images inside Form XObjects.
- `needs_ocr` is true in either of two cases:
  - `has_image` is true and the text has fewer than 200 non-whitespace characters (owner decision after review: scanned exhibits often carry a 30–80 character e-filing header or Bates stamp, and OCR of the rendered page reads the stamp too);
  - the broken-font case: among the text's **non-whitespace** characters, more than 30% are U+FFFD, private-use (category `Co`) or control characters (category `Cc`). `\n`, `\r` and `\t` are whitespace and so never counted.

**`render_pdf_page(data, index, dpi=300) -> np.ndarray`** uses pypdfium2.

**`probe_image(data, ext) -> int`** (frame count) and **`load_image_frames(data, ext) -> Iterator[np.ndarray]`** use Pillow:
- multi-frame TIFF is read with `ImageSequence`;
- `Image.MAX_IMAGE_PIXELS` stays at Pillow's default (the decompression-bomb guard). `DecompressionBombWarning` and `DecompressionBombError` are both treated as errors;
- frames are converted to RGB, with EXIF orientation applied;
- a frame with any side longer than 12,000 px is downscaled proportionally before OCR.

**Limits.**
- `MAX_OCR_PAGES = 300` pages or frames per file.
- Lines with `score < 0.85` are flagged `"low_confidence"`.

**Self-test words.** `SELFTEST_WORDS` holds the words the self-test must find (§9).

### 4. Import flow (`harness/matters.py`)

`EXTENSIONS` gains the image types. `tests/test_matters.py:244` currently expects `file_ext("photo.jpg")` to raise 415. Change it to a still-unsupported extension, such as `.exe`.

**Shared normalisation.** The normalisation inside `extract_text()` is factored out into `_normalise_text(str) -> str`. The PDF path still joins pages with `"\n"` and then calls `_normalise_text`. Output for every existing input stays byte-identical, and a test checks this on fixtures.

**`classify(data, ext)`** returns `("text", text)` or `("needs_ocr", plan)`.
- **PDFs:**
  - encrypted, corrupt or 0-page PDFs still raise 422 exactly as today;
  - if no page needs OCR, it returns the text, the same as today's `extract_text`. Docusign PDFs take this path and are unchanged;
  - otherwise the plan lists, per page, `{index, method: "text"|"ocr", text}`;
  - a PDF where no page has text and no page has an image (a blank PDF) keeps today's 422 "no extractable text".
- **Images** always need OCR.
- **Every other format** is unchanged.

**`add_file()`** keeps its 3-tuple return `(file, matter, duplicate)`. Nothing is written until every check below has passed:
1. The existing extension, size and readability checks, and duplicate detection by sha256. Duplicates are handled as today.
2. `classify()`. The existing 422s stay synchronous.
3. If the file needs OCR and `ocr.status()["available"]` is false, raise `MatterError(422, <message>, code="ocr_required", ocr=<status>)`. Messages:
   - PDF: "This PDF has no readable text: its pages are images (it was scanned, or printed to PDF as pictures). Turn on OCR in Settings to read it."
   - Image: "Images need OCR to be read. Turn on OCR in Settings to read it."
   - Unsupported platform: "OCR is not available on this kind of computer (<reason>), so scanned or image-only files can't be read."
4. If the file needs OCR and OCR is available, run these synchronous checks, each a 422:
   - more than `MAX_OCR_PAGES` OCR pages or frames: "This file has N pages to read; the limit is 300. Split it and add the parts.";
   - an image that Pillow cannot open, has 0 frames, or trips the bomb guard (checked with `probe_image`): "This image could not be read."
5. If the file needs OCR, write the raw file and add the file entry with:
   - `text_status: "reading"`;
   - `ocr: {"pages": [indices needing OCR], "done": 0, "total": n, "check": "pending"}`;
   - `chars: 0`.

   Save, and return `(file, matter, False)`.

A file is **queued** when `not duplicate and file.get("text_status") == "reading"`.

**OCR worker.**
- There is one worker thread per matter, kept in a new `OCR_ACTIVE: dict[mid, Thread]`, with a `_ocr_cancel: dict[mid, threading.Event]` beside it.
- The worker does **not** use `ACTIVE`, so uploads, removals and edits stay allowed while it runs.
- `ensure_ocr_worker(mid)` does two things under `lock(mid)`:
  - it creates the cancel event, unless one already exists and is set (the matter is being deleted);
  - it starts a worker, unless one is already alive.
- The worker re-reads the matter's `reading` files each time round its loop, so a new upload is picked up.

For each `reading` file, in upload order:
1. Load the raw bytes. Text pages keep the plan's pypdf text, and OCR pages get OCR text.
2. After each page, take `lock(mid)` and call `_ocr_still_wanted(mid, fid)`. It returns false if the cancel event is set, `matter.json` is gone, or the file entry is gone.
   - If it returns false, stop this file, or the whole worker if the matter is gone, **without writing anything**.
   - Otherwise update `ocr.done` and save.
3. Assemble the pages' text in page order, joined with `"\n"`, and run `_normalise_text`. This matches `extract_text`; there is no form feed.
4. If the normalised text is empty, set `text_status: "failed"` and `text_error: "No text could be recognised in this file."`.
5. Otherwise, under `lock(mid)` and after re-checking `_ocr_still_wanted`:
   - write `text/{fid}.txt` and `ocr/{fid}.json`;
   - set `text_status: "ready"`, `chars`, `ocr.engine` (`"rapidocr 3.10.1 PP-OCRv6_small"`) and `ocr.low_confidence` (a count);
   - save.

**Writes and failures.**
- The writers create only `text/` and `ocr/` inside an existing matter directory, with `mkdir(exist_ok=True)` and **no `parents=True`**. A deleted matter can never be recreated.
- Any other exception sets `text_status: "failed"` and `text_error`, under the lock and after the same existence check. The user can remove the file and add it again.

**Worker exit.** When nothing is left, the worker takes the lock and removes itself from `OCR_ACTIVE` and its entry from `_ocr_cancel`.

**`ocr/{fid}.json` schema** (0-based indices internally):
`{"engine", "pages": [{"page_index": 0, "method": "text"|"ocr", "lines": [{"line_index": 0, "text", "score", "flags": []}]}]}`

For text pages, `lines` is empty (their text is pypdf's). User-facing APIs convert to 1-based (§6).

**Qwen check stage.** Once no `reading` files remain, the worker runs the check (§5) on each `ready` file with `ocr.check == "pending"`. Before each chunk:
- if any file has become `reading`, it goes back to OCR first;
- if `mid in ACTIVE` (mapping is running), it sets `check: "skipped"` and `check_reason: "mapping started"` on the remaining pending files and stops. This avoids competing with mapping for Ollama.

**`delete(mid)`**, in this order:
1. Take `lock(mid)`.
2. Call `_refuse_if_active(mid)`, as today. It may raise 409. In that case nothing is changed and no cancel flag is set.
3. Set the matter's cancel event in `_ocr_cancel`, creating it if needed.
4. Remove the directory, then release the lock.
5. Pop `_locks[mid]`.

If no OCR worker is alive for the matter, also pop `_ocr_cancel[mid]` while still holding the lock. Otherwise the worker removes it when it exits.

The worker holds the same lock object it was given, so its next existence check fails and it exits without writing. Delete does not wait for it: a page in progress finishes in the background (at most about 6 s) and is discarded. Matter ids are never reused (pre-check 3).

**`remove_file(mid, fid)`**
- It also deletes `ocr/{fid}.json`.
- It runs under the lock, so the worker's next check sees the entry gone.
- Removing a `reading` file while the worker runs is allowed.

**Map and ask guards**
- `begin_map` refuses with 409 "a file is still being read (OCR); wait for it to finish" while any file is `reading`.
- A `failed` file blocks mapping with 400 "remove the file that could not be read first".
- `askable()` and corpus building require every file to be `ready`, and skip nothing silently.
- Files with no `text_status` (every existing matter) count as `ready`.
- The Qwen check never blocks mapping.
- `matter_hash` and `PIPELINE_VERSION` are unchanged. Existing files' text is unchanged, and image-only files could never be imported before.

**`recover_stale() -> int`** keeps its signature and return value: the count of stale mapping matters reset, as today. It also does three new things that do not change the count:
- a file left `reading` gets `ocr.done = 0` and stays queued;
- a `reading` file whose raw bytes are missing becomes `failed`;
- a `check: "pending"` stays pending.

**`pending_ocr_matters() -> list[str]`** (new) returns the ids of matters that have a `reading` file or a pending check. The server calls it at start-up, after `recover_stale()`.

**`to_wire`.** Each file gains:
- `textStatus` (`"ready" | "reading" | "failed"`);
- `textError`;
- `ocr`: `null`, or `{pagesOcr, pagesTotal, done, lowConfidence, flagged, check}`.

The matter gains `ocrActive`. It is true while any file is `reading`, or while a check is `pending` and a worker is alive.

### 5. Qwen check: flags only

**Model**
- The checker uses the main local model, `config.local_model()` (the `LOCALMEMO_MODEL` setting), through the existing `run_branches.Model` Ollama client. That is the "local Qwen model" of decision 6. The names model is not used, because it is tuned for name classification.
- The model comes from an injectable module hook, `matters.OCR_CHECK_MODEL_FACTORY: Callable[[], Model | None]`. The default returns `None` when Ollama or the model is not reachable.
- Tests replace the hook with a `.chat()` fake in the style of `FakeNames`. Nothing leaves the machine.

**Calls**
- Only lines from OCR pages are sent, as plain text (no images).
- Lines go in chunks of up to 60, numbered **1-based within the chunk** (`1: <text>`). Each chunk keeps a table mapping chunk number to `(page_index, line_index)`.
- Each chunk is one call, matching `harness/name_classify.py:72` and the `Model.chat` signature:
  `model.chat(CHECK_SYSTEM, chunk_text, json_mode=True, max_tokens=600, think=False, timeout=120)`
  The reply is parsed with `strip_json()`.

**Prompts**
- `CHECK_SYSTEM` asks for misread words (wrong letters or digits inside a word, or one word wrongly split), with examples. It says names, addresses, dates, numbers and codes are not errors, and it asks for `{"flagged": [{"n": line number, "word": "the misread word exactly as written"}]}`.
- `user` (`chunk_text`): the numbered lines.

**Changed during implementation (measured on the owner's scanned files).** The first prompt asked only for line numbers. On 353 lines that OCR had read correctly, the 4B model flagged 55, and 26 after rewording; a stricter wording gave 34. Most were names, email addresses and dates. Two changes:
1. The model must name the word it suspects.
2. A deterministic filter, `plausible_misread(line, word, counts)`, keeps a flag only if:
   - the word appears in the line and is not part of a web or email address, a number or a date;
   - it then mixes letters with digits or `!`/`|` ("Supp1ier"), or contains a space ("pay ment") — kept;
   - otherwise it is dropped if it is capitalised (most likely a name), appears two or more times in the file (a misreading is rarely repeated exactly), or is the first word of its line (a sentence carried over from the previous line).

Result, three runs: 2 of 353 correct lines flagged (one of them a real typo in the source, "recieved"), and 20 of 20 planted misreadings caught. The known cost is that a misread lowercase word at the start of a line is not flagged.

**Output**
- Items in `flagged` with an integer `n` from 1 to the chunk size whose `word` passes `plausible_misread` are mapped back and get the flag `"model_check"` and `"suspect": word` in `ocr/{fid}.json`.
- Everything else is ignored: a missing key, a non-list value, numbers out of range, non-integers, items that are not objects, and a bare top-level list (which `strip_json` turns into `{}`).
- `ocr.flagged` counts the union of low-confidence and model-check flags.
- **The text is never changed.** `text/{fid}.txt` is not touched by the check.

**Outcomes**
- The factory is tried again after 3 s and 10 s (Ollama can be slow to answer while it loads a model; an import was seen skipped this way while the model was running). If it still returns `None`, the result is `check: "skipped"` with `check_reason: "local model not running"`.
- If a chunk times out or errors, that chunk is skipped, and its lines keep only their confidence flags.
- When every chunk has been attempted, the result is `check: "done"`.
- Sidecar writes use the same lock and existence check as §4.

### 6. Server (`app/server.py`, standard library only)

**`_post_files`** (one file per request, as today)

Before reading the body:
- if the extension is an image type and `ocr.status()["available"]` is false, reply 422 `ocr_required` straight away, with `Connection: close` and the body left unread;
- PDFs can only be judged after reading, so they go through `add_file` as normal.

Status codes keep today's contract and add one case:
- **200 `OK`** if `duplicate`;
- **202 `ACCEPTED`** if the file is queued (`not duplicate and f.get("text_status") == "reading"`). The server then calls `matters.ensure_ocr_worker(mid)`;
- **201 `CREATED`** otherwise.

The body is `{"duplicate", "file", "matter"}` as today, with `file` now including `textStatus`. `MatterError` extras (`code`, `ocr`) are already serialised (pre-check 5), so only a test is added.

**`GET /api/matters/<mid>/files/<fid>/ocr`**
- Validates `mid` and `fid` with the existing `MATTER_ID` / `FILE_ID` patterns.
- Returns the flagged lines from `ocr/{fid}.json` as `[{page, line, text, score, flags, suspect}]`, with `page` and `line` **1-based**.
- Returns 404 if there is no sidecar.

**`GET /api/matters/<mid>/files/<fid>/raw`** (new, for "Open original")
- Validates `mid` and `fid` with `MATTER_ID` / `FILE_ID`. The path is built only from the stored file entry, never from client input. The existing Host/Origin guards apply.
- Strict allowlist: `.pdf`, `.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`, `.webp`. Everything else returns 404, explicitly including `.svg`, `.html`, `.xml`, `.md`, `.txt` and `.docx`. No scriptable document is ever served.
- `Content-Type` comes from a fixed map keyed by extension. The upload's own type is never used.
- Every response gets `X-Content-Type-Options: nosniff` and `Cache-Control: no-store`.
- Content-Security-Policy depends on the type:
  - **PDF:** `default-src 'none'; img-src 'self'; object-src 'self'; style-src 'unsafe-inline'`. There is no `sandbox` directive, because it blocks Chromium's built-in PDF viewer.
  - **Raster images:** `sandbox; default-src 'none'; img-src 'self'`.
- Content-Disposition:
  - PDF, PNG, JPEG and WebP: `inline; filename="<ascii-sanitised name>"; filename*=UTF-8''<percent-encoded name>`;
  - TIFF: `attachment` with the same filename parameters, because most browsers cannot show TIFF inline.

**`GET /api/setup/ocr`** returns `{...ocr.status(), "active_job": <job id or null>}`. Settings uses `active_job` to reattach to a running install after a page reload. `GET /api/env` also gains `active_ocr_job`, mirroring `active_pull_job` there.

**`POST /api/setup/ocr`**
- Drains an optional small `Content-Length`, as `_post_map` does, and ignores it. The job takes no parameters from the client, and the requirement file is fixed.
- One install job at a time; a second request gets 409. An unsupported platform gets 400.
- Otherwise it starts a job with the `start_pull` job and SSE pattern. The job:
  1. runs `[sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--only-binary=:all:", "-r", ROOT/"requirements-ocr.txt"]`, streaming pip's output lines as `progress` events;
  2. if pip fails, emits `error` with the last lines of output;
  3. calls `importlib.invalidate_caches()` and `ocr.status()`, then runs the self-test in-process: OCR `app/ocr_selftest.png` and require `SELFTEST_WORDS`;
  4. if pip succeeded but the in-process self-test cannot import, runs `[sys.executable, "scripts/check_ocr.py", "--selftest"]` as a subprocess:
     - if it passes, emits `done` with `{"restartRequired": true}`, and the UI says "Restart LocalMemo to finish turning on OCR";
     - if it fails, emits `error`;
  5. otherwise, emits `done` with `{"restartRequired": false}`.
- Events are the standard `progress` / `done` / `error`, matching `JobEvent`.

**Start-up.** The server calls `recover_stale()` and prints its count as today. It then calls `matters.ensure_ocr_worker(mid)` for each id from `matters.pending_ocr_matters()`.

### 7. Web app

**Accepted formats**
- Add `.png,.jpg,.jpeg,.tif,.tiff,.webp` to the `accept=` lists in `MatterDialog.tsx`, `MatterDetailView.tsx` and `AskChatView.tsx:314`.
- Update the formats text in `MatterDialog.tsx:161`.

**Upload results (`lib/matters.ts`)**
- `api()` errors keep the server's `code` and `ocr` fields on the thrown error object.
- `UploadResult` gains `queued: boolean`. It is true on a 202 response or when `file.textStatus === "reading"`.
- `reportUploads()` handles three cases:
  - queued: toast "Reading <name> with OCR; this can take a few minutes.";
  - `ocr_required`: toast with the server's message and an action button, "Open OCR settings";
  - anything else: as today.

  Both call sites use it (`MatterDetailView.tsx:107` and `App.tsx:346`). Only the toast's text and action are added; its duration is left to the other session.
- **"Open OCR settings"** calls a small helper, `openOcrSettings()`, in `lib/hash-route.ts` or App state. The helper:
  1. clears `viewingMatterId`;
  2. sets the hash to `#settings`;
  3. sets a pending-scroll flag.

  After `SettingsView` mounts, it scrolls to `id="settings-ocr"` and clears the flag.

**Live progress.** In `useMattersStore`, set TanStack Query `refetchInterval: 1500` while any matter has `ocrActive`, and `false` otherwise. Mapping keeps its existing SSE.

**Settings: new OCR section** (`id="settings-ocr"`)
- Status: On, Off, or Not available on this computer (with the reason).
- When Off, a "Turn on OCR" button, with the note "about 400 MB of packages; nothing is sent anywhere after the download".
  - It starts the install job and shows the streamed progress.
  - After a reload, it reattaches to a running job via `active_job`.
- On `done`: "OCR is on. Add the files again that needed OCR." If `restartRequired` is true, it says to restart LocalMemo instead.
- On `error`: the message, and the button again.
- In demo scope (`scope === "demo"`), only the status line is shown, with no install button, matching the dictation controls.

**Matter file list**
- A `reading` file shows "Reading (OCR) page 3 of 12", from `done` and `pagesOcr`.
- A `ready` OCR file shows an "OCR" badge. Its tooltip says: "Text was recognised from page images. Quotes from this file come from that text, not the original."
- When `flagged > 0`, the badge reads "OCR · 4 lines to check". It opens a small dialog listing each flagged line from `/ocr` (page, text, confidence, reason), with an "Open original" link that opens `/raw` in a new tab.
- While `check` is `pending`, the badge shows "checking…".
- A `failed` file shows its error and a Remove action.

**Map button.** The existing map button ("Redact and review" / "Re-map" / "Retry") is disabled while any file is `reading` or `failed`, with the reason shown as helper text. OCR does **not** set `busy`, so uploading, removing and editing stay enabled.

**Build.** Rebuild `app/web/dist` with `pnpm build`.

### 8. `install.py`

**Refactor `environment()`.**
- Dictation and OCR become independent helpers, `_dictation_step()` and `_ocr_step()`. An unsupported dictation platform now returns only from the dictation helper, so OCR is never skipped because of it.
- `--check` no longer returns before OCR is reported.
- Platform sets come from `import platforms` (§2).

**`scripts/check_ocr.py`** (new; runs in the venv)
- `--status` prints `ocr.status()` as JSON.
- `--selftest` OCRs `app/ocr_selftest.png` and exits 0 if `SELFTEST_WORDS` are found.
- Exit codes are documented in the script.
- The installer runs this script and never uses `python -c`, so it does not collide with the `-c` interception in `tests/test_setup.py`.

**`_ocr_step()`** (interactive)
- **Platform not in `OCR_PLATFORMS`:** note "OCR (reading scanned or image-only PDFs and images): not available on this kind of computer."
- **Already available** (`check_ocr.py --status`): note "OCR: on".
- **Otherwise**, ask: "Install optional OCR, so LocalMemo can read scanned PDFs, PDFs printed as images, and image files? (about 400 MB of packages, no other downloads; you can also turn it on later in Settings) [y/N]".
  - **Yes:** run `_pip_ok(["--only-binary=:all:", "-r", "requirements-ocr.txt"])`, then `check_ocr.py --selftest`. A failure becomes a note and never aborts the installer.
  - **No:** note "OCR is off: scanned or image-only PDFs and images will not be imported. Turn it on any time in Settings, or run install.py again."

**`--check`.** When `.venv` is valid, it reports OCR as on, off or unavailable, as a note. OCR is optional, so it is never listed as missing.

**Tests and docs**
- In `tests/test_setup.py`, update the `make()` helper:
  - prompts containing "OCR" are answered from a separate scripted OCR answer, as dictation's are;
  - the subprocess fake recognises `check_ocr.py --status` and `--selftest`.
- Update the module docstring's step list.

### 9. Self-test image

`scripts/make_ocr_selftest.py` generates `app/ocr_selftest.png` deterministically:
- a fixed sentence at a fixed size;
- Pillow's bundled scalable default font (`ImageFont.load_default(size=…)`);
- 1600×400, black on white.

The PNG is committed. The expected words live in one place, `ocr.SELFTEST_WORDS`, and the script, server, `check_ocr.py` and tests all use it.

### 10. Docs and notices

- **`README.md`:** a short "Scanned and image-only files" note under Installation and in the data-safety section. It says:
  - OCR runs on this computer;
  - its models ship inside the package;
  - the Qwen check only flags lines;
  - "Open original" serves the file only to this computer.
- **`app/README.md` and `harness/README.md`:** list `ocr.py` and `platforms.py`. `tests/test_public_docs.py` checks that the harness README lists every module.
- **`THIRD_PARTY_NOTICES.md`:**
  - RapidOCR (Apache-2.0) and the PaddleOCR PP-OCR models (Apache-2.0);
  - pypdfium2 (Apache-2.0 / BSD-3-Clause) and PDFium (BSD-3-Clause);
  - OpenCV (Apache-2.0), Shapely (BSD-3-Clause), pyclipper (MIT; Clipper: Boost);
  - omegaconf (BSD-3-Clause) and Pillow (MIT-CMU).

  Check each licence against the installed package metadata.

## Tests

The suite must pass both **without** the OCR packages (CI and base install) and **with** them.
- Tests that need the real engine use `@unittest.skipUnless(ocr.status()["available"])`.
- `status()` is uncached, so patches in one test never leak into another.
- All fixtures are generated in the tests: text drawn with Pillow or pypdfium2 when available, or PDFs built with pypdf. Client files are never used.

1. **`tests/test_ocr.py`**
   - Line assembly from synthetic boxes: reading order, same-line merging, paragraph gaps.
   - `needs_ocr`, with these cases:
     - a no-font page with its image directly in `/XObject`;
     - a no-font page with its image nested in a Form XObject;
     - a self-referencing Form XObject (no hang);
     - broken-font text;
     - a normal text page of many short lines, which must not trigger it.
   - `status()`:
     - packages missing;
     - platform unsupported;
     - a model file missing, with no download attempted (the downloader is patched to raise);
     - `status()` does not import rapidocr (checked via `sys.modules`).
   - Image handling:
     - multi-frame TIFF iteration;
     - a 13,000 px image is downscaled to 12,000 px or less (needs Pillow);
     - the decompression-bomb guard leads to a 422.
   - `install.py` and `harness/ocr.py` share the same `platforms.OCR_PLATFORMS` object.
2. **`tests/test_matters.py`**
   - `_normalise_text` refactor: `extract_text` output is byte-identical on the existing fixtures.
   - The `.jpg` 415 test now uses `.exe`.
   - With OCR unavailable, a PDF and an image each get 422 `ocr_required`, with `code` and `ocr`, and nothing is written.
   - Encrypted, corrupt and blank PDFs still get today's 422, with OCR on or off.
   - With OCR available but a fake engine:
     - the page cap gives 422;
     - an unreadable image gives 422;
     - `add_file` still returns a 3-tuple, and the entry is `reading`;
     - the worker turns it `ready`, with the text joined by `"\n"` and the right sidecar indices.
   - Mixed PDF: text pages are byte-identical to pypdf's, and image pages are OCR'd.
   - Failure paths:
     - empty OCR gives `failed` with "No text could be recognised in this file.";
     - an engine exception gives `failed`.
   - Concurrency:
     - removing a file mid-OCR writes no `text/` or `ocr/` files;
     - **deleting the matter mid-OCR**: the worker exits, the directory is not recreated, there are no unhandled exceptions, and `_ocr_cancel` is cleaned up;
     - `delete` while `ACTIVE` gets 409 and sets no cancel flag;
     - a new upload is picked up by the running worker.
   - `begin_map` gives 409 while a file is reading and 400 while one has failed.
   - Recovery:
     - `recover_stale()` still returns an `int`, and the existing assertions at 190–192 are unchanged;
     - it resets `reading` files and turns missing raw files into `failed`;
     - `pending_ocr_matters()` lists matters with reading or pending-check files.
   - Existing files without `text_status` count as `ready`.
   - Wire fields.
3. **Qwen check** (an injected `.chat()` fake via `OCR_CHECK_MODEL_FACTORY`)
   - The fake records its arguments: `system` and `user` are separate strings, with `json_mode=True`, `max_tokens=600` and `timeout=120`.
   - Flags only: `text/{fid}.txt` is byte-identical before and after.
   - 1-based chunk numbers map to the correct page and line.
   - Out-of-range, malformed and bare-list replies are ignored; `plausible_misread` keeps misreadings and drops names, addresses, dates, repeated words and line-start words.
   - The factory returning `None` gives `skipped` after the retries; `None` and then a model gives `done`.
   - A chunk timeout skips only that chunk.
   - `mid in ACTIVE` marks the remaining checks `skipped`.
   - A new `reading` file preempts the check.
4. **Installer** (`tests/test_setup.py` / `test_install_dictation.py` style)
   - OCR unsupported while dictation is supported, and the reverse.
   - Already on, yes, and no.
   - A pip failure becomes a note.
   - `--check` reports OCR even when dictation is unsupported.
   - Existing interactive tests pass with the updated `make()`.
5. **Server**
   - `GET /api/setup/ocr` includes `active_job`, and `/api/env` includes `active_ocr_job`.
   - `POST /api/setup/ocr`, with pip mocked:
     - events are `progress`, then `done` or `error`;
     - a second request gets 409;
     - a request body is drained and ignored;
     - `restartRequired` is set when the in-process import fails but the subprocess check passes.
   - `_post_files`:
     - an image with OCR off gets 422 `ocr_required` without the body being read;
     - status codes: 201 for a new text file, 200 for a duplicate, 202 for a queued file. `test_routes_end_to_end` is unchanged;
     - the error JSON carries `code` and `ocr`.
   - `/ocr` returns 1-based page and line numbers.
   - `/raw`:
     - each allowed extension gets the right Content-Type;
     - `nosniff` and `no-store` are always present;
     - PDF has a CSP without `sandbox` and is served inline;
     - raster images have a `sandbox` CSP;
     - TIFF is served as an attachment;
     - `.svg`, `.html`, `.xml` and `.md` get 404;
     - traversal and invalid ids (`..%2f`, encoded slashes, ids that do not match the pattern) get 404 or 400;
     - the Host/Origin guard is enforced.
6. **Real engine** (skipped without OCR)
   - A generated image-only PDF with a known paragraph is OCR'd, and at least 98% of its words match after whitespace normalisation.
   - `check_ocr.py --selftest` passes.
7. **Web:** `pnpm build` passes its type checks.
8. **Manual acceptance on the owner's machine**
   - All four print-to-PDF files import with OCR, with progress shown.
   - The two Docusign PDFs import exactly as before: text byte-identical to `main`.
   - A matter containing them maps and asks.
   - "Open original" shows the PDF in Chrome or Edge and in Firefox.
   - Deleting a matter during OCR leaves no folder behind.
   - With OCR uninstalled, the error toast's "Open OCR settings" lands on the OCR section, and "Turn on OCR" there makes a re-upload work.

## Risks

- **OCR errors become "source text".** Quotes are checked against the OCR text, not the page image. Three things reduce this: the badge and tooltip, the flagged-lines list, and "Open original". The risk is documented, not solved.
- **Size.** About 400 MB is large. That is why OCR is optional, and the size is stated before installing.
- **Platform coverage.** Missing wheels may make `OCR_PLATFORMS` smaller than `DICTATION_PLATFORMS`. Pre-check 9 finds this, and it is reported to the owner.
- **pip from a running server.** The server installs only into its own `.venv`, from a fixed pinned file, with `--only-binary`. Imports after the install rely on `invalidate_caches()`. If that is not enough on some platform, the subprocess self-test confirms the install and the job says a restart is needed, rather than failing silently.
- **Serving raw uploads.** Only PDFs and raster images are served, on 127.0.0.1 behind the existing guards:
  - every response has a fixed Content-Type and `nosniff`;
  - raster images get a sandbox CSP;
  - PDFs get a restrictive CSP without `sandbox`, so the browser's viewer still works;
  - SVG, HTML and XML are never served.
- **CPU time.** At 4–6 s per page, 300 pages take about 25 minutes. The page cap and the progress display make that visible. Delete and remove take effect within one page.
- **Ollama contention.** The Qwen check runs only after OCR has finished for every file in the matter, and it is skipped if mapping starts.
