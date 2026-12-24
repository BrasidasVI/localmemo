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
local. A value the user chose to keep as written (matter["keep"]) is left alone wherever it appears as a
whole word, along with anything inside it, and check() does not flag it. check() is the gate before sending: it fails if any original value, or anything a pattern
still matches, remains in the outgoing text.
"""

from __future__ import annotations

import bisect
import functools
import itertools
import json
import re
import unicodedata
from pathlib import Path
from typing import Callable

import redaction_keep as rk
from name_classify import CONNECTORS, MARKS, UPPER

SPLIT_CONNECTORS = {"of", "and"}             # where a joined name may be split (see Redactor)

# Street addresses, in English and the common European forms. A name word starts with a capital letter
# (UPPER: Unicode Lu and Lt) and holds letters, combining marks, ' ’ and -, never "."; words are joined by
# spaces or tabs only, never a line break.
_NAME = rf"[{UPPER}][{MARKS}]*(?:[^\W\d_][{MARKS}]*|['’\-](?=[^\W\d_]))*"
_PARTICLE = r"(?:de[ \t]+la|de|del|du|des|la|le|les|da|di|della|dos|das|do|van|der|von)"
_LEAD = rf"(?:{_PARTICLE}[ \t]+|[dlDL]['’])*"
_STREET_NAME = rf"{_LEAD}{_NAME}(?:[ \t]+{_LEAD}{_NAME}){{0,3}}"
_TYPE_FIRST = (r"rue|avenue|av\.|boulevard|bd\.?|chemin|allée|impasse|place|quai|route|calle|avenida|paseo|camino|"
               r"carrera|via|viale|piazza|corso|vicolo|largo|rua|travessa|praça|plaza|laan|straat")
_TYPE_BEFORE_NUMBER = r"Calle|Avenida|Paseo|Camino|Carrera|Via|Viale|Piazza|Corso|Vicolo|Largo|Rua|Travessa|Praça|Plaza|Straße|Strasse"
_COMPOUND = r"straße|strasse|str\.|weg|gasse|platz|allee|damm|ufer|steig|straat|laan|gracht"   # not "ring": "During 2025"
_POSTCODE_CITY = rf"(?:,?[ \t]*\d{{4,5}}[ \t]+{_NAME}(?:[ \t]+{_NAME})?)?"
ADDRESS = re.compile(
    # 1. English: number, name, street type ("18 Tannery Lane", "8 Gölçük Street")
    r"\b(?:(?:Level|Suite|Unit)\s+\d+[A-Z]?,\s*)?\d+[A-Z]?(?:-\d+)?[ \t]+" + rf"(?:{_NAME}[ \t]+){{1,3}}"
    r"(?:Street|St|Lane|Ln|Drive|Dr|Road|Rd|Rise|Avenue|Ave|Way|Place|Pl|Court|Ct|Parade|Pde|Highway|Hwy|Boulevard|Crescent|Cres|Close|Terrace)\b"
    r"(?:,\s*(?:[A-Z][a-z]+\s+){1,3}(?:NSW|VIC|QLD|SA|WA|TAS|ACT|NT)\s+\d{4})?"
    # 2. number, then type and name ("12 rue de la Paix, 75002 Paris", "12 rue d'Amsterdam")
    + rf"|\b\d+[A-Za-z]?(?:[ \t]?(?:bis|ter))?,?[ \t]+(?i:{_TYPE_FIRST})[ \t]+{_STREET_NAME}{_POSTCODE_CITY}"
    # 3. type and name, then number ("Calle Mayor 5", "Via Roma, 10", "Rua das Flores nº 7")
    + rf"|\b(?:{_TYPE_BEFORE_NUMBER})[ \t]+{_STREET_NAME},?[ \t]*(?:n[º°o.][ \t]*)?\d+[A-Za-z]?\b{_POSTCODE_CITY}"
    # 4. compound street name, then number ("Hauptstraße 12", "Königsallee 4")
    + rf"|(?<![^\W\d_])[{UPPER}][{MARKS}]*(?:[^\W\d_][{MARKS}]*){{2,}}?(?i:{_COMPOUND})[ \t]+\d+[A-Za-z]?\b{_POSTCODE_CITY}")

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("URL", re.compile(r"\bhttps?://\S+|\bwww\.[\w-]+(?:\.[\w-]+)+\S*")),
    ("ABN", re.compile(r"\b(?:ABN|ACN|ARBN|EIN|TFN)\s*:?\s*\d[\d ]{7,14}\d\b")),
    ("ACCOUNT", re.compile(r"\bBSB\s*:?\s*\d{3}-?\d{3}\b|\baccount number\s*:?\s*[\d ]{6,14}\d\b", re.I)),
    ("PHONE", re.compile(r"(?:\+61\s?\d|\(0\d\)|\b0\d)[\d ]{7,11}\d\b|\b04\d{2}\s?\d{3}\s?\d{3}\b")),
    ("ADDRESS", ADDRESS),
    ("AMOUNT", re.compile(r"(?:A|AU|US)?\$\s?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s?(?:million|billion|m|bn)\b)?", re.I)),
]


# A web address written without "www." whose site name was redacted ("Visit Docusign.com"): the parts
# around the name. See Redactor._join_domains.
_DOMAIN_HEAD = re.compile(r"(?<![\w@.-])(?:\w+[.-])+\Z")
_DOMAIN_TAIL = re.compile(r"\.(?:com|net|org|gov)\b(?:\.[a-z]{2}\b)?(?:/[^\s<>()\"']*)?")
PLACEHOLDER = re.compile(r"\[([A-Z][A-Z_]*?)_(\d+)\]")

TEXT = "TEXT"                  # text redacted exactly as written (see overlay): [TEXT_1]
MAX_SAME = 200                 # times one problem is reported by Redactor.leaks
ANY_CASE = "any_case"          # matter-list names and people: every occurrence, in any case
CAPITALISED = "capitalised"    # organisations and places the model found: see name_regex
_MARKS = MARKS                   # combining marks in every script (see name_classify.MARKS)
_MARK = re.compile(f"[{_MARKS}]")
_SEP = r"[\s_.\-]*"                                  # what may stand for a space inside a name (or nothing)


def _char(c: str) -> str:
    if c in "'’":
        return "['’]"
    d = unicodedata.normalize("NFD", c)
    return f"(?:{re.escape(c)}|{re.escape(d)})" if d != c else re.escape(c)


def _name_pattern(alias: str, sep: str) -> str:
    alias = unicodedata.normalize("NFC", alias)
    return sep.join("".join(_char(c) for c in tok) for tok in alias.split())


@functools.lru_cache(maxsize=4096)
def name_regex(alias: str) -> re.Pattern:
    """One name, in any script and case, with no letter or combining mark directly before or after it.
    Its spaces also match "_", "." and "-" ("Acme_Robotics"); its accents match composed or decomposed;
    ' matches ’. Used to find known names inside candidates and pattern values in check(); name_matches
    is the fuller rule that redaction and the name checks in check() share."""
    return re.compile(rf"(?<![^\W\d_])(?<![{_MARKS}]){_name_pattern(alias, r'[\s_.\-]+')}(?![^\W\d_])(?![{_MARKS}])",
                      re.I)


@functools.lru_cache(maxsize=4096)
def _name_core(alias: str) -> re.Pattern:
    """The same name unanchored, and with words that may also run together ("AcmeRobotics")."""
    return re.compile(_name_pattern(alias, _SEP), re.I)


def _is_letter(c: str) -> bool:
    return c.isalpha() or bool(_MARK.match(c))


def _base_before(s: str, a: int) -> str:
    """The character before position a, looking past combining marks to the letter they belong to."""
    i = a - 1
    while i >= 0 and _MARK.match(s[i]):
        i -= 1
    return s[i] if i >= 0 else ""


def _edges_ok(s: str, a: int, b: int) -> bool:
    """No letter (or combining mark) directly before or after s[a:b], except at a camelCase boundary:
    "OfferAcme" (lowercase, then the match starting uppercase) or "AcmeOffer" (the match ending lowercase,
    then uppercase). So "Ann" is not found in "Annual" or "Joanne", nor "Zoe" in "Zoë" written
    decomposed, but "Acme" is found in "AcmeOffer"."""
    before = s[a - 1] if a else ""
    after = s[b] if b < len(s) else ""
    if before and _is_letter(before) and not (_base_before(s, a).islower() and s[a].isupper()):
        return False
    if after and (_MARK.match(after) or (_is_letter(after) and not (_base_before(s, b).islower() and after.isupper()))):
        return False
    return True


def _file_like(s: str, a: int, b: int) -> bool:
    """True if s[a:b] sits inside a file name or similar token: a digit, "_", "/" or "\\" beside it,
    an extension after it, or "_" inside it."""
    before = s[a - 1] if a else " "
    after = s[b] if b < len(s) else " "
    return (before.isdigit() or before in "_/\\" or after.isdigit() or after in "_/\\"
            or (after == "." and b + 1 < len(s) and s[b + 1].isalnum()) or "_" in s[a:b])


class _Match:
    """A name occurrence, with the parts of re.Match that redaction uses."""
    __slots__ = ("_s", "_a", "_b")

    def __init__(self, s: str, a: int, b: int):
        self._s, self._a, self._b = s, a, b

    def start(self) -> int:
        return self._a

    def end(self) -> int:
        return self._b

    def group(self, n: int = 0) -> str:
        return self._s[self._a:self._b]


def _short_caps(alias: str) -> bool:
    """An all-caps name of up to three letters ("SA", "IN", "NSW"): found only in capitals, so "IN" (a
    state) never redacts "In this Agreement"."""
    letters = [c for c in alias if c.isalpha()]
    return 0 < len(letters) <= 3 and alias.isupper()


def name_matches(s: str, alias: str, mode: str, listed: bool = False):
    """The occurrences of a name in s that redaction replaces and check() flags. any_case accepts any
    case; capitalised needs an uppercase (or non-letter) first character, or a file-like context. A short
    all-caps name the model found must match in capitals. Every start position is tried, so a rejected
    match never hides an overlapping good one."""
    rx, pos, i = _name_core(alias), 0, 0
    caps = _short_caps(alias) and not listed
    while True:
        m = rx.search(s, i)
        if not m:
            return
        a, b = m.start(), m.end()
        i = a + 1
        if a < pos or b == a or not _edges_ok(s, a, b):
            continue
        text, first = m.group(0), s[a]
        if caps:
            ok = text.isupper() or _file_like(s, a, b)
        else:
            ok = mode == ANY_CASE or not first.isalpha() or first.isupper() or _file_like(s, a, b)
        if ok:
            pos = i = b
            yield m


def _mode(entry) -> str:
    return entry[3] if len(entry) > 3 else ANY_CASE        # an old 3-field entry: the strictest mode


def key(s: str) -> str:
    """The comparison form of a name or value: composed accents, casefolded, ’ as '."""
    return unicodedata.normalize("NFC", s).casefold().replace("’", "'")


def _value_key(kind: str, value: str) -> tuple[str, str]:
    """What makes two values the same. TEXT is kept exactly: "ABC" and "abc" are restored as written."""
    return kind, value if kind == TEXT else key(value)


def _words(s: str) -> list[str]:
    return re.findall(rf"(?:[^\W_]|[{_MARKS}])+", unicodedata.normalize("NFC", s).casefold())


def kept_regex(value: str) -> re.Pattern:
    """Where a kept value appears as a whole: any case, any spacing, never inside a longer word or number
    ("$500" is not found in "$5000" or "$500,000")."""
    words = value.split()
    first, last = words[0][0], words[-1][-1]
    before = r"(?<!\w)" if first.isalnum() or first == "$" else ""
    before += r"(?<!\d[.,])" if first.isdigit() else ""
    after = r"(?!\w)" if last.isalnum() else ""
    after += r"(?![.,]\d)" if last.isdigit() else ""
    return re.compile(before + r"\s+".join(map(re.escape, words)) + after, re.I)


def within(ranges: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(a <= start and end <= b for a, b in ranges)


class Redactor:
    def __init__(self, matter: dict | None = None):
        self.names: list[tuple] = []                        # (alias, kind, canonical, mode), longest first
        self.table: dict[str, str] = {}                     # placeholder -> original (canonical) value
        self._by_value: dict[tuple[str, str], str] = {}     # (kind, key(value)) -> placeholder, once emitted
        self._counts: dict[str, int] = {}
        self._reserved: dict[tuple[str, str], str] = {}     # placeholders an earlier request used (see reserve)
        self._listed_entries = [(alias, e["kind"], e["name"]) for e in (matter or {}).get("entities", [])
                                for alias in [e["name"]] + list(e.get("aliases", []))]
        self._listed: set[str] = {key(e["name"]) for e in (matter or {}).get("entities", [])}
        self._fixed: list[tuple] = []                       # entries loaded by from_saved, used as they are
        self._found: list[tuple[str, str]] = []             # (phrase, kind) found in the documents
        self._pinned: dict[str, tuple[str, str]] = {}       # key(alias) -> (kind, canonical) once emitted
        self._keep = [kept_regex(v) for v in (matter or {}).get("keep", []) if v.split()]
        self._rebuild()

    def kept_ranges(self, text: str) -> list[tuple[int, int]]:
        """Where the values kept as written are in text. Nothing wholly inside one is replaced or flagged."""
        return [m.span() for rx in self._keep for m in rx.finditer(text)]

    def _rebuild(self) -> None:
        """Build the name list from the matter list, any saved names and the found names: split joined
        names, link short names, then pin every alias already emitted to the entity it was emitted as,
        so text already redacted stays consistent whatever arrives later."""
        self.names = [tuple(n) for n in self._fixed]
        for alias, kind, canonical in self._listed_entries:
            self._add(alias, kind, canonical, ANY_CASE)
        for phrase, kind in self._split_joined():
            self._add(phrase, kind, phrase, ANY_CASE if kind == "PERSON" else CAPITALISED)
        self._link_short_names()
        for i, n in enumerate(self.names):
            pin = self._pinned.get(key(n[0]))
            if pin and (n[1], n[2]) != pin:
                self.names[i] = (n[0], pin[0], pin[1], *n[3:])
        self.names.sort(key=lambda t: -len(t[0]))

    def _split_joined(self) -> list[tuple[str, str]]:
        """Found names, with each joined name ("Ángel Ruiz of Bellweather & Strand LLP") split at its
        connector when one side is a name in its own right: the matter list, another found name, or either
        without its company suffix. A side on the keep-list ("State" in "State of Delaware") is dropped;
        the other new side is PARTY if it has a company suffix, else the joined name's kind. A name already
        emitted is never split."""
        kinds: dict[tuple, str] = {}
        for alias, kind, _ in self._listed_entries:
            kinds.setdefault(tuple(_words(alias)), kind)
            kinds.setdefault(tuple(_words(rk.strip_suffix(alias))), kind)
        for phrase, kind in self._found:
            kinds.setdefault(tuple(_words(phrase)), kind)
            kinds.setdefault(tuple(_words(rk.strip_suffix(phrase))), kind)
        out, queue, seen = [], list(self._found), set()
        while queue:
            phrase, kind = queue.pop(0)
            if key(phrase) in seen:
                continue
            seen.add(key(phrase))
            tokens = phrase.split()
            sides = None
            if key(phrase) not in self._pinned:
                for i in range(1, len(tokens) - 1):
                    if tokens[i].casefold() in SPLIT_CONNECTORS:
                        left, right = " ".join(tokens[:i]), " ".join(tokens[i + 1:])
                        if tuple(_words(left)) in kinds or tuple(_words(right)) in kinds:
                            sides = [left, right]
                            break
            if sides is None:
                out.append((phrase, kind))
                continue
            for side in sides:
                side = side.strip(" ,;")
                if len(side) < 2 or rk.is_kept(side) or rk.is_suffix(side):
                    continue
                k = kinds.get(tuple(_words(side))) or ("PARTY" if rk.strip_suffix(side) != side else kind)
                queue.append((side, k))
        return out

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

    def _link_short_names(self) -> None:
        """A found name that is the leading words of exactly one other entity of the same kind ("Acme" and
        "Acme Robotics, Inc."), or for a person the surname of exactly one other person ("Dupont" and
        "Mireille Dupont"), shares that entity's placeholder. Never across a connector: "Ángel Ruiz" is
        not linked into "Ángel Ruiz of ...". Matter-list entities keep their own."""
        entities: dict[str, dict[str, list[str]]] = {}
        for n in self.names:
            entities.setdefault(n[1], {})[n[2]] = _words(n[2])
        for i, n in enumerate(self.names):
            alias, kind, canonical = n[0], n[1], n[2]
            if key(alias) != key(canonical) or key(canonical) in self._listed:
                continue
            w = _words(alias)
            fits = {c for c, cw in entities.get(kind, {}).items()
                    if key(c) != key(canonical) and len(cw) > len(w)
                    and ((cw[:len(w)] == w and cw[len(w)] not in CONNECTORS)
                         or (kind == "PERSON" and cw[-len(w):] == w and cw[-len(w) - 1] not in CONNECTORS))}
            if len(fits) == 1:
                self.names[i] = (alias, kind, fits.pop(), *n[3:])

    def add_names(self, found: list[tuple[str, str]]) -> None:
        """Add identifiers found in the document itself (phrase, kind), e.g. by the local model.
        A possessive is stored as its base name ("Mireille Dupont's" -> "Mireille Dupont"); a bare
        company suffix ("Inc") is never a name. People match in any case; organisations and places
        only where capitalised or inside a file name (see name_matches)."""
        have = {key(p) for p, _ in self._found}
        for phrase, kind in found:
            phrase = re.sub(r"['’][sS]$", "", " ".join(phrase.split()))
            if len(phrase) < 2 or rk.is_suffix(phrase) or key(phrase) in have:
                if key(phrase) in have and kind == "PERSON":     # a person wins: any_case is stricter
                    self._found = [(p, "PERSON" if key(p) == key(phrase) else k) for p, k in self._found]
                continue
            have.add(key(phrase))
            self._found.append((phrase, kind))
        self._rebuild()

    def _emit(self, alias: str, kind: str, canonical: str) -> str:
        self._pinned.setdefault(key(alias), (kind, canonical))
        return self._placeholder(kind, canonical)

    def _placeholder(self, kind: str, value: str) -> str:
        """The placeholder for a value, allocated when it is first used in redacted text."""
        k = _value_key(kind, value)
        if k not in self._by_value:
            ph = self._reserved.get(k)
            if ph is None:
                self._counts[kind] = self._counts.get(kind, 0) + 1
                ph = f"[{kind}_{self._counts[kind]}]"
            self._by_value[k] = ph
            self.table[ph] = value
        return self._by_value[k]

    def reserve(self, table: dict, names: list) -> None:
        """Give every value of an earlier table the placeholder it had there, and never that placeholder to
        another value: a model that has read the earlier text must not see one name mean two things. `names`
        (that redactor's) keeps each name with the entity it was redacted as, unless the matter list has it."""
        listed = {key(alias) for alias, _, _ in self._listed_entries}
        used = {_value_key(m.group(1), v) for ph, v in table.items() if (m := PLACEHOLDER.fullmatch(ph))}
        for n in names:
            if key(n[0]) not in listed and _value_key(n[1], n[2]) in used:
                self._pinned.setdefault(key(n[0]), (n[1], n[2]))
        for ph, value in table.items():
            if m := PLACEHOLDER.fullmatch(ph):
                self._reserved[_value_key(m.group(1), value)] = ph
                self._counts[m.group(1)] = max(self._counts.get(m.group(1), 0), int(m.group(2)))

    def redact(self, text: str) -> str:
        return self.redact_spans(text)[0]

    def redact_spans(self, text: str) -> tuple[str, list[tuple[int, int, int, int, str]]]:
        """Redact and record every replacement exactly: [(orig_start, orig_end, red_start, red_end,
        placeholder)]. Each pass replaces only inside text no earlier pass replaced."""
        segs: list[tuple[str, str | None, int]] = [(text, None, 0)]     # (text, placeholder, orig start)

        kept = self.kept_ranges(text)

        def apply(finder, value_of):
            nonlocal segs
            out = []
            for seg, ph, start in segs:
                if ph is not None or not seg:
                    out.append((seg, ph, start))
                    continue
                pos = 0
                for m in finder(seg):
                    if m.end() == m.start() or within(kept, start + m.start(), start + m.end()):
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
                  lambda m, alias=alias, kind=kind, canonical=canonical: self._emit(alias, kind, canonical))
        for kind, pat in PATTERNS:
            apply(pat.finditer, lambda m, kind=kind: self._placeholder(kind, " ".join(m.group(0).split())))

        segs = self._join_domains(segs)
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

    def _join_domains(self, segs: list[tuple[str, str | None, int]]) -> list[tuple[str, str | None, int]]:
        """Give a web address whose site name was redacted one URL placeholder for all of it, instead of
        leaving "[PARTY_1].com"."""
        out: list[tuple[str, str | None, int]] = []
        for seg, ph, start in segs:
            tail = _DOMAIN_TAIL.match(seg) if ph is None and out and out[-1][1] is not None else None
            if tail is None:
                out.append((seg, ph, start))
                continue
            name, _, at = out.pop()
            if out and out[-1][1] is None and (head := _DOMAIN_HEAD.search(out[-1][0])):
                before, _, before_at = out.pop()
                if head.start():
                    out.append((before[:head.start()], None, before_at))
                name, at = head.group(0) + name, before_at + head.start()
            address = name + tail.group(0)
            out.append((address, self._placeholder("URL", " ".join(address.split())), at))
            if tail.end() < len(seg):
                out.append((seg[tail.end():], None, start + tail.end()))
        return out

    @classmethod
    def from_saved(cls, table: dict, names: list, keep: list[str] = ()) -> "Redactor":
        """Rebuild from a saved placeholder table and name list (for the gate and restore at send
        time, without the local model)."""
        r = cls({"keep": list(keep)})
        r._fixed = [tuple(n) for n in names]
        r._pinned = {key(n[0]): (n[1], n[2]) for n in r._fixed}
        r._rebuild()
        r.table = dict(table)
        for ph, value in r.table.items():
            m = PLACEHOLDER.fullmatch(ph)
            if m:
                kind = m.group(1)
                r._by_value[_value_key(kind, value)] = ph
                r._counts[kind] = max(r._counts.get(kind, 0), int(m.group(2)))
        return r

    def restore(self, text: str) -> str:
        # One pass: a value may itself contain text that looks like a placeholder.
        return PLACEHOLDER.sub(lambda m: self.table.get(m.group(0), m.group(0)), text)

    def check(self, outgoing: str) -> list[str]:
        """Problems that must block sending: original values still present, or pattern matches left.
        Names are looked for exactly as redaction looks for them (name_matches), in the text as sent
        and in its composed (NFC) form, with placeholders blanked out first."""
        return list(dict.fromkeys(problem for problem, _ in self.leaks(outgoing)))

    def leaks(self, outgoing: str, exact=()) -> list[tuple[str, tuple[int, int] | None]]:
        """Every problem check() reports, with where it is in the text: (start, end), or None when it is only
        found in the composed form. `exact` are strings the user chose to redact (see overlay): they must be
        gone too, and are looked for as they are written. Each message is reported at most MAX_SAME times."""
        problems: list[tuple[str, tuple[int, int] | None]] = []
        texts = [PLACEHOLDER.sub(lambda m: "\x00" * len(m.group(0)), t) for t in dict.fromkeys(
            [outgoing, unicodedata.normalize("NFC", outgoing)])]

        kept = [self.kept_ranges(t) for t in texts]
        sent_kept = self.kept_ranges(outgoing)

        def report(message: str, find) -> None:
            """Every match in the text as sent; if there is none, whether the composed form has one."""
            found = (m.span() for m in find(texts[0]))
            hits = list(itertools.islice((h for h in found if not within(kept[0], *h)), MAX_SAME))
            if hits:
                problems.extend((message, h) for h in hits)
            elif any(not within(k, *m.span()) for t, k in zip(texts[1:], kept[1:]) for m in find(t)):
                problems.append((message, None))

        for entry in self.names:
            report(f"original value still present: {entry[0]!r}",
                   lambda t, e=entry: iter(name_matches(t, e[0], _mode(e))))
        pattern_kinds = {k for k, _ in PATTERNS}
        for ph, value in self.table.items():                # names are covered above, with their mode
            m = PLACEHOLDER.fullmatch(ph)
            if m and m.group(1) in pattern_kinds and len(value) >= 4:
                report(f"original value still present: {value!r}", name_regex(value).finditer)
        for value in exact:
            report(f"exact redaction still present: {value!r}", re.compile(re.escape(value)).finditer)
        for kind, pat in PATTERNS:
            for m in pat.finditer(outgoing):
                if within(sent_kept, *m.span()):
                    continue
                problems.append((f"{kind} pattern still matches: {m.group(0)!r}", m.span()))
        for m in re.finditer(r"[\w.+-]+@\[|\]\.(?:com|net|org|gov)\b|@[\w-]+\.", outgoing):
            if within(sent_kept, *m.span()):
                continue
            problems.append((f"part of an email or web address left: {m.group(0)!r}", m.span()))
        return problems


def overlay(original: str, spans: list, ranges: list[tuple[int, int]],
            placeholder: Callable[[str], str]) -> tuple[str, list[tuple[int, int, int, int, str]]]:
    """Redact more of a text that redact_spans has already redacted: (redacted text, spans).

    `ranges` are (start, end) in the original. A range wholly inside one span is already redacted and is
    dropped. Each other range is united with every span and range it overlaps (and every range it touches), and
    the union gets one new placeholder; the other spans stay as they are. So this only ever adds coverage."""
    starts = [s[0] for s in spans]

    def covered(a: int, b: int) -> bool:
        i = bisect.bisect_right(starts, a) - 1
        return i >= 0 and b <= spans[i][1]

    items = [(a, b, None) for a, b in ranges if a < b and not covered(a, b)]
    if not items:
        return _rebuild(original, [(s[0], s[1], s[4]) for s in spans])
    items += [(s[0], s[1], s[4]) for s in spans]
    merged: list[list] = []                     # [start, end, placeholder or None (new), end of its last range]
    for a, b, ph in sorted(items, key=lambda x: (x[0], x[1])):
        last = merged[-1] if merged else None
        if last and (a < last[1] or (ph is None and a == last[1] == last[3])):
            last[1], last[2] = max(last[1], b), None
            if ph is None:
                last[3] = max(last[3], b)
        else:
            merged.append([a, b, ph, b if ph is None else -1])
    return _rebuild(original, [(a, b, ph or placeholder(original[a:b])) for a, b, ph, _ in merged])


def _rebuild(original: str, cover: list[tuple[int, int, str]]) -> tuple[str, list[tuple[int, int, int, int, str]]]:
    parts, spans, pos, red = [], [], 0, 0
    for a, b, ph in cover:
        parts += [original[pos:a], ph]
        red += a - pos
        spans.append((a, b, red, red + len(ph), ph))
        red += len(ph)
        pos = b
    return "".join(parts) + original[pos:], spans


MODEL_KIND = {"PERSON": "PERSON", "ORGANISATION": "PARTY", "PLACE": "PLACE"}


def _cut(s: str, alias: str) -> str:
    """s with every occurrence of the name replaced by "|"."""
    out, pos = [], 0
    for m in name_regex(alias).finditer(s):
        out += [s[pos:m.start()], "|"]
        pos = m.end()
    return "".join(out) + s[pos:]


def model_identifiers(text: str, model, matter: dict | None = None, cache: dict | None = None) -> tuple[list[tuple[str, str]], dict]:
    """Ask the local model which capitalised phrases are identifiers.

    Python flags every capitalised phrase (name_classify.candidates). It keeps the document's own
    defined terms without asking, and skips phrases the matter list already covers. The model labels
    the rest; an unreadable or missing label counts as an identifier, so doubt means redact.
    `cache` holds labels the model gave before (see name_classify.classify).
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
        nfc = unicodedata.normalize("NFC", phrase)
        hits = [k for k in known if len(k) > 3 and name_regex(k).search(nfc)]
        pieces = [phrase]
        if hits:
            # "Marlow Health and Acme": the listed name is redacted anyway, but the rest of the
            # phrase may be another identifier, so it is still labelled.
            rest = phrase
            for k in sorted(hits, key=len, reverse=True):
                rest = _cut(unicodedata.normalize("NFC", rest), k)
            conn = "|".join(re.escape(c) for c in CONNECTORS)
            pieces = [re.sub(rf"^(?:(?:{conn})\s+)+|(?:\s+(?:{conn}))+$",
                             "", p.strip(" ,;'’-"), flags=re.I).strip() for p in rest.split("|")]
        for piece in pieces:
            if (len(piece) < 3 and piece not in rk.STATE_CODES) or not piece[:1].isupper() or piece.lower() in queued:
                continue
            if any(k == key(piece) for k in known) or rk.is_kept(piece) or rk.is_suffix(piece):
                continue                               # listed, or on the built-in keep-list
            queued.add(piece.lower())
            if nc.kept_by_rule(piece, defs):
                ruled.append(piece)                    # the document defines it as a term: keep
                continue
            todo.append((piece, sentence))
    labels = nc.classify(model, todo, cache=cache) if todo else {}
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
