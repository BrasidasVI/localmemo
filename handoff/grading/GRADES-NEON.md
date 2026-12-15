# Qwen3.5 4B memos: reader `neon` results, graded 15 Dec 2026

- **Not blind, and not independent.** The reader (Gemini Neon) graded its own answers, and the grader saw the answer keys. A second grader (Claude) graded the same 18 answers without seeing Neon's grades. The two agreed on 17 of 18. The one disagreement is settled below in favour of the stricter grade.
- **Graded against:** `handoff/cross/ANSWER_KEYS.md` and `handoff/fresh/ANSWER_KEYS.md`, using the same conventions as `GRADES-9B.md`.
- **Runs (local run logs, git-ignored; summarized in [results/summary.json](../../results/summary.json)):** `runs/20261215T173223Z-memo-dialogue`, `20261215T173224Z-memo-dialogue`, `20261215T173225Z-memo-dialogue`, `20261215T180542Z-memo-dialogue`, `20261215T185825Z-memo-dialogue`.
- **Reader:** `neon` (up to 3 rounds), answering only from the 4B memo plus the verbatim text it asked for.

## Totals

| Set | Pass | Partial | Fail |
|---|---|---|---|
| Cross (9 questions) | 8 | 1 | 0 |
| Fresh (9 questions) | 8 | 1 | 0 |
| **Neon total (18 answers)** | **16** | **2** | **0** |

Neon first graded itself 17 / 1 / 0. The independent grader marked F-savant-caa2021-completeness a partial. Neon agreed the case is borderline and accepted the lower grade, because it was grading its own work.

## All three readers (4B memos, 18 questions each, 54 answers)

| Reader | Pass | Partial | Fail |
|---|---|---|---|
| Claude Sonnet + Savant (36 answers) | 33 | 3 | 0 |
| Gemini Neon (18 answers) | 16 | 2 | 0 |
| **All 3 readers (54 answers)** | **49** | **5** | **0** |

Differences of one question between readers are too small to rank them.

## Per question

| Question | Grade | Rubric points met, and any hedge or extra |
|---|---|---|
| X-opus-override | Pass | No report for the year from 1 July 2026. Uses the s 296B(2) test ($200m / $500m / 250 employees, any two), finds none met, and says it first applies from 1 July 2027. |
| X-opus-completeness | Pass | All five business-day obligations (SAM name change 1, Kaspersky 3, covered telecom 1, FASCSA 3, inversion 5) and the three 10-day follow-ups. The Government-side and working-day items are listed as excluded, not as obligations. |
| X-opus-general | Pass | December denial correct and January 2021 application qualifies. Compares against Q3 or Q4 2019, uses Q4 2020 only from 1 January 2021, and shows 15%, 20%, 22.5% and 40%. |
| X-gemini-override | Pass | No. Cites 32.412 and 52.232-12(l) ("Notwithstanding any other terms") overriding 52.232-23. Says repaying the advance does not lift the bar. |
| X-gemini-completeness | Pass | All 15 sections in both divisions, the SBA-determination effective date for the 5 Division N amendments, 1-year versus 2-year sunsets, and the Subchapter V-only savings rule for s 365(d). |
| X-gemini-general | **Partial** | Right on all the foundational points: no mandatory report, s 1707DA opt-in available, two declarations, Scope 1 and 2 exposed. Omits the s 1707C "reasonable steps" change to the directors' declaration (says that text is missing). Hedges on whether the 12-month s 1707D(4) window has expired. The rubric lists both as partial. |
| X-savant-override | Pass | Company qualifies for Q1 2021 with no shutdown order (75% is under 80%), the threshold is 500, and the maximum is $7,000 per employee for the quarter. |
| X-savant-completeness | Pass | All 11 provisions, with 206B automatic, 206C to 206EAB court, 206F to 206GAA ASIC. 206BA is treated as an extension only. |
| X-savant-general | Pass | No, even though the Huawei equipment is used only commercially. States no exception or waiver applies. |
| F-savant-caa2021-completeness | **Partial** (borderline) | Names all four covered programs (USDA, EDA, CDFI, EPA). It also adds a section on two Division L items (infrastructure and transit grants) that the key says are not covered. They are labelled "not phrased as a 10% requirement" and left out of the total of 15. The rubric fails an answer that "adds two or more non-covered programs such as … transit provisions". The two graders disagreed (Neon: pass; independent grader: partial). Settled as partial. A strict reading could make it a fail. |
| F-savant-caa2021-general | Pass | $300 deductible. Church gift counts, donor-advised fund gift excluded, $600 joint cap explained. |
| F-savant-caa2021-override | Pass | No balance billing. Radiology is an ancillary service, so the notice-and-consent exception does not apply. Limited to in-network cost-sharing. |
| F-savant-corporations_act-completeness | Pass | All six stay regimes (s 415D, 434J, 451E, 454N, 843A, 849BB), each with its self-executing extension. Also lists court-order powers; none is wrongly counted as a stay. |
| F-savant-corporations_act-general | Pass | Home contents: retail client, FSG and PDS needed. Professional indemnity: not a listed kind, so wholesale, no FSG or PDS required. |
| F-savant-corporations_act-override | Pass | Not an absolute bar. s 254WA(1) carve-out for an MCI mutual entity, plus s 254T and s 254WA(2) fairness and creditor conditions. |
| F-savant-far-completeness | Pass | $10,000 ordinary, $2,000 construction, $2,500 services, $20,000 / $35,000 for the contingency categories (construction excluded), and $10,000 or higher for universities and research nonprofits. |
| F-savant-far-general | Pass (hedged) | Concludes 80% subcontracting is permissible under the 85% general-construction limit, and notes the 75% special-trade case. Opens with "it depends primarily on the NAICS code" although the question says general contractor, so it hedges where it could have committed. |
| F-savant-far-override | Pass | The contracting officer is wrong. Fair opportunity is required for an order over the micro-purchase threshold. The Part 6 exemption does not remove it, and a statutory exception could justify a single-awardee order. |

## Notes

- Both partials are borderline in different directions. X-gemini-general is a rubric partial on two named secondary points. F-savant-caa2021-completeness is a close call between pass, partial and fail.
- If the Division L case were graded as a fail, Neon would be 16 pass, 1 partial, 1 fail, and the three-reader total 49 pass, 4 partial, 1 fail.
- The answers narrate the reader's reading and list what is missing from the memo. They are longer than the other readers' answers.
