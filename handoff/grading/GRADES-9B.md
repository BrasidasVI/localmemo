# Qwen3.5 9B memos (MacBook Air M5): reader results, graded 14 Dec 2026

- **Graded by:** Claude, against `handoff/cross/ANSWER_KEYS.md` and `handoff/fresh/ANSWER_KEYS.md`, using the same conventions as the 4B grading. Not blind.
- **Runs (local run logs, git-ignored; summarized in [results/summary.json](../../results/summary.json)):**
  - Cross questions: `runs/20261214T173515Z-memo-dialogue` (8 questions).
  - X-opus-completeness: `runs/20261214T034916Z-memo-dialogue`, an earlier run whose readers were Savant and Opus (no Sonnet).
  - Fresh questions: `runs/20261214T204327Z-memo-dialogue` (9 questions).
- **Readers:** Claude Sonnet and Savant, up to two follow-up rounds, answering only from the memo plus the text they asked for.

## Totals

| Reader | Pass | Partial | Fail |
|---|---|---|---|
| Sonnet (17 questions) | 15 | 2 | 0 |
| Savant (18 questions) | 14 | 4 | 0 |
| Opus (1 question) | 1 | 0 | 0 |
| **All (36 answers)** | **30** | **6** | **0** |

For comparison, the 4B memos scored 33 pass, 3 partial and 0 fail on the same 18 questions (Sonnet and Savant). The 9B took about 6 to 34 minutes per memo, against 5 to 10 minutes for the 4B on the PC.

## Per question

```
X-opus-override sonnet PASS savant PASS
X-opus-general sonnet PASS savant PASS
X-savant-general sonnet PASS savant PASS
X-gemini-override sonnet PASS savant PASS (no 32.412 cite; same convention as 4B grading)
X-savant-override sonnet PASS savant PARTIAL (no 500-employee point; $7,000 not stated)
F-savant-caa2021-general sonnet PASS savant PASS
F-savant-caa2021-override sonnet PARTIAL (right outcome, hedged "probably" pending (b)(3)) savant PASS
F-savant-far-general sonnet PASS savant PASS
F-savant-caa2021-completeness sonnet PASS (all four; transit excluded) savant PARTIAL (declines full list; USDA headings unidentified)
F-savant-far-override sonnet PASS savant PASS
F-savant-far-completeness sonnet PASS savant PASS
F-savant-corporations_act-general sonnet PASS savant PARTIAL (no definite answer on PI cover)
F-savant-corporations_act-override sonnet PASS savant PASS
X-savant-completeness sonnet PARTIAL (all 11 provisions, but omits the 206B(6) foreign-court ground) savant PASS
X-opus-completeness [older run 20261214T034916Z; readers savant+opus, no sonnet] savant PASS opus PASS (adds one working-day EEO item; minor)
X-gemini-general sonnet PASS (audit modification noted but not detailed) savant PARTIAL (cannot say whether the 12-month forward-looking window has expired)
F-savant-corporations_act-completeness sonnet PASS savant PASS (both: all six + extensions; 849BB period not stated)
X-gemini-completeness sonnet PASS savant PASS (all 15 sections, timing and savings clauses right)
```

## Notes

- Every partial is a hedge, not a wrong answer: the reader reached the right outcome but said it could not confirm one element from the memo (for example Savant on the 500-employee threshold, the professional indemnity cover, and the 12-month forward-looking window).
- X-gemini-override: neither reader cited FAR 32.412. Graded the same way as the 4B runs, which did not insist on it.
