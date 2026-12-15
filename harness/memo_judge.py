#!/usr/bin/env python3
"""Research-memo test: can a strong model answer from the local pipeline's findings alone?

For each law-mode record in the given results.jsonl files, Python renders a research memo (the
question's findings only: verbatim provisions with refs, locations, override labels, definitions;
no local-model conclusions). Each memo is sent, with the question and nothing else, to:
  - savant: Savant through the SubQ API (no document, no tools), and
  - opus:   Opus through Claude Code with no tools at all (--tools ""), run in an empty folder.

Usage: python harness/memo_judge.py RESULTS.jsonl [...] [--judges savant,opus] [--only ID,...]
The SubQ key is read only from the SUBQ_API_KEY environment variable.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_map as bm  # noqa: E402
import run_branches as rb  # noqa: E402

OPUS_MODEL = "claude-opus-5-5"

INSTRUCTIONS = (
    "You are an experienced lawyer. Below is a client's question and a research memo prepared by a "
    "research assistant from {title}. The memo quotes the provisions the assistant found, word for "
    "word, with their references. You do not have the document itself.\n\n"
    "Answer the client's question using ONLY the provisions quoted in the memo. Do not rely on your "
    "own knowledge of this law or on anything not in the memo. Cite the memo's references. If the "
    "memo does not contain what is needed to answer some part of the question, say exactly what is "
    "missing instead of filling the gap.\n\n"
)


def render_memo(rec: dict, question: str, doc: rb.Doc) -> str:
    """The research memo: findings only, formatted by Python."""
    sheet = rec.get("law_sheet") or []
    lines = [f"# Research memo — {doc.title}", "", "## Question", "", question, "",
             "## Rules that govern the whole document", ""]
    lines += [g for g in doc.global_lines[:12]] + ["", "## Provisions found", ""]
    if not sheet:
        lines.append("(No provisions were found.)")
    for n, e in enumerate(sheet, 1):
        lines_ref = f", lines {e['lines'][0]}–{e['lines'][1]}" if e.get("lines") else ""
        where = f" — {e['where']}" if e.get("where") else ""
        flag = f"\n   ⚑ {rb.override_kind(e['law'])}" if e.get("flag") else ""
        lines.append(f"{n}. **[{e['ref'].split('~')[0]}]** {e.get('heading', '')}{where}{lines_ref}{flag}")
        lines.append(f"   > {e['law']}")
        lines.append("")
    return "\n".join(lines)


def ask_savant(client, prompt: str) -> tuple[str, dict]:
    text, _status, usage = bm.call_savant(client, prompt, "high", label="MEMO")
    return text, {"usage": str(usage)[:300]}


def ask_opus(prompt: str, timeout: int = 1200, model: str = OPUS_MODEL) -> tuple[str, dict]:
    with tempfile.TemporaryDirectory(prefix="memo-judge-") as ws:
        # The prompt goes in on stdin: a long memo exceeds the operating system's limit for one argument.
        cmd = ["claude", "-p", "--model", model, "--output-format", "json",
               "--tools", "", "--disable-slash-commands", "--strict-mcp-config",
               "--setting-sources", "project", "--no-session-persistence"]
        proc = subprocess.run(cmd, cwd=ws, capture_output=True, text=True, timeout=timeout, input=prompt)
    raw = proc.stdout.strip().splitlines()
    data = json.loads(raw[-1]) if raw else {}
    meta = {"exit": proc.returncode, "num_turns": data.get("num_turns"),
            "is_error": data.get("is_error"), "stderr": proc.stderr[-500:] if proc.returncode else ""}
    return data.get("result") or "", meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("results", nargs="+")
    ap.add_argument("--questions", default=str(ROOT / "eval" / "local_questions.json"))
    ap.add_argument("--judges", default="savant,opus")
    ap.add_argument("--only")
    ap.add_argument("--parallel", type=int, default=3)
    args = ap.parse_args(argv)

    questions = {q["id"]: q for q in json.loads(Path(args.questions).read_text())["questions"]}
    wanted = {s.strip() for s in args.only.split(",")} if args.only else None
    recs = []
    for path in args.results:
        for line in Path(path).read_text().splitlines():
            r = json.loads(line)
            if r.get("condition") == "branches-law" and r.get("law_sheet") is not None \
                    and (wanted is None or r["id"] in wanted):
                recs.append(r)
    out = ROOT / "runs" / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-memo-judge"
    out.mkdir(parents=True)
    docs: dict[str, rb.Doc] = {}
    jobs = []
    for r in recs:
        q = questions[r["id"]]
        doc = docs.setdefault(q["doc"], rb.Doc(q["doc"], "thes"))
        memo = render_memo(r, q["question"], doc)
        folder = r["model"].replace(":", "_").replace("/", "_")
        (out / "memos" / folder).mkdir(parents=True, exist_ok=True)
        (out / "memos" / folder / f"{r['id']}.md").write_text(memo, encoding="utf-8")
        prompt = INSTRUCTIONS.format(title=doc.title) + memo
        for judge in [j.strip() for j in args.judges.split(",") if j.strip()]:
            jobs.append((judge, r["model"], r["id"], prompt, len(memo)))
    print(f"{len(recs)} memos, {len(jobs)} judge calls -> {out}", flush=True)

    client = None
    if any(j[0] == "savant" for j in jobs):
        key = os.environ.get("SUBQ_API_KEY")
        if not key:
            print("SUBQ_API_KEY is not set.", file=sys.stderr)
            return 2
        import openai
        client = openai.OpenAI(api_key=key, base_url=bm.BASE_URL, max_retries=0, timeout=3600)

    def run(job):
        judge, model, qid, prompt, memo_chars = job
        t0 = time.monotonic()
        try:
            text, meta = ask_savant(client, prompt) if judge == "savant" else ask_opus(prompt)
            err = None
        except Exception as exc:  # noqa: BLE001 - recorded
            text, meta, err = "", {}, f"{type(exc).__name__}: {exc}"
        rec = {"judge": judge, "model": model, "id": qid, "memo_chars": memo_chars,
               "seconds": round(time.monotonic() - t0, 1), "error": err, **meta, "answer": text}
        folder = out / judge / model.replace(":", "_").replace("/", "_")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{qid}.md").write_text(f"# {qid} ({judge} from {model}'s memo)\n\n{text or err}\n",
                                          encoding="utf-8")
        print(f"{judge} {model} {qid}: {len(text)} chars in {rec['seconds']} s"
              + (f" ERROR {err}" if err else ""), flush=True)
        return rec

    with ThreadPoolExecutor(args.parallel) as ex, open(out / "results.jsonl", "w") as f:
        for rec in ex.map(run, jobs):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
