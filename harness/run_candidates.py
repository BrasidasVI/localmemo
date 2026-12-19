#!/usr/bin/env python3
"""Send one prompt to SubQ Savant with web search and four local tools, run the tool loop, log it all.

Usage: python harness/run_candidates.py [--prompt-file PATH] [--smoke] [--effort low|high|max]
                                        [--max-rounds N] [--max-tool-calls N] [--dry-run]
The API key is read only from the SUBQ_API_KEY environment variable.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import secrets
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import tools as tools_mod  # noqa: E402

BASE_URL = "https://api.subq.ai/v1"
MODEL = "subq-savant-1.4"
WRAP_UP_MESSAGE = ("Tool budget reached. Give your final answer now using what you have verified, "
                   "and mark anything unverified.")
BUDGET_PLACEHOLDER = json.dumps({"error": "tool_budget_exhausted",
                                 "message": "Tool budget reached; this call was not run."})
RETRY_DELAYS = [1, 2, 4, 8]
MAX_TRIES = 4


class FailFast(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_run_dir(base: Path) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    while True:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = base / f"{stamp}-{secrets.token_hex(3)}"
        try:
            path.mkdir(exist_ok=False)
            return path
        except FileExistsError:
            continue


def output_text(resp: dict) -> str:
    parts = []
    for item in resp.get("output") or []:
        if item.get("type") == "message":
            for c in item.get("content") or []:
                if c.get("type") == "output_text":
                    parts.append(c.get("text", ""))
    return "\n".join(parts)


def _usage(resp: dict) -> dict:
    u = resp.get("usage") or {}
    return {
        "input_tokens": u.get("input_tokens") or 0,
        "output_tokens": u.get("output_tokens") or 0,
        "reasoning_tokens": ((u.get("output_tokens_details") or {}).get("reasoning_tokens")) or 0,
        "cached_tokens": ((u.get("input_tokens_details") or {}).get("cached_tokens")) or 0,
    }


def _retryable(exc) -> tuple[bool, int | None]:
    status = getattr(exc, "status_code", None)
    try:
        import openai
        if isinstance(exc, (openai.APIConnectionError, openai.APITimeoutError)):
            return True, None
    except ImportError:
        pass
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True, None
    if status is None:
        return False, None
    return (status == 429 or status >= 500), status


def _retry_after(exc) -> float | None:
    headers = getattr(exc, "headers", None)
    if headers is None:
        resp = getattr(exc, "response", None)
        headers = getattr(resp, "headers", None)
    if not headers:
        return None
    try:
        value = headers.get("retry-after") or headers.get("Retry-After")
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


class Transcript:
    def __init__(self, path: Path):
        self.f = open(path, "a", buffering=1, encoding="utf-8")

    def log(self, kind: str, **data):
        self.f.write(json.dumps({"t": utc_now(), "kind": kind, **data}, default=str, ensure_ascii=False) + "\n")
        self.f.flush()

    def close(self):
        self.f.close()


def run(client, prompt: str, run_dir: Path, ctx: tools_mod.ToolContext, *, effort="high", max_rounds=40,
        max_tool_calls=150, model=MODEL, sleep=time.sleep, extra_meta=None) -> dict:
    tools = [{"type": "web_search_preview"}] + tools_mod.SCHEMAS
    tr = Transcript(run_dir / "transcript.jsonl")
    started = time.monotonic()
    meta = {
        "model": model, "effort": effort, "started_utc": utc_now(), "status": "running",
        "rounds": 0, "wrap_up_request": False, "tool_calls": {}, "web_search_calls": 0,
        "caps_hit": [], "usage_per_request": [], **(extra_meta or {}),
    }
    final_text = None

    def call(req: dict) -> dict:
        tr.log("request", request=req)
        for attempt in range(1, MAX_TRIES + 1):
            try:
                raw = client.responses.create(**req)
            except Exception as exc:  # classified below
                retry, status = _retryable(exc)
                msg = getattr(exc, "message", None) or str(exc)
                if not retry:
                    if status is None:
                        raise
                    tr.log("api_error", status=status, message=msg)
                    raise FailFast(status, msg)
                if attempt == MAX_TRIES:
                    tr.log("api_error", status=status, message=msg, retries_exhausted=True)
                    raise FailFast(status, f"retries exhausted: {msg}")
                delay = _retry_after(exc)
                if delay is None:
                    delay = RETRY_DELAYS[attempt - 1] + random.uniform(0, 0.5)
                tr.log("retry", attempt=attempt, status=status, delay=round(delay, 2), message=msg)
                sleep(delay)
                continue
            resp = raw.model_dump() if hasattr(raw, "model_dump") else dict(raw)
            tr.log("response", response=resp)
            meta["usage_per_request"].append(_usage(resp))
            for item in resp.get("output") or []:
                if item.get("type") == "web_search_call":
                    meta["web_search_calls"] += 1
                    tr.log("web_search", action=item.get("action"), status=item.get("status"))
            return resp
        raise AssertionError("unreachable")

    def check_status(resp) -> str:
        status = resp.get("status") or "completed"
        if status in ("failed", "cancelled"):
            tr.log("response_failed", status=status, error=resp.get("error"))
        elif status == "incomplete":
            tr.log("response_incomplete", details=resp.get("incomplete_details"))
        return status

    try:
        req = {"model": model, "input": prompt, "tools": tools, "reasoning": {"effort": effort},
               "tool_choice": "auto"}
        resp = call(req)
        meta["rounds"] = 1
        total_calls = 0
        while True:
            status = check_status(resp)
            if status in ("failed", "cancelled"):
                meta["status"] = "error"
                meta["error"] = resp.get("error") or status
                final_text = output_text(resp) or None
                break
            if status == "incomplete":
                meta["status"] = "incomplete"
                meta["incomplete_details"] = resp.get("incomplete_details")
                final_text = output_text(resp) or None
                break
            calls = [i for i in resp.get("output") or [] if i.get("type") == "function_call"]
            if not calls:
                meta["status"] = "completed"
                final_text = output_text(resp)
                break

            outputs = []
            for c in calls:
                if total_calls >= max_tool_calls:
                    outputs.append({"type": "function_call_output", "call_id": c["call_id"],
                                    "output": BUDGET_PLACEHOLDER})
                    tr.log("tool_skipped", call_id=c["call_id"], name=c.get("name"))
                    continue
                tr.log("tool_call", call_id=c["call_id"], name=c.get("name"), arguments=c.get("arguments"))
                out = tools_mod.dispatch(ctx, c.get("name", ""), c.get("arguments", ""))
                total_calls += 1
                meta["tool_calls"][c.get("name")] = meta["tool_calls"].get(c.get("name"), 0) + 1
                tr.log("tool_result", call_id=c["call_id"], name=c.get("name"), output=out)
                outputs.append({"type": "function_call_output", "call_id": c["call_id"], "output": out})

            caps = []
            if total_calls >= max_tool_calls:
                caps.append("max_tool_calls")
            if meta["rounds"] >= max_rounds:
                caps.append("max_rounds")
            if caps:
                meta["caps_hit"] = caps
                meta["wrap_up_request"] = True
                wrap = {"model": model, "previous_response_id": resp["id"],
                        "input": outputs + [{"role": "user", "content": WRAP_UP_MESSAGE}],
                        "tools": tools, "tool_choice": "none", "reasoning": {"effort": effort}}
                final = call(wrap)
                fstatus = check_status(final)
                leftover = [i for i in final.get("output") or [] if i.get("type") == "function_call"]
                if leftover:
                    tr.log("ignored_function_calls", calls=leftover)
                final_text = output_text(final) or None
                if fstatus in ("failed", "cancelled"):
                    meta["status"] = "error"
                    meta["error"] = final.get("error") or fstatus
                elif fstatus == "incomplete":
                    meta["status"] = "incomplete"
                    meta["incomplete_details"] = final.get("incomplete_details")
                else:
                    meta["status"] = "capped"
                break

            req = {"model": model, "previous_response_id": resp["id"], "input": outputs, "tools": tools,
                   "reasoning": {"effort": effort}, "tool_choice": "auto"}
            resp = call(req)
            meta["rounds"] += 1
    except KeyboardInterrupt:
        meta["status"] = "interrupted"
        tr.log("interrupted")
    except FailFast as e:
        meta["status"] = "error"
        meta["error"] = {"status": e.status, "message": e.message}
    except Exception as e:
        meta["status"] = "error"
        meta["error"] = {"status": None, "message": f"{type(e).__name__}: {e}"}
        tr.log("harness_error", message=f"{type(e).__name__}: {e}")
    finally:
        per = meta["usage_per_request"]
        meta["usage_totals"] = {k: sum(u[k] for u in per) for k in
                                ("input_tokens", "output_tokens", "reasoning_tokens", "cached_tokens")}
        meta["peak_input_tokens"] = max((u["input_tokens"] for u in per), default=0)
        meta["ended_utc"] = utc_now()
        meta["wall_seconds"] = round(time.monotonic() - started, 1)
        if final_text:
            (run_dir / "final.md").write_text(final_text, encoding="utf-8")
        (run_dir / "meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
        tr.close()
    return meta


def _git_commit() -> str | None:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, timeout=5).stdout.strip() or None
    except Exception:
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--prompt-file", default=str(ROOT / "prompts" / "candidates.md"))
    ap.add_argument("--smoke", action="store_true", help="prompts/smoke.md, effort low, 6 rounds, 6 tool calls")
    ap.add_argument("--effort", choices=["low", "high", "max"], default="high")
    ap.add_argument("--max-rounds", type=int, default=40)
    ap.add_argument("--max-tool-calls", type=int, default=150)
    ap.add_argument("--dry-run", action="store_true", help="scripted fake model; no API key, no SubQ network")
    args = ap.parse_args(argv)

    if args.smoke:
        args.prompt_file = str(ROOT / "prompts" / "smoke.md")
        args.effort, args.max_rounds, args.max_tool_calls = "low", 6, 6

    prompt_path = Path(args.prompt_file)
    prompt = prompt_path.read_text(encoding="utf-8")
    run_dir = make_run_dir(ROOT / "runs")
    policy = None
    if ua := os.environ.get("FETCH_USER_AGENT"):
        import fetch
        policy = fetch.Policy(user_agent=ua)
    ctx = tools_mod.ToolContext(run_dir / "downloads", fetch_policy=policy)

    try:
        import openai
        openai_version = openai.__version__
    except ImportError:
        openai_version = None

    if args.dry_run:
        import fake_model
        fixture = ROOT / "tests" / "fixtures" / "sample_act.txt"
        ctx.register_text(fixture.read_text(encoding="utf-8"), fixture.name)
        client = fake_model.FakeClient(fake_model.dry_run_script())
        model = "fake-model"
    else:
        import config  # .env, as the app reads it
        config.load_env()
        key = os.environ.get("SUBQ_API_KEY")
        if not key:
            print("SUBQ_API_KEY is not set. Export it in your shell first.", file=sys.stderr)
            return 2
        client = openai.OpenAI(api_key=key, base_url=BASE_URL, max_retries=0, timeout=1800)
        model = MODEL

    extra = {
        "prompt_file": str(prompt_path),
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "openai_version": openai_version,
        "harness_commit": _git_commit(),
        "dry_run": args.dry_run,
        "smoke": args.smoke,
        "max_rounds": args.max_rounds,
        "max_tool_calls": args.max_tool_calls,
    }
    print(f"Run directory: {run_dir}")
    meta = run(client, prompt, run_dir, ctx, effort=args.effort, max_rounds=args.max_rounds,
               max_tool_calls=args.max_tool_calls, model=model, extra_meta=extra)
    t = meta["usage_totals"]
    print(f"Status: {meta['status']}  rounds: {meta['rounds']}  tool calls: {sum(meta['tool_calls'].values())}  "
          f"web searches: {meta['web_search_calls']}")
    print(f"Tokens: input {t['input_tokens']:,}  output {t['output_tokens']:,} "
          f"(reasoning {t['reasoning_tokens']:,})  peak context {meta['peak_input_tokens']:,}")
    if meta.get("error"):
        print(f"Error: {meta['error']}", file=sys.stderr)
    if (run_dir / "final.md").exists():
        print(f"Answer: {run_dir / 'final.md'}")
    return {"completed": 0, "capped": 0, "interrupted": 130}.get(meta["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
