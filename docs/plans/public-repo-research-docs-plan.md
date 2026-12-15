# Plan: Public Repo Organization, Research Documentation & Curated Results

## Purpose

Prepare `localmemo` (`savant-legal-demo`) for public release as an entry in SubQ's Contextmaxxing contest (deadline 2026-12-15 23:59 PT; rules summarized in `docs/contest-rules.md`). The repository must:

1. Satisfy contest submission rules (§4–§5): public repo with a root `README.md` explaining **how the project uses SubQ Savant**, clear attribution of all third-party models/tools/code/sources, an MIT license, and zero secrets or personal data.
2. Make it effortless for both **human judges** and **AI tools** to read the repo, trace the full research process that proved viability and usefulness, verify every headline claim against committed evidence, and reproduce or extend the workflow.

## Verified Current State (2026-12-15)

- **Git branch & remote:** `main` at `7bdad2a` (remote `origin` set to `https://github.com/BrasidasVI/localmemo.git`, containing only the initial 2 commits). Project directories (`app/`, `docs/`, `eval/`, `handoff/`, `harness/`, `maps/`, `prompts/`, `samples/`, `scripts/`, `tests/`) are currently untracked in the working tree.
- **Test baseline:** `.venv/bin/python -m unittest discover -s tests` runs **163 tests**, all passing (`OK` in ~10.3 s).
- **Missing root entry point:** No `README.md`, `LICENSE`, or `THIRD_PARTY_NOTICES.md` exists at repo root. `PLAN.md` covers only Test 1 (candidate search).
- **Draft narrative:** `docs/contest-draft.md` contains the 2026-12-14 draft narrative (to be migrated and removed per owner decision). `GEMINI.md` and `docs/ui-brief.md` currently link to `docs/contest-draft.md`, and `GEMINI.md` mentions `pytest` instead of `unittest`.
- **Newest grading data:** `handoff/grading/GRADES-NEON.md` (15 Dec 2026) adds Gemini Neon as a 3rd reader on the 4B memos (17/18 pass, 1 partial, 0 fail), bringing combined 3-reader 4B totals to **50/54 pass, 4 partial, 0 fail**.
- **Broken links once published:** 29 `runs/` references exist across `handoff/**/*.md` (including `handoff/cross/README.md`, `handoff/fresh/README.md`, `handoff/grading/GRADES-9B.md`, `GRADES-NEON.md`, `CROSS_FRONTIER.md`) and `docs/*.md`, pointing to git-ignored `runs/`.
- **`.gitignore` gaps:**
  - `app/web/node_modules/` (~244 MB) is **not** ignored.
  - `xml_usc26@119-73/` (~54 MB raw US Code XML) is **not** ignored.
  - `maps/*.log` build logs (the only files in the publish set currently containing `/home/` paths) are **not** ignored.
  - Working scratch notes (`SubQ Contextmaxxing Contest.txt`, `round2 candidate prompt.txt`, `eval/chat answers.txt`) are **not** ignored.
- **Built maps & frontend build:**
  - `maps/` is ~26 MB total (largest single JSON ~4.5 MB); keeping it committed lets anyone run local queries without re-paying to map the 3 corpora.
  - `app/web/dist/` (~1.4 MB) stays committed so `app/server.py` serves the built UI without requiring Node/pnpm; its bundled libraries and `@fontsource*` OFL-1.1 fonts are attributed in `THIRD_PARTY_NOTICES.md`.
- **Module & eval file counts (verified by `ls`):** `harness/` contains **22** `.py` modules; `eval/` contains **15** files (14 published + 1 ignored `chat answers.txt`); `handoff/` contains `REPLIES.md` (not `README.md`).

## Scope

In scope:
- `.gitignore` hardening, `LICENSE` (MIT), `THIRD_PARTY_NOTICES.md`, and `samples/private/README.md`.
- Root `README.md` and `docs/RESEARCH.md`.
- `results/` directory (`summary.json`, `redaction-report.json`, 3 curated worked examples under `results/examples/`, `results/README.md`).
- Updating `GEMINI.md`, `docs/ui-brief.md`, `handoff/REPLIES.md`, and the 29 `runs/` references in `handoff/**/*.md` and `docs/*.md`; removing `docs/contest-draft.md` once migrated.
- `harness/README.md` and `eval/README.md` (complete indexes verified against disk).
- Automated verification test (`tests/test_public_docs.py`).

Out of scope:
- Changing core harness logic, prompts, or web app code.
- Re-running paid API evaluations or blind grading.
- `git push`, demo video/screenshots, X post, and contest entry form submission (owner-only actions).

## Priority Execution Order (Deadline-Safe Milestones)

Execute in this strict order so **every completed milestone leaves the repository in a clean, publishable state** before tonight's 23:59 PT deadline:

1. **Milestone 1 — Legal & Hygiene Foundation:** Update `.gitignore`, add `LICENSE` (MIT), add `THIRD_PARTY_NOTICES.md`, add `samples/private/README.md`, and add attribution header to `handoff/REPLIES.md`.
2. **Milestone 2 — Root Entry Point:** Write root `README.md` (covering §4 Savant usage, §7 tie-breaker, architecture, worked example, headline results, quickstart noting `app/web/dist/` works without Node, repo map separating Savant maps vs. locally derived files, and credits).
3. **Milestone 3 — Curated Evidence & Automated Verification:** Build `results/` (`summary.json`, `redaction-report.json`, `examples/`, `README.md`) and `tests/test_public_docs.py`; verify full test suite passes.
4. **Milestone 4 — Deep-Dive Research Doc & Link Cleanup:** Write `docs/RESEARCH.md`, fix `runs/` references across `handoff/**/*.md` and `docs/*.md`, update `GEMINI.md` (new links + `unittest`) and `docs/ui-brief.md`, and remove `docs/contest-draft.md`.
5. **Milestone 5 — Module & Dataset Indexes:** Write `harness/README.md` (all 22 `.py` modules) and `eval/README.md` (all 14 published files) from fresh `ls` listings, and re-run the full verification gate.

## Deliverables & Detailed Specifications

### 1. Legal, Privacy & Hygiene Foundation (Milestone 1)

- **`.gitignore` additions:**
  - `node_modules/`
  - `xml_usc26@119-73/`
  - `maps/*.log`
  - `SubQ Contextmaxxing Contest.txt`
  - `round2 candidate prompt.txt`
  - `eval/chat answers.txt`
- **`LICENSE`:** Standard MIT license (year 2026).
- **`THIRD_PARTY_NOTICES.md`:** Explicit attribution and license notes for:
  - **Models & APIs:** Subquadratic (`subq-savant-1.4`), Anthropic Claude (Opus, Sonnet — question writers, readers, frontier baseline), Google Gemini (question writer, frontier baseline, reader), OpenAI ChatGPT (1-round consumer chat test), Mistral (1-round consumer chat test), Z Chat (1-round consumer chat test), Alibaba Qwen (`Qwen3.5` 4B/9B, Apache-2.0), Ollama (MIT), OpenAI Whisper weights / Systran `faster-whisper` (MIT).
  - **Python dependencies:** `openai` (Apache-2.0), `pypdf` (BSD-3-Clause), plus optional dictation stack (`faster-whisper`, `ctranslate2`, `onnxruntime`, `PyYAML`, `av`, `click`, `protobuf`, `numpy`, `huggingface-hub`, `tokenizers`, `tqdm`).
  - **Frontend & bundled assets (`app/web/src/components/ui/` and `app/web/dist/`):** `react`, `vite`, `tailwindcss`, `@base-ui/react`, `@tanstack/react-query`, `shadcn/ui` (copied MIT components), `lucide-react` (ISC), `class-variance-authority` (Apache-2.0), `react-markdown`, `rehype-sanitize`, `remark-gfm`, `sonner`, and the 6 `@fontsource*` font families under **SIL Open Font License 1.1 (`OFL-1.1`)** with required OFL copyright/license notice.
  - **Public-law sources:** U.S. Consolidated Appropriations Act, 2021 (Pub. L. 116-260) and Federal Acquisition Regulation (FAR) (U.S. federal public domain, 17 U.S.C. § 105); **Corporations Act 2001 (Cth)** attributed to the Commonwealth of Australia / Federal Register of Legislation under **CC BY 4.0** (with license link and notice that `maps/corporations_act*.json` are derived maps/indexes).
- **`samples/private/README.md`:** Explicitly states that every company name, person name, address, identifier, dollar amount, and contract clause in `samples/private/` is **100% fictional**, created solely to test local redaction and override detection without exposing any real client or personal data (§5).
- **`handoff/REPLIES.md`:** Add a top attribution header stating that the verbatim consumer chat replies in `handoff/replies/` and `handoff/REPLIES.md` are outputs from OpenAI ChatGPT, Google Gemini, Mistral, and Z Chat on public-law research memos, published verbatim with attribution for verifiability.

### 2. Root `README.md` (Milestone 2)

Top-down structure readable by judges and AI agents in under 3 minutes:
- **Title & Pitch:** Whole-document legal mapping with SubQ Savant (4M context) paired with local, privacy-preserving research on consumer hardware.
- **The Problem:** Silent overrides across multi-million-token statutes/contracts that short-context RAG misses, plus law-firm confidentiality constraints.
- **How This Project Uses SubQ Savant (§4 & §7 Tie-Breaker):** Why single-pass 4M-token context is essential to detect silent overrides where the affected clause never cites the overriding clause, contrasted with short-context + RAG and local-only reasoning.
- **Architecture Overview:** Concise Mermaid diagram (Public/Redacted Doc → Savant 4M Map → Local Qwen 4B/9B + deterministic Python → Verbatim Research Memo → Lawyer / Reader Follow-Up Loop).
- **Worked Example (Silent Override Walkthrough):** Concrete end-to-end walkthrough of one silent override from question → Savant map link → verbatim memo → verified answer, linking to `results/examples/`.
- **Headline Results:** Compact table synchronized with `results/summary.json`:
  - 4B local memos + reader dialogue: **33/36 pass** (Savant + Sonnet; 3 partial, 0 fail) and **17/18 pass** (Gemini Neon; 1 partial, 0 fail) → **50/54 pass, 4 partial, 0 fail** across all 3 readers.
  - 9B local memos + reader dialogue: **30/36 pass, 6 partial, 0 fail** (Savant + Sonnet + Opus).
  - Frontier whole-document baseline (9 cross questions): Savant 7/9 (failed FAR business-day listing), Opus 9/9, Gemini 7/7 answered (2 run errors).
  - 1-round consumer chat apps (ChatGPT, Gemini, Z Chat, Mistral): passed whenever the memo held the answer, zero hallucinated law on gaps.
  - Private-document redaction test on fictional `samples/private/supply_agreement.txt` (explicitly marked fictional): 12/12 built-in override links found redacted vs. 11/12 plain; 240/240 verbatim quotes; 0 original values leaked.
- **Quickstart:** `.venv` setup, running `app/server.py` (noting `app/web/dist/` is pre-built so no Node/pnpm is required to view the UI), running `.venv/bin/python -m unittest discover -s tests`, and inspecting `results/examples/`.
- **Repository Map:** Table of all top-level directories, explicitly distinguishing **Savant-generated maps** (`maps/caa2021.json`, `maps/corporations_act.json`, `maps/far.json`) from **locally derived files** (`*.index*.json`, `*.terms.json`, `*.situations.json`).
- **Credits & License:** Summary credits naming Subquadratic Savant, Anthropic Claude, Google Gemini, OpenAI ChatGPT, Mistral, Z Chat, Qwen, Ollama, faster-whisper, and public-law sources, linking to `LICENSE` and `THIRD_PARTY_NOTICES.md`.

### 3. Curated, Committed Evidence (`results/`) (Milestone 3)

- **Sanitization rules (applied uniformly to every copied artifact in `results/`):**
  1. Rewrite any absolute local path (`/home/<user>/.../savant-legal-demo/...`) to a repo-relative path.
  2. Strip any hostnames, OS usernames, or environment variable values.
  3. Preserve run IDs (e.g., `20261214T053422Z-memo-dialogue`) and UTC timestamps as provenance.
- **`results/summary.json`:** Machine-readable JSON containing:
  - Corpus metadata (name, official source, map path, stats from `maps/*.report.md`).
  - All 18 questions (`id`, `set`, `corpus`, `category`, `writer`, and per-configuration grades using the fixed enum `"pass" | "partial" | "fail" | "error" | null` where `null` means not run: `local_4b_savant`, `local_4b_sonnet`, `local_4b_neon`, `local_9b_savant`, `local_9b_sonnet`, `local_9b_opus`, `frontier_savant`, `frontier_opus`, `frontier_gemini`, and 1-round chat app grades where run).
  - Redaction test metrics.
  - `totals` block where every entry records `{"pass": int, "partial": int, "fail": int, "error": int, "n": int}` (`n` = count of non-null grades) so sparse sets (9B Sonnet 17 + Savant 18 + Opus 1 = 36; frontier 9 cross questions; partial chat-app coverage) are unambiguous.
- **`results/redaction-report.json`:** Sanitized copy of `runs/20261214T050543Z-map-private/report.json`.
- **`results/examples/`:** Three sanitized end-to-end worked examples copied from verified 4B runs (`runs/20261214T053422Z-memo-dialogue/qwen3.5_4b/` and `runs/20261214T145409Z-memo-dialogue/qwen3.5_4b/`):
  1. `01-silent-override-sustainability/` (`X-opus-override`)
  2. `02-completeness-business-days/` (`X-opus-completeness`)
  3. `03-fresh-override-mci-dividend/` (`F-savant-corporations_act-override`)
  Each folder contains `README.md` (with explicit provenance: source run ID, local model, map file, grading row reference in `handoff/grading/`, and links to the memo and both dialogues), `memo.md`, `dialogue-savant.md` (sanitized copy of `savant.md`), and `dialogue-sonnet.md` (sanitized copy of `sonnet.md`); `trace.jsonl` and `forms.json` are omitted.
- **`results/README.md`:** Short guide to `summary.json`, `redaction-report.json`, and `examples/`.

### 4. Deep-Dive Research Doc & Link Cleanup (Milestone 4)

- **`docs/RESEARCH.md`:** Full 6-stage research arc (Corpus selection → 4M mapping → Local-only failure mode → Verbatim memo + follow-up pivot → Multi-angle evaluation across 4B/9B/3 readers/frontier/consumer chat apps → Redaction & privacy proof), consolidated tables linked to `results/summary.json` and `results/examples/`, honest limitations, and reproducible CLI commands.
- **Fix all 29 `runs/` references** across `handoff/**/*.md` and `docs/*.md`: point references that have a curated copy in `results/` to that committed path, and annotate remaining raw run references explicitly as `(local run log, git-ignored; summarized in results/summary.json)` without Markdown link syntax to non-existent paths.
- **Update `GEMINI.md` and `docs/ui-brief.md`:** Replace `docs/contest-draft.md` references with `README.md` and `docs/RESEARCH.md`, add `results/` to `GEMINI.md`'s layout, and update `GEMINI.md`'s test command to `.venv/bin/python -m unittest discover -s tests`.
- **Remove `docs/contest-draft.md`** once its content is migrated to `README.md` and `docs/RESEARCH.md`.

### 5. Module & Dataset Indexes (Milestone 5)

- **`harness/README.md`:** Built from a fresh `ls harness/*.py` (all **22** `.py` modules), grouped into *Core pipeline*, *Evaluation & benchmark runners*, and *Shared utilities & test doubles*.
- **`eval/README.md`:** Built from a fresh `ls eval/` (all **14** non-ignored files, including `writer_prompts.json`, `fresh_writer_prompts.json`, `ordinary_questions.md`, `baseline_chat_sheet.md`, `scenario_chat_sheet.md`, and `_sample_question_format.json`), distinguishing canonical evaluation sets from earlier development sets.

## Verification & Test Coverage Rationale

- **Why automated verification is required:** Documentation and curated results easily drift from source numbers, leave broken links to git-ignored `runs/` or removed drafts, miss newly added files in indexes, or accidentally leak `/home/<user>` paths or secrets into a public §5 submission.
- **New test module `tests/test_public_docs.py`:**
  1. **Schema & aggregate consistency:** Parses `results/summary.json`, validates all 18 questions and the grade enum (`"pass" | "partial" | "fail" | "error" | null`), and asserts every `totals` entry's `pass`/`partial`/`fail`/`error`/`n` matches the non-null per-question counts.
  2. **Headline drift check:** Tags each headline ratio in `README.md` and `docs/RESEARCH.md` with invisible HTML comment markers (`<!-- metric:<totals_key> -->50/54<!-- /metric -->`), and asserts every tagged ratio matches `f"{totals[key]['pass']}/{totals[key]['n']}"` in `results/summary.json`.
  3. **Repo-wide Markdown link check:** Scans **every** committed/non-ignored `*.md` file (excluding `docs/plans/`), verifies every relative link resolves to an existing file on disk and does not target `runs/`.
  4. **Repo-wide secret & PII scan:** When inside a git work-tree (`git rev-parse --is-inside-work-tree` succeeds; otherwise calls `self.skipTest(...)` so GitHub ZIP downloads still pass), enumerates files via `git ls-files --cached --others --exclude-standard`, scans every text file under 5 MB (allowlisting `docs/plans/*` and `tests/test_public_docs.py` itself), and fails on `/home/`, anchored secret patterns (`(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}`, `SUBQ_API_KEY\s*=\s*['"]?(?!<|your|\$)[A-Za-z0-9_-]{8,}`), or unignored `.env`/`.countersign/`. Includes a unit test verifying the secret regexes catch a synthetic key and ignore ordinary words like `risk-` and `task-`.
  5. **Index completeness:** Asserts every `harness/*.py` file (all 22) is named in `harness/README.md` and every non-ignored `eval/*` file (all 14) is named in `eval/README.md`.
- **Full regression gate:** `.venv/bin/python -m unittest discover -s tests` (163 existing tests + new `test_public_docs.py`) must pass with 0 failures.
- **Git hygiene check:** Verify `git check-ignore` matches `.env`, `.countersign/`, `runs/`, `app/web/node_modules/`, `xml_usc26@119-73/`, `maps/*.log`, and the 3 scratch files.

## Branch & Rollout

- Cut a working feature branch (e.g., `docs/public-repo-prep`) from `main` before committing anything; never commit directly to `main` without owner review, and never run `git push` automatically.
- Owner reviews the diff, merges to `main`, and runs `git push`.

## Resolved Owner Decisions

1. **License:** MIT (`LICENSE` + `THIRD_PARTY_NOTICES.md`).
2. **Scratch files (`SubQ Contextmaxxing Contest.txt`, `round2 candidate prompt.txt`, `eval/chat answers.txt`):** Git-ignore them.
3. **`docs/contest-draft.md`:** Remove once migrated to `README.md` and `docs/RESEARCH.md`.
4. **Raw consumer chat replies (`handoff/replies/`):** Publish verbatim with attribution (attributed in `handoff/REPLIES.md` and `THIRD_PARTY_NOTICES.md`).
