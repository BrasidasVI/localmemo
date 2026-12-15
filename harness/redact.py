#!/usr/bin/env python3
"""Deterministic redaction of a private document before it is sent for mapping.

Layers, in order:
  1. The matter list: names the firm already knows (parties, people, related entities) and their
     aliases, longest first, matched exactly (case-insensitive, on word boundaries).
  2. Patterns: email addresses, URLs and domains, phone numbers, ABN/ACN/EIN-style identifiers,
     bank details (BSB, account numbers), street addresses, and every dollar amount.
Every distinct value gets one placeholder ([PARTY_1], [AMOUNT_3], ...) used for every mention, so
the mapping model still sees that two mentions are the same thing. The table of placeholders stays
local. check() is the gate before sending: it fails if any original value, or anything a pattern
still matches, remains in the outgoing text.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("URL", re.compile(r"\bhttps?://\S+|\bwww\.[\w-]+(?:\.[\w-]+)+\S*")),
    ("ABN", re.compile(r"\b(?:ABN|ACN|ARBN|EIN|TFN)\s*:?\s*\d[\d ]{7,14}\d\b")),
    ("ACCOUNT", re.compile(r"\bBSB\s*:?\s*\d{3}-?\d{3}\b|\baccount number\s*:?\s*[\d ]{6,14}\d\b", re.I)),
    ("PHONE", re.compile(r"(?:\+61\s?\d|\(0\d\)|\b0\d)[\d ]{7,11}\d\b|\b04\d{2}\s?\d{3}\s?\d{3}\b")),
    ("ADDRESS", re.compile(
        r"\b(?:(?:Level|Suite|Unit)\s+\d+[A-Z]?,\s*)?\d+[A-Z]?(?:-\d+)?\s+(?:[A-Z][a-z]+\s+){1,3}"
        r"(?:Street|St|Lane|Ln|Drive|Dr|Road|Rd|Rise|Avenue|Ave|Way|Place|Pl|Court|Ct|Parade|Pde|Highway|Hwy|Boulevard|Crescent|Cres|Close|Terrace)\b"
        r"(?:,\s*(?:[A-Z][a-z]+\s+){1,3}(?:NSW|VIC|QLD|SA|WA|TAS|ACT|NT)\s+\d{4})?")),
    ("AMOUNT", re.compile(r"(?:A|AU|US)?\$\s?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s?(?:million|billion|m|bn)\b)?", re.I)),
]


class Redactor:
    def __init__(self, matter: dict | None = None):
        self.names: list[tuple[str, str, str]] = []        # (alias, kind, canonical)
        for e in (matter or {}).get("entities", []):
            for alias in [e["name"]] + list(e.get("aliases", [])):
                self.names.append((alias, e["kind"], e["name"]))
        self.names.sort(key=lambda t: -len(t[0]))
        self.table: dict[str, str] = {}                     # placeholder -> original (canonical) value
        self._by_value: dict[tuple[str, str], str] = {}
        self._counts: dict[str, int] = {}

    def add_names(self, found: list[tuple[str, str]]) -> None:
        """Add identifiers found in the document itself (phrase, kind), e.g. by the local model."""
        have = {a.lower() for a, _, _ in self.names}
        for phrase, kind in found:
            if phrase.lower() not in have:
                self.names.append((phrase, kind, phrase))
                have.add(phrase.lower())
        self.names.sort(key=lambda t: -len(t[0]))

    def _placeholder(self, kind: str, value: str) -> str:
        key = (kind, value.lower())
        if key not in self._by_value:
            self._counts[kind] = self._counts.get(kind, 0) + 1
            ph = f"[{kind}_{self._counts[kind]}]"
            self._by_value[key] = ph
            self.table[ph] = value
        return self._by_value[key]

    def redact(self, text: str) -> str:
        # Contact strings first, whole: a name inside an email or web address must not split it.
        for kind, pat in PATTERNS[:2]:
            text = pat.sub(lambda m, kind=kind: self._placeholder(kind, m.group(0)), text)
        for alias, kind, canonical in self.names:
            ph = self._placeholder(kind, canonical)
            text = re.sub(rf"(?<![\w-]){re.escape(alias)}(?![\w-])", ph, text, flags=re.I)
        for kind, pat in PATTERNS:
            text = pat.sub(lambda m, kind=kind: self._placeholder(kind, " ".join(m.group(0).split())), text)
        return text

    def restore(self, text: str) -> str:
        for ph in sorted(self.table, key=len, reverse=True):
            text = text.replace(ph, self.table[ph])
        return text

    def check(self, outgoing: str) -> list[str]:
        """Problems that must block sending: original values still present, or pattern matches left."""
        problems = []
        low = outgoing.lower()
        originals = set(self.table.values()) | {a for a, _, _ in self.names}
        for value in originals:
            if len(value) >= 4 and re.search(rf"(?<![\w-]){re.escape(value.lower())}(?![\w-])", low):
                problems.append(f"original value still present: {value!r}")
        for kind, pat in PATTERNS:
            for m in pat.finditer(outgoing):
                problems.append(f"{kind} pattern still matches: {m.group(0)!r}")
        for m in re.finditer(r"[\w.+-]+@\[|\]\.(?:com|net|org|gov)\b|@[\w-]+\.", outgoing):
            problems.append(f"part of an email or web address left: {m.group(0)!r}")
        return problems


MODEL_KIND = {"PERSON": "PERSON", "ORGANISATION": "PARTY", "PLACE": "PLACE"}


def model_identifiers(text: str, model, matter: dict | None = None) -> tuple[list[tuple[str, str]], dict]:
    """Ask the local model which capitalised phrases are identifiers.

    Python flags every capitalised phrase (name_classify.candidates). It keeps the document's own
    defined terms without asking, and skips phrases the matter list already covers. The model labels
    the rest; an unreadable or missing label counts as an identifier, so doubt means redact.
    Returns ([(phrase, kind)], {phrase: label}) for the identifiers and every label given."""
    import name_classify as nc
    known = [a.lower() for e in (matter or {}).get("entities", []) for a in [e["name"]] + list(e.get("aliases", []))]
    defs = nc.defined_terms(text)
    todo = []
    for phrase, sentence in nc.candidates(text).items():
        low = phrase.lower()
        if any(k == low or (len(k) > 3 and k in low) for k in known):
            continue                                   # the matter list redacts it already
        if nc.kept_by_rule(phrase, defs):
            continue                                   # the document defines it: keep
        todo.append((phrase, sentence))
    labels = nc.classify(model, todo) if todo else {}
    found = [(p, MODEL_KIND[lab]) for p, lab in labels.items() if lab in nc.IDENTIFIER]
    return found, labels


def load_matter(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))
