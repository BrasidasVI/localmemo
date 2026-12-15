"""One paste file for the hand-run reader test (ChatGPT, Gemini, Z Chat, Mistral, ...).

  python harness/collect_replies.py template   # writes handoff/REPLIES.md (never overwrites it)
  python harness/collect_replies.py collect    # sorts what was pasted, builds grading sheets

REPLIES.md has one slot per app and question:

    ======== ChatGPT | fresh/01-F-savant-caa2021-completeness ========
    (paste the reply under this line)

Empty slots are skipped, so it can be filled bit by bit. An app not in the template can be added
by copying a header line and changing the app name.

collect writes:
  handoff/replies/<app>/<set>-<file>.md      each reply on its own
  handoff/grading/<set>-<file>.md            question, answer key, and every app's reply together
  handoff/grading/STATUS.md                  which slots are filled
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HANDOFF = ROOT / "handoff"
PASTE = HANDOFF / "REPLIES.md"
APPS = ["ChatGPT", "Gemini", "Z Chat", "Mistral"]
SETS = {"cross": "local_questions.json", "fresh": "fresh_questions.json"}
HEADER = re.compile(r"^={4,}\s*(?P<app>[^|=]+?)\s*\|\s*(?P<pack>[a-z]+/\d\d-[^\s=]+?)(?:\.md)?\s*={4,}\s*$", re.M)
PLACEHOLDER = "(paste the reply under this line)"


def packs() -> list[str]:
    out = []
    for s in SETS:
        out += [f"{s}/{p.stem}" for p in sorted((HANDOFF / s).glob("[0-9][0-9]-*.md"))]
    return out


def template() -> int:
    if PASTE.exists():
        print(f"{PASTE} already exists; not overwriting it.")
        return 0
    lines = ["# Reader replies — paste each chat's reply under its header",
             "",
             "Open each prompt file from handoff/cross/ or handoff/fresh/ in a NEW chat with web search off,",
             "and paste the reply below its header. Empty slots are ignored. Paste the whole reply,",
             "including any REQUEST: lines. Do not edit the ==== header lines.",
             ""]
    for app in APPS:
        lines += [f"# {app}", ""]
        for pk in packs():
            lines += [f"======== {app} | {pk} ========", PLACEHOLDER, "", ""]
    PASTE.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {PASTE} ({len(APPS)} apps x {len(packs())} questions)")
    return 0


def parse(text: str) -> dict[tuple[str, str], str]:
    found = {}
    heads = list(HEADER.finditer(text))
    for k, m in enumerate(heads):
        end = heads[k + 1].start() if k + 1 < len(heads) else len(text)
        body = text[m.end():end].replace(PLACEHOLDER, "")
        body = re.sub(r"\n# (ChatGPT|Gemini|Z Chat|Mistral)\s*$", "", body.rstrip()).strip()
        if body:
            found[(m.group("app").strip(), m.group("pack").strip())] = body
    return found


def keys() -> dict[str, dict]:
    out = {}
    for s, name in SETS.items():
        qs = {q["id"]: q for q in json.loads((ROOT / "eval" / name).read_text())["questions"]}
        for pk in packs():
            if pk.startswith(s + "/"):
                qid = pk.split("/", 1)[1].split("-", 1)[1]
                out[pk] = qs.get(qid, {})
    return out


def collect() -> int:
    if not PASTE.exists():
        print("No REPLIES.md yet; run: python harness/collect_replies.py template")
        return 1
    replies = parse(PASTE.read_text(encoding="utf-8"))
    apps = list(dict.fromkeys(APPS + [a for a, _ in replies]))
    allpk = packs()
    kq = keys()
    (HANDOFF / "grading").mkdir(exist_ok=True)
    for (app, pk), body in replies.items():
        d = HANDOFF / "replies" / re.sub(r"\W+", "_", app.lower()).strip("_")
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{pk.replace('/', '-')}.md").write_text(body + "\n", encoding="utf-8")
    for pk in allpk:
        got = [(a, replies[(a, pk)]) for a in apps if (a, pk) in replies]
        if not got:
            continue
        q = kq.get(pk, {})
        g = q.get("grading")
        grading = "\n".join(f"- **{k}:** {v}" for k, v in g.items()) if isinstance(g, dict) else str(g or "")
        md = [f"# {pk}", "", "## Question", "", q.get("question", ""), "", "## Answer key", "",
              q.get("correct", ""), "", "## Grading", "", grading, ""]
        for a, body in got:
            md += [f"## Reply — {a}", "", body, ""]
        (HANDOFF / "grading" / f"{pk.replace('/', '-')}.md").write_text("\n".join(md), encoding="utf-8")
    status = ["# Filled slots", "", "| Question | " + " | ".join(apps) + " |",
              "|---|" + "---|" * len(apps)]
    for pk in allpk:
        status.append(f"| {pk} | " + " | ".join("✓" if (a, pk) in replies else "" for a in apps) + " |")
    (HANDOFF / "grading" / "STATUS.md").write_text("\n".join(status) + "\n", encoding="utf-8")
    unknown = sorted({pk for _, pk in replies if pk not in allpk})
    print(f"{len(replies)} replies from {len({a for a, _ in replies})} apps; "
          f"grading sheets in {HANDOFF / 'grading'}")
    if unknown:
        print("Headers that match no prompt file (check spelling):", ", ".join(unknown))
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "collect"
    raise SystemExit(template() if cmd == "template" else collect())
