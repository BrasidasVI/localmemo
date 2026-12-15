#!/usr/bin/env python3
"""Ask the frontier models the same questions as an agent with search tools, headlessly.

Each question runs in a brand-new folder that holds only that document's original files (the same
PDFs/XML a chat user would attach), through the Antigravity CLI (`agy -p`), in plan mode with
AI credits off. Both Opus and Gemini run through the same harness, so only the model differs.

Usage: python harness/run_agents.py --questions eval/scenario_questions.json
           [--only S3,S4] [--models opus,gemini] [--timeout 1800]
Output: runs/<ts>-agents/<model>/<id>.md and results.jsonl
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = {"opus": "claude-opus-5-5-high", "gemini": "gemini-4-neon-high",
          "opus-cc": "claude-opus-5-5"}  # opus-cc: Opus through Claude Code (Claude subscription)
# Claude Code: only read-only file tools and web; no shell, no edits, no MCP servers, no plugins or
# hooks (project settings only, and the fresh folder has none).
CC_ALLOWED = "Read,Grep,Glob,WebSearch,WebFetch"
CC_DENIED = "Bash,Edit,Write,NotebookEdit,Agent,Task,Skill"
SETTINGS = json.dumps({"agentMode": "plan", "toolPermission": "request-review",
                       "useG1Credits": False, "allowNonWorkspaceAccess": False})


def run_one(model_key: str, q: dict, docs: dict, out_dir: Path, timeout: int) -> dict:
    ws = out_dir / "workspaces" / model_key / q["id"]
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    # Attach the document as the same extracted text Savant received (what a chat app does with an
    # uploaded PDF). Headless agy denies shell commands, so a raw PDF would be unreadable to it.
    src = ROOT / "documents" / ".extracted" / f"{q['doc']}.txt"
    first = Path(docs[q["doc"]]["files"][0]).stem
    name = (first.rsplit("-vol", 1)[0] + "-all-volumes" if len(docs[q["doc"]]["files"]) > 1
            else first) + ".txt"
    shutil.copy2(src, ws / name)  # a copy, never a link: the agent cannot touch the original
    (ws / name).chmod(0o444)
    attached = name
    # One harness note, nothing about the answer: headless agy denies shell commands and a denial
    # ends the run, so the model must use its own file tools.
    prompt = (f"Attached: {attached}\n\n(You can't run shell commands or start helper agents here; "
              f"use your file reading and search tools.)\n\n{q['question']}")
    if model_key == "opus-cc":
        cmd = ["claude", "-p", prompt, "--model", MODELS[model_key], "--output-format", "json",
               "--allowedTools", CC_ALLOWED, "--disallowedTools", CC_DENIED,
               "--permission-mode", "default", "--strict-mcp-config",
               "--setting-sources", "project", "--no-session-persistence"]
    else:
        cmd = ["agy", "-p", prompt, "--model", MODELS[model_key], "--output-format", "json",
               "--mode", "plan", "--settings", SETTINGS]
    t0 = time.monotonic()
    try:
        proc = subprocess.run(cmd, cwd=ws, capture_output=True, text=True, timeout=timeout)
        raw = proc.stdout.strip().splitlines()
        data = json.loads(raw[-1]) if raw else {}
        err = None if proc.returncode == 0 else (proc.stderr[-2000:] or f"exit {proc.returncode}")
    except subprocess.TimeoutExpired:
        data, err = {}, f"timeout after {timeout} s"
    except json.JSONDecodeError as e:
        data, err = {}, f"bad JSON: {e}"
    secs = time.monotonic() - t0
    answer = data.get("response") or data.get("result") or ""  # agy / Claude Code
    if data.get("is_error") and not err:
        err = str(data.get("subtype") or "error")
    rec = {"id": q["id"], "model": MODELS[model_key], "seconds": round(secs, 1),
           "status": data.get("status") or data.get("subtype"), "turns": data.get("num_turns"),
           "cost_usd": data.get("total_cost_usd"),
           "usage": data.get("usage"), "error": err, "answer": answer}
    md = out_dir / model_key / f"{q['id']}.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(f"# {q['id']} - {MODELS[model_key]} ({secs:.0f} s)\n\n"
                  f"**Question:** {q['question']}\n\n---\n\n{answer or '(no answer) ' + str(err)}\n",
                  encoding="utf-8")
    print(f"  {model_key} {q['id']}: {secs:.0f} s, {len(answer)} chars"
          + (f", ERROR {err[:200]}" if err else ""), flush=True)
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default="eval/scenario_questions.json")
    ap.add_argument("--only", default="")
    ap.add_argument("--models", default="opus,gemini")
    ap.add_argument("--timeout", type=int, default=1800)
    args = ap.parse_args()

    spec = json.loads((ROOT / args.questions).read_text())
    docs, qs = spec["documents"], spec["questions"]
    if args.only:
        keep = set(args.only.split(","))
        qs = [q for q in qs if q["id"] in keep]
    models = args.models.split(",")
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = ROOT / "runs" / f"{ts}-agents-{'-'.join(models)}"
    out_dir.mkdir(parents=True)
    print(f"Output: {out_dir}", flush=True)

    def run_model(m: str) -> list:
        return [run_one(m, q, docs, out_dir, args.timeout) for q in qs]  # one at a time per model

    with cf.ThreadPoolExecutor(len(models)) as pool:
        results = [r for rs in pool.map(run_model, models) for r in rs]
    with open(out_dir / "results.jsonl", "w") as fh:
        for r in results:
            fh.write(json.dumps(r) + "\n")
    shutil.rmtree(out_dir / "workspaces", ignore_errors=True)
    print("Done.", flush=True)


if __name__ == "__main__":
    main()
