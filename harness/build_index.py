#!/usr/bin/env python3
"""Build a reference-only branch index for one document. No model calls.

Usage: python harness/build_index.py <doc_id>

Inputs:  documents/.extracted/<doc_id>.txt     the text (references are its line numbers)
         maps/<doc_id>.terms.json               Savant's concept families (build_terms.py)
         maps/<doc_id>.json                     Savant's v1 map: global rules and modifier links
Output:  maps/<doc_id>.index.json

The index holds no summaries of the law, only pointers:
  nodes     sections (or unnumbered blocks) with a short label and a line range
  concepts  concept families -> every node where any wording of the concept occurs (found by
            plain text search, so the list is complete for the wordings it knows)
  cites     node -> nodes it refers to (found by citation patterns)
  links     node -> nodes Savant marked as modifying it (overrides, exceptions, scope ...)
  globals   nodes that govern how the whole document is read
"""

from __future__ import annotations

import bisect
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EXTRACT_DIR = ROOT / "documents" / ".extracted"
MAPS_DIR = ROOT / "maps"

MAX_NODE_CHARS = 9_000           # larger sections are split into line windows (fits an 8k-token chunk)
LABEL_CHARS = 90


# ------------------------------------------------------------------ segmentation

class Node:
    __slots__ = ("key", "label", "ctx", "start_line", "end_line", "start", "end", "part", "pages")

    def __init__(self, key, label, ctx, start_line):
        self.key, self.label, self.ctx, self.start_line = key, label, ctx, start_line
        self.end_line = start_line
        self.start = self.end = 0
        self.part = None
        self.pages: set = set()

    def as_dict(self):
        return {"key": self.key, "label": self.label, "ctx": self.ctx,
                "lines": [self.start_line, self.end_line], "chars": [self.start, self.end],
                "part": self.part,
                "pages": sorted(self.pages, key=lambda p: int(p)) if self.pages else []}


def _clip(text: str, n: int = LABEL_CHARS) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 3].rstrip() + "..."


CAA_DIV = re.compile(r"^DIVISION ([A-Z]{1,2})—")
CAA_TITLE = re.compile(r"^TITLE ([IVXLC]+)\b")
CAA_SEC = re.compile(r"^SEC\. (\d+[A-Z]?)\.\s*(.*)")
CAPS = re.compile(r"^[A-Z][A-Z0-9 ,.'’&()\-—:]{5,}$")
CAA_PAGE = re.compile(r"^H\. R\. 133—(\d+)$")
CORP_PAGE = re.compile(r"^(?:(\d+) Corporations Act 2001|.*Corporations Act 2001 (\d+))$")

CORP_CTX = re.compile(r"^(Chapter|Part|Division|Subdivision) ([0-9]+[A-Z]*(?:\.[0-9]+[A-Z]*)?)\b")
CORP_SEC = re.compile(r"^(\d{1,4}[A-Z]{0,4}) ([A-Z(‘'\"].*)$")
CORP_NOISE = re.compile(r"Corporations Act 2001$|\.{3,}|\s\d+$|^Compilation No|^Authorised Version")

FAR_PART = re.compile(r"^PART (\d{1,2})—")
FAR_SUBPART = re.compile(r"^Subpart (\d{1,2}\.\d{1,2})—")
FAR_SEC = re.compile(r"^(\d{1,2}\.\d{3,4}(?:-\d+)*) ([A-Z].*)")

# Private contracts (client matters): documents joined by "=== Document N (category) ===" headers.
CON_DOC = re.compile(r"^=== Document (\d+) \(([^)]*)\) ===$")
CON_SCHED = re.compile(r"^(Schedule|Annexure|Appendix)\s+([A-Z0-9]+)\b", re.I)
CON_CLAUSE = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(?!messages?$)\S")   # "17 messages": a printed email thread
# Laws added to a matter. A law is split at its own section headings, in whichever of these styles it uses:
#   named    "Labor Code Section 206.5" alone on a line      (any document)
#   worded   "Section 12", "Sec. 12. Title", "§ 12 Title", "Article 6"   (documents filed as a statute)
#   numbered "206.5. An employer shall..." / "21 Recovery of possession" (documents filed as a statute)
STATUTE_NUM = r"\d+(?:\.\d+)*[A-Za-z]{0,2}(?![\w])"
CON_STATUTE = re.compile(rf"^([A-Z][\w&'’., ]{{0,60}}?\b(?:Code|Act|Law|Laws|Statutes?|Regulations?)(?: \d{{4}})?),?\s+"
                         rf"(?:Section|Sec\.|§|Article)\s*({STATUTE_NUM})\.?$")
_WORDED = re.compile(rf"^(Section|SECTION|Sec\.|SEC\.|§|Article|ARTICLE)\s*({STATUTE_NUM})(?:[.:—–-]?\s*$|[.:—–-]\s+\S|\s+[A-Z(])")
_NUMBERED = re.compile(rf"^()({STATUTE_NUM})\.?\s+[A-Z(“\"]")
STATUTE_STYLES = {"named": CON_STATUTE, "worded": _WORDED, "numbered": _NUMBERED}
STATUTE_MIN_HEADINGS = 3
_LAW_NAME = re.compile(r"\b((?:[A-Z][\w'’&]*\s+(?:(?:of|and|the|for)\s+)*){1,7}(?:Code|Act|Law|Regulations?|Directive)(?:\s+\d{4})?)\b")
INDEX_VERSION = 2            # contract indexes: 2 adds statute sections and quote-located references


def statute_docs(lines: list[str]) -> dict[str, str]:
    """The matter's documents that are laws, and the heading style each is split by."""
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    filed: dict[str, bool] = {}
    last: dict[str, float] = {}
    here = "1"
    for line in lines:
        s = line.strip()
        m = CON_DOC.match(s)
        if m:
            here = m.group(1)
            filed[here] = bool(re.search(r"statut|regulation|legislation", m.group(2), re.I))
            continue
        for style, pat in STATUTE_STYLES.items():
            if style != "named" and not filed.get(here):
                continue
            h = pat.match(s)
            if h and style == "numbered":      # real section numbers climb; numbered prose does not
                n = float(re.match(r"\d+(?:\.\d+)?", h.group(2)).group(0))
                if not last.get(here, 0) <= n <= last.get(here, 0) + 100:
                    continue
                last[here] = n
            if h:
                counts[here][style] += 1
    out = {}
    for d, by in counts.items():
        style = next((k for k in STATUTE_STYLES if by[k] >= STATUTE_MIN_HEADINGS), None)
        if style:
            out[d] = style
    return out


_STATUTE_LIST = (rf"{STATUTE_NUM}(?:\([A-Za-z0-9]{{1,4}}\))*"
                 rf"(?:(?:\s*,\s*(?:and\s+|or\s+)?|\s+(?:and|or|to)\s+){STATUTE_NUM}(?:\([A-Za-z0-9]{{1,4}}\))*)*")
STATUTE_CITE = re.compile(
    rf"(?:(?P<pre>\b[A-Za-z][A-Za-z&'’ ]{{0,60}}\b(?:code|act)(?:\s+\d{{4}})?)\s*,?\s*(?:sections?|secs?\.?|§+)?|\b(?:sections?|secs?\.|articles?)|§+)\s*"
    rf"(?P<nums>{_STATUTE_LIST})(?:\s+of\s+(?P<post>[A-Za-z][^.;,()\n]{{2,80}}))?", re.I)
_OTHER_LAW = re.compile(r"\b(code|act|title|regulations?|constitution|statutes)\b", re.I)


def statute_refs(text: str) -> list[tuple[str, str]]:
    """(law named with the citation or "", section number) for every section a text cites."""
    out = []
    for m in STATUTE_CITE.finditer(text):
        law = m.group("pre") or ""
        post = m.group("post") or ""
        if not law and _OTHER_LAW.search(post) and not re.match(r"this (code|act)\b", post, re.I):
            law = post
        law = " ".join(law.lower().replace("labour", "labor").split())
        nums = re.sub(r"\([A-Za-z0-9]{1,4}\)", " ", m.group("nums"))
        out += [(law, n) for n in re.findall(STATUTE_NUM, nums)]
    return out


def detect_heading(doc: str, line: str, state: dict):
    """Return (key, label) when the line starts a new node, else None. Updates context state."""
    s = line.strip()
    if not s:
        return None
    if doc == "caa2021":
        m = CAA_DIV.match(s)
        if m and not state.get("body"):
            return None          # the contents list at the top repeats every division heading
        if m:
            state["div"], state["title"] = m.group(1), ""
            return (f"{m.group(1)}:L", s)
        m = CAA_TITLE.match(s)
        if m:
            state["title"] = m.group(1)
            return None
        m = CAA_SEC.match(s)
        if m:
            if m.group(1) not in ("1", "2"):   # SEC. 2 is the table of contents
                state["body"] = True
            return (f"{state.get('div', '0')}:{m.group(1)}", s)
        if (CAPS.match(s) and len(s.split()) >= 2 and not CAA_PAGE.match(s)
                and not s.endswith(("—", ".—", ",", "AND", "OF", "THE"))):
            return (f"{state.get('div', '0')}:L", s)
        return None
    if doc == "corporations_act":
        m = CORP_CTX.match(s)
        if m and not CORP_NOISE.search(s):
            state[m.group(1).lower()] = m.group(2)
            if m.group(1) == "Chapter":
                state["part"] = state["division"] = ""
            return None
        m = CORP_SEC.match(s)
        if m and not CORP_NOISE.search(s) and len(m.group(2)) > 3:
            return (f"s {m.group(1)}", s)
        return None
    if doc == "far":
        m = FAR_PART.match(s)
        if m:
            state["part"], state["subpart"] = m.group(1), ""
            return (f"PART {m.group(1)}", s)
        m = FAR_SUBPART.match(s)
        if m:
            state["subpart"] = m.group(1)
            return (f"Subpart {m.group(1)}", s)
        m = FAR_SEC.match(s)
        if m:
            return (m.group(1), s)
        return None
    if doc == "contract":
        m = CON_DOC.match(s)
        if m:
            state["doc"], state["scope"] = m.group(1), ""
            return (f"D{m.group(1)}", s)
        if state.get("doc", "1") in state.get("statutes", ()):
            style = state["statutes"][state.get("doc", "1")]
            m = STATUTE_STYLES[style].match(s)          # nothing else in a law starts a section
            if m and style == "numbered":
                n, was = float(re.match(r"\d+(?:\.\d+)?", m.group(2)).group(0)), state.get("last", 0)
                if state.get("last_doc") != state.get("doc"):
                    was, state["last_doc"] = 0, state.get("doc")
                if not was <= n <= was + 100:
                    m = None
                else:
                    state["last"] = n
            return (f"D{state.get('doc', '1')}:§{m.group(2)}", s) if m else None
        m = CON_SCHED.match(s)
        if m:
            key = f"D{state.get('doc', '1')}:{m.group(1).capitalize()} {m.group(2).upper()}"
            state["scope"] = key
            return (key, s)
        m = CON_CLAUSE.match(s)
        if m and not state.get("scope"):     # numbered items inside a schedule stay in its body
            return (f"D{state.get('doc', '1')}:{m.group(1)}", s)
        return None
    raise ValueError(f"no segmentation rules for {doc}")


def context_of(doc: str, state: dict) -> dict:
    if doc == "caa2021":
        return {"division": state.get("div", "0"), "title": state.get("title", "")}
    if doc == "corporations_act":
        return {k: state.get(k, "") for k in ("chapter", "part", "division")}
    if doc == "contract":
        return {"doc": state.get("doc", "1"), "scope": state.get("scope", "")}
    return {"part": state.get("part", ""), "subpart": state.get("subpart", "")}


def segment(doc: str, text: str) -> list[dict]:
    lines = text.split("\n")
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line) + 1)
    state: dict = {"statutes": statute_docs(lines)} if doc == "contract" else {}
    nodes: list[Node] = []
    current = Node("front", "Front matter", {}, 1)
    previous_heading_line = -10
    page_re = CAA_PAGE if doc == "caa2021" else CORP_PAGE if doc == "corporations_act" else None
    for i, line in enumerate(lines):
        if page_re is not None:
            pm = page_re.match(line.strip())
            if pm:
                state["page"] = next(g for g in pm.groups() if g)
                current.pages.add(state["page"])
                continue
        hit = detect_heading(doc, line, state)
        if hit is None:
            continue
        key, label = hit
        if "§" in key and key == current.key:
            continue                         # two versions of one section printed together stay together
        # consecutive heading lines (agency name, then account name) join one block
        if key.endswith(":L") and i - previous_heading_line <= 2:
            current.label = _clip(current.label + " / " + line.strip())
            previous_heading_line = i
            continue
        current.end_line = i
        nodes.append(current)
        if key.endswith(":L"):
            key = f"{key}{i + 1}"
        current = Node(key, _clip(label), context_of(doc, state), i + 1)
        if state.get("page"):
            current.pages.add(state["page"])
        previous_heading_line = i
    current.end_line = len(lines)
    nodes.append(current)

    out: list[Node] = []
    for node in nodes:
        node.start = offsets[node.start_line - 1]
        node.end = offsets[node.end_line]
        if node.end - node.start <= MAX_NODE_CHARS:
            out.append(node)
            continue
        # split a long node into line windows; keep the key with a ~n suffix
        start_line, part = node.start_line, 1
        while start_line <= node.end_line:
            end_line = start_line
            while end_line < node.end_line and offsets[end_line] - offsets[start_line - 1] < MAX_NODE_CHARS:
                end_line += 1
            piece = Node(node.key if part == 1 else f"{node.key}~{part}", node.label, node.ctx, start_line)
            piece.end_line, piece.start, piece.end = end_line, offsets[start_line - 1], offsets[end_line]
            piece.part = part
            piece.pages = node.pages
            out.append(piece)
            start_line, part = end_line + 1, part + 1
    return [n.as_dict() for n in out if n.end > n.start]


# ------------------------------------------------------------------ references

_DATE_TIME = re.compile(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{1,2}:\d{2}(?:\s*[AP]M)?\b", re.I)
_CLAUSE_WORD = re.compile(r"\b(?:clauses?|cl|sections?|secs?|paragraphs?|para|schedule|annexure|appendix|item)\b"
                          r"|^\s*\d+(?:\.\d+)*\s*$|\d+\.\d+", re.I)

def _same_law(mine: str, cited: str) -> bool:
    """"housing act 1988" is cited as "Housing Act 1988" or "the Housing Act"; "penal code" is neither."""
    if mine in cited:
        return True
    return not re.search(r"\d{4}", cited) and re.sub(r"\s+\d{4}$", "", mine) in cited


class Resolver:
    """Turn a provision reference into node indexes. Duplicate keys resolve to the largest node
    (so a contents-list line loses to the section body)."""

    def __init__(self, doc: str, nodes: list[dict], text: str | None = None):
        self.doc = doc
        self.nodes = nodes
        self.text = text
        self._locator = None
        self.notes: list[str] = []              # ambiguous references settled by a default
        self.by_key: dict[str, int] = {}
        for i, n in enumerate(nodes):
            base = n["key"].split("~")[0]
            old = self.by_key.get(base)
            if old is None or (n["chars"][1] - n["chars"][0]) > (nodes[old]["chars"][1] - nodes[old]["chars"][0]):
                if n.get("part") in (None, 1):
                    self.by_key[base] = i
        self.clause_docs: dict[str, list[str]] = defaultdict(list)   # contract: clause -> documents
        self.laws: dict[str, str] = {}                               # contract: statute document -> its name
        if doc == "contract":
            for k, i in self.by_key.items():
                if ":" not in k:
                    continue
                d, clause = k[1:].split(":", 1)
                self.clause_docs[clause].append(d)
                if clause.startswith("§") and d not in self.laws:
                    self.laws[d] = self._law_name(d, nodes[i])
        self.groups: dict[str, list[int]] = defaultdict(list)   # chapter/part/subpart -> nodes
        for i, n in enumerate(nodes):
            for k, v in (n.get("ctx") or {}).items():
                if v and k in ("chapter", "part", "subpart"):
                    self.groups[f"{k} {v}".lower()].append(i)

    def section(self, ref: str, division: str | None = None, doc: str | None = None,
                quote: str | None = None) -> int | None:
        ref = ref or ""
        if self.doc == "contract":
            return self._contract(ref, doc, quote)
        if self.doc == "caa2021":
            dm = re.search(r"[Dd]ivision[\s\-]+([A-Z]{1,2})\b", ref)
            sm = re.search(r"[Ss](?:ec(?:tion|\.)?)\s*(\d+[A-Z]?)", ref)
            if not sm:
                return None
            div = dm.group(1) if dm else (division or "0")
            return self.by_key.get(f"{div}:{sm.group(1)}")
        if self.doc == "corporations_act":
            m = re.search(r"(?:^|[^\w.])(\d{1,4}[A-Z]{0,4})(?:\(|\b)", ref)
            return self.by_key.get(f"s {m.group(1)}") if m else None
        m = re.search(r"\b(\d{1,2}\.\d{3,4}(?:-\d+)*)", ref)
        return self.by_key.get(m.group(1)) if m else None

    def _law_name(self, d: str, node: dict) -> str:
        """What a law calls itself: in its section headings, else near its beginning ("" if nowhere)."""
        m = CON_STATUTE.match(node.get("label", ""))
        if not m and self.text is not None and f"D{d}" in self.by_key:
            a = self.nodes[self.by_key[f"D{d}"]]["chars"][0]
            m = _LAW_NAME.search(" ".join(self.text[a:a + 2000].split("\n", 1)[-1].split()))
        return re.sub(r"^the ", "", " ".join(m.group(1).lower().split())) if m else ""

    def at_quote(self, quote: str | None) -> int | None:
        """The section holding a verbatim quote."""
        if not quote or self.text is None:
            return None
        if self._locator is None:
            from build_map import QuoteLocator
            self._locator = QuoteLocator(self.text)
        pos, _ = self._locator.locate(quote)
        if pos is None:
            return None
        return next((i for i, n in enumerate(self.nodes) if n["chars"][0] <= pos < n["chars"][1]), None)

    def statute(self, law: str, num: str, doc: str | None = None) -> int | None:
        """A statute's section by number. A named law must be one of the matter's; with no law named,
        the citing statute wins, else the only statute that has the section."""
        docs = self.clause_docs.get(f"§{num}", [])
        if law:
            docs = [d for d in docs if self.laws.get(d) and _same_law(self.laws[d], law)]
        elif doc in self.laws:
            docs = [d for d in docs if d == doc]
        return self.by_key[f"D{docs[0]}:§{num}"] if len(docs) == 1 else None

    def _contract(self, ref: str, doc: str | None, quote: str | None) -> int | None:
        """'clause 9.1', 'cl 9.1', '9.1', 'Schedule 2', 'Annexure A', optionally 'Document 2 ...'.
        An explicit document wins; else the only document with that clause; else the one holding the
        reference's quote; else the referring document; else the first (noted)."""
        km = re.match(r"^\s*\[?D(\d+)(?::\s*(.+?))?\]?\s*$", ref)
        if km:                                   # the index's own keys: D2:9.1, D1:Schedule 2, D3
            if not km.group(2):
                return self.by_key.get(f"D{km.group(1)}")
            sfx = km.group(2).strip()
            if sfx.startswith("§"):
                sfx = sfx.split("(")[0].strip()
            sm = re.fullmatch(r"(Schedule|Annexure|Appendix)\s+([A-Za-z0-9]+)", sfx, re.I)
            key = f"{sm.group(1).capitalize()} {sm.group(2).upper()}" if sm else sfx
            return self.by_key.get(f"D{km.group(1)}:{key}")
        dm = re.search(r"\bDocument\s+(\d+)\b", ref, re.I)
        rest = ref[:dm.start()] + ref[dm.end():] if dm else ref
        cited = statute_refs(rest)
        if cited and (cited[0][0] or (dm.group(1) if dm else doc) in self.laws):
            return self.statute(*cited[0], doc=dm.group(1) if dm else doc)
        rest = _DATE_TIME.sub(" ", rest)
        if quote and not dm and not _CLAUSE_WORD.search(rest):     # "Email, J. Smith, 3/30/2026": no clause
            hit = self.at_quote(quote)
            if hit is not None:
                return hit
        sm = re.search(r"\b(Schedule|Annexure|Appendix)\s+([A-Z0-9]+)\b", rest, re.I)
        if sm:
            key = f"{sm.group(1).capitalize()} {sm.group(2).upper()}"
        else:
            cm = re.search(r"(?<![\d.])(\d{1,2}(?:\.\d{1,2}){0,3})(?![\d])", rest)
            if not cm:
                return self.statute(*cited[0]) if cited else None
            key = cm.group(1)
        if dm:
            return self.by_key.get(f"D{dm.group(1)}:{key}")
        docs = sorted(self.clause_docs.get(key, []), key=int)
        if not docs:
            return self.statute(*cited[0]) if cited else None
        if len(docs) == 1:
            return self.by_key[f"D{docs[0]}:{key}"]
        # Several documents have this clause. The reference's own verbatim quote is the best evidence
        # ("Side Letter 1.1" quoted from the side letter), then the referring document.
        hit = self.at_quote(quote)
        if hit is not None:
            d = (self.nodes[hit].get("ctx") or {}).get("doc")
            if d in docs:
                return self.by_key[f"D{d}:{key}"]
        if doc in docs:
            return self.by_key[f"D{doc}:{key}"]
        if len(docs) > 1:
            self.notes.append(f"{ref!r}: ambiguous across documents {docs}; took Document {docs[0]}")
        return self.by_key[f"D{docs[0]}:{key}"]

    def resolve(self, ref: str, division: str | None = None, doc: str | None = None,
                quote: str | None = None) -> list[int]:
        """A section, or every node of a chapter/part/subpart."""
        hit = self.section(ref, division, doc=doc, quote=quote)
        if hit is not None:
            return [hit]
        if self.doc == "contract":
            return []
        for kind in ("chapter", "part", "subpart"):
            m = re.search(rf"\b{kind}\s+(\d+[A-Z]*(?:\.\d+[A-Z]*)?)", ref, re.I)
            if m and f"{kind} {m.group(1)}".lower() in self.groups:
                return self.groups[f"{kind} {m.group(1)}".lower()]
        return []


CORP_CITE = re.compile(r"\b(?:sections?|subsections?|ss?|paragraphs?)\s+((?:\d{1,4}[A-Z]{0,4}(?:\(\w{1,4}\))*"
                       r"(?:\s*,\s*|\s+and\s+|\s+or\s+|\s+to\s+)?)+)")
CORP_GROUP_CITE = re.compile(r"\b(Chapter \d+[A-Z]?|Part \d+[A-Z]?\.\d+[A-Z]?)\b")
CAA_CITE = re.compile(r"\bsec(?:tion|\.)\s+(\d+[A-Z]?)(?:\([a-z0-9]+\))*\s+of\s+(this Act|this division|division ([A-Z]{1,2}))",
                      re.I)
FAR_CITE = re.compile(r"\b(\d{1,2}\.\d{3,4}(?:-\d+)*)\b")
FAR_GROUP_CITE = re.compile(r"\b(subpart \d{1,2}\.\d{1,2}|part \d{1,2})\b", re.I)
CON_CITE = re.compile(r"\b(?:clauses?|cl\.?|section)\s+\d{1,2}(?:\.\d{1,2})*(?![\d])|\b(?:Schedule|Annexure|Appendix)\s+[A-Z0-9]+\b",
                      re.I)


def citations(doc: str, text: str, node: dict, resolver: Resolver, self_index: int) -> set[int]:
    body = text[node["chars"][0]:node["chars"][1]]
    found: set[int] = set()
    if doc == "corporations_act":
        for m in CORP_CITE.finditer(body):
            for num in re.findall(r"\d{1,4}[A-Z]{0,4}", m.group(1)):
                hit = resolver.section(num)
                if hit is not None:
                    found.add(hit)
        for m in CORP_GROUP_CITE.finditer(body):
            found.add(("group", m.group(1).lower()))  # type: ignore[arg-type]
    elif doc == "caa2021":
        division = (node.get("ctx") or {}).get("division", "0")
        for m in CAA_CITE.finditer(body):
            target_div = m.group(3) or division
            hit = resolver.section(f"Division {target_div} Sec. {m.group(1)}")
            if hit is not None:
                found.add(hit)
    elif doc == "contract":
        here = (node.get("ctx") or {}).get("doc")
        for law, num in statute_refs(body) if resolver.laws else ():
            hit = resolver.statute(law, num, here) if law or here in resolver.laws else None
            if hit is not None:
                found.add(hit)
        for m in CON_CITE.finditer(body) if here not in resolver.laws else ():
            hit = resolver.section(m.group(0), doc=here)
            if hit is not None:
                found.add(hit)
    elif doc == "far":
        for m in FAR_CITE.finditer(body):
            hit = resolver.section(m.group(1))
            if hit is not None:
                found.add(hit)
        for m in FAR_GROUP_CITE.finditer(body):
            found.add(("group", m.group(1).lower()))  # type: ignore[arg-type]
    else:
        raise ValueError(f"no citation rules for {doc}")
    found.discard(self_index)
    return found


# ------------------------------------------------------------------ concepts

def _variant_pattern(variant: str, acronym: bool) -> re.Pattern | None:
    v = " ".join(str(variant).split())
    if len(v) < 2 or len(v) > 80:
        return None
    words = [re.escape(w) for w in v.split(" ")]
    body = r"[\s\-]+".join(words)            # tolerate line breaks and hyphens between words
    flags = 0 if acronym else re.I
    return re.compile(rf"(?<![\w]){body}(?![\w])", flags)


def concept_index(concepts: list[dict], text: str, node_starts: list[int]) -> list[dict]:
    """Every node where any wording of each concept occurs. Plain-language wordings are kept for
    matching questions but usually do not occur in the text."""
    merged: dict[str, dict] = {}
    for c in concepts:
        label = " ".join(str(c.get("label", "")).split())
        if not label:
            continue
        entry = merged.setdefault(label.lower(), {"label": label, "variants": set(), "plain": set(),
                                                  "acronyms": set(), "defined_at": set()})
        entry["variants"].update(str(v) for v in c.get("variants") or [] if isinstance(v, str))
        entry["plain"].update(str(v) for v in c.get("plain") or [] if isinstance(v, str))
        for a in c.get("acronyms") or []:
            if isinstance(a, dict) and a.get("short") and a.get("long"):
                entry["acronyms"].add((str(a["short"]), str(a["long"])))
        if c.get("defined_at"):
            entry["defined_at"].add(str(c["defined_at"]))

    pattern_cache: dict[tuple[str, bool], list[int]] = {}

    def hits(variant: str, acronym: bool) -> list[int]:
        key = (variant.lower() if not acronym else variant, acronym)
        if key not in pattern_cache:
            pat = _variant_pattern(variant, acronym)
            pattern_cache[key] = [m.start() for m in pat.finditer(text)] if pat else []
        return pattern_cache[key]

    out = []
    for entry in merged.values():
        counts: dict[int, int] = defaultdict(int)
        found_variants = []
        wordings = [(v, False) for v in entry["variants"]] + [(v, False) for v in entry["plain"]]
        for short, long in entry["acronyms"]:
            wordings += [(short, True), (long, False)]
        for wording, acronym in wordings:
            positions = hits(wording, acronym)
            if positions:
                found_variants.append(wording)
            for pos in positions:
                counts[bisect.bisect_right(node_starts, pos) - 1] += 1
        out.append({
            "label": entry["label"],
            "variants": sorted(found_variants),
            "search_words": sorted({w for w, _ in wordings}),
            "defined_at": sorted(entry["defined_at"]),
            "nodes": sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])),
        })
    out.sort(key=lambda c: c["label"].lower())
    return out


def locate_entries(resolver: Resolver, entries) -> list[dict]:
    """Where each map entry's rule and modifiers sit in a client matter: [{entry, node, mods: [(modifier,
    node)]}], node None when unknown. A reference that neither names a clause nor has a findable quote
    takes the place its document name ("Offer Key Terms (Summary)") always resolved to elsewhere."""
    out, places = [], defaultdict(set)

    def name(ref) -> str:
        return str(ref or "").split(",")[0].strip().lower()

    for e in entries or []:
        if not isinstance(e, dict):
            continue
        rule = e.get("rule") if isinstance(e.get("rule"), dict) else {}
        node = resolver.section(str(rule.get("ref", "")), quote=rule.get("quote"))
        here = (resolver.nodes[node].get("ctx") or {}).get("doc") if node is not None else None
        mods = [(m, resolver.section(str(m.get("ref", "")), doc=here, quote=m.get("quote")))
                for m in e.get("modifiers") or [] if isinstance(m, dict)]
        for ref, n in [(rule.get("ref"), node)] + [(m.get("ref"), n) for m, n in mods]:
            if n is not None:
                places[name(ref)].add(n)
        out.append({"entry": e, "node": node, "mods": mods})

    def settle(ref, n):
        known = places.get(name(ref), ())
        return next(iter(known)) if n is None and len(known) == 1 else n

    for x in out:
        x["node"] = settle((x["entry"].get("rule") or {}).get("ref"), x["node"])
        x["mods"] = [(m, settle(m.get("ref"), n)) for m, n in x["mods"]]
    return out


def locate_chains(resolver: Resolver, chains) -> list[dict]:
    """The map's whole chains with each step's place: [{chain, steps: [(step, node or None)]}]."""
    out = []
    for c in chains or []:
        steps = [s for s in (c.get("steps") or [] if isinstance(c, dict) else []) if isinstance(s, dict)]
        placed = []
        for s in steps:
            d = re.search(r"\d+", str(s.get("document") or ""))
            here = d.group() if d else None
            node = resolver.section(str(s.get("ref", "")), doc=here, quote=s.get("quote"))
            if node is None and here:                       # known document, unknown clause
                node = resolver.by_key.get(f"D{here}")
            placed.append((s, node))
        if steps:
            out.append({"chain": c, "steps": placed})
    return out


# ------------------------------------------------------------------ main

def build(doc: str, kinds: tuple[str, ...] = ("terms", "situations")) -> dict:
    """Index one of the public documents from its fixed files."""
    text = (EXTRACT_DIR / f"{doc}.txt").read_text(encoding="utf-8")
    v1 = json.loads((MAPS_DIR / f"{doc}.json").read_text(encoding="utf-8"))
    concepts = []
    for kind in kinds:          # Savant vocabulary ("terms") and lay-to-legal thesaurus ("situations")
        path = MAPS_DIR / f"{doc}.{kind}.json"
        if path.exists():
            for c in json.loads(path.read_text(encoding="utf-8")).get("concepts", []):
                if isinstance(c, dict):
                    c["kind"] = kind
                    concepts.append(c)
    return build_from(doc, text, v1, concepts, doc_id=doc)


def build_from(ruleset: str, text: str, v1: dict, concepts=(), doc_id: str | None = None) -> dict:
    """Index a text with a ruleset ("caa2021", "corporations_act", "far" or "contract"). No file I/O."""
    doc = ruleset
    nodes = segment(doc, text)
    resolver = Resolver(doc, nodes, text)
    starts = [n["chars"][0] for n in nodes]

    cites: dict[int, set[int]] = {}
    group_cites: dict[int, set[str]] = {}
    for i, n in enumerate(nodes):
        found = citations(doc, text, n, resolver, i)
        cites[i] = {x for x in found if isinstance(x, int)}
        group_cites[i] = {x[1] for x in found if isinstance(x, tuple)}

    cited_by: dict[int, set[int]] = defaultdict(set)
    for i, targets in cites.items():
        for t in targets:
            cited_by[t].add(i)
    group_cited_by: dict[str, set[int]] = defaultdict(set)
    for i, groups in group_cites.items():
        for g in groups:
            group_cited_by[g].add(i)

    links: dict[int, set[int]] = defaultdict(set)
    located = locate_entries(resolver, v1.get("entries")) if doc == "contract" else []
    for x in located:
        for _, t in x["mods"]:
            if x["node"] is not None and t is not None and t != x["node"]:
                links[x["node"]].add(t)
                links[t].add(x["node"])
    for entry in (v1.get("entries") or []) if doc != "contract" else []:
        if not isinstance(entry, dict):
            continue
        rule = entry.get("rule") or {}
        src = resolver.resolve(str(rule.get("ref", "")), quote=rule.get("quote"))
        if len(src) != 1:
            continue
        here = (nodes[src[0]].get("ctx") or {}).get("doc")
        for mod in entry.get("modifiers") or []:
            if not isinstance(mod, dict):
                continue
            for t in resolver.resolve(str(mod.get("ref", "")), doc=here, quote=mod.get("quote"))[:3]:
                if t != src[0]:
                    links[src[0]].add(t)
                    links[t].add(src[0])
    globals_ = []
    for rule in v1.get("global_rules") or []:
        for t in resolver.resolve(str(rule.get("ref", "")))[:2]:
            if t not in globals_:
                globals_.append(t)

    concept_list = concept_index(list(concepts), text, starts)

    for i, n in enumerate(nodes):
        n["cites"] = sorted(cites[i])
        n["cited_by"] = sorted(cited_by.get(i, ()))
        n["links"] = sorted(links.get(i, ()))
        groups = [f"{k} {v}".lower() for k, v in (n.get("ctx") or {}).items()
                  if v and k in ("chapter", "part", "subpart")]
        n["group_cited_by"] = sorted({j for g in groups for j in group_cited_by.get(g, ())} - {i})[:40]

    out = {"doc_id": doc_id or ruleset, "lines": text.count("\n") + 1, "nodes": nodes, "globals": globals_,
            "concepts": concept_list,
            "stats": {"nodes": len(nodes), "concepts": len(concept_list),
                      "concepts_found": sum(1 for c in concept_list if c["nodes"]),
                      "cite_edges": sum(len(v) for v in cites.values()),
                      "link_edges": sum(len(v) for v in links.values()) // 2,
                      "globals": len(globals_)}}
    if ruleset == "contract":
        out["version"] = INDEX_VERSION
    if resolver.notes:
        out["notes"] = resolver.notes
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Build a reference-only branch index")
    ap.add_argument("doc_id")
    ap.add_argument("--kinds", default="terms,situations", help="concept sources to include")
    ap.add_argument("--tag", default="", help="write maps/<doc>.index-<tag>.json")
    args = ap.parse_args(argv)
    data = build(args.doc_id, tuple(k for k in args.kinds.split(",") if k))
    data["kinds"] = args.kinds
    path = MAPS_DIR / (f"{args.doc_id}.index-{args.tag}.json" if args.tag else f"{args.doc_id}.index.json")
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {path}: {json.dumps(data['stats'])}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
