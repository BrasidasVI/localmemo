#!/usr/bin/env python3
"""Does the local model send ordinary questions to code and list questions to itself? No research is run.

  python eval/test_routing.py dev|test|answer-key [--model qwen3.5:4b] [--all]
"answer-key" uses the 18 research questions that already carry a category."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
import route_question as rq  # noqa: E402
import run_branches as rb  # noqa: E402
import run_local as rl  # noqa: E402


def load(split: str) -> list[dict]:
    if split != "answer-key":
        return json.loads((ROOT / "eval/route_questions.json").read_text())[split]
    return [{"type": "list" if q["category"] == "completeness" else "ordinary", "question": q["question"]}
            for f in ("cross", "fresh") for q in json.loads((ROOT / f"eval/{f}_questions.json").read_text())["questions"]]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("split", choices=["dev", "test", "answer-key"])
    ap.add_argument("--model", default="qwen3.5:4b")
    ap.add_argument("--all", action="store_true", help="print every question, not only the wrong ones")
    a = ap.parse_args()
    model = rb.Model(a.model, "http://127.0.0.1:11434", 8192, show_fn=rl.ollama_show)
    rows, times = load(a.split), []
    right = {"ordinary": 0, "list": 0}
    words = {"ordinary": 0, "list": 0}
    for r in rows:
        t = time.monotonic()
        got = rq.classify(model, r["question"])
        times.append(time.monotonic() - t)
        ok = got["type"] == r["type"]
        right[r["type"]] += ok
        words[r["type"]] += ("list" if rb.LISTING.search(r["question"]) else "ordinary") == r["type"]
        if a.all or not ok or not got["ok"]:
            print(f"{'ok   ' if ok else 'WRONG'} {r['type']:8} -> {got['type']:8} | {r['question'][:110]} | {got['answer_looks_like']}")
    for kind in right:
        n = sum(r["type"] == kind for r in rows)
        print(f"{kind}: model {right[kind]}/{n}, keyword rule {words[kind]}/{n}")
    print(f"seconds: first {times[0]:.1f}, typical {sorted(times)[len(times) // 2]:.2f}, slowest {max(times):.1f}")


if __name__ == "__main__":
    main()
