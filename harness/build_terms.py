#!/usr/bin/env python3
"""Ask Savant for each document's search vocabulary: concept families with every wording,
defined term, abbreviation and acronym, slice by slice. Question-agnostic.

Usage: python harness/build_terms.py <doc_id> [--parallel 2] [--resume]
Reuses maps/.work/<doc_id>/outline.json from build_map.py, so slices match the map build.
Writes maps/.work/<doc_id>/terms-NN.json per slice and maps/<doc_id>.terms.json merged.
The API key is read only from the SUBQ_API_KEY environment variable.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_map as bm  # noqa: E402


def build_terms_prompt(title: str, text: str, slice_parts: list[dict]) -> str:
    part_lines = "\n".join(f"- {p.get('id', '')}: {p.get('title', '')}" for p in slice_parts)
    return f"""You are building a search vocabulary for a very long legal document, so that a reader who
does not know the document's wording can still find every relevant provision with plain text search.
The WHOLE document is below. Cover ONLY the provisions inside these parts:
{part_lines}

Return ONLY a JSON object:
{{
  "concepts": [
    {{
      "label": "short plain-English name (at most 8 words)",
      "variants": ["every wording THIS document uses for the concept, exactly as written"],
      "plain": ["wordings a non-lawyer would use that may not appear in the document"],
      "acronyms": [{{"short": "CSF", "long": "crowd-sourced funding"}}],
      "defined_at": "provision reference where the document defines the term, or empty"
    }}
  ]
}}

Rules:
- Prefer breadth: 100 to 250 concepts for these parts. Include obligations, prohibitions, thresholds,
  entities, roles, documents, events, deadlines, funding restrictions and procedures.
- variants must be short (1 to 6 words) and appear verbatim in the document. Include singular and
  defined-term forms, older and newer names, and the document's own shorthand.
- Put every abbreviation and acronym with its expansion in acronyms.
- plain lists everyday words for the concept (for example "crowdfunding" for crowd-sourced funding).
- Return only JSON.

<document title="{title}">
{text}
</document>
"""


def build_situations_prompt(title: str, text: str, slice_parts: list[dict]) -> str:
    part_lines = "\n".join(f"- {p.get('id', '')}: {p.get('title', '')}" for p in slice_parts)
    return f"""You are building a lay-to-legal thesaurus for a very long legal document. People describe
their problems in everyday words; the document uses its own terms. The WHOLE document is below.
Cover ONLY the provisions inside these parts:
{part_lines}

Return ONLY a JSON object:
{{
  "concepts": [
    {{
      "label": "a realistic situation or question, in everyday words (one sentence)",
      "plain": ["everyday words and phrases people would use for this situation"],
      "variants": ["the exact words THIS document uses for the matter, verbatim, 1 to 6 words each"],
      "acronyms": [{{"short": "CSF", "long": "crowd-sourced funding"}}],
      "defined_at": "a provision reference that governs the situation"
    }}
  ]
}}

Rules:
- 80 to 150 situations for these parts: what owners, managers, employees, contractors, officials
  and advisers actually ask about. Include situations where a rule elsewhere in the document
  changes the obvious answer.
- variants must appear verbatim in the document. plain must be words a non-lawyer would use.
- Return only JSON.

<document title="{title}">
{text}
</document>
"""


def parse_terms(text: str) -> dict:
    try:
        obj = bm.extract_json_object(text)
    except ValueError:
        obj = None
    if isinstance(obj, dict) and isinstance(obj.get("concepts"), list):
        return obj
    concepts = bm.salvage_array(text, "concepts")
    if not concepts:
        raise ValueError("no concepts list found")
    return {"concepts": concepts, "salvaged": True}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("doc_id")
    ap.add_argument("--effort", choices=["low", "high", "max"], default="high")
    ap.add_argument("--parallel", type=int, default=2)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--kind", choices=["terms", "situations"], default="terms")
    args = ap.parse_args(argv)

    documents = bm.load_scenario().get("documents") or {}
    if args.doc_id not in documents:
        raise SystemExit(f"Unknown document id {args.doc_id!r}")
    title = documents[args.doc_id].get("title", args.doc_id)
    text = (bm.EXTRACT_DIR / f"{args.doc_id}.txt").read_text(encoding="utf-8")
    work = bm.MAPS_DIR / ".work" / args.doc_id
    outline = json.loads((work / "outline.json").read_text(encoding="utf-8"))
    parts = [p for p in outline.get("parts") or [] if isinstance(p, dict)]
    bm.choose_part_offsets(parts, bm.QuoteLocator(text))
    slices = bm.plan_slices(parts, bm.default_max_slices(len(text)), len(text))

    import config  # .env, as the app reads it
    config.load_env()
    key = os.environ.get("SUBQ_API_KEY")
    if not key:
        print("SUBQ_API_KEY is not set.", file=sys.stderr)
        return 2
    import openai
    client = openai.OpenAI(api_key=key, base_url=bm.BASE_URL, max_retries=0, timeout=3600)
    stats = {"input_tokens": 0, "output_tokens": 0}
    lock = threading.Lock()
    started = time.monotonic()

    def job(n: int, slice_parts: list[dict]):
        path = work / f"{args.kind}-{n:02d}.json"
        if args.resume and path.exists():
            print(f"TERMS {n}/{len(slices)}: reusing {path.name}", flush=True)
            return n, json.loads(path.read_text(encoding="utf-8"))
        print(f"TERMS {n}/{len(slices)}: {len(slice_parts)} parts ...", flush=True)
        try:
            make = build_terms_prompt if args.kind == "terms" else build_situations_prompt
            obj = bm.call_json(client, make(title, text, slice_parts), args.effort,
                               f"TERMS {n}", stats, lock, parser=parse_terms, raw_path=path)
        except Exception as exc:  # noqa: BLE001 - one slice must not stop the rest
            print(f"  TERMS {n}: failed ({type(exc).__name__}: {exc})", flush=True)
            return n, None
        if isinstance(obj, dict):
            path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  TERMS {n}: {len(obj.get('concepts') or [])} concepts", flush=True)
        return n, obj

    results: dict[int, dict] = {}
    with ThreadPoolExecutor(max_workers=min(4, max(1, args.parallel))) as pool:
        futures = [pool.submit(job, n, sp) for n, sp in enumerate(slices, 1)]
        for fut in as_completed(futures):
            n, obj = fut.result()
            if obj:
                results[n] = obj

    concepts = []
    for n in sorted(results):
        for c in results[n].get("concepts") or []:
            if isinstance(c, dict) and c.get("label"):
                c["slice"] = n
                concepts.append(c)
    out = {"doc_id": args.doc_id, "model": bm.MODEL, "slices": len(slices),
           "slices_ok": len(results), "concepts": concepts, "stats": stats,
           "seconds": round(time.monotonic() - started, 1)}
    path = bm.MAPS_DIR / f"{args.doc_id}.{args.kind}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {path}: {len(concepts)} concepts from {len(results)}/{len(slices)} slices, "
          f"{out['seconds']} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
