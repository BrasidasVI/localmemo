#!/usr/bin/env python3
"""Compare the two routers. `old` = the 68 questions already used (may be tuned on); `new` = untouched ones."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
import route_by_answer as ra  # noqa: E402
import route_question as rq  # noqa: E402
import run_branches as rb  # noqa: E402
import run_local as rl  # noqa: E402


def want(kind: str) -> str:
    return "model" if kind == "list" else "code"


def main() -> None:
    model = rb.Model("qwen3.5:4b", "http://127.0.0.1:11434", 8192, show_fn=rl.ollama_show)
    compound = []
    if sys.argv[1] == "old":
        d = json.loads((ROOT / "eval/route_questions.json").read_text())
        single = [{"kind": x["type"], "question": x["question"]} for x in d["dev"] + d["test"]]
    else:
        d = json.loads((ROOT / "eval/route_answer_questions.json").read_text())
        single, compound = d["single"], d["compound"]
    first = second = joint = split_ok = both = agree = agree_ok = 0
    rules = {"list is best": lambda f: f["best"] == "list", "list and not yes_no": lambda f: f["list"] and not f["yes_no"], "list only": lambda f: f["list"] and not f["yes_no"] and not f["fact"],
             "any list": lambda f: f["list"]}
    score = dict.fromkeys(rules, 0)
    t0 = time.monotonic()
    for x in single:
        w = want(x["kind"])
        a = rq.ROUTES[rq.classify(model, x["question"])["type"]]
        parts = ra.route(model, x["question"])
        f = ra.fits(model, x["question"])
        b = ra.decide(f)
        first += a == w
        second += b == w
        split_ok += len(parts) == 1
        both += {rq.ROUTES[rq.classify(model, p['question'])['type']] for p in parts} == {w}
        agree += a == b
        agree_ok += a == b == w
        joint += len(parts) == 1 and parts[0]["route"] == w
        for n, r in rules.items():
            score[n] += ("model" if r(f) else "code") == w
        if a != w or b != w or len(parts) != 1:
            print(f"{x['kind']:8} first {'ok' if a == w else 'WRONG':5} second {'ok' if b == w else 'WRONG':5} "
                  f"{[k for k, v in f.items() if v is True]} best {f['best']} parts {len(parts)} | {x['question'][:90]}")
    n = len(single)
    print(f"single questions: first router {first}/{n}, sample answers {second}/{n}, kept whole {split_ok}/{n}, "
          f"split then routed right {joint}/{n}, split then first router {both}/{n}, routers agree {agree}/{n} (right {agree_ok})\nrules: {score}\nseconds per question (both): {(time.monotonic() - t0) / n:.1f}")
    counted = routed = wrong_v1 = 0
    for x in compound:
        t = time.monotonic()
        parts = ra.route(model, x["message"])
        s = time.monotonic() - t
        v1 = [rq.ROUTES[rq.classify(model, p["question"])["type"]] for p in parts]
        w = [want(k) for k in x["kinds"]]
        counted += len(parts) == len(w)
        routed += [p["route"] for p in parts] == w
        wrong_v1 += v1 == w
        print(f"\n{x['message'][:110]} [{s:.1f}s] want {w}")
        for p, v in zip(parts, v1):
            print(f"   {p['route']:5} (first router: {v}) {[k for k, ok in p['fits'].items() if ok is True]} {p['question'][:120]}")
    if compound:
        print(f"\ncompound: right number of questions {counted}/{len(compound)}, all routes right {routed}/{len(compound)}, "
              f"same split with the first router {wrong_v1}/{len(compound)}")


if __name__ == "__main__":
    main()
