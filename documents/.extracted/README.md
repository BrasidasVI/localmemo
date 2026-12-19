# Extracted public-law text

These three files are the plain text the local model reads and cites. They are committed so a fresh clone can do live research without downloading or converting anything. The maps and indexes in `maps/` store character offsets into these exact files, so they must not be edited or re-saved with different line endings. `.gitattributes` stops Git from converting them.

| File | Document | Source | Licence |
|---|---|---|---|
| `caa2021.txt` | Consolidated Appropriations Act, 2021 (H.R. 133, enrolled bill; Pub. L. 116-260) | U.S. Government Publishing Office, govinfo.gov package `BILLS-116hr133enr` (PDF) | Public domain (U.S. Government work) |
| `corporations_act.txt` | Corporations Act 2001 (Cth), Compilation No. 149 (19 September 2026), Volumes 1–7 | Federal Register of Legislation, <https://www.legislation.gov.au/C2004A00818> (PDF, seven volumes) | CC BY 4.0 (see below) |
| `far.txt` | Federal Acquisition Regulation, 48 CFR Chapter 1, as of 1 January 2025 | eCFR (ecfr.gov), Title 48 Chapter 1, XML | Public domain (U.S. Government work) |

**How they were made:** extracted on 13 December 2026 with `harness/extract_docs.py`. PDFs go through pypdf (`requirements.txt`) and XML through the stdlib text stripper in `harness/fetch.py`. The volumes of the Corporations Act are joined in order, separated by a blank line. Nothing else was changed.

**Rebuilding them:** place the original files at the paths listed under `"documents"` in `eval/baseline_questions.json`, then run `python harness/extract_docs.py --force`. A different source version or extraction tool changes the offsets, so `maps/*.index*.json` would need rebuilding too (`harness/build_index.py`).

**Corporations Act attribution:** contains material sourced from the Federal Register of Legislation, © Commonwealth of Australia, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The text has been adapted by format conversion only (PDF to plain text). No endorsement by the Commonwealth of Australia is implied.
