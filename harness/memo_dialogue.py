#!/usr/bin/env python3
"""Iterative memo test: a reader (Opus or Savant) gets only the question and the local research
memo. Each round it either answers or asks for specific material; the local pipeline answers the
requests (memo_pipeline.supplement) and the reader tries again, for at most MAX_ROUNDS rounds.

Usage: python harness/memo_dialogue.py --model qwen3.5:4b --only X-opus-completeness [--readers opus,savant,sonnet,neon]
The SubQ key is read only from the SUBQ_API_KEY environment variable.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import memo_judge as mj  # noqa: E402
import memo_pipeline as mp  # noqa: E402
import run_branches as rb  # noqa: E402
import run_local as rl  # noqa: E402

MAX_ROUNDS = 3
SONNET_MODEL = "claude-sonnet-5-5"
MAX_REQUESTS = 5
NEON_MODEL = "gemini-4-neon-high"  # Google, through the Antigravity CLI (agy), as in run_agents.py
NEON_SETTINGS = json.dumps({"agentMode": "plan", "toolPermission": "request-review",
                            "useG1Credits": False, "allowNonWorkspaceAccess": False})

READER = (
    "You are an experienced lawyer. Below is a client's question and a research memo prepared by a "
    "research assistant from {title}. The memo quotes provisions word for word with their references. "
    "You do not have the document, and you must not rely on your own knowledge of this law.\n\n"
    "If the memo (with any supplements) gives you what you need, write your answer to the client, "
    "citing the memo's references, and start it with the line ANSWER.\n"
    "If something you need is missing, or the memo only points to it, do not answer yet. Instead reply "
    "with up to {n} lines, each starting with REQUEST: and naming one provision by its reference (best) or "
    "one specific topic to search for. The assistant will send the text back.{last}\n\n"
)
LAST_ROUND = ("\nThis is the final round: you may not make further requests. Write your answer now, "
              "starting with ANSWER, and say exactly what remains missing.")


def parse_requests(text: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"(?m)^\s*[-*]?\s*REQUEST:\s*(.+)$", text)][:MAX_REQUESTS]


def ask_neon(prompt: str, timeout: int = 1800) -> str:
    """One turn with Gemini Neon through agy, in an empty folder: the reader sees only the prompt.

    A command-line argument is limited to about 128 KB. A longer prompt (a memo plus several rounds
    of supplements) is put in a read-only file in that folder, and the model is told to read it all.
    """
    with tempfile.TemporaryDirectory(prefix="memo-neon-") as ws:
        if len(prompt) > 100_000:
            f = Path(ws) / "client_question_and_memo.md"
            f.write_text(prompt, encoding="utf-8")
            f.chmod(0o444)
            sent = ("Everything you need is in the file client_question_and_memo.md in this folder. "
                    "Read all of it (it is long), then do exactly what its first paragraphs say. "
                    "Do not use any other source.")
        else:
            sent = prompt
        cmd = ["agy", f"-p={sent}", "--model", NEON_MODEL, "--output-format", "json",
               "--mode", "plan", "--settings", NEON_SETTINGS]
        proc = subprocess.run(cmd, cwd=ws, capture_output=True, text=True, timeout=timeout)
    raw = proc.stdout.strip().splitlines()
    data = json.loads(raw[-1]) if raw else {}
    reply = data.get("response") or ""
    if not reply:
        raise RuntimeError(f"neon gave no reply: status={data.get('status')} stderr={proc.stderr[-300:]}")
    return reply


def ask(reader: str, client, prompt: str) -> str:
    if reader == "neon":
        return ask_neon(prompt)
    if reader == "savant":
        return mj.ask_savant(client, prompt)[0]
    if reader == "sonnet":
        return mj.ask_opus(prompt, model=SONNET_MODEL)[0]
    return mj.ask_opus(prompt)[0]


def dialogue(reader, client, model, doc, q, memo, state, folder, log):
    supplements: list[str] = []
    rounds = []
    for rnd in range(1, MAX_ROUNDS + 1):
        last = rnd == MAX_ROUNDS
        prompt = (READER.format(title=doc.title, n=MAX_REQUESTS, last=LAST_ROUND if last else "") + memo
                  + "".join(f"\n\n## Supplement {k} (in reply to your requests)\n\n{s}"
                            for k, s in enumerate(supplements, 1)))
        reply = ask(reader, client, prompt)
        requests = [] if last else parse_requests(reply)
        entry = {"round": rnd, "prompt_chars": len(prompt), "reply": reply, "requests": requests}
        log(f"{reader} round {rnd}: {len(prompt):,} chars in, "
            + (f"{len(requests)} requests: {requests}" if requests else "answered"))
        if not requests:
            rounds.append(entry)
            break
        text, record = mp.supplement(model, doc, q["question"], requests, state, log=log)
        entry["resolved"] = record
        supplements.append(text)
        rounds.append(entry)
    md = [f"# {q['id']} — {reader} reading {model.name}'s memo", ""]
    for r in rounds:
        md += [f"## Round {r['round']} — reader", "", r["reply"], ""]
        if r.get("resolved"):
            md += [f"## Round {r['round']} — supplement", "", supplements[r["round"] - 1], ""]
    (folder / f"{reader}.md").write_text("\n".join(md), encoding="utf-8")
    return rounds


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--questions", default=str(ROOT / "eval" / "local_questions.json"))
    ap.add_argument("--model", required=True)
    ap.add_argument("--only", required=True)
    ap.add_argument("--readers", default="opus,savant")
    ap.add_argument("--num-ctx", type=int, default=65536)
    ap.add_argument("--max-seconds", type=int, default=3600)
    ap.add_argument("--host", default="http://127.0.0.1:11434")
    ap.add_argument("--index-tag", default="thes")
    ap.add_argument("--reuse", help="earlier memo-dialogue run directory: read its memos instead of building new ones")
    args = ap.parse_args(argv)

    readers = [r.strip() for r in args.readers.split(",") if r.strip()]
    client = None
    if "savant" in readers:
        key = os.environ.get("SUBQ_API_KEY")
        if not key:
            print("SUBQ_API_KEY is not set.", file=sys.stderr)
            return 2
        import openai
        client = openai.OpenAI(api_key=key, base_url=mj.bm.BASE_URL, max_retries=0, timeout=3600)

    questions = {q["id"]: q for q in json.loads(Path(args.questions).read_text())["questions"]}
    run_dir = ROOT / "runs" / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-memo-dialogue"
    print(f"Run directory: {run_dir}", flush=True)
    docs: dict[str, rb.Doc] = {}
    for qid in [s.strip() for s in args.only.split(",")]:
        q = questions[qid]
        doc = docs.setdefault(q["doc"], rb.Doc(q["doc"], args.index_tag))
        model = rb.Model(args.model, args.host, args.num_ctx, show_fn=rl.ollama_show)
        folder = run_dir / args.model.replace(":", "_").replace("/", "_") / qid
        folder.mkdir(parents=True, exist_ok=True)
        model.trace_path = folder / "trace.jsonl"
        log = lambda s, qid=qid: print(f"{qid}: {s}", flush=True)  # noqa: E731
        if args.reuse:
            src = Path(args.reuse) / folder.parent.name / qid
            memo = (src / "memo.md").read_text(encoding="utf-8")
            forms = json.loads((src / "forms.json").read_text(encoding="utf-8"))["forms"]
            # forms.json also holds forms made for the earlier reader's requests; keep only sections
            # the memo itself cites, so this reader's searches are not narrowed by another's.
            forms = [f for f in forms if f"[{doc.nodes[f['node']]['key'].split('~')[0]}]" in memo
                     or f"**[{doc.nodes[f['node']]['key'].split('~')[0]}]**" in memo]
            state = {"listing": bool(rb.LISTING.search(q["question"])), "forms": forms,
                     "reused_from": str(src), "calls": 0, "seconds": 0}
        else:
            state = mp.build(model, doc, q["question"], max_seconds=args.max_seconds, log=log)
            memo = mp.render(doc, q["question"], state)
        (folder / "memo.md").write_text(memo, encoding="utf-8")
        log(f"memo {len(memo):,} chars, {state['calls']} model calls, {state['seconds']} s")
        result = {"id": qid, "model": args.model, "memo_chars": len(memo),
                  "build": {k: v for k, v in state.items() if k not in ("forms",)}}
        for reader in readers:
            result[reader] = dialogue(reader, client, model, doc, q, memo, state, folder, log)
        mp.save(folder / "forms.json", {"forms": [{k: v for k, v in f.items() if k != "text"}
                                                  for f in state["forms"]]})
        with (run_dir / "results.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(result, ensure_ascii=False, default=str) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
