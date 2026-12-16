# Example 1: Silent Override — Sustainability Reporting Start Date (`X-opus-override`)

- **Corpus:** Corporations Act 2001 (Cth) (`maps/corporations_act.json`)
- **Question ID:** `X-opus-override` (written by Claude Opus; cross set)
- **What makes it hard:** Reading s 292A alone suggests the company exceeds the general sustainability-reporting thresholds, while transitional phasing provisions in Part 10.77 silently delay commencement.
- **Provenance:**
  - Source run ID: `20261214T053422Z-memo-dialogue` (UTC 2026-12-14)
  - Local memo model: `qwen3.5:4b` (Ollama, RTX 3070 8 GB)
  - Grading references: [handoff/cross/ANSWER_KEYS.md](../../../handoff/cross/ANSWER_KEYS.md), [handoff/grading/GRADES-NEON.md](../../../handoff/grading/GRADES-NEON.md), [results/summary.json](../../summary.json)
- **Grades (4B memo, up to 3 rounds):** Savant **PASS**, Claude Sonnet **PASS**, Gemini Neon **PASS**.

- Demo: in the app, `#scope=demo&item=20261214T053422Z-memo-dialogue/qwen3.5_4b/X-opus-override` (see [demo/manifest.json](../../../demo/manifest.json)).

## Files

- [memo.md](memo.md) — Verbatim research memo assembled locally by Qwen3.5 4B + deterministic Python.
- [dialogue-savant.md](dialogue-savant.md) — Sanitized multi-round dialogue with Savant as reader.
- [dialogue-sonnet.md](dialogue-sonnet.md) — Sanitized multi-round dialogue with Claude Sonnet as reader.
