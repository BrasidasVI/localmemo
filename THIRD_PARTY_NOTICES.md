# Third-Party Notices and Attribution

This project (`localmemo`) is licensed under the MIT License (see [LICENSE](LICENSE)). It uses and builds upon the open-source libraries, fonts, AI models, and public-law sources listed below.

---

## 1. AI Models, APIs & Local Runtimes

- **SubQ Savant (`subq-savant-1.4`)** — Subquadratic (`https://subq.ai`). Used via the SubQ Responses API for whole-document 4M-token mapping of public and redacted legal documents, and as one reader/baseline in evaluation.
- **Qwen3.5 (`qwen3.5:4b`, `qwen3.5:9b`)** — Alibaba Cloud / Qwen Team. Licensed under Apache-2.0. Run locally via Ollama for section reading, form extraction, and redaction name classification.
- **Ollama** — Ollama contributors. Licensed under MIT. Used as the local model runner.
- **Anthropic Claude (Opus, Sonnet)** — Anthropic. Used in evaluation as question writer, frontier whole-document baseline (Opus via Claude Code), and memo reader (Sonnet/Opus). Verbatim evaluation excerpts are published with attribution.
- **Google Gemini (Gemini 4 Neon / Gemini consumer app)** — Google. Used in evaluation as question writer, frontier whole-document baseline, memo reader (`neon`), and 1-round consumer chat reader. Verbatim evaluation excerpts are published with attribution.
- **OpenAI ChatGPT** — OpenAI. Used in the 1-round consumer chat reader evaluation (`handoff/replies/chatgpt/` and `handoff/REPLIES.md`).
- **Mistral** — Mistral AI. Used in the 1-round consumer chat reader evaluation (`handoff/replies/mistral/` and `handoff/REPLIES.md`).
- **Z Chat** — Z.ai. Used in the 1-round consumer chat reader evaluation (`handoff/replies/z_chat/` and `handoff/REPLIES.md`).
- **Whisper (`small.en`, `base.en`) & `faster-whisper`** — OpenAI Whisper weights (MIT) and Systran `faster-whisper` (MIT). Optional local-only speech-to-text dictation.

---

## 2. Public-Law Source Corpora

The committed maps and indexes in `maps/` are derived from three publicly available legal corpora. Their plain text is redistributed in `documents/.extracted/` (format conversion only; see [documents/.extracted/README.md](documents/.extracted/README.md)). The original PDF/XML files are not redistributed.

1. **Consolidated Appropriations Act, 2021 (Pub. L. 116-260; H.R. 133 enrolled bill)**
   - Source: U.S. Congress / U.S. Government Publishing Office (GovInfo).
   - License: U.S. federal government work — Public Domain (17 U.S.C. § 105).
2. **Federal Acquisition Regulation (FAR, 48 CFR Chapter 1, eCFR as of 2025-01-01)**
   - Source: U.S. General Services Administration (GSA), Department of Defense (DoD), and NASA, via eCFR.
   - License: U.S. federal government work — Public Domain (17 U.S.C. § 105).
3. **Corporations Act 2001 (Cth), Compilation No. 149 (19 September 2026), Volumes 1–7**
   - Source: Commonwealth of Australia, Federal Register of Legislation (`https://www.legislation.gov.au`).
   - License: **Creative Commons Attribution 4.0 International (CC BY 4.0)** (`https://creativecommons.org/licenses/by/4.0/`).
   - Attribution & changes notice: Contains material sourced from the Federal Register of Legislation © Commonwealth of Australia. The file `documents/.extracted/corporations_act.txt` is the Act's text adapted by format conversion only (PDF to plain text). The files `maps/corporations_act*.json` and `maps/corporations_act.report.md` are derived structural maps, cross-reference graphs, and term indexes generated from the Act; no endorsement by the Commonwealth of Australia is implied.

---

## 3. Python Dependencies

### Core (`requirements.txt`)
- `openai` (`3.68.0`) — Apache-2.0
- `pypdf` (`7.3.1`) — BSD-3-Clause

### Optional Local Dictation (`requirements-dictation.txt`)
- `faster-whisper` (`1.2.1`) — MIT
- `ctranslate2` (`4.9.3`) — MIT
- `onnxruntime` (`1.32.0`) — MIT
- `PyYAML` (`6.0.5`) — MIT
- `av` (`19.1.0`) — BSD-3-Clause. Its wheels bundle the FFmpeg libraries (LGPL-2.1-or-later), which dictation uses to decode browser audio; no system ffmpeg is needed.
- `click` (`8.5.1`) — BSD-3-Clause
- `numpy` (`2.5.5`) — BSD-3-Clause (with 0BSD/MIT/Zlib/CC0-1.0 components)
- `protobuf` (`7.37.0`) — BSD-3-Clause
- `huggingface-hub` (`2.7.0`) — Apache-2.0
- `tokenizers` (`0.23.3`) — Apache-2.0
- `tqdm` (`4.70.1`) — MPL-2.0 AND MIT (used under MIT)

### Optional Local OCR (`requirements-ocr.txt`)
- `rapidocr` (`3.10.1`) — Apache-2.0. Its wheel bundles PaddleOCR's PP-OCRv6 detection and recognition models and the `ch_ppocr_mobile_v2.0` direction classifier (ONNX), from the PaddlePaddle PaddleOCR project — Apache-2.0.
- `pypdfium2` (`5.15.2`) — BSD-3-Clause or Apache-2.0. Its wheels bundle PDFium (BSD-3-Clause) and PDFium's third-party libraries under their own licences.
- `opencv-python-headless` (`5.1.0.95`) — Apache-2.0. Its wheels bundle third-party libraries under their own licences.
- `pillow` (`13.0.0`) — MIT-CMU
- `shapely` (`2.2.0`) — BSD-3-Clause. Its wheels bundle GEOS (LGPL-2.1).
- `pyclipper` (`1.4.0`) — MIT (Clipper library: BSL-1.0)
- `omegaconf` (`2.4.0`) — BSD-3-Clause
- `onnxruntime` (`1.32.0`), `numpy` (`2.5.5`), `protobuf` (`7.37.0`), `PyYAML` (`6.0.5`), `tqdm` (`4.70.1`) — shared with dictation, as above
- `flatbuffers` (`26.12.11`) — Apache-2.0
- `colorlog` (`6.12.0`) — MIT
- `requests` (`2.34.2`) — Apache-2.0
- `certifi` (`2026.11.20`) — MPL-2.0
- `charset-normalizer` (`3.5.3`) — MIT
- `idna` (`3.22`) — BSD-3-Clause
- `urllib3` (`2.8.1`) — MIT
- `six` (`1.17.0`) — MIT
- `packaging` (`26.4`) — Apache-2.0 OR BSD-2-Clause

---

## 4. Frontend Libraries, Copied Components & Bundled Fonts (`app/web/`)

`app/web/src/components/ui/` includes UI component primitives adapted from **shadcn/ui** (MIT License, Copyright © 2023 shadcn). `app/web/dist/` contains the pre-built frontend bundle (so `app/server.py` works without requiring Node/pnpm) incorporating the following packages:

- **MIT:** `react`, `react-dom`, `vite`, `@vitejs/plugin-react`, `tailwindcss`, `@tailwindcss/vite`, `@base-ui/react`, `@tanstack/react-query`, `shadcn`, `react-markdown`, `rehype-sanitize`, `remark-gfm`, `sonner`, `clsx`, `cn`, `tailwind-merge`, `next-themes`, `tw-animate-css`.
- **Apache-2.0:** `class-variance-authority`, `typescript`.
- **ISC:** `lucide-react` (Copyright © Lucide Contributors).
- **SIL Open Font License 1.1 (`OFL-1.1`):** The pre-built frontend bundle in `app/web/dist/assets/` includes WOFF2 font files from the following `@fontsource` packages, each licensed under the SIL Open Font License, Version 1.1 (`https://openfontlicense.org`):
  - `@fontsource-variable/geist` (Geist, Vercel Inc.)
  - `@fontsource-variable/geist-mono` (Geist Mono, Vercel Inc.)
  - `@fontsource-variable/newsreader` (Newsreader, Production Type)
  - `@fontsource/eb-garamond` (EB Garamond, Georg Duffner & Octavio Pardo)
  - `@fontsource/ibm-plex-serif` (IBM Plex Serif, IBM Corp.)
  - `@fontsource/libre-baskerville` (Libre Baskerville, Impallari Type)

These font files are redistributed solely as part of the bundled web interface in accordance with SIL OFL-1.1; no font software is sold by itself and no Reserved Font Names are claimed.
