# Plan: control over redaction (persistent skipped-file notice, per-file "send as is", editable identifier list)

## Context

Using LocalMemo as a new user on a real dispute (a separation agreement, scanned exhibits and the
California Labor Code) exposed four gaps in the redaction workflow:

1. **Failed imports disappear.** Files that cannot be imported are only reported by a pop-up that goes away. Four of the six files were scanned PDFs with no text layer, and they seemed to vanish.
2. **Public law is redacted like private text.** The Labor Code is 3.6 MB. The local name model labels thousands of capitalised phrases in it, so the run made 14,298 replacements and took a very long time.
3. **The review list is read-only.** In "Review redaction", the "Redacted identifiers" panel cannot be edited. To fix a wrong redaction (an ordinary word, or two names merged into one), the user has to add names to the matter's Redaction list and prepare again. That re-runs the local model over every file.
4. **No way to say "never redact this term".**

This is Plan 1 of three:
- Plan 2 (separate branch `redaction-rules`) improves the rules in `harness/redact.py` and `harness/name_classify.py`.
- Plan 3 (OCR) comes later.

To keep the branches mergeable, this plan:
- must not edit `harness/redact.py` or `harness/name_classify.py`;
- must not bump `PIPELINE_VERSION`;
- must keep the `Redactor` API unchanged.

Plan 2 will use this plan's "never redact" list as its fallback for words that rules cannot know.

**Rollout**
- Work on branch `redaction-control`, created from `main` (d852830). Do not push or merge to `main` without the owner's go-ahead.
- No new Python or npm dependencies.
- `app/server.py` stays standard-library only and loopback only. The Host and Origin guards stay.
- The web app is pre-built in `app/web/dist/` and committed, so the change includes a rebuild.
- All test data is synthetic.

## Goal

1. **Skipped-file notice.** After an import, the matter page lists every file that was not added, with a plain reason. The notice stays until the user dismisses it. It survives leaving and reopening the matter within the session, but not a page reload. This applies to imports from the matter page and from the new-matter dialog.
2. **Per-file "send as is".** Each case file in a client matter has a setting: *Redact* (the default) or *Send as is*. A file set to send as is:
   - skips the local name model and all replacements;
   - goes to Savant exactly as extracted;
   - is named on every Approve surface.

   Public law is the intended use.
3. **Editable identifier list in the review.** In the review panel the user can, per text identifier:
   - keep it as written (stop redacting it);
   - change its type;
   - merge it into another identifier;
   - add a name.

   The change re-applies on this machine in seconds, without the local model. It produces a new review, which must be approved again.
4. **Never-redact list.** Terms the user keeps as written are remembered per matter (`never_redact`). They are:
   - shown on the matter page next to the Redaction list, and in the review dialog;
   - removable in both places;
   - applied to the local model's findings in every later preparation.

## Pre-implementation verification (do this first)

Check each item against the code. If one fails, stop and report; do not adapt silently.

1. **Functions exist.** `harness/matters.py` has:
   - `redact_matter`, `gate`, `run_prepare`, `run_send`, `matter_hash`, `_write_preparation`, `_clean_review_dir`;
   - `current_review`, `_review_summary`, `review_file`, `search_review`, `askable`;
   - `create`, `from_wire`, `update`, `delete`, `add_file`, `remove_file`;
   - `begin_map`, `begin_send`, `discard_review`, `redaction_entities`, `validate_entities`;
   - `lock`, `ACTIVE`, `_drop_review`, `PIPELINE_VERSION`, `ENTITY_KINDS`.

   Note whether a shared "refuse if active" helper exists. If it does not, which mutators check `ACTIVE` inline, and how?
2. **`matter_hash` inputs.** It hashes (file sha256 + category, in order), the entities as sorted JSON, `matter_number`, the names model and `PIPELINE_VERSION`, and nothing else.
3. **Where the two hashes live.**
   - `m["map_hash"]` records only the last completed Savant map: it is set in `run_send` (around `:993`) and never in `run_prepare` (around `:905-910`).
   - A pending review's hash lives only in `review.json["matter_hash"]`.
   - `askable()` (around `:229`) and the unchanged-matter cache check (around `:859`) read `m["map_hash"]`.
4. **Review drop and refusal.**
   - `update()` drops the live review when `entities` or `matter_number` changes.
   - `add_file` and `remove_file` drop it.
   - All of them, and `delete()`, refuse with 409 while the matter is in `ACTIVE`.
   - `from_wire(body, partial=True)` is stateless (around `:178-189`) and is called by `_patch_matter` (around `app/server.py:894`).
5. **`Redactor` behaviour.**
   - `Redactor.add_names` skips a phrase that is already an alias (case-insensitively), so a user entity with the same name overrides a model-found one.
   - `model_identifiers` skips phrases that are already known entities (around `harness/redact.py:165`).
   - `Redactor.check` flags every name in `r.names` and `r.table`, plus every `PATTERNS` match anywhere in the text it is given.
   - Note the word-boundary form `Redactor` uses for names (expected `(?<![\w-])...(?![\w-])`).
6. **`redaction_entities(m)`** returns the stored entities plus a synthesised entry for `matter_number` (around `:624-629`). Note how that entry is shaped.
7. **Preparation folder contents.** It holds `prompt.txt`, `redaction_map.local.json`, `name_labels.local.json`, `names.local.json`, `spans.local.json`, `files/<id>.redacted.txt` and `review.json`. All are written by `_write_preparation` (around `:809-823`) and pointed to by `review/current`.
   - Note exactly how `_write_preparation` writes (temporary folder, rename, `current` replacement, `_clean_review_dir`).
   - Note what `name_labels.local.json` contains and how `run_send` uses it (around `:977`).
8. **`gate()` and the send path.**
   - `gate()` builds its corpus with `join_corpus(headers, redacted_bodies)` and `bm.build_slice_prompt(title, ..., [])`.
   - It holds a matter-name/file-stem warnings loop over `redacted_bodies` (around `:674-679`).
   - `run_send` re-runs `gate` (around `:963`).
   - `begin_send` allows a live review while `map_status == "failed"` (around `:931`).
9. **`run_prepare` calls `names_model_factory()` unconditionally** (around `:867`).
10. **Server routes** in `app/server.py`:
    - Existing: `POST /api/matters/<id>/files` (with its pre-body active guard, around `:905`), `DELETE .../files/<fid>`, `PATCH /api/matters/<id>`, `DELETE /api/matters/<id>`, `GET .../review` (returns the `review.json` files list, around `:781`), `GET .../review/<fid>`, `GET .../review/search`, `POST .../approve`, `POST .../review/discard`.
    - Not yet present: `PATCH .../files/<fid>` and `POST .../review/edit`.
11. **Response shapes that must not change.**
    - `review_file`: the top-level `redacted` is the redacted body string, and a nested `file` object carries per-file metadata, including when `tooLarge` is true. This matches `ReviewFile` / `ReviewFileMeta` in `app/web/src/lib/matters.ts` (around `:82`).
    - `_review_summary` (around `:772-778`) returns `files` as an integer count.
    - `search_review` (around `:1174`): `files[i]["redacted"]` is an integer hit count. `totals` is `{"original", "redacted"}`. `tests/test_matters.py` asserts this at `:678`, `:682` and `:789`, and `lib/matters.ts:91` mirrors it.
12. **Web app, data layer.**
    - `UploadResult` in `app/web/src/lib/matters.ts` carries `{name, ok, duplicate, status, error}`.
    - `reportUploads` only shows toasts.
    - Uploads flow through the matters store's `addFiles`, which is used by both `MatterDetailView` and `App.tsx` `handleCreateMatter` (around `:359-374`, from `MatterDialog`).
    - The store has `deleteMatter`.
13. **Web app, review UI.**
    - `app/web/src/components/ReviewDialog.tsx`:
      - does not render `review.warnings`;
      - resets `selected` on every `reviewId` change (around `:443-446`);
      - its "Still in the redacted text N times / Add to the redaction list" block is around `:557-567`;
      - `addTerm` closes the dialog (around `:591-598`).
    - `app/web/src/components/MatterDetailView.tsx`:
      - `MapPanel` has its own "Approve and send" (around `:512-529`) and renders warnings (around `:541-550`);
      - a failed send keeps the review open (around `:96`);
      - the view also renders pre-mapped public authorities. Note the `isPrivate` flag that tells them apart.
14. **Tooling.** `app/web/tests/*.test.mjs` run with `node --test` and import `.ts` modules directly (for example `hash-route.test.mjs`). `pnpm`/`npm` and `app/web/node_modules` exist, so `typecheck` and `build` can run. Note which commands work.
15. **Callers.** List every caller of `redact_matter`, `gate` and `_write_preparation`, so that new parameters get safe defaults and no caller is missed.

## Design

### Data

- **Matter: `never_redact: list[str]`.** Wire name `neverRedact`.
  - `create()` initialises it to `[]`. On read, a missing value means `[]`.
  - `from_wire` accepts it on POST and PATCH and does only stateless validation (`validate_never_redact`):
    - text, whitespace-normalised, 2-200 characters, at most 200 terms;
    - de-duplicated case-insensitively;
    - a term that fully matches any `PATTERNS` regex gives 422 "always redacted".
  - `create()` and `update()` check against the stored matter, under `lock(mid)` and against the effective merged values. Either kind of PATCH (to `neverRedact` or to `matterNumber`) is caught:
    - **Matter number:** 422 "always redacted" if any never-redact term equals the effective `matter_number`, case-insensitively.
    - **Disjointness:** 422 if any never-redact term equals an entity name or alias in the effective `entities`. The message names the term: "'X' is on the Redaction list; remove it there first."
  - The re-apply path enforces the same disjointness, so E and N are disjoint everywhere and an edit can never be blocked by an overlap the matter page allowed.
  - `update()` compares `fields["never_redact"]` with `m.get("never_redact") or []`. It drops the review only on a real change, so an older matter with no key is not treated as changed.
- **File record: `skip_redaction: bool`.** A missing value means false. Wire name `skipRedaction`.
- **`matter_hash`** adds two keys, each only when it applies:
  - `"skip"`: sorted ids of files with `skip_redaction`, only if there are any;
  - `"never"`: sorted, lowercased `never_redact`, only if the list is non-empty.

  A matter that uses neither keeps today's hash, so existing maps are not invalidated. `PIPELINE_VERSION` is not bumped.
- **`m["map_hash"]` keeps its current meaning:** the hash of the last completed Savant map, written only by `run_send`. No new code path writes it.
- **`review.json`** gains:
  - `"redacted": bool` on each entry of its `files` list (false = sent as is). A missing value means true (older reviews).
  - `"kept": [terms]`: the never-redact terms in effect.
  - `"skipped_names": [file names]`: the files sent as is.
- **New preparation file `model_found.local.json`**: `[[phrase, kind], ...]`, which is what the local model found.
  - It is recorded after the existing fixed-prompt-words filter and before the never-redact filter.
  - It is private (it holds names) and lives and dies with the preparation, like `names.local.json`.
  - It is what makes re-applying edits possible without the model.
  - A re-applied preparation may add entries to it (see `keep`). A fresh Prepare rewrites it from the model.

### Shared active/re-applying guard

- `_refuse_if_active(mid)` raises the existing 409 when `mid in ACTIVE` **or** `mid in _REAPPLYING`.
  - `_REAPPLYING` is a module-level set guarded like `ACTIVE`.
  - Every mutator calls the helper under `lock(mid)`: `begin_map`, `begin_send`, `update`, `delete`, `add_file`, `remove_file`, `set_file_redaction` (new), `discard_review` and `reapply_review`.
  - The `_post_files` pre-body guard in `app/server.py` uses it too, so an upload is refused before its body is read.
- `delete()` refusing during a re-apply prevents a re-apply from recreating a "zombie" `review/` folder inside a deleted matter. The commit step (below) also re-checks that the matter folder still exists.

### Skip redaction (server)

- **`PATCH /api/matters/<id>/files/<fid>`**, body `{"skipRedaction": true|false}`.
  - Errors: a non-boolean value or extra keys give 400; an unknown file gives 404; an active or re-applying matter gives 409.
  - Under `lock(mid)`, `set_file_redaction` checks the guard. If the value is unchanged it returns the matter as is (no review drop). Otherwise it sets the flag, calls `_drop_review`, updates `updated_at` and saves.
  - Returns the matter wire form.
- **`redact_matter`** takes `skipped: Sequence[bool] | None = None` (`None` means none are skipped, so existing callers keep working). For a skipped file:
  - no `model_identifiers` call;
  - the body is returned unchanged, with `spans == []`;
  - log line "Document N: sent as is (redaction skipped)".

  Names found in other files are not applied to it.
- **`run_prepare`** calls `names_model_factory()` only if at least one file is not skipped. A matter whose files are all sent as is prepares with Ollama stopped.
- **`gate()`** gains `skipped: Sequence[bool] | None = None`.
  1. **Prompt integrity (blocking, new):** `prompt == bm.build_slice_prompt(title, join_corpus(headers, redacted_bodies), [])` over **all** files. If not, the problem is "prompt does not match the prepared documents". This keeps `run_send` verifying the real outgoing prompt, including the wrapper.
  2. **Leak check (blocking):** `r.check` runs on `bm.build_slice_prompt(title, join_corpus(non_skipped_headers, non_skipped_bodies), [])`. This covers the wrapper, the title and the redacted files, but not skipped bodies, so dollar amounts, URLs and the like in a statute do not block sending. With no skipped files this is exactly today's check.
  3. **Header, title and file-name checks:** run unchanged on all headers. A skipped file's header and file name are still checked.
  4. **Matter-name/file-stem warnings:** the existing loop runs over non-skipped bodies only.
  5. **Skipped-file warnings (non-blocking)**, added to `review.warnings`. For each skipped file, the gate counts:
     - mentions of every name and alias in `redaction_entities(m)` (so `matter_number` is included), case-insensitive, with the same `(?<![\w-])...(?![\w-])` boundaries `Redactor` uses (escaped, so names ending in punctuation such as "Inc." match);
     - matches of the `EMAIL`, `PHONE`, `ACCOUNT` and `ABN` patterns.

     Example: "Statute.txt is sent as is but contains 3 names from your Redaction list and 2 email addresses." `AMOUNT`, `URL` and `ADDRESS` matches are not counted, because statutes are full of them.
- **`run_send`** re-runs the gate with the flags stored in `review.json` (missing means not skipped). The sent bytes are still exactly the approved `prompt.txt` (the hash check is unchanged).
- **Size:** a skipped file still counts toward `MAX_PROMPT_TOKENS`.

### Never-redact list (server)

- **Where the filter applies.** In `redact_matter` (and in the re-apply path), after the existing fixed-words filter:
  1. `found` is recorded for `model_found.local.json`;
  2. phrases whose lowercase equals a `never_redact` term are dropped before `r.add_names`.

  Matching is on the whole phrase, case-insensitive.
- **User entities are never filtered by the list.** E and N are kept disjoint (see Data), so this never conflicts.
- **Visibility.** The list changes what is *kept*, so each use is visible:
  - `review.kept` lists the terms;
  - the review dialog and `MapPanel` show "Kept as written by you: ...".

### Re-apply edits to a review (server)

**Endpoint: `POST /api/matters/<id>/review/edit`**

- Body: `{"reviewId": "...", "ops": [...]}`, with 1-50 ops. Validation is strict: unknown keys or ops give 400.
- Response: `{"matter": <wire>, "review": <summary>}`.

| Status | Meaning |
|---|---|
| 400 | Malformed body; missing or invalid `reviewId`; malformed op; empty or over-long name; self-merge (including U resolving to T's own entity); unknown merge target |
| 404 | Unknown matter; no live review (`current_review` is `None`) |
| 409 | `busy` (active or re-applying); `stale_review` (review id, review hash or status mismatch); `prepare_again`; `matter_changed` |
| 422 | Term or target is pattern-like or the matter number ("always redacted"); the result fails `validate_entities`, `validate_never_redact` or disjointness; gate problems (`{"problems": [...]}`); over the token cap |

**Ops.** Ops act on copies of the matter's `entities` (E), `never_redact` (N) and the preparation's model findings (F, from `model_found.local.json`). All term comparisons are case-insensitive and whitespace-normalised.

A term is **protected** if it fully matches a `PATTERNS` regex, equals `matter_number`, or its placeholder kind in the current preparation is a pattern kind (`EMAIL`, `URL`, `ABN`, `ACCOUNT`, `PHONE`, `ADDRESS`, `AMOUNT`).
- `keep`, `kind` and `merge` on a protected term give 422 "always redacted".
- `merge` also checks `into`.

The ops:
- **`{"op":"keep","term":T}`**
  - Find T's kind: the kind of the entity that holds T (as its name or an alias), else its `names.local.json` kind.
  - If T is an entity's name with no aliases, remove that entity.
  - If T is an entity's name and the entity has aliases, promote the first alias to be its name, so the other spellings stay redacted.
  - Remove T from every entity's aliases.
  - Add T to N.
  - If T came from E and `[T, kind]` is not already in F, append it to F. While T is in N the never-redact filter drops it, so nothing changes in this review. An `unkeep` of T in a later edit of the same preparation re-redacts it, so undo does not fail open. A fresh Prepare rebuilds F from the model.
- **`{"op":"unkeep","term":T}`**
  - Remove T from N. If T is not in N, the op does nothing.
  - If T is in F, the next rebuild redacts it again.
  - If T is not in F (it was kept on the matter page and the model never reported it), it simply stops being kept. The UI says "No longer kept; add it to the Redaction list to redact it" in that case (the response lists such terms in `unkeptUnredacted`).
- **`{"op":"add","name":S,"kind":K}`**
  - S must be 2-200 characters and K must be in `ENTITY_KINDS`; otherwise 400.
  - Strip S from other entities' aliases and from N.
  - Upsert the entity named S with kind K. Existing aliases are kept.
- **`{"op":"kind","term":T,"kind":K}`**
  - If T is an entity's name, set its kind to K.
  - If T is only an alias of an entity, move it out of that entity's aliases into a new entity `{name:T, kind:K, aliases:[]}`.
  - Otherwise create that entity.
  - Remove T from N.
- **`{"op":"merge","term":T,"into":U}`**
  - `T == U` gives 400.
  - Resolve U: first the entity in E whose name or alias is U, otherwise the current preparation's `names.local.json` entry (create the entity with that kind). If neither has it, 400.
  - If U resolves to the entity whose name or alias is T, 400 (already the same identifier).
  - If T is an entity, carry its aliases onto U and remove that entity.
  - Strip T from every other entity's aliases and add T as an alias of U.
  - Remove T, U and every carried alias from N.

After all ops:
- run `validate_entities(E')` and `validate_never_redact(N')`;
- check the matter number against N';
- check that E' and N' are disjoint (the same rule as `update()`).

If any of these fail, the whole request is refused and nothing changes.

**Procedure: `reapply_review(mid, review_id, ops)`**

1. **Snapshot (under `lock(mid)`):**
   - `_refuse_if_active(mid)` (409 `busy`).
   - `rev = current_review(mid)`. If it is `None`, answer 404.
   - Answer 409 `stale_review` if any of these hold:
     - `rev["review_id"] != review_id`;
     - `map_status` is not in (`awaiting_review`, `failed`);
     - `rev["matter_hash"] != matter_hash(m, rev["names_model"])`.

     Editing is allowed while `failed`, so a review that stays open after a failed send can still be edited.
   - Require `model_found.local.json` in the preparation (else 409 `prepare_again`; the UI falls back to a full prepare).
   - Snapshot the matter, its `updated_at`, its `matter_hash` and the review id. Add `mid` to `_REAPPLYING`. Release the lock.
2. **Apply ops** to copies of E, N and F, then validate as above.
3. **Rebuild.**
   - Build a `Redactor` from `redaction_entities(m2)`, add F' minus N', and redact the non-skipped bodies (skipped bodies are passed through as in `redact_matter`).
   - Build the prompt.
   - Recompute `name_labels` exactly as `run_prepare` does from the redactor and the saved model labels. If `run_prepare` derives it only from model output, carry the previous file forward unchanged.
   - Run `gate` (with the skip flags and the new skipped-file warnings) and the token cap.
   - Compute `new_hash = matter_hash(m2, rev["names_model"])`.
   - Any gate problem or exception means nothing is written; the old review and matter stay as they were.
4. **Stage (outside the lock):** `_stage_preparation(mid, payload)` writes every file into a temporary folder and renames it to `review/<new_rid>`, without touching `current`. Every file is written:
   - `prompt.txt`;
   - the map;
   - `name_labels.local.json`;
   - `names.local.json`;
   - `spans.local.json`;
   - `model_found.local.json` (F');
   - `files/*`;
   - `review.json`, with `matter_hash: new_hash`, `names_model`, `kept`, `skipped_names` and per-file `redacted`.
5. **Commit (one `with lock(mid):` block):** `_commit_preparation(mid, new_rid, expect=snapshot, save=...)`.
   - Check that the matter folder still exists, that the matter equals the snapshot (`updated_at` and `matter_hash` unchanged), and that `current` still names `review_id`. If not, delete `review/<new_rid>` and answer 409 `matter_changed`; the old review stays intact.
   - Save the matter: E', N', `updated_at`, `map_status = "awaiting_review"`, `map_error = None`. **`m["map_hash"]` is not touched.** It still names the last completed Savant map, so `askable()` and the unchanged-matter cache check keep working if this review is later discarded.
   - Atomically replace `review/current` (write a temporary file, then `os.replace`).
   - Run `_clean_review_dir` last.

   If saving the matter raises, `current` has not moved, so the old review stays live. Delete the staged folder.
6. **Finally:** always remove `mid` from `_REAPPLYING` and remove a staged folder that was not committed.

Notes:
- The local model is not called.
- The new review has a new id, so an older `reviewId` can never be approved (`begin_send` already enforces this).
- `begin_send` compares `review.json["matter_hash"]` with the matter's current hash, which now includes E' and N'.
- Placeholder numbers may change between reviews; the UI re-reads them.
- `run_prepare` and `reapply_review` both build their payload with one shared `_assemble_preparation(...)` and write it through `_stage_preparation` and `_commit_preparation`.
  - `run_prepare` keeps its current status checks and its current matter fields in its commit. Like today, it does not write `map_hash`.
  - `_write_preparation` becomes a thin wrapper, or is removed if it has no other callers.
  - This way the two paths cannot drift.
- **Timing check:** the operation is synchronous (one HTTP request). Time it on a 2 MB non-skipped synthetic file with 200 names. If it takes more than 15 s, run it as a job like prepare instead.
  - **Result:** 2 MB / 200 names took 21.2 s to re-apply, against 22.1 s for a full prepare of the same input. Over the 15 s line, but no slower than prepare itself, so the endpoint was kept synchronous. A job can be added later if this proves too slow in use.

### Review wire format

Existing fields keep their names, types and meanings; all additions use new keys.

- **`review_file` (`GET .../review/<fid>`):**
  - The top-level `redacted` stays the body text string.
  - The nested `file` object gains `redacted: meta.get("redacted", True)`, present even when `tooLarge` is true.
  - For a skipped file, the original text is returned on both sides with no spans.
  - Each mark gains `source`:
    - `"pattern"` if the placeholder kind is a pattern kind;
    - `"matter_number"` if the canonical equals `matter_number`;
    - `"list"` if it matches an entity name or alias in the matter;
    - else `"model"`.
- **`GET .../review`:** the per-file entries come from `review.json["files"]`, each with `redacted` (bool; missing → true).
- **`_review_summary`** (used in the matter wire and in the edit response):
  - keeps `files` as an integer count;
  - gains `skippedFiles` (count), `skippedFileNames` and `kept` (terms).
- **`search_review`:**
  - Each `files[i]` keeps `redacted` as an integer hit count and gains `skipped: bool`.
  - `totals` keeps exactly `{"original", "redacted"}`. `totals["redacted"]` counts hits in redacted files only; with no skipped files this equals today's value, so the existing assertions in `tests/test_matters.py` (`:678`, `:682`, `:789`) hold unchanged.
  - New top-level `asIsHits`: hits in files sent as is.

### Web app

**Upload notices**
- **`lib/uploadNotices.ts`** is pure, with no runtime imports, and unit-tested:
  - `noticeFor(result)` returns `null` for `ok` or `duplicate`; duplicates keep their existing toast. Otherwise it returns `{name, reason}`:
    - status 422 with "no extractable text": "No readable text: it looks like a scanned or image-only PDF. OCR is not supported yet; import a text version."
    - 415: "This file type is not supported. Use PDF, Word, text, HTML or XML."
    - 413: "Too large (limit 50 MB)."
    - otherwise: the server's message.
  - It exports a plain in-memory store keyed by matter id:
    - `record(mid, results)`: adds notices, and a successful import of the same name removes its notice;
    - `dismissAll(mid)`, `clear(mid)`, `subscribe`, `get`.
- **`useUploadNotices(mid)`**, a thin React hook in `lib/matters.ts` (or a `hooks/` file), wraps it with `useSyncExternalStore`.
- **The matters store** calls `record` inside `addFiles`, so both `MatterDetailView` and `App.tsx` `handleCreateMatter` / `MatterDialog` are covered. `deleteMatter` calls `clear(mid)`.
- **`MatterDetailView`** shows the notice under the case-files list (always visible, not a toast), with a "Dismiss" button. Toasts stay.

**Case-file redaction control (client matters only: `isPrivate` is true)**
- File rows get a *Redaction* control: "Redact" or "Send as is".
- Choosing "Send as is" opens a confirm dialog: "This file will go to Savant exactly as it is, with no names or details removed. Use this only for public text such as statutes, regulations and published decisions." It has a confirm button.
- Choosing "Redact" needs no confirmation.
- The control is disabled while the matter is busy.
- A "Statute / Regulation" file in a client matter shows a one-line hint offering the control.
- The row shows a "Sent as is" badge when the setting is on.
- Pre-mapped public authorities show neither the control nor the hint.

**`MapPanel` (matter page)**
- Next to its "Approve and send" button, it shows "Sent without redaction: <skippedFileNames>" and "Kept as written by you: <kept>" when non-empty, in addition to the warnings it already renders.
- The disclosures appear whichever Approve surface is used.

**Review dialog**
- **Footer**, above Approve:
  - renders `review.warnings` (new: the dialog does not show them today);
  - "Sent without redaction: ...";
  - "Kept as written by you: ...", where each term has a remove (undo) button that calls the `unkeep` op. If the response lists the term in `unkeptUnredacted`, show the follow-up hint from the `unkeep` op.
  - When any files are skipped, the footer disclaimer reads: "Files sent without redaction go to Savant exactly as shown."
- **File list:** uses the `GET .../review` per-file `redacted` flag to show "Sent as is" instead of a replacement count. Opening such a file shows a banner: "Not redacted. This file is sent exactly as it appears."
- **Search:**
  - "Still in the redacted text N times" uses `totals.redacted`.
  - `asIsHits` is shown separately as "N times in files sent as is (not redacted)", and per-file rows with `skipped` are labelled the same way.
  - The "Add to the redaction list" suggestion is based on `totals.redacted` only.
- **`IdentifierPanel` rows** get a menu:
  - *Keep as written*: an inline confirm saying "This text will be sent to Savant as written."
  - *Change type*: a kind picker.
  - *Merge into...*: a picker over the other text identifiers in the panel, excluding identifiers of the same entity.

  Rows with source `pattern` or `matter_number` show a lock and no menu.
- **Add from the search box** (`addTerm`) now sends the `add` op and keeps the dialog open, with updated helper copy ("Added. The review has been updated; approve the new version."). It closes and falls back to a full re-prepare only on 409 `prepare_again`.
- **While an edit request is in flight:** identifier actions, Add, the undo buttons and Approve are disabled, and a spinner shows.
- **On success:** the matter is refreshed and the dialog stays open. `selected` is preserved across `reviewId` changes when that file id still exists in the new review (the reset at `:443-446` becomes conditional). The search term is kept.
- **On error:**
  - 404 or 409 `stale_review` / `matter_changed`: re-read and show a message.
  - 422: show the problems.

**Matter page Redaction list editor**
- Gains a second list, "Kept as written", with remove buttons and an add field. Both use PATCH `neverRedact`.
- A 422 is shown inline. Examples: the term is on the Redaction list, or it is the matter number or pattern-like.

**`lib/matters.ts`**
- Types:
  - `Matter.neverRedact`, `CaseFileItem.skipRedaction`;
  - `ReviewMark.source`, `ReviewFileMeta.redacted`;
  - the per-file `redacted` on the review files list;
  - the summary fields `skippedFiles`, `skippedFileNames` and `kept`;
  - the search additions `files[i].skipped` and `asIsHits`;
  - the edit response, including `unkeptUnredacted`.
- Existing field types are unchanged.
- Helpers: `editReview()` and `setFileRedaction()`.

**Build**
- Rebuild `app/web/dist/` and commit it with the change (it is the shipped app).

## Invariants and failure modes

- **Nothing private is sent that the user did not approve.**
  - Sending still goes through `begin_send` (matching review id and `review.json` matter hash, unchanged `prompt.txt`) and the gate.
  - The gate now also checks that the prompt matches the prepared documents.
  - Every edit creates a new review that must be approved again.
- **Map provenance is unchanged.**
  - `m["map_hash"]` is written only by `run_send`, as today.
  - Prepare and re-apply record their hash only in `review.json`.
- **Skip is explicit and loud.**
  - It is off by default and needs confirmation to turn on.
  - It is offered only in client matters.
  - It is named on both Approve surfaces (review dialog and `MapPanel`).
  - Warnings appear when a skipped file contains names from the Redaction list, the matter number, emails, phone numbers, accounts or ABNs.
  - It can be misused, but it cannot happen silently.
- **Keep reduces protection by design, and undo restores it.**
  - Keep only removes redaction of what the user selected, and other spellings of a kept entity stay redacted.
  - A kept Redaction-list term is recorded in F, so `unkeep` in the same preparation re-redacts it.
  - The list is visible and reversible.
  - Pattern identifiers and the matter number cannot be kept.
- **E and N are always disjoint.** Both the matter page and the review edit enforce this, so neither can leave the other unusable.
- **A failed edit leaves the old review intact.**
  - The new preparation is staged completely before anything moves.
  - The matter check, the matter save and the `current` swap happen in one locked block, in that order.
  - Any failure before the swap deletes the staged folder and leaves the old review and matter untouched.
- **Legacy reviews** (no `model_found.local.json`) fall back to a full prepare.
- **Concurrency.** `_refuse_if_active` checks both `ACTIVE` and `_REAPPLYING` in every mutator, including `delete`, the file PATCH and the upload pre-body guard. Edits, approve, discard, file changes, deletion and prepare are therefore mutually exclusive. A stale review id answers 409, and the UI re-reads.
- **Hash compatibility.** Matters with no skip flags and an empty never-redact list keep their existing hash, so no map is invalidated, and `[]` versus a missing value is not a change.
- **Wire compatibility.** No existing response field changes name, type or meaning.
- **False-negative watch.** A name removed from E may have been what stopped the model from labelling a phrase. After "keep", re-applying uses only F. That is the intended meaning of removing it.

## Tests

Python tests in the style of `tests/test_matters.py`, with a fake name model and a fake Savant (no Ollama, no key). The existing tests must pass unchanged.

**Skip**
- The name model is never called for a skipped file (call counter).
- When all files are skipped, `run_prepare` succeeds with a factory that raises.
- The skipped body is unchanged in the prompt, and `replacements == 0`.
- Amounts, URLs and emails inside a skipped file do not trip the gate, while a leak in a redacted file still does.
- Entity names and the matter number inside a skipped file give a warning, not an error, including a name ending in "Inc.".
- The matter-name/file-stem warning does not fire for skipped files.
- A tampered prompt fails the new prompt-integrity check.
- `run_send` sends the approved bytes, and the gate re-runs with the stored flags.
- Toggling changes `matter_hash` and drops the review; a no-op toggle does not drop it.
- A matter with no skip flags and no never-redact list hashes exactly as before (frozen expected value).

**PATCH file route**
- Boolean only; 404 for an unknown file; 409 while active and while re-applying.
- The review is dropped and the status becomes `needs_remap`.

**Guards**
- `delete`, the file PATCH and upload are refused while `_REAPPLYING`.

**Never-redact**
- Validation and wire form. A pattern-like term gives 422.
- The matter-number check gives 422 both when PATCHing `neverRedact` alone and when PATCHing `matterNumber` to an existing kept term.
- E/N overlap gives 422 on PATCH, from either side.
- A found name on the list is not redacted.
- The list is part of the hash.
- `update()` drops the review on a real change, and not for `[]` versus a missing value.
- `create` initialises it to `[]`.

**Re-apply**
- Each op (keep, keep of an entity with aliases, unkeep, add, add of an existing alias, kind on an alias, merge), with the name model factory set to raise if called.
- Keep then unkeep of a Redaction-list term (absent from the model findings) in two consecutive edits re-redacts it.
- Unkeep of a term that is not in F returns it in `unkeptUnredacted`.
- Merge carries aliases over, strips T from other aliases, and removes T, U and the carried aliases from N.
- Self-merge gives 400; U being an alias of T's own entity gives 400; an unknown target gives 400.
- Pattern and matter-number terms or targets give 422.
- Status codes:
  - missing or invalid `reviewId` gives 400;
  - no live review gives 404;
  - an old id, a hash mismatch or a wrong status gives 409 `stale_review`.
- The new review has a new id.
- Placeholders are consistent after a merge.
- A legacy review answers 409 `prepare_again`.
- Re-applying works from `failed` status and resets it to `awaiting_review` with `map_error` cleared.
- `m["map_hash"]` is unchanged after a re-apply, while `review.json["matter_hash"]` equals the new `matter_hash`. After a re-apply followed by a discard, `askable()` and the cache check behave as before the edit.
- A gate failure leaves the old review live and the matter unchanged.
- A matter changed between snapshot and commit gives 409, leaves the old review intact, and leaves no staged folder.
- A failure while saving the matter in commit leaves the old `current`.
- `name_labels.local.json` and `model_found.local.json` are present in the new preparation, and a second consecutive edit works.
- A concurrent edit and approve are refused.
- Approving after an edit sends only the new prompt.
- `_REAPPLYING` is cleared after an error.

**Review wire**
- `source` values, including `matter_number`.
- `file.redacted` is false for a skipped file (also when `tooLarge`), while the top-level `redacted` is still a string.
- `GET .../review` per-file `redacted`.
- The summary still has `files` as a count, plus `kept`, `skippedFiles` and `skippedFileNames`.
- `search_review`:
  - `files[i].redacted` is still an int and `files[i].skipped` is present;
  - `totals` keys are unchanged;
  - `asIsHits` counts hits in skipped files;
  - with no skipped files the response matches today's apart from the new keys.

**Node (`node --test`)**
- `uploadNotices` mapping, including duplicate → `null`.
- Store de-duplication, removal on a later success, `dismissAll` and `clear`.

**Whole suite**
- `python -m unittest discover -s tests`, `pnpm typecheck`, `pnpm build` (or the equivalent commands found in pre-implementation verification).

**Manual smoke test (synthetic data only)**
- A 3.5 MB synthetic statute set to send as is, plus a short agreement: prepare finishes in seconds, with no name-model call for the statute.
- Keep, change type, merge, add and undo-keep work in the review, which keeps the selected file.
- Both Approve surfaces show the disclosures.
- The redaction control is absent on public authorities.
- The notice appears for an image-only PDF and an unsupported file, both from the matter page and from the new-matter dialog.

## Out of scope

- OCR (Plan 3).
- Changes to name finding, matching or the keep-list of common words (Plan 2).
- Removing or retyping pattern placeholders or the matter number.
- Un-redacting single occurrences.
- Editing redacted text by hand.
- Keeping the upload notice after a page reload.
- Automatic detection of "public" files.
