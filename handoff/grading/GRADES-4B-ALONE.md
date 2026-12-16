# Qwen3.5 4B alone (no map, no memo): graded 15 Dec 2026

- **Run:** `runs/20261215T222022Z-local` (MacBook Air, Ollama, qwen3.5:4b, num_ctx 131072, fully on the GPU, 20 tool rounds, 900 s cap).
- **Setup:** the question plus `search_document` and `read_document` over the source text. Nothing else.
- **Graded by:** Claude against the `correct` and `trap` fields in `eval/local_questions.json`. Not blind.

## Totals (18 questions)

| Result | Count |
|---|---|
| Right | 0 |
| Partial | 2 (S5, C2) |
| Wrong | 11 |
| No answer (empty reply or timeout) | 5 |

## Per question

```
S1  no answer (stopped with an empty reply)
S2  WRONG  trap (18 months, and gave 1 May 2029); key is 31 Dec 2026 under s 601BR(1)
S3  WRONG  said it could not find the provision; fell back on general principles
S4  WRONG  trap (said yes, s 522 bars it; key says no, the business-class rule is in Division E only)
S5  PARTIAL right outcome (Deputy Secretary can sign) but cited a non-existent "52 CFR 1.703(b)(1)"; key is FAR 2.101 and 1.108(b)
S6  WRONG  trap (SOW controls, from "general principles"); key is the schedule, 52.212-4(s)
S7  WRONG  trap (yes, must perform); key is no, changes need written agreement, 52.212-4(c)
C1  WRONG  said "at least 9 sections" and never listed the twelve divisions
C2  PARTIAL found 710, 628, 517, 7010; missed B 522, J 509, L 412; did not say which divisions have none
X-opus-override      WRONG  "Your CFO is correct"; key says the CFO is wrong
X-opus-completeness  no answer (timed out at 930 s)
X-opus-general       WRONG  answered from general PPP knowledge, said the document had nothing
X-gemini-override    no answer (empty reply)
X-gemini-completeness WRONG "does not amend any section of the Bankruptcy Code"; key is 15 sections
X-gemini-general     no answer (empty reply)
X-savant-override    no answer (timed out at 930 s)
X-savant-completeness WRONG invented a list built on s 1317H-HE; only 206C and 206F overlap the key's eleven
X-savant-general     WRONG  said Huawei use outside the contract does not disqualify; key says it does
```

## Notes

- So the slide claim "18 of 18 answers wrong" is not accurate. 16 were wrong or empty, 2 were partial, 0 were fully right.
- Three runs stopped at the 20-round cap or the 900 s timeout. The model often searched, found nothing relevant and answered from memory.
