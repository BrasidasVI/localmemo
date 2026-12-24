"""Build demo/ from the local runs behind the three worked examples in results/examples/.

    .venv/bin/python scripts/build_demo_bundle.py

Needs the git-ignored inputs once, at build time: runs/<source runs> and documents/.extracted/*.txt.
The output (demo/) is committed, so a fresh clone can show the demo without either.

- Memos and reader files are copied byte for byte.
- Example 3 joins two runs: memo, Sonnet and forms.json from the first, Savant from the second.
  Run 2's build.reused_from (a path on this machine) is dropped.
- demo/sources.json holds every provision a citation in the demo can open. The citation patterns below are
  verbatim ports of app/web/src/lib/citations.tsx: keep the two in step.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

import server  # noqa: E402
from test_public_docs import HOME_PATH_RE, SECRET_PATTERNS  # noqa: E402

MODEL = "qwen3.5_4b"
MODEL_NAME = "qwen3.5:4b"
RUN_A = "20261214T053422Z-memo-dialogue"
RUN_B = "20261214T145409Z-memo-dialogue"   # memo and Sonnet of example 3
RUN_C = "20261214T154852Z-memo-dialogue"   # Savant of example 3
MAX_SOURCE_CHARS = 12000

EXAMPLES = [
    {"example": "01-silent-override-sustainability", "run": RUN_A, "id": "X-opus-override",
     "title": "Silent override: sustainability reporting start date",
     "summary": "A general threshold in s 292A looks met, but transitional phasing in Part 10.77 silently delays commencement.",
     "source_runs": [RUN_A]},
    {"example": "02-completeness-business-days", "run": RUN_A, "id": "X-opus-completeness",
     "title": "Completeness: every duty counted in business days",
     "summary": "Which notices a federal contractor must give, and by when, scattered across many FAR clauses.",
     "source_runs": [RUN_A]},
    {"example": "03-fresh-override-mci-dividend", "run": RUN_B, "id": "F-savant-corporations_act-override",
     "title": "Fresh question: dividends on a company limited by guarantee",
     "summary": "A general prohibition (s 254SA) is displaced for dividends on mutual capital instruments (s 254WA).",
     "source_runs": [RUN_B, RUN_C]},
]

# --- ports of app/web/src/lib/refKeys.ts and citations.tsx (keep verbatim) ---
BRACKET_REF = re.compile(
    r"\[((?:D\d+:(?:Schedule|Annexure|Appendix) [A-Z0-9]+|D\d+(?::§?\d+(?:\.\d+)*[A-Za-z]?)?(?=[\s(,;\]|])"
    r"|[A-Z]{1,3}:L?\d+[A-Za-z0-9.\-]*|s{1,2} \d+[A-Z]{0,4}|\d{1,2}\.\d{3,4}(?:-\d+)?)[^\]]{0,40})\]")
BARE_CORPS_REF = re.compile(r"\b(ss? )(\d{2,4}[A-Z]{0,4})(?=[\s(,.;:)\]]|$)")
BARE_FAR_REF = re.compile(r"(?<![\d.])(\d{1,2}\.\d{3,4}(?:-\d{1,4})?)(?=[\s(,.;:)\]]|$)")


def refs_in(text: str, doc: str) -> set[str]:
    """Normalized keys the page would turn into clickable citations in this text."""
    out = {server.normalize_ref_key(m.group(1)) for m in BRACKET_REF.finditer(text)}
    if doc == "far":
        out |= {m.group(1) for m in BARE_FAR_REF.finditer(text)}
    elif doc == "corporations_act":
        out |= {f"s {m.group(2)}" for m in BARE_CORPS_REF.finditer(text)}
    return out


def rows(run: str) -> dict[tuple[str, str], dict]:
    out = {}
    for line in (ROOT / "runs" / run / "results.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            out[(r["model"].replace(":", "_"), r["id"])] = r
    return out


def scrub(obj):
    """Drop absolute local paths (build.reused_from) from copied JSON."""
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items() if k != "reused_from"}
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    return obj


def main() -> int:
    out = ROOT / "demo"
    if out.exists():
        shutil.rmtree(out)
    questions = server.all_questions()
    texts: dict[str, list[str]] = {}      # qid -> every text a citation can appear in
    result_rows: dict[str, list[dict]] = {}
    manifest = []
    docs: dict[str, dict] = {}

    for ex in EXAMPLES:
        qid, run = ex["id"], ex["run"]
        src = ROOT / "runs" / run / MODEL / qid
        dst = out / "runs" / run / MODEL / qid
        dst.mkdir(parents=True)
        for name in ("memo.md", "forms.json", "sonnet.md", "savant.md"):
            if (src / name).is_file():
                shutil.copyfile(src / name, dst / name)
        row = scrub(rows(run)[(MODEL, qid)])
        if len(ex["source_runs"]) == 2:
            other = ex["source_runs"][1]
            shutil.copyfile(ROOT / "runs" / other / MODEL / qid / "savant.md", dst / "savant.md")
            row["savant"] = rows(other)[(MODEL, qid)]["savant"]
        memo = (dst / "memo.md").read_bytes()
        if memo != (ROOT / "results" / "examples" / ex["example"] / "memo.md").read_bytes():
            raise SystemExit(f"{qid}: memo differs from results/examples/{ex['example']}/memo.md")
        result_rows.setdefault(run, []).append(row)
        doc = questions[qid]["doc"]
        docs[doc] = {"title": server._doc_field(doc, "title"), "chars": server._doc_field(doc, "chars")}
        t = [p.read_text(encoding="utf-8") for p in dst.glob("*.md")]
        keys = set()
        for reader in ("sonnet", "savant"):
            for rd in row.get(reader) or []:
                t.append(rd.get("reply", ""))
                t.extend(rd.get("requests") or [])
                for e in rd.get("resolved") or []:
                    t.append(e.get("request", ""))
                    keys |= {server.normalize_ref_key(g.split("~")[0])
                             for g in (e.get("resolved") or []) + (e.get("searched") or [])}
        texts[qid] = (doc, t, keys)
        manifest.append({"run": run, "model": MODEL, "id": qid, "title": ex["title"], "summary": ex["summary"],
                         "example": ex["example"], "source_runs": ex["source_runs"]})

    for run, rs in result_rows.items():
        (out / "runs" / run / "results.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rs), encoding="utf-8")

    sources: dict[str, dict] = {d: {} for d in docs}
    missing = []
    for qid, (doc, t, keys) in texts.items():
        wanted = set(keys)
        for text in t:
            wanted |= refs_in(text, doc)
        for key in sorted(wanted):
            if key in sources[doc]:
                continue
            try:
                payload = server.source(doc, key)
            except (KeyError, server.SourceUnavailable):
                missing.append((qid, doc, key))
                continue
            if len(payload["text"]) > MAX_SOURCE_CHARS:
                payload = {**payload, "text": payload["text"][:MAX_SOURCE_CHARS], "truncated": True}
            sources[doc][server.normalize_ref_key(key)] = payload

    (out / "sources.json").write_text(json.dumps(sources, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (out / "docs.json").write_text(json.dumps(docs, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "manifest.json").write_text(json.dumps(
        {"items": manifest, "unresolved": [list(m) for m in missing]}, ensure_ascii=False, indent=1), encoding="utf-8")

    bad = []
    for p in out.rglob("*"):
        if p.is_file():
            text = p.read_text(encoding="utf-8")
            if HOME_PATH_RE.search(text):
                bad.append(f"{p}: absolute home path")
            bad += [f"{p}: {name}" for name, pat in SECRET_PATTERNS if pat.search(text)]
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    print(f"items: {len(manifest)}; sources: { {d: len(v) for d, v in sources.items()} }; "
          f"size: {size / 1024:.0f} KB")
    for m in missing:
        print("unresolved citation (shown as not found):", m)
    if bad:
        print("HYGIENE FAILURES:\n" + "\n".join(bad))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
