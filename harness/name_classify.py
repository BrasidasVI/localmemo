#!/usr/bin/env python3
"""Can a local model tell identifiers from other capitalised words?

Python flags every capitalised phrase in a document that is not already a placeholder, a sentence-
initial ordinary word, or a term the document itself defines (its definitions clause). The local
model then labels each flagged phrase, seeing the sentence it appears in:
  PERSON, ORGANISATION, PLACE  (identifiers: redact)
  JOB_TITLE, DEFINED_TERM, LEGAL_TERM, DOCUMENT_REF, OTHER  (keep)
Scored against a matter list (the known identifiers) and the document's defined terms.
When the model is unsure the safe default is to redact, so the score that matters most is recall
on identifiers the matter list does NOT already supply.

Usage: python harness/name_classify.py DOC.txt MATTER.json --model qwen3.5:4b [--without-matter-list]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

LABELS = ["PERSON", "ORGANISATION", "PLACE", "JOB_TITLE", "DEFINED_TERM", "LEGAL_TERM", "DOCUMENT_REF", "OTHER"]
IDENTIFIER = {"PERSON", "ORGANISATION", "PLACE"}
_CAP = re.compile(r"\b(?:[A-Z][a-zA-Z'’-]+|[A-Z]{2,})(?:\s+(?:of|and|for|the|de|van|von|&)?\s*(?:[A-Z][a-zA-Z'’-]+|[A-Z]{2,}))*")
_FUNCTION = {"The", "This", "A", "An", "If", "Each", "Either", "Neither", "Nothing", "Any", "All", "No", "In",
             "On", "During", "Despite", "Notices", "Signed", "Item", "Clause", "Clauses", "Schedule", "Level",
             "Attention", "BETWEEN", "AND", "EXECUTED", "BACKGROUND", "OPERATIVE", "PROVISIONS", "Payments",
             "Interest", "Delivery", "Risk", "Termination", "Prices", "Headings", "Nothing", "Title"}


def defined_terms(text: str) -> set[str]:
    """Terms the document defines itself: its definitions clause, and bracketed labels such as
    '... of 18 Tannery Lane (Supplier)'. Python keeps these without asking the model."""
    terms = {m.group(1) for m in re.finditer(r"(?m)^([A-Z][A-Za-z -]{2,40}?) (?:means|has the meaning|includes)\b", text)}
    terms |= {m.group(1) for m in re.finditer(r"\((?:the\s+)?[\"“]?([A-Z][A-Za-z -]{2,30}?)[\"”]?\)", text)
              if not re.search(r"\d", m.group(1))}
    return terms


def kept_by_rule(phrase: str, defs: set[str]) -> bool:
    core = re.sub(r"^(?:the|a|an)\s+", "", phrase, flags=re.I)
    core = re.sub(r"['’]s$", "", core)
    return core in defs or core.rstrip("s") in defs


def candidates(text: str) -> dict[str, str]:
    """Flagged phrase -> one sentence it appears in."""
    out: dict[str, str] = {}
    for m in _CAP.finditer(text):
        phrase = m.group(0).strip()
        words = phrase.split()
        while words and words[0] in _FUNCTION:
            words = words[1:]
        phrase = " ".join(words)
        if len(phrase) < 3 or phrase in out:
            continue
        a = max(text.rfind("\n", 0, m.start()), text.rfind(". ", 0, m.start())) + 1
        b = min([x for x in (text.find("\n", m.end()), text.find(". ", m.end())) if x >= 0] or [len(text)])
        out[phrase] = " ".join(text[a:b + 1].split())[:300]
    return out


PROMPT = ("Each line below is a capitalised word or phrase from a legal contract, followed by the "
          "sentence it appears in. Label each one with exactly one of: " + ", ".join(LABELS) + ".\n"
          "PERSON, ORGANISATION and PLACE are identifiers of real people, companies, bodies or locations "
          "(including suburbs, streets and company names). JOB_TITLE is a role (e.g. Chief Operating "
          "Officer). DEFINED_TERM is a term the contract defines or uses as a defined term (e.g. Ramp-Up "
          "Period). LEGAL_TERM is legal or technical vocabulary, statutes, standards or courts. "
          "DOCUMENT_REF is a heading or cross-reference.\n"
          "If unsure whether something identifies a real person, company or place, choose the identifier "
          "label.\nReturn JSON only: {\"labels\": [{\"n\": 1, \"label\": \"PERSON\"}, ...]}\n\n")


def classify(model, items: list[tuple[str, str]], batch: int = 20) -> dict[str, str]:
    import run_branches as rb
    out = {}
    for k in range(0, len(items), batch):
        chunk = items[k:k + batch]
        lines = "\n".join(f"{n}. \"{p}\" — in: {s}" for n, (p, s) in enumerate(chunk, 1))
        raw = model.chat("You label capitalised words in legal text.", PROMPT + lines, json_mode=True,
                         max_tokens=1200, think=False, timeout=600)
        for row in rb.strip_json(raw).get("labels") or []:
            try:
                n = int(row.get("n")) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= n < len(chunk):
                label = str(row.get("label", "")).upper()
                out[chunk[n][0]] = label if label in LABELS else "PERSON"   # unreadable -> redact
        for p, _ in chunk:
            out.setdefault(p, "PERSON")                                       # missing -> redact
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("doc")
    ap.add_argument("matter")
    ap.add_argument("--model", default="qwen3.5:4b")
    ap.add_argument("--host", default="http://127.0.0.1:11434")
    ap.add_argument("--dry-run", action="store_true", help="flag candidates only, no model")
    args = ap.parse_args(argv)
    text = Path(args.doc).read_text(encoding="utf-8")
    matter = json.loads(Path(args.matter).read_text(encoding="utf-8"))
    known = {}
    for e in matter["entities"]:
        for a in [e["name"]] + e.get("aliases", []):
            known[a.lower()] = e["kind"]
    defs = defined_terms(text)
    cands = candidates(text)
    print(f"{len(cands)} capitalised phrases flagged; {len(defs)} defined terms in the document")
    if args.dry_run:
        for p, s in cands.items():
            print(f"  {p!r:45} {'KNOWN ' + known[p.lower()] if p.lower() in known else ''}")
        return 0
    import run_branches as rb
    import run_local as rl
    model = rb.Model(args.model, args.host, 8192, show_fn=rl.ollama_show)
    ruled = {p for p in cands if kept_by_rule(p, defs)
             and not any(k in p.lower() for k in known if len(k) > 3)}   # a listed name is never kept
    labels = classify(model, [(p, c) for p, c in cands.items() if p not in ruled])
    labels.update({p: "DEFINED_TERM" for p in ruled})
    print(f"{len(ruled)} phrases kept by Python as the document's own defined terms; {len(cands) - len(ruled)} sent to the model")

    hand = Path(args.doc).with_name("capitalised_truth.json")
    hand_ids = {x.lower() for x in json.loads(hand.read_text())["identifiers"]} if hand.exists() else set()

    def truth(p: str) -> str:
        low = p.lower()
        if low in hand_ids or low in known or any(k in low for k in known if len(k) > 5) \
                or any(h in low for h in hand_ids):
            return "identifier"
        return "not_identifier" if hand_ids else "unknown"

    rows = [{"phrase": p, "label": labels[p], "truth": truth(p), "defined": kept_by_rule(p, defs)} for p in cands]
    ids = [r for r in rows if r["truth"] == "identifier"]
    caught = [r for r in ids if r["label"] in IDENTIFIER]
    defined_kept = [r for r in rows if r["defined"] and r["label"] not in IDENTIFIER]
    print(json.dumps({"identifiers_known": len(ids), "identifiers_caught": len(caught),
                      "missed": [r["phrase"] for r in ids if r["label"] not in IDENTIFIER],
                      "defined_terms_kept": f"{len(defined_kept)}/{sum(r['defined'] for r in rows)}",
                      "not_in_matter_list_caught": [r["phrase"] for r in caught if r["phrase"].lower() not in known],
                      "non_identifiers": sum(r["truth"] == "not_identifier" for r in rows),
                      "non_identifiers_wrongly_redacted": [r["phrase"] for r in rows if r["truth"] != "identifier"
                                                           and r["label"] in IDENTIFIER]}, indent=1))
    out = Path(args.doc).with_suffix(f".labels-{args.model.replace(':', '_')}.json")
    out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
