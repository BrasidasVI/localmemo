# Plan: real Client Matters, case-file uploads and redacted Savant mapping

This plan covers `app/web/BACKEND_TODO.md` §§1–3. §§4–6 (asking over a matter, citations across several files, settings and the spend ledger) are out of scope.

## Context

Today Client Matters, uploads and "Re-map with Savant" exist only in browser `localStorage` (`app/web/src/lib/matters.ts`). No file content ever reaches the server.

After this change, a matter and its files live on disk under `matters/<id>/`. "Re-map with Savant" then runs the existing privacy pipeline end to end, with progress streamed to the page:

1. Local extraction.
2. Local redaction, in two passes over all files: first collect names, then redact. It uses the matter's redaction list, the regex patterns and the local name model.
3. The pre-send leak gate.
4. One Savant mapping call on redacted text only.
5. Local restore.
6. Local index.

Decisions already made by the owner:
- Scope is §§1–3 only.
- The map job fails closed when the local name model is unavailable.
- Uploads use a raw request body with query parameters, not multipart.
- Savant sees only a fixed title and `Document N (<category>)` labels.
- Old `localStorage` matters are dropped.

Repo constraints:
- `app/server.py` uses the Python standard library only and binds 127.0.0.1.
- Harness modules may use the pinned dependencies (`pypdf==7.3.1`, `openai==3.68.0`).
- Python 3.14, so there is no `cgi` module.
- No new dependencies and no `sudo`.
- The committed `maps/*.index.json` must not change.
- Nothing is committed or pushed: the owner has unrelated uncommitted UI changes in the tree.

## Step 0: check the repo before writing code

Read these and confirm each assumption below. If any differs, adjust the step that depends on it before coding.

| Check | Expected (from review) | Plan consequence |
|---|---|---|
| `.gitignore` | `matters/` not listed | Add `matters/` (storage section) |
| `harness/redact.py` `Redactor`, `_placeholder` (keyed on `(kind, value.lower())`), `PATTERNS`, `check`, `restore`, `model_identifiers(text, model, matter)` | `model` is an `rb.Model` object; matter-list kinds include `PARTY` (`redact.py:96`, `samples/private/matter_list.json`) | Entity kinds use the Redactor's own vocabulary. Confirm whether `MATTER_REF` is accepted; if not, use the closest existing kind for the matter number. Build `rb.Model` only after an explicit probe. |
| `harness/run_branches.py` `Model.__init__` | swallows `/api/show` failures | Separate probe that does not swallow errors |
| `harness/name_classify.py` `candidates` | capitalised phrases become candidates | Run the name model on file bodies only; add headers after redaction |
| `harness/build_map.py` `call_savant` → `(raw, status, usage)`, `build_slice_prompt`, `parse_slice_response`, `extract_json_object` | as named | Use `parse_slice_response` |
| `harness/map_private_test.py` | reference flow for redacted single-pass mapping; links to `Schedule 2` | Mirror its order of operations; do not copy its `json.dumps`/`restore`/`json.loads` restore |
| `harness/build_index.py` `segment()` (lines 164–168: flat ranges, every `detect_heading` match ends the current node), `context_of`, `citations`, resolver call (lines 374–381), `len(src) == 1` (line 375), `doc_id` stamping (line 406) | ruleset fixed to the three public docs | Refactor (build_index section) |
| `app/server.py` `_jobs`, `emit`, `/api/jobs/<id>/events`, Origin check (line 351), dictation body reader | absent Origin is allowed; any port on loopback is allowed | `_origin_ok` keeps both behaviours |
| `tests/test_dictation.py` lines 338 and 400; `app/web/vite.config.ts` lines 15–20 | absent Origin → 200; `Origin: http://127.0.0.1:5175` against an ephemeral port → 200; Vite proxies 5175 → 8765 with `changeOrigin: false` | `_origin_ok` does not pin the port |
| `app/web/src/lib/matters.ts`, `App.tsx`, `MatterDialog.tsx`, `MatterDetailView.tsx`, `ChatSidebar.tsx`, `AskChatView.tsx` | camelCase fields, three `MapStatus` values, synchronous mutations | Async store, five statuses, explicit wire contract |
| `documents/.extracted/*.txt` | git-ignored, missing in clean checkouts | Skip the public-index regression test when they are absent |
| `samples/private/supply_agreement.txt` | `1. DEFINITIONS` (line 25), `SCHEDULE 1` (line 223), numbered items inside schedules (around lines 230–231) | Fixture for the contract ruleset |

## Design

### 1. Storage (`matters/`, repo root, git-ignored)

Add `matters/` to `.gitignore`.

```
matters/<id>/matter.json                         metadata + files[] (atomic: tmp + os.replace)
matters/<id>/files/<file_id><ext>                raw upload, never leaves the machine
matters/<id>/text/<file_id>.txt                  extracted plain text
matters/<id>/redacted/prompt.txt                 exactly what was sent
matters/<id>/redacted/redaction_map.local.json   placeholder table (local only)
matters/<id>/map.raw.txt                         raw Savant text, written only when parsing fails
matters/<id>/map.redacted.json                   Savant's parsed answer
matters/<id>/map.json                            restored map (local only)
matters/<id>/map.index.json                      local index
```

**`matter.json` on disk (snake_case):**
- `id`, `name`, `matter_number`, `kind: "client_matter"`, `description`
- `entities: [{name, kind, aliases}]`
- `created_at`, `updated_at`
- `map_status`, `map_error`, `map_hash`, `mapped_at`
- `outbound_chars`, `estimated_tokens`, `input_tokens`
- `files: [{id, name, size_bytes, sha256, category, ext, chars, added_at}]`

**IDs:**
- Matter ID: `m-` + 12 hex characters (from uuid4). Must match `^m-[0-9a-f]{12}$`.
- File ID: `f-` + the first 16 hex characters of the file's SHA-256. Must match `^f-[0-9a-f]{16}$`.
- Each ID is checked against its own pattern before any path is built.
- Every path is resolved and must sit under `matters/<id>/`.

**`map_status`** is one of `pending` (no files), `needs_remap`, `mapping`, `mapped` or `failed`.
- `map_error` holds the last failure message and is cleared when a run starts.

**In-process job registry:** `matters.ACTIVE: dict[matter_id, job_id]`.
- An entry is added under the matter lock when a map job starts.
- It is removed in the job's `finally` block.
- `to_wire` reads `activeJobId` from this registry, not from disk.

**Stale-mapping recovery runs once, at server startup, never on a normal load.**
- `matters.recover_stale()` is called once from `server.main()` before the server starts listening.
- Any `matter.json` with `map_status == "mapping"` becomes `needs_remap`, with `map_error = "interrupted (server restarted)"`.
- `GET /api/matters` and `get()` only read. They never rewrite `mapping`, so refreshing the UI during a live job leaves it alone.

**Locking:** one `threading.Lock` per matter, held around every read-modify-write of `matter.json`, around file add and remove, and around `ACTIVE` changes.

**Entity validation (POST/PATCH):**
- `name`: stripped and non-empty, at most 200 characters.
- `kind`: one of `PERSON`, `PARTY`, `PLACE`, `MATTER_REF`, `OTHER`. `PARTY` is used for organisations and parties, the same kind as `redact.py` and `matter_list.json`, so the same value never gets two placeholders.
- `aliases`: each stripped, empty ones dropped, each at least 2 characters.
- At most 200 entities.
- Anything else gets a 400 with the field named.

### 2. New harness module `harness/matters.py`

Holding this logic in a harness module keeps `app/server.py` standard-library only. The server imports it the same way it imports `memo_pipeline`.

Functions:
- `list_matters`, `get`, `create`, `update`, `delete`
- `add_file`, `remove_file`
- `extract_text(data, ext)`
- `matter_hash`
- `redact_matter`
- `recover_stale`
- `run_map(matter_id, emit, client, names_model_factory)`

`run_map` takes two injectable dependencies:
- `client`: the Savant client.
- `names_model_factory`: a callable that returns an object usable by `model_identifiers`, or raises. The production factory probes Ollama, then builds `rb.Model`.

**Public authorities:** `PUBLIC_AUTHORITIES` is a static list with the same id, title and status fields that `matters.ts` hard-codes today. It does not call `get_doc()`, so `GET /api/matters` works without `documents/.extracted/`.

**Extraction** is local only and happens **before** anything is written to disk:

| Type | Method |
|---|---|
| `.txt`, `.md` | UTF-8, falling back to latin-1 |
| `.pdf` | `pypdf`, inside `try`. Encrypted, corrupt or unreadable files give a 422 with a message. |
| `.docx` | `zipfile` + `xml.etree`, paragraph text from `word/document.xml`. Refused if that entry's uncompressed size is over 20 MB or it is missing. Bad zip gives a 422. |
| `.html`, `.htm`, `.xml` | `html.parser` subclass that skips text inside `<script>` and `<style>` |

- Any other extension gets a 415.
- Text that is empty after stripping (for example a scanned PDF) gets a 422: "no extractable text (scanned PDF? OCR is not supported)".
- Only after extraction succeeds are the raw file, `text/<id>.txt` and the `files[]` entry written. If the `matter.json` write fails, the two files are removed again, so no orphan files are left behind.

**Category:** the client may pass one of the five categories. Otherwise it is inferred server-side with the same filename rules as `inferCategory` in `matters.ts`.

### 3. API wire contract

The HTTP API uses **camelCase**, matching `matters.ts`. On disk the data is snake_case. A single `to_wire(matter)` function converts between them, and a single `from_wire` handles POST/PATCH bodies.

Wire fields:
- `id`, `name`, `matterNumber`, `kind`, `description`, `entities`
- `createdAt`, `updatedAt`
- `mapStatus`, `mapError`, `mappedAt`
- `outboundChars`, `estimatedTokens`, `inputTokens`
- `activeJobId` (from `ACTIVE`; `null` when idle)
- `files: [{id, name, sizeBytes, category, ext, chars, addedAt}]`

`sha256` is not exposed.

### 4. HTTP API (`app/server.py`)

**Origin rule.** A shared `_origin_ok(headers)` replaces the `split("://")` check at `server.py:351`:
- An absent or empty `Origin` header is **allowed**, as today. This covers same-origin GETs, curl and the existing `tests/test_dictation.py:338`.
- When `Origin` is present, it requires `urlparse(origin).scheme in ("http", "https")` and `urlparse(origin).hostname in ("127.0.0.1", "localhost")`.
- The **port is not pinned**, so the Vite dev server (5175 proxied to 8765, `changeOrigin: false`) and the ephemeral-port test at `tests/test_dictation.py:400` keep working.
- The existing Host check is kept unchanged.

**Body and ID guards (apply to every route below):**
- `_origin_ok` is applied to `do_POST`, and to new `do_PATCH` and `do_DELETE` methods.
- A rejected request closes the connection.
- `_read_json_body(max=256 KB)` requires `Content-Length`, refuses `Transfer-Encoding`, and reads the whole body.
- IDs are validated against the separate matter and file patterns.

**Conflict rule:** every mutating route on a matter returns **409** while the matter is in `ACTIVE` (that is, while `map_status == "mapping"`). That covers PATCH, DELETE matter, POST files, DELETE file and POST map. The check and the mutation happen under the matter lock.

**Routes:**
- `GET /api/matters` → `{public: PUBLIC_AUTHORITIES, client: [to_wire(...)]}`. Read-only.
- `POST /api/matters` with JSON `{name, matterNumber?, description?, entities?}` → the matter. `name` is required, 1–200 characters.
- `PATCH /api/matters/<id>` with the same fields. If files exist, changing `entities` or `matterNumber` sets `needs_remap`, because both change the outgoing text.
- `DELETE /api/matters/<id>` → removes the folder.
- `POST /api/matters/<id>/files?name=<urlenc>&category=<urlenc>` with a raw body. Checks run in this order:
  1. The filename is cleaned to a basename (`PurePosixPath`/`PureWindowsPath` name, control characters stripped, at most 200 characters, not empty).
  2. Extension allowlist (415) and valid category (400) are checked from the query string **before the body is read**.
  3. Same body checks as `/api/dictation/transcribe`: `Content-Length` required, no `Transfer-Encoding`, at most 50 MB (413), full read.
  4. A duplicate SHA-256 in the same matter → 200 `{duplicate: true, file}` and nothing is stored.
  5. Otherwise the file is stored, `needs_remap` is set, and the response is 201 `{file, matter}`.
- `DELETE /api/matters/<id>/files/<file_id>` → removes the raw and text files and sets `needs_remap` (or `pending` if no files are left).
- `POST /api/matters/<id>/map`:
  - If `SUBQ_API_KEY` is missing, return 503 before anything else.
  - Then, under the matter lock:
    - No files → 400.
    - Already in `ACTIVE` → 409 `{job: activeJobId}`.
    - Otherwise set `map_status = "mapping"`, clear `map_error`, write `matter.json`, add the entry to `ACTIVE`, then start the worker thread. Returns `{job}`.
- Progress comes through the existing `GET /api/jobs/<job>/events`, with the existing event kinds (`stage`, `log`, `egress`, `done`, `error`), plus:
  - `{kind: "done", skipped: true}` when the hash matched.
  - `{kind: "warning", ...}` for the warnings described in pipeline step 6.

### 5. Map pipeline (`run_map`)

Everything inside `run_map` is wrapped in `try`/`finally`.
- Any exception sets `map_status = "failed"`, stores `map_error` (the message) and emits `error`.
- `finally` removes the matter from `ACTIVE`, so the status never stays `mapping` while the server is running.

**1. Hash.** `matter_hash` is the SHA-256 of a canonical JSON of:
- `[(sha256, category) for files in added order]`
- `json.dumps(entities, sort_keys=True)`
- `matter_number`
- the name-model id
- `PIPELINE_VERSION`

**2. Skip.** If `matter_hash == map_hash` and both `map.json` and `map.index.json` exist:
- write `map_status = "mapped"` under the lock;
- **then** emit `done` with `skipped: true` and return. `finally` clears `ACTIVE`.

If either file is missing, run the full pipeline.

**3. Redactor.** One shared `Redactor` built from:
- the matter's entities;
- `matter_number` as a `MATTER_REF` entity when it is at least 4 characters after stripping, so it is redacted wherever it occurs rather than tripping the gate.

**4. Name model (fail closed).** `names_model_factory()` first runs an explicit probe that does not swallow errors:
- `GET {OLLAMA_HOST}/api/tags` with a 5 s timeout;
- confirm the model (default `qwen3.5:4b`) is listed;
- only then construct `rb.Model`.

If the probe fails, the job stops with "Local name model unavailable (Ollama at … / model …); nothing was sent." Tests inject a fake factory.

**5. Redaction in two passes over the bodies only (never over headers).**
- **Pass 1 (find names):** for every file in added order, run `model_identifiers(body, model, matter)` and add every name it finds to the shared `Redactor`. No redaction happens yet.
- **Pass 2 (redact):** with the complete name set in place, run `redacted_body = Redactor.redact(body)` on every file.

A name found only in file 3 is therefore still redacted in file 1, and placeholders are consistent across files. After pass 2, assemble:

```
=== Document 1 (<category>) ===
<redacted body 1>
=== Document 2 (<category>) ===
...
```

Category words are fixed vocabulary added after redaction, so they never reach the name model and are never redacted.

**6. Gate.** Any blocking problem → `failed`, an `error` event listing problem counts by kind, and nothing is sent.
- **Blocking:** `Redactor.check(prompt)` on the **full outgoing prompt**, as built by `bm.build_slice_prompt("Client matter", corpus, [])`.
- **Blocking:** a structural check on the prompt's non-body parts (the title argument and every `=== Document N (...) ===` header line). Each must exactly match its fixed template. As a defence in depth, none of them may contain the matter name, the matter number or any file stem, matched case-insensitively.
- **Warning only (both the matter name and file stems):** a `warning` event is emitted for each of these that is at least 4 characters and still appears verbatim, case-insensitively, in a redacted **body**. The message is, for example, "file name 'Supply Agreement' appears in document text; add it to the Redaction list if it is private". These do not block, because ordinary legal words such as `Agreement`, `Contract` or `Supply Agreement` appear legitimately in contract text and prompt boilerplate. Real names in bodies are already handled by the entity list, the patterns and the name model.

**7. Size cap.** Estimated tokens = `ceil(len(prompt) / 3.2)`, matching the legal-text density in `run_branches.py`. If the estimate is over 3.2M, the job stops before sending, leaving at least 0.8M of the 4M window for output.

**8. Save before sending.**
- Write `redacted/prompt.txt` and `redacted/redaction_map.local.json`.
- Emit `egress` with the exact character count and the estimated token count.

**9. Savant call.**
- `raw, status, usage = bm.call_savant(client, prompt, "high")`.
- Parse with `bm.parse_slice_response(raw)`, which validates the entries list and salvages partial responses.
- If parsing fails, write `map.raw.txt` and fail with the parse message.
- Record `usage.input_tokens` (when present) as `input_tokens`.
- Write `map.redacted.json`.

**10. Restore.** Walk the parsed map recursively (dicts, lists, string leaves) and apply `Redactor.restore()` to each string leaf. Write the result to `map.json`. There is no `json.dumps`/`json.loads` round trip, so quotes, backslashes and newlines in originals are safe.

**11. Index.** Build the original-text corpus with the same headers. Run `build_index.build_from("contract", text=original_corpus, v1=restored_map, doc_id=matter_id)` and write `map.index.json`.

**12. Finish.** Under the lock, write:
- `map_status = "mapped"`, `map_hash`, `mapped_at`
- `outbound_chars`, `estimated_tokens`, `input_tokens`
- `map_error = null`

Then emit `done`. `finally` clears `ACTIVE`.

### 6. `build_index.py` refactor (no change to the public indexes)

**Split the builder:**
- `build(doc)` keeps today's behaviour: it reads the fixed files and calls `build_from(ruleset=doc, text, v1, concepts, doc_id=doc)`.
- `build_from(ruleset, text, v1, concepts=(), doc_id=None)` is pure. It stamps `doc_id or ruleset` (today `build_index.py:406` stamps the ruleset).

**Add explicit `elif ruleset == "contract"` branches** in `detect_heading()`, `context_of()`, `citations()` and the resolver dispatch. `citations()` no longer sends its `else` branch to `far`; an unknown ruleset raises `ValueError`.

**Contract segmentation.** This works within the existing flat, non-overlapping `segment()` model (`build_index.py:164–168`): every heading match ends the current node. Letter patterns are case-insensitive.

| Line | Pattern | `detect_heading` result |
|---|---|---|
| Document header | `^=== Document (\d+) \(([^)]*)\) ===$` | New node `D<n>`; sets document context `n`; clears the schedule scope |
| Schedule, annexure, appendix | `^(Schedule\|Annexure\|Appendix)\s+([A-Z0-9]+)\b` | New node `D<n>:Schedule <k>` / `D<n>:Annexure <k>` / `D<n>:Appendix <k>`; **sets** the schedule scope |
| Numbered clause, outside a scope | `^(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+\S` (trailing dot allowed, e.g. `1. DEFINITIONS`) | New node `D<n>:<clause>` |
| Numbered line **inside** a schedule scope | same pattern | **`None`**: not a heading. The line stays in the body of the current schedule node. |

- A schedule, annexure or appendix is therefore a single node holding all its numbered items. Examples are `SCHEDULE 1` at `supply_agreement.txt:223`, and Schedule 2 with its items from around line 230.
- The node is never cut short to a one-line heading, so links to `Schedule 2` (as in `map_private_test.py:34`) resolve to a node with body text and citations, and the `len(src) == 1` check at line 375 holds.
- An oversized schedule is split only by the existing `MAX_NODE_CHARS` windowing.
- The scope ends only at the next schedule, annexure, appendix or document header. Contract clauses after a schedule are rare and accepted as part of it.

**Contract resolver:**
- Accepts `clause 9.1`, `cl 9.1`, `cl. 9.1`, `9.1`, `Schedule 2`, `Annexure A`, optionally prefixed with `Document 2`.
- An explicit document prefix wins.
- Without a prefix, it resolves in the document that the reference came from. The call site (`build_index.py:374–381`) passes `ctx["doc"]` into `resolver.resolve` for both `rule.ref` and each `mod.ref`.
- If the reference is not in that document and exists in several others, `QuoteLocator` picks the document containing **that reference's own quote**: `rule.get("quote")` when resolving `rule.ref`, and `mod.get("quote")` when resolving `mod.ref`. Without a quote, or if it still cannot decide, it takes the lowest-numbered document and logs the choice.

**Contract citations:** `(clause|cl\.?|section)\s+\d+(\.\d+)*` and `(Schedule|Annexure|Appendix)\s+[A-Z0-9]+` in body text.

### 7. Frontend

**`lib/matters.ts`** is replaced by an API-backed hook. It returns the same shape as today, but the mutations are now `Promise`-returning:
- `createMatter`, `addFiles`, `removeFile`, `updateMatter`, `deleteMatter`, `remapMatter`.
- Each calls the API and then refreshes.
- `MapStatus = "pending" | "needs_remap" | "mapping" | "mapped" | "failed"`.
- `remapMatter(id)` posts to `/map` and follows the SSE stream. It exposes `mapping`, the last progress line, `outboundChars` and warnings.
- On load, if a matter has an `activeJobId`, the hook reattaches to its event stream, so a refresh during a run keeps showing progress.
- On first load the old `localStorage` key is removed.
- Callers in `App.tsx` (around line 218), `MatterDialog.tsx` (around line 76) and `MatterDetailView.tsx` (around line 44) are updated to `await` and handle errors.

**`MatterDialog`:**
- Creates the matter, then uploads each file in turn.
- A `submitting` state disables the inputs and button and shows per-file progress.
- Per-file errors appear as toasts: 415, 413, 422 (no text or unreadable) and duplicate (info).
- Matters that were created stay even if some uploads fail.

**`MatterDetailView`:**
- Status badges for all five states.
- `mapping`: spinner, progress line, outbound character count, and "Re-map" disabled.
- `failed`: shows `mapError` with a "Retry" button.
- Warnings (matter name or file names found in document text) are listed under the button.
- "Redaction list" editor for `entities`: name, a kind select (Person, Party, Place, Matter ref, Other) and aliases.
- "Delete matter" button with a confirm dialog, disabled while mapping.
- Copy explains that a changed matter re-sends its whole redacted text, and an unchanged one is skipped.
- The "backend wiring pending" text is removed.

**Other components:**
- `ChatSidebar.tsx` (around lines 223–228): status dot and label for `mapping` and `failed`.
- `AskChatView.tsx` (around line 133): replace "Client matter mapping and file upload are UI-only for now" with "Client matters are mapped locally and redacted; asking questions over a client matter is coming next (§4)."

**Housekeeping:**
- `BACKEND_TODO.md`: tick §§1–3.
- Rebuild `app/web/dist` with `pnpm build`.

### Why hashing does not stop all re-sends

Hashing each file cannot stop re-sending on its own, because a single-pass map across documents must send the whole matter. What hashing does:
- The same file is never stored twice in one matter.
- An unchanged matter is never re-sent.
- A changed matter re-sends its whole redacted corpus. The UI says so.

## Tests

New file `tests/test_matters.py`, using `unittest`, with no network access.

**Store:**
- create, patch and delete;
- entity validation (empty name, bad kind, empty alias; `PARTY` accepted);
- separate ID patterns, a swapped matter/file ID refused, path traversal refused;
- atomic writes;
- wire conversion between camelCase and snake_case.
- `recover_stale()` turns `mapping` into `needs_remap` with `map_error`.
- `list_matters`/`get` leave a `mapping` matter unchanged while it is in `ACTIVE`.

**Extraction:**
- txt, md, html (script and style text excluded);
- docx built with `zipfile`, plus an oversized `document.xml` refused;
- pdf (a page written with pypdf), plus corrupt and encrypted PDFs;
- unsupported type, empty text;
- no orphan files after a failed extraction.

**Dedup:** the same bytes uploaded twice give one file and `duplicate: true`.

**Pipeline** (fake Savant client, fake name-model factory):
- the outgoing prompt contains no entity names, model-found names or matter number, and its headers contain no matter name or file stems;
- **cross-file pass:** the fake model finds a name only in file 2; that name also occurs in file 1; the prompt contains it in neither file and `check()` passes;
- a file named `Agreement.pdf` whose text says "Agreement" is not blocked; it produces a file-stem `warning` event only;
- a matter name that appears in body text produces a `warning` and does not block;
- headers survive redaction intact;
- a gate failure sends nothing;
- an unreachable name model fails closed with nothing sent;
- an unchanged hash skips the call, leaves `mapped`, and clears `ACTIVE`;
- a missing `map.index.json` forces a full run;
- a category change changes the hash;
- recursive restore handles quotes and newlines in originals;
- an unparseable response writes `map.raw.txt` and sets `failed` with `map_error`;
- the size cap refuses an oversized prompt;
- index built with contract keys and Savant links.

**`build_index`:**
- Contract fixture from `samples/private/supply_agreement.txt`:
  - `1. DEFINITIONS` gives `D1:1`;
  - `SCHEDULE 1` gives `D1:Schedule 1`;
  - Schedule 2's numbered items stay inside the single `D1:Schedule 2` node: there are no `D1:Schedule 2/...` or extra `D1:1` keys, the node has body text, and a link to `Schedule 2` resolves to one node;
  - lettered annexures work.
- Resolver:
  - same-document preference for both `rule.ref` and `mod.ref`;
  - explicit document prefix;
  - ambiguity settled by each reference's own quote (`rule.quote` versus `mod.quote`).
- `build_from` stamps `doc_id`.
- An unknown ruleset raises.
- Public-index regression: rebuild `far`, `corporations_act` and `caa2021` into a temp path and compare with the committed `maps/*.index.json`. This uses `skipUnless` on `documents/.extracted/*.txt` existing, and is run explicitly on this machine, where they exist.

**HTTP** (server on an ephemeral port, fake client and factory injected):
- every route works;
- **Origin:**
  - absent Origin → allowed;
  - `http://127.0.0.1:5175` against the ephemeral port → allowed;
  - `http://localhost:<any>` → allowed;
  - `https://evil.com/?x=://127.0.0.1` → rejected;
  - `file://`/`null` → rejected;
  - checked on POST, PATCH and DELETE;
- the existing `tests/test_dictation.py` still passes unchanged;
- size limits: a 415 before the body is read, a 413 over 50 MB, and the JSON body limit;
- 409 on every mutating route while mapping;
- `GET /api/matters` during a live job still shows `mapping` and `activeJobId`;
- SSE `done` for a map job.

**Full suite:** `python -m unittest discover -s tests` and `pnpm build` (which runs the typecheck) must both pass.

## Out of scope

- `/api/ask` over matters, `/api/source` across several files, settings and the usage ledger (§§4–6).
- OCR.
- Authentication beyond the existing 127.0.0.1 binding and Host/Origin guards.
- Committing or pushing.
