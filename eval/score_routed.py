#!/usr/bin/env python3
"""Compare two folders of memos on the 18 test questions (see run_routed.py).

  python eval/score_routed.py BEFORE_DIR AFTER_DIR
sections  share of the required sections (research_gold.json) the memo quotes; a section only named in a
          "more sections" list does not count
words     share of the deciding phrases (routed_key_phrases.json) that appear in the memo word for word
order     how close the memo's order is to the best one, 0 to 1: a section counts for its importance (3 decides
          the answer, 1 is background), less the further down it first appears, and nothing if absent
This measures what a reader would find in the memo, not whether a conclusion is right."""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "harness"), str(ROOT / "eval")]
import build_map as bm  # noqa: E402
import compare_research as cr  # noqa: E402

LISTS = re.compile(r"\n#{2,3} (?:Sections read and judged|Open pointers|Other sections marked|More sections that may matter)"
                   r".*?(?=\n#{2,3} |\Z)", re.S)


def quoted(memo: str) -> str:
    """The memo without the question, the rules from the map and the lists of unquoted sections."""
    return LISTS.sub("", "\n" + memo)


def order(gold: list[str], shown: list[str], weight: dict[str, int]) -> tuple[float, int | None]:
    """(normalised discounted gain, place of the best-placed deciding section)."""
    places = cr.ranks(gold, shown)
    w = [weight.get(g, 3) for g in gold]
    got = sum(x / math.log2(p + 1) for x, p in zip(w, places) if p)
    best = sum(x / math.log2(k + 2) for k, x in enumerate(sorted(w, reverse=True)))
    return got / best, min((p for x, p in zip(w, places) if p and x == 3), default=None)


def score(memo: str, gold: list[str], phrases: list[str], weight: dict[str, int]) -> tuple:
    body = quoted(memo)
    shown = [a or b for a, b in re.findall(r"\[([^\]\n]+)\]|^\| \d+ \| ([^|]+?) \|", body, re.M)]
    shown = [k for k in shown if re.search(r"\d", k)]
    if "icro-purchase threshold" in body:
        shown = ["2.101~7" if k == "2.101" else k for k in shown]
    quotes = "\n".join(ln.lstrip("> ") for ln in body.splitlines() if ln.startswith((">", "| ")))
    flat = re.sub(r"\s+", " ", bm.normalize_text(quotes))
    return ([g for g in gold if not any(cr.matches(g, k) for k in shown)],
            [p for p in phrases if re.sub(r"\s+", " ", bm.normalize_text(p)) not in flat],
            *order(gold, shown, weight))


def main() -> None:
    before, after = Path(sys.argv[1]), Path(sys.argv[2])
    data = json.loads((ROOT / "eval/routed_key_phrases.json").read_text())
    keys = data["questions"]
    rows = []
    for qid, _, _, gold in cr.questions("test"):
        name = f"{qid.replace(':', '_')}.json"
        if not (after / name).exists():
            continue
        row = [qid]
        for folder in (before, after):
            j = json.loads((folder / name).read_text())
            lost, unsaid, near, first = score(j["memo"], gold, keys[qid], data["importance"].get(qid, {}))
            row.append((1 - len(lost) / len(gold), 1 - len(unsaid) / len(keys[qid]), j["seconds"], len(j["memo"]), lost, unsaid, near, first))
        row.append("+".join(r["route"] for r in j.get("routes") or []))
        rows.append(row)
        b, a = row[1], row[2]
        print(f"{qid:42} {row[3]:12} sections {b[0]:4.0%} -> {a[0]:4.0%}  words {b[1]:4.0%} -> {a[1]:4.0%}  "
              f"order {b[6]:.2f} -> {a[6]:.2f} (first deciding section: {b[7]} -> {a[7]})  "
              f"{b[2]:4.0f}s -> {a[2]:4.0f}s  {b[3]:6} -> {a[3]:6} chars")
        for label, x in (("before", b), ("after", a)):
            if x[4] or x[5]:
                print(f"      missing {label}: {x[4]} {x[5]}")
    n = len(rows)
    closer = [(r[2][6] > r[1][6] + 0.005) - (r[1][6] > r[2][6] + 0.005) for r in rows]
    print(f"closer to the best order: after {closer.count(1)}, before {closer.count(-1)}, tied {closer.count(0)}")
    for i, name in ((0, "sections"), (1, "words"), (6, "order"), (2, "seconds"), (3, "chars")):
        print(f"mean {name}: {sum(r[1][i] for r in rows) / n:.2f} -> {sum(r[2][i] for r in rows) / n:.2f}")


if __name__ == "__main__":
    main()
