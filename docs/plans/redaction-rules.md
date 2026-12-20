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

## Rollout and branch

- All work goes on the non-production branch `redaction-rules`, created from the current `main` (d852830 at the time of the trial). If the branch already exists, work continues on it.
- Commits are only added. No rebase, no amend of pushed commits, no force-push and no other rewrite of published history.
- Commit order:
  1. Failing tests, marked `expectedFailure` so the suite still runs. Each is confirmed to fail for the stated cause.
  2. The fixes, one commit per design section (A–F). Each `expectedFailure` mark is removed as its test passes.
  3. The `PIPELINE_VERSION` bump.
- The branch is ready for review and merge to `main` only when:
  - the full suite (`.venv/bin/python -m unittest discover -s tests`) passes;
  - the synthetic-agreement before/after check (test 11 and its scratch script) has been run and its numbers recorded in the report.
- Merging to `main` is the owner's decision. Nothing on this branch is used for a real matter before the merge.

## Step 0: check the repo before editing

Before any code changes:

1. **Branch and environment.**
   - `git status` and `git branch --show-current` confirm a clean tree on `redaction-rules`.
   - `git log -1` records the base commit.
   - `.venv/bin/python --version` confirms the repo's venv (3.12–3.14).
   - No venv or dependency changes. If the venv is missing or broken, stop and ask the owner.
2. **Read the files.**
   - Read `harness/name_classify.py`, `harness/redact.py` and `harness/matters.py` in full.
   - Confirm the current value of `PIPELINE_VERSION` (expected 2).
   - Confirm these shapes:
     - `Redactor.names`: expected 3-tuples;
     - `check()`: its length filter and how it uses the table;
     - `model_identifiers`: expected to return `list[tuple[str, str]]`, unpacked in `redact_matter`;
     - `kept_by_rule`: expected `kept_by_rule(phrase, defs) -> bool`, called once per phrase;
     - `MODEL_KIND`: how model labels map to Redactor kinds (expected PERSON, PARTY, PLACE).
3. **Find every caller.** `grep -rn` the whole repo (harness, tests, scripts and any UI code in this checkout) for:
   - `Redactor`, `.names`, `names.local.json`, `from_saved`, `add_names`;
   - `model_identifiers`, `candidates`, `defined_terms`, `kept_by_rule`, `_CAP`, `_FUNCTION`, `MODEL_KIND`;
   - `check(`, `redact_spans`, `PIPELINE_VERSION`.

   Record each caller and the shape it relies on. Any caller outside `harness/` and `tests/` that would break is reported to the owner before editing, not changed.
4. **Baseline.** Run the full suite and record the result. If anything already fails, report it before starting. It is not fixed silently.

If any finding differs from what this plan assumes (a different tuple shape, an extra caller, a different version number), the plan is adjusted. The change is noted in the report before the code is edited.

## Confirmed causes

Each cause below was reproduced on synthetic text at commit d852830 with the repo's Python 3.14 venv. Each becomes a failing test before any code changes.

### 1. Accented names are cut short

- **Confirmed in `name_classify._CAP`.** It allows only `[A-Z][a-zA-Z'’-]`.
  - "Ángel", "Zoë", "Ødegaard" and "Jörg Müller-Öztürk" are never candidates.
  - "Mireille Gölçük" becomes "Mireille", and "O'Néill" becomes "O'N".
  - "Zoë D'Arcy-Ångström" becomes "D'Arcy-".
- **`defined_terms` has the same flaw.** It uses ASCII `[A-Z][A-Za-z -]`.
- **Not confirmed in `redact.py`.** Python's `re` is Unicode-aware for `str`, so a *known* accented name is already redacted. This holds in any case: "Mireille Gölçük" and "MIREILLE GÖLÇÜK" are both caught.
- **New, related leaks.**
  - Text whose accents are decomposed (NFD: "o" + U+0308, common in PDF extraction) does not match the composed (NFC) name. It leaks, and `check()` passes it.
  - A name with a straight apostrophe on the matter list ("O'Néill") does not match the curly form ("O’Néill") in a Word or PDF file.

### 2. A known name inside an underscored string is missed

- **Confirmed.** The name boundary in `redact.py` is `(?<![\w-])…(?![\w-])`, not `\b`. The effect is the same, because `_` and digits are word characters.
- **Second cause: the gap between words.** The spaces inside a name must match `_` too. Known name "Acme Robotics" does not match:
  - `Acme_Robotics_Offer.docx`;
  - `2024Acme_Robotics`;
  - `Mireille_Gölçük_CV.pdf`.
- **`check()` has the same gap** and returns no problems for those three strings.

### 3. Ordinary words are redacted

| Suspected cause | Confirmed? | Detail |
|---|---|---|
| Names from `add_names` are matched case-insensitively everywhere | Yes | With "Employees" and "Commission" found, every "employees" and "a commission" is replaced. |
| Defined terms did not stop "Parties" | Yes: three gaps in `defined_terms`/`kept_by_rule` | (a) `"Parties" means …`: the quote before the term defeats `^[A-Z]`. (b) `(together, the "Parties")` and `(each a "Party" and together the "Parties")`: the words before the quote defeat the bracket pattern. (c) Plurals: `kept_by_rule` uses `rstrip("s")`, so "Parties" becomes "Partie" and is not linked to "Party". |
| Sentence-initial ordinary words reach the model | Yes | "Employees must …", "Copies go …", "Internet use …" and "His duties …" are all candidates. `_FUNCTION` lists only a few words. |
| Generic places and time zones reach the model | Yes | "Pacific Time" and "US & Canada" are candidates. |
| "Redact only identifier labels" | Already true | Only PERSON, ORGANISATION and PLACE become names. An unreadable answer counts as PERSON, and that safety default stays. The false positives come from the candidates and the matching, not from the label filter. |

- **New, related leak (the other direction).** The bracket rule also keeps short names. In `Acme Robotics, Inc. ("Acme")`, "Acme" becomes a defined term. It is never sent to the model and never redacted, unless it is on the matter list.
- **Related.** `model_identifiers` separates known names from candidates with a raw substring test (`k in low`). With "Acme" known, "Acmeville Holdings" is cut into fragments. Its connector-stripping regex also lacks some connectors.

### 4. One entity gets several placeholders

- **Confirmed.**
  - `_CAP` keeps a trailing `'s`, so "Mireille Dupont's" is its own candidate and gets its own placeholder.
  - The comma in "Acme Robotics, Inc." splits the phrase, so "Inc" becomes a separate candidate with a separate placeholder.

## Design

### A. One name matcher shared by redaction and the gate (`redact.py`)

Two new functions do all name matching:

- `name_regex(alias)` builds a compiled, case-insensitive pattern for one name.
- `name_matches(text, alias, mode)` yields the accepted match spans.

`redact_spans` and `check()` both use `name_matches`, so the gate flags exactly what redaction would replace.

- **Normalisation.** Each alias is put into NFC form, and `’` becomes `'`, before the pattern is built.
  - Canonical lookup keys use the same normal form: `Redactor._by_value`, the matter-list key set in `model_identifiers`, and the term sets used by `defined_terms`, `rule_kept_terms` and `kept_by_rule`.
  - So an NFD alias from a PDF and its NFC form are one entity with one placeholder.
- **Letters.** `L = [^\W\d_]` (any Unicode letter), plus combining marks U+0300–U+036F.
- **Edges.** No letter or combining mark may sit directly before or after the match. Digits, `_`, `.`, `-`, `/`, `\` and apostrophes count as separators. So:
  - `2024Acme_Robotics.docx` and `Acme-Robotics` match;
  - `Acmeville`, and `Ann` inside `Annual` or `Joanne`, do not.
- **Inside the name.**
  - Each run of whitespace in the alias matches `[\s_.\-]+`. So "Acme Robotics" matches `Acme_Robotics`, `Acme.Robotics` and `Acme\nRobotics`.
  - Each apostrophe in the alias matches `['’]`.
  - Other characters are `re.escape`d.
- **Decomposed accents.**
  - If `unicodedata.normalize("NFD", ch)` differs from an alias character `ch`, that character matches `(?:ch|nfd_ch)`, both escaped. This uses the full NFD form, not the one-step `unicodedata.decomposition`.
  - `check()` also tests `unicodedata.normalize("NFC", outgoing)`.
- **Modes.**
  - `any_case`: every occurrence matches, in any case.
  - `capitalised`: an occurrence is accepted when any one of these holds:
    - the alias starts with a non-letter ("3M");
    - the first matched letter, after NFC normalisation, is uppercase (`isupper()`): "Commission", "COMMISSION", "Ängel";
    - it sits in a file-like context: a digit, `_`, `/` or `\` directly next to it, or a `.` right after it followed by a letter or digit (`commission_report.pdf`).

    Lowercase prose ("a commission") is left alone. The case test runs in Python on each match, not in the regex. Under `re.I` the regex cannot see the case of the first letter, and stdlib `re` has no `\p{Lu}`.
- **Which mode a name gets.** Set by the owner on 2026-12-19, final:

  | Source of the name | Mode |
  |---|---|
  | Matter list | `any_case` |
  | Model-found PERSON, and any unreadable or unknown label (counted as PERSON) | `any_case` |
  | Model-found ORGANISATION (Redactor kind PARTY) | `capitalised` |
  | Model-found PLACE | `capitalised` |

  If the same alias arrives with two modes, `any_case` wins, because it is the strictest.
- **Saved name lists.**
  - Name entries gain an optional fourth field, the mode.
  - Any 3-tuple entry (old `names.local.json`, or tests that set `r.names`) is treated as `any_case`.
  - `from_saved` writes and reads the fourth field.
- **The gate, `check()`.**
  - **Names.** Every entry in `self.names` is checked with its own mode through `name_matches`. There is **no minimum length**: the current `len(value) >= 4` filter is removed for names, so "Ann" and "Zoë" are checked exactly as `redact_spans` would replace them.
  - **Table values.** A value in `self.table` is checked on its own only when its placeholder's kind is a `PATTERNS` kind (email, phone, amount, …).
    - Name placeholders are never re-checked from `self.table`. They are already covered by `self.names` with the right mode.
    - So a capitalised-mode "Commission" in the table does not block "a commission" in prose.
  - **Pattern values.**
    - They use the new edge rule, which matches everything the old `(?<![\w-])` rule matched, and more.
    - They keep a short-value guard so that, for example, "$5" does not block every "$5" in unrelated text. The guard is the existing length floor, now applied to pattern values only. It also skips values under 4 characters made only of digits and punctuation.
  - **NFC pass.** Every check above also runs on the NFC-normalised text.

### B. Candidate finding (`name_classify.py`)

- **New signature.** `candidates(text, protected=None)`.
  - `protected` is an optional set of matter-list word tokens (NFC, lowercase).
  - Existing one-argument callers keep working.
  - `model_identifiers` and `name_classify.main()` pass the matter-list tokens.
- **Words.** `_CAP` is replaced by a small scanner over Unicode words.
  - A word is a run of letters and combining marks. An internal `'`, `’` or `-` joins two letter runs into one word ("O'Néill", "Müller-Öztürk", "D'Arcy-Ångström").
  - A word is capitalised if its first letter `isupper()`. An all-caps acronym needs at least two letters.
- **Possessives end a phrase.** A word that ends in `'s` or `’s`, after at least two letters, loses the suffix, and the current phrase ends right after that word. So:
  - "Mireille Dupont's Agreement" gives "Mireille Dupont" and "Agreement" as two candidates;
  - "Customer's Chief Operating Officer" gives "Customer" and "Chief Operating Officer".
- **Phrases.** As today, a phrase is a run of capitalised words, with at most one connector between any two of them. Words are separated only by spaces or tabs.
  - Connectors are `of and for the de van von &`, plus `du da di del la le`. This list is one constant, `CONNECTORS`, shared with `model_identifiers`.
  - A line break now ends a phrase. Today a signature block's "EMPLOYEE", the name on the next line and "Date" become one phrase, so the name alone is never a candidate.
  - A name wrapped across two lines becomes two candidates, each labelled. A name already known from elsewhere is still matched across the break, because the spaces inside a name match any whitespace (A).
- **Company suffixes.** A capitalised suffix on the same line, after an optional comma, is joined to the phrase: "Acme Robotics, Inc.".
  - Suffixes: `Inc`, `LLC`, `L.L.C.`, `Ltd`, `Pty Ltd`, `Pty. Ltd.`, `Corp`, `Co`, `GmbH`, `PLC`, `LLP`, `LP`, `SA`, `S.A.`, `AG`, `BV`, `B.V.`, `NV`, `N.V.`, `Limited`, `Incorporated`, `Corporation`, `Company` and similar.
  - Each suffix is allowed with or without dots between its letters, and with or without a final `.`.
  - It must be capitalised, so "a Delaware corporation" is not a company name.
  - A suffix on its own is never a candidate.
- **`_FUNCTION`.** It stays in `name_classify.py` as phrase grammar only: the words that cannot start or end a phrase.
  - The duplicate "Nothing" is removed.
  - Whether a whole phrase is an ordinary word, and so skips the model, is decided only by the keep-list (C), in one place.
- **Sentence-start ordinary words** (rule D2) are dropped in `candidates`, so every caller benefits.

### C. Built-in keep-list, in one place (new `harness/redaction_keep.py`)

One module holds named sets, each documented so it is easy to extend:

| Set | Examples |
|---|---|
| `COMMON_WORDS` | Pronouns and determiners ("His", "Her", "Their"), "Internet", "Email", "Website" |
| `LEGAL_WORDS` | "Parties", "Party", "Employees", "Employee", "Employer", "Representatives", "Copies", "Agreement", "Commission", "Agency", "Governmental Agency", "Federal", "State", "Local", "Court", "Tribunal" |
| `TIME_ZONES` | "Pacific Time", "Eastern Time", "Central Time", "Mountain Time", "UTC", "GMT", "AEST", "AEDT", … |
| `GENERIC_PLACES` | "US & Canada", "United States", "Australia", "State", "Commonwealth", … |
| `PUBLIC_AGENCIES` | Well-known public bodies and their acronyms: "EEOC", "SEC", "IRS", "NLRB", "ATO", "ASIC", "ACCC", "Fair Work Commission", "HMRC" |
| `CORPORATE_SUFFIXES` | Used by B, D and E |
| `HONORIFICS` | "Mr", "Mrs", "Ms", "Mx", "Dr", "Prof", "St", "Hon", "Rev": used by D2 |

- **The rule.** A candidate is kept, and not sent to the model, only if the whole phrase matches an entry. The comparison ignores case, NFC/NFD form and a leading "the".
  - A phrase with any word that is not on the list ("Acme Commission", "Pacific Time Logistics") still goes to the model.
  - `is_kept(phrase)` is the single entry point.
- **Never on the list.** Common given names and surnames ("Hope", "Rose", "Grant", "Mark", "May", "Bill", "Will"). A test enforces this against a list of common given names.
- **Scope.**
  - The keep-list never removes a matter-list name: a listed name is always redacted.
  - This is the built-in list only. The user's per-matter list is the other session's work.

### D. Filters in `redact.model_identifiers`

`model_identifiers` keeps its return type, `list[tuple[str, str]]` (phrase, kind), so `redact_matter` in `matters.py` needs no edit.

**Splitting out known names.**

- `model_identifiers` first finds matter-list names inside each candidate, as whole words with `name_regex`. The base forms of listed company names, without their suffix, are found the same way.
- This replaces the substring test, so "Acmeville Holdings" is not split when "Acme" is known.
- Connector stripping uses the shared `CONNECTORS` constant.

Before the model:

1. **Keep-list (C).**
2. **Sentence-start ordinary word** (applied in `candidates`, B). A single-word candidate is dropped only when all three of these hold:
   - every capitalised occurrence is at a sentence start;
   - its lowercase form occurs elsewhere in the document as a whole word;
   - none of its tokens (NFC, lowercase) is in `protected`, the matter-list word tokens.

   What counts as a sentence start:
   - the start of the text;
   - after `.`, `?`, `!` or `:` followed by whitespace, *unless* the word before the `.` is an honorific (`HONORIFICS`) or a single capital letter (an initial). So "Mr. Rose" and "J. Rose" are not sentence starts;
   - the first word of a line;
   - the first word after a list marker or clause number at the start of a line. The pattern is:

     ```
     ^\s*(?:[-*•–]
          |\(?\d{1,3}(?:\.\d{1,3})*[.)]?
          |\(?[a-zA-Z][.)]
          |\(?[ivxlc]{1,6}[.)])\s+
     ```

     (written over several lines for reading; compiled with `re.X`). The numeric branch covers "1.", "3)", "(2)" and dotted subclause numbers: "1.1", "10.2.1" and "19.1.".

   A word that also appears capitalised mid-sentence ("met Rose") stays a candidate. Multi-word phrases are never dropped by this rule.
3. **Defined terms, fixed and tightened.**
   - **Finding them.** `defined_terms(text) -> set[str]` returns every defined term found. Its patterns use Unicode letters and combining marks, not `[A-Z]`. It now also finds:
     - `"Term" means`, `"Term" has the meaning` and `"Term" includes`, with straight or curly quotes, anywhere on a line;
     - every quoted capitalised term inside parentheses, whatever words come before it (`(together, the "Parties")`).
   - **Deciding which skip the model.** A new helper, `rule_kept_terms(defs, text) -> set[str]`, runs once per document. It returns the subset of `defs` that may be kept without the model. A term is in that subset only if either:
     - its lowercase form, or the lowercase form of its singular or plural, appears in the text as a whole word. Here "whole word" means letter boundaries on both sides, matched case-sensitively against the lowercase form. So "Parties" is kept because "party" appears, and "Arc" is not kept because "search" only contains "arc"; or
     - it is on the keep-list.

     All other defined terms ("Acme", "Ramp-Up Period") go to the model, which can label them DEFINED_TERM.
   - **`kept_by_rule(phrase, defs) -> bool`** keeps its current signature and per-phrase use.
     - It now handles plurals both ways ("Party"↔"Parties", "Employee"↔"Employees", "Copy"↔"Copies"), replacing `rstrip("s")`.
     - Callers now pass it the filtered set from `rule_kept_terms` instead of the raw `defined_terms` set. There are two such places: `model_identifiers` in `redact.py`, and both call sites in `name_classify.main()`. No other caller's arguments change.

After the model:

4. **Name tokens.** This step looks at every phrase that did not become an identifier:
   - phrases kept before the model (keep-list entries excluded); and
   - phrases the model labelled as non-identifiers, including DEFINED_TERM (where `("Acme")` can land under D3).

   Such a phrase is added as an identifier when it is one of these:
   - **Leading words.** It is the leading words of **one or more** found identifiers or matter-list names, of any kind. Examples: "Acme" inside "Acme Robotics, Inc."; "Mireille" inside "Mireille Dupont".
   - **Surname.** It is the last word of **one or more** PERSON names. Example: "Dupont" inside "Mireille Dupont".

   Rules for the added identifier:
   - It is returned as a `(phrase, kind)` pair like any other identifier. Placeholder sharing is decided later by `Redactor` (E), which merges it only when it matches exactly one entity.
   - **Kind.** If it matches one name, it takes that name's kind. If it matches several, it takes the strictest of their kinds, in Redactor kinds: PERSON, then PARTY, then PLACE. These are the kinds `MODEL_KIND` produces from the labels PERSON, ORGANISATION and PLACE.
   - Words inside an ORGANISATION or PLACE name that are not leading words ("Health" or "Logistics" in "Orrinvale Health Logistics Pty Ltd") are never added.
   - Keep-list entries and bare suffixes are never added.

### E. One entity, one placeholder (`Redactor.add_names` and `__init__`)

- **Input contract.** `add_names(pairs)` keeps its current input: an iterable of `(phrase, kind)` 2-tuples, as returned by `model_identifiers`.
  - Internally each name becomes `(alias, kind, canonical, mode)`. The mode comes from the table in A.
  - Matter-list names passed to `__init__` get `any_case`.
  - If an alias is added again with a stricter mode, it is upgraded (`any_case` wins). It is never downgraded.
- **Possessives.** "X's" and "X’s" become "X". Matching stops before the apostrophe, so "X's" becomes "[PERSON_1]'s".
- **Company suffixes.** A name with a company suffix, dotted forms included, gets an extra alias: the base without the suffix or comma.
  - For example, "Acme Robotics, Inc." adds "Acme Robotics", with the same canonical value and so the same placeholder.
  - A later name with the same base and kind ("Acme Robotics Inc", "Acme Robotics Pty. Ltd.") joins the same entity.
  - This also applies to matter-list names, which only adds redaction.
  - The base must be at least 3 characters and not on the keep-list.
  - Names are matched longest first, so the full form is replaced whole when present.
- **Short names.**
  - A name that is the leading words of exactly one other *entity* of the same kind becomes an alias of that entity and shares its placeholder. For PERSON, a surname that belongs to exactly one PERSON entity does the same.
  - Entities are counted by canonical value, not by alias. "Acme Robotics, Inc." and its base "Acme Robotics" count as one entity.
  - A short name that matches two or more entities keeps its own placeholder. Examples: "Acme" with "Acme Robotics" and "Acme Foods"; "Dupont" with two Duponts. It is still redacted.
  - Explicit matter-list aliases are never moved to another entity.
- **Arrival order across documents.** `redact_matter` calls `add_names` once per document, so a longer name can arrive after a shorter one. Each time names are added, short-name linking is re-checked for the names already there:
  - **Not yet emitted.** If the short name's placeholder has not yet appeared in any redacted output, the short name is re-linked to the longer entity. Its old placeholder is retired unused. `Redactor` records which placeholders `redact_spans` has emitted.
  - **Already emitted.** The short name keeps its own placeholder, so text already redacted stays consistent. It is still redacted. The report lists this as a known case of one entity with two placeholders.
- A bare suffix is never added as a name.

### F. Pipeline version

`matters.PIPELINE_VERSION` goes from 2 to 3. A matter mapped under the old rules is re-mapped, not reused. This is the only edit to `matters.py`.

## Tests

The tests go in a new file, `tests/test_redaction_rules.py`. Existing tests must stay green.

Each test is written first and confirmed to fail on d852830, except those marked (guard).

1. **Accented names.**
   - Candidates include "Ángel Ruiz", "Zoë Ødegaard", "Jörg Müller-Öztürk", "O'Néill", "D'Arcy-Ångström" and "Mireille Gölçük", whole.
   - This covers an accent at the start of a word (Ángel), at the end (Zoë), and after an apostrophe or hyphen.
   - An all-caps heading "ÉCOLE" is a candidate.
   - `defined_terms` finds `"Ünterberg Holdings" means …`.
2. **NFD and apostrophes.**
   - A known NFC name in NFD text is redacted, and `check()` flags NFD text that was not redacted.
   - An alias taken from NFD text matches the NFC form in another file and gets the same placeholder.
   - "O'Néill" on the matter list redacts "O’Néill", and the reverse. `check()` agrees.
3. **Underscored and file strings.**
   - `Acme_Robotics_Offer.docx`, `2024Acme_Robotics`, `Mireille_Gölçük_CV.pdf` and `Acme-Robotics` are redacted, with no original text left.
   - `check()` flags each of them when not redacted.
4. **No match inside words, and short names.**
   - (guard) "Ann" in "Annual" and "Joanne", and "Acme" in "Acmeville", are not redacted, and `check()` does not flag them.
   - With "Ann" as a name, `check("Ann signed it.")` returns a problem (no length floor), and `redact_spans` replaces it.
   - With "Acme" known, "Acmeville Holdings" reaches the model whole.
5. **Case rule.**
   - A found ORGANISATION "Commission" is redacted in "the Commission", "COMMISSION" and `commission_2023.pdf`, but not in "a commission".
   - A found PERSON is redacted in lowercase.
   - `check()` agrees in every case.
   - With `table["[PARTY_1]"] == "Commission"` in capitalised mode, `check("the [PARTY_1] paid a commission")` returns no problems.
   - A matter-list name stays case-insensitive.
   - A capitalised-mode name that starts with a digit ("3M") is redacted in "3m_invoice.pdf" and "3M".
   - (guard) A pattern value such as "$5" does not block unrelated text.
6. **Defined terms.**
   - "Parties" is kept for `"Parties" means`, `(together, the "Parties")` and `(each a "Party" and together the "Parties")` when "party" appears in prose.
   - "Employees" is kept when "Employee" is defined.
   - `("Acme")` is not in `rule_kept_terms`, and it is redacted.
   - `("Arc")` is not in `rule_kept_terms` when the text only has "search" (whole-word check).
   - `kept_by_rule(phrase, defs)` keeps its signature. With the filtered set, it returns `True` for "Parties" and `False` for "Acme".
   - `name_classify.main()` still runs on a sample file.
7. **Keep-list.**
   - Each example from problem 3, in invented text, is not sent to the model and not redacted.
   - "Acme Commission" still goes to the model.
   - No common given name is on the list.
   - A matter-list name that is also a keep word is still redacted.
8. **Sentence start.**
   - "Employees must …" plus "all employees" elsewhere: dropped.
   - "10.1 Employees must …" and "2.3.1 Copies go …", plus the lowercase words elsewhere: dropped (dotted clause numbers).
   - "Rose signed …" plus "prices rose" plus "met Rose": still a candidate.
   - "Mr. Rose signed …" plus "prices rose": still a candidate (honorific).
   - A word at the very start of the text, and after a "(a) " list marker, counts as a sentence start.
   - A word whose token is in `protected` is never dropped.
   - `candidates(text)` with one argument still works.
9. **One placeholder.**
   - "Mireille Dupont" and "Mireille Dupont's" share one placeholder.
   - "Mireille Dupont's Agreement" yields the candidates "Mireille Dupont" and "Agreement". Even when the fake model labels "Agreement" DOCUMENT_REF, "Mireille Dupont" is redacted.
   - "Acme Robotics, Inc.", "Acme Robotics", "Acme Robotics Inc" and "Acme Robotics Pty. Ltd." share one placeholder.
   - "Inc" and "L.L.C." are never names on their own.
   - **Name tokens.**
     - "Acme" labelled DEFINED_TERM shares the placeholder of "Acme Robotics, Inc.".
     - "Dupont" alone shares the placeholder of "Mireille Dupont".
     - "Health" inside "Orrinvale Health Logistics Pty Ltd" is not redacted.
   - **Ambiguous short names.** These are still added by D4 and redacted, each with its own placeholder:
     - "Acme", labelled DEFINED_TERM, alongside "Acme Robotics" and "Acme Foods";
     - "Dupont" alongside "Mireille Dupont" and "Paul Dupont".
   - **Kind on a tie.** A short name that leads both a PARTY and a PLACE name gets kind PARTY.
   - **Arrival order.** Doc 1 has only "Acme", and Doc 2 has "Acme Robotics, Inc.":
     - if the names for both are added before either document is redacted, there is one placeholder;
     - if Doc 1 is redacted before Doc 2's names arrive, "Acme" keeps the placeholder it already used, and nothing leaks.
   - The return type of `model_identifiers` is still a list of 2-tuples.
10. **Round trip.**
    - `from_saved` keeps modes.
    - Old 3-tuple names load as `any_case`.
    - `check()` after `from_saved` equals `check()` before.
11. **Synthetic 5-page agreement.** The fixture is `tests/fixtures/redaction_agreement.txt`. It is invented, about 2,500 words, with numbered clauses ("1.1", "10.2"), defined terms, a signature block, file names, and accented and possessive names.

    The fake model behaves like this:
    - It plays the trial's mistakes: it labels "Commission", "Pacific Time", "US & Canada", "Internet", "His", "Employees" and the agency acronym as identifiers. Those that the new rules keep never reach it.
    - It labels phrases that the fixture defines with `"…" means` or `("…")` as DEFINED_TERM. These include multi-word terms whose lowercase form is not in prose, such as "Severance Period" and "Effective Date".
    - It also labels `("Acme")` DEFINED_TERM, so that D4 is exercised.
    - It returns an unreadable answer for one phrase, which must count as PERSON.
    - It labels every other unknown phrase PERSON.

    The test asserts:
    - no original identifier is left, including under `check()` and its NFC pass;
    - every real party, person and place is redacted;
    - every listed ordinary word and every DEFINED_TERM, except "Acme", is left as it is;
    - one placeholder per entity.

    A scratch script measures three counts against d852830 and after the change, and the report records them:
    - replacements;
    - distinct placeholders;
    - ordinary words redacted.

    The test pins the "after" numbers.

The full suite (`.venv/bin/python -m unittest discover -s tests`) must pass.

## Failure modes: what we might now miss, and the guards

1. **Lowercase organisation or place names in prose.** "acme robotics" written all in lowercase, outside a file name, is no longer redacted when only the model found it.
   - This is the trade-off the owner accepted on 2026-12-19: PERSON stays `any_case`, while ORGANISATION and PLACE use `capitalised`.
   - Guards: matter-list names and model-found PERSON names stay case-insensitive, and file-like contexts stay case-insensitive.
2. **Keep-list collisions.** A private name that is exactly a keep entry (a company whose whole name is "Commission") is not redacted unless it is on the matter list.
   - Guards: whole-phrase matching only, and no given names on the list.
3. **Sentence-start rule.** A single-word name is dropped if every capitalised use is at a sentence start and its lowercase form also appears as an ordinary word in the same document ("Rose." plus "rose").
   - Guards: it is kept if any capitalised use is mid-sentence, after an honorific or after an initial, or if it is a matter-list token.
4. **Defined terms.** A defined term whose lowercase form appears in prose as a whole word is kept without asking the model. A short name defined as `("Acme")` goes to the model. If the model does not label it an identifier, D4 still redacts it when it is the leading words of one or more found names.
5. **Joined phrases.** Two capitalised names joined by one connector are still one candidate, as today: "Ángel Ruiz of Bellweather & Strand LLP", "Mireille Dupont and Zoë Ødegaard".
   - If the model labels it an identifier, the whole phrase gets one placeholder. A separate mention elsewhere gets its own placeholder.
   - Nothing leaks, but one person can have two placeholders. Noted for a separate list.
6. **Short names with their own placeholder.** Each of these is still redacted, so nothing leaks:
   - a short name redacted before its longer form arrived from a later document;
   - a short name that matches two or more entities.
7. **Separator edges.** Names now also match after `-` and `'`, and before `.`, `_` and digits. This redacts more: with "Ann" as a name, "Ann-Marie" becomes "[PERSON_1]-Marie". This is over-redaction, not a leak.
   - CamelCase joins ("AcmeRobotics", "MireilleDupont") are still not matched. Noted for a separate list.
8. **Combining marks** outside U+0300–U+036F (used by some scripts) are not treated as letters. Noted.
9. **Gate parity.** Redaction and `check()` share `name_matches`, with no length floor for names, so the gate can never pass text that redaction would have changed. Tests 3, 4, 5 and 10 check this for each mode.

## Follow-up: the owner's second round (2026-12-19)

The first change (A–F) is on the branch. After the report, the owner decided:

- **States are redacted by default.**
- **Joined names must be fixed.** Placeholders are the keys the mapping agent indexes on, so one entity must have one placeholder.
- The three items noted for a separate list are resolved here:
  - names run together ("AcmeRobotics");
  - accent marks outside U+0300–U+036F;
  - non-English street addresses.

### Confirmed before designing

Each item was reproduced on the branch (commit 14d7edc):

- **States.**
  - `rk.is_suffix` treats the codes "CO" (Colorado), "SA" (South Australia) and "NV" (Nevada) as company suffixes, so `add_names` drops a model-found "SA" or "CO".
  - `TIME_ZONES` keeps "CT" (Connecticut) and "MT" (Montana).
  - Full state names are not on the keep-list, and a model-found "Delaware" is redacted.
- **Joined names.** In the synthetic agreement, "Ángel Ruiz of Bellweather & Strand LLP" is one name. Its leading words "Ángel Ruiz", found separately, share its placeholder through short-name linking (E), so the firm and the person are one entity. "State of Delaware" and "Delaware" get two placeholders.
- **Run-together names.** "AcmeRobotics" and "MireilleDupont" are not matched. In "AcmeOffer.docx", "Acme" is not matched, because a letter follows it.
- **Accent marks.** `MARKS` covers only U+0300–U+036F. A Devanagari vowel sign (category Mc) or a Hebrew point (Mn) inside a name breaks the word. Python's `\w` does not match combining marks.
- **Addresses.** `ADDRESS` needs ASCII `[A-Z][a-z]+` words and an English street type after the name. It misses all of these:
  - "8 Rue Émile Zola";
  - "12 rue de la Paix, 75002 Paris";
  - "Calle Mayor 5";
  - "Via Roma 10";
  - "Hauptstraße 12";
  - "Königsallee 4".

### G. Joined names (`Redactor`)

A found name W is split when it is two names joined by a connector (`CONNECTORS`), and one side is a name in its own right:

- **When W splits.** W's words are `left + connector + right`, and `left` or `right` (compared by `_words`) equals another entity's name. That entity can be a matter-list name, a model-found name, or a suffix-stripped base of either.
- **What W becomes.** W is replaced by its two sides. A side equal to an existing name is that name.
  - The other side becomes a new name. Its kind is PARTY if it has a company suffix; otherwise it takes W's kind.
  - A side on the keep-list, or a bare suffix, is dropped. For example, "State of Delaware", with "Delaware" found, leaves "State" in the text.
  - Splitting repeats on the new side ("A of B and C").
- **What never splits.**
  - Matter-list names: the user typed them as one entity.
  - A W whose placeholder was already emitted: text already redacted must stay consistent.
  - A W with no side that is a name elsewhere: one occurrence of "Ángel Ruiz of Bellweather & Strand LLP" stays one placeholder, which is consistent.
- **Order.** Splitting runs before short-name linking, and linking never links across a connector. "Ángel Ruiz" is never linked into "Ángel Ruiz of …".
- **Rebuild.** `add_names` now keeps the raw model-found pairs, and rebuilds the name list from:
  - the matter list;
  - names loaded by `from_saved`;
  - the found pairs.

  Splitting and linking are recomputed on each rebuild. An alias whose placeholder has been emitted is **pinned** to the canonical it was emitted under. `redact_spans` records `key(alias) -> (kind, canonical)` on each replacement. So arrival order across documents never changes an emitted placeholder.
- **Generic heads.** With splitting, "Bank of America" (with "America" found) becomes "Bank" plus "[PLACE_n]". "Bank" alone would otherwise become a capitalised-mode name. A small `GENERIC_ORG_HEADS` set on the keep-list keeps these heads: "Bank", "University", "College", "School", "Hospital", "Council", "City", "County", "Shire", "Province", "Republic", "Kingdom", "Ministry", "Office", "Institute", "Foundation", "Trust", "Society".
  - "Trust" and "Foundation" alone are not private.
  - "Carraway County" is never split, because it has no connector.

### H. States redacted by default (`redaction_keep.py`)

- **What is never kept.** State, province and territory names, and their postal codes, are never on the keep-list:
  - US: 50 states + DC;
  - Australia: 8 states and territories;
  - Canada: 13 provinces and territories.

  A test checks the keep-list against these lists, by name and code. Countries stay kept ("US & Canada", "Australia"), as decided earlier.
- **Time zones.** Remove "CT" and "MT", which are also state codes. Keep the unambiguous forms: "PT", "ET", "CST", "MST", "Central Time", "Mountain Time"…
- **Bare suffixes.** A bare-suffix phrase is dropped only for unambiguous suffixes:
  - dropped: Inc, Incorporated, LLC, L.L.C., Ltd, Limited, Pty Ltd, Pty Limited, Corp, Corporation, PLC, LLP, GmbH;
  - kept as possible names: two-letter forms that are also state or country codes or words (CO, SA, NV, AG, BV, NV, LP, PC, AB, KK, Oy).

  Those two-letter forms still join a company phrase ("Acme Robotics, SA" stays one name), and are still stripped to make the base alias.
- **Matching unchanged.** A model-found state is PLACE, so it uses `capitalised` mode: "Delaware" and "the State of Delaware" are redacted. A bare code is all caps, so it is capitalised.

### I. Run-together names (`name_regex` / `name_matches`)

- **Inside a name.** Between the words of a multi-word alias, the separator may also be empty: `[\s_.\-]*`. So "AcmeRobotics", "Acme_Robotics" and "acmerobotics" all match "Acme Robotics".
- **At the edges.** A letter may sit directly before or after the match only at a case change, a "camelCase" boundary:
  - before: the previous character is lowercase and the match starts with an uppercase letter ("OfferAcme");
  - after: the match ends in a lowercase letter and the next character is uppercase ("AcmeOffer").

  The check is in Python, in `name_matches`, as for the capitalised mode. The regex itself has no letter edges.
- **Overlaps.** `name_matches` scans with a lookahead, so a rejected match does not hide a valid match that overlaps it. After an accepted match it skips to the match's end.
- **Gate parity.** `check()` uses the same `name_matches`, so it flags exactly these cases.
- **Over-redaction accepted.** A listed "Mark" inside "BookMark", or "Donald" inside "McDonald", is redacted. This is over-redaction, not a leak.

### J. Combining marks in every script

- **One shared set.** `name_classify.MARKS` becomes a character class built once at import from `unicodedata`: every code point in categories Mn, Mc and Me, compressed into ranges. It takes about 0.15 s, once per process.
  - `redact.py` imports it, replacing its own `_MARKS`.
  - Letters are `[^\W\d_]`, plus this class, in both modules.
- **Not fixed: scripts without case.** Arabic, Hebrew, Devanagari, Chinese and Japanese have no capital letters, so `candidates` never flags names in those scripts. Only the matter list redacts them. Finding names in caseless scripts needs a different finder (for example, a model pass over whole sentences) and is out of scope. The report must say this plainly.

### K. International street addresses (`PATTERNS["ADDRESS"]`)

`ADDRESS` becomes an alternation. A street word is any Unicode letter word (`[^\W\d_]` plus `MARKS`, with `'`, `’`, `-` and `.`).

1. **English type after the name**, as today, with Unicode street words: "8 Gölçük Street", "8 Rue Émile Zola Street".
2. **Type before the name, after a house number** (French, Spanish, Italian, Portuguese, Dutch):
   - form: `\d+[A-Za-z]?(?:\s?(?:bis|ter))?,?\s+TYPE\s+(PARTICLE\s+|d’|l’)*WORD(\s+WORD){0,3}`;
   - TYPE, case-insensitive: rue, avenue, av., boulevard, bd, chemin, allée, impasse, place, quai, route, calle, avenida, paseo, camino, carrera, via, viale, piazza, corso, vicolo, largo, rua, travessa, praça, plaza, laan, straat;
   - PARTICLE: de, del, de la, du, des, la, le, les, da, di, della, dos, das, do, van, der.
3. **Type before the name, number after** (Spanish, Italian, Portuguese, German written apart):
   - form: `TYPE\s+(PARTICLE\s+)*WORD(\s+WORD){0,3},?\s*(?:n[º°o.]\s*)?\d+[A-Za-z]?`;
   - here TYPE must be capitalised as written (Calle, Via, Rua, Avenida, Piazza, Plaza, Straße), so prose like "via email" does not match.
4. **German and Dutch compounds:** `WORD(?:straße|strasse|str\.|weg|gasse|platz|allee|ring|damm|ufer|steig|straat|laan|gracht)\s+\d+[A-Za-z]?`.
5. **Optional European postcode and city** after forms 2–4: `,?\s*\d{4,5}\s+WORD(\s+WORD)?`.

`check()` runs `PATTERNS` too, so any address left in outgoing text blocks sending. A wider pattern is the safe direction: a false match is redacted, and it cannot block, because redaction replaces every match before the gate runs.

### Tests (added to `tests/test_redaction_rules.py`)

12. **States.**
    - No US, Australian or Canadian state, province or territory name or code is kept by the keep-list.
    - A model-found "SA", "CO", "NV", "CT" or "Delaware" is redacted, and `check()` flags it if left.
    - "Acme Robotics, SA" is still one entity.
13. **Joined names.**
    - In the fixture, "Ángel Ruiz" and "Bellweather & Strand LLP" get separate placeholders, and every mention of each uses one placeholder.
    - "State of Delaware" becomes "State of [PLACE_n]", with Delaware's placeholder.
    - Two people joined by "and" split when either is found alone.
    - A single occurrence with no side found alone stays whole.
    - A matter-list name is never split.
    - An already-emitted joined name stays whole.
    - "Bank of America", with "America" found: "Bank" is not redacted.
    - The fixture's pinned count becomes 9 placeholders.
14. **Run-together names.**
    - "AcmeRobotics", "acmerobotics.pdf", "OfferAcmeRobotics.docx" and "MireilleDupont" are redacted, and `check()` flags each.
    - (guard) "Acmeville" and "Annual" are still not matched.
15. **Combining marks.** A name with a Devanagari vowel sign, or a Hebrew point, inside a word (invented, matter-listed) is redacted whole, in NFC and NFD, and its candidate is not cut. Example: a Latin name with U+0331, which lies outside U+0300–U+036F.
16. **Addresses.**
    - Each example above is redacted whole, with no number, street word or postcode left.
    - (guard) "via email on 5 May", "Calle" alone in prose, and "Street" alone are not addresses.

### Failure modes added

- **Splitting.** A joined phrase that really is one entity ("Bank of America") is split when a side is found alone. The other side keeps the shared placeholder, and the head word stays visible. No name leaks.
- **Case changes inside words.** camelCase matching over-redacts names inside product words ("BookMark").
- **Caseless scripts** are not found by `candidates` (J); only the matter list protects them.
- **Address forms not covered:** Japanese, Chinese and Korean address order, PO boxes, and street names without a type word are not covered. The model, and the matter list, still catch named places.

## Out of scope

- The user-editable "never redact" list, the review screen and per-file toggles: the other session's work.
- Changing the local model, its prompt or the default for an unreadable answer (PERSON).
- Other `PATTERNS` regexes (phones, account numbers) for other countries.
- Merging one entity found under two kinds (PERSON in one file, PARTY in another).
- Any dependency change, and any edit to `matters.py` beyond `PIPELINE_VERSION`.
- Merging to `main`: the owner's decision after review.
