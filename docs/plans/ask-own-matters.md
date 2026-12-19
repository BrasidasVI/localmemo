# Plan: ask questions over your own client matters

## Context

LocalMemo is public (`BrasidasVI/localmemo`). After a fresh clone, a user should be able to:

1. install the local model through Ollama;
2. add their SubQ (Savant) key;
3. upload their own files;
4. get research memos about those files from the local model.

Steps 1 and 2 work: `install.py`, the Settings `SetupCard` (model pull via `POST /api/setup/pull`, key via `POST/DELETE /api/setup/key`).

Step 3 works up to a Savant map:
- **Create a matter and upload files:** `POST /api/matters`, `POST /api/matters/<id>/files`, `harness/matters.py:add_file` (txt, md, pdf, docx, html, xml).
- **Prepare locally, review, then send to Savant:** `POST .../map` redacts on this machine (`start_map_job`, `app/server.py:494`). `POST .../approve` sends exactly the approved text (`start_send_job`, `app/server.py:511`).
- **After a send,** the matter folder holds:
  - `map.json`, the restored map (`matters.py:935`);
  - `map.index.json`, built by `bi.build_from("contract", join_corpus(headers, bodies), restored, doc_id=mid)` (`matters.py:941`) with the default empty `concepts`;
  - `text/<fid>.txt`, one per file;
  - `map_status = "mapped"` and `map_hash`.

Step 4 is missing. Nothing can use the map once it is built.

**Server entry points**
- `POST /api/ask` (`_post_ask`, `app/server.py:837-846`) and follow-ups (`start_followup`, `app/server.py:382-415`) reject any `doc` not in `DOC_IDS`. Both also load the doc only inside the background thread, after returning 202.
- `get_doc` (`app/server.py:132`) builds `rb.Doc(doc_id, "thes")`, which reads `documents/<id>.txt` and `maps/<id>*.json` (`run_branches.py:153`).

**The memo pipeline assumes a statute**
- `memo_pipeline.references_in` (`memo_pipeline.py:165-199`) knows only `corporations_act` and `caa2021` citation forms. This breaks:
  - pointer following in `build()` (`:251-263`, which passes only `ctx["division"]`);
  - fetch/research routing in `chat.classify` (`harness/chat.py:42-49`);
  - provision fetching in `supplement()` (`:473-478`).
- `Resolver._contract` (`build_index.py:257-298`) parses "Document N" plus the first number it finds. So `"D2:9.1"` resolves to clause 2, `"D2:Schedule 2"` loses its document, and bare `D<n>` nodes (unnumbered files, `build_index.py:134`) never resolve.
- Retrieval leans on `concepts`, and matters have none.
  - `question_keywords` (`run_branches.py:346`) drops words found in more than `len(nodes)//20` nodes. That is 0 for a matter under 20 nodes.
  - `select()`'s prompt (`run_branches.py:321`) asks for phrases "a statute would use".
- `Doc.where(i)` (`run_branches.py:164-171`) would print `Doc 1 › Scope D1:Schedule 2` instead of a file name.

**Viewing a finished memo only works for bundled docs**
- `GET /api/source/<doc>/<key>` (`app/server.py:628`) rejects other handles.
- `BRACKET_REF`/`normalizeRefKey` (`app/web/src/lib/citations.tsx:4-18`, `app/server.py:121-126`) don't match contract keys like `[D1:9.1]`.
- `item_detail` (`app/server.py:237-241`) would return the raw handle as `doc_title`.
- `InspectorPanel` and `ChatThread` hardcode "Public · Once" and "from the public document".

**Mapping state**
- No exact copy of the mapped corpus is saved. The index's offsets refer to `join_corpus(headers, bodies)` in the order the review fixed (`rev["files"]`), and that order is not stored.
- `run_prepare` (`matters.py:793-797`) skips when `matter_hash == map_hash` and both map files exist. A matter mapped before this change could therefore never be re-mapped to gain the new files.

**Frontend**
- `AskChatView.tsx:175` sends `selectedMatter.docId`, which only the demo matters have.
- Ctrl/Cmd+Enter (`AskChatView.tsx:369`) calls `handleSubmit()` directly.
- `relatedMatterItems` (`App.tsx:371-374`) filters on `docId`.
- `MatterDetailView.tsx:287-294` shows "New research in this matter" unconditionally.
- `AskChatView` gates on `liveReady(env, localModel)`, which treats missing bundled public-law texts as a blocker (`setupRows.ts:68-78`).

**Docs**
- `README.md:158-160` says this is "Coming next".
- `app/README.md:56` points to `app/web/BACKEND_TODO.md` §4 as unwired.

So a downloaded LocalMemo cannot produce a memo about the user's own files.

## Goal

A user picks a mapped matter in the Ask view, asks a question, and gets a memo from the local model.

- **Same pipeline.** It runs through the same `memo_pipeline.build`/`supplement`, quote verification and fetch/research follow-ups as the bundled documents.
- **Nothing new leaves the computer.** A question or follow-up makes no Savant call and doesn't touch the SubQ key.
- **No silent mapping.** Asking never triggers a map. Redaction, review and an explicit Approve stay the only path to Savant.

## Rollout and repo verification

- **Branch.** All work happens on the feature branch `feat/ask-own-matters`, cut from `main` (the current checkout). That includes code, the `app/web/dist/` rebuild, tests and the live check.
  - The owner reviews the branch before it merges into `main`.
  - Nothing is pushed or merged without the owner's go-ahead.
- **Verify before coding.** Before changing each area, re-read the contracts listed below and note any difference in the PR description. Where the code differs from this plan, adjust the step to the code.

  Backend:
  - `harness/matters.py`:
    - the `run_prepare` skip guard;
    - `run_send` (`rev["files"]`, `files_by_id`, `join_corpus`);
    - `to_wire`, `PUBLIC_AUTHORITIES`, `STATUSES`, `ACTIVE`, `lock(mid)`;
    - how `add_file` changes `map_status`.
  - `harness/build_index.py`:
    - `build_from` and `concept_index`: concept input keys `label`/`variants`/`plain`/`acronyms`; output `nodes` as `(index, count)` pairs;
    - `Resolver.resolve(ref, division, doc, quote)` and `_contract`;
    - `CON_CITE`, the contract node `ctx` and keys (`D<n>:<key>`, bare `D<n>`);
    - the final node's `chars[1] == len(text)+1`.
  - `harness/run_branches.py`: `Doc.__init__` (including the drop of empty concepts at `:157`), `shortlist`, `_concept_tokens`, `where`, `question_keywords`, `select`, `rank_nodes`, `plan_reading`, `concordance`.
  - `harness/memo_pipeline.py`:
    - `references_in`, `resolve_pointer`;
    - `build` (`max_read_chars`) and `supplement`;
    - the prompt lines at `:95` and `:314`.
  - `harness/chat.py`: `classify`.
  - `app/server.py`: `get_doc`, `_post_ask`, `start_followup`, `item_detail`, `list_runs`, the `/api/source` route, `normalizeRefKey`, `DELETE /api/matters/<id>`.

  Frontend:
  - views: `AskChatView` (including its `handleSubmit` and keyboard path), `MatterDetailView`, `ChatHeader`, `ChatThread`, `InspectorPanel`;
  - `App.tsx`: `relatedMatterItems`, `handleCreateMatter`, `composerMatterId`;
  - `lib/citations.tsx`, `lib/setupRows.ts`, `lib/hash-route.ts`, `components/ui/dropdown-menu.tsx`;
  - the `Matter` type in `app/web/src/lib/matters.ts`.

## Changes

### 1. Freeze the mapped corpus at send time (`harness/matters.py`)

- **`run_send`**
  - **Check the file list first.** Every file id in `rev["files"]` must be present in `files_by_id`. If one is missing, fail the send with a clear error rather than let `zip(headers, bodies)` truncate.
  - **Build the corpus once.** `corpus = join_corpus(headers, bodies)` is the one string used in `bi.build_from(...)`, in `_write_text(folder / "corpus.txt", corpus)` and for the sha256.
  - **Write `corpus.json`:**
    ```
    {"files": [{"id", "name", "category", "header"}...],
     "map_hash", "sha256", "chars": len(corpus)}
    ```
  - **Order.** Both files are written before `map_status` becomes `mapped`.
- **Concepts for retrieval.** Built locally from `restored["entries"]`, with no extra Savant call, using `concept_index`'s real input contract.
  - **Input.** Each entry with a topic becomes `{"label": topic, "variants": keywords, "plain": [topic], "acronyms": []}` and is passed to `bi.build_from(..., concepts=...)`.
  - **Anchor nodes.** `concept_index` finds nodes only by searching the text for those wordings. A paraphrased keyword can therefore leave a concept with no nodes, and `Doc` would drop it. To prevent that:
    - after `build_from` returns, `matters.py` merges each entry's resolved node indices (the rule/modifier nodes the restored map already points to) into that concept's `nodes` list as `(index, 1)` pairs;
    - text hits stay first.
  - **Where it runs.** The merge is a small helper, `_anchor_concepts(index, entries)`, in `matters.py`. `build_from` stays unchanged for the bundled docs.
- **`run_prepare` skip guard** (`matters.py:794`). Prepare is skipped only if the current conditions hold *and* `corpus.txt` exists *and* `corpus.json` parses with `map_hash == h`.
  - A legacy mapped matter then goes through prepare → `awaiting_review` → Approve as normal.
  - The file order is never guessed.

### 2. Load a matter as a document (`harness/run_branches.py`, `app/server.py`)

- **`Doc` construction.**
  - Move the attribute setup in `Doc.__init__` into a `_populate(text, index, ruleset, title)` helper.
  - It sets every attribute the pipeline reads: `id`, `text`, `index`, `nodes`, `starts`, `resolver`, `concepts`, `_concept_tokens`, `global_lines`, `title`, `group_titles`, `definitions`, plus a new `ruleset` and an optional `file_names`.
  - Bundled docs get `ruleset = doc_id`.
  - The new classmethod `Doc.from_matter(folder, title)`:
    - reads `corpus.txt`, `corpus.json`, `map.index.json` and `map.json`;
    - calls `_populate` with `ruleset="contract"` and `bi.Resolver("contract", nodes, text)`.
  - `title` is the matter's local name. Savant only ever saw "Client matter".
- **Integrity checks.** `from_matter` raises `MatterCorrupt` when:
  - `sha256(corpus.txt)` doesn't equal `corpus.json.sha256`; or
  - any node fails `0 <= a <= b <= len(text) + 1` with `a <= len(text)`. The `+1` allows for the final node's end, which `build_index` sets to `len(text) + 1`.
- **Readable locations.** `Doc.where(i)` uses `file_names` to show `supply_agreement.txt › Schedule 2`.
  - `file_names` comes from the `corpus.json` file list, keyed by the 1-based document number in `ctx["doc"]`.
  - File names stay local.
- **Retrieval wording** (`run_branches.py`):
  - `question_keywords`: the document-frequency cut-off becomes `max(3, len(nodes)//20)`.
  - `select()`, when `doc.ruleset == "contract"`, asks for "phrases a contract or agreement would use" and "sections of the matter's documents" instead of statute wording.
  - The small-matter fallback lives in `memo_pipeline.build()` (§3), not here.
- **`get_doc(handle)` accepts `matter:<mid>`.** It returns the `Doc` or raises `ChatError(status, message)`:

  | Condition | Status | Message |
  |---|---|---|
  | `<mid>` fails `MATTER_ID` | 400 | malformed handle |
  | matter missing or deleted | 404 | "Matter not found (it may have been deleted)." |
  | in `matters.ACTIVE` or status `mapping`/`sending` | 409 | "Mapping in progress." |
  | `pending`, or `needs_remap` with no map | 409 | "Not mapped yet." |
  | `awaiting_review` | 409 | "Waiting for your approval." |
  | `failed` | 409 | "Mapping failed: map again." |
  | `needs_remap` with a map | 409 | "Files changed since the map: map again." |
  | `mapped` but `corpus.txt`/`corpus.json` missing or `map_hash` mismatch | 409 | "Map again to ask questions." |
  | `MatterCorrupt` | 422 | "Matter files are damaged: map again." |

  - **Locking.** Matter state and files are read under `matters.lock(mid)`. The `Doc` is built outside `_docs_lock`, which only guards the cache dict.
  - **Cache.** The key is `(mid, map_hash)`, and inserting evicts any other entry for the same `mid`. Matter entries have an LRU cap (like `explorer.CLIENT_CACHE_CAP`); bundled docs are never evicted.
- **Synchronous validation.** `_post_ask` and `start_followup` call `get_doc(handle)` before they create a job or return 202, and pass the loaded `Doc` to the worker. Errors come back as the HTTP status above, not over SSE.
  - The chat's `question.json` keeps the handle as given.
  - For a matter it also stores a snapshot: `matter_title`, `matter_chars`, `matter_outbound_chars` and `matter_mapped_at`. The chat stays fully displayable after the matter is deleted.
- **Deleting a matter** (`DELETE /api/matters/<id>`):
  - drops the matter's cached doc;
  - chats made from it stay readable from `question.json` and the stored memo;
  - further follow-ups get a 404.

### 3. Pipeline fit for contract text (`harness/build_index.py`, `harness/memo_pipeline.py`, `harness/chat.py`)

- **`Resolver._contract` handles explicit keys first.**
  - At the top it matches `^\s*\[?D(\d+)(?::\s*(.+?))?\]?\s*$`.
  - With a suffix, the suffix is normalised the way existing keys are (`Schedule|Annexure|Appendix X` capitalised and upper-cased, otherwise the clause number) and looked up directly as `self.by_key[f"D{n}:{key}"]`.
  - Without a suffix, it looks up `self.by_key[f"D{n}"]`, the whole-file node of an unnumbered file.
  - The existing "Document N …" and clause/schedule parsing runs only if the explicit key doesn't match, so bundled rulesets are untouched.
- **The citing document is threaded through.**
  - `memo_pipeline.build()` passes `here = ctx.get("doc")` of the unit being read, alongside `division`, into `resolve_pointer(...)`.
  - `resolve_pointer` passes it on to `references_in(doc, text, division, groups, here=here)`.
  - `references_in` passes it to `doc.resolver.resolve(ref, division, doc=here)`.
  - `supplement()` and `chat.classify` pass `here=None`. For a single-file matter `here` doesn't matter; for several files the resolver's existing quote-then-first rules apply.
- **`references_in` gets a contract branch** (`doc.ruleset == "contract"`). It matches:
  - explicit keys `\bD\d+(?::[^\]\s,;]+(?:\s+[A-Z0-9]+)?)?\b`, as the memo writes them;
  - `bi.CON_CITE` (clause / cl. / section numbers, Schedule / Annexure / Appendix);
  - `"Document N"` **only** when the same match also names a clause or schedule, for example "clause 9.1 of Document 2" or "Document 2, Schedule 1". Bare prose "Document 2" is never a reference, so "What does Document 2 say about liability?" goes to research.

  Bundled docs keep their branches, dispatched on `doc.ruleset`, which equals `doc.id` for them.
- **`chat.classify`** uses `references_in`. Follow-ups that cite a clause or key route to fetch; everything else routes to research.
- **Small-matter and empty-plan fallback in `memo_pipeline.build()`.** It runs after `plan_reading` and `concordance` have produced `nodes`.
  - **Whole matter fits.** If `doc.ruleset == "contract"` and `len(doc.text) <= max_read_chars`, the planned nodes come first, then every remaining node in document order.
  - **Empty plan.** For any doc, if `nodes` is empty, all nodes are read in document order until the existing `max_read_chars` budget runs out.

  A planned, non-empty reading list on a large matter is never replaced. Small matters never yield an empty memo.
- **Prompt wording for contract docs:**
  - "reading one provision of {doc.title}" (`:95`) becomes "reading one section of {doc.title}".
  - "Rules that govern the whole document" (`:314`) becomes "Rules that apply across the matter's documents".
- **Empty `global_lines`** omits that section entirely, with no empty heading.

### 4. Citations, source viewer and memo display

- **Source lookup.** `GET /api/source/<doc>/<key>` accepts `matter:<mid>` through `get_doc` and maps its `ChatError`s to the same statuses. `source()` uses `doc.where` for the location label.
- **Contract keys.** The pure ref helpers move out of `citations.tsx` into a new zero-import module, `app/web/src/lib/refKeys.ts` (like `setupRows.ts` and `hash-route.ts`).
  - It holds `BRACKET_REF` and `normalizeRefKey`. `citations.tsx` imports them and keeps only the JSX.
  - Both these and the Python `normalizeRefKey` (`app/server.py:121-126`) gain `D<n>` and `D<n>:<clause | Schedule/Annexure/Appendix X>` keys, so `[D1]`, `[D1:9.1]` and `[D2:Schedule 2]` become clickable.
  - Existing bundled-doc keys are unchanged.
- **`item_detail`** never 404s for a deleted matter. For a matter handle it returns:
  - `doc_title`: the live matter name, else the `matter_title` stored in `question.json`;
  - `doc_chars`: live, else `matter_chars` from the snapshot;
  - `egress: {kind: "matter", outbound_chars, mapped_at}`: from the live map record, else from the snapshot. Fields are `null` if neither has them (chats from before this change).

  `list_runs` items carry `doc` as stored, which is enough for the related-memo filter.
- **Display.**
  - `ChatHeader` and `InspectorPanel` render `doc_title` with a folder icon for matters.
  - When `egress.kind == "matter"`, `InspectorPanel` and `ChatThread` replace the hardcoded "Public · Once" / "from the public document" with "One approved redacted map sent (N chars, <date>). Questions and follow-ups: 0 chars sent."
  - If a field is `null`, its part is left out. Bundled-doc copy is unchanged.

### 5. Ask view and matter page (`app/web`)

- **Wire format.** `to_wire` adds camelCase `askable: boolean` and `askableReason: string | null`. `PUBLIC_AUTHORITIES` entries get `askable: true, askableReason: null`.
  - The reason comes from the same status table as `get_doc`, through one shared helper, `matters.askable(m, folder)`. The server and the UI therefore can't disagree.
  - In `to_wire` the helper only checks that `corpus.txt` exists and that `corpus.json.map_hash` matches. The full sha256 and bounds checks run only in `Doc.from_matter`, so `GET /api/matters` stays cheap.
  - The `Matter` type in `app/web/src/lib/matters.ts` gains both fields.
- **Pure logic module.** A new zero-import `app/web/src/lib/askTarget.ts` holds:
  - `askTarget(matter)`, which returns `{handle, askable, reason}`. An askable client matter gives `matter:<id>`; a bundled doc gives `docId`;
  - `askReadiness(env, localModel, target)`. For a client matter it drops the "bundled documents missing" blocker but still requires Ollama and the chosen local model. Public authorities keep the full `liveReady` check.
- **Ask view.**
  - `AskChatView` lists the user's matters next to the bundled documents and sends `askTarget(...).handle`.
  - A non-askable matter is a muted but interactive row, not a disabled Base UI item, because `data-disabled` blocks pointer events.
    - The row shows `askableReason`.
    - Clicking it calls a new `onOpenMatter(id)` prop, passed from `App.tsx`, which opens `MatterDetailView`.
  - The send button is disabled while a non-askable matter is selected, and `handleSubmit()` refuses one as well.
    - This covers the Ctrl/Cmd+Enter path at `AskChatView.tsx:369`.
    - Instead of submitting, it shows `askableReason` with an "Open matter" action.
- **Matter page.**
  - `MatterDetailView`'s existing "New research in this matter" button appears only when `matter.askable`, and opens the Ask view with that matter selected.
  - Otherwise the page shows `askableReason` beside the existing Prepare control.
  - `handleCreateMatter` stops setting `composerMatterId` for a matter that isn't askable, and a newly created matter never is.
- **Related memos.** `relatedMatterItems` matches `` it.doc === (viewingMatter.docId ?? `matter:${viewingMatter.id}`) ``. No new field is needed.

### 6. Docs

- **`README.md`.** Replace "Coming next" with a short "Your own matters" section.
  - The steps: create a matter, add files, Prepare (local redaction), review what will be sent, Approve (one Savant call per map), ask.
  - What is sent: the redacted text you approved, once per map.
  - What is not: questions, memos, follow-ups, file names, the matter name.
  - Matters mapped before this version must be mapped again.
- **`app/README.md`:** document the `matter:<id>` handle and the error statuses, and update line 56.
- **`app/web/BACKEND_TODO.md` §§4-5:** mark done or remove.
- **No references** to the private evaluation repo.

## Tests

**Strategy.** The risky seams are where matter data meets code written for statutes:
- corpus offsets;
- citation parsing and resolution across several files;
- concept anchoring and retrieval on tiny indexes;
- HTTP status mapping;
- the UI's askable state.

Each gets a focused test with a fake Savant client and a fake local model, so nothing touches the network. One live check then confirms the real models end to end. A patched Savant factory that raises proves the no-egress rule mechanically rather than by inspection.

**`tests/test_matters.py`**
- **Corpus files.** `run_send` with a fake Savant client writes `corpus.txt` and `corpus.json`.
  - The sha and `chars` match.
  - Every index node's offsets fall within `corpus.txt`, with the final node allowed `+1`.
- **Missing file.** `run_send` with a file missing from `files_by_id` fails cleanly.
- **Concepts.**
  - Concepts are built from `entries` with the `label`/`variants`/`plain` shape.
  - An entry whose keywords are paraphrases, absent from the text, still ends up with its anchored nodes and survives `Doc` loading.
- **Legacy re-map.** A legacy mapped matter (no `corpus.*`) is not skipped by `run_prepare` and reaches `awaiting_review`. A current one is still skipped.
- **Askable state.**
  - `askable`/`askableReason` are right for every value in `STATUSES`, and for the legacy, missing-file and hash-mismatch cases.
  - Adding a file after mapping makes the matter not askable.

**`tests/test_matter_ask.py`** (new). Uses mapped fixture matters built with the real `bi.build_from("contract", …)`: one single-file, one with two numbered files and one unnumbered file. The model is a fake.
- **`Doc.from_matter`.**
  - It sets every attribute `Doc.__init__` sets, including `_concept_tokens`.
  - `where()` shows file names.
  - A tampered `corpus.txt` raises `MatterCorrupt`.
- **Resolver.**
  - `D2:9.1` resolves to Document 2 clause 9.1, not clause 2.
  - `D2:Schedule 2` resolves to Document 2's schedule.
  - Bare `D3` resolves to the unnumbered file's node.
  - `clause 9.1 of Document 2` still works, and bundled-doc resolution is unchanged.
- **`references_in` and `classify`.**
  - `references_in` finds `clause 9.1`, `Schedule 2` and `D1:9.1`, and uses `here` from the citing unit.
  - `chat.classify` routes a clause-citing follow-up to fetch.
  - "What does Document 2 say about liability?" routes to research.
- **Retrieval.**
  - On a matter under 20 nodes, `question_keywords` returns words.
  - `build()` reads all nodes when the matter fits within `max_read_chars`.
  - An empty plan falls back to reading in document order.
  - On a large fixture with a non-empty plan, the plan is not replaced.
- **Ask.** `POST /api/ask` with `matter:<id>` returns 202 and a memo whose quotes verify against the matter text.
- **Follow-ups.** A fetch follow-up and a research follow-up each work.
- **Errors.** Each returns its status synchronously and creates no job:
  - malformed: 400;
  - nonexistent: 404;
  - unmapped, awaiting review, failed, stale, active and legacy: 409;
  - tampered: 422.
- **Source lookup.** `GET /api/source/matter:<id>/<key>` returns the clause text, and 404 after deletion.
- **Deleted matter.**
  - `item_detail` returns title, `doc_chars` and `egress` for a live matter.
  - After deletion it returns the same values from the `question.json` snapshot, with no 404.
  - A follow-up after deletion gets 404.
- **Cache.** Re-mapping evicts the old cache entry.
- **No egress.** With the Savant client factory patched to raise, ask, follow-up and source lookup all still succeed.

**Citations**
- Python `normalizeRefKey` tests for `D<n>` and `D<n>:…` keys, next to the existing ones.
- `node --test` tests for `app/web/src/lib/refKeys.ts`, a zero-import module that Node can load directly.

**Frontend**
- `node --test` for `app/web/src/lib/askTarget.ts`:
  - handles and askable vs muted state;
  - readiness scoping: a matter is not blocked by missing bundled texts, but is blocked without Ollama.
- `tsc`, then `pnpm build`, committing `app/web/dist/` on the feature branch.
- A manual check that Ctrl/Cmd+Enter on a non-askable matter shows the reason and does not submit.

**Full suite.** The existing tests stay green, including `test_public_docs`.

**Live check.** On the feature branch, once, with the owner's key on this machine:
1. Map `samples/private/supply_agreement.txt` as a matter (Prepare → review → Approve).
2. Ask one question with `qwen3.5:4b`.
3. Confirm that:
   - the memo quotes the agreement;
   - citations open the source viewer;
   - locations show the file name;
   - the inspector shows one approved map and 0 chars for the question.

## Out of scope

- Changing redaction, review or the Savant prompt.
- Asking across several matters at once.
- Asking a question that maps automatically without review. The review step stays a deliberate user action.
- Evaluation readers. They live in a separate private repo and are not referenced.
