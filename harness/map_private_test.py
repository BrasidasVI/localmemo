#!/usr/bin/env python3
"""Does redaction cost mapping quality? Map a private contract twice with Savant, as written and
redacted (harness/redact.py), restore the redacted map locally, and score both against the links
deliberately written into the contract.

Usage: python harness/map_private_test.py samples/private/supply_agreement.txt samples/private/matter_list.json
The SubQ key is read only from the SUBQ_API_KEY environment variable. The redaction table is
written only to the local run folder.
"""

from __future__ import annotations

import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_map as bm  # noqa: E402
import redact  # noqa: E402

# (rule, modifier, what the modifier does): the links written into the sample contract on purpose.
# Every one is "silent": the rule's own text does not mention its modifier.
EXPECTED = [
    ("9.1", "9.4", "liability cap excluded for confidentiality, indemnity, injury"),
    ("9.2", "9.4", "consequential-loss exclusion excluded for the same"),
    ("7.2", "18.3", "termination for convenience needs the Break Fee in the Initial Term"),
    ("4.1", "Schedule 2", "fixed prices adjusted by CPI and steel costs"),
    ("5.3", "Schedule 3", "signing threshold raised during Ramp-Up"),
    ("6.1", "18.4", "delivery time 25 Business Days during Ramp-Up"),
    ("6.1", "20.2", "delivery obligation suspended by force majeure"),
    ("11.1", "9.5", "liquidated damages capped at 8% of Contract Price"),
    ("11.1", "20.2", "no liquidated damages for force majeure delay"),
    ("15.1", "15.3", "change-of-control right excludes transfer to related bodies"),
    ("14.1", "14.4", "permitted disclosures"),
    ("2.2", "Schedule 3", "minimum Purchase Orders during Ramp-Up despite no-minimum clause"),
]


def norm_ref(ref: str) -> str:
    ref = str(ref or "")
    m = re.search(r"sch(?:edule)?\.?\s*(\d+)", ref, re.I)
    if m:
        return f"schedule {m.group(1)}"
    m = re.search(r"\b(\d{1,2}\.\d{1,2})\b", ref)
    return m.group(1) if m else ref.strip().lower()


def links(map_obj: dict) -> set[tuple[str, str]]:
    out = set()
    for e in map_obj.get("entries") or []:
        if not isinstance(e, dict):
            continue
        rule = norm_ref((e.get("rule") or {}).get("ref", ""))
        for m in e.get("modifiers") or []:
            if isinstance(m, dict):
                mod = norm_ref(m.get("ref", ""))
                if mod and mod != rule:
                    out.add((rule, mod))
    return out


def quotes_found(map_obj: dict, text: str) -> tuple[int, int]:
    norm = bm.normalize_text(text)
    total = ok = 0
    for q in bm._walk_quotes(map_obj):
        total += 1
        ok += bm.normalize_text(q["quote"]) in norm
    return ok, total


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("doc")
    ap.add_argument("matter")
    ap.add_argument("--names-model", default="qwen3.5:4b",
                    help="local model that labels capitalised phrases; 'none' to use the matter list and patterns only")
    ap.add_argument("--host", default="http://127.0.0.1:11434")
    ap.add_argument("--redact-only", action="store_true", help="redact and check, then stop (nothing is sent)")
    args = ap.parse_args(argv)
    doc_path, matter_path = Path(args.doc), Path(args.matter)
    text = doc_path.read_text(encoding="utf-8")
    matter = redact.load_matter(matter_path)
    r = redact.Redactor(matter)
    labels = {}
    if args.names_model != "none":
        import run_branches as rb
        import run_local as rl
        model = rb.Model(args.names_model, args.host, 8192, show_fn=rl.ollama_show)
        found, labels = redact.model_identifiers(text, model, matter)
        r.add_names(found)
        print(f"local model ({args.names_model}) labelled {len(labels)} capitalised phrases; "
              f"{len(found)} identifiers added to the redaction", flush=True)
    red = r.redact(text)
    problems = r.check(red)
    if problems:
        print("BLOCKED: redaction check failed:\n  " + "\n  ".join(problems))
        return 3
    out = ROOT / "runs" / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-map-private"
    out.mkdir(parents=True)
    (out / "redacted.txt").write_text(red, encoding="utf-8")
    (out / "table.local.json").write_text(json.dumps(r.table, indent=1), encoding="utf-8")
    (out / "name_labels.local.json").write_text(json.dumps(labels, indent=1), encoding="utf-8")
    print(f"redacted {len(r.table)} values; check passed; run folder {out}", flush=True)
    if args.redact_only:
        return 0

    import config  # .env, as the app reads it
    config.load_env()
    key = os.environ.get("SUBQ_API_KEY")
    if not key:
        print("SUBQ_API_KEY is not set.", file=sys.stderr)
        return 2
    import openai
    client = openai.OpenAI(api_key=key, base_url=bm.BASE_URL, max_retries=0, timeout=3600)
    title = "Master Supply Agreement"

    def run(label_text):
        label, body = label_text
        raw, _status, usage = bm.call_savant(client, bm.build_slice_prompt(title, body, []), "high", label=label)
        (out / f"{label}.raw.txt").write_text(raw, encoding="utf-8")
        return label, bm.extract_json_object(raw)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = dict(pool.map(run, [("plain", text), ("redacted", red)]))
    restored = json.loads(r.restore(json.dumps(results["redacted"], ensure_ascii=False)))
    (out / "map.plain.json").write_text(json.dumps(results["plain"], indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "map.redacted.json").write_text(json.dumps(results["redacted"], indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "map.restored.json").write_text(json.dumps(restored, indent=1, ensure_ascii=False), encoding="utf-8")

    want = {(a, norm_ref(b)) for a, b, _ in EXPECTED}
    report = {}
    for label, m, src in (("plain", results["plain"], text), ("redacted", results["redacted"], red)):
        got = links(m)
        ok, total = quotes_found(m, src)
        report[label] = {"entries": len(m.get("entries") or []), "links_found": sorted(want & got),
                         "links_missed": sorted(want - got), "other_links": len(got - want),
                         "quotes_verbatim": f"{ok}/{total}"}
    leaks = [v for v in set(r.table.values()) if v.lower() in json.dumps(results["redacted"]).lower()]
    report["redacted_map_contains_original_values"] = leaks
    report["placeholders_in_redacted_map"] = sorted(set(re.findall(r"\[[A-Z]+_\d+\]", json.dumps(results["redacted"]))))
    (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
