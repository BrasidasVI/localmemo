"""Make copy-paste packs so other chat assistants (ChatGPT, Gemini, Z Chat, Mistral...) can be tested
as readers of the same research memos, by hand, in one round.

Each pack file is one complete prompt: instructions, the client's question and the memo. Paste the whole
file into a fresh chat with web search and tools turned off. The answer keys go to a separate file that
must not be pasted.

Usage:
  python harness/handoff_pack.py --questions eval/local_questions.json --out handoff/cross \
      --runs runs/A-memo-dialogue runs/B-memo-dialogue [--model qwen3.5_4b] [--ids id1,id2]
Later runs win when the same question appears in more than one run.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

TITLES = {"caa2021": "the Consolidated Appropriations Act, 2021 (US)",
          "corporations_act": "the Corporations Act 2001 (Australia)",
          "far": "the Federal Acquisition Regulation (US)"}

PROMPT = """\
Do not use web search, browsing, code execution, file tools or any other outside source. Do not rely on \
your own knowledge of this law. Use only the research memo below.

You are an experienced lawyer. Below is a client's question and a research memo prepared by a research \
assistant from {title}. The memo quotes provisions word for word with their references. You do not have \
the document itself.

Write your answer to the client now, starting with the line ANSWER. Cite the memo's references for each \
point. If the memo leaves something unresolved or only points to a provision without quoting it, say \
so plainly, and then end with up to 5 lines, each starting with REQUEST:, naming the provision (by its \
reference) or the specific topic you would need to be sure.

# Client's question

{question}

# Research memo

{memo}
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", required=True)
    ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="qwen3.5_4b")
    ap.add_argument("--ids")
    args = ap.parse_args(argv)

    questions = json.loads(Path(args.questions).read_text())["questions"]
    if args.ids:
        wanted = [s.strip() for s in args.ids.split(",")]
        questions = [q for q in questions if q["id"] in wanted]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    keys, rows = ["# Answer keys — do NOT paste these into any chat", ""], []
    n = 0
    for q in questions:
        memo_path = None
        for run in args.runs:
            p = Path(run) / args.model / q["id"] / "memo.md"
            if p.exists():
                memo_path = p
        if memo_path is None:
            continue
        n += 1
        name = f"{n:02d}-{q['id']}.md"
        text = PROMPT.format(title=TITLES.get(q["doc"], q["doc"]), question=q["question"],
                             memo=memo_path.read_text(encoding="utf-8"))
        (out / name).write_text(text, encoding="utf-8")
        rows.append((name, len(text), memo_path))
        grading = q.get("grading")
        keys += [f"## {name}", "", f"**Question:** {q['question']}", "",
                 f"**Correct:** {q.get('correct', '')}", ""]
        if isinstance(grading, dict):
            keys += [f"- **{k}:** {v}" for k, v in grading.items()] + [""]
        elif grading:
            keys += [f"**Grading:** {grading}", ""]
    (out / "ANSWER_KEYS.md").write_text("\n".join(keys), encoding="utf-8")
    readme = ["# Reader test packs", "",
              "1. Open a **new chat** for each file. Turn web search, browsing and tools **off** if the app "
              "has a switch (ChatGPT: no Search; Gemini: no extensions; Z Chat: no web search).",
              "2. Paste the **whole file**. If it is too long for the chat box, attach it as a file instead.",
              "3. Save the reply as `<app>-<file name>` in a `replies/` folder next to these files, so it can "
              "be graded blind against ANSWER_KEYS.md (never paste that file anywhere).",
              "", "| File | Characters (~tokens) | Memo |", "|---|---|---|"]
    readme += [f"| {nm} | {c:,} (~{c // 4:,}) | `{p.resolve().relative_to(ROOT)}` |" for nm, c, p in rows]
    (out / "README.md").write_text("\n".join(readme) + "\n", encoding="utf-8")
    print(f"{len(rows)} packs written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
