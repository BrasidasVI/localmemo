#!/usr/bin/env python3
"""Send a coding brief (plus attached harness files) to Savant and stage the files it returns.

Usage: python harness/savant_code.py <brief.md> <out_dir> [--attach path ...] [--effort high]
Files Savant returns are written under <out_dir> only (never into the project), for review.
The API key is read only from SUBQ_API_KEY.
"""
import argparse, json, os, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
class StreamEnded(Exception):
    """The stream closed without a completed or incomplete response."""


FILE_RE = re.compile(r"^=== FILE: (.+?) ===\n(.*?)\n=== END FILE ===", re.S | re.M)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("brief")
    ap.add_argument("out_dir")
    ap.add_argument("--attach", nargs="*", default=[])
    ap.add_argument("--effort", default="high")
    a = ap.parse_args()
    parts = [Path(a.brief).read_text()]
    for p in a.attach:
        parts.append(f"\n--- {p} ---\n{(ROOT / p).read_text()}\n")
    prompt = "".join(parts)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    import openai
    import config  # .env, as the app reads it
    config.load_env()
    key = os.environ.get("SUBQ_API_KEY")
    if not key:
        sys.exit("SUBQ_API_KEY is not set")
    client = openai.OpenAI(api_key=key, base_url="https://api.subq.ai/v1", max_retries=0, timeout=3600)
    print(f"prompt {len(prompt):,} chars; sending ...", flush=True)
    t0 = time.monotonic()
    for attempt in range(4):
        try:
            # Stream, so the connection carries data during a long reply (a silent
            # non-streamed request is dropped by the network path before it finishes).
            chunks, r, shown = [], None, 0
            stream = client.responses.create(model="subq-savant-1.4", input=prompt,
                                             reasoning={"effort": a.effort}, stream=True)
            for ev in stream:
                if ev.type == "response.output_text.delta":
                    chunks.append(ev.delta)
                    n = sum(map(len, chunks))
                    if n - shown >= 5000:
                        print(f"  received {n:,} chars", flush=True)
                        shown = n
                elif ev.type in ("response.completed", "response.incomplete"):
                    r = ev.response
            if r is None:
                raise StreamEnded()
            break
        except (openai.APIConnectionError, openai.APITimeoutError, openai.RateLimitError,
                openai.InternalServerError, StreamEnded) as e:
            print(f"retry {attempt + 1}: {type(e).__name__}", flush=True)
            time.sleep(15 * 2 ** attempt)
    else:
        sys.exit("failed after retries")
    text = "".join(chunks) or (r.output_text or "")
    (out / "response.txt").write_text(text)
    meta = {"seconds": round(time.monotonic() - t0, 1), "status": r.status,
            "input_tokens": r.usage.input_tokens, "output_tokens": r.usage.output_tokens}
    files = FILE_RE.findall(text)
    for rel, body in files:
        dest = (out / rel).resolve()
        if out.resolve() not in dest.parents:
            print(f"skipped unsafe path {rel!r}")
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(body + "\n")
    meta["files"] = [f[0] for f in files]
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
