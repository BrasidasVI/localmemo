# Plan: Savant candidate-search harness (test 1)

## Purpose

We are deciding whether to build a contest entry for SubQ's Contextmaxxing competition
(deadline 2026-12-15 23:59 PT). The entry is a legal document tool: Savant (4M-token context)
maps a large legal document, including **silent overrides** (provisions whose plain meaning is
changed by another provision elsewhere, with no signal at the affected provision).

Before building anything, test 1 asks: **can Savant, given the same kind of tools Claude Code had,
find suitable public test documents, and does it find the same candidates and overrides?**

Claude Code already did this search with web search, curl and Python text scripts. Its result
(kept out of the prompt): the Consolidated Appropriations Act, 2021 (Pub. L. 116-260; ~928k words,
~1.2-1.9M tokens) with a silent override in Sec. 3 ("this Act" means only the containing division).

Goal for the comparison: **three** verified candidate documents (1M-4M tokens, public, with real
silent overrides), so the demo is not a one-off. The same prompt will also go to Claude.ai (fresh
chat) and Gemini; this harness is only the Savant leg.

Savant is free on the API until 2026-12-13. The harness must be ready to run today.

## Scope

In scope: one Python CLI script that sends one prompt to Savant via the SubQ Responses API, gives
it a fixed set of tools, runs the tool loop, and logs everything. Out of scope: the demo app, the
mapping format, the UI, the Claude.ai/Gemini runs (done by hand).

## Facts from SubQ docs (docs.subq.ai, read 2026-12-12)

- Base URL `https://api.subq.ai/v1`, OpenAI-SDK compatible. Model `subq-savant-1.4`.
- Responses API supports function tools (flat shape: `{"type":"function","name",...,"parameters",
  "strict"}`) and a built-in server-side `web_search_preview` tool (Responses only).
- Tool results go back as `function_call_output` items keyed by `call_id`, with
  `previous_response_id`; resend `tools` on every request. Outputs are only accepted for calls
  from the immediately preceding response.
- `tool_choice`: only `auto` / `none`; cannot force a call. Parallel calls may happen.
- Reasoning: `reasoning.effort` = `low` | `high` (default) | `max`; cannot be disabled; reasoning
  tokens count as output. Temperature must be 1 (Chat Completions note; leave unset).
- Context 4M tokens shared by input and output. Default limits: 250 req/min, 5M input tok/min,
  10 concurrent.
- Not documented: whether `web_search_preview` can be combined with function tools in one request.

## Design

Project folder: `~/Documents/savant-legal-demo/`. Python 3.14 with a local venv (`python3 -m venv
.venv`), dependency `openai` only (pinned in `requirements.txt`). HTML stripping uses the standard
library. API key read from `SUBQ_API_KEY`; never logged or printed. `.env`, `.venv`, `runs/` in
`.gitignore`.

### Files

- `harness/run_candidates.py`: CLI entry point and tool loop.
- `harness/tools.py`: the four local tools and their JSON schemas.
- `prompts/candidates.md`: the prompt (text below).
- `runs/<timestamp>/`: per run: `transcript.jsonl` (every request/response item, tool call, tool
  result, usage), `final.md` (final answer text), `downloads/` (fetched files), `meta.json` (model,
  effort, prompt hash, token totals, wall time, tool counts).

### Tools (mirror what Claude Code used, nothing more)

1. `web_search_preview` (built-in, server-side). If the API rejects mixing it with function tools,
   the run aborts with a clear message; fallback is decided then (see Risks), not silently.
2. `fetch_url(url)`: http/https only; refuse private, loopback and link-local addresses (resolve
   the host first); 30 s timeout; 50 MB cap; follow up to 5 redirects, re-checking each host. Saves
   to `downloads/<n>-<safe-name>`; if HTML, also saves a text version (tags removed, entities
   decoded, whitespace normalised). Returns: file id, URL, content type, bytes, words, characters,
   first 2,000 characters of text. Never returns the full document.
3. `measure_document(file_id)`: words, characters, estimated tokens as a range
   (words x 1.3 to characters / 4), and count of page markers matching `[[Page N` if present.
4. `search_document(file_id, pattern, max_matches=20, context_chars=300)`: Python regex,
   case-insensitive option; returns total match count plus up to `max_matches` snippets with
   offsets. Pattern length capped (500 chars) and search time-limited to avoid catastrophic
   backtracking (run in a subprocess with a 10 s timeout).
5. `read_document(file_id, offset, length)`: returns a slice, `length` capped at 20,000 characters.

Tool results are truncated to 30,000 characters before being sent back. All tools are pure
Python, no shell, no code execution for the model.

### Loop

- First request: `input` = prompt, `tools` = all five, `reasoning.effort` from CLI (default
  `high`).
- While the response contains `function_call` items: run each (sequentially is fine), send all
  outputs back in one request with `previous_response_id`, resend tools.
- Stop when there are no function calls, or at `--max-rounds` (default 40), or `--max-tool-calls`
  (default 150). On a cap, send one final request with `tool_choice: "none"` and an instruction to
  answer with what it has.
- Retry transient errors (429, 5xx, network) with backoff, up to 4 tries per request.
- Log `web_search_call` items (queries) from the response output, so we can see what it searched.

### CLI

`python harness/run_candidates.py [--effort high|max|low] [--max-rounds N] [--dry-run]`

`--dry-run` runs the tools against a scripted fake model (no API key needed) to test the loop.

## The prompt (prompts/candidates.md)

```
I'm preparing a test of long-context legal document analysis. I need three real, publicly
available legal documents (each a single document, or a set that naturally belongs together, such
as one statute or one deal's full agreement package). Each must meet all of these requirements:

1. Size: between 1 million and 4 million tokens. Explain how you convert pages or words to
   tokens, and give your estimate for each candidate.
2. Availability: the full text is freely available from an official source. Give the exact source
   and identifier (for example, a public law number, a CFR title/part, or an SEC EDGAR filing).
3. Silent overrides: the document contains provisions whose plain meaning is changed, limited, or
   displaced by another provision elsewhere in the same document, ideally far away, and ideally
   where the affected provision gives no signal that it is being overridden (it does not
   cross-reference the overriding provision). A reader who sees only the affected provision would
   reach the wrong conclusion.

You have these tools: web search; fetch_url (downloads a document and returns its size and
opening text); measure_document (word, character and estimated token counts); search_document
(pattern search with surrounding text); read_document (read a slice of a downloaded document).
Use them to verify your candidates rather than relying on memory.

For each of your three candidates, give:
- Name, official citation, and the URL of the full text you used
- Measured or estimated pages, words, and tokens, and how you got them
- Why this document is likely to contain silent overrides
- One to three specific overrides you verified: the affected provision, the overriding provision
  (with section numbers and short quotations from the text), how the override works, and what a
  reader would get wrong without seeing both
- For each override, your confidence (high / medium / low) and whether you verified it in the
  downloaded text

Do not invent section numbers or quotations. A short list of verified candidates is more useful
than a long list of uncertain ones.
```

The same prompt minus the tools paragraph goes to Claude.ai and Gemini (both have their own web
tools there).

## Verification

1. `--dry-run` passes: fake model calls each tool, loop terminates, transcript and final.md
   written, caps enforced.
2. Unit checks for `fetch_url` refusing `file://`, `http://127.0.0.1`, `http://169.254.169.254`,
   and a redirect to a private address; for the size cap; for regex timeout.
3. One live smoke call (short prompt, `effort: low`) to confirm auth, the Responses tool format,
   and whether built-in web search and function tools can be combined.
4. Then the real run. Claude Code checks Savant's candidates against the real texts (size, source,
   each override at the cited section) and compares with its own findings and with Claude.ai and
   Gemini.

## Risks and decisions

- **Built-in search cannot be mixed with function tools.** Fallback options: (a) two-phase run,
  search-only first, then function tools with the search results in the prompt; (b) a
  `web_search` function backed by a search API (needs an API key from the owner). Decide with the
  owner; do not pick silently.
- **Savant answers from memory without using tools.** Allowed; the transcript records it, and it is
  a finding. No forcing is possible.
- **Free period ends 2026-12-13.** If the run happens after, it is paid at about $0.10/M input,
  $0.50/M output; one run should cost well under a few dollars. Confirm before a paid run.
- **Fairness.** Claude Code had a shell; Savant does not. The tool set covers what Claude Code
  actually did (search, download, count, regex search, read). We note this difference in the
  comparison.
- **Fetching untrusted content.** Downloads are data only: saved under `runs/`, never executed,
  SSRF-guarded as above.
