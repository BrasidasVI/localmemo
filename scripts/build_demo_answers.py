#!/usr/bin/env python3
"""Build demo/answers.json: for each of the 18 questions, the answer key and what the three 4B-memo readers
(Sonnet, Savant, Gemini = the `neon` reader) finally answered, with grade and the grader's note.

Sources (all local except the eval files and grading notes, which are committed):
  runs/*-memo-dialogue/results.jsonl   reader rounds; the newest run that has a reader's answer wins
  results/summary.json                 grades (local_4b_sonnet / local_4b_savant / local_4b_neon)
  handoff/grading/GRADES-NEON.md       the grader's per-question notes for Gemini (and its grade)
  eval/*_questions.json                question text, answer key, grading rubric

Run: .venv/bin/python scripts/build_demo_answers.py
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL = "qwen3.5_4b"
READERS = {"sonnet": "Sonnet", "savant": "Savant", "neon": "Gemini"}
GRADE_KEY = {"sonnet": "local_4b_sonnet", "savant": "local_4b_savant", "neon": "local_4b_neon"}
HOME_RE = re.compile(r"/home/[^\s\"')]+")


def questions() -> dict:
    out = {}
    for name in ("cross_questions.json", "fresh_questions.json"):
        for q in json.loads((ROOT / "eval" / name).read_text(encoding="utf-8"))["questions"]:
            out[q["id"]] = q
    return out


def final_answers() -> dict:
    """(qid, reader) -> (run name, answer text); the newest run wins."""
    found = {}
    for res in sorted((ROOT / "runs").glob("*-memo-dialogue/results.jsonl")):
        for line in res.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if str(row.get("model")).replace(":", "_") != MODEL:
                continue
            for r in READERS:
                rounds = row.get(r) or []
                if rounds and rounds[-1].get("reply") and not rounds[-1].get("requests"):
                    found[(row["id"], r)] = (res.parent.name, rounds[-1]["reply"])
    return found


def neon_notes() -> dict:
    """qid -> (grade text, note) from the table in GRADES-NEON.md."""
    notes = {}
    for line in (ROOT / "handoff/grading/GRADES-NEON.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"\|\s*((?:X|F)-[\w-]+)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*$", line)
        if m:
            grade = re.sub(r"[*]", "", m.group(2)).lower()
            notes[m.group(1)] = ("partial" if "partial" in grade else "pass" if "pass" in grade else "fail",
                                 m.group(3).replace("**", ""))
    return notes


def main() -> int:
    qs, answers, notes = questions(), final_answers(), neon_notes()
    summary = {q["id"]: q["grades"] for q in json.loads((ROOT / "results/summary.json").read_text())["questions"]}
    titles = {q["id"]: q["title"] for q in json.loads((ROOT / "results/summary.json").read_text())["questions"]}
    items, problems = [], []
    for qid, q in qs.items():
        readers = {}
        for r, label in READERS.items():
            got = answers.get((qid, r))
            grade = summary[qid].get(GRADE_KEY[r])
            note = None
            if r == "neon" and qid in notes:
                grade_doc, note = notes[qid]
                if grade_doc != grade:
                    problems.append(f"{qid}: summary.json says Gemini {grade}, GRADES-NEON.md says {grade_doc}; "
                                    f"using the grading note's grade")
                    grade = grade_doc
            if not got:
                problems.append(f"{qid}: no {label} answer found")
            readers[r] = {"label": label, "grade": grade, "run": got[0] if got else None,
                          "answer": re.sub(r"^ANSWER\s*", "", got[1]).strip() if got else "",
                          "grader_note": note}
        g = q.get("grading") or {}
        if isinstance(g, str):
            g = {"pass": g}
        items.append({"id": qid, "doc": q["doc"], "title": titles.get(qid, qid), "question": q["question"],
                      "answer_key": q["correct"],
                      "rubric": {k: g.get(k) for k in ("pass", "partial", "fail") if g.get(k)},
                      "readers": readers})
    blob = json.dumps({"readers": READERS, "questions": items}, indent=1, ensure_ascii=False)
    if HOME_RE.search(blob):
        problems.append("an absolute /home path is present in the output")
        print("\n".join(problems)); return 1
    (ROOT / "demo/answers.json").write_text(blob + "\n", encoding="utf-8")
    print(f"wrote demo/answers.json: {len(items)} questions, {len(blob)//1024} KB")
    print("\n".join(problems) or "no problems")
    return 0


if __name__ == "__main__":
    sys.exit(main())
