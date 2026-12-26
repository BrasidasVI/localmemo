# Plan: Linked citations across the memo, and related provisions with a summary

## Context

A memo ends with sections that were found but not quoted. They sit in two lists: "Other rules in the same part of that law" and "Next closest sections, not quoted" (`harness/research.py`, `quotes()`). Each row has only a section number, a file name, line numbers and a small key button such as `[D3:§226]`. The reader can't tell what a row is about. The button opens the section on its own, not at its place in the document.

The owner wants each row to have:
1. One line saying what the section is about.
2. A citation, "document, section, lines", that is itself the link. Clicking it opens the document and scrolls to those lines.

The owner also wants the same link on every quote in the main memo, not only on the unquoted rows, so a researcher can read what comes before and after a quote.

### What exists now

- **Source route.** `GET /api/source/<doc>/<key>` (`app/server.py`, `source()`) returns one section's text. The text is cleaned by `rb.clean_law` and cut at 60,000 characters. Cleaning changes line breaks, so line numbers can't be read from it.
- **Source panel.** `InspectorPanel.tsx` shows that text in the right-hand panel, inside `<ScrollArea>` (`components/ui/scroll-area.tsx`). Every error shows as "Provision not found". The page address holds the open source as `src=<key>` (`lib/hash-route.ts`).
- **Citation buttons.** `LegalMarkdown.tsx` and `lib/citations.tsx` turn `[key]` and bare references (`s 292A`, `52.204-25`) in memo text into buttons. `enhanceChildrenWithCitations` skips only `code`, `pre` and `button`. `rehype-sanitize` runs with its default rules.
- **Opening and closing.** `onOpenSource(key)` is passed through `App.tsx`, `ChatThread.tsx`, `InspectorPanel.tsx` and `LegalMarkdown.tsx`. `Escape` (`App.tsx`) and the close button close the panel.
- **Matter text.** A matter's text is `corpus.txt`. `matters.join_corpus()` joins every document, each after a header line (`=== Document N (Category) ===`), with blank lines between them. `corpus.json` holds `map_hash` and `sha256`. The text and index change only when the matter is mapped again.
- **Loaded matters.** The server keeps loaded matters in `_matter_docs` as (map_hash, Doc) pairs. They are loaded by `rb.Doc.from_matter(folder, title, map_hash=...)`, which checks the hash but doesn't store it on the Doc. Public authorities (`far`, `corporations_act`, `caa2021`) have no map hash.
- **Map data.** `doc.located` and `doc.map_chains` are filled only when `ruleset == "contract"` (client matters). For public authorities they are always `[]`.
- **Keys.**
  - A client-matter section looks like `D3:§226`, and a whole client file is `D3` (no `:`).
  - Public sections such as `52.204-25` or `s 292A` also have no `:`. So "no `:`" alone doesn't mean a whole file.
  - Long sections are split into `key~2`, `key~3`, and `mp.whole_text()` joins them.
- **Escaping.** `memo_pipeline._md()` escapes only `|`, for table cells.
- **Scoring.** `eval/score_routed.py` reads memos. It removes the unquoted lists by heading (`LISTS`) and counts `[key]` and listing-table refs as "shown". `eval/compare_research.py` scores `rank_sections.Ranker.rank()` directly and doesn't read memos.
- **Sizes.** Documents reach about 20,000 lines and 3.8 million characters. A matter's PDF is stored as extracted text. Line numbers refer to that text, not to PDF pages.

### Already done on `memo-layout`

- `memo_pipeline.lines_of(doc, node, quote="")` returns line numbers counted inside the section's own file, narrowed to the quote when one is given. `memo_pipeline.place()` builds "file, section, lines · [key]". Public documents keep line numbers counted over the whole document.
- Governing provisions: for each chain a summary table (number, provision, effect), then each provision under the same number, in the map's order, with the provision it acts on, the key sentence and the citation. `#provision=n` links jump inside the memo; `LegalMarkdown.tsx` already has an `a` renderer for them, `citations.tsx` already skips links, and `copyText.ts` already turns `#` links into text (`plainLinks`). The memo no longer prints the question and its type.
- When a matter's map holds a whole chain for the question, law linked only to other terms goes to the unquoted list.

## Decisions (final)

- One line on the topic, then the citation as the link.
- Every quote in the memo has a linked citation that opens the document at the quoted lines, with the surrounding text above and below: governing provisions, related statutory provisions, definitions, related passages and follow-ups.
- No text such as "map note" or "why it is here".
- The local model writes nothing the reader sees. Its descriptions have proved unreliable.
- Nothing leaves the computer to build or open these rows.
- No new Python or npm dependencies. `app/server.py` stays standard-library only, on 127.0.0.1.
- Old memos keep working unchanged.

## Step 0: before editing

The layout of governing provisions is final. The link work changes only how it prints its citation.

Make a new branch from the owner's current branch, `memo-layout` (it holds the work above), for example `related-provisions-links`. Nothing is merged into `main` until step 6 passes.

Before editing, check these against the repo and correct this plan if any are wrong:

- `lines_of`, `place`, `_md` and `whole_text` in `harness/memo_pipeline.py`.
- `quotes()` and `ranker()` in `harness/research.py`.
- `_match` and `render` in `harness/chains.py`.
- `Doc`, `Doc.from_matter`, `clean_law` and `canonical` in `harness/run_branches.py`.
- `join_corpus` in `harness/matters.py`.
- `source()`, `item_detail()`, `matter_snapshot()`, `_matter_docs` and the path splitting in `app/server.py`.
- `start()` and `documents_answer()` in `harness/chat.py`.
- `LISTS` and the shown-key regex in `eval/score_routed.py`.
- Tests that assert the old strings:
  - `tests/test_research.py` (`"[D1:9.1]"`, `"## Next closest"`).
  - `tests/test_chat.py` (`"[52.204-25]"`).
  - `app/web/tests/hash-route.test.mjs` (`deepEqual` on `parseHash()`).
  - Any other test that searches for `[key]`: `grep -rn '\[D[0-9]' tests app/web/tests`.

## Design

### 1. One list

In `research.quotes()`, replace the two lists with one, `## Related Provisions`. Drop "Name one in a follow-up to get its text."

- **Order:** law the map links to the question's documents, then the next closest sections, then rules from the same part of the law.
- **Each section once:** dedupe on the canonical base key (`key~2` folds into `key`), and leave out any section already quoted in the memo.
- **Cap:** show at most 12. The rest are not listed.

Row format in `memo.md` (invented example):

    - Requires accurate itemized wage statements. [Example_Code.txt, Section 226, lines 12–47](#src=D3%3A%C2%A7226&lines=12-47)

### 2. The one-line summary

New function in `harness/chains.py`:

    about(doc, node, question: str = "", sel: dict | None = None) -> str

First, canonicalise `node` with `doc.canonical(node)` and drop its `~N` suffix, so a continuation part gets the same summary as its section. Then the first match wins:

1. The map's summary of the located entry whose rule is this section (`rule.summary`).
2. The map's effect for a modifier or chain step that points at this section.
3. The section's own first sentence (rules below), in quotation marks because it is the document's wording.
4. Otherwise no summary: the row is only the citation.

**Where 1 and 2 come from.** Only `doc.located` and `doc.map_chains`, so they exist only for client matters. Public authorities always use 3 or 4. `about()` does not read `ranker(doc).located` for them.

**Whole-file nodes.** For 1 and 2, only text attached to a specific section counts.
- A whole-file node is a client-matter root key: `doc.ruleset == "contract"` and `":" not in base_key`. Public keys are never whole-file nodes.
- When several entries, modifiers or steps point at the same node (whole file or not), rank them by `chains._match(doc, rows, question, sel or {})` and take the best. Ties go by map order.
- For a whole-file node, fall through to 3 when no entry scores above zero.

**First sentence (source 3):**
- Take the section's text from the stored lines, joining all `~N` parts as `whole_text()` does.
- Drop any `=== Document N (...) ===` line, run `rb.clean_law()` to remove public-law running headers, then drop the leading section number and heading line.
- Break at the first `.`, `;` or `:` followed by a space and a capital letter, or by the end of the text.
- Don't break after common abbreviations: `Sec.`, `No.`, `Inc.`, `Co.`, `U.S.C.`, `C.F.R.`, `e.g.`, `i.e.`, `v.`, `et seq.` and single capital letters. Keep this list in one constant.
- If the sentence is longer than 160 characters, cut at the last space before 160 and put `…` inside the closing quotation mark.
- If what remains is empty or under 3 words, use source 4.

**Every summary:**
- Collapse whitespace.
- Escape it with a new `mp.md_inline(s)`. This escapes `\`, `` ` ``, `*`, `_`, `[`, `]`, `<`, `>`, `|`, and `#` at the start of a line.
- `_md` stays as it is, for table cells.
- Add quotation marks after escaping.

### 3. The link

**The helper.** New `memo_pipeline.cite(doc, node, quote="") -> str` builds `[<file>, <section label>, lines <a>–<b>](#src=<key>&lines=<a>-<b>)`.
- The key is URL-encoded with `urllib.parse.quote(key, safe="")`.
- In the label, `\`, `[` and `]` are escaped.
- For a quote, the lines are the quoted passage's own, not the whole section's. This includes "Related Passages", which today shows the range of the whole file or section. An excerpt with "…" cites the first to the last quoted line. A provision marked "Quoted above" still gets its own link.
- Lines come from `lines_of`. A single line is written `line 12`, with `lines=12-12` in the address.
- When those lines hold other words too (a line of a statute can be a whole paragraph), the address also gets `&cols=<c>-<d>`: where the quote starts in its first line and ends in its last, in JavaScript characters. Only the quoted words are then highlighted.
- The address holds the key and lines counted inside the file, never a file path.

**Places that switch to `cite()`.** The `[key]` buttons stop being printed here:
- `research.quotes()`: quoted passages and `## Related Provisions`.
- `chains.render()`: every governing provision.
- `memo_pipeline.place()`: returns `cite()` output instead of "… · [key]".
- The model route in `memo_pipeline`: `## Nearby rules the local model did not mark` and `## Other sections marked relevant` merge into `## Related Provisions`, with the same row format and without "Name one in a follow-up…".
- `memo_pipeline.supplement()`.

**Places kept as they are.** These are compact formats, and scoring also parses them. They keep their `[key]` buttons, which keep working:
- The listing table's `Ref` column.
- `## Open pointers`.
- `## Sections read and judged not relevant`.
- `chat.documents_answer()`.

**Old memos** are not rewritten. Their `[key]` buttons keep working and open the same view at the section's first line.

### 4. Serving a document in windows

New read-only route in `app/server.py`:

    GET /api/document/<handle>/<key>?from=<line>&count=<n>

`/api/source` stays as it is, for demo mode and existing callers.

**Path and lookup**
- Split the path on `/` first, then `unquote` each segment, so a key containing an encoded `/` survives.
- Check `<handle>` exactly as `source()` does.
- Look up `<key>` the same way `source()` does: canonical key, with `~N` accepted.
- For a client matter, `D3:§226` means document 3. A public authority has only one document.

**Response**

    {key, title, section_label, first, last, total, section: [a, b], map_hash, lines: string[]}

- `lines` holds the stored text unchanged, one string per line, from `first` to `last`. Numbering starts at 1, includes both ends, and matches `lines_of`. `total` is the file's line count.
- For a client matter, lines are numbered inside the file. The `=== Document N ===` header and the blank and trailing lines added by `join_corpus()` belong to no file and are never returned.
- `section: [a, b]` spans the section and all its `~N` parts.
- `title` is the file name for a client file and the authority's title for a public document.
- `section_label` is the section's heading as `place()` shows it, and empty for a whole-file node. The raw header line is never returned.
- `map_hash` is the matter's hash, and `null` for public documents.

**Parameters**
- `from` and `count` must be integers, otherwise 400.
- `count` defaults to 400. `count < 1` gives 400. Values above 1,000 are cut to 1,000.
- `from` below 1 is clamped to 1. `from` above `total` is clamped to the last full window.
- Without `from`, the window starts 40 lines before `section[0]`, clamped.

**Errors**
- An unknown key gives 404 `{"error": "not_found"}`.
- A matter that is missing, being mapped, needing a re-map or damaged gives the same status and body as `/api/source` today (404, 409 or 422).

**Doc changes**
- `rb.Doc` gains `map_hash`: set by `from_matter`, `None` for public documents.
- It also gains a table of line offsets per file, built once when the Doc loads (in `from_matter` and the public loader). Requests then don't rescan the text, and nothing is built lazily while `ThreadingHTTPServer` threads are running.
- Docs are read-only after loading.
- The route never returns a line from another document in the matter.

### 5. Showing it

**Address (`lib/hash-route.ts`)**
- One pure parser, `parseSrcLink(s)`, shared with `LegalMarkdown.tsx`, reads `src=<key>&lines=<a>-<b>`.
- `HashState` gains an optional `lines?: [number, number]`. It is left out when absent, like `matter?` and `overrides?`, so the existing `deepEqual` tests still pass.
- `lines` is kept only if `src` is present and both numbers are integers with `1 <= a <= b`. Otherwise it is ignored.
- `lines=12` alone is accepted as `[12, 12]`. The writer always emits `a-b`.

**Citation buttons (`lib/citations.tsx`)**
- `enhanceChildrenWithCitations` also skips `a` elements and the custom link component, and never recurses into link children. So no button ends up nested inside a link.

**Link renderer (`LegalMarkdown.tsx`)**
- Add an `a` renderer. An `href` starting `#src=` (checked after `rehype-sanitize`, whose default rules keep `#` links) becomes an `<a>`. Its `onClick` calls `e.preventDefault()` and then `onOpenSource(key, lines)`.
- This stops the raw href from overwriting the `#item=…` route. The app then writes `src` and `lines` to the address in its usual way.
- Other links behave as now.

**Wiring**
- `onOpenSource(key, lines?, mapHash?)` and a `sourceLines` state are passed through `App.tsx`, `ChatThread.tsx`, `InspectorPanel.tsx` and `LegalMarkdown.tsx`.
- `ChatThread.tsx` binds `mapHash`: the chat's for the first memo, the follow-up's own for each follow-up. When the page is loaded straight from its address, the chat's is used.
- A click counter goes up on every click, so clicking the same citation again scrolls again.

**Source view (`InspectorPanel.tsx`)**
- **Loading and highlight.** Outside demo mode, use `/api/document` and show the window with a line-number gutter.
  - Only the quoted lines are highlighted. The text above and below them is shown plain.
  - Highlight the cited lines with a background and a left border bar, and put `aria-current` on the first cited line, so colour isn't the only signal.
  - Once loaded, scroll the first cited line to the middle, so the text before and after the quote is in view. When the cited lines are taller than the panel, scroll their first line near the top with a few lines above it.
- **Scrolling.** The document view gets its own `overflow-y-auto` container with a ref, instead of `ScrollArea`, which exposes no ref to its viewport.
  - "Show earlier lines" adds a window above. A `useLayoutEffect` then adds the height change to `scrollTop`, so what is on screen doesn't move.
  - "Show later lines" adds a window below.
- **Same-file clicks.** Loaded lines are kept by `(item.doc, fileId)`. `fileId` is the `D3` prefix for a client matter and the document for a public one. A citation in the same file scrolls if its lines are already loaded, and otherwise loads a new window around them.
- **Header.** It shows file name, section and lines. When a click only scrolls inside loaded lines, the header shows the new key and lines, never the previous section's name. Its Copy button copies the text of the cited lines (the section's lines when none were cited), not the whole window.
- **Errors.** `fetchDocument` puts the status and the server's error on what it throws. "Provision not found" shows only for a 404 whose error is `not_found`. Everything else, including a deleted matter or a public text that is not extracted (both also 404), shows the server's own message.
- **Focus.** On opening, focus moves to the source heading (`tabIndex={-1}`). The close button and `Escape` both clear `src` and `lines` from the address and return focus to the link that opened the panel.

### 6. When the matter has changed since the memo

A memo's line numbers are wrong once documents are added or changed and the matter is mapped again.

**Storage**
- `matter_snapshot()` (`app/server.py`) includes the matter's `map_hash`, and `chat.start()` writes it to `question.json`.
- Each follow-up entry also stores the `map_hash` current when it was written, because a follow-up can come after a re-map.

**Exposure**
- `item_detail()` returns `map_hash` for the chat and for each follow-up.
- `ItemDetail` in `lib/types.ts` gains `map_hash?: string`, and so do the follow-up entries.

**The check** runs only when the item is a client matter (`isMatterDoc(item.doc)`) and the click carried `lines`. The stored hash to compare is the follow-up's if the link was in a follow-up, otherwise the chat's.
- If the stored hash is present and equals the response's `map_hash`, use the lines.
- If the stored hash differs, or is absent, ignore the lines and open at `section[0]`. When `section[0]` is outside the window already returned, fetch once more without `from`. Show "This matter has changed since this memo was written." (Absent can only happen for a client-matter chat from before this change that somehow has `#src=` lines.)

**It never runs for** public authorities, legacy `[key]` clicks without lines, or recorded evaluation runs (no `lines` links are opened there).

If the key no longer exists, the 404 shows "Provision not found".

### 7. Other places that read memos

- **`lib/copyText.ts`.** Turn `[text](#src=...)` into plain `text`. Use an escape-aware pattern, `\[((?:\\.|[^\]\\])*)\]\(#src=[^)\s]+\)`, then unescape `\[`, `\]` and `\\` in `text`. The "Copy memo" button in `InspectorPanel.tsx` uses the same function.
- **`eval/score_routed.py`.**
  - Add `Related Provisions` (and the merged model-route heading) to `LISTS`, so the new list is left out of "shown" as the old lists were.
  - Collect shown keys from `[...](#src=<key>…)` links first, URL-unquoting the key. Then collect legacy `[key]` not followed by `(`. Text inside link labels is then never read as a key.
  - Old and new memos with the same content score the same.
- **`eval/compare_research.py`** doesn't read memos and is not changed.
- **Demo mode** has no document text, only `demo/sources.json`. There the link opens the single section through `/api/source` as today, with no line numbers or highlight.

## Tests

Made-up documents only. Commands:

    python -m unittest discover -s tests
    node --test app/web/tests/*.test.mjs
    pnpm --dir app/web typecheck && pnpm --dir app/web build

**Python**

- `about()`:
  - Each of the four sources, in order.
  - A whole-file client node with two unrelated entries: the best `_match` wins, and with no match it falls to source 3.
  - A public section never reads map sources.
  - A `~2` node.
  - First-sentence cutting around `Sec.`, `U.S.C.` and `No.`.
  - Running headers and `=== Document ===` lines don't leak into the summary.
  - Markdown characters are escaped.
  - The 160-character cut with `…`.
- `cite()`: keys with `§`, spaces, dots and `/`; file names with brackets and parentheses; the address decodes back to the key; the single-line form.
- `## Related Provisions`: order, `~2` parts deduped, quoted sections left out, the cap at 12, and the old headings and "Name one in a follow-up" gone.
- Every quote in a memo has exactly one linked citation next to it, in each section that quotes and in follow-ups.
- Every cited line range, read back through the new route, contains the quoted words. Test a one-document matter, a many-document matter and a public document.
- The route:
  - First and last window, `from` clamping and the 1,000 cap.
  - `count < 1` and non-integers give 400; an unknown key gives 404.
  - A disallowed handle, and a matter needing a re-map (409) or damaged (422), give what `/api/source` gives.
  - A multi-part section's `section` span.
  - Separator lines are never returned, and no other document's lines are ever returned.
  - `map_hash` is null for public documents.
  - A key containing an encoded `/`.
- `score_routed.py`: the same memo in old and new form gets the same score; `Related Provisions` is excluded; numbers in link labels are not read as keys.
- Update `tests/test_research.py`, and `tests/test_chat.py` if it asserts `supplement()` output, to the new form.
- `map_hash` is written to `question.json` and to follow-ups, and `item_detail()` returns it.

**Front end (`node --test`)**

Node cannot load `.tsx` files or the `@/` paths by itself. Keep `parseSrcLink`, copy text, citation skipping and the changed-matter check in plain `.ts` files and test those directly. For the one rendered test, bundle `LegalMarkdown.tsx` with the already installed Vite and render it with `react-dom/server`.

- `hash-route`: round trip with and without `lines`; malformed `lines` ignored; `lines` without `src` ignored; existing tests unchanged.
- `LegalMarkdown` with `rehype-sanitize` and `citations.tsx`: a `#src=` link survives sanitising, calls `onOpenSource` with the decoded key and lines, and contains no nested button. A legacy `[key]` still becomes a button.
- `copyText`: links become text, including labels with escaped brackets.
- The changed-matter logic, as a pure function: hash equal, hash different, hash absent on a client chat, a public document, and a legacy click without lines.

**In a browser** (local server on 127.0.0.1)

- Click a row and a quote's citation in each part of the memo: the cited line is highlighted and visible, near the start, middle and end of a made-up 20,000-line document.
- Loading earlier or later lines keeps the view still.
- `Escape` and the close button return focus to the link.
- An old memo's `[key]` buttons still open.

## Order of work

0. Make the branch and do the step-0 checks.
1. `md_inline()`, `cite()`, `about()`, the single list and the other places that switch to `cite()`, `score_routed.py`, and their tests.
2. `Doc.map_hash`, line offsets, the document route, and its tests.
3. Address parser, `citations.tsx`, link renderer, the `onOpenSource` wiring, and the source panel.
4. `map_hash` storage and the changed-matter check, copy text, and the demo fallback.
5. Run all three test commands, rebuild `app/web/dist`, and check in a browser against the local server.
6. Only after step 5 passes on the branch, ask the owner before merging into `main`.

## Out of scope

- Showing the original PDF page or highlighting inside a PDF.
- Changing how sections are ranked.
- New calls to Savant or a re-map.
- Rewriting stored memos.
