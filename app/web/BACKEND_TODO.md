# Backend Wiring TODO — Matters, Case File Uploads & Re-Mapping

This checklist tracks every backend capability that the redesigned UI in `app/web/` models on the client side today, and needs wired into `app/server.py` and `harness/` once the UI design is finalized.

> **Current state:** §§1–3 are done (plan: `docs/plans/matters-backend.md`). Client matters live in `matters/<id>/` (git-ignored) and are served by `app/server.py` through `harness/matters.py`; `src/lib/matters.ts` calls the API. Before anything is sent, the user reviews and approves the redaction (`docs/plans/redaction-review.md`, `src/components/ReviewDialog.tsx`). §§4–6 are still open.

---

## 1. Matters (Projects) Persistence & API

- [x] **Local storage layout:** Store user-created client matters under a local git-ignored folder (e.g. `matters/<matter-id>/`):
  - `matter.json`: `{ id, name, matterNumber, kind: "client_matter", description, created_at, updated_at, map_status, map_hash, files: [...] }`
  - `files/`: raw uploaded source files (never sent unredacted off the machine)
  - `redacted/`: redacted text + local-only lookup table (`redaction_map.json`, strictly stays on `127.0.0.1`)
  - `map.json` & `map.index.json`: unified Savant structural map + silent-override links for all files in the matter
- [x] **Endpoints in `app/server.py`:**
  - `GET /api/matters` — return pre-generated public authorities (`far`, `corporations_act`, `caa2021`) + all persisted client matters with their `files[]`, `map_status` (`mapped` | `needs_remap` | `mapping` | `pending`), and `estimated_tokens`.
  - `POST /api/matters` — create a new client matter (`name`, optional `matterNumber`, optional `description`).
  - `PATCH /api/matters/<id>` — rename / update metadata.
  - `DELETE /api/matters/<id>` — delete a client matter and its local files/maps.

## 2. Case File Ingestion & Categorization

- [x] **File upload endpoint:** `POST /api/matters/<id>/files` (multipart/form-data or raw stream, 127.0.0.1-only):
  - Extract clean plain text locally for `.pdf` (via `pypdf`), `.docx`, `.txt`, `.md`, `.xml`, `.html`.
  - Compute SHA-256 content hash per file so identical files are never re-sent to Savant.
  - Store legal document category (`Statute / Regulation`, `Contract / Agreement`, `Pleadings & Motions`, `Discovery / Exhibits`, `Research & Authorities`).
  - Mark `matter.map_status = "needs_remap"` whenever files are added or removed.
- [x] **File removal endpoint:** `DELETE /api/matters/<id>/files/<file_id>` — remove file and set `map_status = "needs_remap"`.

## 3. Private Redaction + Single-Pass Savant Mapping & Re-Mapping

- [x] **Map / Re-map trigger endpoint:** `POST /api/matters/<id>/map` → `{ job }`, with SSE stream `GET /api/jobs/<job>/events`:
  1. Combine all case files in the matter into a unified corpus with clear document/section boundaries.
  2. For `client_matter`, run `harness/redact.py` + `harness/name_classify.py` locally (matter list + regex patterns + local model classification) and run the pre-send verification check.
  3. Check combined content hash against `matter.map_hash` — skip Savant call if unchanged.
  4. Send redacted text to Savant (`subq-savant-1.4`) to generate or refresh the unified cross-document map (capturing silent overrides across all attached contracts, schedules, and authorities).
  5. Build local search index (`harness/build_index.py`), persist `map.json`, update `map_status = "mapped"` and `map_hash`, and emit SSE progress + outbound character count.

## 4. Ad-Hoc Chat Attachments & Unified `/api/ask`

- [ ] **Extend `POST /api/ask`:**
  - Accept `matter_id` (covering both public authorities and client matters) instead of only `doc` in `DOC_IDS`.
  - Support optional ad-hoc file uploads on a single chat (creating an ephemeral local matter or prompting to save into a persistent matter so Savant only maps once).
  - Restore redacted placeholders locally before showing final research memos and source text to the user.
- [x] **No readers in the product:** live questions are answered by the local model only (`harness/chat.py`); the evaluation readers moved to [localmemo-eval](https://github.com/BrasidasVI/localmemo-eval). The default local model comes from `LOCALMEMO_MODEL` in `.env`, else the hardware recommendation.

## 5. Source Citations Across Multi-File Matters

- [ ] **Extend `GET /api/source/<matter_id>/<key>`:**
  - Resolve citations across any file inside a multi-document client matter (e.g., `[MSA:s 14.2]`, `[Schedule B:3.1]`), returning the unredacted local verbatim text with its document + section breadcrumb (`where`).

## 6. Settings Persistence & Savant API Spend Ledger

- [ ] **Settings endpoint (`GET/PATCH /api/settings`):**
  - Persist default local Ollama model (`qwen3.5:4b`, `qwen3.5:9b`, etc.), local context window, and monthly spend alert cap on disk (e.g. `settings.json`, git-ignored) rather than browser `localStorage`.
  - Pass the configured `localModel` and `contextWindow` automatically into `POST /api/ask`.
- [ ] **Savant API usage & spend ledger (`GET /api/usage`):**
  - Log exact input/output/reasoning token counts and estimated USD cost for every SubQ Savant API call (mapping calls only; research is local) into a local append-only `runs/usage.jsonl` ledger.
  - Surface month-to-date total spend, one-time public-law mapping vs. client matter mapping, and per-matter cost breakdown in `SettingsView.tsx`.
  - Enforce optional soft/hard monthly spend alert cap before dispatching new Savant mapping calls.
