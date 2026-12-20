#!/usr/bin/env python3
"""Deterministic redaction of a private document before it is sent for mapping.

Layers, in order:
  1. Names, longest first: the matter list (names the firm already knows, and their aliases) and
     identifiers the local model found in the documents. See name_regex for how a name is matched:
     any script, decomposed accents, "_", digits and file punctuation as separators, never inside a
     longer word. Matter-list names and people match in any case; organisations and places the model
     found match only where capitalised, or inside a file name.
  2. Patterns: email addresses, URLs and domains, phone numbers, ABN/ACN/EIN-style identifiers,
     bank details (BSB, account numbers), street addresses, and every dollar amount.
Every distinct value gets one placeholder ([PARTY_1], [AMOUNT_3], ...) used for every mention, so
the mapping model still sees that two mentions are the same thing. The table of placeholders stays
local. check() is the gate before sending: it fails if any original value, or anything a pattern
still matches, remains in the outgoing text.
"""

from __future__ import annotations

import functools
import json
import re
import unicodedata
from pathlib import Path

import redaction_keep as rk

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


PLACEHOLDER = re.compile(r"\[([A-Z][A-Z_]*?)_(\d+)\]")

ANY_CASE = "any_case"          # matter-list names and people: every occurrence, in any case
CAPITALISED = "capitalised"    # organisations and places the model found: see name_regex
_MARKS = "\u0300-\u036f"      # combining accents (decomposed text)
_EDGE_BEFORE = rf"(?<![^\W\d_])(?<![{_MARKS}])"     # no letter or accent directly before
_EDGE_AFTER = rf"(?![^\W\d_])(?![{_MARKS}])"        # ... or directly after
_SEP = r"[\s_.\-]+"                                  # what may stand for a space inside a name


def _char(c: str) -> str:
    if c in "'’":
        return "['’]"
    d = unicodedata.normalize("NFD", c)
    return f"(?:{re.escape(c)}|{re.escape(d)})" if d != c else re.escape(c)


@functools.lru_cache(maxsize=4096)
def name_regex(alias: str) -> re.Pattern:
    """One name, in any script and case. Its spaces also match "_", "." and "-" ("Acme_Robotics"), its
    accents match composed or decomposed, and ' matches ’. It may touch digits, "_", "-", "." or "/"
    ("2024Acme_Robotics.docx") but never another letter, so "Ann" is not found in "Annual" or "Joanne".
    Redaction and check() both use it, so the gate flags exactly what redaction would replace."""
    alias = unicodedata.normalize("NFC", alias)
    body = _SEP.join("".join(_char(c) for c in tok) for tok in alias.split())
    return re.compile(_EDGE_BEFORE + body + _EDGE_AFTER, re.I)


def _file_like(s: str, a: int, b: int) -> bool:
    """True if s[a:b] sits inside a file name or similar token: a digit, "_", "/" or "\\" beside it,
    an extension after it, or "_" inside it."""
    before = s[a - 1] if a else " "
    after = s[b] if b < len(s) else " "
    return (before.isdigit() or before in "_/\\" or after.isdigit() or after in "_/\\"
            or (after == "." and b + 1 < len(s) and s[b + 1].isalnum()) or "_" in s[a:b])


def name_matches(s: str, alias: str, mode: str):
    """The occurrences of a name in s that redaction replaces (and check() flags)."""
    for m in name_regex(alias).finditer(s):
        first = m.group(0)[:1]
        if mode == ANY_CASE or not first.isalpha() or first.isupper() or _file_like(s, m.start(), m.end()):
            yield m


def _mode(entry) -> str:
    return entry[3] if len(entry) > 3 else ANY_CASE        # an old 3-field entry: the strictest mode


def key(s: str) -> str:
    """The comparison form of a name or value: composed accents, casefolded, ’ as '."""
    return unicodedata.normalize("NFC", s).casefold().replace("’", "'")


def _words(s: str) -> list[str]:
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", s).casefold())


class Redactor:
    def __init__(self, matter: dict | None = None):
        self.names: list[tuple] = []                        # (alias, kind, canonical, mode)
        self.table: dict[str, str] = {}                     # placeholder -> original (canonical) value
        self._by_value: dict[tuple[str, str], str] = {}     # (kind, key(value)) -> placeholder, once emitted
        self._counts: dict[str, int] = {}
        self._listed: set[str] = set()                      # key(canonical) of matter-list entities
        for e in (matter or {}).get("entities", []):
            self._listed.add(key(e["name"]))
            for alias in [e["name"]] + list(e.get("aliases", [])):
                self._add(alias, e["kind"], e["name"], ANY_CASE)
        self._link_short_names()

    def _add(self, alias: str, kind: str, canonical: str, mode: str) -> None:
        """Add one name and, for a company, its name without the suffix ("Acme Robotics, Inc." also
        adds "Acme Robotics"), both under one canonical value and so one placeholder. A company whose
        base name is already listed with the same kind ("Acme Robotics Inc" after "Acme Robotics, Inc.")
        joins that entity. If the alias is already listed, only its mode can change: any_case wins."""
        base = key(rk.strip_suffix(alias))
        for n in self.names:
            if n[1] == kind and key(rk.strip_suffix(n[0])) == base:
                canonical = n[2]
                break
        for a in dict.fromkeys([alias, rk.strip_suffix(alias)]):
            if len(a) < 2 or rk.is_suffix(a) or (a != alias and (len(a) < 3 or rk.is_kept(a))):
                continue
            for i, n in enumerate(self.names):
                if key(n[0]) == key(a):
                    if mode == ANY_CASE and _mode(n) != ANY_CASE:
                        self.names[i] = (n[0], n[1], n[2], ANY_CASE)
                    break
            else:
                self.names.append((a, kind, canonical, mode))
        self.names.sort(key=lambda t: -len(t[0]))

    def _link_short_names(self) -> None:
        """A model-found name that is the leading words of exactly one other entity of the same kind
        ("Acme" and "Acme Robotics, Inc."), or for a person the surname of exactly one other person
        ("Dupont" and "Mireille Dupont"), shares that entity's placeholder. Run after every add, since a
        longer name can arrive from a later document. A name whose placeholder was already emitted, and
        any matter-list entity, keeps its own."""
        entities: dict[str, dict[str, list[str]]] = {}
        for n in self.names:
            entities.setdefault(n[1], {})[n[2]] = _words(n[2])
        for i, n in enumerate(self.names):
            alias, kind, canonical = n[0], n[1], n[2]
            if (key(alias) != key(canonical) or key(canonical) in self._listed
                    or (kind, key(canonical)) in self._by_value):
                continue
            w = _words(alias)
            fits = {c for c, cw in entities.get(kind, {}).items()
                    if key(c) != key(canonical) and len(cw) > len(w)
                    and (cw[:len(w)] == w or (kind == "PERSON" and cw[-len(w):] == w))}
            if len(fits) == 1:
                self.names[i] = (alias, kind, fits.pop(), *n[3:])

    def add_names(self, found: list[tuple[str, str]]) -> None:
        """Add identifiers found in the document itself (phrase, kind), e.g. by the local model.
        A possessive is stored as its base name ("Mireille Dupont's" -> "Mireille Dupont"); a bare
        company suffix ("Inc") is never a name. People match in any case; organisations and places
        only where capitalised or inside a file name (see name_matches)."""
        for phrase, kind in found:
            phrase = re.sub(r"['’][sS]$", "", " ".join(phrase.split()))
            if len(phrase) < 2 or rk.is_suffix(phrase):
                continue
            self._add(phrase, kind, phrase, ANY_CASE if kind == "PERSON" else CAPITALISED)
        self._link_short_names()

    def _placeholder(self, kind: str, value: str) -> str:
        """The placeholder for a value, allocated when it is first used in redacted text."""
        k = (kind, key(value))
        if k not in self._by_value:
            self._counts[kind] = self._counts.get(kind, 0) + 1
            ph = f"[{kind}_{self._counts[kind]}]"
            self._by_value[k] = ph
            self.table[ph] = value
        return self._by_value[k]

    def redact(self, text: str) -> str:
        return self.redact_spans(text)[0]

    def redact_spans(self, text: str) -> tuple[str, list[tuple[int, int, int, int, str]]]:
        """Redact and record every replacement exactly: [(orig_start, orig_end, red_start, red_end,
        placeholder)]. Each pass replaces only inside text no earlier pass replaced."""
        segs: list[tuple[str, str | None, int]] = [(text, None, 0)]     # (text, placeholder, orig start)

        def apply(finder, value_of):
            nonlocal segs
            out = []
            for seg, ph, start in segs:
                if ph is not None or not seg:
                    out.append((seg, ph, start))
                    continue
                pos = 0
                for m in finder(seg):
                    if m.end() == m.start():
                        continue
                    if m.start() > pos:
                        out.append((seg[pos:m.start()], None, start + pos))
                    out.append((m.group(0), value_of(m), start + m.start()))
                    pos = m.end()
                if pos < len(seg):
                    out.append((seg[pos:], None, start + pos))
            segs = out

        # Structured identifiers first, whole: a name inside an email, web address, street address
        # or "ABN 12 345 ..." must not split it and leave the rest (a number, a postcode) behind.
        for kind, pat in PATTERNS:
            apply(pat.finditer, lambda m, kind=kind: self._placeholder(kind, " ".join(m.group(0).split())))
        for entry in self.names:
            alias, kind, canonical, mode = entry[0], entry[1], entry[2], _mode(entry)
            apply(lambda s, alias=alias, mode=mode: name_matches(s, alias, mode),
                  lambda m, kind=kind, canonical=canonical: self._placeholder(kind, canonical))
        for kind, pat in PATTERNS:
            apply(pat.finditer, lambda m, kind=kind: self._placeholder(kind, " ".join(m.group(0).split())))

        parts, spans, red_pos = [], [], 0
        for seg, ph, start in segs:
            if ph is None:
                parts.append(seg)
                red_pos += len(seg)
            else:
                parts.append(ph)
                spans.append((start, start + len(seg), red_pos, red_pos + len(ph), ph))
                red_pos += len(ph)
        return "".join(parts), spans

    @classmethod
    def from_saved(cls, table: dict, names: list) -> "Redactor":
        """Rebuild from a saved placeholder table and name list (for the gate and restore at send
        time, without the local model)."""
        r = cls(None)
        r.names = [tuple(n) for n in names]
        r.names.sort(key=lambda t: -len(t[0]))
        r.table = dict(table)
        for ph, value in r.table.items():
            m = PLACEHOLDER.fullmatch(ph)
            if m:
                kind = m.group(1)
                r._by_value[(kind, key(value))] = ph
                r._counts[kind] = max(r._counts.get(kind, 0), int(m.group(2)))
        return r

    def restore(self, text: str) -> str:
        for ph in sorted(self.table, key=len, reverse=True):
            text = text.replace(ph, self.table[ph])
        return text

    def check(self, outgoing: str) -> list[str]:
        """Problems that must block sending: original values still present, or pattern matches left.
        Names are looked for exactly as redaction looks for them (name_matches), in the text as sent
        and in its composed (NFC) form, with placeholders blanked out first."""
        problems = []
        texts = [PLACEHOLDER.sub("\x00", t) for t in dict.fromkeys(
            [outgoing, unicodedata.normalize("NFC", outgoing)])]
        for entry in self.names:
            if any(next(name_matches(t, entry[0], _mode(entry)), None) for t in texts):
                problems.append(f"original value still present: {entry[0]!r}")
        pattern_kinds = {k for k, _ in PATTERNS}
        for ph, value in self.table.items():                # names are covered above, with their mode
            m = PLACEHOLDER.fullmatch(ph)
            if m and m.group(1) in pattern_kinds and len(value) >= 4 \
                    and any(name_regex(value).search(t) for t in texts):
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
    known_kind = {key(a): e["kind"] for e in (matter or {}).get("entities", [])
                  for a in [e["name"]] + list(e.get("aliases", []))}
    for k in list(known_kind):
        known_kind.setdefault(key(rk.strip_suffix(k)), known_kind[k])   # "Acme Pty Ltd" also covers "Acme"
    known = [k for k in known_kind if len(k) >= 2]
    protected = {w for k in known for w in _words(k)}
    defs = nc.rule_kept_terms(nc.defined_terms(text), text)
    todo, queued, ruled = [], set(), []
    for phrase, sentence in nc.candidates(text, protected).items():
        low = key(phrase)
        if any(k == low for k in known):
            continue                                   # the matter list redacts it already
        hits = [k for k in known if len(k) > 3 and name_regex(k).search(low)]
        pieces = [phrase]
        if hits:
            # "Marlow Health and Acme": the listed name is redacted anyway, but the rest of the
            # phrase may be another identifier, so it is still labelled.
            rest = phrase
            for k in sorted(hits, key=len, reverse=True):
                rest = name_regex(k).sub("|", unicodedata.normalize("NFC", rest))
            conn = "|".join(re.escape(c) for c in nc.CONNECTORS)
            pieces = [re.sub(rf"^(?:(?:{conn})\s+)+|(?:\s+(?:{conn}))+$",
                             "", p.strip(" ,;'’-"), flags=re.I).strip() for p in rest.split("|")]
        for piece in pieces:
            if len(piece) < 3 or not piece[:1].isupper() or piece.lower() in queued:
                continue
            if any(k == key(piece) for k in known) or rk.is_kept(piece) or rk.is_suffix(piece):
                continue                               # listed, or on the built-in keep-list
            queued.add(piece.lower())
            if nc.kept_by_rule(piece, defs):
                ruled.append(piece)                    # the document defines it as a term: keep
                continue
            todo.append((piece, sentence))
    labels = nc.classify(model, todo) if todo else {}
    found = [(p, MODEL_KIND[lab]) for p, lab in labels.items() if lab in nc.IDENTIFIER]
    # A kept phrase that is the short form of a name is redacted too: its leading words ('Pinecrest' for
    # 'Pinecrest Analytics, Inc.'), or a person's surname ('Dupont' for 'Mireille Dupont'). The Redactor
    # gives it the longer name's placeholder when exactly one name fits (see Redactor._link_short_names).
    names = [(w, kind) for w, kind in [(_words(k), known_kind[k]) for k in known] + [(_words(p), k) for p, k in found]
             if w]
    for piece in ruled + [p for p, lab in labels.items() if lab not in nc.IDENTIFIER]:
        w = _words(piece)
        if not w or rk.is_kept(piece) or rk.is_suffix(piece):
            continue
        kinds = {kind for nw, kind in names
                 if len(nw) > len(w) and (nw[:len(w)] == w or (kind == "PERSON" and nw[-len(w):] == w))}
        if kinds:                                      # several names: the strictest kind; still redacted
            order = ["PERSON", "PARTY", "PLACE"]
            found.append((piece, min(kinds, key=lambda k: order.index(k) if k in order else len(order))))
    return found, labels


def load_matter(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))
