# Example 3: Fresh Silent Override — MCI Dividends by a Company Limited by Guarantee (`F-savant-corporations_act-override`)

- **Corpus:** Corporations Act 2001 (Cth) (`maps/corporations_act.json`)
- **Question ID:** `F-savant-corporations_act-override` (written by Savant after the pipeline was built; fresh set, audited in [eval/fresh_questions_audit.md](../../../eval/fresh_questions_audit.md))
- **What makes it hard:** Section 254SA states a blanket prohibition on companies limited by guarantee paying dividends, while s 254WA(1) carves out mutual capital instruments (MCIs), subject to s 254WA(2) fairness and s 254T(1) balance-sheet tests.
- **Provenance:**
  - Source run IDs: `20261214T145409Z-memo-dialogue` (`memo.md`, `sonnet.md`) and `20261214T154852Z-memo-dialogue` (`savant.md`)
  - Local memo model: `qwen3.5:4b` (Ollama, RTX 3070 8 GB)
  - Grading references: [handoff/fresh/ANSWER_KEYS.md](../../../handoff/fresh/ANSWER_KEYS.md), [handoff/grading/GRADES-NEON.md](../../../handoff/grading/GRADES-NEON.md), [results/summary.json](../../summary.json)
- **Grades (4B memo):** Savant **PASS**, Claude Sonnet **PASS**, Gemini Neon **PASS**.

- Demo: in the app, `#scope=demo&item=20261214T145409Z-memo-dialogue/qwen3.5_4b/F-savant-corporations_act-override` (see [demo/manifest.json](../../../demo/manifest.json)).

## Files

- [memo.md](memo.md) — Verbatim research memo assembled locally by Qwen3.5 4B + deterministic Python.
- [dialogue-savant.md](dialogue-savant.md) — Sanitized dialogue with Savant as reader.
- [dialogue-sonnet.md](dialogue-sonnet.md) — Sanitized dialogue with Claude Sonnet as reader.
