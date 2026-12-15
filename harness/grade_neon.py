"""Neon grades Neon's own 18 reader answers against the answer keys (one call per answer).
Writes handoff/grading/GRADES-NEON.md. Not blind: the grader sees the key."""
import json, re, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import memo_dialogue as md

ROOT = HERE.parent
runs = [ROOT/"runs"/n for n in ("20261215T173223Z-memo-dialogue","20261215T173224Z-memo-dialogue",
        "20261215T173225Z-memo-dialogue","20261215T180542Z-memo-dialogue","20261215T185825Z-memo-dialogue")]
answers = {}
for r in runs:
    for line in (r/"results.jsonl").read_text().splitlines():
        d = json.loads(line)
        answers[d["id"]] = d["neon"][-1]["reply"]
keys = {}
for f in ("cross","fresh"):
    txt = (ROOT/"handoff"/f/"ANSWER_KEYS.md").read_text()
    for m in re.finditer(r"^## \d+-(.+?)\.md\n(.*?)(?=^## \d+-|\Z)", txt, re.S|re.M):
        keys[m.group(1)] = m.group(2).strip()
missing = sorted(set(keys)-set(answers))
print("answers", len(answers), "keys", len(keys), "missing", missing, flush=True)
out = ROOT/"runs"/"neon-grades.jsonl"
done = {json.loads(l)["id"] for l in out.read_text().splitlines()} if out.exists() else set()
for qid in sorted(keys):
    if qid in done or qid not in answers: continue
    prompt = ("You are grading one answer to a legal research question against an answer key. "
      "Use only the key and rubric below. Grade PASS, PARTIAL or FAIL exactly as the rubric defines them. "
      "Do not use tools or read files. Reply in this format:\nGRADE: <PASS|PARTIAL|FAIL>\nREASON: <two or three sentences>\n\n"
      f"=== ANSWER KEY AND RUBRIC ===\n{keys[qid]}\n\n=== ANSWER TO GRADE ===\n{answers[qid]}\n")
    reply = md.ask_neon(prompt)
    with out.open("a") as fh:
        fh.write(json.dumps({"id": qid, "reply": reply})+"\n")
    print(qid, reply.strip().splitlines()[0][:80] if reply.strip() else "EMPTY", flush=True)
