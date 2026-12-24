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

import redaction_keep as rk  # noqa: E402

LABELS = ["PERSON", "ORGANISATION", "PLACE", "JOB_TITLE", "DEFINED_TERM", "LEGAL_TERM", "DOCUMENT_REF", "OTHER"]
IDENTIFIER = {"PERSON", "ORGANISATION", "PLACE"}
_FUNCTION = {"The", "This", "A", "An", "If", "Each", "Either", "Neither", "Nothing", "Any", "All", "No", "In",
             "On", "During", "Despite", "Notices", "Signed", "Item", "Clause", "Clauses", "Schedule", "Level",
             "Attention", "BETWEEN", "AND", "EXECUTED", "BACKGROUND", "OPERATIVE", "PROVISIONS", "Payments",
             "Interest", "Delivery", "Risk", "Termination", "Prices", "Headings", "Title"}
# Words of any script: a letter, then letters or combining accents (text whose accents are decomposed),
# with ' ’ or - joining letter runs ("O'Néill", "Müller-Öztürk"). Not next to a digit or underscore.
def _class_ranges(test) -> str:
    """The code points for which test(ch) is true, as a regex class body of ranges. Built once per process."""
    out, start, prev = [], None, None
    for c in range(sys.maxunicode + 2):
        if c <= sys.maxunicode and test(chr(c)):
            if start is None:
                start = c
            prev = c
        elif start is not None:
            out.append(f"\\U{start:08x}-\\U{prev:08x}" if prev > start else f"\\U{start:08x}")
            start = None
    return "".join(out)


def _is_mark(ch: str) -> bool:
    import unicodedata
    return unicodedata.category(ch)[0] == "M"


MARKS = _class_ranges(_is_mark)              # combining marks (Mn, Mc, Me) in every script
UPPER = _class_ranges(lambda ch: ch.isupper() or ch.istitle() and ch.isalpha())   # capitals (Lu, Lt), every script
_NOT_AFTER_LETTER = rf"(?<![^\W\d_])(?<![{MARKS}])"
_NOT_BEFORE_LETTER = rf"(?![^\W\d_])(?![{MARKS}])"
_LETTERS = rf"(?:[^\W\d_][{MARKS}]*)+"
_WORD = re.compile(rf"(?<!\w)(?<![{MARKS}]){_LETTERS}(?:['’-]{_LETTERS})*(?!\w)(?![{MARKS}])")
_POSSESSIVE = re.compile(r"['’][sS]$")
# How questions and answers start: "Did Mireille Dupont sign it?" "Only Mireille Dupont signed it." Never a word
# that is also a name: "Will", "May" and "Can" stay part of the phrase, so that all of it is redacted.
_FUNCTION |= {"Only", "Both", "Because", "But", "So", "Then", "Also", "Yes", "Not", "Just", "Maybe", "Actually",
              "My", "Our", "Your", "His", "Her", "Their", "When", "While", "After", "Before", "Since", "Later",
              "Did", "Does", "Do", "Was", "Were", "Is", "Are", "Has", "Have", "Had", "Who", "What", "Which", "Where",
              "Why", "How", "Could", "Would", "Should"}
CONNECTORS = {"of", "and", "for", "the", "de", "van", "von", "du", "da", "di", "del", "la", "le", "&"}
# Text just before a sentence start: end punctuation, or a line break and an optional list marker
# ("2.2", "(a)", "iv)"), then optional opening quotes or brackets.
_LIST_MARKER = r"(?:[-*•–]|\(?\d{1,3}[.)]|\d{1,3}(?:\.\d{1,3})+\.?|\(?[a-zA-Z][.)]|\(?[ivxlc]{1,6}[.)])"
_SENTENCE_START = re.compile(rf"(?:[.!?:]\s+|\n\s*(?:{_LIST_MARKER}\s+)?)[\"“'‘(\[]*$")
# A full stop that does not end a sentence: "Mr. Rose", "Dr. Rose", "St. Kilda", "No. 4".
# ... and a single capital letter: an initial ("J. Rose").
_ABBREVIATION = re.compile(r"(?<![^\W\d_])(?:" + "|".join(sorted(rk.HONORIFICS)) + r"|[A-Z])\.\s+[\"“'‘(\[]*$")


def _capitalised(word: str) -> bool:
    letters = [c for c in word if c.isalpha()]
    return len(letters) >= 2 and letters[0].isupper()


def _term(s: str) -> str | None:
    s = " ".join(s.split())
    return s if 2 < len(s) <= 40 and s[0].isupper() and not re.search(r"\d", s) else None


def defined_terms(text: str) -> set[str]:
    """Terms the document defines itself: its definitions clause ('"Parties" means ...', with or without
    quotes or a clause number), every quoted capitalised term in brackets ('(together, the "Parties")'),
    and bare bracketed labels such as '... of 18 Tannery Lane (Supplier)'."""
    raw = [m.group(1) for m in re.finditer(
        r"(?m)^\s*(?:\(?[0-9A-Za-z]{1,4}[.)]\s+|\d+(?:\.\d+)+\s+)?[\"“]?([^\W\d_][^\"”\n]{1,40}?)[\"”]?\s+"
        r"(?:means|has the meaning|includes)\b", text)]
    raw += [m.group(1) for m in re.finditer(r"[\"“]([^\"”\n]{2,40})[\"”]\s+(?:means|has the meaning|includes)\b", text)]
    for b in re.finditer(r"\(([^()]{0,200})\)", text):
        inner = b.group(1)
        raw += [m.group(1) for m in re.finditer(r"[\"“]([^\"”]{2,40})[\"”]", inner)]
        m = re.fullmatch(r"\s*(?:the\s+)?([^\W\d_][^\W\d_ -]*(?: [^\W\d_][^\W\d_ -]*){0,3})\s*", inner)
        if m:
            raw.append(m.group(1))
    return {t for t in map(_term, raw) if t}


def _forms(word: str) -> set[str]:
    """Singular and plural forms: Party/Parties, Employee/Employees, Copy/Copies, Box/Boxes."""
    out = {word}
    if word.endswith("ies"):
        out.add(word[:-3] + "y")
    if word.endswith("es"):
        out.add(word[:-2])
    if word.endswith("s"):
        out.add(word[:-1])
    if word.endswith("y"):
        out.add(word[:-1] + "ies")
    out |= {word + "s", word + "es"}
    return out


def kept_by_rule(phrase: str, defs: set[str]) -> bool:
    core = re.sub(r"^(?:the|a|an)\s+", "", phrase, flags=re.I)
    core = re.sub(r"['’]s$", "", core)
    return bool(_forms(core) & defs)


def used_in_lowercase(term: str, text: str) -> bool:
    """True if the term (or its singular/plural) also appears in the text in lowercase, as a word."""
    for form in _forms(term.lower()):
        if form != term and re.search(rf"{_NOT_AFTER_LETTER}{re.escape(form)}{_NOT_BEFORE_LETTER}", text):
            return True
    return False


def rule_kept_terms(defs: set[str], text: str) -> set[str]:
    """The defined terms Python may keep without asking the model: those the document also uses as an
    ordinary lowercase word ("party", "employee"), or that are on the built-in keep-list. A defined term
    that is only ever capitalised may be a short name ('Pinecrest Analytics ("Pinecrest")'), so the model
    labels it. Run once per document; pass the result to kept_by_rule."""
    return {d for d in defs if rk.is_kept(d) or used_in_lowercase(d, text)}


def _sentence_start(text: str, pos: int) -> bool:
    before = text[max(0, pos - 40):pos]
    if pos <= 40 and re.fullmatch(r"\s*[\"“'‘(\[]*", before):
        return True                                              # start of the document
    return not _ABBREVIATION.search(before) and bool(_SENTENCE_START.search(before))


def ordinary_word(word: str, text: str, protected: set[str] = frozenset()) -> bool:
    """A single capitalised word that is really an ordinary word: every capitalised use starts a sentence
    and the document also uses it in lowercase. A name used mid-sentence ("sent to Rose"), after a title
    ("Mr. Rose") or in `protected` (words of the matter list, casefolded) is not."""
    if " " in word or word.isupper() or word.casefold() in protected:
        return False
    lower = word[0].lower() + word[1:]
    if not re.search(rf"{_NOT_AFTER_LETTER}{re.escape(lower)}{_NOT_BEFORE_LETTER}", text):
        return False
    return all(_sentence_start(text, m.start())
               for m in re.finditer(rf"{_NOT_AFTER_LETTER}{re.escape(word)}{_NOT_BEFORE_LETTER}", text))


def _state_code_in_address(text: str, s: int, e: int, code: str) -> bool:
    """A two-letter state code ("IL", "SA") is a candidate only where it reads as part of an address:
    after a comma and a capitalised word on the same line ("Springfield, IL"), or before a postcode
    ("SA 5000", "IL 62704"); never on a line that is mostly capitals ("IN WITNESS WHEREOF")."""
    if code not in rk.STATE_CODES:
        return False
    line_start = text.rfind("\n", 0, s) + 1
    line_end = text.find("\n", e)
    line = text[line_start:line_end if line_end >= 0 else len(text)]
    letters = [c for c in line if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) > 0.6 * len(letters):
        return False
    before, after = text[line_start:s], text[e:line_end if line_end >= 0 else len(text)]
    return bool(re.search(r"[A-Z][^\W\d_]+,[ \t]*$", before) or re.match(r"[ \t]+\d{4,5}(?:-\d{4})?\b", after))


def _phrases(text: str):
    """(start, end) of each run of capitalised words on one line, with at most one connector between two
    of them. A line break ends a phrase, so a signature block's "EMPLOYEE", name and "Date" stay apart."""
    words = list(_WORD.finditer(text))
    i = 0
    while i < len(words):
        if not _capitalised(words[i].group(0)):
            i += 1
            continue
        start, end, j = words[i].start(), words[i].end(), i + 1
        while j < len(words) and not _POSSESSIVE.search(text[start:end]):     # "Dupont's Agreement": stop
            gap = text[end:words[j].start()]
            w = words[j].group(0)
            if w in rk.STATE_CODES and re.match(r"[ \t]+\d{4,5}(?:-\d{4})?\b", text[words[j].end():]):
                break                                    # "Sydney NSW 2000": "Sydney" and "NSW" stay apart
            if re.fullmatch(r"[^\S\n]+", gap) and _capitalised(w):
                end, j = words[j].end(), j + 1
            elif re.fullmatch(r"[^\S\n]+&[^\S\n]*", gap) and _capitalised(w):
                end, j = words[j].end(), j + 1
            elif (re.fullmatch(r"[^\S\n]+", gap) and w in CONNECTORS and j + 1 < len(words)
                  and re.fullmatch(r"[^\S\n]+", text[words[j].end():words[j + 1].start()])
                  and _capitalised(words[j + 1].group(0))):
                end, j = words[j + 1].end(), j + 2
            else:
                break
        yield start, end
        i = j


def candidates(text: str, protected: set[str] = frozenset()) -> dict[str, str]:
    """Flagged phrase -> one sentence it appears in. `protected`: casefolded words that are never
    dropped as ordinary words (the matter list's words)."""
    out: dict[str, str] = {}
    for s, e in _phrases(text):
        suffix = re.match(rf"(?:,[^\S\n]*|[^\S\n]+)((?:{rk._SUFFIX})(?:\.|(?![^\W\d_])))", text[e:e + 40], re.I)
        if suffix and suffix.group(1)[0].isupper():
            e += suffix.end()                                   # "Acme Robotics, Inc." is one name
        phrase = text[s:e].strip()
        phrase = _POSSESSIVE.sub("", phrase)                     # "Mireille Dupont's" -> "Mireille Dupont"
        words = phrase.split()
        while len(words) > 1 and (words[0] in _FUNCTION or rk.is_common_word(words[0]) or words[0] in CONNECTORS):
            words = words[1:]                                   # "Under Mireille Dupont" -> "Mireille Dupont"
        while words and words[0] in _FUNCTION:
            words = words[1:]
        phrase = " ".join(words)
        if (len(phrase) < 3 and not _state_code_in_address(text, s, e, phrase)) or phrase in out \
                or rk.is_suffix(phrase) or ordinary_word(phrase, text, protected):
            continue
        a = max(text.rfind("\n", 0, s), text.rfind(". ", 0, s)) + 1
        b = min([x for x in (text.find("\n", e), text.find(". ", e)) if x >= 0] or [len(text)])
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


def classify(model, items: list[tuple[str, str]], batch: int = 20, cache: dict | None = None) -> dict[str, str]:
    """{phrase: label}. `cache` maps (phrase, sentence) to a label the model gave before: those are not asked
    again, and new answers are added to it. A missing or unreadable label means redact, and is never cached."""
    import run_branches as rb
    cache = {} if cache is None else cache
    known = {item: label for item in items if (label := cache.get(item)) in LABELS}
    out = {p: label for (p, _), label in known.items()}
    todo = [item for item in items if item not in known]
    for k in range(0, len(todo), batch):
        chunk = todo[k:k + batch]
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
                if label in LABELS:
                    cache[chunk[n]] = label
        for p, _ in chunk:
            out.setdefault(p, "PERSON")                                       # missing -> redact
    return {p: out[p] for p, _ in items}                                      # in order, cached or not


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
    defs = rule_kept_terms(defined_terms(text), text)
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
