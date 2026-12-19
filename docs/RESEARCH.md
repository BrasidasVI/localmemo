# Research Process, Methodology & Results (`docs/RESEARCH.md`)

This document records the 6-stage research process that established the viability, accuracy, and privacy properties of **LocalMemo**. Every aggregate number below is backed by machine-readable data in [results/summary.json](../results/summary.json) and verified automatically by [tests/test_public_docs.py](../tests/test_public_docs.py).

---

## Executive Summary

Law firms need reliable answers from million-token statutes, regulations, and private contracts where **silent overrides** change a provision's meaning without any cross-reference at the affected clause.

Our core finding across 3 real legal corpora and 18 reverse-engineered questions:
- **Small local models (Qwen3.5 4B/9B) fail when asked to reason directly** — even when handed the right law, they miss clauses or reach the wrong legal conclusion.
- **Separating whole-document mapping (SubQ Savant, 4M context) from deterministic local quoting (Qwen 4B/9B + Python) and reader reasoning solves the problem:**
  - Across **3 frontier readers** (Savant, Claude Sonnet, Gemini Neon) reading **4B local memos** with up to 3 follow-up rounds: **<!-- metric:local_4b_all_3_readers -->49/54<!-- /metric --> pass**, 5 partial, **0 fail** (Savant + Sonnet: <!-- metric:local_4b_savant_sonnet -->33/36<!-- /metric -->; Gemini Neon: <!-- metric:local_4b_neon -->16/18<!-- /metric -->).
  - Across **9B local memos** (MacBook Air M5): **<!-- metric:local_9b_all_readers -->30/36<!-- /metric --> pass**, 6 partial, **0 fail**.
  - On the **FAR business-day completeness question** (`X-opus-completeness`), Savant reading the whole FAR in context **failed** (3/5 clauses after 63 minutes), whereas LocalMemo's memos passed in **10/10** reader dialogues (and 4/4 consumer chat apps in 1 round).
  - On a **fictional private supply agreement** with 12 planted silent overrides, mapping the locally redacted text found **<!-- metric:redaction_links_redacted -->12/12<!-- /metric -->** links (vs. **<!-- metric:redaction_links_plain -->11/12<!-- /metric -->** plain) with **240/240** verbatim quotes restored and **0** leaked original values.

---

## Stage 1 — Corpus Selection

Before building the application, we verified that Savant and peer models could locate and verify real, publicly available legal documents between 1M and 4M tokens containing genuine silent overrides (see [PLAN.md](../PLAN.md) and [eval/candidates.md](../eval/candidates.md)).

We selected three diverse, real-world legal corpora:

| Corpus | Official Source | Savant Map | Entries | Groups | Verified Quotes | Map Build Tokens (In / Out) | Build Time |
|---|---|---|---:|---:|---|---:|---:|
| **Consolidated Appropriations Act, 2021** (Pub. L. 116-260) | U.S. Congress / GovInfo (Public Domain) | [maps/caa2021.json](../maps/caa2021.json) ([report](../maps/caa2021.report.md)) | 380 | 22 | 908/1002 (90.6%) | 9,894,076 / 261,851 | 1,913.7 s |
| **Corporations Act 2001 (Cth)** (Comp. 149, Vols 1–7) | Australian Federal Register of Legislation (CC BY 4.0) | [maps/corporations_act.json](../maps/corporations_act.json) ([report](../maps/corporations_act.report.md)) | 295 | 9 | 1127/1166 (96.7%) | 10,043,270 / 227,393 | 1,804.5 s |
| **Federal Acquisition Regulation** (48 CFR Ch. 1) | U.S. GSA/DoD/NASA eCFR (Public Domain) | [maps/far.json](../maps/far.json) ([report](../maps/far.report.md)) | 314 | 3 | 1280/1319 (97.0%) | 2,798,033 / 109,030 | 985.1 s |

---

## Stage 2 — Single-Pass Whole-Document Mapping (SubQ Savant)

Using `harness/build_map.py`, SubQ Savant (`subq-savant-1.4`, effort `high`) reads each corpus in whole-document context and emits a structured JSON map recording:
- Hierarchical structure and section groupings;
- Global reading rules (e.g., CAA 2021 Sec. 3 defining `"this Act"` to mean only the containing division);
- Domain concepts and search terms;
- **Directional modifier links** — which provisions delay, limit, expand, or silently override other provisions.

Locally derived files (`*.index.json`, `*.index-thes.json`, `*.terms.json`, `*.situations.json`) are then built deterministically from the Savant map and source text (`harness/build_index.py`, `harness/build_terms.py`) for fast local retrieval.

---

## Stage 3 — Local-Only Failure Mode

In earlier pipeline iterations (`harness/run_local.py`, `harness/run_branches.py`), we tested having **Qwen3.5 4B** and **Qwen3.5 9B** answer legal questions directly on consumer hardware. Both models consistently failed hard questions:
- Reading was cut off and key definitions were crowded out by long contexts.
- On override questions, the small model reasoned its way to the wrong answer even with the right statutory text in front of it (e.g., claiming a 40% revenue drop "fails" a 25% threshold, or asserting "the CFO is correct" despite quoting the transitional note).
- The FAR business-day completeness question (`X-opus-completeness`) failed on every local-only attempt across all models and settings.

---

## Stage 4 — Architectural Pivot: Verbatim Memo + Reader Dialogue

We redesigned the pipeline (`harness/memo_pipeline.py` + `memo_dialogue.py`, the reader loop, which now lives in the evaluation repository [localmemo-eval](https://github.com/BrasidasVI/localmemo-eval)) around a strict division of labor:

1. **Deterministic Python chooses what to read** using the Savant map's concepts and modifier links plus exact-wording hits from the question, splitting each candidate section at subsection boundaries into ~3,000-token slices.
2. **Local Qwen 4B/9B fills one small fixed form per slice** in a fresh context: is this slice relevant, which exact words matter, which instances does it create (for listing questions), and what external provisions does it point to?
3. **Deterministic Python verifies every quote word-for-word** against the source document, widens quotes to full sentences, follows cross-references for two rounds, and compiles the research memo.
4. **No local legal conclusions:** Earlier memos included a one-line local interpretation under each quote, which readers consistently overrode in favor of the quoted statute. We replaced those lines with short topic labels filtered by deterministic rules (dropping any label containing verdict/obligation words like `"must"`, `"eligible"`, `"correct"`, or numbers absent from the quote).
5. **Follow-up loop:** When a lawyer or reader model spots a missing citation or wants a targeted search, Python resolves the request deterministically and returns the verbatim statutory text with zero commentary (capped at 3 rounds in benchmarks; uncapped in local use).

---

## Stage 5 — Multi-Angle Evaluation

### Question Design & Audit

Questions were reverse-engineered from the three corpora so each answer turns on a silent override, a cross-document completeness listing, or a non-obvious general rule:
- **9 Cross questions** ([eval/cross_questions.json](../eval/cross_questions.json)): 3 written by Claude Opus, 3 by Google Gemini, and 3 by SubQ Savant.
- **9 Fresh questions** ([eval/fresh_questions.json](../eval/fresh_questions.json)): written by Savant *after* the pipeline was finalized. Every quote was audited against the extracted source text ([eval/fresh_questions_audit.md](../eval/fresh_questions_audit.md)); one overclaimed sub-item (`s 849BB`) was corrected in the grading rubric.

### Hardware Tested

| Machine | Local Model | Typical Speed per Memo |
|---|---|---|
| PC with NVIDIA RTX 3070 (8 GB VRAM), Ollama | `qwen3.5:4b` (64K context) | ~5–10 minutes |
| MacBook Air M5 (16 GB unified memory), Ollama | `qwen3.5:9b` | ~6–34 minutes |

### Results: 4B Local Memos (3 Readers) & 9B Local Memos

Readers received **only** the question and the verbatim memo (no full document, no web search, up to 3 follow-up rounds). Full machine-readable grades are in [results/summary.json](../results/summary.json); grading notes are in [handoff/grading/GRADES-9B.md](../handoff/grading/GRADES-9B.md) and [handoff/grading/GRADES-NEON.md](../handoff/grading/GRADES-NEON.md).

| Question ID | Corpus | Type | 4B Savant | 4B Sonnet | 4B Neon | 9B Savant | 9B Sonnet / Opus |
|---|---|---|---|---|---|---|---|
| `X-opus-override` ([example](../results/examples/01-silent-override-sustainability/README.md)) | Corporations Act | override | pass | pass | pass | pass | pass |
| `X-opus-completeness` ([example](../results/examples/02-completeness-business-days/README.md)) | FAR | completeness | pass | pass | pass | pass | pass (Opus) |
| `X-opus-general` | CAA 2021 | general | pass | pass | pass | pass | pass |
| `X-gemini-override` | FAR | override | pass | pass | pass | pass | pass |
| `X-gemini-completeness` | CAA 2021 | completeness | pass | partial | pass | pass | pass |
| `X-gemini-general` | Corporations Act | general | partial | pass | partial | partial | pass |
| `X-savant-override` | CAA 2021 | override | partial | pass | pass | partial | pass |
| `X-savant-completeness` | Corporations Act | completeness | pass | pass | pass | pass | partial |
| `X-savant-general` | FAR | general | pass | pass | pass | pass | pass |
| `F-savant-caa2021-completeness` | CAA 2021 | completeness | pass | pass | pass | partial | pass |
| `F-savant-caa2021-general` | CAA 2021 | general | pass | pass | pass | pass | pass |
| `F-savant-caa2021-override` | CAA 2021 | override | pass | pass | pass | pass | partial |
| `F-savant-corporations_act-completeness` | Corporations Act | completeness | pass | pass | pass | pass | pass |
| `F-savant-corporations_act-general` | Corporations Act | general | pass | pass | pass | partial | pass |
| `F-savant-corporations_act-override` ([example](../results/examples/03-fresh-override-mci-dividend/README.md)) | Corporations Act | override | pass | pass | pass | pass | pass |
| `F-savant-far-completeness` | FAR | completeness | pass | pass | pass | pass | pass |
| `F-savant-far-general` | FAR | general | pass | pass | pass | pass | pass |
| `F-savant-far-override` | FAR | override | pass | pass | pass | pass | pass |

- **4B combined (3 readers):** **<!-- metric:local_4b_all_3_readers -->49/54<!-- /metric --> pass**, 5 partial, **0 fail** (Savant + Sonnet: <!-- metric:local_4b_savant_sonnet -->33/36<!-- /metric -->; Gemini Neon: <!-- metric:local_4b_neon -->16/18<!-- /metric -->).
- **9B combined:** **<!-- metric:local_9b_all_readers -->30/36<!-- /metric --> pass**, 6 partial, **0 fail** (every partial was a conservative hedge, never a wrong conclusion).

### Frontier Whole-Document Baseline (9 Cross Questions)

Answering with full document access (Savant with the whole document in context; Opus via Claude Code file tools; Gemini via CLI file tools; details in [handoff/grading/CROSS_FRONTIER.md](../handoff/grading/CROSS_FRONTIER.md)):
- **Savant:** <!-- metric:frontier_savant -->7/9<!-- /metric --> pass, 1 partial, 1 fail (`X-opus-completeness`: found 3/5 business-day obligations after 63 minutes).
- **Claude Opus:** <!-- metric:frontier_opus -->9/9<!-- /metric --> pass (14–77 s).
- **Google Gemini:** <!-- metric:frontier_gemini:answered -->7/7<!-- /metric --> answered pass (+2 run errors; 97–262 s).

The goal of LocalMemo is not to beat frontier models that already hold the full document—it is to deliver comparable, citation-verified accuracy **without sending private documents to the cloud**.

### Consumer Chat Apps (1-Round Stress Test, No Follow-Ups)

We pasted 4B memos (from the earlier format that still carried local one-line readings) into **ChatGPT, Gemini, Z Chat, and Mistral** with web search off and **no follow-up rounds** (verbatim replies in [handoff/REPLIES.md](../handoff/REPLIES.md), graded in [handoff/grading/GRADES.md](../handoff/grading/GRADES.md)):
- Where the memo held the answer (`X-opus-completeness`, `X-gemini-override`), apps passed (4/4 on business days; 2/3 pass + 1 partial on assignment).
- Where a deciding provision was missing, **zero apps hallucinated law**—every app named the exact missing section (Part 10.77, s 1707DA, Div N/FF Bankruptcy sections), validating the interactive follow-up loop.
- Every app rejected the local model's erroneous one-line notes in favor of the quoted statute, motivating our removal of local commentary.

---

## Stage 6 — Privacy & Local Redaction Proof

For private contracts, `harness/redact.py` and `harness/name_classify.py` run entirely locally before mapping:
1. Exact matching against the firm's matter list (clients, counterparties, people, aliases).
2. Regex patterns for emails, URLs, phone numbers, ABN/ACN/EIN-style identifiers, bank accounts, street addresses, and deal dollar amounts.
3. Local Qwen3.5 4B/9B classification of remaining capitalised phrases (redacting unknown names/places while keeping defined terms and job titles; uncertain items default to redaction).
4. Consistent placeholders (`[PARTY_1]`, `[AMOUNT_3]`) preserve cross-reference structure while the lookup table never leaves the machine.
5. A pre-send verification gate blocks transmission if any original value or pattern match survives.

Tested on the **100% fictional** [samples/private/supply_agreement.txt](../samples/private/supply_agreement.txt) containing 12 planted silent overrides ([results/redaction-report.json](../results/redaction-report.json)):

| Metric | Mapped Plain | Mapped Redacted |
|---|---|---|
| Planted silent-override links found | <!-- metric:redaction_links_plain -->11/12<!-- /metric --> | **<!-- metric:redaction_links_redacted -->12/12<!-- /metric -->** |
| Verbatim quotes verified in source | 190/190 | **240/240** (restored: 240/240) |
| Original private values leaked in Savant output | n/a | **0** |

On 104 capitalised phrases ([samples/private/capitalised_truth.json](../samples/private/capitalised_truth.json)), both Qwen3.5 4B and 9B caught all 21 identifiers (including 8 addresses not in the matter list), kept all 26 defined terms, and over-redacted 5 public names (e.g., `"Reserve Bank of Australia"`)—failing safe.

**Stated risk & upgrade path:** Context-based re-identification (a uniquely described transaction) is not solved by token redaction alone. The assurance path is: (1) local redaction + pre-send check (built today); (2) contractual zero-data-retention / no-training DPA; (3) confidential computing / hardware-attested enclave inference when available.

---

## Limitations & Honest Caveats

- **Non-blind grading:** All 18 questions were graded by us against written answer keys; independent blind grading is future work.
- **Listing-table noise:** On `X-opus-completeness`, the 4B memo emitted 55 table rows to deliver the 5 valid obligations; readers filtered it accurately, at the cost of extra reading tokens.
- **Latency on consumer hardware:** 5–10 minutes per memo on an 8 GB GPU (4B) and 6–34 minutes on a 16 GB MacBook Air (9B).
- **Consumer chat apps:** Tested for 1 round only on an earlier memo format; Z Chat and Mistral hit rate/usage limits on later slots.
- **Redaction scope:** Validated on one fictional commercial contract; broader testing on real-world templates is next.

---

## Reproducibility Commands

```bash
# 1. Run full unit test suite (including doc, link, metric-drift, and hygiene checks)
.venv/bin/python -m unittest discover -s tests

# 2. Launch local web UI (serves pre-built app/web/dist/ on 127.0.0.1:8765)
.venv/bin/python app/server.py

# 3. Re-run local redaction test (requires SUBQ_API_KEY in .env + Ollama qwen3.5:4b; .env is read automatically)
.venv/bin/python harness/map_private_test.py

# 4. Re-run the reader evaluation: clone https://github.com/BrasidasVI/localmemo-eval next to this repository
#    (or set LOCALMEMO_PATH), then from that checkout:
python harness/memo_dialogue.py --help
```
