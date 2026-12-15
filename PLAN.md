# Plan: Savant candidate-search harness (test 1)

## Purpose

We are deciding whether to build an entry for SubQ's Contextmaxxing competition (deadline 2026-12-15 23:59 PT). The entry is a legal document tool. Savant (4M-token context) maps a large legal document, including **silent overrides**: provisions whose plain meaning is changed by another provision elsewhere, with no signal at the affected provision.

Before we build anything, test 1 asks: **can Savant find suitable public test documents if it gets the same kind of tools Claude Code had? Does it find the same candidates and overrides?**

Claude Code already did this search with web search, curl and Python text scripts. Its result is kept out of the prompt: the Consolidated Appropriations Act, 2021 (Pub. L. 116-260; about 928k words, about 1.2-1.9M tokens). It has a silent override in Sec. 3, where "this Act" means only the division that contains it.

The comparison aims for **three** verified candidate documents (1M-4M tokens each, public, with real silent overrides), so the demo is not a one-off. The same prompt also goes to Claude.ai (fresh chat) and Gemini. This harness covers only the Savant run.

Savant is free on the API until 2026-12-13. The harness must be ready to run today (2026-12-12).

## Scope

In scope: one Python CLI script and its unit tests. The script sends one prompt to Savant through the SubQ Responses API, gives it a fixed set of tools, runs the tool loop and logs everything.

Out of scope: the demo app, the mapping format, the UI, the X post, the Claude.ai and Gemini runs (the owner does these by hand), and grading automation.

## Facts from SubQ docs (docs.subq.ai, read 2026-12-12)

- **Endpoint and model:** base URL `https://api.subq.ai/v1`, compatible with the OpenAI SDK. Model `subq-savant-1.4`.
- **Tools:** the Responses API supports function tools in a flat shape: `{"type":"function","name",...,"parameters","strict"}`. It also has a built-in server-side `web_search_preview` tool (Responses API only).
- **Tool results:** these go back as `function_call_output` items keyed by `call_id`, with `previous_response_id`. `tools` must be resent on every request.
  - Outputs are accepted only for calls from the immediately preceding response, so every pending `call_id` must get an output.
- **`tool_choice`:** only `auto` or `none`; a call cannot be forced. Parallel calls may happen.
- **Reasoning:** `reasoning.effort` is `low`, `high` (default) or `max`. It cannot be turned off, and reasoning tokens count as output. Temperature must be 1 (from the Chat Completions notes); leave it unset.
- **Context and limits:** the 4M-token context is shared by input and output. Default limits are 250 requests/min, 5M input tokens/min and 10 concurrent requests.
- **Not documented:** whether `web_search_preview` can be combined with function tools in one request.

## Current state (checked 2026-12-12, read-only)

- **Repository:** `~/Documents/savant-legal-demo/` is a git repo on `main` with one commit (`ccd74f8 Add plan for Savant candidate-search harness`).
  - Tracked files: `PLAN.md` and `.gitignore`.
  - Untracked: `.countersign/` (review tooling; this work never commits it).
- **`.gitignore`:** already lists `.venv/`, `.env`, `runs/` and `__pycache__/`. Nothing to add.
- **Not created yet:** `harness/`, `prompts/`, `tests/`, `requirements.txt` and `.venv/`.
- **Python:** `python3 --version` reports Python 3.14.4, and `venv` and `ensurepip` import without error.
- **Remote:** not checked. This work pushes nothing.

## Step 0: checks before writing harness code

Run each step and note its output. If any step fails, stop and report. The owner's rule applies: no workaround installs and no sudo; ask instead.

1. Run `git -C ~/Documents/savant-legal-demo status` and `cat .gitignore`. Confirm the state above has not changed.
2. `python3 --version` must report 3.14.x. If it does not, stop and ask.
3. In the project folder, run `python3 -m venv .venv`, then `.venv/bin/pip install openai`.
4. Pin the exact installed version. `requirements.txt` has one line, `openai==<version>`, with the version taken from `.venv/bin/pip show openai`.
5. Check the SDK with a one-off `-c` snippet (no network):
   - `openai.OpenAI(api_key="x", base_url=...)` has `.responses.create`.
   - `openai.types.responses` exposes `ResponseFunctionToolCall`, `ResponseOutputMessage` and `ResponseFunctionWebSearch`, or this version's equivalents. Record the names actually found and code against those.
   - If `responses` is missing, stop and ask.

## Branch and rollout

- **Branch:** all work happens on a feature branch, `harness-test1`, created from `main`. Nothing is committed directly to `main` and nothing is pushed.
- **Gate:** these must all pass before merging into `main` **and** before the real (full-prompt) Savant run:
  - the unit tests;
  - `--dry-run`;
  - the live `--smoke` call, which must also have answered whether search and function tools can be combined.
- **After the gate:** the real run can start from the branch. Merging is then a fast-forward.
- **Commits:** only when the owner asks. `.countersign/`, `.env`, `.venv/` and `runs/` are never committed.

## Design

- **Runtime:** Python 3.14 with the local venv. The only dependency is `openai`, pinned to an exact version.
- **Standard library for everything else:** `html.parser`, `gzip`, `zlib`, `ipaddress`, `socket`, `ssl`, `http.client`, `multiprocessing` and `unittest`. Tags are stripped with `html.parser`; no XML library is needed.
- **API key:** read only from `os.environ["SUBQ_API_KEY"]`, which the owner exports in the shell. There is no dotenv dependency.
  - The key is never logged, printed or written to any file.
  - If the key is missing, the script stops with a clear error, except in `--dry-run`, which needs no key.

### Files

- **`harness/run_candidates.py`:** CLI entry point and tool loop.
- **`harness/tools.py`:** the four local function tools, their strict JSON schemas, the document registry and the dispatcher.
- **`harness/fetch.py`:** the guarded HTTP fetcher (SSRF checks, pinned connection, redirects, limits, decoding, text extraction).
- **`harness/fake_model.py`:** a scripted fake Responses client for `--dry-run` and tests.
- **`prompts/candidates.md`:** the prompt (final; text below).
- **`prompts/smoke.md`:** a short smoke-test prompt (below).
- **`tests/test_tools.py`, `tests/test_fetch.py`, `tests/test_loop.py`:** run with `.venv/bin/python -m unittest discover -s tests`.
- **`requirements.txt`:** `openai==<exact version>`.
- **`runs/<UTC timestamp>-<6 hex>/`** (for example `runs/20261212T231502Z-a3f9c1/`, created with `exist_ok=False`). Each run directory holds `transcript.jsonl`, `final.md`, `downloads/` and `meta.json`.

### Tools (mirror what Claude Code used, nothing more)

There is one built-in tool and four local function tools. The local tools are pure Python: no shell and no code execution for the model.

#### 1. `web_search_preview` (built-in, server-side)

If the API rejects mixing it with function tools, the run stops with the raw API error and a clear message. The owner picks the fallback (see Risks); the harness never picks one on its own.

#### 2. `fetch_url(url)`

- **Scheme:** must be `http` or `https`; anything else returns an error.
- **SSRF guard:**
  - Resolve the host with `socket.getaddrinfo`, taking all A and AAAA results.
  - Parse each address with `ipaddress`. Unwrap `ipv4_mapped` addresses, and 6to4 or Teredo embedded IPv4 if present.
  - Require `ip.is_global` and not `is_multicast` for every address. This rules out private, loopback, link-local, unspecified (`0.0.0.0`, `::`), reserved, shared and multicast addresses.
  - If any address fails, refuse the fetch.
- **No DNS rebinding:**
  - Connect to the validated IP itself with `http.client`, sending `Host: <host>`.
  - For HTTP, use `HTTPConnection(ip, port)`.
  - For HTTPS, use an `HTTPSConnection` subclass whose socket connects to the IP and is wrapped with `ssl.create_default_context().wrap_socket(..., server_hostname=host)`.
  - Certificates are still verified against the hostname.
- **Redirects:** handled manually, up to 5. On every hop the harness:
  - re-checks the scheme (http/https only);
  - re-resolves the host and re-validates every IP;
  - pins the connection to the newly validated IP.
- **Headers:**
  - `User-Agent` comes from the `FETCH_USER_AGENT` environment variable if set; otherwise it is `savant-legal-demo/0.1 (research script)`.
  - SEC EDGAR asks for a contact address in the User-Agent and may return 403 without one. No personal details are added by default; the owner decides whether to set `FETCH_USER_AGENT` with a contact.
  - `Accept-Encoding: gzip, identity`.
- **Limits:**
  - 30 s socket timeout, plus a 90 s total wall-clock deadline per fetch. The deadline is checked between reads, which are done in 64 KB chunks.
  - 50 MB cap on wire bytes **and** 50 MB cap on decompressed bytes. Gzip is decompressed incrementally with `zlib.decompressobj` and `max_length`, so a gzip bomb stops at the cap.
  - Hitting a cap returns an error and nothing is kept.
- **Format detection:** uses `Content-Type` and magic bytes.
  - Binary content returns a structured error and the raw bytes are not kept. This covers `%PDF-`, `PK\x03\x04`, images, and `application/octet-stream` with non-text bytes.
  - The error looks like this: `{"error": "binary_format", "detected": "pdf", "hint": "fetch an HTML, XML or plain-text version of this document instead"}`.
- **Decoding:**
  - Charset comes from `Content-Type`, then HTML `<meta charset>` or the XML declaration, then UTF-8.
  - Always decode with `errors="replace"`.
- **Text extraction** (based on `html.parser`), for HTML and XML:
  - drop the contents of `<script>`, `<style>` and `<noscript>`;
  - remove tags and decode entities;
  - turn block-level and closing tags into line breaks;
  - collapse runs of spaces but keep paragraph breaks.
  - Plain text is kept as decoded.
- **Saving:**
  - The raw body goes to `downloads/<n>-<safe-name>.raw`.
  - The normalised text goes to `downloads/<n>-<safe-name>.txt`.
  - `safe-name` comes from the URL path, uses `[A-Za-z0-9._-]` only and is at most 60 characters.
  - The document is registered under an opaque id, `doc_<n>`.
- **Returns:** `file_id`, final URL, content type, detected format, bytes (wire and decoded), words, characters, and the first 2,000 characters of text. It never returns the full document.

#### 3. `measure_document(file_id)`

- **Counts:** words, characters, `tokens_from_words` (words × 1.3), `tokens_from_chars` (characters / 4), and `token_range`, the two estimates sorted as `[low, high]`.
- **`page_markers`:** the count of lines that look like page markers in the source. A few common patterns are checked, including GovInfo-style ones.
  - The tool description says only "count of page markers, if the text contains any". It gives no example pattern, so it does not steer Savant towards a particular source.

#### 4. `search_document(file_id, pattern, case_insensitive, max_matches, context_chars)`

- **Matching:** a Python regex over the normalised text.
- **Pattern limits:** at most 500 characters; an invalid regex returns an error.
- **Timeout:** runs in a subprocess (`multiprocessing`, spawn) that is killed after 10 s and returns a timeout error.
- **Returns:**
  - the total match count (counting stops at 10,000 and the result says so);
  - up to `max_matches` snippets, each with `start` and `end` offsets and `context_chars` of text on either side.

#### 5. `read_document(file_id, offset, length)`

- Returns the slice `[offset, offset+length)` of the normalised text, plus `total_chars` and `next_offset`.
- `length` is capped at 20,000.
- An offset past the end returns empty text with `total_chars`, not an error.

#### Rules shared by all local tools

- **Offsets:** `search_document` and `read_document` both use character offsets into the normalised `.txt` text, so a search hit can be read directly.
- **File ids:** documents live in an in-memory registry for the run, `{"doc_1": Path, ...}`. Model input never builds a filesystem path. An unknown id, or one that does not match `^doc_\d+$`, returns an error.
- **Strict schemas:** every function tool has `"strict": true`, `"additionalProperties": false`, and every property listed in `required`.
  - Bounds are stated in each parameter's `description` only (no `minimum`/`maximum` keywords, which strict mode may reject) and enforced in code. Values outside them are clamped, and the result notes the clamp.
  - `fetch_url`: `url` (string).
  - `measure_document`: `file_id` (string).
  - `search_document`: `file_id` (string), `pattern` (string), `case_insensitive` (boolean), `max_matches` (integer 1-50), `context_chars` (integer 0-1000).
  - `read_document`: `file_id` (string), `offset` (integer ≥ 0), `length` (integer 1-20,000).
- **Errors:** every tool call is wrapped. Any exception or refusal becomes a JSON string, `{"error": "<code>", "message": "..."}`, sent back as that call's `function_call_output`.
  - A tool error never stops the run.
  - An unknown tool name or unparsable arguments are handled the same way.
- **Truncation:** tool outputs are cut to 30,000 characters before being sent back. A marker, `"...[truncated N chars]"`, tells the model that text was cut.

### Loop

**First request:** `input` is the prompt, `tools` is all five tools, `reasoning.effort` comes from the CLI (default `high`), and `tool_choice` is `auto`.

**After each response:**
- Log the response and check `response.status`:
  - `completed`: continue.
  - `incomplete`: log `incomplete_details` and stop immediately, without running any function calls it contains. Write any answer text to `final.md`, set `status: "incomplete"` in `meta.json` and exit non-zero.
  - `failed` or `cancelled`: log `error`, write what we have and exit non-zero.
- Log every `web_search_call` item (action or query, and status) so we can see what Savant searched.
- If the response has `function_call` items:
  - run them one after another, in output order, counting each towards `--max-tool-calls`;
  - send **all** outputs in one request with `previous_response_id`, resending `tools`.

**Stopping:** the loop stops when a response has no function calls, at `--max-rounds` (default 40), or when `--max-tool-calls` (default 150) is reached. `--max-rounds` counts main-loop API requests and excludes the single wrap-up request.

**Wrapping up when a cap is hit:**
- The last response may hold function calls that were not run: all of them, or the rest of a round after the cap was reached part-way through.
- The final request must still answer every `call_id` from that response:
  - calls that ran get their real output;
  - each call that did not run gets a placeholder output: `{"error": "tool_budget_exhausted", "message": "Tool budget reached; this call was not run."}`.
- These outputs go in one request with:
  - `previous_response_id`;
  - the same `tools`;
  - `tool_choice: "none"`;
  - an extra `user` message: "Tool budget reached. Give your final answer now using what you have verified, and mark anything unverified."
- That response's text is the final answer. If it still contains function calls (it should not), they are logged and ignored.

**Errors and retries:**
- **Retried:** 429, 5xx, timeouts and connection errors.
  - Exponential backoff with jitter (1, 2, 4, 8 s), honouring `Retry-After` if present.
  - Up to 4 tries per request.
- **Fail fast:** any other 4xx (400, 401, 403, 404, 422), including a rejection of mixing built-in search with function tools.
  - No retry.
  - Print the status and the API's error message, never the request headers.
  - Write `meta.json` and exit non-zero.
- **SDK retries off:** the SDK's own retries are disabled (`max_retries=0`), so the harness's policy is the only one.

**Logging and crash safety:**
- `transcript.jsonl` is opened line-buffered. Each item is written and flushed as it happens:
  - each request (input items and parameters, without headers or the key);
  - each response (`model_dump()`);
  - each tool call and its result;
  - each retry.
- The whole loop runs inside `try/finally`, which also catches `KeyboardInterrupt`. The `finally` block writes:
  - `meta.json`, with `status` set to `completed`, `incomplete`, `capped`, `error` or `interrupted`;
  - `final.md`, if any answer text exists.

**`meta.json` contents:**
- **Run details:** model, effort, prompt file and its SHA-256, start and end time (UTC), wall time, rounds, tool call counts per tool, web-search call count, caps hit and status.
- **Tokens per round:** `input_tokens`, `output_tokens`, and `reasoning_tokens` and `cached_tokens` when present (from `usage` and its `*_details`).
- **Token totals:** the sums over all requests, which are what gets billed.
- **Peak context:** the largest single-round `input_tokens`, showing how big the context got.
- **Versions:** the `openai` package version and the harness git commit.

### CLI

```
python harness/run_candidates.py
    [--prompt-file PATH]        default prompts/candidates.md
    [--smoke]                   use prompts/smoke.md, effort low, max-rounds 6, max-tool-calls 6
    [--effort low|high|max]     default high
    [--max-rounds N]            default 40
    [--max-tool-calls N]        default 150
    [--dry-run]                 scripted fake model, no API key, no network to SubQ
```

`--dry-run` runs the real loop and the real local tools against `fake_model.py`. The fake model's script:
- calls each local tool once:
  - in tests, `fetch_url` points at a local fixture server;
  - in a plain CLI dry run, `fetch_url` gets a URL the guard must refuse, and the other tools run on a fixture document registered from `tests/fixtures/`;
- sends two calls in parallel;
- sends a fake `web_search_call` item;
- then answers.

`prompts/smoke.md`: "Use web search to find an official .gov HTML page with the full text of the U.S. Constitution, fetch it with fetch_url, and report its word count from measure_document. Keep the answer short."
- This only checks that the parts connect.
- It deliberately avoids Pub. L. 116-260 and any other likely candidate, so nothing from Claude Code's result reaches Savant.
- Each run is a separate API conversation with its own run directory.

## The prompt (prompts/candidates.md, final)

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

The same prompt, minus the tools paragraph, goes to Claude.ai and Gemini; both have their own web tools there.

## Verification

**What the tests cover, and why:**
- Automated tests cover everything the harness decides for itself: the guard, limits, parsing, tool contracts, loop control, retries, logging and secret hygiene.
- They use local fixtures and a fake model, so they are fast, repeatable and need no key.
- They do not mock the real SubQ API or real websites:
  - the smoke call checks the live API contract (auth, tool format, mixed tools, item shapes);
  - the real run, logged in full, shows how real sites behave.

### 1. Unit tests

Run with `.venv/bin/python -m unittest discover -s tests` (standard library only).

**`test_fetch.py`:**
- **Refused URLs:** the guard refuses:
  - `file://` and `ftp://`;
  - `http://127.0.0.1`, `http://0.0.0.0`, `http://[::1]` and `http://[::ffff:127.0.0.1]`;
  - `http://169.254.169.254` and `http://10.0.0.1`;
  - a multicast address;
  - a host that resolves to a mix of public and private IPs (with an injected resolver).
- **Redirects:** a redirect to a private address, a redirect to `file://`, and more than 5 redirects are all refused.
- **Fixture server:** a local `http.server` on 127.0.0.1.
  - It is reachable only through a test-only guard policy injected in code, never through CLI or tool arguments.
  - A separate test confirms the default policy refuses it.
- **What the fixture serves, and the expected result:**
  - HTML with `<script>`, `<style>` and `<noscript>`: stripped.
  - XML: tags stripped.
  - Latin-1 with a charset header: decoded correctly.
  - A PDF: binary-format error.
  - A gzip body: decoded.
  - A gzip bomb: decompressed-size cap error.
  - An over-cap body: wire-size cap error.
  - A slow-drip body: total-deadline error (using a short deadline in the test).

**`test_tools.py`:**
- Schemas are strict-valid: every property required, `additionalProperties: false`, no `minimum`/`maximum` keywords, bounds in descriptions.
- The `measure_document` range is sorted.
- Offsets returned by `search_document` reproduce the same text exactly through `read_document`.
- The case-insensitive flag works.
- The catastrophic pattern `(a+)+$` on a long `a…b` string returns a timeout within about 11 s.
- A pattern over 500 characters is rejected.
- `max_matches`, `context_chars` and `length` are clamped.
- An offset past the end gives empty text.
- File ids `../x`, `/etc/passwd` and `doc_99` are rejected.
- Tool exceptions come back as JSON errors.
- Outputs over 30,000 characters are truncated with the marker.

**`test_loop.py`** (fake client):
- A normal multi-round run ends and writes `final.md`.
- Parallel calls are answered in one request.
- **Caps:** `--max-rounds` and `--max-tool-calls`, including a cap reached part-way through a round.
  - The final request sends placeholder outputs for every pending `call_id`, with `tool_choice: "none"`.
- **Retries:** 429 and 500 are retried and then succeed; 400 fails fast with no retry.
- `incomplete` (including one that contains function calls, which are not run) and `failed` statuses are handled.
- A `KeyboardInterrupt` mid-run still writes `meta.json` with `status: "interrupted"`.
- Token sums are correct.
- Run directories never collide.
- **Secret hygiene:** with `SUBQ_API_KEY` set to a sentinel string, run the loop and assert the sentinel appears nowhere in the run directory or in captured stdout and stderr.

### 2. `--dry-run` from the CLI

The loop stops on its own; `transcript.jsonl`, `final.md` and `meta.json` are written; caps are enforced.

### 3. Live smoke call

Run `--smoke` (effort `low`). It confirms:
- auth;
- the Responses tool format and item shapes against the pinned SDK;
- whether `web_search_preview` and function tools can be combined.

If combining them is rejected (a fail-fast 4xx), stop and ask the owner.

### 4. Real run

Only after the gate in *Branch and rollout*. Afterwards:
- Claude Code checks Savant's candidates against the real texts: size, source, and each override at the cited section.
- It compares them with its own findings and with Claude.ai's and Gemini's.

## Risks and decisions

- **Built-in search cannot be mixed with function tools.** The owner decides the fallback; the harness never picks one on its own. The options:
  - (a) a two-phase run: search only first, then function tools with the search results in the prompt;
  - (b) a `web_search` function backed by a search API, which needs an API key from the owner.
- **Savant answers from memory without using tools.** This is allowed; the transcript records it, and it is a finding in itself. Tool calls cannot be forced.
- **The free period ends 2026-12-13.**
  - After that, runs are paid at about $0.10 per million input tokens and $0.50 per million output tokens.
  - A long run can resend a large context every round; the summed input tokens are in `meta.json`.
  - Example: a 40-round run with about 200k tokens of context would use about 8M input tokens, under $1.
  - Confirm with the owner before any paid run.
- **SEC EDGAR User-Agent.**
  - EDGAR may refuse requests without a contact in the User-Agent. By default the harness adds no personal details; the owner decides whether to set `FETCH_USER_AGENT`.
  - A 403 goes back to Savant as a tool error and shows in the transcript.
- **PDF-only sources.**
  - Binary files are refused with a hint to find an HTML, XML or text version. Claude Code also worked from text versions, so the comparison stays fair.
  - If Savant only finds PDF sources, that is a finding, not a harness bug.
- **Fairness.**
  - Claude Code had a shell; Savant does not.
  - The tool set covers what Claude Code actually did: search, download, count, regex search and read.
  - The comparison notes this difference.
- **Fetching untrusted content.** Downloads are data only. They are saved under `runs/`, never executed, and SSRF-guarded and size-limited as described above.

## Changes after test 1 (2026-12-13)

Test 1 showed three handicaps the harness gave Savant that Claude Code's curl did not have. Fixed:

- **User-Agent:** default is now `Mozilla/5.0`, the same string Claude Code sent with `curl -A`.
  `FETCH_USER_AGENT` still overrides it.
- **Timeouts and size:** socket timeout 120 s (was 30 s), total deadline 600 s (was 90 s), size cap
  200 MB (was 50 MB). eCFR builds large titles on request and took 28-61 s to start sending.
- **ZIP and PDF:** zip archives are unpacked and their HTML/XML/text members extracted (no nesting;
  member count, uncompressed size and per-read limits guard against zip bombs). PDFs with a text
  layer are extracted with `pypdf` (pinned in `requirements.txt`); scanned PDFs, images and other
  binaries are still refused.
- **XML extraction:** now a plain tag stripper. `html.parser` treated `<title>` contents as raw text,
  which would have leaked tags from US Code XML (USLM wraps a whole title in `<title>`).

Live check with the fixed fetcher: 45, 31 and 19 CFR and the Title 26 zip all download. Two
failures are site-side and identical with curl: congress.gov returns 403 to scripts, and eCFR's own
gateway times out (504) on Title 12.
