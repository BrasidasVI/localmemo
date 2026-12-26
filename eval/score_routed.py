#!/usr/bin/env python3
"""Compare two folders of memos on the 18 test questions (see run_routed.py).

  python eval/score_routed.py BEFORE_DIR AFTER_DIR
sections  share of the required sections (research_gold.json) the memo quotes; a section only named in a
          "more sections" list does not count
words     share of the deciding phrases (routed_key_phrases.json) that appear in the memo word for word
order     how close the memo's order is to the best one, 0 to 1: a section counts for its importance (3 decides
          the answer, 1 is background), less the further down it first appears, and nothing if absent
noise     irrelevant sections quoted for each relevant one. Relevant means required, or cited in the answer key;
          a section the key does not mention counts as irrelevant even if a reader might find it useful
This measures what a reader would find in the memo, not whether a conclusion is right."""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "harness"), str(ROOT / "eval")]
import build_map as bm  # noqa: E402
import compare_research as cr  # noqa: E402
import memo_pipeline as mp  # noqa: E402
import run_branches as rb  # noqa: E402

LISTS = re.compile(r"\n#{2,3} (?:Sections read and judged|Open pointers|Other sections marked|More sections that may matter|Related Provisions|Nearby rules the local model|Other rules in the same part|Next closest sections)"
                   r".*?(?=\n#{2,3} |\Z)", re.S)


# A linked citation by the key in its address (never the numbers in its label), an older memo's [key], or the
# reference in a row of the table of instances.
SHOWN = re.compile(r"\[(?:\\.|[^\]\\\n])*\]\(#src=([^&)\s]+)[^)\s]*\)|\[([^\]\n]+)\](?!\()|^\| \d+ \| ([^|\[]+?) \|", re.M)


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


def cited(doc: "rb.Doc", qid: str) -> set[str]:
    """Sections the answer key names."""
    f, i = qid.split(":", 1)
    q = next(x for x in json.loads((ROOT / f"eval/{f}_questions.json").read_text())["questions"] if x["id"] == i)
    return {cr.family(doc.nodes[j]["key"]) for j in mp.references_in(doc, q["correct"], None)}


def score(memo: str, gold: list[str], phrases: list[str], weight: dict[str, int], key: set[str], real: set[str]) -> tuple:
    body = quoted(memo)
    shown = [unquote(a) or b or c for a, b, c in SHOWN.findall(body)]
    shown = [k for k in shown if re.search(r"\d", k)]
    if "icro-purchase threshold" in body:
        shown = ["2.101~7" if k == "2.101" else k for k in shown]
    quotes = "\n".join(ln.lstrip("> ") for ln in body.splitlines() if ln.startswith((">", "| ")))
    flat = re.sub(r"\s+", " ", bm.normalize_text(quotes))
    return ([g for g in gold if not any(cr.matches(g, k) for k in shown)],
            [p for p in phrases if re.sub(r"\s+", " ", bm.normalize_text(p)) not in flat],
            *order(gold, shown, weight), *noise(gold, shown, key, real))


def noise(gold: list[str], shown: list[str], key: set[str], real: set[str]) -> tuple[int, int]:
    """(relevant, irrelevant) sections quoted, each section once."""
    seen = {cr.family(k): k for k in shown if cr.family(k) in real}
    good = sum(f in key or any(cr.matches(g, k) for g in gold) for f, k in seen.items())
    return good, len(seen) - good


def main() -> None:
    before, after = Path(sys.argv[1]), Path(sys.argv[2])
    data = json.loads((ROOT / "eval/routed_key_phrases.json").read_text())
    keys = data["questions"]
    rows, docs = [], {}
    for qid, d, _, gold in cr.questions("test"):
        name = f"{qid.replace(':', '_')}.json"
        if not (after / name).exists():
            continue
        docs[d] = docs.get(d) or rb.Doc(d, "thes")
        key, real = cited(docs[d], qid), {cr.family(n["key"]) for n in docs[d].nodes}
        row = [qid]
        for folder in (before, after):
            j = json.loads((folder / name).read_text())
            lost, unsaid, near, first, good, bad = score(j["memo"], gold, keys[qid],
                                                         data["importance"].get(qid, {}), key, real)
            row.append((1 - len(lost) / len(gold), 1 - len(unsaid) / len(keys[qid]), j["seconds"], len(j["memo"]), lost, unsaid, near, first, good, bad))
        row.append("+".join(r["route"] for r in j.get("routes") or []))
        rows.append(row)
        b, a = row[1], row[2]
        print(f"{qid:42} {row[3]:12} sections {b[0]:4.0%} -> {a[0]:4.0%}  words {b[1]:4.0%} -> {a[1]:4.0%}  "
              f"order {b[6]:.2f} -> {a[6]:.2f} (first deciding section: {b[7]} -> {a[7]})  "
              f"relevant/irrelevant {b[8]}/{b[9]} -> {a[8]}/{a[9]}  "
              f"{b[2]:4.0f}s -> {a[2]:4.0f}s  {b[3]:6} -> {a[3]:6} chars")
        for label, x in (("before", b), ("after", a)):
            if x[4] or x[5]:
                print(f"      missing {label}: {x[4]} {x[5]}")
    n = len(rows)
    for i, label in ((1, "before"), (2, "after")):
        good, bad = sum(r[i][8] for r in rows), sum(r[i][9] for r in rows)
        print(f"{label}: {good} relevant and {bad} irrelevant sections, {bad / max(1, good):.1f} irrelevant for each relevant")
    closer = [(r[2][6] > r[1][6] + 0.005) - (r[1][6] > r[2][6] + 0.005) for r in rows]
    print(f"closer to the best order: after {closer.count(1)}, before {closer.count(-1)}, tied {closer.count(0)}")
    for i, name in ((0, "sections"), (1, "words"), (6, "order"), (2, "seconds"), (3, "chars")):
        print(f"mean {name}: {sum(r[1][i] for r in rows) / n:.2f} -> {sum(r[2][i] for r in rows) / n:.2f}")


if __name__ == "__main__":
    main()
