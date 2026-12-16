# Plan: opt-in Demo mode (public worked examples, read-only)

## Context

`app/server.py` reads past research from `runs/`, which is git-ignored. A fresh clone therefore opens to an empty "Past research" view, and a judge with no API key or Ollama cannot see what the pipeline does.

The first idea was to fall back to `results/examples/` for everyone. The owner's refinement: demo data is a showcase, not what every user who clones the repo should see. A user's own workspace stays clean; a **Demo** entry lets anyone (a judge, a curious visitor) browse the public, already-mapped-and-memo'd material without configuring anything.

## Recommendation: a mode switch, not an account system

The owner floated an auth system (create an account / log in, plus a Demo button). My recommendation is to build the **Demo button and the workspace/demo separation now, and defer accounts**.

Why:
- The app is a local, single-user tool: stdlib-only server bound to 127.0.0.1, private client matters kept on disk, "nothing leaves the machine" as the pitch. Accounts add password storage, sessions, CSRF and reset flows to a program with one user on one machine, and they protect nothing the loopback binding does not already protect.
- A judge must be able to reach the demo in one click. A sign-up wall in front of it works against the goal.
- The part that matters, keeping demo data and private data apart, is a data-routing question, not an identity question. It is solved by a mode, and the mode is the seam an account system would later plug into.

When accounts do become right: if the app is ever **hosted** for several people (for example through the existing Cloudflare tunnel). That is a separate decision with a different threat model (see "Hosted demo" below). Not in scope here.

## Decisions already made by the owner (final)

1. Accounts are deferred. No login, sessions or passwords.
2. A **launch screen** offers two choices: **Go to workspace** or **View demo data**.
3. The demo is also reachable later from the **Settings page** (`SettingsView.tsx`), so it is never lost after the launch screen is dismissed.
4. Everything in the working tree was committed first (branch `matters-backend-and-review`, local only), so this work starts from a clean tree.

Defaults chosen by the drafter, open to review:
- The launch screen shows once per browser session (`sessionStorage`), and never when the URL already carries a hash route, so existing `#item=...` links still jump straight to their view.
- The demo set is the three curated examples in `results/examples/`.

## Finding that shapes the build

`results/examples/NN-*/` holds only `README.md`, `memo.md`, `dialogue-savant.md`, `dialogue-sonnet.md`. The "Past research" view needs more: `item_detail` reads `runs/<run>/<model>/<qid>/` for `memo.md`, `savant.md`/`sonnet.md`, `forms.json`, and the per-round requests and results from `runs/<run>/results.jsonl` (what each reader asked for, what Python returned). So simply pointing the server at `results/examples/` would show memos and dialogue text but not the round-by-round view or the pipeline counts.

Therefore the demo needs a **run-shaped bundle** committed to the repo.

## Design

### 1. Demo bundle: `demo/runs/` (committed)

Same layout as `runs/`, so the existing readers work unchanged:

```
demo/runs/<run>-memo-dialogue/results.jsonl            only the rows for the demo questions
demo/runs/<run>-memo-dialogue/<model>/<qid>/{memo.md, forms.json, savant.md, sonnet.md, question.json}
demo/manifest.json                                      id, title, one-line "what this shows", source run IDs
```

- Built by a script, `scripts/build_demo_bundle.py`, from the real runs named in each example's README (`20261214T053422Z-memo-dialogue`, `20261214T145409Z-memo-dialogue`, `20261214T154852Z-memo-dialogue`). The script copies, never edits, so the memos stay verbatim. Example 3 combines two runs (memo and Sonnet from one, Savant from the other); the script writes them under one run folder and merges the `results.jsonl` rows.
- `trace.jsonl` is not copied unless the UI uses it (check in step 0): it is the bulk of the 8.9 MB per run.
- Questions for these ids come from `eval/*.json`, which is committed, plus `question.json` in each folder.
- Public law only. No matter data, no redaction output, no keys. A test asserts the bundle contains no path under `matters/` and no `.env` content.

### 2. Server: a `scope` for read routes

`RUNS` is a module constant used by `list_runs`, `item_detail`, `sibling_folders`, `load_results`. Make the root a parameter instead of a global:

- `runs_root(scope)` returns `ROOT/"runs"` for `scope == "workspace"` and `ROOT/"demo"/"runs"` for `"demo"`.
- Read routes accept the scope in the path: `/api/demo/runs`, `/api/demo/item/<run>/<model>/<qid>`. The existing `/api/runs` and `/api/item/...` keep meaning workspace. This keeps old links and `#item=` hashes working and makes the scope impossible to confuse in a request.
- `/api/source/<doc>/<key>` is public law and serves both scopes unchanged.
- `/api/env` gains `{"demo_available": bool}`, so the launch screen and Settings only offer demo when the bundle exists.

### 3. Server: demo is read-only by construction

Demo routes are GET only. Nothing in the demo scope can reach `start_job`, matters, dictation or any POST route, so a demo visitor cannot spend an API key or touch client data. No flag needs to be remembered per route; the routes simply do not exist under `/api/demo/`.

### 4. Frontend (`app/web/src`)

- A `scope` (`workspace` | `demo`) in the hash route (`lib/hash-route.ts`, which today knows `replay`, `ask`, `settings`), so a demo view has its own address (`#scope=demo&item=...`) and `parseHash` stays backward compatible: no `scope` means workspace.
- `lib/api.ts`: one place that picks `/api/runs` or `/api/demo/runs` (and item routes) from the scope.
- **Launch screen** (new component): two buttons, "Go to workspace" and "View demo data", with one line on what each is. Shown once per session and not when the URL has a hash route. Choosing demo sets the scope; choosing workspace dismisses it.
- **Settings page:** a "Demo data" section in `SettingsView.tsx` with a "View demo data" button, and, while in demo, an "Exit demo" button. This is the permanent entry point.
- In demo scope a persistent banner says "Demo: public law, pre-run examples" with **Exit demo**.
- In demo scope, hide or disable Ask a question, Client matters and dictation, with a short note pointing to the README setup. Settings stays reachable, so a demo visitor can leave.
- The existing past-research views (pipeline, rounds, memo, outgoing sends, reference side panel) are reused without change; only the data source differs.
- Rebuild `app/web/dist/` at the end. **The tree has unrelated uncommitted UI changes (28 files at the time of writing, including `dist/`). Do not commit or push, and do not overwrite their `dist/` work without asking.**

### 5. Docs

- `README.md` and `app/README.md`: a "Try it without any setup" section (clone, start the server, click Demo).
- `results/examples/` stays as the human-readable write-up; add a line in each README pointing at the matching demo entry.

## Tests

- `list_runs("demo")` returns exactly the three manifest items; `item_detail` for each returns memo, both readers, rounds and non-empty `resolved`.
- `/api/demo/*` rejects non-GET with 404 or 405, and no demo route reaches a job, matter or dictation handler.
- `/api/runs` is unchanged when `runs/` is absent (empty list, not an error) and when demo is present.
- Bundle test: no file under `demo/` came from `matters/`; memo bytes equal the source run's memo bytes (verbatim).
- Existing Host and Origin checks apply to the new routes (`tests/` has the pattern in `test_dictation.py`).
- Frontend: the launch screen appears once per session and not for hash-route links; scope survives reload via the hash; the Settings entry switches scope both ways.

## Step 0: confirm before coding

| Check | Why |
|---|---|
| Which files in a run folder the UI actually reads (`trace.jsonl`?) | Decides bundle size |
| Whether `question.json` exists for the three questions or they come from `eval/*.json` | Where the question text comes from |
| Example 3's two-run merge in `results.jsonl` | The rounds for Savant come from a different run than the memo |
| `app/web/src/App.tsx` uncommitted changes | The mode work touches the same file |

## Hosted demo (out of scope, noted)

If the demo is later put on a public URL, the threat model changes: the read-only routes are fine, but the host must also refuse all workspace routes, matters, `/api/ask`, dictation and live jobs (a separate server flag such as `--demo-only`), and sit behind Cloudflare Access or similar. Accounts would be reconsidered then.

## Out of scope

- Accounts, login, sessions, password storage.
- A hosted deployment.
- Changing how live runs are written to `runs/`.
