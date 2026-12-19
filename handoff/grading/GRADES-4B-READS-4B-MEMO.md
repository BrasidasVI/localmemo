# Qwen3.5 4B reading its own 4B memos: graded 18 Dec 2026

- **Run:** `runs/20261218T194743Z-4b-reads-4b-memo` (MacBook Air M5 16 GB, Ollama 0.40.22, `qwen3.5:4b` nvfp4 on MLX, thinking on, `num_predict` 16384). Runner script saved in the run folder.
- **Input:** the 18 reader packs in `handoff/cross/` and `handoff/fresh/`, unchanged: the same question + 4B memo that the chat apps and frontier readers got. **One round, no follow-ups, no tools.**
- **Context size:** set per pack to prompt (chars ÷ 3) + 16k output + 2k margin, rounded up to 8k steps, with a 64k ceiling. That gave 24k for most packs, 32k for mid-size ones and 48k for the two largest (~19k prompt tokens). The model used ~4.3–5.8 GB at 32k on the 16 GB Mac. Qwen3.5's mostly linear-attention layers keep the KV cache small, so memory was never the limit. All 18 ended with `stop`: none hit the token cap and none were truncated. Peak use was 29.5k tokens, on cross-02.
- **Time:** 92 min total; 0.5–7.7 min per question (median ~5.5). Thinking was 1k–12k tokens per answer.
- **Graded by:** Claude against `ANSWER_KEYS.md` rubrics. Not blind.

## Totals

| | Pass | Partial | Fail |
|---|---|---|---|
| Cross (9) | 1 | 1 | 7 |
| Fresh (9) | 3 | 3 | 3 |
| **All 18** | **4** | **4** | **10** |

## How this compares (same questions)

| Setup | Pass | Partial | Fail / empty |
|---|---|---|---|
| 4B alone, tools over the raw document, no memo (`GRADES-4B-ALONE.md`) | 0 | 2 | 16 |
| **4B reads 4B memo, 1 round (this run)** | **4** | **4** | **10** |
| Frontier readers read 4B memo, up to 3 rounds (Savant, Sonnet, Neon; 54 answers) | 49 | 5 | 0 |
| 1-round chat apps, cross 01–06 only (`GRADES.md`) | Q02 4/4, Q04 2/3; gap questions mostly fail | | |

## Per question

```
X-01 opus-override        FAIL     No definite answer. Spotted "before 1 July 2027" and asked for Part 10.77 (memo gap), but leaned on s 1431 (unrelated FSR transition).
X-02 opus-completeness    FAIL*    All 5 obligations with correct 1/3/1/3/5 days and all three 10-day follow-ups, but padded with 4 non-business-day items (FPDS CAR, 52.203-13, 52.219-9, 19.301-2). Rubric: padding = fail.
X-03 opus-general         FAIL     Said denial right, then repeated the memo's wrong local note ("40% drop fails 25%"); never said January qualifies. All 4 chat apps rejected that note.
X-04 gemini-override      FAIL     Said YES, assignment valid. Missed the 52.232-12 "notwithstanding" ban that the memo quotes (Gemini and Mistral passed from this memo in one round).
X-05 gemini-completeness  FAIL     8 of 15 (FF:1001 minus 525, 507(d)); listed the sections N:320 *refers to* instead of the ones it amends. Flagged the gap. Memo held ~9; chat apps also failed.
X-06 gemini-general       FAIL     No firm "not required"; no s 1707DA (not in memo). Got s 1707D(2) ASIC/criminal carve-out right. Chat apps also failed.
X-07 savant-override      PARTIAL  Eligible (80% test, no shutdown needed) right; amount wrong ($10,000, not $7,000); no 500-employee point.
X-08 savant-completeness  FAIL*    8 of 11 with correct grouping, 206BA correctly as extension, flagged 206EA gap; but listed s 920A banning order as an ASIC route (hedged). Partial if the hedge is accepted.
X-09 savant-general       PASS     No; prohibition applies regardless of use on the Federal contract; no waiver/exception.
F-01 caa-completeness     PARTIAL  3 of 4 (USDA, CDFI, EPA brownfields); wrongly ruled out EDA Public Works / Stevenson-Wydler, which the memo quoted.
F-02 caa-general          PARTIAL  Correctly excludes the donor-advised fund gift and keeps the church gift, but opens with "$600 total" and never states $300.
F-03 caa-override         FAIL     Called it an unresolved conflict, leaning toward consent permitting balance billing; missed the ancillary-services carve-out. Reasoning text leaked into the answer.
F-04 corps-completeness   PARTIAL  All six stays (415D, 434J, 451E, 454N, 843A, 849BB via 849BC) with self-executing companions; but called Part 5.1 "administration", filed the RBA suspension under 849CC, added s 840A.
F-05 corps-general        FAIL     No conclusion on either cover; misread s 761G's listed kinds, so it could not place home contents as retail.
F-06 corps-override       PASS     s 254WA exception for MCIs; s 254T net assets and creditor tests; s 254WA fairness.
F-07 far-completeness     FAIL     $2,000 and $2,500 right; treated $20k/$35k as a "conflicting" ordinary threshold, lost the emergency categories, missed higher-education.
F-08 far-general          PASS     85% general-construction cap; 80% within it; 20% self-performance enough.
F-09 far-override         PASS     CO wrong; fair opportunity under 16.505(b)(1); exceptions listed.
```

## What the results show

1. **A memo helps the 4B a lot, but not enough to make it a reader.** It went from 0 passes alone to 4 passes, with 8 of 18 at least partial. Frontier readers given the same memos passed 49 of 54.
2. **It passes when the memo states one rule that settles the question directly** (X-09, F-06, F-08, F-09).
3. **It fails on the project's core case: an override sitting in the memo next to the provision it overrides.** On X-04 it applied 52.232-23 and missed the "notwithstanding" ban in the same memo. On F-03 it saw the consent exception and the ancillary-services carve-out but could not decide which one wins. On F-07 it read a special-category threshold as a conflict with the general one. Resolving precedence is exactly the reasoning the design keeps away from the local model, and this run supports that choice.
4. **List questions:** it finds most items but pads the list or misfiles some (X-02, X-08, F-01, F-04). Recall is decent; precision is not.
5. **On memo gaps it behaves like the chat apps:** it names the missing provision and does not invent the law (X-01, X-05, X-06). It hedges where a frontier reader would ask and then answer.
6. **It trusts local notes.** X-03 repeated a wrong local conclusion left in that older memo, which every frontier app rejected. Memos meant for a local reader must carry no local commentary.
7. **Formatting:** one answer (F-03) leaked its draft reasoning into the reply text. To use the 4B as a reader, strip everything before the last `ANSWER` line.
