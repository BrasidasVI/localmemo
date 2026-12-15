# Brief: redesign the Savant Legal Research app UI

Read this first, then `app/README.md` (its "Interface" note is superseded by this brief) and `README.md` / `docs/RESEARCH.md` (the pitch and research findings the UI has to show).

## What it's for

A contest entry (SubQ "Contextmaxxing", due Tue Dec 15, 2026, 11:59 p.m. PT). The judges see a short demo video and screenshots, so the UI has to tell the story at a glance:

1. Savant (4M-token context) maps a large public legal document **once**.
2. A small local model (Qwen3.5 4B or 9B, via Ollama) reads the sections the map points to, one form per unit.
3. Python verifies every quote line-for-line, follows cross-references and writes a research memo.
4. A reader (a lawyer stand-in: Claude Sonnet/Opus or Savant) answers **from the memo alone** and can ask for more in the same chat (REQUEST rounds).

The selling point is privacy: the full private document stays on the computer, and only the memo (redacted for private matters) leaves. Make "what left the computer" prominent.

## Stack

Build a new React app in **`app/web/`**. Model it on `~/Documents/daily-digest/apps/web`, the owner's closest existing stack: read its `package.json`, `components.json` and `vite.config.ts` and match them.

- Vite, React 19 and TypeScript.
- Tailwind v4 and shadcn/ui (the Base UI flavour that daily-digest uses).
- TanStack Query for the API calls; lucide-react icons; sonner toasts.
- pnpm.
- `react-markdown` with `rehype-sanitize` if you render model answers as Markdown. Never use raw `dangerouslySetInnerHTML` on memo or answer text.

**Not Next.js:** the backend is the Python server, so Next's server features would go unused or duplicate it. A static Vite build is also what a desktop wrapper (Tauri) takes later.

**How it runs:**
- Dev: `pnpm dev` with Vite's `server.proxy` sending `/api` to `http://127.0.0.1:8765`. SSE needs to pass through the proxy unbuffered.
- Production: `pnpm build` writes `app/web/dist/`. `app/server.py` already serves that folder when `dist/index.html` exists (it falls back to the old `app/static/` page). One origin, one port: no CORS.
- **Routing must use the URL hash** (`#item=...`). The Python server only serves real files, so path routes such as `/item/x` would 404 on reload.

Online use is fine: the lawyer will be connected anyway, since Savant needs the internet to map a new public document. The concern is **data privacy**:
- Bundle all JavaScript, CSS and fonts through npm. **Load no third-party script, stylesheet or font at runtime** (no CDN tags, Google Fonts links, analytics or telemetry). Any outside script on the page can read the private text it shows, and any outside request leaks that the app is in use.
- The browser's only requests go to the local server.

## Hard rules

- **Work in `app/web/` only.** Leave `app/static/` in place as the fallback.
  - Don't change `app/server.py`'s endpoints or JSON shapes. If the UI truly needs more data, add a new endpoint and keep the change small.
- **Do not touch `harness/`, `eval/`, `runs/`, `maps/`, `documents/`, `tests/` or `.env`.**
  - A long test run is in progress (`runs/run-9b-rest.sh`, until about 8 p.m. CST on Dec 14). It starts new Python processes that import `harness/`, so any edit there changes the results.
  - Don't stop or restart any process you didn't start. Don't start live "Ask a question" jobs while that run is going; use past runs to view the UI.
- **The server stays on 127.0.0.1.** Keep the Host and Origin checks. The Vite dev server also binds to 127.0.0.1 only.
- **Never read, print or copy `.env` or the SubQ key.** You don't need it: start the backend with `.venv/bin/python app/server.py` (port 8765). Savant just won't be offered as a live reader.
- **Memos contain only verified quotes and short topic labels.** Don't add model-written summaries or notes anywhere in the UI: the local models' notes were wrong too often to show.
- **No git commits** (the folder isn't a repo). Don't `git init` it either.
- **Pin versions.** Keep `pnpm-lock.yaml` in `app/web/`. Install from npm with pnpm, as the owner's other projects do: no global installs and no sudo.

## API the page uses (server.py)

- `GET /api/runs`: past memo-dialogue runs and their questions.
- `GET /api/item/<run>/<model>/<qid>`: one question.
  - The pipeline: FIND, UNITS, FORM, VERIFY, POINTERS, MEMO.
  - Each reader's rounds, with its requests and what Python returned.
  - The memo.
  - What was sent out.
- `GET /api/source/<doc>/<key>`: the source text behind a reference like `[s 254WA]` or `16.505`.
- `GET /api/env`: which models and readers are available.
- `POST /api/ask` `{doc, question, readers[], model}` → `{job}`, then `GET /api/jobs/<job>/events`: an SSE stream of progress, including every outbound send and its size.
- Deep links: `#item=<run>/<model>/<question>&tab=…&src=…`. Keep these working; the demo video jumps to them.

## What to keep from the current page

- Every reference in a memo or answer opens the source text.
- The pipeline view, per-round reader view, memo view and outbound log.

Redesigning the layout, look and flow is the job. Make it look like a serious legal tool.

## Good examples to open

Pick runs in `runs/*-memo-dialogue` with both Sonnet and Savant answers. The fresh questions (F-savant-*) on the FAR and the Corporations Act are clear demo cases.

## Done means

- `pnpm build` passes with no TypeScript errors, and the Python server serves the result at http://127.0.0.1:8765/.
- It works in Chrome at 1440×900 and at a laptop width.
- DevTools Network tab shows requests to 127.0.0.1 only.
- No console errors.
- Every reference link opens its source.
- The deep links still work.
