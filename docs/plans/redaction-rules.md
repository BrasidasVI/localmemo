# Plan: better rules for what gets redacted in a client matter

## Context

LocalMemo redacts a client matter on the user's computer before anything is sent to Savant.

- `harness/name_classify.py` finds capitalised phrases (`candidates`) and the document's own defined terms (`defined_terms`, `kept_by_rule`). A small local model labels each phrase (`classify`).
- `harness/redact.py` turns the matter list and the model's identifiers into a name list (`Redactor`, `model_identifiers`). It replaces names and patterns with placeholders (`redact_spans`). `check()` is the gate before sending.
- `harness/matters.py` runs this for a matter (`redact_matter`, `gate`).

A trial on a real separation agreement found four problems:

1. Accented names are cut short.
2. Known names inside underscored or file strings are missed.
3. Many ordinary words are redacted.
4. One entity gets several placeholders.

This plan confirms the cause of each one with a failing test. It fixes them inside `harness/` and `tests/`, and keeps the send-time gate at least as strict as redaction. **When a rule and safety conflict, the plan redacts.**

Another session is building the review screen, a per-file "do not redact" toggle and a per-matter "never redact" list in another checkout. This plan does not build a user-editable list. Its only edit to `harness/matters.py` is one line, the `PIPELINE_VERSION` bump, so the two changes are unlikely to conflict.

All test data is synthetic, with invented names such as "Mireille Gölçük" and "Acme Robotics, Inc.".

**Status.** The first round (sections A–F) is implemented on the branch `redaction-rules`. The owner's second round (sections G–K, under "Follow-up") is what this revision plans. The first-round sections are kept as a record of what the branch already does, because G–K build on them.

## Rollout and branch (first round, done)

- All work goes on the non-production branch `redaction-rules`, created from `main` at d852830.
- Commits are only added. No rebase, no amend of pushed commits, no force-push and no other rewrite of published history.
- Commit order:
  1. Failing tests, marked `expectedFailure` so the suite still runs. Each is confirmed to fail for the stated cause.
  2. The fixes, one commit per design section (A–F). Each `expectedFailure` mark is removed as its test passes.
  3. The `PIPELINE_VERSION` bump.
- The branch is ready for review and merge to `main` only when:
  - the full suite (`.venv/bin/python -m unittest discover -s tests`) passes;
  - the synthetic-agreement before/after check (test 11 and its scratch script) has been run, with its numbers recorded in the report.
- Merging to `main` is the owner's decision. Nothing on this branch is used for a real matter before the merge.

## Step 0: check the repo before editing (first round, done)

1. **Branch and environment.**
   - `git status` and `git branch --show-current` confirm a clean tree on `redaction-rules`.
   - `git log -1` records the base commit.
   - `.venv/bin/python --version` confirms the repo's venv (3.12–3.14).
   - No venv or dependency changes. If the venv is missing or broken, stop and ask the owner.
2. **Read the files.**
   - Read `harness/name_classify.py`, `harness/redact.py` and `harness/matters.py` in full.
   - Confirm `PIPELINE_VERSION` is 2.
   - Confirm these shapes:
     - `Redactor.names`: 3-tuples;
     - `check()`: its length filter and how it uses the table;
     - `model_identifiers`: returns `list[tuple[str, str]]`, unpacked in `redact_matter`;
     - `kept_by_rule(phrase, defs) -> bool`: called once per phrase;
     - `MODEL_KIND`: maps model labels to the Redactor kinds PERSON, PARTY and PLACE.
3. **Find every caller.** `grep -rn` the whole repo for:
   - `Redactor`, `.names`, `names.local.json`, `from_saved`, `add_names`;
   - `model_identifiers`, `candidates`, `defined_terms`, `kept_by_rule`, `_CAP`, `_FUNCTION`, `MODEL_KIND`;
   - `check(`, `redact_spans`, `PIPELINE_VERSION`.

   Record each caller and the shape it relies on. Report, and do not change, any caller outside `harness/` and `tests/` that would break.
4. **Baseline.** Run the full suite and record the result. Report any failure that already exists; do not fix it silently.

## Confirmed causes (first round)

Each cause was reproduced on synthetic text at commit d852830 with the repo's Python 3.14 venv, and became a failing test before any code changed.

### 1. Accented names are cut short

- **Confirmed in `name_classify._CAP`.** It allows only `[A-Z][a-zA-Z'’-]`.
  - "Ángel", "Zoë", "Ødegaard" and "Jörg Müller-Öztürk" are never candidates.
  - "Mireille Gölçük" becomes "Mireille", and "O'Néill" becomes "O'N".
  - "Zoë D'Arcy-Ångström" becomes "D'Arcy-".
- **`defined_terms` has the same flaw.** It uses ASCII `[A-Z][A-Za-z -]`.
- **Not confirmed in `redact.py`.** A *known* accented name is already redacted, in any case, because Python's `re` is Unicode-aware for `str`.
- **New, related leaks.**
  - Text with decomposed accents (NFD) does not match the composed (NFC) name. It leaks, and `check()` passes it.
  - A name written with a straight apostrophe ("O'Néill") does not match the same name with a curly one ("O’Néill").

### 2. A known name inside an underscored string is missed

- **Confirmed.** The name boundary `(?<![\w-])…(?![\w-])` treats `_` and digits as word characters.
- **The gap between words.** The spaces inside a name do not match `_`, so known name "Acme Robotics" does not match:
  - `Acme_Robotics_Offer.docx`;
  - `2024Acme_Robotics`;
  - `Mireille_Gölçük_CV.pdf`.
- **`check()` has the same gap.**

### 3. Ordinary words are redacted

| Suspected cause | Confirmed? | Detail |
|---|---|---|
| Names from `add_names` are matched case-insensitively everywhere | Yes | "Employees" and "Commission" replace every "employees" and "a commission". |
| Defined terms did not stop "Parties" | Yes, three gaps | (a) A quote before `"Parties" means` defeats `^[A-Z]`. (b) Words before the quote in `(together, the "Parties")` defeat the bracket pattern. (c) `rstrip("s")` turns "Parties" into "Partie". |
| Sentence-initial ordinary words reach the model | Yes | "Employees must …", "Copies go …", "Internet use …" and "His duties …". |
| Generic places and time zones reach the model | Yes | "Pacific Time", "US & Canada". |
| "Redact only identifier labels" | Already true | Only PERSON, ORGANISATION and PLACE become names. An unreadable answer counts as PERSON. |

- **Leak in the other direction.** `("Acme")` made "Acme" a defined term that was never redacted.
- **Related.** `model_identifiers` split known names out of candidates with a raw substring test.

### 4. One entity gets several placeholders

- `_CAP` keeps a trailing `'s`, so "Mireille Dupont's" gets its own placeholder.
- The comma in "Acme Robotics, Inc." splits off "Inc" as a separate candidate.

## Design, first round (done)

These first-round sections are summaries. The full text that was countersigned is in commit 809950d.

### A. One name matcher shared by redaction and the gate (`redact.py`)

- `name_regex(alias)` builds a compiled, case-insensitive pattern for one name. It is anchored: no letter or combining mark may sit directly before or after the match.
- `name_matches(text, alias, mode)` yields the accepted match spans. `redact_spans` and `check()` both use it.
- **Normalisation.** Aliases and canonical keys are NFC, with `’` changed to `'`.
- **Edges.** Digits, `_`, `.`, `-`, `/`, `\` and apostrophes are separators.
- **Inside the name.** Whitespace matches `[\s_.\-]+`, and an apostrophe matches `['’]`.
- **Decomposed accents.** A character with an NFD form matches `(?:ch|nfd_ch)`. `check()` also tests the NFC form of the outgoing text.
- **Modes.**
  - `any_case`: every occurrence matches.
  - `capitalised`: an occurrence is accepted when one of these holds:
    - the alias starts with a non-letter;
    - the first matched letter is uppercase;
    - it sits in a file-like context.
- **Which mode a name gets** (owner, final):

  | Source of the name | Mode |
  |---|---|
  | Matter list | `any_case` |
  | Model-found PERSON, and an unreadable or unknown label | `any_case` |
  | ORGANISATION (kind PARTY) | `capitalised` |
  | PLACE | `capitalised` |

  If an alias has two modes, `any_case` wins.
- **Saved lists.** An optional fourth field holds the mode. Old 3-tuples load as `any_case`.
- **`check()`.**
  - Each name is checked with its own mode, with no length floor.
  - Table values are checked only for `PATTERNS` kinds, with the anchored edge rule and a short-value guard.
  - Every check also runs on the NFC text.

### B. Candidate finding (`name_classify.py`)

- `candidates(text, protected=None)` uses a Unicode word scanner.
- A possessive `'s` ends the phrase it belongs to.
- Connectors are one constant, `CONNECTORS`.
- A line break ends a phrase.
- A company suffix, after an optional comma, is joined to the phrase. A suffix on its own is never a candidate.
- `_FUNCTION` is phrase grammar only.

### C. Built-in keep-list (`harness/redaction_keep.py`)

- The named sets are `COMMON_WORDS`, `LEGAL_WORDS`, `TIME_ZONES`, `GENERIC_PLACES`, `PUBLIC_AGENCIES`, `CORPORATE_SUFFIXES` and `HONORIFICS`.
- `is_kept(phrase)` is a whole-phrase match. No given names are on the list, and matter-list names are always redacted.

### D. Filters in `model_identifiers`

1. Keep-list.
2. Sentence-start ordinary words, including dotted clause numbers.
3. Defined terms:
   - `defined_terms(text)` finds the document's defined terms;
   - `rule_kept_terms(defs, text)` decides which of them skip the model, using a whole-word lowercase use or the keep-list;
   - `kept_by_rule(phrase, defs)` keeps its signature.
4. Name tokens:
   - leading words of one or more names, or the surname of one or more PERSON names, are added as identifiers;
   - on a tie, the strictest kind is used (PERSON, then PARTY, then PLACE).

### E. One entity, one placeholder (`Redactor`)

- Possessive and company-suffix forms share the placeholder of their base name.
- A short name that matches exactly one entity shares its placeholder.
- An emitted placeholder never changes.

### F. Pipeline version

`PIPELINE_VERSION` went from 2 to 3.

### First-round tests

Tests 1–11 are in `tests/test_redaction_rules.py` and pass on the branch. Test 11, the synthetic 5-page agreement in `tests/fixtures/redaction_agreement.txt`, pins the "after" counts.

### First-round failure modes

1. **Lowercase organisation or place names in prose** are not redacted when only the model found them. The owner accepted this.
2. **Keep-list collisions.** A private name that is exactly a keep entry is not redacted unless it is on the matter list.
3. **Sentence-start rule.** A single-word name is dropped when it appears capitalised only at sentence starts and also appears lowercase elsewhere.
4. **Defined terms** whose lowercase form is used in prose are kept without asking the model.
5. **Joined phrases** can give one person two placeholders. *Resolved in G.*
6. **Short names** that already have an emitted placeholder, or that match two entities, keep their own placeholder. They are still redacted.
7. **Separator edges** cause some over-redaction. CamelCase joins were not matched. *Resolved in I.*
8. **Combining marks outside U+0300–U+036F** were not treated as letters. *Resolved in J.*
9. **Gate parity.** Redaction and the gate share `name_matches`.

## Follow-up: the owner's second round (2026-12-19)

After the report, the owner decided:

- **States are redacted by default**: states, provinces and territories, by name and by code. Countries stay kept.
- **Joined names must be fixed.** Placeholders are the keys the mapping agent indexes on, so one entity must have one placeholder.
- **Three items from the separate list are resolved here:**
  - names run together ("AcmeRobotics");
  - combining marks outside U+0300–U+036F;
  - non-English street addresses.

PERSON stays `any_case`, as decided earlier.

### Step 0 for the second round, and how it is rolled out

1. **Branch.**
   - Confirm a clean tree on `redaction-rules`, at or after 14d7edc.
   - `git log -1` records the base.
   - Run the full suite and record that it is green. Report any failure before starting.
2. **Callers.** `grep -rn` the repo for:
   - `name_regex`, `name_matches`;
   - `PATTERNS["ADDRESS"]` / `ADDRESS`;
   - `is_suffix`, `CORPORATE_SUFFIXES`, `TIME_ZONES`;
   - `MARKS`, `_MARKS`;
   - `_words`, `used_in_lowercase`, `ordinary_word`;
   - `CONNECTORS`;
   - the `len(...) < 3` filters in `candidates` and `model_identifiers`.

   Record each caller and what it relies on. In particular, `model_identifiers` and the pattern-value part of `check()` call `name_regex` directly and rely on its anchored edges. Section I keeps those edges.
3. **Commits.** Only added commits; no history is rewritten.
   - First, the failing tests (12–16), marked `expectedFailure`, each confirmed to fail on 14d7edc for the stated cause.
   - Then one commit per section, G to K, removing the marks as each test passes.
4. **Pipeline version.** `PIPELINE_VERSION` stays at 3. The branch has not merged, and no real matter has been mapped with it (Rollout). If Step 0 finds a local matter mapped with version 3 from this branch, report it to the owner and bump to 4 instead. That bump is still the only edit to `matters.py`.
5. **Ready for review** when the full suite passes and the fixture's before/after counts are recorded in the report.

### Confirmed before designing

Each item was reproduced on the branch at commit 14d7edc:

- **States.**
  - `rk.is_suffix` treats "CO" (Colorado), "SA" (South Australia) and "NV" (Nevada) as company suffixes, so `add_names` drops a model-found "SA" or "CO".
  - `TIME_ZONES` keeps "CT" (Connecticut) and "MT" (Montana).
  - `candidates` and `model_identifiers` drop every phrase shorter than 3 characters, so a two-letter code ("NY", "SA") never reaches the model.
  - A full state name is not kept, and a model-found "Delaware" is redacted.
- **Joined names.** In the fixture, "Ángel Ruiz of Bellweather & Strand LLP" is one name. Short-name linking (E) gives "Ángel Ruiz" the same placeholder, so the firm and the person become one entity. "State of Delaware" and "Delaware" get two placeholders.
- **Run-together names.**
  - "AcmeRobotics" and "MireilleDupont" are not matched.
  - In "AcmeOffer.docx", "Acme" is not matched, because a letter follows it.
- **Combining marks.**
  - `MARKS` covers only U+0300–U+036F. A mark outside it, such as U+1DC4 (combining macron-acute) or U+1AB0 (combining doubled circumflex accent), breaks a Latin word in `candidates`.
  - A Devanagari vowel sign (category Mc) or a Hebrew point (Mn) inside a matter-listed name breaks the edge test, so the name is cut or missed.
  - `_words` (`redact.py`), `used_in_lowercase` and `ordinary_word` (`name_classify.py`) use `\w` or letter classes without marks. Python's `\w` does not match combining marks.
- **Addresses.** `ADDRESS` needs ASCII `[A-Z][a-z]+` words and an English street type after the name. It misses all of these:
  - "8 Rue Émile Zola";
  - "12 rue de la Paix, 75002 Paris";
  - "12 rue d'Amsterdam";
  - "Calle Mayor 5";
  - "Via Roma 10";
  - "Hauptstraße 12";
  - "Königsallee 4".

### G. Joined names (`Redactor`)

A found name W is split when it is two names joined by a splitting connector, and one side is a name in its own right.

- **Splitting connectors.** `SPLIT_CONNECTORS = {"of", "and"}`, a new constant kept separate from `CONNECTORS`.
  - `&` never splits: "Bellweather & Strand LLP" is one firm.
  - Surname particles never split: `de`, `van`, `von`, `du`, `da`, `di`, `del`, `la`, `le`. So "Ludwig van Beethoven" and "Marie de Gaulle" stay whole.
  - `the` and `for` never split ("Save the Children").
- **How W is split.**
  - Split W's original string on whitespace into tokens, keeping punctuation inside the tokens ("&", "Robotics," and "Inc." survive).
  - A split point is a token that equals a splitting connector, ignoring case.
  - The two sides are the original substrings on either side of that token, trimmed. They are compared with other names through `_words`, but the text kept is the original substring, never one rebuilt from `_words`.
- **When W splits.** At least one side, compared by `_words`, equals another entity's name: a matter-list name, a model-found name, or a suffix-stripped base of either.
- **What W becomes.**
  - A side equal to an existing name *is* that name.
  - The other side becomes a new name. Its kind is PARTY if it has a company suffix; otherwise it takes W's kind.
  - A side on the keep-list, or a bare suffix, is dropped. For example, "State of Delaware", with "Delaware" found, leaves "State" in the text.
  - Splitting repeats on the new side ("A of B and C"), with each split point tried from left to right.
- **What never splits.**
  - Matter-list names: the user typed them as one entity.
  - A W whose placeholder was already emitted: text already redacted must stay consistent.
  - A W with no side that is a name elsewhere: a single occurrence of "Ángel Ruiz of Bellweather & Strand LLP" stays one placeholder, which is consistent.
- **Order.** Splitting runs before short-name linking, and linking never links across a splitting connector. "Ángel Ruiz" is never linked into "Ángel Ruiz of …".
- **Rebuild.** `add_names` now keeps the raw model-found pairs. It rebuilds the name list from:
  - the matter list;
  - names loaded by `from_saved`;
  - the found pairs.

  Splitting and linking are recomputed on each rebuild. An alias whose placeholder has been emitted is **pinned** to the canonical it was emitted under: `redact_spans` records `key(alias) -> (kind, canonical)` on each replacement. So arrival order across documents never changes an emitted placeholder.
- **Generic heads.** With splitting, "Bank of America" (with "America" found) becomes "Bank" plus "[PLACE_n]". On its own, "Bank" would become a capitalised-mode name. A small `GENERIC_ORG_HEADS` set on the keep-list keeps these heads: "Bank", "University", "College", "School", "Hospital", "Council", "City", "County", "Shire", "Province", "Republic", "Kingdom", "Ministry", "Office", "Institute", "Foundation", "Trust", "Society".
  - "Trust" and "Foundation" alone are not private.
  - "Carraway County" is never split, because it has no splitting connector.

### H. States redacted by default (`redaction_keep.py`, `name_classify.py`, `redact.py`)

- **New sets.**
  - `STATE_NAMES`: US (50 states and DC), Australia (8 states and territories) and Canada (13 provinces and territories).
  - `STATE_CODES`: their postal codes.

  Neither is ever kept. A test checks every keep set against both lists. Countries stay kept ("US & Canada", "Australia").
- **Time zones.** Remove "CT" and "MT", which are also state codes. Keep the unambiguous forms: "PT", "ET", "CST", "MST", "Central Time", "Mountain Time" and so on.
- **Bare suffixes.**
  - Dropped as bare-suffix phrases: Inc, Incorporated, LLC, L.L.C., Ltd, Limited, Pty Ltd, Pty Limited, Corp, Corporation, PLC, LLP and GmbH.
  - Not dropped, because they are also state or country codes or ordinary words: CO, SA, NV, AG, BV, LP, PC, AB, KK and Oy.
  - These two-letter forms still join a company phrase ("Acme Robotics, SA" stays one name) and are still stripped to make the base alias.
- **Two-letter codes reach the model.** The `len < 3` filters in `candidates` and `model_identifiers` gain one exception: an all-caps token in `STATE_CODES` becomes a single-token candidate when it is in an address context. That means either:
  - it directly follows a comma and a capitalised word on the same line ("Springfield, IL"); or
  - it is followed, on the same line, by a postcode (`[ \t]+\d{4,5}(?:-\d{4})?`), as in "NSW 2000" or "IL 62704".

  When a code is followed by a postcode, `_phrases()` ends the current phrase before the code, so "Sydney NSW 2000" yields "Sydney" and "NSW" as separate candidates (and "Darwin NT 0800" yields "Darwin" and "NT").

  A code is not a candidate on a line that is mostly uppercase, such as a heading or "IN WITNESS WHEREOF". A code inside an address is also redacted by K, whatever the model says.
- **Short all-caps names in `capitalised` mode (`name_matches`).** When the alias is all caps and has at most 3 letters ("IN", "ON", "CO", "NSW"), every matched letter must be uppercase, unless the match is in a file-like context. So:
  - a found "IN" does not redact "In this Agreement";
  - a found "ON" does not redact "On 1 January";
  - a found "CO" does not redact "Co-founder".

  `check()` uses the same rule through `name_matches`.
- **Other matching unchanged.** A model-found state is PLACE, so it uses `capitalised` mode: "Delaware" and "the State of Delaware" are redacted.

### I. Run-together names (`name_matches`)

`name_regex(alias)` is **unchanged**. It stays anchored, with whitespace matching `[\s_.\-]+`. It is still used directly by:

- `model_identifiers`, to find known names inside candidates, so "Mark" does not split "Landmark Properties";
- the pattern-value checks in `check()`.

The run-together rules apply only inside `name_matches`, which redaction and the name checks in `check()` share.

- **Core pattern.** A new private function, `_name_core(alias)`, builds an unanchored pattern, cached per alias.
  - Between the words of a multi-word alias, the separator may also be empty: `[\s_.\-]*`.
  - So "AcmeRobotics", "Acme_Robotics" and "acmerobotics" all match "Acme Robotics".
  - Apostrophes and NFD expansions work as in A.
- **Search loop.** `name_matches` calls `rx.search(text, pos)` in a loop. After a rejected match, `pos = m.start() + 1`; after an accepted match, `pos = m.end()`. So a rejected match never hides a valid match that overlaps it. This keeps CPython's literal-prefix optimisation, which a lookahead pattern would lose.
- **Edge check, in Python.** A character is treated as a combining mark when `unicodedata.category(ch)[0] == "M"`, because `str.isalpha()` is false for marks.
  - **After the match.** Let `n` be the next character.
    - If `n` is a combining mark, reject: the mark belongs to the match's last letter, so "Zoe" does not match NFD "Zoe\u0308".
    - If `n` is a letter, accept only at a case change: the last letter of the match (looking back past any marks at its end) is lowercase and `n` is uppercase ("AcmeOffer").
    - Otherwise accept.
  - **Before the match.** Let `p` be the previous character. If `p` is a combining mark, look back past all marks to the base character `b`; otherwise `b = p`.
    - If `b` is a letter, accept only when `b` is lowercase and the first matched letter is uppercase. So NFD "Cafe\u0301Acme" matches "Acme", because the base before the mark is "e".
    - If `p` was a mark on a base that is not a letter, reject.
    - Otherwise accept.
  - Mode checks (A, plus the short all-caps rule in H) then run on the accepted span.
- **Gate parity.** `check()` names go through the same `name_matches`, so the gate flags exactly these cases.
- **Over-redaction accepted.** A listed "Mark" inside "BookMark", or "Donald" inside "McDonald", is redacted. This is over-redaction, not a leak.

### J. Combining marks in every script

- **One shared set.** `name_classify.MARKS` becomes a character class built once at import from `unicodedata`: every code point in categories Mn, Mc and Me, compressed into ranges. This takes about 0.15 s, once per process.
  - `redact.py` imports it, replacing its own `_MARKS`.
  - Letters are `[^\W\d_]` plus this class, in both modules.
- **Every word helper uses it.** That covers:
  - the word scanner in `candidates`;
  - the anchored edges of `name_regex`;
  - `_words` in `redact.py`;
  - `used_in_lowercase` and `ordinary_word` in `name_classify.py`.

  So a word with a mark is one word everywhere: in comparisons, in sentence-start checks and in edges.
- **Not fixed: scripts without case.** Arabic, Hebrew, Devanagari, Chinese and Japanese have no capital letters, so `candidates` never flags names written in them. Only the matter list redacts such names. Finding them needs a different finder, such as a model pass over whole sentences, which is out of scope. The report says this plainly.

### K. International street addresses (`PATTERNS["ADDRESS"]`)

`ADDRESS` becomes an alternation, compiled with `re.X`. These rules apply to every form:

- **Spacing.** Words are separated by horizontal whitespace, `[ \t]+`, never by a line break.
- **Name words.** `NAME`: an uppercase letter (checked through the `CAPWORD` class below), then letters, marks, `'`, `’` and `-`. There is no `.` inside a name word, so a match never crosses a sentence end.
  - `CAPWORD` is built like `MARKS`: one class of every letter in Unicode categories Lu and Lt, built once at import.
- **Abbreviations.** A `.` is allowed only in an explicit street abbreviation (`St.`, `Av.`, `Bd.`, `Str.`).
- **Particles.** `PARTICLE` is a lowercase particle (`de`, `del`, `de la`, `du`, `des`, `la`, `le`, `les`, `da`, `di`, `della`, `dos`, `das`, `do`, `van`, `der`) or an elided `[dl]['’]` with either apostrophe ("d'Amsterdam", "l’Église").

The forms:

1. **English type after the name**, as today, but with Unicode `NAME` words: "8 Gölçük Street", "14 Ødegaard Road".
2. **Type before the name, after a house number** (French, Spanish, Italian, Portuguese, Dutch):

   ```
   \d+[A-Za-z]?(?:[ \t]?(?:bis|ter))?,?[ \t]+TYPE[ \t]+
   (?:PARTICLE[ \t]*)*NAME(?:[ \t]+(?:PARTICLE[ \t]*)*NAME){0,3}
   ```

   - TYPE is case-insensitive: rue, avenue, av., boulevard, bd, chemin, allée, impasse, place, quai, route, calle, avenida, paseo, camino, carrera, via, viale, piazza, corso, vicolo, largo, rua, travessa, praça, plaza, laan, straat.
   - Each name word after TYPE must start with an uppercase letter. So "10 place orders" does not match, and in "8 Rue Émile Zola is the office." the match stops at "Zola".
3. **Type before the name, number after** (Spanish, Italian, Portuguese, German written apart):

   ```
   TYPE_CAP[ \t]+(?:PARTICLE[ \t]*)*NAME(?:[ \t]+(?:PARTICLE[ \t]*)*NAME){0,3}
   ,?[ \t]*(?:n[º°o.][ \t]*)?\d+[A-Za-z]?
   ```

   - TYPE_CAP must be capitalised as written: Calle, Via, Rua, Avenida, Piazza, Plaza, Straße.
   - The name words must start with an uppercase letter, so "Via email on 5 May" does not match.
4. **German and Dutch compounds:**

   ```
   CAPWORD[MARKS]*(?:[^\W\d_][MARKS]*){2,}(?:straße|strasse|str\.|weg|gasse|platz|allee|damm|ufer|steig|straat|laan|gracht)
   [ \t]+\d+[A-Za-z]?
   ```

   - The word must start with an uppercase letter and have at least 3 letters before the suffix. Combining marks may follow any letter, so NFD spellings ("Ko\u0308nigsallee 4") match like NFC ones.
   - `ring` is not a suffix, so "During 2025", "covering 10", "expiring 31" and "requiring 30" do not match.
5. **Optional European postcode and city** after forms 2–4: `,?[ \t]*\d{4,5}[ \t]+NAME(?:[ \t]+NAME)?`.

`check()` runs `PATTERNS` too, so any address left in outgoing text blocks sending. A false match is safe: it is redacted, and it cannot block sending, because redaction replaces every match before the gate runs.

### Tests (added to `tests/test_redaction_rules.py`)

12. **States.**
    - No US, Australian or Canadian state, province or territory name or code is kept by any keep set.
    - Through `model_identifiers` with a fake model, "Springfield, IL 62704" and "Sydney NSW 2000" send "IL" and "NSW" to the model, and "Sydney" is sent as its own candidate, not as "Sydney NSW".
    - A model-found "SA", "CO", "NV", "CT" or "Delaware" is redacted, and `check()` flags any of them left in the text.
    - (guard) With "IN", "ON" and "CO" found as PLACE: "In this Agreement", "On 1 January" and "Co-founder" are not redacted, and `check()` does not flag them.
    - (guard) "IN WITNESS WHEREOF" on its own line does not make "IN" a candidate.
    - "Acme Robotics, SA" is still one entity.
13. **Joined names.**
    - In the fixture, "Ángel Ruiz" and "Bellweather & Strand LLP" get separate placeholders, and every mention of each uses that one placeholder.
    - "State of Delaware" becomes "State of [PLACE_n]", with Delaware's placeholder.
    - Two people joined by "and" split when either is found alone.
    - (guard) These do not split:
      - "Ludwig van Beethoven", with "Beethoven" found alone;
      - "Bellweather & Strand LLP", with "Bellweather" found alone;
      - "Save the Children".
    - A single occurrence with no side found alone stays whole.
    - A matter-list name is never split.
    - An already-emitted joined name stays whole.
    - "Bank of America", with "America" found: "Bank" is not redacted.
    - The fixture's pinned count stays at **10 distinct placeholders**: Acme, Mireille Gölçük, Zoë D'Arcy-Ångström, Jörg Müller-Öztürk, Ángel Ruiz, Bellweather & Strand LLP, Port Wenlow, Carraway County, Delaware, and Director of People. Splitting adds Ángel Ruiz as a separate entity, and merging "State of Delaware" into Delaware removes one. The test lists these entities and its comment matches.
14. **Run-together names.**
    - "AcmeRobotics", "acmerobotics.pdf", "OfferAcmeRobotics.docx" and "MireilleDupont" are redacted, and `check()` flags each of them when left.
    - NFD "Cafe\u0301AcmeRobotics" is redacted.
    - (guard) These are not matched: "Acmeville", "Annual", and "Zoe" in NFD "Zoe\u0308".
    - (guard) With "Mark" known, `model_identifiers` still sends "Landmark Properties" to the model whole. This checks that `name_regex` keeps its anchored edges.
15. **Combining marks.**
    - **Latin, via `candidates`.** A capitalised invented name containing U+1DC4 or U+1AB0 (both outside U+0300–U+036F) is one candidate, not cut. It is redacted whole, in NFC and NFD, and `_words` and `ordinary_word` treat it as one word.
    - **Devanagari and Hebrew, via the matter list and `check()`.** An invented matter-listed name with a Devanagari vowel sign, or one with a Hebrew point, is redacted whole. `check()` flags it if left. `candidates` is not expected to find these names (J).
16. **Addresses.**
    - Each example above is redacted whole, with no number, street word or postcode left: "8 Rue Émile Zola", "12 rue de la Paix, 75002 Paris", "12 rue d'Amsterdam", "Calle Mayor 5", "Via Roma 10", "Hauptstraße 12" and "Königsallee 4", and "Königsallee 4" in NFD.
    - (guard) In "8 Rue Émile Zola is the office.", only "8 Rue Émile Zola" is matched.
    - (guard) In "8 Rue Émile Zola. Notices go …", the match stops before the period.
    - (guard) None of these are addresses: "Via email on 5 May", "via email", "During 2025", "covering 10 days", "10 place orders", "Calle" alone in prose, and "Street" alone.
    - (guard) An address split across two lines is not joined into one match.

The full suite (`.venv/bin/python -m unittest discover -s tests`) must pass.

### Failure modes added

- **Splitting.**
  - A joined phrase that really is one entity ("Bank of America", "Smith and Sons Pty Ltd") is split when one side is found alone. The other side gets its own placeholder, and a generic head word stays visible. No name leaks.
  - Phrases joined by `&`, `the`, `for` or a surname particle are never split. Two names joined that way (for example "Ruiz & Dupont") keep one placeholder for the pair. Each name found alone elsewhere gets its own placeholder.
- **Two-letter codes.**
  - A code used outside an address context ("ships to NY") is not sent to the model.
  - Once a code is found, every all-caps use of it is redacted, including in headings ("IN WITNESS" becomes "[PLACE_n] WITNESS"). This is over-redaction, not a leak.
- **Case changes inside words.** camelCase matching over-redacts names inside product words ("BookMark").
- **Caseless scripts** are not found by `candidates` (J). Only the matter list protects them.
- **Addresses not covered:**
  - Japanese, Chinese and Korean address order;
  - PO boxes;
  - street names without a type word;
  - a street name that starts with a lowercase word other than a listed particle;
  - addresses split across lines.

  The model and the matter list still catch named places.

## Out of scope

- The user-editable "never redact" list, the review screen and per-file toggles: the other session's work.
- Changing the local model, its prompt or the default for an unreadable answer (PERSON).
- Other `PATTERNS` regexes (phones, account numbers) for other countries.
- Merging one entity found under two kinds (PERSON in one file, PARTY in another).
- Any dependency change, and any edit to `matters.py` beyond `PIPELINE_VERSION`.
- Merging to `main`: the owner's decision after review.
