# Plan: Override Explorer for every mapped matter

## Context

Savant maps each large document once. The map (`entries[].modifiers[]`) lists, for every rule, the other provisions that change it. A modifier is `silent` when the text that makes the change does not name the rule it changes. A keyword or cross-reference search cannot follow those links, and they are the evidence that the project needs one large context.

Today that evidence is only in JSON: `maps/{far,corporations_act,caa2021}.json` (989 entries, 2,323 modifiers, 1,597 silent) and, for each mapped client matter, `matters/<id>/map.json`. Nothing in the UI shows it.

The owner approved a card-list mockup (canvas "Override Explorer mockups", screen A) and made these decisions, which are final:

- **Layout.** A list of cards. Each card reads: affected provision, then the kind of change, then the overriding provision.
- **Where it is available.** Any matter that has a map: the three public authorities and every mapped client matter. It is not a global page over the public maps only.
- **Kind groups:**
  - Overrides: `override`, `exception`, `exclusion`, `alternative`
  - Limits: `limit`, `condition`, `requirement`, `prohibition`, `scope`
  - Delays and extensions: `extension`, `phase_in`
  - Other: everything else, including any kind Savant invents later
- **No distance.** The distance between the two provisions is not shown. The user needs to know where to find each quote, so they can check both the original law and the override against the source themselves.

**Rollout.**
- Local changes in the owner's working tree. No commit or push unless the owner asks.
- No new Python or npm dependencies.
- `app/server.py` stays standard-library only and binds 127.0.0.1 only. The Host and Origin guards cover the new routes because they sit under `/api`.

**Privacy.**
- A client matter's `map.json` holds restored (real) names. The new routes read it and the matter's local text files, and serve them only to the local page.
- Nothing is sent anywhere and no network call is added.
- No log line and no error message contains quote text, summary text or entry ids from a client map.

## Facts about the code this plan relies on (verify first)

1. **Public map shape.** `maps/<doc>.json` has `entries[]`. Each entry is `{id, topic, keywords, rule{ref, summary, quote, offset, verified}, modifiers[{ref, kind, effect, silent, quote, offset, verified}]}`. The file also has `outline[]`, `global_rules`, `groups`, `stats`, `title`, `built_utc` and `model`.
   - `harness/build_map.py` (`QuoteLocator`) set `offset` and `verified` for the public maps.
   - 37, 33 and 81 modifiers or rules (Corporations Act, FAR, CAA 2021) have `offset: null`.
   - `build_map.py` already deduplicates public entry ids.
2. **`outline[]` is not a reliable locator.** Its titles omit the "Division E", "Part 12" and "Chapter 2D" prefixes. In `caa2021.json`, items `division-a` to `division-p` hold table-of-contents offsets (885 to 5574), not body offsets. The plan does not use `outline[]` for locations.
3. **Section index.** `maps/<doc>.index-thes.json` is committed and `app/server.py` (around line 92) already reads it without needing `documents/.extracted`.
   - Its `nodes[]` carry a character span `chars: [start, end]` in the same offset space as the map, plus structural fields (`ctx`, and `division`/`title`/`part` or their equivalents per document).
   - In CAA 2021, `division == "0"` marks Act-level front sections.
   - **Record the exact field names when verifying.** The `where` formatter is written against them.
4. **Extracted text is not in a fresh clone.** Public offsets index into `documents/.extracted/<doc>.txt`. That folder is git-ignored, so a fresh clone has the maps but not the text.
5. **Client `map.json`.** `run_send` in `harness/matters.py` writes it after `restore_tree`. It is Savant's parsed output restored to real names.
   - It carries no `offset`, no `verified`, no top-level `title` or `built_utc`, and may carry `model`.
   - Entry ids are not sanitised or deduplicated: they may be missing, repeated, or contain spaces, slashes or restored client text.
   - The text to check it against is `matters/<id>/text/<fid>.txt`, one file per case file, in `m["files"]` order.
6. **Stale maps.** Changing a matter's files or redaction list sets `needs_remap` but leaves `map.json` on disk. The map is current only when `map_status == "mapped"`. `matters.to_wire` (around lines 221–234) has no field saying whether `map.json` exists.
7. **Quote locating.** `build_map.QuoteLocator(text)` normalises whitespace, typography and line-break hyphens through `normalize_with_map`. `find_all` and `locate` return start offsets only.
   - The locator keeps the normalised-to-original index map (`locator.index` or the equivalent returned by `normalize_with_map`).
   - The end offset can therefore be computed as `index[pos + len(norm_quote) - 1] + 1`.
8. **Ids.** Public authority matter ids equal their doc ids (`far`, `corporations_act`, `caa2021`) and carry `docId`. Client matter ids match `m-[0-9a-f]{12}`.
9. **Frontend and server structure.**
   - `MatterDetailView.tsx` (around line 375) renders `MapPanel` only when `isPrivate && matter.files.length > 0`.
   - `App.tsx` (around lines 545–559) renders `<MatterDetailView>` without a `key`.
   - `useMattersStore.refresh()` in `app/web/src/lib/matters.ts` (around lines 237–240) invalidates only `["matters"]`.
   - `app/server.py` runs `ThreadingHTTPServer`.
   - `matters.delete` (around lines 284–292) removes the matter folder. It is called from `app/server.py` `_delete_matter`.

If any of these is false in the working tree, stop and report. Do not adapt silently.

## Design

### Backend: `harness/explorer.py` (new, stdlib only)

One module, with no server code in it. It imports `build_map` (for `QuoteLocator` and `normalize_with_map`) and `matters` (for folder paths and `load`). `matters` does not import `explorer`.

#### Kinds and flags

- `GROUPS` maps each kind to a group: `override`, `limit`, `delay` or `other`.
- A missing, `null`, non-string or unknown kind is `other`.
- A missing `silent` is `false`.

#### `load(source_id)`

Returns the normalised explorer data for a public doc id or a matter id, or raises `ExplorerError(status, message)`.

**Id validation comes first, before any file is touched.**
- `source_id` must be in `DOC_IDS`, or match `^m-[0-9a-f]{12}$`.
- Anything else returns 404, including ids containing `..` or `/`.
- File paths are built from the whitelist or from the matter folder helper, never from the raw request.

**Public ids.**
- Read `maps/<id>.json` and, if present, `maps/<id>.index-thes.json`.

**Client ids.**

| Situation | Result |
|---|---|
| Matter folder or record missing | 404 |
| No `map.json` | 409 `{"error": "not mapped"}` |
| `map.json` present but `map_status != "mapped"` | The data, with `stale: true` |

**Size and parse errors (these never return a 500).**

| Situation | Result |
|---|---|
| Client `map.json` larger than 50 MB | 413 |
| Invalid JSON, or the top level is not a dict | 422 `{"error": "map file is unreadable"}` |
| `entries` missing or not a list | 422 `{"error": "map file is unreadable"}` |

**Defensive entry handling.**
- Non-dict entries are skipped and counted in `stats.skipped`.
- A missing or non-dict `rule` gives an empty rule side (`ref: null`, `quote: null`, `verified: false`).
- Non-list `modifiers` is treated as `[]`. Non-dict modifiers are skipped and counted.
- A `text/<fid>.txt` that is missing or unreadable (for example on a stale matter) is treated as absent. Quotes are then searched in the remaining files, and quotes found nowhere are unverified. It does not raise.

#### Normalised shape

```
{sourceId, title, builtAt, model, stale,
 stats: {entries, modifiers, silent, verifiedPairs, skipped,
         byGroup: {override, limit, delay, other}},
 pairs: [Pair]}            # pre-sorted in document order

Pair = {id, order, entryId, topic, keywords, kind, group, silent, verified,
        rule: Side, mod: Side}
Side = {ref, quote, text, verified, where, locatable, matches}
       # text = rule.summary or modifier.effect
Where = {label, ref, file, line}
       # public: label + ref; client: file + line
```

**Top-level fields.**
- **Public:** `title`, `builtAt` and `model` come from the map's `title`, `built_utc` and `model`.
- **Client:** `title` is `m["name"]`, `builtAt` is `m.get("mapped_at")`, and `model` is `map_data.get("model")`. Any of them may be `null`.

**`pair.id`** is index-based: `"<entryIndex>:<modifierIndex>"`, where both are positions in the raw map file. It is unique by construction and stable for a given map file, whatever the entry ids contain. The raw entry id is carried only as `entryId`, for display.

**`order`** is the pair's position in the returned list. The backend sorts pairs by the affected provision's position:
1. Public: the rule offset. Client: the rule's matched file index, then its start offset.
2. Pairs with an unknown position go last.
3. Ties are broken by `(entryIndex, modifierIndex)`.

**`kind`** is the raw kind string, or `null`. **`group`** is derived from it.

**`verified`:**
- **Side:** public uses the stored flag. Client is `true` if the quote was found in a current local file.
- **Pair:** `rule.verified && mod.verified`.
- `stats.verifiedPairs` counts verified pairs, and the "Quotes found only" filter uses the same definition.
- A missing `rule.quote` or `mod.quote` keeps the pair, with that side unverified.

**`where`, public maps.**
- Bisect the index `nodes[]` on `chars[0]` and take the node with the greatest `start <= offset` whose span contains the offset.
- Format `label` from the node's structural fields as the readable path, for example:
  - "Division E · Title VII"
  - "Part 12 · Subpart 12.3"
  - "Chapter 2D · Part 2D.1"
- CAA 2021 `division == "0"` is labelled "Act (front sections)".
- Include the page number if the node carries one.
- `ref` is the provision ref from the map.
- If the offset is `null`, there is no index file, or no node contains the offset: `where` is `{label: null, ref}`. `locatable` is true only when the offset is non-null.
- `outline[]` is not used, because of fact 2.

**`where`, client maps.**
- Locate the quote with `QuoteLocator.find_all` over each file's text, in `m["files"]` order.
- The first match wins. `matches` is the total count across all files.
- `where` is `{file: <case file display name>, line: <1-based line of the match start>}`.
- No match gives `verified: false`, `where: null` and `matches: 0`.
- Matched spans `(file_id, start, end)` are kept in the internal cache entry, not in the payload, so `context()` can slice directly without normalising the file again.

**Size limit in the list.** A quote, summary or effect longer than 2,000 characters is cut with an ellipsis in the list payload. The full quote is available through `context`.

#### `context(source_id, pair_id, side)`

Returns the source text around one quote, for "Show in source".

**Validation.**
- `side` must be `rule` or `mod`, and `pair_id` must match `^\d+:\d+$`. Otherwise 400.
- A well-formed `pair_id` that does not exist in the loaded data is 404.
- An unknown `source_id` is 404, as in `load`.

**Response.**
- Found: `{available: true, text, start, startLine, matchStart, matchEnd, where}`.
  - `text` is about 1,500 characters either side of the match, snapped outward to line boundaries and clamped at both ends of the file.
  - `start` is the absolute character offset of `text` in the file, and `startLine` is its 1-based line.
  - `matchStart` and `matchEnd` are **relative to `text`**, so `text[matchStart:matchEnd]` is exactly the matched original text.
- Not found: `{available: false, reason}`, where `reason` is one of `"no_offset"`, `"source_missing"` or `"not_found"`. The quote is already on the card, so the page still works.

**Public maps.**
- If the side's `offset` is `null`, return `{available: false, reason: "no_offset"}` straight away.
- If `documents/.extracted/<id>.txt` is missing, return `reason: "source_missing"`.
- Otherwise read the file (cached) and search in the window `[offset - 5000, offset + 5000 + len(quote)]` with a `QuoteLocator` over that window.
- Of the `find_all` results, choose the one **closest to the stored offset**.
- `matchEnd` comes from the locator's index map, as in fact 7, not from `len(quote)`. That keeps the highlight right across stripped line-break hyphens, collapsed whitespace and curly quotes.

**Client maps.**
- Use the cached span from `load()`, re-running `load()` first if its fingerprint is out of date.
- Slice the file text around the span and return its file name and line.
- No span gives `reason: "not_found"`.

#### Cache (thread-safe, bounded)

- One `threading.Lock` guards all caches, because the server is a `ThreadingHTTPServer`.
- The map cache is a dict `source_id -> (fingerprint, entry)`.
  - Public fingerprint: the map's and index's `mtime_ns`.
  - Client fingerprint: `map.json`'s `mtime_ns` and size, the matter record's `mtime_ns` (so `map_status` changes count), and each `text/<fid>.txt`'s `mtime_ns` (or `None` if missing).
  - A new fingerprint replaces the old entry. Old snapshots are never kept beside new ones.
- Public entries (at most 3) are always kept.
- Client entries are held in a small LRU (cap 4, `OrderedDict`), so restored private maps do not pile up in RAM.
- The extracted-text cache is held per public doc, keyed by `mtime_ns`.
- `invalidate(source_id)` drops that id's entries. It runs:
  - automatically when `load` finds the matter folder or `map.json` gone (404 or 409);
  - from `app/server.py` `_delete_matter` after `matters.delete` succeeds.

### Server routes (`app/server.py`, GET only)

| Route | Returns |
|---|---|
| `GET /api/explorer/<source_id>` | `load(...)` |
| `GET /api/explorer/<source_id>/context?pair=<id>&side=rule\|mod` | `context(...)` |

- `ExplorerError` maps to JSON `{error}` with its status, like `MatterError`. The statuses used are 400, 404, 409, 413 and 422.
- Error messages are fixed strings and never include map content.
- `_delete_matter` calls `explorer.invalidate(mid)` after a successful delete.
- No POST, PATCH or DELETE. No new job, no Savant call, no Ollama call.

### `harness/matters.py` (one small change)

- `to_wire` gains `hasMap: bool`, which is `(_folder(m["id"]) / "map.json").is_file()`.
- Public authorities always report `hasMap: true`.
- Nothing else in `matters.py` changes.

### Frontend

**`app/web/src/lib/matters.ts`**
- Add `hasMap: boolean` to the `Matter` type.
- `useMattersStore.refresh()` also invalidates `["explorer"]`.

**`app/web/src/lib/explorer.ts`**
- Types matching the shape above.
- `useExplorer(matter, enabled)` uses TanStack Query.
  - Public ids: query key `["explorer", id]` with a long `staleTime`.
  - Client ids: query key `["explorer", id, matter.updatedAt, matter.mapStatus, matter.mappedAt]`, so an edit or re-map refetches.
- `fetchContext(sourceId, pairId, side)`.

**`app/web/src/components/OverrideExplorer.tsx`**

*Header.* Totals for entries, silent modifiers, and "quotes found in the source" (`verifiedPairs` over the pair total). It also shows the map's title, model and build time when known.

*Filters.*
- Group chips with counts. The counts reflect the other active filters (silent, quotes-found, search), so each chip shows how many cards selecting it would give.
- "Silent only" is **on by default** and shows the count it hides.
- "Quotes found only" (pair-verified) is **on by default** and shows the count it hides.
- Search covers provision refs, topic, effect or summary, and quote text.
- Sort: "Document order" (the default, the backend's `order`) or "Kind" (group, then raw kind, then `order`).

*Cards (the approved layout).*
- A topic row.
- The affected provision box.
- A kind pill (the raw kind and its group colour) with an arrow.
- The overriding provision box.
- A footer with both locations, a "Silent" tag and the verified tick:
  - public: "Division E · Title VII · `s 749`";
  - client: "supply_agreement.txt, line 212", plus "(+N more matches)" when `matches > 1`.
- **No distance.**

*Actions.*
- "View quotes" expands the card in place to both full quotes with their locations and a Copy button each.
- "Show in source" opens a dialog with the surrounding text and `text[matchStart:matchEnd]` highlighted. When context is unavailable it says why and leaves the quote visible:
  - `no_offset`: "This quote's position was not recorded in the map."
  - `source_missing`: "The source text is not on this machine; see README setup."
  - `not_found`: "The quote was not found in the current source text."

*List size.* 50 cards, then a "Show 50 more" button. The largest map, FAR, has about 1,000 pairs, so the page stays fast without virtualisation.

*Stale banner.* "This map is out of date: the files or the redaction list changed. Re-map to refresh it."

*Empty and error states.*
- No silent pairs.
- Nothing matches the filters (offers to clear them).
- Matter not mapped (409).
- Map file unreadable (422).
- Map too large (413).

**Entry points in `MatterDetailView.tsx`**
- A "Review overrides" button in the **header action bar, beside "New research in this matter"**, shown whenever `matter.hasMap` is true. That covers public authorities, mapped client matters, and stale client matters with a map on disk, including ones whose files were all removed and so have no `MapPanel`.
- The same button also appears inside `MapPanel` when `mapStatus === "mapped"`.
- Either button switches the matter page to the explorer view, which has a Back control. The view state is local: no new sidebar item and no hash route.

**`App.tsx`**
- Render `<MatterDetailView key={viewingMatter.id} …>`, so the explorer view state resets when the user switches matters.

Typecheck and build must stay clean. `app/web/dist` is rebuilt at the end.

### What this plan does not do

- It does not re-run Savant, re-verify public maps, or change any map or index file.
- It does not show distance, charts or a map strip.
- It does not edit a matter's redaction or approve anything. Apart from the read-only `hasMap` wire field, it only reads.
- It does not cover BACKEND_TODO sections 4 to 6.

## Tests

### `tests/test_explorer.py` (new)

Standard-library `unittest`. Fixtures are built in a temporary directory unless a test names a real map.

**Grouping.**
- Every listed kind maps to its group.
- An unknown, missing, `null` or non-string kind maps to `other`.
- A missing `silent` is false.
- The raw `kind` is kept on the pair.

**Public load (real maps).**
- The three maps give 989 entries, 2,323 pairs and 1,597 silent.
- Pair ids are unique and match `^\d+:\d+$`.
- Pairs are sorted by `order`, and null-position pairs come last.
- Null offsets give `where.label: None` and `locatable: False`, and do not raise.

**Where (public).**
- Real data: CAA 2021 `act-s3:0` (the Division E, sec. 749 provision, offset 799775) resolves to a label starting "Division E", not "Division P".
- A FAR and a Corporations Act sample resolve to labels with their Part or Chapter prefixes.
- A CAA 2021 `division == "0"` node is labelled "Act (front sections)".
- Synthetic index: an offset before the first node, or outside every span, gives `label: None` and keeps `ref`.
- With no index file, the label is `None` and nothing is mislabelled.

**Pair ids (client).**
- Entry ids that are missing, duplicated, or contain spaces, slashes or restored names give unique index-based pair ids.
- `context()` works for each of them.

**Client load.**
- A synthetic matter with two files and a restored `map.json`:
  - a quote is found in the right file and on the right line;
  - a quote in neither file gives `verified: False` and `matches: 0`;
  - a quote in both files gives `matches == 2` and the first file;
  - whitespace and curly-quote differences still match.
- Pair `verified` is `rule && mod`, and `stats.verifiedPairs` agrees.
- `title`, `builtAt` and `model` come from the matter record and the map.

**Stale and errors.**
- `map_status == "needs_remap"` with a map on disk returns `stale: True`.
- No `map.json` returns 409.
- An unknown matter or doc id returns 404.
- An id containing `..` or `/` is rejected before any file is opened (patch `open` or `Path.read_text` to assert this).

**Malformed input.**
- Invalid JSON, a non-dict top level, and non-list `entries` each give 422.
- Non-dict entries, a missing `rule`, non-list `modifiers` and non-dict modifiers are skipped or normalised, and `stats.skipped` counts them.
- A missing `text/<fid>.txt` on a stale matter leaves its quotes unverified and does not raise.
- No error message contains quote text.

**Context.**
- Public context with an extracted text file, and without one (`source_missing`).
- An offset of `null` gives `no_offset`.
- The window is clamped at both ends of the file and snaps to lines.
- A quote is found when the stored offset is shifted by 40 characters, and when it sits at the window's upper edge (checks the `+ len(quote)` extension).
- With two occurrences in the window, the one nearest the offset is chosen.
- `text[matchStart:matchEnd]` equals the original span across a hyphenated line break and curly quotes.
- A bad `side`, or a malformed `pair`, gives 400. A well-formed unknown `pair` gives 404.
- Client context returns the file name and line, and does not re-normalise the file (the locator is patched to count calls).

**Size and cache.**
- An oversized quote is cut in the list but whole in context.
- A map file over the cap gives 413.
- When the map file changes, the cache refreshes and replaces the old entry (one entry per id).
- A text-file or `map_status` change refreshes the client entry.
- The client LRU never holds more than 4 entries.
- `invalidate` and a deleted matter folder evict the entry.
- Concurrent `load` calls from several threads return consistent data.

### `tests/test_matters.py` additions

- `to_wire` reports `hasMap` true or false according to whether `map.json` is on disk, and true for public authorities.

### HTTP tests (`tests/test_matters.py` style)

- Both routes return JSON with the Host and Origin guards in force. A foreign Origin gets 403.
- POST to the explorer routes gives 405 or 404.
- Deleting a matter through the API evicts its explorer cache.
- An explorer call never invokes the Savant or names-model factories (the test factories raise if called).

### Frontend

- `pnpm typecheck` and `pnpm build` both pass.

### Manual check

Playwright on a throwaway port:
1. The public CAA 2021 explorer lists cards, and a Division E provision shows "Division E · …".
2. The silent filter changes the counts, and the chip counts follow the active toggles.
3. "View quotes" expands a card.
4. "Show in source" highlights the exact quote when `documents/.extracted/caa2021.txt` exists.
5. A synthetic mapped client matter (map written by hand, no Savant call) shows file and line locations.
6. Marking that matter `needs_remap` shows the stale banner.
7. Removing all its files still offers "Review overrides" from the header.
8. Switching to another matter in the sidebar returns to the normal matter view.

## Order of work

1. Verify the facts above in the working tree, and record the index node field names.
2. Write `harness/explorer.py` and `tests/test_explorer.py`.
3. Add `hasMap` to `matters.to_wire` and its test.
4. Add the server routes, the `invalidate` call in `_delete_matter`, and the HTTP tests.
5. Frontend: `lib/matters.ts` (`hasMap`, refresh invalidation), `lib/explorer.ts`, `OverrideExplorer.tsx`, the `MatterDetailView.tsx` entry points, and the `App.tsx` key. Then typecheck.
6. Docs: a `harness/README.md` row and an `app/README.md` section. Run the full test suite, build, and do the manual check.
