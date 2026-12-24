#!/usr/bin/env python3
"""Score the code-only ranker (harness/rank_sections.py) against eval/research_gold.json.

  python eval/compare_research.py dev|test [--thes] [--w text=1 --w map=0.7]
Prints, per question, the rank of each required section, and the share found in the first 10, 20 and 40."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
import rank_sections as rs  # noqa: E402
import run_branches as rb  # noqa: E402

CUTS = (10, 20, 40)


def family(key: str) -> str:
    return key.split("~")[0]


def matches(want: str, key: str) -> bool:
    return any(key == w if "~" in w or w == "2.101" else family(key) == w for w in want.split("|"))


def ranks(gold: list[str], shown: list[str]) -> list[int | None]:
    """Place of each required section in a list of shown keys; parts of one section count as one place."""
    order: dict[str, int] = {}
    for k in shown:
        order.setdefault(family(k), len(order) + 1)
    return [next((order[family(k)] for k in shown if matches(g, k)), None) for g in gold]


def questions(split: str) -> list[tuple[str, str, str, list[str]]]:
    out, files = [], {}
    for key, gold in json.loads((ROOT / "eval/research_gold.json").read_text())[split].items():
        f, qid = key.split(":", 1)
        files.setdefault(f, json.loads((ROOT / f"eval/{f}_questions.json").read_text())["questions"])
        q = next(x for x in files[f] if x["id"] == qid)
        out.append((key, q["doc"], q["question"], gold))
    return out


_rankers: dict = {}


def ranker(doc_id: str, thes: bool) -> rs.Ranker:
    if (doc_id, thes) not in _rankers:
        doc = rb.Doc(doc_id, "thes" if thes else "")
        entries = json.loads((ROOT / f"maps/{doc_id}.json").read_text())["entries"]
        _rankers[doc_id, thes] = rs.Ranker(doc, entries)
    return _rankers[doc_id, thes]


def recall(rows: list[list[int | None]], k: int) -> float:
    """Mean over questions of the share of required sections within the first k."""
    return sum(sum(r is not None and r <= k for r in row) / len(row) for row in rows) / len(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("split", choices=["dev", "test"])
    ap.add_argument("--thes", action="store_true", help="add Savant's everyday-wording list")
    ap.add_argument("--w", action="append", default=[])
    a = ap.parse_args()
    weights = {k: float(v) for k, v in (x.split("=") for x in a.w)}
    rows = []
    for key, d, q, gold in questions(a.split):
        r = ranker(d, a.thes)
        t = time.monotonic()
        got = ranks(gold, [r.doc.nodes[x["node"]]["key"] for x in r.rank(q, weights)])
        rows.append(got)
        print(f"{key:48} {time.monotonic() - t:5.2f}s  {got}")
    print("  ".join(f"first {k}: {recall(rows, k):.0%}" for k in CUTS))


if __name__ == "__main__":
    main()
