#!/usr/bin/env python3
"""Find the largest context window a model can use at full speed on this machine.

For each candidate size it loads the model with that num_ctx, checks that the whole model sits in
GPU memory (Ollama /api/ps size_vram == size), and times a prompt that fills about 60% of the
window. The best size is the largest that stays fully on the GPU and keeps generation at least
half as fast as at the smallest size. Standard library only.

Usage: python harness/probe_ctx.py MODEL [MODEL ...] [--sizes 8192,16384,...] [--host URL]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request

FILLER = ("The contracting officer shall give written notice to the contractor of any change in the "
          "terms of the contract, and the contractor shall acknowledge the notice in writing. ")


def post(host: str, path: str, body: dict, timeout: float = 1800) -> dict:
    req = urllib.request.Request(host + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def get(host: str, path: str) -> dict:
    with urllib.request.urlopen(host + path, timeout=60) as r:
        return json.load(r)


def unload(host: str, model: str) -> None:
    try:
        post(host, "/api/generate", {"model": model, "keep_alive": 0}, timeout=120)
    except Exception:  # noqa: BLE001 - best effort
        pass
    time.sleep(2)


def probe(host: str, model: str, num_ctx: int) -> dict:
    unload(host, model)
    words = int(num_ctx * 0.6 * 0.75)                  # ~0.75 words per token
    prompt = (FILLER * (words // len(FILLER.split()) + 1))
    prompt = " ".join(prompt.split()[:words]) + "\n\nSummarise the text above in one sentence."
    t0 = time.monotonic()
    r = post(host, "/api/generate", {"model": model, "prompt": prompt, "stream": False, "think": False,
                                     "keep_alive": "2m",
                                     "options": {"num_ctx": num_ctx, "num_predict": 64, "temperature": 0}})
    wall = time.monotonic() - t0
    ps = [m for m in get(host, "/api/ps").get("models", [])
          if m.get("name") == model or m.get("model") == model]
    size = ps[0].get("size", 0) if ps else 0
    vram = ps[0].get("size_vram", 0) if ps else 0
    pe_n, pe_d = r.get("prompt_eval_count", 0), r.get("prompt_eval_duration", 1) / 1e9
    ev_n, ev_d = r.get("eval_count", 0), r.get("eval_duration", 1) / 1e9
    return {"num_ctx": num_ctx, "gb": round(size / 1e9, 2), "gpu_share": round(vram / size, 3) if size else 0,
            "prompt_tok": pe_n, "prompt_tps": round(pe_n / pe_d, 1) if pe_d else 0,
            "gen_tps": round(ev_n / ev_d, 1) if ev_d else 0, "wall_s": round(wall, 1)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("models", nargs="+")
    ap.add_argument("--sizes", default="8192,12288,16384,24576,32768,49152,65536")
    ap.add_argument("--host", default="http://127.0.0.1:11434")
    args = ap.parse_args(argv)
    sizes = [int(s) for s in args.sizes.split(",")]
    for model in args.models:
        rows, best = [], None
        for n in sizes:
            try:
                row = probe(args.host, model, n)
            except Exception as exc:  # noqa: BLE001 - report and stop growing
                print(f"{model} {n}: failed ({type(exc).__name__}: {exc})", flush=True)
                break
            rows.append(row)
            print(f"{model} {json.dumps(row)}", flush=True)
            base = rows[0]["gen_tps"] or 1
            if row["gpu_share"] < 0.99 or row["gen_tps"] < 0.5 * base:
                break
            best = n
        unload(args.host, model)
        print(f"BEST {model} num_ctx={best}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
