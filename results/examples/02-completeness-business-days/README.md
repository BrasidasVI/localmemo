# Example 2: Completeness Listing — Every Business-Day Notice Deadline (`X-opus-completeness`)

- **Corpus:** Federal Acquisition Regulation (`maps/far.json`)
- **Question ID:** `X-opus-completeness` (written by Claude Opus; cross set)
- **What makes it hard:** Five separate business-day reporting/notice obligations are scattered across unrelated FAR Part 52 clauses. Savant reading the whole FAR in context **failed** this question (found 3/5 after 63 minutes), and every local model failed when answering directly. From LocalMemo's verbatim memos, **every reader passed** (10/10 dialogues across 4B and 9B memos, plus 4/4 consumer chat apps in 1 round).
- **Provenance:**
  - Source run ID: `20261214T053422Z-memo-dialogue` (UTC 2026-12-14)
  - Local memo model: `qwen3.5:4b` (Ollama, RTX 3070 8 GB)
  - Grading references: [handoff/cross/ANSWER_KEYS.md](../../../handoff/cross/ANSWER_KEYS.md), [handoff/grading/CROSS_FRONTIER.md](../../../handoff/grading/CROSS_FRONTIER.md), [handoff/grading/GRADES.md](../../../handoff/grading/GRADES.md), [results/summary.json](../../summary.json)
- **Grades (4B memo):** Savant **PASS**, Claude Sonnet **PASS**, Gemini Neon **PASS** (1-round consumer chat apps: ChatGPT/Gemini/Z Chat/Mistral all **PASS**).

- Demo: in the app, `#scope=demo&item=20261214T053422Z-memo-dialogue/qwen3.5_4b/X-opus-completeness` (see [demo/manifest.json](../../../demo/manifest.json)).

## Files

- [memo.md](memo.md) — Verbatim research memo + instance table assembled locally by Qwen3.5 4B + deterministic Python.
- [dialogue-savant.md](dialogue-savant.md) — Sanitized dialogue with Savant as reader (passed in 1 round).
- [dialogue-sonnet.md](dialogue-sonnet.md) — Sanitized dialogue with Claude Sonnet as reader (passed in 2 rounds).
