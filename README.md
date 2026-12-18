# LocalMemo — Whole-Document Legal Mapping with SubQ Savant & Local Research

> Map million-token legal documents **once** with **SubQ Savant** (4M-token context) to catch **silent overrides**, then research locally on consumer hardware with **Qwen 4B/9B** and deterministic Python—producing verbatim, verified research memos while keeping private client documents off the cloud.

*Built for SubQ's Contextmaxxing Contest (`#BuiltWithSavant #contest`).*

---

## The Problem

Law firms answer high-stakes questions against documents far larger than short-context models can hold at once: multi-million-token legislation, regulations, and confidential deal packages. The hardest legal questions turn on **silent overrides**—provisions whose plain meaning is delayed, limited, or displaced by another provision hundreds of pages away, with **no cross-reference at the affected clause**:

- A transitional schedule silently delays a statutory reporting obligation (`Corporations Act 2001` s 292A vs. Part 10.77).
- An advance-payments clause overrides an assignment-of-claims right `"notwithstanding any other provision"` (`FAR` 32.412 / 52.232-12).
- Mandatory business-day notice obligations are scattered across five unrelated clauses (`FAR` Part 52).

Traditional **chunking + RAG fails** on silent overrides because the chunk answering the user's question never mentions the overriding provision, so retrieval never fetches it. Meanwhile, sending unredacted client files to cloud frontier models on every query violates law-firm confidentiality.

---

## How This Project Uses SubQ Savant

LocalMemo uses **SubQ Savant (`subq-savant-1.4`, 4M-token context)** for the one step that a short-context model with RAG cannot match: **whole-document structural & override mapping**.

1. **Map once with Savant (4M-token context):** Savant reads an entire multi-million-token statute or locally redacted contract (`harness/build_map.py`) and builds a persistent structural map (`maps/*.json`) recording document structure, global reading rules, concepts, and **directional modifier links**—specifically which provisions limit, delay, extend, or silently override other provisions.
   - Public-law maps (`caa2021.json`, `corporations_act.json`, `far.json`) are built once and shared across every future query.
   - Private documents are redacted locally first (`harness/redact.py` + `harness/name_classify.py`) using consistent placeholders (`[PARTY_1]`, `[AMOUNT_3]`) so Savant still sees relational structure without ever seeing client identities or deal values.
2. **Research locally with a small model + deterministic Python:** On every user question, deterministic Python selects candidate sections using the Savant map's concepts and modifier links plus exact-wording hits, slices sections at subsection boundaries (~3,000 tokens each), and has a local **Qwen3.5 4B or 9B** model (via Ollama) fill a strict extraction form per slice.
3. **Verbatim memos, zero local legal conclusions:** Python verifies every quote word-for-word against the source text, widens quotes to full sentences, follows cross-references for two rounds, and strips any local commentary that applies law to facts. The local model acts strictly as a page-fetcher; reasoning stays with the lawyer (or a frontier reader seeing **only** the verified memo).
4. **Interactive follow-up loop:** If the lawyer or reader model spots a missing provision, they ask for it by citation or search term; Python fetches the exact verbatim text and returns it without commentary.

```mermaid
flowchart LR
    A["Public Law or<br/>Locally Redacted Contract"] -->|"Map once (4M context)"| B["SubQ Savant<br/>(subq-savant-1.4)"]
    B --> C["Persistent Map<br/>(maps/*.json)"]
    C --> D["Local Python + Qwen 4B/9B<br/>(Unredacted Doc Stays Local)"]
    Q["Legal Question"] --> D
    D -->|"Verified quotes +<br/>override links"| E["Verbatim Research Memo"]
    E --> F["Lawyer or Reader Model<br/>(Sees Memo Only)"]
    F -->|"Follow-up citation<br/>or search request"| D
```

---

## Worked Example: Catching a Silent Override

**Question (`X-opus-override`):** A CFO checks the general sustainability-reporting thresholds in *Corporations Act 2001 (Cth)* s 292A and concludes the company must report for the financial year starting 1 July 2026. Is the CFO right?

1. **Why naive RAG fails:** Reading s 292A alone confirms the company exceeds the general size thresholds. Section 292A gives no obvious standalone answer about phased commencement for Group 2 vs. Group 3 entities.
2. **What Savant's map caught:** During whole-document mapping, Savant linked s 292A to the transitional phasing provisions in **Part 10.77 / s 1707B** thousands of lines away.
3. **What LocalMemo delivered:** Qwen3.5 4B (on an 8 GB RTX 3070) assembled a verbatim research memo quoting s 292A and its cross-references; when the reader requested the transitional provisions in follow-up rounds, Python returned them verbatim, and **all 3 readers (Savant, Claude Sonnet, and Gemini Neon) passed**.

See the full sanitized memo and reader dialogues in [results/examples/01-silent-override-sustainability/](results/examples/01-silent-override-sustainability/README.md).

---

## Evaluation Summary

We evaluated LocalMemo across **3 real public-law corpora** (Consolidated Appropriations Act 2021, Corporations Act 2001, Federal Acquisition Regulation) using **18 reverse-engineered questions** (9 cross-model questions written by Opus, Gemini, and Savant + 9 fresh questions written after the pipeline was built and audited quote-by-quote in [eval/fresh_questions_audit.md](eval/fresh_questions_audit.md)).

| Evaluation Track | Result | Notes |
|---|---|---|
| **Local Qwen3.5 4B memos → 3 readers** (Savant, Sonnet, Gemini Neon; up to 3 rounds) | **<!-- metric:local_4b_all_3_readers -->49/54<!-- /metric --> pass**, 4 partial, 0 fail | Savant + Sonnet: <!-- metric:local_4b_savant_sonnet -->33/36<!-- /metric --> pass (15/18 cross, 18/18 fresh); Gemini Neon: <!-- metric:local_4b_neon -->16/18<!-- /metric --> pass (8/9 cross, 8/9 fresh). 5–10 min/memo on an 8 GB RTX 3070. |
| **Local Qwen3.5 9B memos → readers** (MacBook Air M5 16 GB; up to 3 rounds) | **<!-- metric:local_9b_all_readers -->30/36<!-- /metric --> pass**, 6 partial, 0 fail | Every partial was a conservative hedge on an unquoted element, never a wrong conclusion. 6–34 min/memo. |
| **Frontier whole-document baseline** (9 cross questions, full document access) | Savant <!-- metric:frontier_savant -->7/9<!-- /metric -->, Opus <!-- metric:frontier_opus -->9/9<!-- /metric -->, Gemini <!-- metric:frontier_gemini:answered -->7/7<!-- /metric --> (+2 run errors) | Savant reading the whole FAR in context **failed** the 5-clause business-day listing (found 3/5 after 63 min). LocalMemo memos passed it in **10/10** reader dialogues. |
| **1-round consumer chat apps** (ChatGPT, Gemini, Z Chat, Mistral; no follow-ups) | Passed whenever memo held the answer; **0 hallucinations** on gaps | Apps flagged exact missing citations on gaps and rejected faulty local notes (which motivated removing local interpretations completely). |
| **Private-document redaction test** (fictional [supply_agreement.txt](samples/private/supply_agreement.txt), 12 planted silent overrides) | **<!-- metric:redaction_links_redacted -->12/12<!-- /metric --> links redacted** vs. <!-- metric:redaction_links_plain -->11/12<!-- /metric --> plain | 240/240 verbatim quotes restored in original; **0 original values leaked** in Savant's output. *(All data in `samples/private/` is 100% fictional.)* |

For the full 6-stage research narrative, per-question tables, hardware benchmarks, and honest limitations (including non-blind grading and listing-table noise), read **[docs/RESEARCH.md](docs/RESEARCH.md)** and machine-readable **[results/summary.json](results/summary.json)**.

---

## Quickstart

### 1. Setup & Run Unit Tests (No API Key Required)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests
```

### 2. Run the Local Web UI (`127.0.0.1` Only)

`app/web/dist/` is pre-built and committed, so you **do not need Node or pnpm** to run the web interface:

```bash
.venv/bin/python app/server.py
# Open http://127.0.0.1:8765/
```

To enable Savant as a reader or map builder, export `SUBQ_API_KEY` from `.env` (never committed):

```bash
set -a && . ./.env && set +a && .venv/bin/python app/server.py
```

**Try it without any setup.** On a fresh clone, with no API key and no Ollama, the launch screen offers **View demo data**: three worked examples on public law (memo, each reader's rounds, and every cited provision), read-only. It stays available later under **Settings → Demo data**. The demo is a committed bundle in [demo/](demo/manifest.json); it never shows up in your own workspace, and it cannot start a live run or open a client matter.

Live local research requires [Ollama](https://ollama.com) with `qwen3.5:4b` (or `qwen3.5:9b`). Optional local-only voice dictation setup is documented in [app/README.md](app/README.md).

### 3. Inspect Curated Evidence Without Running Models

Open the demo (above), or browse the committed worked examples in [results/examples/](results/README.md), the structured scorecard in [results/summary.json](results/summary.json), and the redaction proof in [results/redaction-report.json](results/redaction-report.json).

---

## Repository Map

| Path | Role |
|---|---|
| [app/](app/README.md) | Local-only stdlib HTTP server (`app/server.py`, binds `127.0.0.1`), optional local dictation, and React/Vite/shadcn UI (`app/web/` + pre-built `app/web/dist/`). |
| [docs/RESEARCH.md](docs/RESEARCH.md) | Complete 6-stage research methodology, architecture evolution, consolidated grading tables, limitations, and reproducibility commands. |
| [results/](results/README.md) | Curated, sanitized evidence committed from runs: `summary.json`, `redaction-report.json`, and 3 end-to-end worked examples. |
| [harness/](harness/README.md) | Core Python engine (Savant mapping, indexing, memo pipeline, reader dialogue, redaction) plus evaluation runners (23 modules). |
| [maps/](maps/) | Pre-built public-law artifacts: **Savant-generated maps** (`caa2021.json`, `corporations_act.json`, `far.json` + `*.report.md`) and **locally derived indexes/terms/situations** (`*.index*.json`, `*.terms.json`, `*.situations.json`). |
| [eval/](eval/README.md) | Canonical evaluation question sets (`cross_questions.json`, `fresh_questions.json`, `fresh_questions_audit.md`) and earlier development sets. |
| [handoff/](handoff/REPLIES.md) | Reader test packs, answer keys, grading summaries (`handoff/grading/`), and verbatim 1-round consumer chat replies (`handoff/replies/`). |
| [prompts/](prompts/) | System/user prompt templates for candidate search and smoke tests. |
| [samples/private/](samples/private/README.md) | **100% fictional** synthetic contract and matter list used to test local redaction and name classification. |
| [tests/](tests/) | Unit test suite (`unittest`), including deterministic doc, link, metric-drift, and secret-hygiene verification (`test_public_docs.py`). |
| [PLAN.md](PLAN.md) | Original Test 1 design plan (candidate document search harness). |

---

## Credits & License

Licensed under the **MIT License** — see [LICENSE](LICENSE).

This project uses and credits:
- **SubQ Savant (`subq-savant-1.4`)** by Subquadratic for 4M-token whole-document mapping and evaluation.
- **Qwen3.5 (4B/9B)** (Apache-2.0) and **Ollama** (MIT) for local-only reading and name classification.
- **Anthropic Claude** (Opus, Sonnet), **Google Gemini** (Gemini Neon / Gemini), **OpenAI ChatGPT**, **Mistral**, and **Z Chat** for evaluation writing, baselines, and reader comparisons.
- **faster-whisper / Whisper** (MIT), **React / Vite / shadcn/ui / Tailwind CSS**, and bundled **@fontsource** fonts (SIL OFL-1.1).
- Public-law corpora from **U.S. Congress / GovInfo** (CAA 2021, Public Domain), **U.S. GSA / DoD / NASA** (FAR, Public Domain), and the **Commonwealth of Australia / Federal Register of Legislation** (*Corporations Act 2001 (Cth)*, licensed under **CC BY 4.0**).

Full license texts, package versions, and attributions are in **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**.
