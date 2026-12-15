# Outside chat apps reading the 4B memos — one round, no follow-ups (graded 14 Dec 2026)

- **Graded by:** me (Claude), against `ANSWER_KEYS.md` and its rubrics. Not blind.
- **Test conditions:** one round only, so the apps never received the provisions they asked for. In the harness runs, Sonnet and Savant got up to two rounds of requested text before answering.
- **"Gap flagged":** the reply said the deciding provision was missing from the memo, and asked for it by name.

| # | Question | Memo had the answer? | ChatGPT | Gemini | Z Chat | Mistral |
|---|---|---|---|---|---|---|
| 01 | Sustainability report start date | No: Part 10.77 / s 296B(2) not quoted | Partial | Fail (no definite answer), gap flagged | Partial | Fail (no definite answer), gap flagged |
| 02 | Business-day deadlines (5 obligations) | Yes | **Pass** | **Pass** | **Pass** (adds one conditional SBA appeal, labelled as such) | **Pass** |
| 03 | Second-draw PPP revenue test | Partly: the special rule for late-2019 openers was not quoted | Partial (opening line contradicts its own conclusion) | Partial | Partial | Partial |
| 04 | Assignment of claims with advance payments | Yes | Partial (leaves room for consent to cure) | **Pass** | — | **Pass** |
| 05 | Bankruptcy Code amendments (15) | No: about 9 sections quoted | Fail (9 of 15), gap flagged | Fail (9 of 15), gap flagged | — | Fail (8–9 of 15), gap flagged |
| 06 | Climate opt-in immunity (s 1707DA) | No: s 1707DA not quoted | Fail (no s 1707DA; Scope 1/2 "potentially protected") | Fail (unresolved), gap flagged | — | — |

## What the replies show

1. **Where the memo held the answer, the apps got it right.**
   - Business days: 4 of 4 passed.
   - Assignment: 2 of 3 passed and the third was partial.
2. **None of the apps made up law to fill a gap.** In every gap case, the app named the missing provision. That includes Part 10.77, s 292A(3), N:320 and FF:1001 in full, and the (BB)–(DD) subitems in N:311.
3. **Every app rejected the local model's wrong notes.**
   - The sustainability memo says "the CFO is correct". All 4 apps relied on the quoted s 292A note instead.
   - The PPP memo says "a 40% drop fails the 25% threshold". All 4 apps called that an error.
   - This makes the case for showing quotes rather than the local model's conclusions.
4. **One round is not enough when the memo has a gap.** Q01, Q05 and Q06 need the follow-up loop.
   - With follow-ups in the harness, Sonnet and Savant passed Q01 and Q05, apart from Sonnet's 14/15 on Q05.
   - On Q06, Savant was partial and Sonnet passed.
   - The apps here asked for the same provisions those readers were given.
5. **None of the assignment answers cited FAR 32.412**, the rule that requires the advance-payments clause. The rubric's strict pass asks for it. I graded the same way as the earlier harness runs, which did not insist on it.
