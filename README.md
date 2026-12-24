
# LocalMemo: private legal research memos on your own computer

> A small model on your computer writes legal research memos, made only of exact quotes, from documents too large for most AI models to read. A large-context model, **SubQ Savant**, maps each document once. After that, nothing leaves your machine.

https://github.com/user-attachments/assets/88a2e9ba-54dd-442c-9031-b833e75a0677

---

## Why LocalMemo

Lawyers are curious about AI, but three problems hold them back: **reliability**, **privacy** and **context size**.

- **Frontier models** are reliable. Keeping client data private with them means an enterprise contract, and their context is still limited.
- **Free local models** keep data private, but they are unreliable and their context is even smaller.

LocalMemo balances the two on **retail-grade hardware**. A small model installed on your computer does most of the work. A large-context model draws a map of the documents you attach, once.

### Directions for a child

Small models are like children. Send one into a big hardware store for a tool, and you might need a rescue party. Give it a picture of the tool and step-by-step directions, and you will likely get what you asked for.

LocalMemo works the same way. The large model's map writes the directions, so the small model knows where to find information. And just as a child can fetch a tool without knowing how to use it, the small model can find the relevant provisions but cannot be trusted to interpret the law. That is why LocalMemo's deliverable is a **legal research memo of exact quotes**, not a conclusion.

---

## How it works

1. **Savant maps each document once.** Savant (`subq-savant-1.4`) reads the whole document in one pass and records its structure, its reading rules, its concepts, and which provisions limit, delay or **silently override** others, often hundreds of pages away with no cross-reference. The map is saved in [maps/](maps/). This is the only step that uses a cloud model.
2. **You chat with the local model.** Ask a question. Python uses the map to choose the sections that matter; the local Qwen3.5 model (4B or 9B, through [Ollama](https://ollama.com)) reads them on your computer and fills a strict extraction form for each passage.
3. **Python checks every quote.** Each quote is compared word for word with the source and widened to whole sentences. Cross-references are followed. Anything that is not an exact quote or a checked topic label is removed. The memo cites every provision, and you can click a citation to read it.
4. **Follow up in the same chat.** Name a provision (`s 1707B`, `52.232-12`) or put a term in "quotes", and Python fetches its exact text. Ask anything else and the local model researches it and adds a new section to the memo.
5. **Get a second opinion if you want one.** The **Copy question + memo** button copies the question, the memo and its follow-ups, ready to paste into any chat app you choose. That is your decision; LocalMemo itself sends nothing.

```mermaid
flowchart LR
    A["Public law, or your own<br/>redacted documents"] -->|"Map once"| B["SubQ Savant<br/>(4M-token context)"]
    B --> C["Map<br/>(maps/*.json)"]
    C --> D["Python + local Qwen 4B/9B<br/>(on your computer)"]
    Q["Your question<br/>and follow-ups"] --> D
    D -->|"Verified quotes"| E["Research memo"]
    E --> F["You, or any chat app<br/>you paste it into"]
```

### Why the map needs a large context

| Document | Size |
|---|---|
| Federal Acquisition Regulation (FAR) | about 1.6 million tokens |
| Consolidated Appropriations Act 2021 | about 1.6 million tokens |
| *Corporations Act 2001* (Cth) | about 2 million tokens |

The leading models from Anthropic, OpenAI and Google hold about 1 million tokens. **Savant holds 4 million**, so it can map each of these documents whole. Chunking and retrieval cannot catch a silent override: the chunk that answers your question never mentions the provision that overrides it.

---

## Is your data safe?

- **Placeholders replace identifying details.** Before a private document is mapped, names, amounts and identifiers are replaced on your computer with labelled placeholders such as `[PARTY_1]` and `[AMOUNT_3]`. Savant can still connect the provisions without seeing the private data.
- **You review before anything is sent.** You check the list of redacted identifiers, and the redacted text, before it goes to Savant.
- **A final check runs before you can approve.** It looks for anything that may still identify someone and redacts it. If something is left, the app opens the document at that place so you can redact it yourself. The redaction already made is kept.
- **Savant receives only that redacted text**, under a zero data retention policy and a data processing agreement. Every request also asks Savant not to store it.
- **If Savant has questions, your answers are redacted too.** Savant can stop to ask about missing facts. The questions and your answers go through the same redaction, review and final check, and then Savant goes on from where it stopped. The conversation is kept on your computer, not at Savant.
- **Scanned files are read on your computer.** With optional OCR turned on, scanned PDFs, PDFs "printed" as images and image files are read locally by RapidOCR. The local model only marks lines that look misread; it never changes the text, and the original file is kept so you can check it.
- **Mapping is the only time data leaves your computer.** Questions, memos and follow-ups stay on your machine. The app shows "0 characters sent" for every chat, and you can open the audit to check.

The public-law maps in this repository are already built, so researching them sends nothing at all.

---

## Does it work?

We asked **18 questions** about those three public-law documents.

- **The local model alone** (no map, no memo) got **16 of 18 wrong** and only 2 partly right ([grading](handoff/grading/GRADES-4B-ALONE.md)).
- **The local model reading its own memo** got 4 right, 4 partly right and 10 wrong ([grading](handoff/grading/GRADES-4B-READS-4B-MEMO.md)). The process helps, but not enough to trust a small model to interpret the law. So it doesn't: it writes the memo, and you read it.
- **To judge the memos themselves**, three AI readers stood in for a lawyer. Each answered the questions using only the memo, and could ask for more provisions; the local model fetched them. Between the three readers, **<!-- metric:local_4b_all_3_readers -->49/54<!-- /metric --> answers were fully right**, 5 missed details, and **none were wrong**.

Those memos were made on an **8 GB GPU** (RTX 3070) or a **base M5 MacBook Air**, hardware a small or solo firm already has.

The AI readers were an evaluation tool, not part of the product, so their code is not included; the results and grading are here.

<details>
<summary>Full results</summary>

The questions came from three sources: 9 cross-model questions written by Opus, Gemini and Savant, and 9 fresh questions written after the pipeline was built, audited quote by quote in [eval/fresh_questions_audit.md](eval/fresh_questions_audit.md).

| Evaluation track | Result | Notes |
|---|---|---|
| **Local Qwen3.5 4B memos → 3 readers** (Savant, Sonnet, Gemini Neon; up to 3 rounds) | **<!-- metric:local_4b_all_3_readers -->49/54<!-- /metric --> pass**, 5 partial, 0 fail | Savant + Sonnet: <!-- metric:local_4b_savant_sonnet -->33/36<!-- /metric --> pass (15/18 cross, 18/18 fresh); Gemini Neon: <!-- metric:local_4b_neon -->16/18<!-- /metric --> pass (8/9 cross, 8/9 fresh). 5–10 min per memo on an 8 GB RTX 3070. |
| **Local Qwen3.5 9B memos → readers** (MacBook Air M5 16 GB; up to 3 rounds) | **<!-- metric:local_9b_all_readers -->30/36<!-- /metric --> pass**, 6 partial, 0 fail | Every partial was a cautious hedge on an unquoted element, never a wrong conclusion. 6–34 min per memo. |
| **Frontier whole-document baseline** (9 cross questions, full document access) | Savant <!-- metric:frontier_savant -->7/9<!-- /metric -->, Opus <!-- metric:frontier_opus -->9/9<!-- /metric -->, Gemini <!-- metric:frontier_gemini:answered -->7/7<!-- /metric --> (+2 run errors) | Savant reading the whole FAR in context **failed** the 5-clause business-day listing (found 3 of 5 after 63 min). LocalMemo memos passed it in **10/10** reader dialogues. |
| **1-round consumer chat apps** (ChatGPT, Gemini, Z Chat, Mistral; no follow-ups) | Passed whenever the memo held the answer; **0 hallucinations** on gaps | The apps named the exact missing citations on gaps and rejected faulty local notes, which is why local interpretations were removed completely. |
| **Private-document redaction test** (fictional [supply_agreement.txt](samples/private/supply_agreement.txt), 12 planted silent overrides) | **<!-- metric:redaction_links_redacted -->12/12<!-- /metric --> links found redacted** vs. <!-- metric:redaction_links_plain -->11/12<!-- /metric --> plain | 240/240 verbatim quotes restored in the original; **0 original values leaked** in Savant's output. *(All data in `samples/private/` is fictional.)* |

For the full research narrative, per-question tables, hardware benchmarks and limitations (including non-blind grading), read **[docs/RESEARCH.md](docs/RESEARCH.md)** and **[results/summary.json](results/summary.json)**.

</details>

---

## Installation

### Try the demo first (nothing to install but Python)

```bash
git clone https://github.com/BrasidasVI/localmemo.git
cd localmemo
python3 app/server.py
```

Open <http://127.0.0.1:8765/> and choose **View demo data**: three worked examples with their memos, evaluation reader rounds and every cited provision, read-only. The web app is pre-built, so you do not need Node.

### What live research needs

- **Python 3.12, 3.13 or 3.14** (3.14 recommended; not 3.15 yet, because dictation's speech packages have no build for it). On a Mac: `brew install python@3.14`. Elsewhere: [python.org](https://www.python.org/downloads/).
- **[Ollama](https://ollama.com/download)**, which runs the local model.
- **A Qwen3.5 model.** The installer picks one for your hardware and asks before downloading it:

| Your computer | Model | Download |
|---|---|---|
| NVIDIA GPU with 12 GB or more | `qwen3.5:9b` | 6.6 GB |
| NVIDIA GPU with 6–11 GB | `qwen3.5:4b` | 3.3 GB |
| Apple Silicon Mac with 16 GB or more | `qwen3.5:9b` | 6.6 GB |
| Apple Silicon Mac with 8–15 GB | `qwen3.5:4b` | 3.3 GB |
| No suitable GPU, 8 GB of RAM or more | `qwen3.5:4b` (slow) | 3.3 GB |

- **A SubQ Savant API key is optional.** The three public-law documents are already mapped, so you only need a key to map your own client documents.

### Install

1. **Install Ollama** from <https://ollama.com/download> and start it.
2. **Clone the repository** (if you have not already):
   ```bash
   git clone https://github.com/BrasidasVI/localmemo.git
   cd localmemo
   ```
3. **Run the installer:**
   ```bash
   python3 install.py
   ```
   It checks your Python, creates `.venv` and installs the requirements, offers local voice dictation, checks that Ollama is running, recommends a model for your hardware and downloads it if you agree, and asks for a Savant key (press Enter to skip). The key is saved in `.env`, readable only by you, and never shown again. Run `python3 install.py --check` at any time to see what is missing without changing anything.
4. **Start LocalMemo:**
   ```bash
   .venv/bin/python app/server.py          # Windows: .venv\Scripts\python app\server.py
   ```
   Open <http://127.0.0.1:8765/>. **Settings → Setup** shows the same checklist and can download the model or save the key for you.

The server listens on `127.0.0.1` only. A memo takes about 5–10 minutes on an 8 GB GPU.

### Troubleshooting

- **"LocalMemo needs Python 3.12–3.14":** install Python 3.14 alongside the one you have and run the installer with it (`python3.14 install.py`, or `py -3.14 install.py` on Windows). The message names one you already have, if any.
- **"ensurepip is not available" (Debian or Ubuntu): run `sudo apt install python3-venv`, then `python3 install.py` again.
- **"Ollama is not running":** start the Ollama app, or run `ollama serve`, then reload the page. If Ollama runs on another address, set `OLLAMA_HOST` in `.env`.
- **The model does not fit your GPU:** the installer warns you and offers the 4B model. You can switch models in **Settings**; the 9B model needs about 12 GB of GPU memory at LocalMemo's context size.
- **"This PDF has no readable text" or "Images need OCR":** the file has no text layer (a scan, or a document saved with "Microsoft: Print to PDF"), so it needs OCR. The message links to **Settings → OCR**, where you can turn it on; then add the file again. See [Scanned and image-only files](#scanned-and-image-only-files).
- **Dictation is unavailable:** it is optional, and works on Windows, Linux and Apple Silicon Macs (not Intel Macs). See [app/README.md](app/README.md).

### Scanned and image-only files

Some PDFs hold only pictures of pages: scans, and files made with "Microsoft: Print to PDF" or a similar printer. LocalMemo cannot read those, or PNG, JPEG, TIFF and WebP images, without **OCR** (optical character recognition). OCR is optional:

- Turn it on when `install.py` asks (about 400 MB of Python packages, models included), or later in **Settings → OCR**. Turning it on from Settings needs a server restart, which the card tells you.
- Everything runs on your computer. Nothing is downloaded while a file is read.
- A scanned file is read in the background, at about 5 seconds a page. The matter shows its progress and cannot be mapped until every file is ready. Up to 300 pages per file.
- Afterwards the local model checks the OCR text and marks lines that look misread. It never changes them. **OCR · n lines to check** on a file shows each line on its page, with the unclear part outlined, so you can confirm it, correct it, or remove it when it is an icon or logo and not text. After a correction, map the matter again.
- OCR works on Windows (not on ARM), Linux and Apple Silicon Macs (not Intel Macs). It is not offered where its packages have no build; the installer and Settings say so.

---

## Your own matters

You can ask questions about your own files as well as the three public-law documents. This needs a SubQ Savant API key (add it in Settings).

1. **Create a client matter** and add its files (txt, md, pdf, docx, html or xml).
2. **Prepare.** LocalMemo extracts the text and replaces names, parties, places and matter numbers with placeholders. This happens on your computer.
3. **Review.** You see each file's original and redacted text side by side, and can redact more.
4. **Approve.** The redacted text you approved goes to Savant once, which maps it. The map comes back, the names are restored on your computer, and it is indexed there.
5. **Ask.** Pick the matter in the Ask view. The local model writes the memo from the map and your files, and follow-ups work as they do for public law.

**What is sent:** the redacted text you approved, once per map. **What is never sent:** your questions, memos, follow-ups, file names and the matter's name. Adding or removing a file means mapping the matter again; until then it says so instead of answering. Matters mapped by an earlier version of LocalMemo must be mapped again before you can ask about them.

---

## Reference

### Worked example: catching a silent override

**Question (`X-opus-override`):** A CFO checks the general sustainability-reporting thresholds in *Corporations Act 2001 (Cth)* s 292A and concludes the company must report for the financial year starting 1 July 2026. Is the CFO right?

1. **Why retrieval fails:** s 292A alone confirms the company exceeds the size thresholds. It says nothing about phased start dates for Group 2 and Group 3 entities.
2. **What Savant's map caught:** Savant linked s 292A to the transitional provisions in **Part 10.77 / s 1707B**, thousands of lines away.
3. **What LocalMemo delivered:** Qwen3.5 4B, on an 8 GB RTX 3070, wrote a memo quoting s 292A and its cross-references. When a reader asked for the transitional provisions, Python returned them verbatim, and all three evaluation readers passed.

See the memo and reader dialogues in [results/examples/01-silent-override-sustainability/](results/examples/01-silent-override-sustainability/README.md).

### Repository map

| Path | Role |
|---|---|
| [install.py](install.py) | Installer and setup check: Python, `.venv`, Ollama, the recommended model, the Savant key, optional dictation and OCR. |
| [app/](app/README.md) | Local-only server (`app/server.py`, binds `127.0.0.1`), optional local dictation, and the React web app (`app/web/`, pre-built in `app/web/dist/`). |
| [harness/](harness/README.md) | The engine: Savant mapping, indexing, the memo pipeline, chat and follow-ups (`chat.py`), hardware detection (`hardware.py`), settings in `.env` (`config.py`), text extraction (`extract_docs.py`), optional OCR of scanned files (`ocr.py`) and redaction, plus research runners. |
| [documents/.extracted/](documents/.extracted/README.md) | The plain text of the three public-law documents, which the maps point into. |
| [maps/](maps/) | Pre-built public-law maps made by Savant (`*.json`, `*.report.md`) and indexes, terms and situations derived locally from them. |
| [demo/](demo/manifest.json) | The read-only demo bundle shown by **View demo data**. |
| [docs/RESEARCH.md](docs/RESEARCH.md) | Research method, how the design changed, grading tables, limitations and commands to reproduce. |
| [results/](results/README.md) | Curated evidence: `summary.json`, `redaction-report.json`, and three worked examples. |
| [eval/](eval/README.md) | The evaluation question sets and their audit. |
| [handoff/](handoff/REPLIES.md) | Answer keys, grading summaries (`handoff/grading/`) and verbatim replies from consumer chat apps (`handoff/replies/`). |
| [prompts/](prompts/) | Prompt templates for candidate search and smoke tests. |
| [samples/private/](samples/private/README.md) | A **fictional** contract and matter list for testing redaction. |
| [tests/](tests/) | Unit tests (`python -m unittest discover -s tests`), including link, metric-drift and secret-hygiene checks. |

### Credits and licence

Licensed under the **MIT License**; see [LICENSE](LICENSE).

This project uses and credits:
- **SubQ Savant (`subq-savant-1.4`)** by Subquadratic, for whole-document mapping and evaluation.
- **Qwen3.5 (4B/9B)** (Apache-2.0) and **Ollama** (MIT), for local reading and name classification.
- **Anthropic Claude** (Opus, Sonnet), **Google Gemini** (Gemini Neon, Gemini), **OpenAI ChatGPT**, **Mistral** and **Z Chat**, for writing evaluation questions, baselines and reader comparisons.
- **faster-whisper / Whisper** (MIT) and **PyAV** (BSD, with LGPL FFmpeg libraries) for optional dictation; **React / Vite / shadcn/ui / Tailwind CSS**; bundled **@fontsource** fonts (SIL OFL-1.1).
- Public-law text from **U.S. Congress / GovInfo** (CAA 2021, public domain), **U.S. GSA / DoD / NASA** (FAR, public domain) and the **Commonwealth of Australia / Federal Register of Legislation** (*Corporations Act 2001 (Cth)*, **CC BY 4.0**).

Full licence texts, package versions and attributions are in **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**.
