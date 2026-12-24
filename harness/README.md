# Harness Engine & Evaluation Runners (`harness/`)

Plain-Python engine for whole-document Savant mapping, deterministic indexing, local verbatim memo generation, the local research chat, local redaction, and the remaining research runners.

The AI-reader simulation used to evaluate the memos (reader loop, graders, prompt packs, frontier baselines) is not part of this repository.

## Core Pipeline

| Module | Role |
|---|---|
| `build_map.py` | Calls SubQ Savant (`subq-savant-1.4`) in whole-document context to build structural & silent-override maps (`maps/*.json` + `*.report.md`). Also holds the prompt for a client matter, which asks for whole chains and open facts. |
| `build_index.py` | Deterministically builds local section, cross-reference, and thesaurus indexes (`maps/*.index.json`, `maps/*.index-thes.json`) from a Savant map + source text. |
| `build_terms.py` | Extracts terms and situation lookup tables (`maps/*.terms.json`, `maps/*.situations.json`) to improve local candidate retrieval. |
| `memo_pipeline.py` | Deterministic section selection, subsection slicing (~3,000 tokens), local Ollama Qwen form extraction, word-for-word quote verification, 2-round pointer following, and rule-checked topic labeling. |
| `chat.py` | The research chat: builds the first memo, then routes each follow-up to a fetch (a named provision or quoted term, resolved by Python via `memo_pipeline.supplement`) or to fresh research on the follow-up question. Stores a chat in `runs/<stamp>-chat/`. Never calls a cloud model. |
| `research.py` | Researches one message for `chat.py`: splits it into questions, sends each to code (`rank_sections.py`), the local model (`memo_pipeline.py`) or back to the user by its type (`route_by_type.py`), and writes one memo. |
| `chains.py` | Whole chains for a question: the ones the matter's map records, or, for older maps, its pairs joined up (a term, what changed it in other documents, the law that limits it, that law's exceptions). Writes a quote for each step, and lists facts the documents do not settle. Python only; used by both kinds of memo. |
| `intake.py` | The opening questions of a client matter. Each must be answered or skipped before the matter can be mapped; the answers become one more document, named after the matter, redacted and reviewed like the rest. Questions a map raises are added to it when answered. |
| `redact.py` | Local-only redaction of private documents (matter list, regex patterns, consistent placeholders, pre-send leak check, and local restoration). |
| `redaction_keep.py` | The built-in keep-list: common words, contract roles, time zones, large places, public agencies and company suffixes that the name finder never redacts on its own (matter-list names always are). States, provinces and territories are never kept: `STATE_NAMES` and `STATE_CODES` list them so they reach the model. One place to extend. |
| `name_classify.py` | Uses local Qwen3.5 4B/9B to classify capitalised phrases (identifying names/addresses to redact while preserving defined terms and job titles). |
| `matters.py` | Client matters for the web app: local storage under `matters/<id>/`, case-file text extraction (TXT/MD/PDF/DOCX/HTML/XML, and with optional OCR scanned or image-only PDFs and images, read by a background worker whose lines the local model may flag but never changes), two-pass redaction across all files, the pre-send leak gate, a review step (the redacted prompt is saved, compared side by side with the originals and searchable, and only the approved bytes are sent), one redacted Savant map per matter (skipped when nothing changed; Savant may stop once to ask for facts, and goes on from the same conversation, kept in `turn.json`, when everything it has read is unchanged), local restore and a contract index. |
| `ocr.py` | Optional OCR for scanned PDFs, PDFs printed as images, and image files (PNG, JPEG, TIFF, WebP), on this computer: decides which PDF pages need it (no text layer, almost no text on an image page, or a broken text layer), renders them, and reads them with RapidOCR using the models bundled in its package (its downloader is disabled). Only this module imports the OCR packages (`requirements-ocr.txt`), lazily. |
| `platforms.py` | Which kinds of computer the optional extras (dictation, OCR) have ready-made builds for. Standard library only, shared by `install.py` and `ocr.py`. |
| `config.py` | Shared local settings: reads and writes `.env` (locked, atomic, mode 0600), normalises `OLLAMA_HOST`, and picks the default local model (`LOCALMEMO_MODEL`, else the hardware recommendation). Standard library only, so `install.py` can use it before the venv exists. |
| `hardware.py` | Recommends `qwen3.5:9b`, `qwen3.5:4b` or none from the GPU or memory (NVIDIA VRAM, Apple Silicon unified memory, system RAM), and checks that a pulled model sits fully in GPU memory at the app's context size. |
| `extract_docs.py` | Re-extracts the committed public-law text (`documents/.extracted/`) from the original PDF/XML files. Not needed on a fresh clone. |
| `explorer.py` | Override Explorer data: flattens a map's modifiers (`maps/<doc>.json` or a client matter's `map.json`) into pairs with a location for each quote (a section label from the committed index for public law; a file and line for a matter, found at read time), a verified flag, the kind grouped as override, limit, delay or other, and the source text around a quote. Read-only; never calls Savant. |

## Research Runners

| Module | Role |
|---|---|
| `run_candidates.py` | Test 1 CLI harness: runs Savant candidate-document search with guarded web/document tools. |
| `run_local.py` | Early local-only runner where small models attempted to answer questions directly (documented failure mode in [docs/RESEARCH.md](../docs/RESEARCH.md)). |
| `run_branches.py` | Multi-branch local retrieval & reasoning experiments used during architecture iteration. |
| `map_private_test.py` | End-to-end privacy benchmark comparing plain vs. redacted Savant mapping on the fictional `samples/private/supply_agreement.txt`. |

## Research Without a Language Model, and Routing

| Module | Role |
|---|---|
| `rank_sections.py` | Ranks sections for a question with arithmetic only: Savant's chains first, then word matching, Savant's topics and map links. Used by `research.py`. |
| `route_question.py` | Decides how to research a question: stop if the map is out of date, else the local model sorts it as ordinary (code) or list (model). Decides only. Not used by the app yet. |
| `route_by_answer.py` | Second router under test: splits a message into its questions, drafts a pretend yes/no, fact and list answer to each, and routes by which reads naturally. Splitting works; the drafts judge worse than `route_question.py`. Not used by the app. |
| `route_by_type.py` | Third router under test, and the best so far: splits a message into its questions, the local model picks one of seven types for each, and a Python table sends it to code or the model. Used by `research.py`. |
| `embed.py` | Optional meaning scores for `rank_sections.py` from a small embedding model in Ollama. Needs numpy, which `requirements.txt` does not install. |

## Shared Utilities & Test Doubles

| Module | Role |
|---|---|
| `fetch.py` | SSRF-guarded HTTP/HTTPS fetcher with DNS-pinning, size/time limits, ZIP/PDF text extraction, and HTML/XML stripping. |
| `tools.py` | Strict JSON-schema local function tools (`fetch_url`, `measure_document`, `search_document`, `read_document`) and dispatcher. |
| `fake_model.py` | Scripted fake Responses API client used by `--dry-run` and unit tests (no API key or network required). |
| `build_cross.py` | Merges per-writer cross questions into `eval/cross_questions.json`. |
| `probe_ctx.py` | Probes effective local Ollama context window behavior on consumer hardware. |
| `savant_code.py` | Helper script used for Savant code-generation staging experiments. |
