# Fictional Private-Document Test Fixtures (`samples/private/`)

> **Important:** Every company name, person name, street address, email address, phone number, bank account, ABN/identifier, dollar amount, and contract term in this directory is **100% fictional**.

These files were authored solely to test local redaction (`harness/redact.py`), local-model name classification (`harness/name_classify.py`), and redacted vs. plain whole-document mapping (`harness/map_private_test.py`) without using any real client data or personal information.

## Files

- `supply_agreement.txt` — A synthetic commercial supply agreement containing 12 intentionally planted silent-override links.
- `matter_list.json` — Fictional party/person names and aliases simulating a law firm's matter list.
- `capitalised_truth.json` — Ground-truth labels for 104 capitalised phrases in `supply_agreement.txt` (identifiers vs. defined terms, job titles, and public names).
- `supply_agreement.labels-qwen3.5_4b.json` & `supply_agreement.labels-qwen3.5_9b.json` — Local Qwen3.5 4B and 9B classification outputs against `capitalised_truth.json`.
