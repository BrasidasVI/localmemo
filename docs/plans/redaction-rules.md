# Plan: better rules for what gets redacted in a client matter

## Context

LocalMemo redacts a client matter on the user's computer before anything is sent to Savant.

- `harness/name_classify.py` finds capitalised phrases (`candidates`) and the document's own defined terms (`defined_terms`, `kept_by_rule`). A small local model labels each phrase (`classify`).
- `harness/redact.py` turns the matter list and the model's identifiers into a name list (`Redactor`). It replaces names and patterns with placeholders (`redact_spans`). `check()` is the gate before sending.
- `harness/matters.py` runs this for a matter (`redact_matter`, `gate`).

A trial on a real separation agreement found four problems. This plan confirms the cause of each one with a failing test, fixes them inside `harness/` and `tests/`, and keeps the send-time gate at least as strict as redaction.

Another session is building the review screen, a per-file "do not redact" toggle and a per-matter "never redact" list in another checkout. This plan does not build a user-editable list. Its only edit to `harness/matters.py` is one line, the `PIPELINE_VERSION` bump, so the two changes are unlikely to conflict.

All test data is synthetic, with invented names such as "Mireille Gölçük" and "Acme Robotics, Inc.".

## Confirmed causes

Each cause below was reproduced on synthetic text at commit d852830 with the repo's Python 3.14 venv. Each becomes a failing test before any code changes.

### 1. Accented names are cut short

- **Confirmed in `name_classify._CAP`.** It allows only `[A-Z][a-zA-Z'’-]`.
  - "Ángel", "Zoë", "Ødegaard" and "Jörg Müller-Öztürk" are never candidates.
  - "Mireille Gölçük" becomes "Mireille". "O'Néill" becomes "O'N".
  - "Zoë D'Arcy-Ångström" becomes "D'Arcy-".
- **Not confirmed in `redact.py`.** Python's `re` is Unicode-aware for `str`, so a *known* accented name ("Mireille Gölçük", in any case, including "MIREILLE GÖLÇÜK") is already redacted.
- **New, related leak.** Text whose accents are decomposed (NFD: "o" + U+0308, common in PDF extraction) does not match the composed (NFC) name, so it leaks, and `check()` passes it.

### 2. A known name inside an underscored string is missed

- **Confirmed.** The name boundary in `redact.py` is `(?<![\w-])…(?![\w-])`, not `\b`, but the effect is the same, because `_` and digits are word characters.
- **Second cause: the gap between words.** An alias's own spaces must match `_` too. Known name "Acme Robotics" does not match:
  - `Acme_Robotics_Offer.docx`
  - `2024Acme_Robotics`
  - `Mireille_Gölçük_CV.pdf`
- **`check()` has the same gap** and returns no problems for those three strings.

### 3. Ordinary words are redacted

| Suspected cause | Confirmed? | Detail |
|---|---|---|
| `add_names` phrases are matched case-insensitively everywhere | Yes | With "Employees" and "Commission" found, every "employees" and "a commission" is replaced. |
| Defined terms did not stop "Parties" | Yes, three gaps in `defined_terms`/`kept_by_rule` | (a) `"Parties" means …`: the quote before the term defeats `^[A-Z]`. (b) `(together, the "Parties")` and `(each a "Party" and together the "Parties")`: words before the quote defeat the bracket pattern. (c) Plurals: `kept_by_rule` uses `rstrip("s")`, so "Parties" is not linked to "Party" ("Partie"). |
| Sentence-initial ordinary words reach the model | Yes | "Employees must …", "Copies go …", "Internet use …" and "His duties …" are all candidates. `_FUNCTION` lists only a few words. |
| Generic places and time zones reach the model | Yes | "Pacific Time" and "US & Canada" are candidates. |
| "Redact only identifier labels" | Already true | Only PERSON, ORGANISATION and PLACE become names. An unreadable answer counts as PERSON; that safety default stays. The false positives come from the candidates and the matching, not from the label filter. |

- **New, related leak (opposite direction).** The bracket rule also keeps short names: `Acme Robotics, Inc. ("Acme")` makes "Acme" a defined term. It is never sent to the model and never redacted, unless it is on the matter list.

### 4. One entity gets several placeholders

- **Confirmed.**
  - `_CAP` keeps a trailing `'s`, so "Mireille Dupont's" is its own candidate and gets its own placeholder.
  - The comma in "Acme Robotics, Inc." splits the phrase. "Inc" becomes a separate candidate and a separate placeholder.

## Design

### A. One name matcher shared by redaction and the gate (`redact.py`)

A new function `name_regex(alias, mode)` builds the pattern for one name. `redact_spans` and `check()` both use it, so the gate flags exactly what redaction would replace.

- **Letters.** `L = [^\W\d_]` (any Unicode letter), plus combining marks U+0300–U+036F.
- **Edges.** No letter or combining mark may sit directly before or after the match. Digits, `_`, `.`, `-`, `/`, `\` and apostrophes count as separators. So:
  - `2024Acme_Robotics.docx` and `Acme-Robotics` match;
  - `Acmeville` and `Ann` inside `Annual` or `Joanne` do not.
- **Inside the name.** Each run of whitespace in the alias matches `[\s_.\-]+`, so "Acme Robotics" matches `Acme_Robotics`, `Acme.Robotics` and `Acme\nRobotics`. Tokens are `re.escape`d.
- **Decomposed accents.** Every character with a canonical decomposition matches `(?:composed|decomposed)`. `check()` also tests `unicodedata.normalize("NFC", outgoing)`.
- **Modes.**
  - `any_case`: the matter list. Unchanged, case-insensitive.
  - `capitalised`: model-found ORGANISATION and PLACE names. These match case-insensitively, but each occurrence must either:
    - start with an uppercase letter ("Commission", "COMMISSION"); or
    - sit in a file-like context: a digit, `_`, `/` or `\` next to it, or a `.` followed by a letter or digit right after it (`commission_report.pdf`).

    Lowercase prose ("a commission") is left alone.
  - Model-found PERSON names stay `any_case`. **Decided by the owner (2026-12-19):** a lowercase person name in prose ("cc: mireille dupont") is far more likely private than an ordinary word. The keep-list (C) handles words like "His".
- **Saved name lists.** Name entries gain an optional fourth field, the mode. Any 3-tuple entry (old `names.local.json`, tests that set `r.names`) is treated as `any_case`, the strictest mode.
- **The gate.** `check()` checks every name with its own mode. Table values that are not names (emails, amounts, …) use the new edge rule, which matches a superset of the old `(?<![\w-])` rule, so the gate only gets stricter for them. The NFC pass is added.

### B. Candidate finding (`name_classify.py`)

- **Words.** Replace `_CAP` with a small scanner over Unicode words. A word is letters and combining marks, with internal `'`, `’` or `-` joining letter runs ("O'Néill", "Müller-Öztürk", "D'Arcy-Ångström"). A word is capitalised if its first letter `isupper()`. An all-caps acronym needs at least two letters.
- **Phrases.** As today, capitalised words with at most one connector (`of and for the de van von &`, plus `du da di del la le`) between them, but separated only by spaces or tabs.
  - A line break now ends a phrase. Today a signature block's "EMPLOYEE", the name on the next line and "Date" become one phrase, and the name alone is never a candidate.
  - A name wrapped across two lines becomes two candidates, each labelled. A name already known from elsewhere is still matched across the break, because a name's spaces match any whitespace (A).
- **Possessives.** A trailing `'s` or `’s` is stripped from the phrase.
- **Company suffixes.** A capitalised suffix on the same line, after an optional comma, is joined to the phrase: "Acme Robotics, Inc.".
  - Suffixes: `Inc`, `LLC`, `Ltd`, `Pty Ltd`, `Corp`, `Co`, `GmbH`, `PLC`, `LLP`, `LP`, `SA`, `AG`, `BV`, `NV`, `Limited`, `Incorporated`, `Corporation`, `Company` and similar, with or without a final `.`.
  - It must be capitalised, so "a Delaware corporation" is not a company name.
  - A suffix alone is never a candidate.
- **Sentence-start ordinary words** (rule D2) are dropped here, in `candidates`, so every caller benefits.

### C. Built-in keep-list, in one place (new `harness/redaction_keep.py`)

One module holds named sets, documented so they are easy to extend:

| Set | Examples |
|---|---|
| `COMMON_WORDS` | Pronouns and determiners ("His", "Her", "Their"), "Internet", "Email", "Website" |
| `LEGAL_WORDS` | "Parties", "Party", "Employees", "Employee", "Employer", "Representatives", "Copies", "Agreement", "Commission", "Agency", "Governmental Agency", "Federal", "State", "Local", "Court", "Tribunal" |
| `TIME_ZONES` | "Pacific Time", "Eastern Time", "Central Time", "Mountain Time", "UTC", "GMT", "AEST", "AEDT", … |
| `GENERIC_PLACES` | "US & Canada", "United States", "Australia", "State", "Commonwealth", … |
| `PUBLIC_AGENCIES` | Well-known public bodies and their acronyms, e.g. "EEOC", "SEC", "IRS", "NLRB", "ATO", "ASIC", "ACCC", "Fair Work Commission", "HMRC" |
| `CORPORATE_SUFFIXES` | Used by B and D |

- **Rule.** A model candidate is kept, and not sent to the model, only if the whole phrase matches an entry, ignoring case and a leading "the". A phrase with any word that is not on the list ("Acme Commission", "Pacific Time Logistics") still goes to the model.
- **Never on the list.** Common given names or surnames ("Hope", "Rose", "Grant", "Mark", "May", "Bill", "Will"). A test enforces this against a list of common given names.
- **Scope.** The keep-list never removes a matter-list name: a listed name is always redacted. This is the built-in list only. The user's per-matter list is the other session's work.

### D. Filters in `redact.model_identifiers`

Before the model:

1. **Keep-list (C).**
2. **Sentence-start ordinary word** (applied in `candidates`, B). A single-word candidate is dropped when all three hold:
   - every capitalised occurrence is at a sentence start (after `. `, `? `, `! `, `: `, a newline or a list marker);
   - its lowercase form occurs elsewhere in the document;
   - it is not a matter-list word.

   A word that also appears capitalised mid-sentence ("met Rose") stays a candidate. Multi-word phrases are not dropped by this rule.
3. **Defined terms, fixed and tightened.**
   - `defined_terms` also finds:
     - `"Term" means/has the meaning/includes`, with straight or curly quotes, at any line position;
     - every quoted capitalised term inside parentheses, whatever words come before it (`(together, the "Parties")`).
   - `kept_by_rule` handles plurals both ways ("Party"↔"Parties", "Employee"↔"Employees", "Copy"↔"Copies").
   - **Safety change.** A defined term is kept *by rule* only if:
     - its lowercase form occurs in the document's prose ("party", "employee"); or
     - it is on the keep-list.

     Other defined terms ("Acme", "Ramp-Up Period") go to the model, which can label them DEFINED_TERM.
4. **Name tokens.** After the model, any kept phrase that is exactly a word sequence inside a found identifier or a matter-list name ("Acme" inside "Acme Robotics, Inc.") is redacted too, with the same placeholder as that identifier. Keep-list words and suffixes are excluded.

### E. One entity, one placeholder (`Redactor.add_names` and `__init__`)

- **Possessives.** "X's" and "X’s" become "X". Matching already stops before the apostrophe, so "X's" becomes "[PERSON_1]'s".
- **Company suffixes.** A name with a company suffix gets an extra alias: the base without suffix or comma. A later name with the same base and kind ("Acme Robotics Inc" after "Acme Robotics, Inc.") joins the same entity. For example, "Acme Robotics, Inc." adds "Acme Robotics", mapped to the same canonical value and so the same placeholder. This also applies to matter-list names, which only adds redaction.
  - The base must be at least 3 characters and not on the keep-list.
  - Longest-first ordering means the full form is replaced whole when present.
- **Short names.** A found or listed name that is the leading words of exactly one other name of the same kind becomes an alias of it and shares its placeholder: a model-found "Acme" shares "Acme Robotics, Inc."'s placeholder. If it leads two or more names ("Acme" with "Acme Robotics" and "Acme Foods"), it keeps its own placeholder. Either way it is still redacted.
- A bare suffix is never added as a name.

### F. Pipeline version

`matters.PIPELINE_VERSION` goes from 2 to 3. A matter mapped under the old rules is re-mapped, not reused. This is the only edit to `matters.py`.

## Tests (new `tests/test_redaction_rules.py`; existing tests stay green)

Each item is written first and confirmed to fail on d852830, except the guards marked (guard).

1. **Accented names.**
   - Candidates include "Ángel Ruiz", "Zoë Ødegaard", "Jörg Müller-Öztürk", "O'Néill", "D'Arcy-Ångström" and "Mireille Gölçük", whole.
   - Covers an accent at the start of a word (Ángel), at the end (Zoë) and after an apostrophe or hyphen.
   - An all-caps heading "ÉCOLE" is a candidate.
2. **NFD.** A known name in NFD text is redacted, and `check()` flags NFD text that was not redacted.
3. **Underscored and file strings.**
   - `Acme_Robotics_Offer.docx`, `2024Acme_Robotics`, `Mireille_Gölçük_CV.pdf` and `Acme-Robotics` are redacted, with no original left.
   - `check()` flags each of them when not redacted.
4. **No match inside words** (guard). "Ann" in "Annual" and "Joanne", and "Acme" in "Acmeville", are not redacted, and `check()` does not flag them.
5. **Case rule.**
   - A found ORGANISATION "Commission" is redacted in "the Commission", "COMMISSION" and `commission_2023.pdf`, but not in "a commission".
   - A found PERSON is redacted in lowercase.
   - `check()` agrees in every case.
   - A matter-list name stays case-insensitive.
6. **Defined terms.**
   - "Parties" is kept for `"Parties" means`, `(together, the "Parties")` and `(each a "Party" and together the "Parties")`.
   - "Employees" is kept when "Employee" is defined.
   - `("Acme")` is not kept by rule; it is redacted.
7. **Keep-list.**
   - Each example from problem 3, in invented text, is not sent to the model and not redacted.
   - "Acme Commission" still goes to the model.
   - No common given name is on the list.
   - A matter-list name that is also a keep word is still redacted.
8. **Sentence start.**
   - "Employees must …" plus "all employees" elsewhere: dropped.
   - "Rose signed …" plus "prices rose" plus "met Rose": still a candidate.
9. **One placeholder.**
   - "Mireille Dupont" and "Mireille Dupont's" share one placeholder.
   - "Acme Robotics, Inc." and "Acme Robotics" share one placeholder.
   - "Inc" is never its own name.
10. **Round trip.**
    - `from_saved` keeps modes.
    - Old 3-tuple names load as `any_case`.
    - `check()` after `from_saved` equals `check()` before.
11. **Synthetic 5-page agreement** (`tests/fixtures/redaction_agreement.txt`, invented, about 2,500 words). A fake model plays the trial's mistakes: it labels "Commission", "Pacific Time", "US & Canada", "Internet", "His", "Employees" and the agency acronym as identifiers, and every unknown phrase as PERSON.
    - The test asserts:
      - zero original identifiers left, including under `check()` and NFC;
      - every true party, person and place redacted;
      - every listed ordinary word left as-is;
      - one placeholder per entity.
    - The before/after counts (replacements; distinct placeholders; ordinary words redacted) are measured with a scratch script against d852830 and recorded in the report. The test pins the "after" numbers.

The full suite (`.venv/bin/python -m unittest discover -s tests`) must pass.

## Failure modes (what we might now miss, and the guards)

1. **Lowercase organisation or place names in prose.** "acme robotics" written all lowercase outside a file name is no longer redacted when only the model found it.
   - Guards: matter-list names and model-found PERSON names stay case-insensitive, and file-like contexts stay case-insensitive.
   - Owner decision: accept, or make the `capitalised` mode PERSON-only too.
2. **Keep-list collisions.** A private name that is exactly a keep entry ("Commission" as a company's whole name) is not redacted unless it is on the matter list.
   - Guards: whole-phrase match only, and no given names on the list.
3. **Sentence-start rule.** A single-word name used only at sentence starts, whose lowercase form is also an ordinary word in the same document ("Rose." plus "rose"), is dropped.
   - Guard: any mid-sentence capitalised use keeps it.
4. **Defined terms.** A defined term whose lowercase form appears in prose is kept without the model. A short name defined as `("Acme")` is redacted unless "acme" appears in lowercase.
5. **Joined phrases.** Two capitalised names joined by one connector ("Ángel Ruiz of Bellweather & Strand LLP", "Mireille Dupont and Zoë Ødegaard") are one candidate, as today. If the model labels it an identifier, the whole phrase gets one placeholder. A separate mention elsewhere is its own candidate and gets its own placeholder. Nothing leaks, but one person can have two placeholders. Noted for a separate list.
6. **Separator edges.** Matching after `-` and `'` and before `.`, `_` and digits redacts more ("Ann" in "Ann-Marie" leaves "-Marie"). This is over-redaction, not a leak. CamelCase joins ("AcmeRobotics", "MireilleDupont") are still not matched; noted for a separate list.
7. **Combining marks** outside U+0300–U+036F (some scripts) are not treated as letters. Noted.
8. **Gate parity.** Redaction and `check()` share `name_regex`, so the gate can never pass text that redaction would have changed. Tests 3, 5 and 10 assert this for each mode.

## Out of scope

- The user-editable "never redact" list, the review screen and per-file toggles: the other session's work.
- Changing the local model, its prompt or the unreadable-answer default (PERSON).
- Address and other `PATTERNS` regexes (for example, non-ASCII street names): noted for a separate list.
- Merging one entity found under two kinds (PERSON in one file, PARTY in another).
- Any dependency change; any edit to `matters.py` beyond `PIPELINE_VERSION`.
