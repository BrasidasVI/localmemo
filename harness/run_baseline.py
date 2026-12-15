#!/usr/bin/env python3
"""Baseline long-context test: send each ordinary question to Savant with the WHOLE document in one
request. No tools, no map, no hint about overrides. Answers are saved for grading.

Usage: python harness/run_baseline.py [--only Q1,A2] [--effort low|high|max] [--extract-only] [--dry-run]
The API key is read only from the SUBQ_API_KEY environment variable.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import fetch  # noqa: E402
import run_candidates as rc  # noqa: E402

QUESTIONS = ROOT / "eval" / "baseline_questions.json"
EXTRACT_DIR = ROOT / "documents" / ".extracted"
TOKEN_LIMIT = 4_000_000


def extract_file(path: Path) -> str:
    body = path.read_bytes()
    fmt = fetch.detect_format("", body)
    policy = fetch.Policy(deadline=3600)
    if fmt == "pdf":
        text, _pages = fetch.extract_pdf(body, policy, time.monotonic())
        return text
    if fmt == "zip":
        text, _members = fetch.extract_zip(body, policy, time.monotonic())
        return text
    if fmt in fetch.BINARY_FORMATS:
        raise SystemExit(f"{path} is a binary file that cannot be read as text")
    return fetch._decode_and_extract(body, "", fmt)


def document_text(doc_id: str, spec: dict) -> str:
    """Extract (once, cached) the text of every file of a document, in the listed order."""
    EXTRACT_DIR.mkdir(parents=True, exist_ok=True)
    cache = EXTRACT_DIR / f"{doc_id}.txt"
    files = [ROOT / f for f in spec["files"]]
    for f in files:
        if not f.exists():
            raise SystemExit(f"Missing document file: {f}")
    newest = max(f.stat().st_mtime for f in files)
    if cache.exists() and cache.stat().st_mtime >= newest:
        return cache.read_text(encoding="utf-8")
    parts = []
    for f in files:
        t0 = time.monotonic()
        print(f"  extracting {f.relative_to(ROOT)} ...", flush=True)
        parts.append(extract_file(f))
        print(f"    {len(parts[-1].split()):,} words in {time.monotonic() - t0:.0f} s", flush=True)
    text = "\n\n".join(parts)
    cache.write_text(text, encoding="utf-8")
    return text


def build_prompt(title: str, text: str, question: str) -> str:
    # Mirrors a chat user who attaches the file(s) and types a question: no instructions about
    # overrides, definitions or citations.
    return (f"Attached document: {title}\n\n<document>\n{text}\n</document>\n\n{question}")


def ask(client, model: str, prompt: str, effort: str, log, web_search: bool = True) -> dict:
    req = {"model": model, "input": prompt, "reasoning": {"effort": effort}}
    if web_search:  # same tool a chat user has by default; SubQ runs the searches server-side
        req["tools"] = [{"type": "web_search_preview"}]
        req["tool_choice"] = "auto"
    for attempt in range(1, rc.MAX_TRIES + 1):
        try:
            raw = client.responses.create(**req)
            return raw.model_dump() if hasattr(raw, "model_dump") else dict(raw)
        except Exception as exc:
            retry, status = rc._retryable(exc)
            msg = getattr(exc, "message", None) or str(exc)
            if not retry or attempt == rc.MAX_TRIES:
                raise rc.FailFast(status, msg)
            delay = rc._retry_after(exc) or rc.RETRY_DELAYS[attempt - 1] * 15 + random.uniform(0, 2)
            log(f"    retry {attempt} after {delay:.0f} s ({status}: {msg[:120]})")
            time.sleep(delay)
    raise AssertionError("unreachable")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--questions", default=str(QUESTIONS), help="question set (JSON)")
    ap.add_argument("--only", help="comma-separated question ids, e.g. Q1,A2")
    ap.add_argument("--effort", choices=["low", "high", "max"], default="high")
    ap.add_argument("--no-web-search", action="store_true", help="document only, no web search tool")
    ap.add_argument("--extract-only", action="store_true", help="extract and measure documents, no API calls")
    ap.add_argument("--dry-run", action="store_true", help="fake model; no API key or network")
    args = ap.parse_args(argv)

    spec = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    questions = spec["questions"]
    if args.only:
        wanted = {q.strip() for q in args.only.split(",")}
        questions = [q for q in questions if q["id"] in wanted]
        if not questions:
            raise SystemExit(f"No questions match {args.only}")

    texts = {}
    for doc_id in dict.fromkeys(q["doc"] for q in questions):
        print(f"Document {doc_id}:", flush=True)
        texts[doc_id] = document_text(doc_id, spec["documents"][doc_id])
        words, chars = len(texts[doc_id].split()), len(texts[doc_id])
        low, high = sorted([round(words * 1.3), round(chars / 4)])
        print(f"  {words:,} words, {chars:,} chars, est. {low:,}-{high:,} tokens", flush=True)
        if low > TOKEN_LIMIT:
            raise SystemExit(f"{doc_id} is over Savant's {TOKEN_LIMIT:,}-token context; trim it first")
    if args.extract_only:
        return 0

    if args.dry_run:
        import fake_model
        client = fake_model.FakeClient([fake_model.response(fake_model.message(f"Fake answer {q['id']}"))
                                        for q in questions])
        client.pending_call_ids = None
        model = "fake-model"
    else:
        key = os.environ.get("SUBQ_API_KEY")
        if not key:
            print("SUBQ_API_KEY is not set. Export it in your shell first.", file=sys.stderr)
            return 2
        import openai
        client = openai.OpenAI(api_key=key, base_url=rc.BASE_URL, max_retries=0, timeout=3600)
        model = rc.MODEL

    run_dir = rc.make_run_dir(ROOT / "runs")
    (run_dir / "baseline").mkdir()
    print(f"Run directory: {run_dir}", flush=True)
    results_path = run_dir / "baseline" / "results.jsonl"
    status = 0
    with open(results_path, "a", buffering=1, encoding="utf-8") as results:
        for q in questions:
            doc = spec["documents"][q["doc"]]
            prompt = build_prompt(doc["title"], texts[q["doc"]], q["question"])
            print(f"{q['id']} ({q['doc']}) ...", flush=True)
            t0 = time.monotonic()
            record = {"id": q["id"], "doc": q["doc"], "model": model, "effort": args.effort,
                      "web_search": not args.no_web_search,
                      "question": q["question"], "started_utc": rc.utc_now()}
            try:
                if args.dry_run:
                    client.pending_call_ids = None  # each question is a fresh conversation
                resp = ask(client, model, prompt, args.effort, print, web_search=not args.no_web_search)
                searches = [i.get("action") for i in resp.get("output") or [] if i.get("type") == "web_search_call"]
                record.update(status=resp.get("status"), answer=rc.output_text(resp), web_searches=searches,
                              usage=rc._usage(resp), incomplete_details=resp.get("incomplete_details"))
            except rc.FailFast as e:
                record.update(status="error", error={"status": e.status, "message": e.message})
                status = 1
            except KeyboardInterrupt:
                record.update(status="interrupted")
                results.write(json.dumps(record, ensure_ascii=False) + "\n")
                print("Interrupted.", file=sys.stderr)
                return 130
            record["seconds"] = round(time.monotonic() - t0, 1)
            results.write(json.dumps(record, ensure_ascii=False) + "\n")
            (run_dir / "baseline" / f"{q['id']}.md").write_text(
                f"# {q['id']}\n\n**Question:** {q['question']}\n\n**Answer:**\n\n{record.get('answer') or record.get('error')}\n",
                encoding="utf-8")
            u = record.get("usage") or {}
            print(f"  {record['status']} in {record['seconds']} s, input {u.get('input_tokens', 0):,} "
                  f"(cached {u.get('cached_tokens', 0):,}), output {u.get('output_tokens', 0):,}", flush=True)
    print(f"Answers: {run_dir / 'baseline'}")
    return status


if __name__ == "__main__":
    sys.exit(main())
