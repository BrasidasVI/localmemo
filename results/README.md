# Curated Research Results (`results/`)

Because raw run logs in `runs/` are git-ignored (large transcripts and local environment logs), this directory commits a **sanitized, machine-readable, self-contained** evidence pack verifying every headline claim in [README.md](../README.md) and [docs/RESEARCH.md](../docs/RESEARCH.md).

## Contents

- **[summary.json](summary.json):** Complete structured scorecard for all 3 corpora, all 18 evaluation questions (9 cross + 9 fresh) across 4B memos (3 readers), 9B memos, frontier whole-document baselines, and 1-round consumer chat apps, plus redaction test metrics and verified aggregate totals.
- **[redaction-report.json](redaction-report.json):** Sanitized output of `harness/map_private_test.py` on the fictional [samples/private/supply_agreement.txt](../samples/private/supply_agreement.txt) (12/12 planted override links found redacted vs. 11/12 plain; 240/240 verbatim quotes restored; 0 leaks).
- **Worked end-to-end examples (`examples/`):**
  1. [01-silent-override-sustainability/](examples/01-silent-override-sustainability/README.md) — Corporations Act sustainability-reporting transitional delay (`X-opus-override`).
  2. [02-completeness-business-days/](examples/02-completeness-business-days/README.md) — FAR 5 business-day notice obligations (`X-opus-completeness`).
  3. [03-fresh-override-mci-dividend/](examples/03-fresh-override-mci-dividend/README.md) — Corporations Act MCI dividend carve-out (`F-savant-corporations_act-override`).

## Sanitization Rules

Every file copied from `runs/` into `results/` had absolute local paths rewritten to repo-relative paths and was verified free of `/home/` paths, hostnames, or secrets, while preserving run IDs and UTC timestamps for provenance. Consistency and hygiene are checked automatically by [tests/test_public_docs.py](../tests/test_public_docs.py).
