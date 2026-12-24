#!/usr/bin/env python3
"""Score the type router next to the first router. No research is run.
  python eval/test_routing_by_type.py used|original|new|dev|unclear
used: questions seen in earlier router tests (may be tuned on). original: the 18 research questions."""
from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
import route_by_type as rt  # noqa: E402
import route_question as rq  # noqa: E402
import run_branches as rb  # noqa: E402
import run_local as rl  # noqa: E402

# Labelled "ordinary" earlier; under the one-or-several rule it is a list.
RELABELLED = {"What do I have to prove to get my retainer back?"}


def read(name: str) -> dict:
    return json.loads((ROOT / f"eval/{name}.json").read_text())


def load(which: str) -> tuple[list[tuple[str, str]], list[tuple[str, list[str]]]]:
    if which == "original":
        return [("model" if q["category"] == "completeness" else "code", q["question"])
                for f in ("cross", "fresh") for q in read(f"{f}_questions")["questions"]], []
    if which == "new":
        d = read("route_type_questions")
        return [(rt.ROUTES[x["type"]], x["question"]) for x in d["single"]], [(x["message"], x["routes"]) for x in d["compound"]]
    a, b = read("route_questions"), read("route_answer_questions")
    single = [("model" if x["type"] == "list" or x["question"] in RELABELLED else "code", x["question"]) for x in a["dev"] + a["test"]]
    single += [("model" if x["kind"] == "list" else "code", x["question"]) for x in b["single"]]
    return single, [(x["message"], ["model" if k == "list" else "code" for k in x["kinds"]]) for x in b["compound"]]


def parts_line(got: list[dict]) -> str:
    return "\n".join(f"     {p['route']:5} {p['type']}: {p['question'][:110]}" for p in got)


def unclear(model: "rb.Model", which: str) -> None:
    """Are vague questions flagged, clear ones not, and split-out questions read with their message?"""
    d = read("route_unclear_questions")
    vague = d["vague_dev" if which == "dev" else "vague"]
    got = [(q, rt.route(model, q)) for q in vague]
    for q, r in got:
        if r[0]["route"] != "ask":
            print(f"missed vague: {q} -> {r[0]['type']}")
    print(f"vague flagged: {sum(r[0]['route'] == 'ask' for _, r in got)}/{len(vague)}")
    if which == "dev":
        return
    ok = flagged = 0
    for x in d["clear"]:
        r = [p["route"] for p in rt.route(model, x["question"])]
        flagged += "ask" in r
        ok += r == [x["route"]]
        if r != [x["route"]]:
            print(f"clear, want {x['route']}: {x['question']} -> {r}")
    print(f"short clear: routed right {ok}/{len(d['clear'])}, wrongly flagged {flagged}/{len(d['clear'])}")
    orig = {q["id"]: q["question"] for f in ("cross", "fresh") for q in read(f"{f}_questions")["questions"]}
    sets = {"new combined": [(x["message"], x["routes"]) for x in d["compound"]],
            "second combined": [(x["message"], x["routes"]) for x in d["combined_2"]],
            "original combined": [(orig[k], v) for k, v in d["original_parts"].items()]}
    for name, rows in sets.items():
        counts = right = bare = total = lost = 0
        for m, w in rows:
            r = rt.route(model, m)
            total += len(w)
            counts += len(r) == len(w)
            if len(r) == len(w):
                lost += sum(p["route"] == "code" and x == "model" for p, x in zip(r, w))
                right += sum(p["route"] == x for p, x in zip(r, w))
                bare += sum(rt.ROUTES[rt.classify(model, p["question"])["type"]] == x for p, x in zip(r, w))
            if [p["route"] for p in r] != w:
                print(f"{name}, want {w}: {m[-130:]}\n{parts_line(r)}")
        print(f"{name}: right number of questions {counts}/{len(rows)}; questions routed right with the message attached "
              f"{right}/{total}, without it {bare}/{total}; lists sent to code {lost}")


def main() -> None:
    model = rb.Model("qwen3.5:4b", "http://127.0.0.1:11434", 8192, show_fn=rl.ollama_show)
    if sys.argv[1] in ("dev", "unclear"):
        return unclear(model, sys.argv[1])
    single, compound = load(sys.argv[1])
    right = {"type router": Counter(), "type router after splitting": Counter(), "first router": Counter()}
    total, secs, flagged = Counter(w for w, _ in single), [], 0
    for w, q in single:
        t = time.monotonic()
        parts = rt.route(model, q)
        secs.append(time.monotonic() - t)
        whole = rt.classify(model, q)
        a = rt.ROUTES[whole["type"]]
        b = next((r for r in ("ask", "model") if any(p["route"] == r for p in parts)), "code")
        c = rq.ROUTES[rq.classify(model, q)["type"]]
        flagged += b == "ask"
        for name, got in zip(right, (a, b, c)):
            right[name][w] += got == w
        if not a == b == c == w:
            print(f"want {w:5} type {a:5} split {b:5} first {c:5} | {whole['type']}{'' if whole['ok'] else ' (unreadable)'}"
                  f" {[p['type'] for p in parts] if len(parts) > 1 else ''} | {q[:95]}")
    for name, r in right.items():
        print(f"{name:28} code questions {r['code']}/{total['code']}, list questions {r['model']}/{total['model']}")
    print(f"clear questions wrongly flagged as unclear: {flagged}/{len(single)}")
    print(f"typical seconds, split + type: {sorted(secs)[len(secs) // 2]:.2f}")
    n = ok = 0
    for m, w in compound:
        parts = rt.route(model, m)
        got = [p["route"] for p in parts]
        n += len(got) == len(w)
        ok += got == w
        if got != w:
            print(f"compound want {w}: {m[:100]}\n" + "\n".join(f"     {p['route']:5} {p['type']}: {p['question'][:100]}" for p in parts))
    if compound:
        print(f"compound: right number of questions {n}/{len(compound)}, every route right {ok}/{len(compound)}")


if __name__ == "__main__":
    main()
