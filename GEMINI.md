# GEMINI.md

Project context for AI assistants working in this repo.

## Project

Savant legal demo: an entry for SubQ's Contextmaxxing contest (deadline 2026-12-15 23:59 PT). Savant (`subq-savant-1.4`, 4M-token context) maps large public legal documents and finds **silent overrides**. These are provisions whose plain meaning is changed by another provision elsewhere, with no signal at the affected text. The reference document is the Consolidated Appropriations Act, 2021.

See [README.md](README.md), [docs/RESEARCH.md](docs/RESEARCH.md), [PLAN.md](PLAN.md), and [docs/ui-brief.md](docs/ui-brief.md).

## Layout

- `harness/`: engine, plain Python (map building, indexing, memo dialogue, tools, redaction, runners).
- `app/`: local web server (`server.py`, standard library only) plus UI. See [app/README.md](app/README.md).
- `eval/`: question sets, candidate notes, chat sheets.
- `handoff/`: replies and grading material.
- `prompts/`, `maps/`, `documents/`, `samples/`, `staging/`: inputs and build output.
- `results/`: curated, sanitized evaluation summary (`summary.json`), redaction report, and worked examples.
- `runs/`: saved local run logs (git-ignored).
- `tests/`: unit tests.

## Setup and commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # Python 3.14
set -a && . ./.env && set +a                                          # SubQ key, never print it
.venv/bin/python app/server.py                                        # http://127.0.0.1:8765/
.venv/bin/python -m unittest discover -s tests                       # full unit & doc-hygiene suite
```

## SubQ API notes

- Base URL `https://api.subq.ai/v1`, OpenAI SDK compatible, Responses API.
- Function tools use the flat shape. Resend `tools` on every request. Return a `function_call_output` for every pending `call_id`, using `previous_response_id`.
- `tool_choice` is only `auto` or `none`. Leave temperature unset. `reasoning.effort` is `low`, `high` or `max`.
- The 4M context is shared by input and output.

## Rules

- No `sudo` and no workaround installs. Ask first.
- Never commit or print `.env` or `.countersign/`. Never push unless asked.
- The app binds to 127.0.0.1 only and uses only the standard library. Keep it that way.
- Private text must not leave the machine. Only public-law maps go to Savant, and reader calls carry redacted memos only.
- Keep dependencies pinned in `requirements.txt`.
- Keep changes small and add tests for new harness code.
