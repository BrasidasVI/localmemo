# Plan: opt-in Demo mode (public worked examples, read-only)

## Context

`app/server.py` reads past research from `runs/`, which is git-ignored. A fresh clone therefore opens to an empty "Past research" view, so a judge with no API key and no Ollama cannot see what the pipeline does.

The owner does not want demo data to be what every user sees by default. A user's own workspace stays clean. A **Demo** entry lets anyone (a judge, a curious visitor) browse three public worked examples without configuring anything: memos, reader rounds and the cited sources.

A second fresh-clone problem shapes the design. `documents/` (including `documents/.extracted/<doc_id>.txt`) is git-ignored. `environment()` (`app/server.py:348`), `item_detail()` (`app/server.py:175-177`) and `source()` (`app/server.py:193-204`) all call `get_doc(doc_id)`, which is `rb.Doc(doc_id, 'thes')` (`harness/run_branches.py:155`). That reads the extracted text and raises an unhandled `FileNotFoundError` (HTTP 500) when it is missing. So on a fresh clone, `/api/env`, item views and every citation click fail today. The demo must work without `documents/`.

## Decisions (final, owner)

1. Accounts, login, sessions and passwords are deferred and are not reconsidered in this plan.
2. A **launch screen** offers two choices: **Go to workspace** or **View demo data**.
3. The demo is also reachable from the **Settings page** (`SettingsView.tsx`), so it stays available after the launch screen is dismissed.
4. Demo routes are GET-only under `/api/demo/*`. Demo mode has no live jobs, matters or dictation.
5. Work happens on the local branch `matters-backend-and-review`, and the tree was clean when this plan was committed.
   - Local commits on that branch are allowed.
   - Nothing is pushed, and nothing is merged into `main` as part of this work.
   - `app/web/dist/` is rebuilt cleanly with the project's build script at the end and committed on the same branch.

Defaults chosen by the drafter (open to review):
- The launch screen shows once per browser session (`sessionStorage`). It is skipped when the URL already carries a hash route, so existing `#item=...` links still go straight to their view.
- The demo set is the three curated examples in `results/examples/`.

## Constraints

- `app/server.py` stays stdlib-only and bound to 127.0.0.1.
- No new Python or JS dependencies, and no sudo.
- Existing `/api/runs`, `/api/item/...` and `#item=...` links keep working unchanged.
- Memos in the bundle are byte-for-byte copies of the source run's memos.
- Use the repo's own tooling:
  - Python is `.venv/bin/python`, as `README.md:80,119` documents.
  - Tests use stdlib `unittest` (`.venv/bin/python -m unittest discover -s tests`). pytest is not in `requirements.txt`.
  - The frontend is built with the `build` script in `app/web/package.json:8`.

## Step 0: checks before coding

| Check | Why |
|---|---|
| The three source run folders exist locally: `runs/20261214T053422Z-memo-dialogue`, `runs/20261214T145409Z-memo-dialogue`, `runs/20261214T154852Z-memo-dialogue` | The build script copies from them. If any is missing, stop and ask. |
| `documents/.extracted/corporations_act.txt` and `documents/.extracted/far.txt` exist locally | They are needed once, at build time, to pre-extract `demo/sources.json`. |
| The exact `results.jsonl` row schema in Example 3's two runs (`build`, `reused_from`, and the per-round `requests`/`resolved`/`searched` fields) | It decides the merge rules in §1. |
| Which doc ids the three questions use, and that `maps/<doc>.json` and `maps/<doc>.index-thes.json` are committed for each | §2 reads titles and lengths from these files instead of `documents/`. |
| Which lockfile `app/web` has (`package-lock.json` → `npm`, `pnpm-lock.yaml` → `pnpm`), and `node --version` | This picks the package-manager command, and confirms `node --test` is available (Node ≥ 18). |
| The citation patterns in `app/web/src/lib/citations.tsx:5-18,55-91` (`BRACKET_REF`, `normalizeRefKey`, `BARE_CORPS_REF`, `BARE_FAR_REF`) | The build script mirrors them (§1). |
| The size of the built `demo/` folder (target: well under 1 MB), and that `tests/test_public_docs.py` passes with it | This catches accidental bulk and hygiene failures early. |

Already settled from the code, so no check is needed:
- `item_detail` never reads `trace.jsonl` (`app/server.py:89-191`), so `trace.jsonl` is not copied.
- Question text for all three ids already comes from `all_questions()` (`app/server.py:58,78-86`), which reads the committed `eval/local_questions.json` and `eval/fresh_questions.json`.

## Design

### 1. Demo bundle: `demo/` (committed)

Same layout as `runs/`, so the existing readers work unchanged:

```
demo/runs/<run>/results.jsonl                 only the rows for the demo questions
demo/runs/<run>/<model>/<qid>/{memo.md, forms.json, savant.md, sonnet.md}
demo/sources.json                             {doc_id: {normalized_key: <source() payload>}}
demo/docs.json                                {doc_id: {"title": ..., "chars": ...}}
demo/manifest.json                            ordered items: run, model, qid, title, one-line "what this shows", example folder, source run IDs
```

`scripts/build_demo_bundle.py` builds the bundle from the local runs named in each example's README:

- **Copy, never edit.** Memos and reader files are copied unchanged.
- **Examples 1 and 2** share `20261214T053422Z-memo-dialogue`. They go into one run folder, with only their two rows of `results.jsonl`.
- **Example 3** combines two runs: the memo, Sonnet and `forms.json` come from one run, and Savant from the other.
  - The script keeps Run 1's row, with its `build` metadata and `forms.json`.
  - It merges in only the Savant rounds and `savant.md` from Run 2.
  - It drops `build.reused_from`, because `harness/memo_dialogue.py:166` writes an absolute `/home/<user>/...` path there for `--reuse` runs.
- **Scrub.** Any remaining absolute `/home/...` path in copied JSON is replaced with a repo-relative path or the field is removed. The build fails if `HOME_PATH_RE` or any `SECRET_PATTERNS` (from `tests/test_public_docs.py`) still match.
- **Pre-extract sources, using the same rules as the frontend's citation linker** (`app/web/src/lib/citations.tsx`):
  - The script ports `BRACKET_REF` with `normalizeRefKey` (including `ss ` → `s `), `BARE_CORPS_REF` and `BARE_FAR_REF` to Python, keeping each regex as a verbatim copy. A comment in each file names the other file, so the two are kept in sync.
  - It applies them to `memo.md`, `savant.md`, `sonnet.md`, every round's reply text, and every request string in `results.jsonl`.
  - It also takes `g.split('~')[0]` from every entry in each round's `resolved` and `searched` lists.
  - For each unique `(doc, normalized_key)`, it calls the existing `server.source()` and stores the payload under the normalized key in `demo/sources.json`.
  - Keys that fail to resolve are listed in the build output and left out, so the UI shows its normal "not found" state for them.
- **Doc metadata.** The script writes `demo/docs.json` with the title from `maps/<doc>.json` and the extracted text length.
- **Public law only.** Nothing is read from `matters/`. The bundle holds no redaction output, no keys and no `.env` content.

`demo/manifest.json` is read by the server. It orders the demo items and gives each a title and one-line summary for the demo landing view (§4). The build script and the tests use it too.

### 2. Server: fresh-clone safety (both scopes)

- A new helper `_doc_meta(doc_id)` returns `{"title", "chars"}` and caches the result in memory, guarded by the existing `_docs_lock`, so each file is parsed at most once per process.
  - `title` comes from `maps/<doc>.json`.
  - `chars` is the last node's `chars[1]` in `maps/<doc>.index-thes.json`, which is about 4.45 MB for the Corporations Act. It is parsed only on first need.
  - In demo scope, `item_detail()` reads `demo/docs.json` instead, which is also cached once.
- `environment()` and `item_detail()` take `doc_title` and `doc_chars` from `_doc_meta()`. Neither needs `documents/.extracted/` any more.
- Workspace `/api/source/<doc>/<key>`: if the extracted text is missing, return 404 with `{"error": "source text not extracted; see README setup"}` instead of a 500.

### 3. Server: a `scope` for read routes

`RUNS` is a module constant used by `list_runs`, `item_detail`, `sibling_folders` and `load_results`. Make the root a parameter:

- `runs_root(scope)` returns `ROOT/"runs"` for `"workspace"` and `ROOT/"demo"/"runs"` for `"demo"`.
- The four readers take `scope="workspace"` by default. Tests keep monkeypatching `server.RUNS`, and the workspace branch reads it at call time.

New GET routes:
- `/api/demo/runs`: `list_runs("demo")`, ordered by the manifest. Each item carries its manifest `title` and `summary`.
- `/api/demo/item/<run>/<model>/<qid>`: `item_detail(..., scope="demo")`.
- `/api/demo/source/<doc>/<key>`:
  - Returns 404 unless `doc` is in `DOC_IDS`.
  - Normalizes the key the same way the workspace route does at `app/server.py:195` (`key.split('~')[0]`), then applies the ported `normalizeRefKey`.
  - Looks up the normalized key in `demo/sources.json`, and returns 404 if it is absent.
  - Never touches `documents/`.
- `/api/demo/manifest`: the manifest as JSON.

Rules that apply across routes:
- Existing `/api/runs`, `/api/item/...` and `/api/source/...` keep meaning workspace.
- `/api/env` gains `"demo_available": bool`, defined as `bool(list_runs("demo"))` and `demo/sources.json` present. A malformed or empty bundle therefore reports `false`.
- **Read-only by construction.** Demo routes are registered only in `do_GET`. `do_POST` (and any other method) has no `/api/demo/` branch, so such requests get 404 or 405. Nothing in demo scope can reach `start_job`, matters, `/api/ask` or dictation.
- **Origin on GET.** `do_GET` currently checks only `_host_ok()` (`app/server.py:389-391`).
  - Every `/api/*` GET, workspace and demo, also enforces `_origin_ok()`.
  - A missing `Origin` is still allowed, so the same-origin SPA, curl and tests keep working.
  - A cross-origin browser fetch gets 403.
  - Static files are unchanged.

### 4. Frontend (`app/web/src`)

**Hash contract (`lib/hash-route.ts`).** `HashState` gains `scope: "workspace" | "demo"`, which defaults to `"workspace"`.
- **Parsing.** Parameters are parsed in any order with `URLSearchParams` on the hash body. This replaces the positional regex at lines 25-27. It stays backward compatible: `#ask`, `#settings` and `#item=...&tab=...&src=...` parse as today, with bare `ask`/`settings` tokens treated as flags.
- **Building.** `buildHash` keeps `scope=demo` in every demo state: `#scope=demo` (the demo landing), `#settings&scope=demo`, and `#scope=demo&item=...&tab=...&src=...`. Workspace hashes are emitted exactly as today, so existing links round-trip unchanged.
- **Coercion.** `#scope=demo&ask` becomes the demo landing (`#scope=demo`).
- **Demo unavailable.** When the hash asks for `scope=demo` but `/api/env` has settled with `demo_available: false` (or failed):
  - A hash in settings mode becomes `#settings`.
  - Any other hash is cleared to the workspace home (`''`), dropping the demo item id, since that item does not exist in the workspace.
  - A one-line toast says "Demo data is not available in this copy."
  - While `/api/env` is still loading, the scope stays as requested and nothing is redirected.

**API (`lib/api.ts`).**
- One helper picks `/api/runs` or `/api/demo/runs`, and the matching item and source routes, from the scope.
- React Query keys include the scope: `['runs', scope]`, `['item', scope, run, model, qid]`, `['source', scope, doc, key]`. Cached workspace data then never shows in demo, and the reverse.

**Views.**
- **Demo landing** (`#scope=demo` with no item selected): a three-card picker built from `/api/demo/manifest`, each card showing the title, a one-line summary and an "Open" button. This replaces the fallthrough in `App.tsx:326-333`, which would otherwise render `AskChatView`.
- **Launch screen** (new component): two buttons, "Go to workspace" and "View demo data", each with one line on what it does.
  - It is rendered only after the `/api/env` query has settled, so nothing flickers.
  - It is skipped entirely when `demo_available` is false or `/api/env` fails (the app opens to the workspace), when a hash route is present, and after it has been seen once this session.
  - "View demo data" sets `#scope=demo`. "Go to workspace" dismisses the screen.
- **Settings:** a "Demo data" section in `SettingsView.tsx`, which is the permanent entry point.
  - In workspace it shows "View demo data", only when `demo_available` is true.
  - In demo it shows "Exit demo".
  - Settings stays reachable in demo, so a visitor can always leave.
- **Banner:** while in demo scope, a persistent banner reads "Demo: public law, pre-run examples" with an **Exit demo** button.
- **Scope switch:** switching in either direction clears `viewingMatterId`, `composerMatterId` and `matterDialogOpen`.
- **Disabled in demo:**
  - `useMattersStore()` (`lib/matters.ts:216-219,311-315`) gets `enabled: scope === "workspace"`, so in demo it makes no `/api/matters` fetch and opens no SSE stream.
  - The entire Matters section of `ChatSidebar.tsx` (lines 182-204) is hidden, including the heading and the "+" (New client matter) button. `MatterDialog` is not rendered, so nothing can POST to `/api/matters`.
  - The "New research" triggers become "Demo examples" and open the demo landing instead of Ask. This covers the sidebar logo and button (`ChatSidebar.tsx:105,143,152`) and ChatThread's bottom button (`ChatThread.tsx:468-477`).
  - `DictationRow` polling of `/api/dictation/status` (`SettingsView.tsx:84`) is disabled, and the row is replaced by a note pointing to the README setup.
- The past-research views (pipeline, rounds, memo, outgoing sends, reference side panel) are reused unchanged; only the data source differs.
- At the end, rebuild `app/web/dist/` with the package's `build` script.

### 5. Docs

- `README.md` and `app/README.md`: a "Try it without any setup" section (clone, start the server, click **View demo data**).
- `results/examples/NN-*/README.md`: one line pointing at the matching demo entry.
  - The demo URL (`http://127.0.0.1:<port>/#scope=demo&item=...`) is written as inline code, not as a relative link.
  - The line links to `demo/manifest.json`.
  - No link target contains `/runs/`, so `test_markdown_links_resolve` (`tests/test_public_docs.py:167`) passes without an exemption.

## Tests

Python tests in `tests/` use stdlib `unittest`, like the rest of the suite. HTTP tests follow `tests/test_matters.py:706` (`HTTPTest`), so they run without numpy or ffmpeg.

- **Demo listing:** `list_runs("demo")` returns run groups holding exactly 3 items in total, matching `demo/manifest.json`. There are 2 run folders, because Examples 1 and 2 share a run.
- **Demo items:** for each item, `item_detail` returns:
  - the memo;
  - both `savant` and `sonnet` readers, each with at least 1 round;
  - non-empty `resolved` on every round that has `requests`.

  Not every round has requests: Savant answered Examples 2 and 3 in Round 1. Each item still has at least one round with requests across its readers.
- **Fresh clone:** point `bi.EXTRACT_DIR` and `server.RUNS` at empty temp directories and clear the `_doc_meta` cache. Then check:
  - `/api/env` returns 200 with `demo_available: true`.
  - `/api/demo/runs` and `/api/demo/item/...` for all three items return 200.
  - `/api/demo/source/...` returns 200 for every key found by the Python citation extractor in the three memos, the reader files and the round data.
  - Workspace `/api/runs` returns `[]`, and workspace `/api/source/...` returns 404, not 500.
- **Citation parity:** a fixture of citation strings checks that the Python port gives the same normalized keys as `citations.tsx`, including `ss ` → `s `, bare Corporations Act refs, bare FAR refs and `~N` suffixes. Requests to `/api/demo/source/<doc>/<key>~2` and to the `ss` form resolve to the same payload. An unknown `doc` returns 404.
- **Read-only:** POST, PUT and DELETE on each `/api/demo/*` path return 404 or 405. No demo request reaches a job, matter or dictation handler; the test patches those handlers to raise.
- **Host and Origin:**
  - A bad `Host` gets 403 on demo routes.
  - A foreign `Origin` gets 403 on `/api/demo/runs` and on `/api/runs`.
  - A missing `Origin` gets 200.
- **Metadata cache:** patch `json.load` (or count file opens) to show that `maps/<doc>.json` and `maps/<doc>.index-thes.json` are parsed at most once across repeated `/api/env` and `/api/item/...` calls.
- **Workspace unchanged:** `/api/runs` gives the same result with and without `demo/` present, and an empty list (not an error) when `runs/` is absent.
- **Bundle integrity:**
  - Every `demo/runs/**/memo.md` is byte-equal to the committed `results/examples/NN-*/memo.md` it belongs to, found through the manifest.
  - When the local `runs/` source exists, the test also compares against the source run; otherwise that part is skipped.
  - No path in `demo/` contains `matters`.
  - `HOME_PATH_RE` and `SECRET_PATTERNS` match nothing in any `demo/` file.
  - The existing `tests/test_public_docs.py` still passes.

Frontend checks (no new dependencies):
- The package's `build` script (`tsc` plus `vite build`) succeeds.
- **Unit tests for `lib/hash-route.ts`** use Node's built-in `node:test`, in a new file `app/web/tests/hash-route.test.mjs`. They cover:
  - backward-compatible parsing of `#ask`, `#settings` and `#item=...&tab=...&src=...`;
  - order-independent parameters;
  - the `buildHash`/`parseHash` round trip for every demo state;
  - the `#scope=demo&ask` coercion.

  To run them, compile the module to a temp directory with the already-installed TypeScript, then run Node's test runner:
  `npx tsc lib/hash-route.ts --outDir /tmp/hr --module es2020 --target es2020` (run from `app/web/src`), then `node --test app/web/tests/hash-route.test.mjs`. The test imports `/tmp/hr/hash-route.js`, and the path is overridable by an environment variable.
- **Manual browser checklist** for the React components (a component test runner would be a new dependency):
  - The launch screen shows once per session, not for hash links, and not at all when the bundle is removed.
  - The launch screen does not flicker on first load.
  - A reload keeps demo scope.
  - Settings switches scope both ways.
  - The Matters section and its "+" button are absent in demo.
  - No requests to `/api/matters` or `/api/dictation/status` appear in the network tab during demo.
  - With the bundle removed, `#scope=demo&item=...` falls back to the workspace home, and `#settings&scope=demo` falls back to `#settings`.
  - Clicking every citation chip in all three demo items opens a source.

## Verification (end to end)

1. Run `.venv/bin/python scripts/build_demo_bundle.py` and check its output: three items, the source keys found, and zero scrub or hygiene failures.
2. Run `.venv/bin/python -m unittest discover -s tests` and confirm it passes.
3. In `app/web`, run `npm run build` (or `pnpm run build`, whichever matches the lockfile from Step 0). Then compile and run the hash-route tests with the `tsc` and `node --test` commands above.
4. Fresh-clone simulation:
   - `git clone` the local branch into a temp directory.
   - Create its venv from `requirements.txt`.
   - Start `app/server.py` there with no `documents/`, no `runs/` and no keys.
   - Click **View demo data**, open each of the three items, open the rounds, and click every citation.
5. Commit on `matters-backend-and-review` only. Do not push.

## Hosted demo (out of scope, noted)

If the demo is ever put on a public URL, the threat model changes. The read-only demo routes are fine. The server would also need to refuse every workspace route, matters, `/api/ask`, dictation and live jobs (for example with a `--demo-only` flag), and to sit behind Cloudflare Access. That is a separate decision.

## Out of scope

- Accounts, login, sessions and password storage.
- A hosted deployment.
- Changing how live runs are written to `runs/`.
- Redaction and matters features.

## Implementation notes (where the build differs from the plan above)

- **Bundle size:** about 1.6 MB, not "well under 1 MB". The memos, `forms.json` and reader files are copied verbatim (about 0.7 MB), and the pre-extracted provisions (`demo/sources.json`, each capped at 12,000 characters, flagged `truncated`) are the rest. The cap keeps the 17 largest FAR clauses readable but not whole.
- **Metadata helper:** `_doc_meta` became `_doc_field(doc_id, field, scope)`, so `/api/env` reads titles only and the 4.45 MB index is parsed only when an item needs `doc_chars`.
- **Unresolved citations:** the build records citations it could not resolve in `demo/manifest.json` (`unresolved`). The page shows its normal "not found" for them, and the fresh-clone test asserts every other citation opens.
- **Hash-route tests:** they run with `node --test` directly on the TypeScript file (Node 22.18 or later runs it without a compile step), so the `tsc` compile step is not needed.
- **`.gitignore`:** `runs/` also matched `demo/runs/`, so the bundle was not committed at first. A fresh-clone simulation found it. `!demo/runs/` is now in `.gitignore`, and `test_no_demo_file_is_git_ignored` guards it.
- **Verified in a fresh clone** (no `documents/`, no `runs/`, no keys), in Chrome: launch screen once per session and not for hash routes; demo landing; all three items; every citation chip opens; no `/api/matters` or `/api/dictation/status` requests in a demo-only session; Settings switches scope both ways; demo links fall back to the workspace when the bundle is missing.
