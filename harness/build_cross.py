#!/usr/bin/env python3
"""Collect the writer models' questions into eval/cross_questions.json (only the ones that exist)."""
import json, glob, re
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
SRC = {"opus": "runs/20261213T080232Z-agents/opus-cc/W-opus-{c}.md",
       "gemini": "runs/20261213T080234Z-agents/gemini/W-gemini-{c}.md",
       "savant": "runs/*/baseline/W-savant-{c}.md"}
wp = json.loads((ROOT / "eval/writer_prompts.json").read_text())
docmap = {q["id"]: q["doc"] for q in wp["questions"]}
out = []
for w, pat in SRC.items():
    for c in ("override", "completeness", "general"):
        files = sorted(glob.glob(str(ROOT / pat.format(c=c))))
        if not files:
            continue
        s = Path(files[0]).read_text()  # earliest run wins (timestamped folder names sort by time)
        s = s.split("**Answer:**", 1)[-1]
        d = json.loads(s[s.index("{"):s.rindex("}") + 1])
        out.append({"id": f"X-{w}-{c}", "doc": docmap[f"W-{w}-{c}"], "writer": w, "category": c,
                    "question": d["question"], "correct": d["correct_answer"],
                    "grading": d["grading"], "likely_wrong": d.get("likely_wrong_answer"),
                    "source": str(Path(files[0]).relative_to(ROOT))})
json.dump({"documents": wp["documents"], "questions": out},
          open(ROOT / "eval/cross_questions.json", "w"), indent=1, ensure_ascii=False)
print([q["id"] for q in out])
