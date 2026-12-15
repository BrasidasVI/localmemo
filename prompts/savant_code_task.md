You are writing Python code for an existing research harness. The harness's current files are attached below. Write two new modules and their tests. Return ONLY the files, each in this exact format, with nothing before, between, or after them:

=== FILE: <relative path> ===
<full file contents>
=== END FILE ===

## Background

We test how well AI models answer legal questions about very long documents (1.2M-2.1M tokens): a US appropriations act (caa2021), Australia's Corporations Act (corporations_act), and the Federal Acquisition Regulation (far). The extracted plain text of each is at `documents/.extracted/<doc_id>.txt`. Question sets are JSON files in `eval/` (format shown below).

The new experiment: small LOCAL models (7B-14B, served by Ollama on an 8 GB GPU, context window about 32k tokens) answer the same questions in two conditions:
- `nomap`: the model has search/read tools over the full document text, nothing else.
- `map`: the same tools, PLUS a "map" of the document that Savant (a 4M-token model, OpenAI-compatible API at https://api.subq.ai/v1, model `subq-savant-1.4`) built beforehand by reading the whole document.

The map must be built WITHOUT knowledge of any test question. It is a general-purpose navigation aid for the document.

## File 1: `harness/build_map.py`

Builds `maps/<doc_id>.json` for one document using Savant.

CLI: `python harness/build_map.py <doc_id> [--effort low|high|max] [--max-slices N] [--dry-run]`. Document ids and file lists come from `eval/scenario_questions.json` -> `documents`. Read the text from `documents/.extracted/<doc_id>.txt` (fail clearly if missing). The API key is read ONLY from the environment variable `SUBQ_API_KEY`; never print, log, or write it.

Process:
1. OUTLINE call: send the whole document and ask Savant for the document's top-level structure as JSON: a list of parts (e.g. divisions, chapters, parts) each with `id`, `title`, and a short exact `start_quote` (verbatim text that begins that part). Also ask for `global_rules`: provisions that govern how the WHOLE document is read (scope rules such as "references to 'this Act' in a division refer to that division", interpretation rules, definitions that apply throughout, application/commencement/transitional rules that change when other provisions apply), each with `ref`, `rule`, `quote`.
2. SLICE calls: group the parts into at most `--max-slices` slices (default 8) of roughly equal text length. For each slice, send the WHOLE document again (so cross-references anywhere can be resolved) but ask Savant to map ONLY the provisions inside that slice. Each slice returns a list of `entries` with this schema:
   - `id`: string, unique (prefix with the slice number, e.g. "s3-017")
   - `topic`: short plain-English topic (what a user would ask about)
   - `keywords`: list of plain-English search words a non-lawyer would use, including synonyms and the document's own terms
   - `rule`: {`ref`: section reference as the document writes it, `summary`: one or two sentences, `quote`: a short exact quote from that provision}
   - `modifiers`: list of {`ref`, `kind` (one of: override, exception, limit, scope, definition, phase_in, condition, extension, cross_reference), `effect`: one sentence, `silent`: true if the rule's own text does not mention this modifier, `quote`: short exact quote}. Modifiers may be ANYWHERE in the document, not just in the slice. This is the most important field: capture every provision elsewhere that changes, limits, scopes, defines, delays or overrides the rule, especially silent ones.
   - `group`: optional string naming a set of near-identical or parallel provisions repeated across the document (e.g. the same restriction appearing in many parts with different wording), so that a reader can find every instance. When an entry belongs to such a set, also return a top-level `groups` list in the slice output: {`name`, `description`, `members`: list of {`ref`, `part`, `quote`, `wording_note`}} listing EVERY instance in the whole document, including instances worded differently.
   The prompt must tell Savant to prefer breadth (many entries) over prose, to keep quotes short (under 30 words) and verbatim, and to return only JSON.
3. Ask for JSON output and parse it robustly (strip code fences; find the outermost JSON object). If a response is `incomplete` or unparseable, retry that slice once with an instruction to be more concise, then record the failure and continue.
4. VALIDATE: for every `quote` (rule, modifiers, group members, global rules, part start quotes), locate it in the document text after normalising: collapse all whitespace, map curly quotes/apostrophes/dashes to ASCII, and remove line-break hyphenation ("nec- essary" -> "necessary"). Record `offset` (character offset in the ORIGINAL text, approximate is fine) and `verified` (bool) on each quoted object. Do not drop unverified items; count them.
5. MERGE all slices into one file: {`doc_id`, `title`, `built_utc`, `model`, `effort`, `outline`, `global_rules`, `entries`, `groups`, `stats`: {entries, groups, quotes_total, quotes_verified, slices_failed, input_tokens, output_tokens, seconds}}. Merge groups with the same name (union members, de-duplicated by normalised quote).
6. Write `maps/<doc_id>.json` and a short human-readable `maps/<doc_id>.report.md` (counts, verification rate, failed slices, 10 sample entries).

API details (OpenAI Python SDK, `openai==3.68.0`): `client = openai.OpenAI(api_key=key, base_url="https://api.subq.ai/v1", max_retries=0, timeout=3600)`; `client.responses.create(model="subq-savant-1.4", input=prompt, reasoning={"effort": effort})`; the text is `response.output_text`; usage at `response.usage.input_tokens` / `output_tokens`; `response.status` may be "incomplete". Retry connection errors, timeouts, 429 and 5xx up to 4 times with backoff (15, 30, 60, 120 s); fail fast on other 4xx. Rate limit: 10 concurrent requests and 5M input tokens per minute, so run slices SEQUENTIALLY. `--dry-run` prints the prompts' sizes and the slice plan without calling the API. Print progress to stdout.

## File 2: `harness/run_local.py`

Runs local models through Ollama on a question set, in either condition.

CLI: `python harness/run_local.py --questions eval/<file>.json --models gemma3:12b,llama3.1:8b --conditions nomap,map [--only ID1,ID2] [--num-ctx 32768] [--max-rounds 20] [--max-seconds 900] [--host http://127.0.0.1:11434]`

- Use Ollama's NATIVE chat API `POST {host}/api/chat` with `{"model", "messages", "tools", "stream": false, "options": {"num_ctx": N, "temperature": 0}}` via the standard library (`urllib.request`), no new dependencies. Response: `message.content`, `message.tool_calls` (list of {"function": {"name", "arguments" (a dict)}}), plus `prompt_eval_count`, `eval_count`, `total_duration`.
- Tool results go back as messages `{"role": "tool", "content": "...", "tool_name": "<name>"}`.
- Some models reject the `tools` field (HTTP 400 with "does not support tools"). Detect that once per model and switch to a TEXT tool protocol: describe the tools in the system prompt and instruct the model to emit exactly one block per turn:
  ```tool
  {"name": "...", "arguments": {...}}
  ```
  Parse it, run the tool, and send the result back as a user message beginning `TOOL RESULT (<name>):`. A turn with no tool block is the final answer. Record which protocol was used.
- Tools (implement on top of `harness/tools.py`; register the document text with `ToolContext.register_text` so it becomes `doc_1`):
  - `search_document(pattern, case_insensitive, max_matches, context_chars)` and `read_document(offset, length)`: wrap `tools.tool_search_document` / `tools.tool_read_document` with `file_id="doc_1"` fixed (the model does not pass a file id). Cap max_matches at 20, context_chars at 300, length at 6000.
  - Condition `map` only: `search_map(query, max_results)`: rank map entries and groups by keyword overlap (lower-case word tokens, ignore common stop words; score matches in keywords and topic higher than in summaries) and return the top results (default 8, max 15) as compact lines: id, topic, rule ref, one-line summary, number of modifiers, group name. `get_map_entry(id)`: return the full entry (rule, every modifier with ref, kind, effect, silent flag, quote, offset) or the full group (every member with ref, part, quote, wording_note, offset). Also add, in the `map` condition, a system-prompt section "Document map overview" containing the outline (part ids and titles) and ALL global_rules (ref + rule), capped at 12,000 characters.
  - Every tool result is truncated to 6,000 characters with a note saying so.
- System prompt (both conditions, identical except the map parts): the document title, its length in characters, that the user's question is about this document, a list of the tools and what they do, and: "Search the document before answering. Cite the provisions you rely on." Nothing about overrides, completeness or the answers.
- User message: the question text, exactly as in the question file.
- Loop until the model answers without a tool call, or `--max-rounds` tool rounds, or `--max-seconds` wall time; in the last two cases send one final user message: "Stop using tools now and give your best final answer." and take that reply. Keep context within num_ctx: estimate tokens as characters/3.5 and, if the conversation would exceed 85% of num_ctx, replace the OLDEST tool results with "[earlier tool output removed to save space]" until it fits.
- Output: `runs/<UTC timestamp>-local/<model with ':' and '/' replaced by '_'>/<condition>/<id>.md` (question, then the final answer, then a compact tool-call log: round, tool, arguments, result length) and one `results.jsonl` in the run folder with {id, model, condition, protocol, seconds, rounds, tool_calls, prompt_tokens, output_tokens, stopped_by ("answer"|"max_rounds"|"max_seconds"|"error"), error, answer}.
- Run models one after another and, within a model, questions one after another (one GPU). Before switching model, call `POST {host}/api/generate` with `{"model": <previous>, "keep_alive": 0}` to unload it.
- If `maps/<doc_id>.json` is missing for a question in the `map` condition, skip that question with a clear message.
- Print one progress line per question.

## File 3: `tests/test_local.py` (pytest)

Unit tests that need no network and no GPU: quote normalisation/location (curly quotes, hyphenation across a line break, whitespace); JSON extraction from a fenced response; the text tool-protocol parser (valid block, no block, malformed JSON); search_map ranking (keyword match beats summary-only match); history trimming keeps the system prompt and the latest messages; a fake Ollama: monkeypatch the HTTP function to return a scripted sequence (one tool call, then an answer) and check the loop records rounds and the answer.

## Constraints

- Python 3.14, standard library plus `openai==3.68.0` and `pypdf==7.3.1` only.
- Do not modify existing files. Import from `harness/tools.py`, `harness/run_baseline.py` (for `document_text` if useful) as needed; both are in `harness/`, which is on sys.path when run as `python harness/<file>.py` (add `sys.path.insert(0, str(HERE))` like the existing scripts).
- Never print, log, or persist the API key.
- Clear, short functions; type hints; no dead code.

## Attached files

