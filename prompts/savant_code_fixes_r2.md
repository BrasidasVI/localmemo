# Fix round 2: audit findings on your build_map.py, run_local.py and tests/test_local.py

The three attached files are the code you wrote last round. They work and their tests pass, but an
audit found the problems below. Fix every one, keep everything else as it is, and return all three
files in full, each in a block:

=== FILE: harness/build_map.py ===
...
=== END FILE ===

(the same for harness/run_local.py and tests/test_local.py). Also attached for reference:
harness/tools.py (do not change it) and tests/test_tools.py (the existing test style).

## build_map.py

1. **Use streaming for every Savant call.** Long non-streamed Responses API calls to this server are
   dropped mid-response (openai.APIConnectionError) after several minutes. Call
   `client.responses.create(..., stream=True)` and read the events: append
   `response.output_text.delta` deltas; on `response.completed` or `response.incomplete` take
   `event.response` for status and usage; on `response.failed` or `error` raise. If the stream ends
   without a completed or incomplete event, raise a custom exception class (do not construct an
   openai exception yourself) and treat it as retryable. Print a progress line every 50,000
   received characters. Keep the retry schedule (15, 30, 60, 120 s) and the incomplete/bad-JSON
   retry. call_json should take the streamed text and status in place of `output_text`.

2. **Quote checking is far too slow.** `locate_quote` re-normalises the whole document for every
   quote; one normalisation of a 6-million-character document takes 1.4 s, so a map with
   thousands of quotes takes over an hour. Normalise the document once per run (for example a small
   `QuoteLocator` class built from the text that holds the normalised text and index map), and use it
   for every quote. Keep `locate_quote(text, quote)` as a convenience wrapper so the existing test
   still passes.

3. **Part offsets land in the table of contents.** Each part's start_quote is located at its first
   occurrence, but these documents open with a table of contents that repeats every heading
   (for example "DIVISION K—DEPARTMENT OF STATE" occurs at character 3,816 in the contents and at
   1,541,641 where the division really starts). So every part gets an offset in the first few
   thousand characters and slice planning puts almost the whole document in the last slice. Fix:
   find all occurrences of each start_quote; walk the parts in outline order and give each part the
   LAST occurrence that is still before the last occurrence of every later part's quote and after
   the previous part's chosen offset (a simple, clearly documented greedy rule is fine as long as
   offsets come out increasing and a heading that occurs both in the contents and in the body gets
   the body occurrence). Store the chosen offset on the part. Add a test with a fake document that
   has a contents list followed by the bodies.

4. **Checkpoint slices so a failure does not lose finished work.** Save each successful slice's
   parsed JSON (and the outline) under `maps/.work/<doc_id>/` (outline.json, slice-01.json, ...)
   as soon as it arrives. Add `--resume`: reuse the saved outline and any saved slices and call
   Savant only for the missing ones. Without `--resume`, start fresh (overwrite the work folder).
   The final merge reads from these files.

5. **Let slices run in parallel.** Add `--parallel N` (default 2, at most 4) that runs slice calls
   in a thread pool. Each call sends the whole document (about 2 million tokens), and the account
   limit is 5 million input tokens per minute and 10 concurrent requests. Keep printed lines
   readable (prefix each with the slice number) and keep the stats totals correct under threads.

6. **Make the slice count depend on size.** Default `--max-slices` to `None` and, when not given,
   use one slice per 750,000 characters, at least 4 and at most 16. A slice of a large legal code
   can hold hundreds of sections, and a single response must stay well inside the output limit.

## run_local.py

7. **Cap num_ctx per model.** Before a model's first question, call Ollama `POST /api/show`
   with `{"model": name}`, read `model_info` keys ending in `.context_length`, and use
   `min(args.num_ctx, that value)`. Print the value used and record `num_ctx` in every result row.
   phi4:14b, for example, supports only 16,384 tokens; asking for 32,768 is wrong. Also read
   `capabilities` from the same response: if "tools" is not in it, start that model on the text
   protocol straight away instead of waiting for a failed native request. Keep the existing
   fallback for when /api/show is unavailable. Inject the /api/show call as a parameter
   (like chat_fn) so it can be tested without a server.

8. **Strip reasoning from answers.** Some models (qwen3) emit `<think>...</think>` in the content.
   Remove such blocks from the final answer and before parsing a text-protocol tool block, but keep
   the raw text in the per-question .md under a "Raw final message" heading when it differs.
   Also keep a reply's `thinking` field out of the message history you send back.

9. **Remove the module-level globals** `_DOC_TITLE` and `_DOC_TEXT_LEN` and the two functions that
   return them. Pass the title and document length into `agent_loop` as arguments.

10. **Record per-question failures instead of crashing the run.** An exception inside one question
    (other than the tools-unsupported switch) must be written as a result row with
    `stopped_by: "error"` and the run must continue. Write each result line and flush immediately.

11. **Search the map's modifiers too.** In `rank_map`, also score words in each modifier's `effect`
    (weight 1) and `ref` (weight 2), and show the number of silent modifiers in the result line.
    These are what a reader most needs to find, and they are not reachable by search today.

## tests/test_local.py

12. **Use unittest, not pytest.** The project's virtual environment has no pytest and the existing
    tests (attached tests/test_tools.py) use `unittest`. Rewrite the tests as `unittest.TestCase`
    methods (use `tempfile.TemporaryDirectory` in place of `tmp_path`) so that
    `python -m unittest discover -s tests` runs them. Keep every existing test and add tests for:
    the streaming parser (fake event objects: deltas then completed; deltas then no final event,
    which must raise your retryable exception); QuoteLocator giving the same results as
    locate_quote; part offset choice with a contents list (item 3); slice resume (item 4, with a
    fake client that counts calls); per-model num_ctx capping and text-protocol choice from a fake
    /api/show reply (item 7); think-block stripping (item 8); an exception in one question being
    recorded and the next question still running (item 10); rank_map finding an entry by a
    modifier's effect (item 11). No test may touch the network or Ollama.

Keep: the key read only from SUBQ_API_KEY and never printed; tool results capped; the map built
without any knowledge of the evaluation questions; only the standard library and `openai` imports.
