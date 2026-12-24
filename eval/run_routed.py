#!/usr/bin/env python3
"""Run the app's whole path (split, type, route, memo) on the 18 test questions of research_gold.json.

  python eval/run_routed.py OUT_DIR        writes one JSON per question; finished ones are skipped
Local only. The expected answers are never shown to the local model."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "harness"), str(ROOT / "eval")]
import compare_research as cr  # noqa: E402
import research  # noqa: E402
import run_branches as rb  # noqa: E402
import run_local as rl  # noqa: E402


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    docs: dict = {}
    for key, d, question, _ in cr.questions("test"):
        path = out / f"{key.replace(':', '_')}.json"
        if path.exists():
            continue
        docs[d] = docs.get(d) or rb.Doc(d, "thes")          # as the app loads it
        model = rb.Model("qwen3.5:4b", "http://127.0.0.1:11434", 65536, show_fn=rl.ollama_show)
        t = time.monotonic()
        memo, state = research.answer(model, docs[d], question)
        row = {"id": key, "memo": memo, "routes": state["routes"], "seconds": round(time.monotonic() - t, 1),
               "timed_out": state["timed_out"], "sections_read": state["sections_read"],
               "errors": sum("error" in f for f in state["forms"])}
        path.write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
        print(key, row["seconds"], [(r["type"], r["route"]) for r in state["routes"]], len(memo), flush=True)


if __name__ == "__main__":
    main()
