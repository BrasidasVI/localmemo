# Plan: recoverable redaction (self-repair, fix it in the document, never start over)

## Context

Client matters are redacted on this machine, checked by a final leak check, reviewed by the user, and only then
sent to Savant. When the leak check finds a problem, `run_prepare` throws the finished redaction away, sets the
matter to `failed`, and offers only **Retry**. Retrying re-runs the local model over every file and, because
redaction is deterministic, fails the same way. The user cannot see, reach or fix the text that caused it.

This happened with a real matter: a bare web address containing a redacted name ("Visit Acme.com") became
`[PARTY_1].com`, which the leak check refuses. Other inputs reach the same dead end today (all reproduced):

| Input | Result | Can the user fix it? |
|---|---|---|
| `help@Acme` (address without a TLD), "Acme" redacted | blocked: `help@[` | only by guessing |
| `follow @widgets. Then` (a handle at the end of a sentence) | blocked: `@widgets.` | only by guessing |
| a case file named `Document 1.pdf` | blocked: "a header … contains … a file name" | no |

**Owner's requirements (decided):**
1. This class of block is resolved automatically and does not come back.
2. When something is still blocked, the user fixes it themselves: opens the document at the problem, redacts what
   is needed, and continues with the redaction already generated. They never depend on the maintainer.
3. The user does not start over.

### Baseline

This plan builds on work in progress that is not yet committed in the owner's repository. The review checkout
includes it. All of it is tested:

- `harness/redact.py`: `Redactor._join_domains` replaces a whole bare web address (`Acme.com`, `eu.acme.com/a`)
  with one `[URL_n]`. `Redactor.leaks(text) -> [(problem, (start, end) | None)]` gives `check()`'s problems with
  positions. It matches on a copy of the text where each placeholder is replaced by `\x00` characters
  (`texts[0]`). `check()` returns `[p for p, _ in self.leaks(text)]`, with unchanged wording.
- `harness/matters.py`: `LeakBlocked(RuntimeError)` with `items`; `leak_items(r, files, bodies, red_bodies, spans,
  skipped)` returning `{fileId, file, reason, line?, original?, redacted?, term?}`; `_original_range(spans, start,
  end)` maps a redacted range to the original; `_line_at` cuts a line to about 240 characters; stored as
  `m["map_problems"]`, on the wire as `mapProblems`.
- `harness/matters.py` OCR review: `review_ocr_line` corrects a line of a file's stored text; `matter_hash`
  includes `edited` (file id -> sha256 of the corrected text).
- `MatterDetailView.tsx` `MapPanel` lists `mapProblems` with a "Redact “term” everywhere and retry" button, which
  still re-runs the model.
- Unrelated uncommitted changes by the owner (welcome screen, fonts, `index.css`, favicon, `package.json`) must be
  left as they are.

## Goal

1. **Self-repair.** Whatever the leak check finds *inside a document* is redacted by widening, then checked again.
   The review tells the user which places were widened.
2. **A blocked redaction is kept.** It opens in the existing Review dialog at the problem. Approve stays disabled
   until the list is empty.
3. **Exact redaction.** The user can select any text in the review and redact exactly that. They can also redact
   the whole line of a problem with one click, which always clears the problem (proof in section 4).
4. **No starting over.** Edits never call the local model. A later prepare reuses the labels the model already gave.
5. **Say when the server is out of date.** The page says so when LocalMemo's code changed after it started. (The
   owner retried twice against a server started before the fix; nothing on the page showed it.)

### Out of scope

- Any "send anyway" or "ignore this problem" control. The leak check stays the gate; the way past it is to redact.
- Changing what the leak check treats as a problem, except the false positive in section 5.
- Redacting inside files set to "Send as is".
- Placing highlights on the original PDF pages. "The document" is the extracted text the dialog already shows.

## Invariants (must hold after every step)

- **I1** Text with a known problem is never sent. Three separate layers: a blocked preparation has no
  `prompt.txt`; `begin_send` refuses it; `run_send` runs `gate()` again on the approved bytes.
- **I2** Self-repair and exact redaction only ever *add* coverage: every original character replaced before is
  still replaced after. Neither can un-redact anything.
- **I3** `restore(redacted) == original` for every file, as today.
- **I4** Private text (problem lines, exact redactions) stays under `matters/` and on the loopback API. It is never
  put in job events, warnings, the console or exception messages.
- **I5** Matters and reviews on disk from before this change keep working. The hash of a matter that uses no exact
  redactions does not change, so nothing already mapped has to be mapped again.
- `app/server.py` stays standard-library only and loopback only, with its Host and Origin guards. No new
  dependencies. `PIPELINE_VERSION` is not bumped.

## Step 0: verify before editing

Before any edit, confirm that the checkout matches this plan and record the baseline:

- Symbols:
  - `harness/redact.py`: `Redactor.leaks` (and its local `pattern_kinds`), `Redactor.restore`,
    `Redactor.from_saved`, `Redactor._placeholder`, `_by_value`, `PLACEHOLDER`, `PATTERNS`.
  - `harness/matters.py`: `PATTERN_KINDS` (built from `redact.PATTERNS`), `MAX_LEAK_ITEMS`, `gate`, `leak_items`,
    `_original_range`, `_line_at`, `align_rows`, `LeakBlocked`, `run_prepare`, `begin_send`, `run_send`,
    `reapply_review`, `validate_ops`, `_op_text`, `search_pattern`, `search_review`, `review_file`,
    `_review_summary`, `matter_hash`, `from_wire`, `MAX_COMPARE_CHARS`.
  - `app/server.py`: `environment()`, `MAX_JSON_BYTES`.
  - Web: `EnvironmentInfo` (`app/web/src/lib/types.ts`); `MapPanel` and the header badge
    (`MatterDetailView.tsx`); `DiffView`, `DiffRow` and `LineText` (`ReviewDialog.tsx`); the `review_ready` toast
    and `refresh()` (`app/web/src/lib/matters.ts`); the `QueryClient` defaults (`app/web/src/main.tsx`).
- Run the full Python suite (`python -m unittest discover tests`) and every `node --test app/web/tests/*.test.mjs`
  file, and note the result. Run `npx tsc --noEmit` (or the project's build) in `app/web` to confirm it
  type-checks.
- Read the existing tests that this change will touch (listed under Tests) so their updates are deliberate.

If anything differs, adjust this plan before editing.

## Design

### 1. Overlays: one mechanism for self-repair and exact redaction (`harness/redact.py`)

Add a pure function:

```python
def overlay(original, spans, ranges, placeholder) -> tuple[str, list[span]]
```

It works in this order:

1. **Drop** every range lying wholly inside one existing span (it is already redacted). This happens *before* any
   merging, so an exact redaction "Acme" inside `[PARTY_1]` ("Acme Robotics, Inc.") leaves `[PARTY_1]` untouched.
2. Unite each remaining range with every span it overlaps and every other remaining range it overlaps or touches,
   until nothing changes.
3. Each union becomes one span whose placeholder is `placeholder(original[start:end])`. Spans that no union
   touched are kept exactly as they were (same placeholder, same positions in the original).
4. The redacted text and all red positions are rebuilt from the original and the final spans.

Because unions only grow, I2 holds by construction. `redact_spans` itself is not changed.

**Placeholders.** Overlay values use a new kind, `TEXT` (`[TEXT_1]`), allocated by `Redactor._placeholder`. Unlike
names, a `TEXT` value is stored and keyed **exactly** (case, spacing and line breaks), because restore must give
back the original. `_by_value` uses the raw value as its key for `TEXT`, in both `_placeholder` and `from_saved`.
`TEXT` is not added to `redact.PATTERNS`, so it stays out of `PATTERN_KINDS` (`harness/matters.py`, built from
`PATTERNS`) and out of `leaks()`'s local `pattern_kinds`.

**Restore in one pass.** A `TEXT` value can contain text that looks like a placeholder, for example a document that
literally says `[URL_1]`. Today's `restore()` replaces placeholders one after another, so such a value would be
expanded twice. Change it to a single pass:
`PLACEHOLDER.sub(lambda m: self.table.get(m.group(0), m.group(0)), text)`. For existing tables, where no value
contains a placeholder, the result is identical; a test pins this.

**The check covers exact redactions.** `leaks(text, exact=())` also reports each exact-redaction string still
present in the text, with its position, as "text you chose to redact is still readable here". It searches only
the copy with placeholders blanked out (`texts[0]`), so an entry such as `TEXT`, `PARTY` or `_1` never matches a
placeholder.

At send time `from_saved` has the table and `review.json` lists the user's entries (`exact`), so the same check
runs there. Values made by self-repair are *not* checked this way: a token widened in one place ("@widgets.") may
be harmless elsewhere.

**Every occurrence.** Today `leaks()` reports only the first occurrence of each name, so one self-repair round
could fix only one occurrence per name and file. Change it to report **every** occurrence. The cap is 200
occurrences *per distinct message* per file, so every distinct problem message is always reported at least once
(section 4 relies on this). `check()` removes duplicate messages, so its result stays the same.

### 2. Exact redactions (`harness/matters.py`)

- New matter field `exact_redactions: list[str]`. Each entry is a literal string, matched case-sensitively with no
  word boundaries, at **every** occurrence, in every file that is not sent as is. Storing text rather than
  positions means entries survive a re-prepare, an OCR correction or a new file.
- **One validator, `_exact_text(v)`**, used for the matter field, the `exact`/`unexact` ops and the literal search.
  It does **not** go through `_op_text`, which collapses spaces and caps at 200. Rules:
  - The value must be a string.
  - `\r\n` and `\r` become `\n`, and `\x00` is removed.
  - Leading and trailing whitespace is stripped; internal whitespace and line breaks are kept as they are.
  - The result must be 2 to 5,000 characters and contain a letter or digit.
- List limits: at most 200 entries and at most **100,000 characters in total**; duplicates are removed
  case-sensitively.
  - The total keeps every `PATCH /api/matters/<id>` body well inside `MAX_JSON_BYTES`, which stays at 256 KiB:
    100,000 characters plus JSON escaping and the rest of the matter stays under it.
  - Going over either limit gives a 400 with a plain message: "Too much exact redaction text; remove some
    entries, or redact a shorter phrase instead".
- Exact redactions are applied after `redact_spans`, as overlay ranges, by one shared helper used by both prepare
  and re-apply:

```python
def _redact_bodies(r, bodies, skipped, exact) -> (red_bodies, spans, repaired)
```

- `matter_hash` adds `"exact": sorted(list)` only when the list is not empty (I5).
- On the wire the field is `exactRedactions`. `create`, `from_wire` and `update` accept it through `_exact_text`,
  so the matter page can list and remove entries. As with the other lists, changing it drops the review.
- An entry that no longer occurs in any file adds a review warning, so an OCR correction cannot silently disable
  one. The warning names the entry's position, not its text ("Exact redaction 3 in the list no longer matches any
  file…"), because warnings are also sent as job events (I4).

### 3. Self-repair (`_redact_bodies`)

After redacting and applying exact redactions, for each file that is not sent as is:

1. `found = r.leaks(red_body, exact)`. If empty, the file is done.
2. For each problem with a position, map it to the original (`_original_range`) and widen it to the whole run of
   non-space characters at both ends.
3. Overlay those ranges, record `{fileId, line, start, end, reason}` in `repaired`, and repeat from step 1, at most
   5 rounds.

Whatever remains (no position, or still found after 5 rounds) is a problem for the user (section 4).

- `gate()` still runs afterwards and decides the same things it decides today. Self-repair cannot approve anything.
- **Not hidden from the user.** The review gets `repaired`, and the dialog shows "The final check widened the
  redaction in N places" with links to each, so over-redaction is visible.
- Cost: one more `leaks()` pass per redacted file. Files sent as is (the large ones) are skipped, as in `gate()`.

### 4. Keeping a blocked redaction

**`gate()`.** It keeps its return value `(problems: list[str], warnings)` and its existing positional parameters
`(m, r, prompt, title, headers, redacted_bodies, skipped=None)`, gaining only a keyword `exact=None`. Callers and
tests that patch `matters.gate` keep working. It needs neither the original bodies nor the spans. It combines
three parts:

- `gate_frame(m, prompt, title, headers, redacted_bodies)` makes sure everything in the prompt outside the document
  bodies is fixed template text:
  - the prompt equals `bm.build_slice_prompt(title, join_corpus(headers, redacted_bodies), [])`;
  - the title is `TITLE`;
  - each header fully matches `HEADER`;
  - the private-string test runs on the title and on headers that do not match (section 5).
- **Per-document messages:** for each redacted body not sent as is, the messages of `r.leaks(red_body, exact)`.
  Only the redacted bodies are needed.
- The whole-prompt `r.check(checked)` (names and patterns, no exact strings) stays as today.

Exact redactions are checked only per body, never against the template or headers. So an entry like "in",
"Client" or "JSON" cannot match the fixed instructions.

`gate()` returns the frame problems, the whole-prompt problems and the per-document messages, without duplicates.

**`gate_documents()`.** `gate_documents(r, files, bodies, red_bodies, spans, skipped, exact)` is called by
`run_prepare` and `reapply_review`, which have the bodies and spans. It returns
`(items, problems_more, doc_messages)`:

- `items`: the problem items (schema below), at most `MAX_LEAK_ITEMS` (50);
- `problems_more`: how many items the cap left out;
- `doc_messages`: the **uncapped** set of every problem message found in any file not sent as is. It is built from
  the same `r.leaks(red_body, exact)` calls that `gate()` makes, so the two always agree.

**How `run_prepare` and `reapply_review` decide.** They call `problems, warnings = gate(..., exact=exact)` and
`items, problems_more, doc_messages = gate_documents(...)`, then compute
`frame = [p for p in problems if p not in doc_messages]`.

Because `doc_messages` is uncapped, a matter with more than 50 document problems (for example 50 in one file and
one more in another) is still classified as blocked, never as a LocalMemo fault.

- **`frame` not empty: a hard failure**, as today. This covers:
  - the template checks;
  - a whole-prompt match that no single document shows. `join_corpus` puts a header between documents, so this
    should not happen. It is treated as a LocalMemo fault rather than guessed onto a document;
  - the model being unavailable;
  - the prompt being over the size limit.

  `run_prepare` ends in `failed`, with a message saying this is a LocalMemo fault and what to report, and no
  private text. `reapply_review` answers 422 and changes nothing, **even when the live review is blocked**.
- **`frame` empty and `doc_messages` not empty: blocked** (below).

**Problem item schema.** Stored in `review.json` as `problems`. These hold private text (I4).

| Field | Meaning |
|---|---|
| `fileId`, `file` | the file |
| `reason` | plain-language reason (`_leak_reason`) |
| `problem` | the check's internal message, for matching; not shown |
| `start`, `end` | the problem's range in the **original** text *before* widening (for the highlight); absent if the check gave no position |
| `line`, `endLine` | 1-based line of `start`, and of `max(start, end - 1)` (as `align_rows` does), so an exclusive `end` sitting on a line break does not pull in the next line |
| `original`, `redacted` | display snippets from `_line_at` (truncated, may hold `…`); never sent back as a redaction |
| `term` | the widened token: an exact slice of the original with only surrounding punctuation trimmed and **no** whitespace collapsing; present when it is 2 to 5,000 characters and passes `_exact_text` |
| `lineText` | the exact, untruncated original text of every line from `line` to `endLine`, joined by `\n`; present when it is at most 5,000 characters and passes `_exact_text` |

`leak_items` is rewritten into `gate_documents` to produce this schema. It no longer moves `start`/`end` while
widening; widening uses local variables.

A review keeps at most 50 items, as now. `problems_more` is stored as `problemsMore`. A review is **blocked** while
`problems` is not empty or `problemsMore > 0`. After each edit the items are recomputed, so the remaining problems
come into the list as earlier ones are fixed.

**Storage.** `run_prepare` no longer raises when only document problems remain. It writes the preparation as usual
and adds `problems`, `problemsMore`, `repaired` and `exact` (the list used) to `review.json`.

- If the review is blocked, **no `prompt.txt` is written** and `prompt_sha256` is null.
- `map_status` becomes `awaiting_review` as usual. Restarts (`recover_stale`), `askable`, `discard` and the dialog
  keep working with no new status.
- The job event is `review_ready` with `blocked: true` and a count, with no text.
- `LeakBlocked`, `map_problems` and `mapProblems` are removed; nothing released uses them.

**Send.** `begin_send` refuses with 409 `blocked` when the review is blocked. It does this *before* `_prompt_ok`,
which would otherwise treat the missing prompt as tampering and drop the review. `run_send` is unchanged except
that it passes `exact` to the gate.

**Edit without the model.** Extend `reapply_review`. It keeps calling `matters.gate`, so the existing
`test_a_gate_failure_changes_nothing` still applies.

- New ops: `{"op": "exact", "text": str}` adds to `exact_redactions`, and `{"op": "unexact", "text": str}` removes
  from it. `validate_ops` checks both with `_exact_text`, and the text is compared after normalising.
- If the live review is **blocked**, a result whose only problems are document problems is saved as the new live
  review, with the remaining problems. Today such a result is refused, so a matter with two problems could never
  be fixed one at a time. Frame problems and `MAX_PROMPT_TOKENS` still give 422.
- If the live review is **clean**, an edit that would create a problem self-repair cannot clear is refused (422) as
  today, and the clean review stays approvable.
- The existing snapshot and `_REAPPLYING` rules are kept.

**Whole line: why it always works.** "Redact the whole line" sends `lineText` as one exact redaction.

- Every pattern and name match behind the problem lies within those lines, so the overlay contains it and the
  problem text is replaced by `[TEXT_n]`.
- A new problem would need a match across the edge of the placeholder. The characters at the edges are line breaks
  or the ends of the file, and none of the "left over" expressions (`x@[`, `].com`, `@x.`) can cross a line break.
- When `lineText` is absent (over 5,000 characters), the button falls back to `term`. When both are absent, the row
  offers only "Select text in the document to redact it".

A property test covers this (Tests).

**Problems with no position** (for example a match found only after Unicode normalisation): the row shows the file
and the reason. Clicking it opens the file without scrolling, and the line and term buttons are hidden. The user
fixes it with Select to redact or with the matter's Redaction list.

### 5. The header false positive

`gate()` refuses a header containing a private file name. Headers are built from a fixed template and already
checked against `HEADER`, so a file called "Document 1.pdf" is refused only because its name equals template
wording.

In `gate_frame`, skip the private-string test for a header that **fully** matches `HEADER` (`HEADER.fullmatch`).
Such a header's only variable parts are a number and a fixed category. The title keeps the test, and a header that
does not match still blocks.

### 6. Reusing the model's labels (`harness/name_classify.py`, `matters.py`)

- `classify(model, items, batch, cache=None)`: `cache` is a dict keyed by the tuple `(phrase, sentence)`, with a
  label as the value. Items found in the cache are not sent.
  - Only labels the model actually returned *and* that are in `LABELS` are stored. The "missing or unreadable means
    redact" fallbacks are never cached, so a bad reply is asked again.
  - The cache is passed down `run_prepare -> redact_matter -> model_identifiers -> classify`.
- The cache is stored per matter in `matters/<id>/labels.local.json` as
  `{"key": sha256(names_model_name + "\n" + PROMPT), "entries": [[phrase, sentence, label], ...]}`. Entries are
  lists because JSON keys must be strings.
  - `run_prepare` loads and writes it, using the same `names_model_name` the prepare already resolves for the model
    factory. Tests pass a name explicitly, because fake models have none.
  - A file with a different key, or one that does not parse, is ignored.
- The file is written atomically (temp file and rename) under the matter's lock after a successful labelling pass.
  This happens *before* redaction, so a later failure does not lose the work. Entries not used by the current files
  are dropped when it is written, and the file is deleted with the matter.
- `run_prepare` still calls `names_model_factory()` whenever any file is redacted, even if every phrase is cached,
  so an unavailable model still fails closed. `test_failed_reprepare_leaves_nothing_approvable` and
  `test_name_model_unavailable_fails_closed` keep passing.
- Batches change which phrases are labelled together, so a cached run can differ from a fresh one only for new
  phrases. That is the intended result: what the user already reviewed stays stable.
- Effect: after a change on the matter page, "Redact and review" asks the model only about new phrases.

### 7. Interface (`app/web/src`)

**Wire.**
- `_review_summary` (used in `GET /api/matters` and the matter) adds counts only: `problems: number` (items plus
  `problemsMore`), `repaired: number`, `blocked: boolean`. It carries no arrays, so the list stays small and
  `review.problems` is a number.
- `GET /api/matters/<id>/review` adds the full arrays `problems` (items as above), `repaired` and `exact`, plus
  `problemsMore`, as it already does for `files`.
- `ReviewMark.source` for `TEXT` placeholders:
  - `"exact"` when the value is in the review's `exact` list;
  - `"repaired"` otherwise: self-repair, or an exact redaction merged with a neighbouring span so the value no
    longer equals the entry.

  Types in `app/web/src/lib/types.ts` and `matters.ts` are updated to match.

**Matter page (`MapPanel`, `MatterDetailView.tsx`)** when `review.problems > 0`:
- Message: "Nothing was sent. The redaction is ready except for N places that need you."
- Buttons: **Fix in the document** (opens the dialog at the first problem) and **Discard**. There is no Approve.
- When the list is not empty, an "Exact redactions" list sits next to the kept-as-written list. Each entry is
  shortened for display and has a remove button. This is also where an entry merged into a `repaired` mark is
  removed.
- The header badge reads "Needs fixing before it can be sent" instead of "Waiting for your approval" while blocked.

**Toast (`matters.ts`).** On `review_ready` with `ev.blocked`, the toast says "Redaction ready, N places need
fixing. Nothing was sent." instead of "approve to send".

**Review dialog (`ReviewDialog.tsx`):**
- **"Needs fixing (N)" strip** under the search box, built from the review's `problems`.
  - Each row shows the file, line and reason. Clicking it selects the file, scrolls to `line` and outlines
    `start..end`.
  - Row actions: **Redact “term”** (`exact` with `term`) and **Redact the whole line** (`exact` with `lineText`, or
    `term` as described in section 4).
  - After an edit the next problem is selected. At zero the strip reads "All clear. Check the redaction, then
    approve."
  - If `problemsMore > 0`, it adds "and N more, shown after these are fixed".
- **Approve** is disabled while `summary.isLoading`, while the review is blocked, or while
  `matter.review.problems > 0`, with the reason shown next to it.
- **Select to redact:**
  - `DiffRow` cells get `data-side="o"|"r"` and `data-line`. Both ends of a selection must be in cells on the same
    side; otherwise no button is shown.
  - The offset within a cell is found by walking its text nodes up to the DOM position, so `LineText`'s nested
    spans count correctly. The `" "` drawn for an empty line counts as 0.
  - The full offset is the line start (`oStarts`/`rStarts`) plus the offset in the cell.
  - A right-pane range is mapped to the original through `spans`. An end touching a placeholder is extended to that
    placeholder's whole original span.
  - The text sent is `original.slice(a, b)`, so Python and JavaScript offset units never cross the API. It must
    pass the same rules as `_exact_text`: the browser checks first, then the server.
  - No button is shown on a file sent as is, or when the selection lies wholly inside one placeholder (already
    redacted).
  - Before applying, the button shows how many places in the matter match, using the literal count described
    below.
- **"Widened automatically (N)"**: a collapsed list from `repaired`, each entry linking to its place.
- **`TEXT` marks in the identifier panel:**
  - `source: "exact"`: the only menu item is "Stop redacting this exact text" (`unexact`).
  - `source: "repaired"`: a lock icon and either "Widened by the final check" or "Part of a wider redaction; remove
    it from the matter's Exact redactions list".
- **Files over `MAX_COMPARE_CHARS`** have no comparison (`review_file` returns `tooLarge`). Their problems can still
  be fixed from the strip, because `term` and `lineText` come with the review, not from the file text. Selection is
  not available for them.
- **Literal search:** `GET /api/matters/<id>/review/search?q=…&exact=1`.
  - `q` is validated by `_exact_text` (2 to 5,000 characters), not by `search_pattern`'s 200-character,
    whitespace-split rule.
  - Matches are counted literally and case-sensitively.
  - The response keeps today's shape. The browser sums `f.original` over files where `!f.skipped` for the button,
    so `totals.original` stays as it is.

**Pure helpers.** The offset and mapping logic goes in `app/web/src/lib/reviewSelection.ts`:
- `cellOffset`: the text-node walk;
- `toOffsets(side, line, offset, starts)`;
- `rightToOriginal(a, b, spans)`;
- `exactTextOk(s)`.

### 8. Out-of-date server

- At start, `app/server.py` records `(mtime_ns, size)` of every `*.py` in `app/` and `harness/`. `environment()`
  compares them again and adds `restart_needed: bool`.
  - The name is snake_case like the other `/api/env` fields, and distinct from the OCR job event's
    `restartRequired`.
  - `EnvironmentInfo` in `types.ts` gains `restart_needed?: boolean`.
- `App.tsx` shows a slim banner: "LocalMemo was updated after it started. Restart it to use the new version."
  - It appears only when `envQuery.isSuccess && envQuery.data.restart_needed !== false`.
  - A missing field means an old server is serving a new page, which is this exact case. While loading, or after a
    failed request, nothing is shown.
- Re-reading the flag, with no fast timer:
  - The env query sets `refetchOnWindowFocus: "always"`. The global default in `main.tsx` is off and stays off.
  - `useMattersStore`'s job `finish()` handler invalidates `["env"]` when a prepare ends.

## Files

- Python: `harness/redact.py`, `harness/name_classify.py`, `harness/matters.py`, `app/server.py`.
- Web: `app/web/src/lib/types.ts`, `app/web/src/lib/matters.ts`, `app/web/src/lib/reviewSelection.ts` (new),
  `app/web/src/components/ReviewDialog.tsx`, `app/web/src/components/MatterDetailView.tsx`, `app/web/src/App.tsx`.
  `app/web/src/lib/api.ts` changes only if a new request helper is needed there (Step 0 decides).
- Tests: `tests/test_redact_names.py`, `tests/test_redaction_rules.py`, `tests/test_matters.py`,
  `tests/test_redaction_control.py`, `app/web/tests/reviewSelection.test.mjs` (new).
- Docs and build: `README.md`, `app/README.md`, a rebuild of `app/web/dist`.

## Tests

`tests/test_redact_names.py`, `tests/test_redaction_rules.py`:
- `overlay`, with these cases:
  - a range inside a span (span unchanged, no `TEXT`);
  - partial overlap on each side;
  - two ranges meeting through a span;
  - adjacent ranges;
  - the whole text;
  - line breaks;
  - combining marks.

  For each case, restore gives the original and coverage never shrinks (I2, I3).
- `TEXT` placeholders:
  - "ABC" and "abc" get different placeholders and restore exactly, also through `from_saved`;
  - a value containing the literal text `[URL_1]` restores once (single-pass restore);
  - restore of an existing table without `TEXT` is unchanged.
- `leaks(text, exact)`:
  - an entry `TEXT` or `_1` does not match `[TEXT_1]`;
  - an entry present in plain text is found with its position;
  - `check()` output is unchanged for existing inputs, while `leaks()` now reports every occurrence;
  - with 250 occurrences of one name and one of another in a file, both messages are reported (the cap is per
    message).
- **Property test, seeded, no new dependency.**
  - Names: ASCII, accented NFC and NFD, several words, hyphenated.
  - Surroundings, from a table: `x@N`, `N.com`, `sub.N.org/p`, `@N.`, `N's.com`, `$5.com`, across line breaks, and
    at the start and end of the text.
  - Expected: after self-repair `check()` is empty. With self-repair switched off, "redact the whole line"
    (`lineText`) for each problem leaves `check()` empty.

`tests/test_matters.py`:
- **Updated existing tests:**
  - `test_a_block_says_where_and_what_to_add` (around line 393).
    - With self-repair on, it now expects `review_ready`: the `kay@Orlanda` case is widened and listed in
      `repaired`.
    - With self-repair patched out, it expects a blocked review whose item has `term == "kay@Orlanda"` and
      `lineText == "Write to kay@Orlanda today."`. The term fix then clears it with no model call.
  - The redaction-bug test just above it (patched `redact_spans`) is updated to the new outcome, with nothing sent
    in either case:
    - either self-repair widens the leaked text, giving `review_ready` with every leaked value inside a `repaired`
      span;
    - or, with self-repair patched out, a blocked review with no `prompt.txt`.
  - `mapProblems` assertions are removed.
- The inputs in the Context table reach `review_ready` with no problems, and `Document 1.pdf` is not refused. A
  header that does not match the template still is.
- Exact redactions "Client" (a word in the fixed instructions) and "JSON" do not block the prompt.
- With self-repair patched out:
  - status is `awaiting_review` and there is no `prompt.txt`;
  - `begin_send` gives 409 `blocked` and keeps the review;
  - after a simulated restart (`recover_stale`) the review is still there;
  - no job event or warning contains the problem text or an exact redaction (I4).
- **More than 50 document problems**, with self-repair patched out: 50 distinct leaks in one file plus one in a
  second file.
  - The result is a blocked review with 50 items and `problemsMore == 1`, not a hard failure.
  - `begin_send` refuses it.
  - After items are fixed, the remaining problem comes into the list.
- `gate()` called with its existing positional arguments (no `exact`) still works and gives today's result.
- `endLine`/`lineText`: a problem whose exclusive `end` falls on a line break gives `endLine == line`, and
  `lineText` is that one line.
- Two problems fixed one at a time by `exact`, with a model factory that fails if called; then approve and send.
  The sent prompt holds neither problem.
- On a blocked review, an edit that leaves a frame problem (a patched `gate` returning a message no document
  explains) is 422 and changes nothing.
- A clean review refuses an edit that would block it, and stays approvable.
- Exact redactions:
  - applied in both files, and not in a file sent as is;
  - `unexact` removes one;
  - internal spaces and line breaks are preserved;
  - the validator rejects 1 character, 5,001 characters, punctuation only, and a list over 100,000 characters in
    total;
  - the hash is unchanged when the list is empty;
  - the gate at send refuses an exact redaction put back into the redacted file.
- A review on disk without the new fields opens, edits and sends (I5).
- Labels:
  - the second prepare makes no model call but still calls the factory;
  - a new file sends only its own phrases;
  - fallback labels are not stored;
  - another model name ignores the file, and so does a corrupt file.
- `HTTPTest`:
  - `restart_needed` is false at start and true after a watched file's mtime changes (patched folder list);
  - `GET /review/search?exact=1` with a 300-character, multi-line query counts literally and case-sensitively;
  - a `PATCH` with 150 exact redactions of 600 characters fits under `MAX_JSON_BYTES`.

`tests/test_redaction_control.py`:
- `test_a_gate_failure_changes_nothing` (which patches `matters.gate`) keeps passing unchanged. It is the check
  that `reapply_review` still goes through `matters.gate` and treats an unexplained problem as a hard 422.
- `RoutesTest` search: `totals.original` still includes files sent as is (the existing assertion is kept).
- `ReviewWireTest`: `TEXT` marks carry `source` `"exact"` or `"repaired"`; the summary has counts and the review
  has arrays.

`app/web/tests/reviewSelection.test.mjs` runs with `node --test` and imports `src/lib/reviewSelection.ts`, like
`hash-route.test.mjs`. Cases:
- offsets across nested spans;
- an empty line;
- a selection over two lines;
- a right-pane range touching a placeholder expands to that placeholder's whole original span;
- a range wholly inside a placeholder gives nothing;
- `exactTextOk` edge cases.

Then a manual browser pass on synthetic data:
- With self-repair patched off in a scratch copy, a matter blocks. Open it at the problem, redact a selection,
  redact a line, and check that Approve becomes enabled.
- The restart banner appears after touching a `.py` file and disappears after a restart.

## Order of work

0. Verify (Step 0).
1. `overlay`, `TEXT`, single-pass restore, and `leaks()` reporting every occurrence (capped per message) and exact
   entries.
2. The header fix, the `gate_frame` split and `gate(..., exact=None)`.
3. `_exact_text`, `_redact_bodies`, self-repair, exact redactions and the hash.
4. Blocked reviews: `gate_documents`, item schema, storage, refusal to send, edits.
5. Label cache.
6. Server flag.
7. Interface.
8. Docs, rebuild and the browser pass.

The full Python suite and the `node --test` files pass after each step.

Local only: no deployment. Work stays uncommitted on a feature branch until the owner says otherwise.

To go back, restore the previous code. The old code ignores the added JSON fields, with one exception: a *blocked*
review has no `prompt.txt`. Old code already treats that as changed on disk and drops the review without sending
(I1).
