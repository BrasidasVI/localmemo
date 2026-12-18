# Savant Legal Research — local web app

The app runs on this computer only. It listens on 127.0.0.1, refuses requests that name any other host, and uses only the Python standard library.

## Start it

```bash
cd ~/Documents/savant-legal-demo
.venv/bin/python app/server.py            # then open http://127.0.0.1:8765/
```

To offer Savant as a reader, start the app with the key in its environment. The key is never shown or logged:

```bash
set -a && . ./.env && set +a && .venv/bin/python app/server.py
```

Live questions also need Ollama running with `qwen3.5:4b`. The Claude readers use the `claude` command-line tool.

## Demo data (no setup needed)

A fresh clone has no `runs/` (git-ignored) and no extracted documents, so its own "Past research" starts empty. The launch screen therefore offers **Go to workspace** or **View demo data**, and the demo is always reachable from **Settings → Demo data** (with **Exit demo** in the banner and in Settings).

- The demo is read-only: three worked examples on public law (memos, reader rounds, clickable sources) from the committed `demo/` bundle, served under `/api/demo/*` (GET only). In demo there are no live questions, client matters or dictation, and nothing from your workspace is shown.
- A demo view has its own address, for example `#scope=demo&item=<run>/<model>/<id>`.
- Rebuild the bundle from the local runs with `.venv/bin/python scripts/build_demo_bundle.py`. It copies memos unchanged and pre-extracts the cited provisions into `demo/sources.json`; its citation patterns mirror `app/web/src/lib/citations.tsx`, so keep the two in step.
- Tests: `tests/test_demo.py` (Python) and `app/web/tests/hash-route.test.mjs` (`node --test`, Node 22.18 or later).

## What it shows

- **Past research:** every memo-dialogue run in `runs/`.
  - If a later run re-read the same memo, that question appears once, with every reader's answer.
  - Each view shows:
    - the pipeline: map (Savant, once, public law), read (local model), verify and write (Python), readers;
    - each reader's rounds, including what it asked for and what Python returned;
    - the memo itself;
    - what left the computer.
  - Every reference, such as [s 254WA] or 16.505, opens the source text.
  - Each view has its own address (`#item=<run>/<model>/<question>&tab=…&src=…`), so a demo can jump straight to it.
- **Ask a question:** the local model builds a memo, then the chosen readers answer it.
  - Progress streams live, including every outbound send and its size.
  - The run is saved in `runs/` like any other.
- **Client matters:** a private matter groups a client's case files (TXT, MD, PDF, DOCX, HTML, XML).
  - Files and their extracted text are kept in `matters/<id>/` (git-ignored) and never leave the machine.
  - "Redact and review" redacts every file on this machine (the matter's redaction list, patterns, and a local
    name model in Ollama, `qwen3.5:4b` by default or `SAVANT_NAMES_MODEL`) and checks the outgoing text.
    Nothing is sent yet: the matter waits for approval.
  - "Review redaction" shows each file's original and redacted text side by side, with every replacement marked,
    and a search box that counts a term in both. A term still present can be added to the redaction list, which
    redacts again. "Approve and send" sends exactly the reviewed prompt, as one redacted request to Savant.
    Changing a file or the redaction list discards the review (plan: `docs/plans/redaction-review.md`). Savant sees a fixed title and `Document N (category)` labels, never matter or
    file names. The map is restored and indexed locally. An unchanged matter is not sent again.
  - If Ollama or the model is missing, mapping stops before anything is sent.
  - "Review overrides" (on any matter with a map, including the three public authorities) opens the Override
    Explorer: cards of *affected provision → kind of change → overriding provision*, filtered by kind and by
    "silent" (the changing text never names the rule). Each card shows where to find both quotes: a section label
    for public law, or the file and line for a client matter, and "Show in source" opens the text around the quote
    with it highlighted. Client quotes are located in your own files each time the view opens; nothing is sent
    anywhere (plan: `docs/plans/override-explorer.md`).
  - Asking questions over a client matter is not wired yet (`app/web/BACKEND_TODO.md` §4).

## Path to a desktop program

The layers are kept apart so packaging later is a wrap, not a rewrite:

1. **Engine:** `harness/`, plain Python.
2. **Local server:** `app/server.py`, standard library only.
3. **Interface:** `app/web/`, a Vite + React + shadcn/ui app (see `docs/ui-brief.md`). Its build, `app/web/dist/`, is served by the local server. Everything is bundled; the page loads nothing from other sites, so no outside script ever sees the private text. `app/static/` is the earlier plain-HTML page, used when no build exists.

To package it:

- Bundle steps 1–2 with PyInstaller (or a similar tool), and show step 3 in a native window (Tauri or Electron) instead of a browser.
- The installer checks for Ollama and pulls the model.
- Keys move from `.env` to the operating system's keychain.
- The only internet use is:
  - building a map of a public document (sent to Savant);
  - reader calls, which carry memos only, redacted for private matters.


## Dictation

Speak a question instead of typing it. Speech is transcribed on this computer by faster-whisper (`small.en`, CPU, about 640 MB of RAM, roughly real-time speed). No audio or text leaves the machine, nothing is saved, and dictated text is only put in the box: you still press Send.

Install (once):

```
.venv/bin/pip install --only-binary=:all: -r requirements-dictation.txt
.venv/bin/python scripts/install_dictation.py
```

The installer shows the model (about 480 MB), where it is cached, and downloads only after you type `yes`. Without a terminal it downloads only if `LOCALMEMO_STT_ALLOW_DOWNLOAD=1` is set. The running server never downloads anything. `ffmpeg` must be installed.

- `--model base.en` on the installer, and `LOCALMEMO_STT_MODEL=base.en` on the server, use the smaller model (about 150 MB) if `small.en` is too slow.
- `LOCALMEMO_DICTATION=off` hides the microphone button.
- In the app: click the microphone, or press Alt+M (Option+M on a Mac) while the box has focus. It stops after 60 s without speech.
