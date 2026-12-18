# Harness Engine & Evaluation Runners (`harness/`)

Plain-Python engine for whole-document Savant mapping, deterministic indexing, local verbatim memo generation, reader follow-up dialogues, local redaction, and evaluation harnesses.

## Core Pipeline

| Module | Role |
|---|---|
| `build_map.py` | Calls SubQ Savant (`subq-savant-1.4`) in whole-document context to build structural & silent-override maps (`maps/*.json` + `*.report.md`). |
| `build_index.py` | Deterministically builds local section, cross-reference, and thesaurus indexes (`maps/*.index.json`, `maps/*.index-thes.json`) from a Savant map + source text. |
| `build_terms.py` | Extracts terms and situation lookup tables (`maps/*.terms.json`, `maps/*.situations.json`) to improve local candidate retrieval. |
| `memo_pipeline.py` | Deterministic section selection, subsection slicing (~3,000 tokens), local Ollama Qwen form extraction, word-for-word quote verification, 2-round pointer following, and rule-checked topic labeling. |
| `memo_dialogue.py` | Runs the interactive reader follow-up loop (Savant, Claude Sonnet/Opus, Gemini Neon) against a generated research memo, resolving citation/search requests deterministically. |
| `redact.py` | Local-only redaction of private documents (matter list, regex patterns, consistent placeholders, pre-send leak check, and local restoration). |
| `name_classify.py` | Uses local Qwen3.5 4B/9B to classify capitalised phrases (identifying names/addresses to redact while preserving defined terms and job titles). |
| `matters.py` | Client matters for the web app: local storage under `matters/<id>/`, case-file text extraction (TXT/MD/PDF/DOCX/HTML/XML), two-pass redaction across all files, the pre-send leak gate, a review step (the redacted prompt is saved, compared side by side with the originals and searchable, and only the approved bytes are sent), one redacted Savant map per matter (skipped when nothing changed), local restore and a contract index. |
| `explorer.py` | Override Explorer data: flattens a map's modifiers (`maps/<doc>.json` or a client matter's `map.json`) into pairs with a location for each quote (a section label from the committed index for public law; a file and line for a matter, found at read time), a verified flag, the kind grouped as override, limit, delay or other, and the source text around a quote. Read-only; never calls Savant. |

## Evaluation & Benchmark Runners

| Module | Role |
|---|---|
| `run_candidates.py` | Test 1 CLI harness: runs Savant candidate-document search with guarded web/document tools (see [PLAN.md](../PLAN.md)). |
| `run_baseline.py` | Runs Savant whole-document baseline answers against evaluation question sets. |
| `run_agents.py` | Runs frontier agent baselines (Claude Code / Gemini CLI with file tools) on the cross question set. |
| `run_local.py` | Early local-only runner where small models attempted to answer questions directly (documented failure mode in [docs/RESEARCH.md](../docs/RESEARCH.md)). |
| `run_branches.py` | Multi-branch local retrieval & reasoning experiments used during architecture iteration. |
| `handoff_pack.py` | Packages generated memos into standalone prompt packs (`handoff/cross/`, `handoff/fresh/`) for blind/consumer-chat testing. |
| `collect_replies.py` | Parses pasted consumer chat replies from `handoff/REPLIES.md` into per-app files under `handoff/replies/`. |
| `memo_judge.py` | Automated helper for grading memo outputs against answer keys. |
| `grade_neon.py` | Grading script for evaluating Gemini Neon reader dialogues against cross and fresh answer keys (`handoff/grading/GRADES-NEON.md`). |
| `map_private_test.py` | End-to-end privacy benchmark comparing plain vs. redacted Savant mapping on the fictional `samples/private/supply_agreement.txt`. |

## Shared Utilities & Test Doubles

| Module | Role |
|---|---|
| `fetch.py` | SSRF-guarded HTTP/HTTPS fetcher with DNS-pinning, size/time limits, ZIP/PDF text extraction, and HTML/XML stripping. |
| `tools.py` | Strict JSON-schema local function tools (`fetch_url`, `measure_document`, `search_document`, `read_document`) and dispatcher. |
| `fake_model.py` | Scripted fake Responses API client used by `--dry-run` and unit tests (no API key or network required). |
| `build_cross.py` | Merges per-writer cross questions into `eval/cross_questions.json`. |
| `probe_ctx.py` | Probes effective local Ollama context window behavior on consumer hardware. |
| `savant_code.py` | Helper script used for Savant code-generation staging experiments. |
