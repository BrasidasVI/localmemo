# Plan: review and approve the redaction before anything is sent

## Context

This plan builds on `docs/plans/matters-backend.md`. That plan is implemented in the owner's working tree but not committed. Today "Map with Savant" redacts, gates and sends in one job (`run_map` in `harness/matters.py`). Users cannot see what was redacted before it leaves the machine.

The owner wants users to trust the local redaction. To do that, users need to:

- see the original and redacted text side by side, like a split git diff;
- search any term to confirm it no longer appears;
- approve explicitly before anything is sent to Savant.

This plan splits the job in two, puts an approval step between the parts, and adds the comparison view with a search bar that is always visible.

**Rollout.** All changes stay local and uncommitted in the owner's working tree, not on a production branch. Nothing is committed or pushed. No new Python or npm dependencies are added. `app/server.py` stays standard-library only and listens on 127.0.0.1 only. The Host and Origin guards stay as they are.

## Goal

1. "Map with Savant" runs only the local part: name model, two-pass redaction, gate and size cap. It stops at a new status, `awaiting_review`. Nothing is sent.
2. The user may open "Review redaction":
   - when the matter has several files, a file list opens first, with each file's replacement count;
   - when it has one file, the comparison opens directly.
3. The comparison is side by side, original on the left and redacted on the right, with rows aligned like a split git diff:
   - changed rows are highlighted;
   - the exact redacted spans are marked on the left;
   - placeholders are marked on the right.
4. A search bar is always visible above both panes. For the typed term it shows:
   - the count in the original and in the redacted text of the current file;
   - the redacted count for the whole matter and for each file in the list.

   It highlights hits and steps through them. A green "pass" shows only when the matter-wide redacted count is 0. Any redacted hit shows a warning with an "Add to Redaction list" action.
5. "Approve and send" sends exactly the prompt that was prepared. "Discard" throws the preparation away. Approval is required for every send; reviewing is optional.

## Pre-implementation verification (do this first, before writing code)

The prerequisite code exists only in the owner's working tree. A checkout of HEAD (039bfe5) will not have `harness/matters.py` or the matter routes. Before coding, the implementer checks each item below in the working tree. If any check fails, stop and report it; do not adapt the plan silently.

1. These files exist and are modified or untracked:
   - `docs/plans/matters-backend.md`
   - `harness/matters.py`
   - `app/server.py` (with the `/api/matters` routes)
   - `app/web/src/lib/matters.ts` (API store, not localStorage)
   - `app/web/src/.../MatterDetailView.tsx` (with `MapPanel` and `RedactionListEditor`)

   Commands: `git status`, then `grep -n "def run_map\|def begin_map\|ACTIVE\|def recover_stale\|def matter_hash\|def gate\|def redact_matter\|def join_corpus" harness/matters.py`.
2. These signatures and semantics match the context brief:
   - `begin_map(mid, job_id)`: 409 if active, 400 if the matter has no files, sets `mapping`.
   - `run_map(mid, emit, client, names_model_factory, names_model_name)`: on exception sets `failed`; `finally` runs `ACTIVE.pop`.
   - `lock(mid)`.
   - `update`, `add_file`, `remove_file` and `delete` hold the lock and return 409 while the matter is in `ACTIVE`.
   - `recover_stale()` is called once from `server.main()`.
3. `matter_hash(m, names_model)` hashes exactly these, and nothing else:
   - each file's sha256 and category, in order;
   - the entities, as sorted JSON;
   - `matter_number`;
   - the names model;
   - `PIPELINE_VERSION`.
4. The prompt contains no unreviewed metadata:
   - the title is the fixed `TITLE = "Client matter"`;
   - document headers are `=== Document N (category) ===`;
   - neither `matter.name` nor any filename enters `build_slice_prompt` input.

   Confirm by reading `run_map` → `join_corpus` → `bm.build_slice_prompt` (`build_map.py:310` takes `title`).
5. `gate(m, r, prompt, title, headers, redacted_bodies)` returns `(problems, warnings)`, and the header-template check is part of it.
6. `run_map` writes these three files, and all their readers (restore, index) are known:
   - `redacted/prompt.txt`
   - `redacted/redaction_map.local.json`
   - `redacted/name_labels.local.json`
7. Facts about `harness/redact.py`:
   - the placeholder format (the regex that recognises a placeholder in redacted text);
   - that `Redactor.table` stores the canonical value (pattern values whitespace-collapsed);
   - the alias word-boundary matching (line ~70);
   - the 4-character threshold in `check()` (line ~86);
   - that no placeholder contains a newline.
8. `harness/README.md` already lists `matters.py`, which `tests/test_public_docs.py:212-215` requires.
9. Whether `app/web/dist/` is tracked by git. `pnpm build` regenerates it, so the final report must mention it.
10. Baseline: the full Python suite passes (203 tests) and `pnpm build` succeeds before any change.

## Design

### Status machine

`pending | needs_remap | mapping | awaiting_review | sending | mapped | failed`

A **preparation** is a stored redaction result that is waiting for approval (see "Preparation storage" below).

**`POST /api/matters/<id>/map` → job "prepare", status `mapping`**
- Under the matter lock, before anything else: delete any existing preparation. A re-prepare that then fails must never leave an older preparation that could be approved.
- If the hash is unchanged, skip as today. No review is needed when nothing will be sent.
- Otherwise run the local steps, then write the preparation and set `awaiting_review`.
- Emit `review_ready {reviewId, files, warnings, outboundChars, estimatedTokens, replacements}`, then clear `ACTIVE`.
- If the gate fails, set `failed` with no preparation, as today.

**`POST /api/matters/<id>/approve` with body `{reviewId}` → job "send", status `sending`, in `ACTIVE`**

The send job:
- re-checks the gate (see "Approval binding");
- calls Savant;
- restores placeholders;
- indexes;
- writes the sent record;
- removes the preparation;
- sets `mapped`.

Failures:
- **Gate re-check fails:** delete the preparation and set `failed`. Nothing is sent.
- **Savant or network failure:** keep the preparation and set `failed` with `review` present. The user can then choose "Retry send", which approves again without re-running the local model.

**`POST /api/matters/<id>/review/discard`**
- Deletes the preparation and sets `needs_remap`.

**While `awaiting_review`**
- The matter is not in `ACTIVE`, so the user may still edit files or the Redaction list to fix what they saw.
- Inside `add_file`, `remove_file` and `update`, under the matter lock, compute `matter_hash` before and after the change. If it changed, delete any preparation whatever the status (`awaiting_review` or `failed`). Then set `needs_remap`, or `pending` if no files remain.
- Changing `matter.name` does not change the hash and is not in the prompt, so the preparation is kept.

**`recover_stale()` on startup**
- Remove orphaned temporary folders under `review/`, and any preparation folder that the `current` pointer does not name.
- A stale `mapping` becomes `needs_remap`, and its preparation is deleted.
- A stale `sending`:
  - becomes `awaiting_review` if the current preparation passes approval checks 3–4 below;
  - otherwise becomes `needs_remap` and the preparation is deleted.

  The status message says: "The previous send was interrupted and may or may not have reached Savant."
- `awaiting_review` survives restarts unchanged.

### Preparation storage (`matters/<id>/review/`, local only)

- `review_id = secrets.token_hex(12)`. It is random, so folders never collide and an old review id never matches a new preparation.
- Each preparation is written to an immutable folder, `review/<review_id>/`, containing:

  | File | Contents |
  |---|---|
  | `prompt.txt` | Exactly what would be sent. |
  | `redaction_map.local.json` | Placeholder → canonical value. Same name and format as the existing `redacted/` file. |
  | `name_labels.local.json` | Same as the existing `redacted/` file. |
  | `names.local.json` | New: the Redactor's full name list `(alias, kind, canonical)`. Lets the send-time gate and restore run without the local model. |
  | `files/<file_id>.redacted.txt` | Each redacted body. |
  | `review.json` | See below. |

  `review.json`:
  ```
  {review_id, matter_hash, prompt_sha256, created_at, warnings,
   files: [{id, name, category, replacements, chars, redacted_chars}],
   outbound_chars, estimated_tokens}
  ```
- **Write sequence:**
  1. Write everything to `review/<review_id>.tmp-<rand>/`, calling fsync on each file.
  2. `os.rename` that folder to `review/<review_id>/`. This is a new name and nothing is deleted.
  3. Under the matter lock, write `review/current.tmp` containing `review_id`, then `os.replace` it onto `review/current` (an atomic file-to-file replace).
  4. Only then delete older `review/<id>/` folders.

  Readers resolve `current` first. If an old folder vanishes mid-read, the reader returns 409 `{error: "review_changed"}` and the UI reloads. A reader never sees half a preparation.
- **"Delete the preparation"** means: under the lock, remove `review/current`, then remove the folders.
- **After a successful send**, the send job copies the three shared files into `redacted/` using the existing writer: `prompt.txt`, `redaction_map.local.json`, `name_labels.local.json`. It also adds `names.local.json`, so `redacted/` keeps its current contract and gains one file. Restore and index read the same files as today. `redacted/` is written only by the send job, after approval.

### Approval binding (the safety property)

`approve` holds the matter lock and refuses with 409 `{error, status}` unless all of these hold:
1. The status is `awaiting_review`, or `failed` with a preparation present. The matter is not in `ACTIVE`.
2. The body's `reviewId` equals the `review_id` named by `current` and stored in `review.json`. This proves the user approved the version they loaded.
3. `matter_hash` of the current matter equals `review.json.matter_hash`, so nothing has changed since preparation.
4. `sha256(review/<id>/prompt.txt) == prompt_sha256`, so the file was not altered on disk.

If all hold, `approve` sets `sending` and adds the matter to `ACTIVE` before releasing the lock. Any concurrent mutate, discard or second approve then gets 409.

Before calling Savant, the send job:
- rebuilds a Redactor with a new helper, `Redactor.from_saved(table, names)` in `harness/redact.py`;
- re-runs `gate(...)` on the prompt, including `Redactor.check` and the header-template check;
- re-reads the prompt and re-checks its sha256.

If any problem is found, it deletes the preparation, sets `failed`, and sends nothing. The bytes sent are the bytes of `prompt.txt`, read once and hashed. The same Redactor is used for restore.

### Comparison data (server, `harness/matters.py`)

**Route order and validation.** `/review/search` is matched before `/review/<file_id>`. `file_id` must match `^[A-Za-z0-9_-]{1,64}$` and must be listed in the current `review.json`; otherwise the route returns 404. Paths are never built from raw input.

**`GET /api/matters/<id>/review`** returns `review.json` in wire camelCase, or 404.

**`GET /api/matters/<id>/review/<file_id>`** returns:
- `original` and `redacted`: the full texts, sent once.
- `rows: [{l: number|null, r: number|null, op}]`
  - `l` and `r` are 1-based line numbers into `original` and `redacted`;
  - `op` is one of `equal | change | left | right`.
- `spans: {left: [[start, end, placeholder]], right: [[start, end, placeholder]]}`
  - character offsets into the full texts;
  - these are exact, so they cover aliases and pattern matches that span several lines or have irregular whitespace.
- `marks: [{placeholder, canonical, kind, count, surfaces: [..]}]`
  - `count` is the number of occurrences in this redacted body;
  - `surfaces` lists the distinct exact original strings that were replaced, such as both "Kestrelwood" and the canonical name.

**Alignment algorithm.** This is O(N) and needs no difflib in the normal case. Redaction only replaces spans with placeholders, and placeholders contain no newline. So:
1. Split the redacted text with the placeholder regex into literal segments and placeholders.
2. Walk the original text. Each literal segment must appear next.
   - Find the gap before it (the replaced original) as the first occurrence that leaves a non-empty gap.
   - Check that the gap, case-folded and whitespace-collapsed, equals that placeholder's canonical value or one of its aliases from `names.local.json`.
   - If the check fails, try the next occurrence. If none passes, take the first occurrence.
   - The literal text must match exactly.
3. The gaps give `spans.left`; the placeholder positions give `spans.right`.
4. Original newlines outside gaps correspond one-to-one with redacted newlines.
5. For each redacted line, the original lines it covers are known:
   - one line → an `equal` row if the line has no span, otherwise `change`;
   - k > 1 lines, because a pattern swallowed newlines → one `change` row `(l1, r)`, then `(l2..lk, null)` rows with op `left`.

If line counts are equal and no newline sits inside a gap, this reduces to a 1-to-1 pairing.

**Fallback,** used only if a literal segment cannot be found (which should not happen; it is logged as a warning): use `difflib.SequenceMatcher(None, a, b, autojunk=False)`.
- It runs on lines after stripping the common prefix and suffix.
- It only runs if the middle is ≤ 20,000 lines on each side. Otherwise return 413 `{error: "too_large_to_align"}`.
- `replace` blocks are paired row by row and padded with `null`. `spans.left` is left empty, so the UI tints whole changed rows.

**Size limit.** Return 413 above 5 MB of original text. The UI then offers search only (counts, no rows).

**`GET /api/matters/<id>/review/search?q=`**
- `q` is trimmed first, then must be 2–200 characters; otherwise 400.
- The pattern is built by splitting `q` on whitespace, applying `re.escape` to each token, and joining with `\s+`, with `re.IGNORECASE`. This handles case, whitespace runs and newlines, and stops regex injection.
- Returns:
  ```
  {q, files: [{id, original, redacted}], totals: {original, redacted},
   partialWord: bool}
  ```
  `partialWord` is true if any redacted hit is not on word boundaries.
- Counts come from the server, so the file list shows them without loading every file.

All three routes are GETs behind the Host check. They return private originals, which is acceptable on 127.0.0.1 because it is the same data the user uploaded. They never touch Savant.

### API shapes

| Route | Success | Errors |
|---|---|---|
| `POST /map` | 202 `{job}` | 400, 404, 409, 503 (unchanged) |
| `POST /approve` body `{reviewId: string}` | 202 `{job}` (follow via `/api/jobs/<job>/events`; events `send_started`, progress, `mapped` or `failed`) | 400 bad or missing body; 404 no matter or no preparation; 409 `{error: "stale_review" \| "busy" \| "wrong_status", status}`; 503 no API key |
| `POST /review/discard` | 200 `{status}` | 404 no preparation (status unchanged, so a `mapped` matter is never downgraded); 409 while in `ACTIVE` |
| `GET /api/matters`, `GET /api/matters/<id>` | each matter adds `review: {reviewId, createdAt, replacements, outboundChars, estimatedTokens, warningsCount} \| null` | — |

Both POSTs pass the existing `_origin_ok` check and use `_read_json_body` and `_content_length`.

### UI (`app/web`)

**`MapPanel`**
- `awaiting_review`:
  - summary: "N values replaced in M files · X characters would be sent · warnings";
  - buttons: **Review redaction**, **Approve and send**, **Discard**.
- `failed` with `review` present:
  - "Sending failed: <message>";
  - buttons: **Retry send** (approve), **Review redaction**, **Discard**.
- `sending`: progress through `follow(job)`.
- **Approve** is disabled from click until the response arrives, so a double click cannot send twice.
- On page load, the review state comes from `GET /api/matters/<id>` (`review`), not only from the SSE `review_ready` event.

**Review dialog**

The dialog uses `DialogContent` with `className="sm:max-w-[95vw] w-[95vw] h-[90vh] flex flex-col"`, overriding the default `sm:max-w-sm`.

*Header*
- The search bar is always visible and autofocused. Input is debounced by 250 ms.
- The results line reads `This file — Original: a · Redacted: b | All files — Redacted: T`, with prev/next buttons.
- Green "Not in redacted text (any file)" shows only when T == 0 and the response is for the current trimmed `q`. Nothing shows while `q` is under 2 characters or a request is loading.
- When T > 0, an amber warning shows, with "Go to next file with hits".

*Left rail* (several files only; hidden for one file)
- Each entry shows name, category and replacement count.
- While searching, each entry also shows its redacted hit count, amber when above 0.

*Body*
- One vertical scroll container. Each row is a two-column CSS grid (`1fr 1fr`), with line numbers, so paired rows share one height, as in GitHub's split view.
- Windowing needs no dependency. In the default no-wrap mode the row height is fixed (for example 20 px), and only rows in view plus a 30-row margin render, positioned by `top = index × height` inside a spacer of full height.
- Each column scrolls horizontally on its own for long lines.
- A **Wrap lines** toggle turns off windowing. It is enabled only when there are ≤ 2,000 rows; above that it is disabled with a tooltip explaining why.
- Highlighting:
  - changed rows are tinted;
  - `spans.left` are struck through and tinted;
  - `spans.right` render as chips with the canonical value and surfaces in a tooltip;
  - search hits are highlighted in both columns.
- Search navigation happens on the client. Line-start offset arrays are built once per text, and `line → row` maps from `rows`. A hit's start offset is found by binary search to give its line, then its row, and the view scrolls to that row. A hit that spans lines anchors at its first line.

*Footer*
- "Add '<term>' to Redaction list" appears when the term is found in redacted text. It opens `RedactionListEditor` prefilled.
- The editor notes that entries match whole words only and that values under 4 characters are not checked by the gate.
- If `partialWord` is true, it warns: "This text is part of a longer word; add the full word."
- Cancelling the editor leaves the review intact. Saving changes `matter_hash`, so the review is invalidated. The UI says so and offers **Prepare again**.
- **Approve and send** sends the `reviewId` of the loaded review, then closes the dialog into the send-progress view in `MapPanel`.
- **Close**.

**`matters.ts`**
- New statuses: `awaiting_review`, `sending`.
- New `review` field on the matter type.
- New functions: `approveMatter(id, reviewId)` returns `{job}` and follows it; `discardReview(id)`; `fetchReview`; `fetchReviewFile`; `searchReview`.
- SSE handling for `review_ready`.
- On a 409 `stale_review`, refetch the matter and show "The redaction changed since you opened it; review again."

**Sidebar**: an amber dot for `awaiting_review`, labelled "Waiting for your approval".

## Critical files

- `harness/matters.py`: split `run_map` into `run_prepare` and `run_send`; preparation storage and the `current` pointer; approval checks; invalidation inside mutations; `recover_stale`; alignment and spans; search.
- `harness/redact.py`: `Redactor.from_saved(table, names)`; an exported placeholder regex if one is not already exported.
- `app/server.py`: routes for `approve`, `review/discard`, `review`, `review/search` and `review/<file_id>`, with route order and validation.
- `app/web/src/lib/matters.ts`, `MatterDetailView.tsx` (`MapPanel` and the new `ReviewDialog`), and the sidebar status dot.
- `harness/README.md` and `docs/plans/`: describe the new flow. The `test_public_docs` checks must still pass.

## Tests

**Pipeline**
- Prepare stops at `awaiting_review` with zero Savant calls.
- Approve sends the exact bytes of `prompt.txt`.
- A wrong `reviewId` returns 409.
- A matter changed after prepare (file added or removed, entities edited, matter number changed) deletes the preparation, and approve returns 409.
- Renaming the matter keeps the preparation, and the matter name and filenames never appear in `prompt.txt`.
- A tampered `prompt.txt` is refused.
- A gate re-check failure at send time blocks the send and deletes the preparation.
- Re-running `/map` after an earlier preparation, with the new run failing the gate, leaves no preparation, and approving the old id returns 409.
- Discard sets `needs_remap`. Discard on `mapped` returns 404 and leaves the status unchanged.
- A Savant send failure keeps the preparation and allows a re-approve.
- An unchanged hash still skips without review.
- Removing the last file sets `pending`.
- `recover_stale` handles stale `sending` (valid preparation → `awaiting_review`; invalid → `needs_remap`), stale `mapping`, orphaned temporary folders, and folders not named by `current`.
- The sent record in `redacted/` keeps the three existing files plus `names.local.json`.
- `Redactor.from_saved` round-trips `check` and `restore`.

**Concurrency** (threads with a barrier)
- Approve racing with `update`, and approve racing with discard: exactly one wins and the other gets 409.
- A double approve produces a single Savant call.
- A reader during a pointer flip never sees a partial preparation.

**Comparison**
- Equal line counts give 1-to-1 rows.
- A pattern that joins two lines still aligns: one `change` row and one `left` row, with later rows `equal`.
- An entity alias ("Kestrelwood" or "Calloway" style) is marked by an exact left span.
- A pattern with several spaces or a newline gets an exact span.
- `marks` counts and surfaces are correct.
- Empty files work.
- An oversize file returns 413.
- The difflib fallback path runs when a literal segment is missing, and is bounded.
- An invalid `file_id` (including `../x`) or an unknown `file_id` returns 404.
- The search route takes precedence over the file route.

**Search**
- Counts per file and totals.
- Case-insensitive and whitespace-insensitive, including across a newline.
- Regex metacharacters are treated literally.
- A whitespace-only `q` (after trim) and lengths outside 2–200 return 400.
- `partialWord` is reported.

**HTTP**
- New routes and their status codes.
- The Origin rule on the new POSTs.
- The 409 shapes.
- Existing tests updated for the extra step (prepare, then approve).

**Build**
- The full Python suite passes.
- `pnpm build` passes its typecheck and regenerates `app/web/dist/`. Report that in the summary.

**Manual UI check** (the frontend has no test runner). Using the sample matter:
1. Map → `awaiting_review` and no network call to Savant. Check the server log.
2. A one-file matter opens the comparison directly; a multi-file matter shows the rail.
3. Rows are aligned, spans are marked and chips show tooltips.
4. Searching a redacted name shows "0 in redacted, all files" in green.
5. Searching a missed term shows amber, with per-file counts and prev/next scrolling to the hits.
6. "Add to Redaction list": cancel keeps the review; save invalidates it and "Prepare again" works.
7. Double-clicking Approve sends once.
8. Reloading the page while `awaiting_review` restores the panel.
9. Simulating a failed send (no network) leads to "Retry send".
10. A 10k-line file scrolls smoothly, and Wrap is disabled above 2,000 rows.

## Out of scope

- Editing redacted text by hand in the comparison.
- Per-occurrence un-redaction.
- BACKEND_TODO §§4–6.
- Any commit, push or deployment.
