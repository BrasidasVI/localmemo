#!/usr/bin/env python3
"""Compare two folders of memos on the 18 test questions (see run_routed.py).

  python eval/score_routed.py BEFORE_DIR AFTER_DIR
sections  share of the required sections (research_gold.json) the memo quotes; a section only named in a
          "more sections" list does not count
words     share of the deciding phrases (routed_key_phrases.json) that appear in the memo word for word
This measures what a reader would find in the memo, not whether a conclusion is right."""
from __future__ import annotations

import json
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


def score(memo: str, gold: list[str], phrases: list[str]) -> tuple[list[str], list[str]]:
    body = quoted(memo)
    shown = re.findall(r"\[([^\]\n]+)\]", body) + re.findall(r"^\| \d+ \| ([^|]+?) \|", body, re.M)
    if "icro-purchase threshold" in body and "2.101" in shown:
        shown.append("2.101~7")
    quotes = "\n".join(ln.lstrip("> ") for ln in body.splitlines() if ln.startswith((">", "| ")))
    flat = re.sub(r"\s+", " ", bm.normalize_text(quotes))
    return ([g for g in gold if not any(cr.matches(g, k) for k in shown)],
            [p for p in phrases if re.sub(r"\s+", " ", bm.normalize_text(p)) not in flat])


def main() -> None:
    before, after = Path(sys.argv[1]), Path(sys.argv[2])
    keys = json.loads((ROOT / "eval/routed_key_phrases.json").read_text())["questions"]
    rows = []
    for qid, _, _, gold in cr.questions("test"):
        name = f"{qid.replace(':', '_')}.json"
        if not (after / name).exists():
            continue
        row = [qid]
        for folder in (before, after):
            j = json.loads((folder / name).read_text())
            lost, unsaid = score(j["memo"], gold, keys[qid])
            row.append((1 - len(lost) / len(gold), 1 - len(unsaid) / len(keys[qid]), j["seconds"], len(j["memo"]), lost, unsaid))
        row.append("+".join(r["route"] for r in j.get("routes") or []))
        rows.append(row)
        b, a = row[1], row[2]
        print(f"{qid:42} {row[3]:12} sections {b[0]:4.0%} -> {a[0]:4.0%}  words {b[1]:4.0%} -> {a[1]:4.0%}  "
              f"{b[2]:4.0f}s -> {a[2]:4.0f}s  {b[3]:6} -> {a[3]:6} chars")
        for label, x in (("before", b), ("after", a)):
            if x[4] or x[5]:
                print(f"      missing {label}: {x[4]} {x[5]}")
    n = len(rows)
    for i, name in enumerate(("sections", "words", "seconds", "chars")):
        print(f"mean {name}: {sum(r[1][i] for r in rows) / n:.2f} -> {sum(r[2][i] for r in rows) / n:.2f}")


if __name__ == "__main__":
    main()
