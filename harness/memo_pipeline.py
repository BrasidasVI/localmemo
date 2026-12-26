#!/usr/bin/env python3
"""Research memo built mostly by Python, with the local model filling one small form per unit.

  1. FIND     (Python + one short model call) choose topics, rank sections, add concordance hits:
              the same reading queue as run_branches.
  2. UNITS    (Python) cut every queued section at its own subsection boundaries into units that
              fit easily in one context (UNIT_CHARS). A unit is the only law the model sees at once.
  3. FORM     (model, one fresh call per unit) answer a fixed form about that unit: is it relevant,
              what does it say (verbatim quotes), and, for "list every..." questions, the items it
              contains. It also lists pointers: provisions or terms it relies on that it cannot see.
  4. VERIFY   (Python) every quote must be in the unit word for word (or is snapped to the sentence
              it came from); items without a verified quote are marked unverified.
  5. POINTERS (Python + FORM) pointers from relevant units, and cross-references Python finds in
              their text, are resolved to sections and read as new units, for POINTER_ROUNDS rounds.
  6. MEMO     (Python) findings table, verbatim provisions grouped by the document's own structure,
              open pointers, and the list of sections checked.

supplement() answers a reader's follow-up requests ("provide the text of 52.204-25") the same way:
Python resolves each request to sections, the model fills the form for each unit, and the reply
always carries the requested provisions' verbatim text, so a pointer is answered with the details.
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_map as bm  # noqa: E402
import chains  # noqa: E402
import intake  # noqa: E402
import run_branches as rb  # noqa: E402

UNIT_CHARS = 9000            # law per form call (about 2,800 tokens): small enough to read every word
POINTER_ROUNDS = 2
POINTERS_PER_ROUND = 25
GROUP_SECTIONS = 8
SUPPLEMENT_SECTION_CHARS = 8000
FORM_OUTPUT = 900



# ------------------------------------------------------------------ units

def units_of(doc: rb.Doc, i: int, limit: int = UNIT_CHARS) -> list[str]:
    """A section's text cut at its own subsection boundaries into pieces of at most `limit` chars."""
    return split_units(rb.clean_law(doc.node_text(i)), limit)


def split_units(text: str, limit: int = UNIT_CHARS) -> list[str]:
    if len(text) <= limit:
        return [text]
    subs = rb.subsections(text) or [text]
    out, cur = [], ""
    for s in subs:
        while len(s) > limit:                      # a single huge subsection: cut at sentence ends
            cut = s.rfind(". ", 0, limit)
            cut = cut + 1 if cut > limit // 2 else limit
            if cur:
                out.append(cur)
                cur = ""
            out.append(s[:cut])
            s = s[cut:].strip()
        if cur and len(cur) + len(s) + 1 > limit:
            out.append(cur)
            cur = ""
        cur = (cur + "\n" + s).strip()
    if cur:
        out.append(cur)
    return out


# ------------------------------------------------------------------ labels

_VERDICT = re.compile(r"\b(you|your|client|cfo|correct|incorrect|wrong|right|fails?|failed|passes|eligib\w*|"
                      r"qualif\w*|must|required|requires|cannot|can't|therefore|so the|means that|is not|does not)\b",
                      re.I)
_NUMBER = re.compile(r"\$?\d[\d,.]*%?")


def label_ok(label: str, quote: str) -> bool:
    """A label may only name what a provision covers. Python drops any label that reads like a
    conclusion (verdict or obligation words) or uses a number the quoted words do not contain."""
    if not label or len(label.split()) > 14 or _VERDICT.search(label):
        return False
    return all(n.strip(".,") in quote for n in _NUMBER.findall(label))


# ------------------------------------------------------------------ the form

def form_prompt(doc: rb.Doc, question: str, header: str, text: str, listing: bool,
                context: str = "") -> tuple[str, str]:
    unit = "section" if getattr(doc, "ruleset", doc.id) == "contract" else "provision"
    system = (f"You are a careful legal research assistant reading one {unit} of {doc.title}. "
              "You see only this provision. Report what it says; do not guess about anything else.")
    item = ("\n- \"items\": if the question asks for every instance of something, each instance this "
            "provision itself creates, as {\"what\": \"short name of the obligation/rule\", "
            "\"who\": \"who must do it\", \"to_whom\": \"who receives it\", \"deadline\": \"the deadline "
            "exactly as worded, with its unit (e.g. 'within 3 business days')\", \"follow_up\": \"any further "
            "deadline exactly as worded, or empty\", \"quote\": \"the exact words stating the deadline\"}. "
            "Only include an instance if it matches every condition in the question (check the units: "
            "'business days' is not 'days' or 'calendar days'). Empty list if none.") if listing else ""
    user = (f"Question:\n{question}\n\n" + (f"Why you are reading it:\n{context}\n\n" if context else "") +
            f"Provision {header}:\n{text}\n\n"
            "Fill in this form as JSON:\n"
            "- \"relevant\": \"yes\" if this provision bears on the question, else \"no\"."
            "\n- \"findings\": up to 4 of {\"quote\": \"exact words from the provision, under 40 words\", "
            "\"label\": \"a heading naming what this provision covers, under 12 words, e.g. 'Deadline to report "
            "covered telecom equipment'. Describe the provision only: do not apply it to the question's facts, "
            "do not say who is right, eligible or required\"}; empty if not relevant."
            + item +
            "\n- \"pointers\": provisions or defined terms this text relies on that you cannot see here and "
            "that the question may turn on (e.g. \"subpart 42.12\", \"covered article\"); empty if none.\n"
            "Return JSON only.")
    return system, user


def full_sentence(text: str, quote: str) -> str:
    """The whole sentence (or clause between paragraph markers) that contains an exact quote, so a
    quote the model cut short ('a minimum of one business') reaches the reader complete."""
    flat = " ".join(text.split())
    at = flat.find(quote)
    if at < 0:
        return quote
    cuts = [k + 2 for k in (flat.rfind(". ", 0, at), flat.rfind("; ", 0, at)) if k >= 0]
    start = max(cuts) if cuts else 0
    m = re.search(r"[.;](\s|$)", flat[at + len(quote):])
    end = at + len(quote) + (m.start() + 1 if m else len(flat) - at - len(quote))
    out = flat[start:end].strip()
    if len(out) <= 600:
        return out
    tail = flat[at + len(quote): at + len(quote) + 250]          # a long sentence: carry on a little
    tail = tail[: tail.rfind(" ")] if " " in tail else tail
    return (quote.rstrip() + tail).strip() + " …"


def verify_quote(text: str, quote: str) -> tuple[str, bool]:
    quote = " ".join(str(quote or "").split())
    if not quote:
        return "", False
    if bm.normalize_text(quote) in bm.normalize_text(text):
        return full_sentence(text, quote), True
    hit = rb.closest_sentence(text, quote)
    if hit and hit[0] >= rb.SNAP_MIN_OVERLAP:
        return hit[1], True
    return quote, False


def fill_form(model: rb.Model, doc: rb.Doc, question: str, i: int, part: int, text: str,
              listing: bool, context: str = "") -> dict:
    key = doc.nodes[i]["key"]
    header = f"[{key}{f' part {part + 1}' if part else ''} | {doc.where(i)}]"
    system, user = form_prompt(doc, question, header, text, listing, context)
    try:
        raw = model.chat(system, user, json_mode=True, max_tokens=model.out(FORM_OUTPUT), think=False,
                         timeout=600)
    except Exception as exc:  # noqa: BLE001 - one bad unit must not end the run
        return {"ref": key, "node": i, "part": part, "error": str(exc), "relevant": False,
                "findings": [], "items": [], "pointers": []}
    obj = rb.strip_json(raw)
    findings = []
    for f in obj.get("findings") or []:
        if isinstance(f, dict):
            q, ok = verify_quote(text, f.get("quote"))
            label = " ".join(str(f.get("label") or f.get("says") or "").split())
            findings.append({"quote": q, "verified": ok, "label": label if label_ok(label, q) else ""})
    items = []
    for it in (obj.get("items") or []) if listing else []:
        if isinstance(it, dict) and it.get("deadline"):
            q, ok = verify_quote(text, it.get("quote"))
            items.append({k: " ".join(str(it.get(k, "")).split())[:200]
                          for k in ("what", "who", "to_whom", "deadline", "follow_up")}
                         | {"quote": q, "verified": ok, "ref": key})
    pointers = [" ".join(str(p).split())[:80] for p in obj.get("pointers") or [] if isinstance(p, (str, int))][:6]
    relevant = str(obj.get("relevant", "")).lower().startswith("y") or bool(items)
    return {"ref": key, "node": i, "part": part, "relevant": relevant, "findings": findings,
            "items": items, "pointers": pointers, "text": text}


# ------------------------------------------------------------------ pointers

_CON_KEY = re.compile(r"\bD\d+(?::(?:(?:Schedule|Annexure|Appendix)\s+[A-Z0-9]+\b|§\d+(?:\.\d+)*[A-Za-z]?|\d+(?:\.\d+)*))?(?![\w:])")
_DOC_AFTER = re.compile(r"^\s*,?\s*(?:of|in)\s+(?:the\s+)?Document\s+(\d+)\b", re.I)
_DOC_BEFORE = re.compile(r"\bDocument\s+(\d+)\s*[,:]?\s*$", re.I)


def _contract_refs(text: str, in_statute: bool = False) -> list[str]:
    """References in a client matter: the memo's own keys (D2:9.1, D1:Schedule 2, D3) and clause or
    schedule citations. "Document N" counts only together with a clause or schedule ("clause 9.1 of
    Document 2", "Document 2, Schedule 1"): a question about "Document 2" is not a fetch request."""
    found = [m.group(0) for m in _CON_KEY.finditer(text)]
    taken = [m.span() for m in _CON_KEY.finditer(text)]
    laws = rb.bi.statute_refs(text)
    found += [f"{law} Section {num}".strip() for law, num in laws if law or in_statute or not num.isdigit() or len(num) > 2]
    for m in rb.bi.CON_CITE.finditer(text) if not in_statute else ():
        if any(a <= m.start() < b for a, b in taken):
            continue
        after = _DOC_AFTER.match(text[m.end():m.end() + 40])
        before = _DOC_BEFORE.search(text[max(0, m.start() - 20):m.start()])
        d = (after or before)
        found.append(f"Document {d.group(1)} {m.group(0)}" if d else m.group(0))
    return found


def references_in(doc: rb.Doc, text: str, division: str | None, groups: bool = False,
                  here: str | None = None) -> list[int]:
    """Sections a text cites, found with the document's own citation patterns (build_index).
    A chapter/part/subpart citation gives its first few sections only when `groups` is set.
    `here` is the citing unit's document number in a client matter (ctx["doc"])."""
    bi = rb.bi
    found: list[str] = []
    group_refs: list[str] = []
    ruleset = getattr(doc, "ruleset", doc.id)
    if ruleset == "contract":
        found = _contract_refs(text, here in doc.resolver.laws)
    elif ruleset == "corporations_act":
        for m in bi.CORP_CITE.finditer(text):
            found += [f"s {n}" for n in re.findall(r"\d{1,4}[A-Z]{0,4}", m.group(1))]
        group_refs = [m.group(1) for m in bi.CORP_GROUP_CITE.finditer(text)]
    elif ruleset == "caa2021":
        # The memo's own keys ("EE:207") and "section 207 of Division EE" / "Division EE, sec. 207".
        found += [f"Division {d} sec. {s}" for d, s in re.findall(r"\b([A-Z]{1,2}):(\d+[A-Z]?)\b", text)]
        found += [f"Division {d} sec. {s}" for s, d in re.findall(
            r"\bsec(?:tion|\.)?\s*(\d+[A-Z]?)\b[^.;]{0,25}?\bdivision\s+([A-Z]{1,2})\b", text, re.I)]
        found += [f"Division {d} sec. {s}" for d, s in re.findall(
            r"\bdivision\s+([A-Z]{1,2})\b[^.;]{0,25}?\bsec(?:tion|\.)?\s*(\d+[A-Z]?)\b", text, re.I)]
        for m in bi.CAA_CITE.finditer(text):
            div = m.group(3)
            found.append(f"Division {div} sec. {m.group(1)}" if div else f"sec. {m.group(1)}")
        found += [m.group(0) for m in re.finditer(r"\bsec(?:tion|\.)\s+\d+[A-Z]?\b", text, re.I)]
    else:
        found += [m.group(1) for m in bi.FAR_CITE.finditer(text)]
        group_refs = [m.group(1) for m in bi.FAR_GROUP_CITE.finditer(text)]
    out: list[int] = []
    if groups:
        # A part/chapter/subpart is looked up as a group directly: the section resolver would read
        # "Part 10.77" as section 10.
        for g in group_refs:
            for j in doc.resolver.groups.get(g.lower(), [])[:GROUP_SECTIONS * 3]:
                j = doc.canonical(j)
                if j not in out and sum(1 for k in out) < GROUP_SECTIONS:
                    out.append(j)
    for ref in found:
        hits = (doc.resolver.resolve(ref, division, doc=here) if ruleset == "contract"
                else doc.resolver.resolve(ref, division))
        for j in hits[:3]:
            j = doc.canonical(j)
            if j not in out:
                out.append(j)
    return out


def resolve_pointer(doc: rb.Doc, pointer: str, division: str | None, here: str | None = None) -> list[int]:
    if re.search(r"\bthis (clause|section|subsection|paragraph|provision|part|subpart)\b", pointer, re.I):
        return []                                    # points inside the unit's own provision
    hits = references_in(doc, pointer, division, groups=True, here=here)
    if hits:
        return hits[:3]
    term = pointer.lower().strip(" '\"")
    places = getattr(doc, "definitions", {}).get(term)
    if places:
        return [doc.canonical(places[0][0])]
    found = doc.search(pointer)
    return [doc.canonical(j) for j, _ in sorted(found.items(), key=lambda kv: -kv[1])[:2]]


# ------------------------------------------------------------------ the matter map's overrides

CHAIN_SEEDS = 5              # map entries the question leads to
CHAIN_HOPS = 2               # clause -> clause steps before the law is reached
CHAIN_LAWS = 10
CHAIN_DOCUMENTS = 8
CHAIN_WIDE = 12              # definitions and article-wide rules around the linked law
CHAIN_NEARBY = 25
_PART = r"(?:article|chapter|part|division|subdivision|title|act|code|law|regulation)"
_OPENS = re.compile(rf"\b(?:as used in|for (?:the )?purposes of) this {_PART}\b|"
                    rf"^\W*(?:.{{0,60}}[\s.])?in this {_PART}\b\W{{0,3}}(?:[“\"‘]|unless|the following|[a-z ]{{2,40}}\bmeans)", re.I)
_WIDE = re.compile(rf"\bthis {_PART}\b", re.I)
_WHOLE = re.compile(rf"\b(?:provisions? of|imposed by|contrary to|violat\w+ (?:of )?|rights? under|waive\w* .{{0,40}}) ?this {_PART}\b", re.I)
_DEFINED = re.compile(r"[“\"‘']([A-Za-z][^”\"’']{1,50})[”\"’'](?:\s+(?:or|and)\s+[“\"‘'][^”\"’']+[”\"’'])?\s*(?:,[^,]{0,60},\s*)?"
                      r"(?:means?|includes?|has the (?:same )?meaning)", re.I)


def in_statute(doc: rb.Doc, i: int) -> bool:
    return "§" in doc.nodes[i]["key"]


def is_account(doc: rb.Doc, i: int) -> bool:
    """Is this section part of the user's own answers (intake.py), not a document or a law?"""
    d = (doc.nodes[i].get("ctx") or {}).get("doc")
    root = doc.resolver.by_key.get(f"D{d}") if d else None
    return root is not None and doc.text.startswith(f"=== Document {d} ({intake.CATEGORY}) ===", doc.nodes[root]["chars"][0])


PAIRED_TERMS = 6
PAIRED_MAX_HITS = 40         # a word used more often than this is too common to pair from


def paired_terms(doc: rb.Doc, words: str) -> list[str]:
    """The matter's laws' own partners for a reader's words. Statutes put alternatives side by side
    ("citizenship or immigration status"), so a rare word of the question leads to the wording other
    sections use alone. No model: every term returned is in the text."""
    text = "\n".join(doc.text[doc.nodes[doc.resolver.by_key[f"D{d}"]]["chars"][0]:
                              max(n["chars"][1] for n in doc.nodes if (n.get("ctx") or {}).get("doc") == d)]
                     for d in doc.resolver.laws)
    skip = rb.tokens(" ".join(doc.resolver.laws.values()))
    counts: dict[str, int] = {}
    for w in dict.fromkeys(re.findall(r"[a-z]{6,}", words.lower())):
        if w in rb.STOP or rb.stem(w) in skip:
            continue
        root = re.escape(w[:max(6, len(w) - 2)])
        if not 0 < len(re.findall(rf"\b{root}", text, re.I)) <= PAIRED_MAX_HITS:
            continue
        for m in re.finditer(rf"\b{root}[a-z]*,?\s+(?:or|and)\s+([a-z]+\s+[a-z]+)|"
                             rf"\b([a-z]+\s+[a-z]+),?\s+(?:or|and)\s+{root}", text, re.I):
            term = " ".join((m.group(1) or m.group(2)).lower().split())
            if not any(p in rb.STOP or len(p) < 4 for p in term.split()):
                counts[term] = counts.get(term, 0) + 1
    return [t for t, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if n >= 2][:PAIRED_TERMS]


def chain_seeds(doc: rb.Doc, question: str, sel: dict) -> list[dict]:
    return [x for _, x in scored_seeds(doc, question, sel)]


def scored_seeds(doc: rb.Doc, question: str, sel: dict) -> list[tuple[float, dict]]:
    """The map entries to start from, with their scores. Two votes: the question's own words, and the search terms and
    topics the local model proposed for it. Rare words count for more; the names of the matter's laws
    ("Labor Code") say nothing about which rule is meant, so they are left out."""
    located = [x for x in getattr(doc, "located", None) or [] if x["node"] is not None]
    if not located:
        return []
    generic = rb.tokens(" ".join(doc.resolver.laws.values()) + " california section law legal agreement")
    vocab = []
    for x in located:
        e = x["entry"]
        words = [str(e.get("topic") or "")] + [k for k in e.get("keywords") or [] if isinstance(k, str)]
        vocab.append(rb.tokens(" ".join(words)) - generic)
    df: dict[str, int] = {}
    for v in vocab:
        for t in v:
            df[t] = df.get(t, 0) + 1
    asked = rb.tokens(question) - generic
    proposed = rb.tokens(" ".join(sel.get("search") or [])) - generic
    picked = {doc.concepts[ci]["label"].lower() for ci in sel.get("concepts") or []}
    scored = []
    for k, (x, v) in enumerate(zip(located, vocab)):
        def weigh(words: set) -> float:
            return sum(rb.math.log((1 + len(located)) / (1 + df[t])) for t in words & v) / rb.math.sqrt(max(3, len(v)))
        by_words, by_model = weigh(asked), weigh(proposed)
        topic = " ".join(str(x["entry"].get("topic") or "").split()).lower()
        score = by_words + 0.6 * by_model + (0.4 if topic in picked else 0)
        if in_statute(doc, x["node"]) and not (any(not t.isdigit() for t in asked & v)
                                              and any(not t.isdigit() for t in proposed & v)):
            score = 0                                  # the law is reached by links unless both votes name it
        if score > 0:
            scored.append((-score, k, x))
    scored.sort(key=lambda s: s[:2])
    return [(-s, x) for s, _, x in scored[:CHAIN_SEEDS]]


def map_chain(doc: rb.Doc, question: str, sel: dict | None = None) -> dict:
    """What the matter map says changes the terms this question is about:
    question and search terms -> map entries -> clauses they depend on -> law. Python follows the links;
    the local model then judges each place it reaches (judge_chain). Returns
      laws       [{node, note, via, quote}]   law linked to those clauses
      wide       [{node, via, defines}]       definitions of words that law uses, and rules for its whole part
      documents  [{node, note, quote, topic}] places in the matter's own documents that change the rule
      nearby     [node]                       other mapped sections beside that law, worth reading"""
    out: dict = {"laws": [], "wide": [], "documents": [], "nearby": []}
    seeds = chain_seeds(doc, question, sel or {})
    if not seeds:
        return out
    ruled: dict[int, list[dict]] = {}
    for x in doc.located:
        if x["node"] is not None:
            ruled.setdefault(x["node"], []).append(x)
    chain, frontier = list(seeds), list(seeds)
    for _ in range(CHAIN_HOPS):
        step: list[dict] = []
        for x in frontier:
            for _, n in x["mods"]:
                # Only through a specific clause: a whole e-mail or summary carries unrelated rules.
                if n is None or in_statute(doc, n) or ":" not in doc.nodes[n]["key"]:
                    continue
                step += [y for y in ruled.get(n, []) if not any(y is z for z in chain + step)]
        chain += step
        frontier = step
    seen: set = set()

    def law(n, note, via, quote):
        if n not in seen and len(out["laws"]) < CHAIN_LAWS:
            seen.add(n)
            out["laws"].append({"node": n, "note": str(note or ""), "via": via, "quote": str(quote or "")})

    for x in chain:
        rule = x["entry"].get("rule") or {}
        if in_statute(doc, x["node"]):
            law(x["node"], rule.get("summary"), None, rule.get("quote"))
        for m, n in x["mods"]:
            if n is not None and in_statute(doc, n):
                law(n, m.get("effect"), x["node"], m.get("quote"))
    quotes = set()
    for x in seeds:
        for m, n in x["mods"]:
            q = str(m.get("quote") or "")
            if n is None or in_statute(doc, n) or not m.get("silent") or q in quotes:
                continue
            if verify_exact(doc.node_text(n), q) and len(out["documents"]) < CHAIN_DOCUMENTS:
                quotes.add(q)
                out["documents"].append({"node": n, "note": str(m.get("effect") or ""), "quote": q,
                                         "topic": str(x["entry"].get("topic") or "")})
    mapped = {x["node"] for x in doc.located} | {n for x in doc.located for _, n in x["mods"]}
    beside: list[tuple] = []
    for item in out["laws"]:
        uses = " ".join(doc.node_text(item["node"]).lower().split())
        for near, j in enumerate(_same_part(doc, item["node"])):
            if j in seen:
                continue
            text = doc.node_text(j)
            opens = _OPENS.search(text[:300])
            terms = [t for t in dict.fromkeys(m.group(1).strip().lower() for m in _DEFINED.finditer(text))
                     if re.search(rf"\b{re.escape(t.rstrip('s'))}", uses)] if opens else []
            if terms or (_WIDE.search(text) and not opens):
                # Definitions of words the law uses, then rules about the whole part, then rules the map knows.
                rank = 0 if terms else 1 if _WHOLE.search(text) else 2 if j in mapped else 3
                beside.append((rank, near, j, item["node"], terms))
            elif j in mapped and len(out["nearby"]) < CHAIN_NEARBY:
                seen.add(j)
                out["nearby"].append(j)
    for _, _, j, via, terms in sorted(beside, key=lambda b: b[:3]):
        if j not in seen and len(out["wide"]) < CHAIN_WIDE:
            seen.add(j)
            out["wide"].append({"node": j, "via": via, "defines": terms})
    return out


def _same_part(doc: rb.Doc, i: int) -> list[int]:
    """The sections that belong with a law's section, nearest first. The text has no reliable part headings,
    so a part runs from one opening definition ("As used in this article", "In this Part") to the next,
    within sections numbered in the same hundred."""
    d, num = doc.nodes[i]["key"].split("~")[0].split(":§")
    hundred = int(re.match(r"\d+", num).group(0)) // 100
    near = [j for j, n in enumerate(doc.nodes)
            if n["key"].startswith(f"{d}:§") and n.get("part") in (None, 1)
            and int(re.match(r"\d+", n["key"].split(":§")[1]).group(0)) // 100 == hundred]
    opens = [j for j in near if _OPENS.search(doc.node_text(j)[:300]) and _DEFINED.search(doc.node_text(j))]
    lo = max((j for j in opens if j <= i), default=near[0])
    hi = min((j for j in opens if j > i), default=near[-1] + 1)
    return sorted((j for j in near if lo <= j < hi), key=lambda j: abs(j - i))


def chain_contexts(doc: rb.Doc, chain: dict) -> dict[int, str]:
    """What the local model is told when it judges a linked law: why the map linked it, and the clause."""
    out = {}
    for x in chain["laws"]:
        why = f"The matter's map links this law to the question's terms. Map note: {x['note']}" if x["note"] else ""
        if x["via"] is not None:
            clause = " ".join(rb.clean_law(doc.node_text(x["via"])).split())[:700]
            why += f"\nThe clause it may change: {clause}"
        out[x["node"]] = why.strip()
    for x in chain["wide"]:
        law = doc.nodes[x["via"]].get("label", "")
        what = f"defines words used in {law}" if x["defines"] else f"is in the same part of the law as {law}"
        out[x["node"]] = f"This provision {what}, which may change the terms in the question."
    return out


def verify_exact(text: str, quote: str) -> bool:
    return bool(quote.strip()) and bm.normalize_text(quote) in bm.normalize_text(text)


# ------------------------------------------------------------------ the run

def read_units(model, doc, question, nodes, listing, log, started, max_seconds, done, contexts=None):
    forms = []
    for i in nodes:
        if i in done:
            continue
        done.add(i)
        for part, text in enumerate(units_of(doc, i)):
            if time.monotonic() - started > max_seconds:
                return forms, True
            forms.append(fill_form(model, doc, question, i, part, text, listing, (contexts or {}).get(i, "")))
    return forms, False


def build(model: rb.Model, doc: rb.Doc, question: str, max_read_chars: int = 150_000,
          max_seconds: int = 3600, log=lambda s: None, background: str = "", search: str = "") -> dict:
    """`background` is the whole message a question was split out of: the local model sees it wherever it
    sees the question. `search` replaces the question where Python looks for its words."""
    started = time.monotonic()
    listing = bool(rb.LISTING.search(question))
    asked = f"{question}\n\nThe person's whole message, for background:\n{background}" if background else question
    question = search or question
    sel = rb.select(model, doc, asked)
    sel["keywords"] = rb.question_keywords(doc, question)
    if getattr(doc, "ruleset", doc.id) == "contract" and doc.resolver.laws:
        sel["keywords"] += paired_terms(doc, " ".join([question] + sel["search"]))
    ranked, sources = rb.rank_nodes(doc, sel)
    queue = rb.plan_reading(doc, ranked, sources, max_read_chars)
    doc.snippets = {}
    conc = rb.concordance(doc, question, sel, {i for i, _, _ in queue})
    doc.snippets = {}                                   # units always read whole sections
    order = [i for i, _, _ in conc] + [i for i, _, _ in queue]   # literal question wording first
    nodes = list(dict.fromkeys(doc.canonical(i) for i in order))
    chain = map_chain(doc, question, sel)
    chain["chains"] = chains.find(doc, question, sel)
    chain["facts"] = chains.open_facts(doc, question)
    first = [x["node"] for x in chain["laws"] + chain["wide"] + chain["documents"]] + chain["nearby"]
    nodes = list(dict.fromkeys([doc.canonical(i) for i in first] + nodes))
    if getattr(doc, "ruleset", doc.id) == "contract" and len(doc.text) <= max_read_chars:
        # A small client matter is read whole: the plan first, then everything else in order.
        nodes = list(dict.fromkeys(nodes + [doc.canonical(i) for i in range(len(doc.nodes))]))
    elif not nodes:
        # Nothing planned: read from the start, in order, up to the same budget.
        budget = 0
        for i in range(len(doc.nodes)):
            c = doc.canonical(i)
            if c in nodes:
                continue
            if budget and budget + doc.node_size(c) > max_read_chars:
                break
            budget += doc.node_size(c)
            nodes.append(c)
    log(f"{len(nodes)} sections to read ({len(conc)} from the question's own wording), "
        f"{sum(len(units_of(doc, i)) for i in nodes)} units")
    done: set[int] = set()
    forms, timed_out = read_units(model, doc, asked, nodes, listing, log, started, max_seconds, done,
                                  chain_contexts(doc, chain))
    log(f"read: {sum(f['relevant'] for f in forms)} of {len(forms)} units relevant, "
        f"{sum(len(f['items']) for f in forms)} items")
    open_pointers: list[dict] = []
    for rnd in range(POINTER_ROUNDS):
        if timed_out:
            break
        new, why = [], {}
        for f in forms:
            if not f["relevant"]:
                continue
            ctx = doc.nodes[f["node"]].get("ctx") or {}
            division, here = ctx.get("division"), ctx.get("doc")
            for p in f["pointers"]:
                hits = [j for j in resolve_pointer(doc, p, division, here) if j not in done]
                if not hits and not any(j in done for j in resolve_pointer(doc, p, division, here)):
                    open_pointers.append({"from": f["ref"], "pointer": p})
                for j in hits:
                    why.setdefault(j, f"{f['ref']} points to {p}")
                    new.append(j)
            for j in references_in(doc, " ".join(x["quote"] for x in f["findings"]), division, here=here):
                if j not in done:
                    why.setdefault(j, f"cited in {f['ref']}")
                    new.append(j)
        new = list(dict.fromkeys(new))[:POINTERS_PER_ROUND]
        if not new:
            break
        more, timed_out = read_units(model, doc, asked, new, listing, log, started, max_seconds, done)
        forms.extend(more)
        log(f"pointer round {rnd + 1}: {len(new)} sections, {sum(f['relevant'] for f in more)} relevant units")
    seen = set()
    open_pointers = [p for p in open_pointers if not (p["pointer"] in seen or seen.add(p["pointer"]))]
    return {"listing": listing, "question": question, "selection": sel, "chain": chain, "forms": forms, "open_pointers": open_pointers,
            "seconds": round(time.monotonic() - started, 1), "timed_out": timed_out,
            "calls": model.calls, "sections_read": len(done)}


# ------------------------------------------------------------------ memo (Python only)

def _md(s: str) -> str:
    return s.replace("|", "\\|")


LAW_SECTIONS_SHOWN = 8       # of one statute, in reading order; the rest are listed by heading
CHAIN_LAW_CHARS = 1800
_INLINE_MARK = re.compile(r"(?<=[.;:])\s+(?=\((?:[a-z]|\d{1,2})\)\s?[A-Z“\"])")


# The line that opens each file in a matter's joined text (matters.join_corpus): not the file's own words.
_FILE_HEADER = re.compile(r"^=== Document \d+ \([^)\n]*\) ===\s*")


def quote_block(text: str) -> str:
    """Verbatim words as a blockquote, one paragraph per subdivision."""
    lines: list[str] = []
    text = _FILE_HEADER.sub("", text.strip().strip('"'))
    for ln in _INLINE_MARK.sub("\n", text).split("\n"):
        ln = " ".join(ln.split())
        if lines and ln and not lines[-1].endswith((".", ";", ":")) and not re.match(r"\(\w{1,4}\)", ln):
            lines[-1] += " " + ln                      # the source wrapped this line in mid-sentence
        elif ln:
            lines.append(ln)
    return "\n>\n".join(f"> {ln}" for ln in lines)


def md_inline(s: str) -> str:
    """Words of a document or the map as plain text inside a line of the memo. An underscore inside a word
    (File_name.txt) means nothing in Markdown and stays as it is."""
    return re.sub(r"^#", r"\\#", re.sub(r"[\\`*\[\]<>|]|(?<!\w)_|_(?!\w)", lambda m: "\\" + m.group(), s), flags=re.M)


def _section(doc: rb.Doc, i: int) -> tuple[int, int]:
    """Where a section starts and ends in the text, with all its parts, from any of them."""
    base = doc.nodes[i]["key"].split("~")[0]
    while (doc.nodes[i].get("part") or 1) > 1 and i and doc.nodes[i - 1]["key"].split("~")[0] == base:
        i -= 1
    a = doc.nodes[i]["chars"][0]
    return a, a + len(whole_text(doc, i))


def _find(text: str, quote: str) -> tuple[int, int] | None:
    """The first and last character of a quote in text. An excerpt with "…", or one a page's running header was
    taken out of, runs from its first piece to its last."""
    flat, index = bm.normalize_with_map(text)
    whole = bm.normalize_text(quote.strip("… \n")).strip()
    if not whole:
        return None
    at = flat.find(whole)
    if at >= 0:
        return index[at], index[at + len(whole) - 1]
    spans = []
    for piece in re.split(r"…|\n\n", quote):
        q = bm.normalize_text(piece).strip()
        words = q.split()
        if len(words) < 3:
            continue
        at = flat.find(q)
        if at >= 0:
            spans.append((at, at + len(q) - 1))
        elif len(words) >= 12:
            head, tail = " ".join(words[:6]), " ".join(words[-6:])
            at = flat.find(head)
            end = flat.find(tail, at) if at >= 0 else -1
            if end >= 0:
                spans.append((at, end + len(tail) - 1))
    return (index[min(a for a, _ in spans)], index[max(b for _, b in spans)]) if spans else None


def lines_of(doc: rb.Doc, i: int, quote: str = "") -> tuple[int, int] | None:
    """The lines a quote is on, or the whole section's, all its parts together. In a client matter they are
    counted in the file the section is in (its extracted text), not in the matter's joined text."""
    if not doc.nodes[i].get("lines"):
        return None
    start, end = _section(doc, i)
    at = _find(doc.text[start:end], quote) if quote.strip() else None
    a, b = (doc.line_at(start + at[0]), doc.line_at(start + at[1])) if at else \
        (doc.line_at(start), doc._last_filled(doc.line_at(start), doc.line_at(max(end - 1, start))))
    first, last = doc.files.get(doc.file_of(i), (1, len(doc.line_starts)))
    a, b = (min(max(x, first), last) - first + 1 for x in (a, b))      # never a header line between files
    return a, b


def _columns(doc: rb.Doc, i: int, quote: str) -> tuple[int, int] | None:
    """Where a quote starts in its first line and ends in its last, when those lines hold other words too (a line
    of a statute can be a whole paragraph). Counted as JavaScript counts characters."""
    start, end = _section(doc, i)
    at = _find(doc.text[start:end], quote) if quote.strip() else None
    if not at:
        return None
    a, b = start + at[0], start + at[1] + 1
    head = doc.text[doc.line_starts[doc.line_at(a) - 1]:a]
    last = doc.line_at(b - 1)
    line = doc.line(last)
    until = b - doc.line_starts[last - 1]
    if not head.strip() and not line[until:].strip():
        return None
    size = lambda s: len(s.encode("utf-16-le")) // 2  # noqa: E731
    return size(head), size(line[:until])


def _file_root(doc: rb.Doc, i: int) -> int | None:
    d = (doc.nodes[i].get("ctx") or {}).get("doc") if getattr(doc, "ruleset", doc.id) == "contract" else None
    return doc.resolver.by_key.get(f"D{d}") if d else None


def heading(label: str) -> str:
    """A section's own heading, without the clause text that runs on after it ("2. Deposit. The landlord ...")."""
    label = label.replace("*", "").strip()
    m = re.match(r"(\d+(?:\.\d+)*\.?\s+[^.]{2,80})\.(?:\s|$)", label)
    return m.group(1) if m else label


def section_label(doc: rb.Doc, i: int) -> str:
    """A section's heading as the memo shows it; empty for a whole file."""
    label = heading(doc.nodes[i].get("label", "")[:100])
    clause = re.match(r"\d+(?:\.\d+)*", label)
    if clause and len(label) > 60 and _file_root(doc, i) is not None:       # a clause with no heading of its own
        return f"clause {clause.group(0)}"
    return "" if label.startswith("=== ") else label


def cite(doc: rb.Doc, i: int, quote: str = "", section: bool = True) -> str:
    """Where a quote (or a whole section) is: file, section and lines, as a link the app opens at those lines
    (LegalMarkdown.tsx). The address holds the section's key, never a file path."""
    parts = [doc.where(i) if _file_root(doc, i) is not None else re.sub(r"(?<=\)), .*", "", doc.title)]
    if section:
        parts.append(section_label(doc, i))
    href = "#src=" + urllib.parse.quote(doc.nodes[i]["key"].split("~")[0], safe="")
    at = lines_of(doc, i, quote)
    if at:
        parts.append(f"line {at[0]}" if at[0] == at[1] else f"lines {at[0]}–{at[1]}")
        href += f"&lines={at[0]}-{at[1]}"
        columns = _columns(doc, i, quote)
        if columns:
            href += f"&cols={columns[0]}-{columns[1]}"
    return f"[{md_inline(', '.join(p for p in parts if p))}]({href})"


def section_line(doc: rb.Doc, i: int, quote: str = "") -> str:
    """The section a quote comes from: its heading, then the link to where it is."""
    label = section_label(doc, i)
    return f"**{md_inline(label)}** · {cite(doc, i, quote, section=False)}" if label else cite(doc, i, quote)


RELATED = 12                 # unquoted sections listed at the end of a memo


def related(doc: rb.Doc, nodes: list[int], quoted: set[str], question: str = "", sel: dict | None = None) -> list[str]:
    """Sections found but not quoted, each once: one line on what it is about, then the link to it."""
    rows, seen = [], set(quoted)
    for i in map(doc.canonical, nodes):
        base = doc.nodes[i]["key"].split("~")[0]
        if base not in seen and len(rows) < RELATED:
            seen.add(base)
            rows.append("- " + " ".join(x for x in (chains.about(doc, i, question, sel), cite(doc, i)) if x))
    return ["## Related Provisions", ""] + rows + [""] if rows else []


def _law_text(doc: rb.Doc, i: int, quote: str = "") -> str:
    """A linked statute section whole, or the paragraph the map quoted when it is long."""
    text = rb.clean_law(whole_text(doc, i)).strip()
    head, _, rest = text.partition("\n")
    if rest.strip() and rb.bi.CON_STATUTE.match(head.strip()):     # a heading line that is only the number
        text = rest.strip()
    if len(text) <= CHAIN_LAW_CHARS:
        return text
    if quote and verify_exact(text, quote):
        return rb.law_passage(text, quote)
    return text[:text.rfind(" ", 0, CHAIN_LAW_CHARS)] + " …"


def chain_quote(doc: rb.Doc, x: dict) -> str:
    return full_sentence(doc.node_text(x["node"]), " ".join(x["quote"].split()))


def render_chain(doc: rb.Doc, chain: dict, forms: list[dict]) -> list[str]:
    """The matter map's overrides, before anything the local model found by itself. The notes are the map's
    (Savant's) and marked so; the quoted words are the documents' own. The local model's judgement orders
    the linked laws and labels them, but never removes one: a small model's "no" is weak evidence."""
    if not chain:
        return []
    out: list[str] = []
    yes = {f["node"] for f in forms if f["relevant"]}
    topics: dict[int, str] = {}
    for x in getattr(doc, "located", None) or []:
        if x["node"] is not None:
            topics.setdefault(x["node"], str(x["entry"].get("topic") or ""))

    def title(i: int) -> str:
        return topics.get(i) or doc.nodes[i].get("label", "")

    linked = chain.get("chains") or []
    out += chains.render(doc, linked)
    told = chains.laws_in(linked)
    laws = [x for x in chain.get("laws") or [] if x["node"] not in told]
    if laws:
        out += ["## Related Statutory Provisions", ""]
        for x in sorted(laws, key=lambda x: (x["node"] not in yes, x["via"] is None)):
            i = x["node"]
            text = _law_text(doc, i, x["quote"])
            out += [f"### {title(i)}", "", section_line(doc, i, text), ""]
            if x["note"]:
                out += [x["note"], ""]
            if i not in yes:
                out += ["*The local model did not mark this one as relevant.*", ""]
            out += [quote_block(text), ""]
    wide = [x for x in chain.get("wide") or [] if x["defines"] or x["node"] in yes]
    if wide:
        out += ["## Definitions and Related Rules", ""]
        for x in sorted(wide, key=lambda x: not x["defines"]):
            i = x["node"]
            name = topics.get(i) or ("Definition of " + ", ".join(x["defines"]) if x["defines"] else title(i))
            text = _law_text(doc, i)
            out += [f"### {name}", "", section_line(doc, i, text), "", quote_block(text), ""]
    if chain.get("documents"):
        out += ["## Related Contract Terms", ""]
        for x in chain["documents"]:
            text = chain_quote(doc, x)
            out += [f"### {x['note'] or x['topic']}", "", section_line(doc, x["node"], text), "", quote_block(text), ""]
    return out


def memo_head(doc: rb.Doc, title_note: str = "") -> list[str]:
    out = [f"# Research memo — {doc.title}{title_note}", ""]
    if doc.global_lines:
        heading = ("## Rules that apply across the matter's documents (from the matter map)"
                   if getattr(doc, "ruleset", doc.id) == "contract"
                   else "## Rules that govern the whole document (from the document map)")
        out += [heading, ""] + doc.global_lines[:12] + [""]
    return out


def render(doc: rb.Doc, question: str, state: dict, title_note: str = "") -> str:
    return "\n".join(memo_head(doc, title_note) + render_body(doc, state))


def render_body(doc: rb.Doc, state: dict) -> list[str]:
    forms = state["forms"]
    rel = [f for f in forms if f["relevant"]]
    out: list[str] = []
    if state["listing"]:
        # Only the reference and the verified words: the local model's own descriptions (what, who,
        # deadline) are not trusted to be accurate, so they never reach the reader.
        items = [it for f in forms for it in f["items"] if it["verified"] and it["quote"]]
        seen, uniq = set(), []
        for it in items:
            k = (it["ref"].split("~")[0], it["quote"])
            if k not in seen:
                seen.add(k)
                uniq.append(it)
        out += ["## Instances found (verified wording; labels name the topic only)", ""]
        if uniq:
            out += ["| # | Ref | Covers | Words of the provision |", "|---|---|---|---|"]
            for n, it in enumerate(uniq, 1):
                label = it["what"] if label_ok(it["what"], it["quote"]) else ""
                out.append(f"| {n} | {it['ref'].split('~')[0]} | {_md(label)} | {_md(chr(34) + it['quote'] + chr(34))} |")
        else:
            out.append("(None found.)")
        out.append("")
    out += render_chain(doc, state.get("chain") or {}, forms)
    out += ["## Provisions found (verbatim), by place in the document", ""]
    groups: dict[str, dict[str, list[dict]]] = {}
    for f in rel:
        if any(x["verified"] for x in f["findings"]):
            groups.setdefault(doc.where(f["node"]) or "(no part)", {}).setdefault(f["ref"].split("~")[0], []).append(f)
    chain = state.get("chain") or {}
    shown = {doc.nodes[x["node"]]["key"] for x in chain.get("laws", []) + chain.get("wide", [])}
    said = " ".join(bm.normalize_text(chain_quote(doc, x)) for x in chain.get("documents", []))
    # A client matter's own documents come before any statute in it.
    law = {w: in_statute(doc, next(iter(refs.values()))[0]["node"]) for w, refs in groups.items()}
    more: list[int] = []
    quoted: set[str] = set()
    for where in sorted(groups, key=lambda w: law[w]):
        start = len(out)
        out += [f"### {where}", ""]
        kept = [(ref, parts) for ref, parts in groups[where].items() if ref not in shown]
        for k, (ref, parts) in enumerate(kept):
            if law[where] and k >= LAW_SECTIONS_SHOWN:
                more.append(parts[0]["node"])
                continue
            quoted.add(ref)
            by_label: dict[str, list[str]] = {}
            for f in parts:
                for x in f["findings"]:
                    quotes = by_label.setdefault(x.get("label") or "", [])
                    if x["verified"] and quote_block(x["quote"]) and bm.normalize_text(x["quote"]) not in said and not any(x["quote"] in q for qs in by_label.values() for q in qs):
                        quotes.append(x["quote"])
            for label, quotes in by_label.items():
                if quotes:
                    out += [f"#### {label or 'Quoted wording'}", ""]
                    for q in quotes:
                        out += [section_line(doc, parts[0]["node"], q), "", quote_block(q), ""]
        if len(out) == start + 2:                        # everything here was already quoted above
            del out[start:]
    if not groups:
        out += ["The local model found nothing on this question in the sections it read.", ""]
    # Definitions, and law the model marked, are quoted above (render_chain); the rest of `wide` is only listed.
    yes = {f["node"] for f in rel}
    wide = chain.get("wide") or []
    above = [x["node"] for x in (chain.get("laws") or []) + (chain.get("documents") or [])]
    above += [x["node"] for x in wide if x["defines"] or x["node"] in yes]
    above += [s["node"] for c in chain.get("chains") or [] for s in c["steps"]]
    quoted |= {doc.nodes[i]["key"].split("~")[0] for i in above}
    out += related(doc, more + [x["node"] for x in wide], quoted, state.get("question") or "", state.get("selection"))
    out += chains.render_facts(chain.get("facts") or [])
    if state.get("open_pointers"):
        out += ["## Open pointers (referred to but not retrieved)", ""]
        out += [f"- {p['pointer']} (from {p['from'].split('~')[0]})" for p in state["open_pointers"][:30]]
        out.append("")
    checked = sorted({f["ref"].split("~")[0] for f in forms} - {f["ref"].split("~")[0] for f in rel})
    out += ["## Sections read and judged not relevant", "", ", ".join(checked) or "(none)", ""]
    return out


# ------------------------------------------------------------------ follow-up requests

_PARA = re.compile(r"\(([a-z]{1,2}|\d{1,2}[A-Z]?)\)")
_QUOTED = re.compile(r"[\"“]([^\"”]{3,60})[\"”]")
SUPPLEMENT_SEARCH_SECTIONS = 20


def whole_text(doc: rb.Doc, j: int) -> str:
    """A section's full text: the node plus its continuation parts (key~2, key~3, ...) that follow it."""
    base = doc.nodes[j]["key"].split("~")[0]
    end = doc.nodes[j]["chars"][1]
    k = j + 1
    while k < len(doc.nodes) and doc.nodes[k]["key"].split("~")[0] == base and (doc.nodes[k].get("part") or 1) > 1:
        end = doc.nodes[k]["chars"][1]
        k += 1
    return doc.text[doc.nodes[j]["chars"][0]:end]


def _next_marker(m: str) -> str:
    inner = m[1:-1]
    if inner.isdigit():
        return f"({int(inner) + 1})"
    if len(inner) == 1 and inner.isalpha():
        return f"({chr(ord(inner) + 1)})"
    return ""


def _slice_marker(text: str, marker: str) -> str:
    """From the first paragraph opening with `marker` (e.g. '(c)') to its next sibling ('(d)')."""
    start = re.search(r"(?:^|[.:;]\s+|\n\s*)" + re.escape(marker) + r"\s*(?=[A-Z(])", text)
    if not start:
        return ""
    nxt = _next_marker(marker)
    end = re.search(r"(?:[.:;]\s+|\n\s*)" + re.escape(nxt) + r"\s*(?=[A-Z(])", text[start.end():]) if nxt else None
    return text[start.start(): start.end() + end.start() if end else len(text)].strip(" .:;\n")


def requested_text(doc: rb.Doc, j: int, request: str) -> str:
    """The text a reader asked for: the subsections named in the request (e.g. '(c)(3)' -> all of
    (c)), else the whole section, up to SUPPLEMENT_SECTION_CHARS. Never a cut-off fragment of what
    was named."""
    text = rb.clean_law(whole_text(doc, j))
    key = doc.nodes[j]["key"].split("~")[0]
    if len(text) > SUPPLEMENT_SECTION_CHARS * 2:
        phrased = _phrase_window(text, request)
        if phrased:
            return phrased
    after = request.split(key, 1)[1] if key in request else request
    wanted = []
    for m in re.finditer(r"((?:\([a-z0-9]{1,4}\))+)", after):
        first = _PARA.match(m.group(1))
        if first and first.group(0) not in wanted:
            wanted.append(first.group(0))
    if wanted:
        picked = [sl for sl in (_slice_marker(text, w) for w in wanted) if sl]
        if picked:
            body = "\n\n".join(dict.fromkeys(picked))
            if len(body) <= SUPPLEMENT_SECTION_CHARS * 2:
                return body
    if len(text) <= SUPPLEMENT_SECTION_CHARS * 2:
        return text
    return text[:SUPPLEMENT_SECTION_CHARS * 2] + " …(section continues; ask for a paragraph by its letter)"


def _phrase_window(text: str, request: str) -> str | None:
    """For a long section (e.g. FAR 2.101, all the definitions), the part the reader quoted: from the
    start of the line holding the first quoted phrase found, SUPPLEMENT_SECTION_CHARS long."""
    low = text.lower()
    for m in _QUOTED.finditer(request):
        phrase = re.sub(r"\s+", " ", m.group(0).strip("\"'“”‘’ ")).rstrip(",.:;").lower()
        if len(phrase) < 4:
            continue
        k = low.find(phrase)
        if k < 0:
            continue
        start = max(text.rfind("\n", 0, k) + 1, k - 200)
        end = start + SUPPLEMENT_SECTION_CHARS
        return (("…" if start else "") + text[start:end]
                + (" …(continues; quote a later phrase to get more)" if end < len(text) else ""))
    return None


def search_request(doc: rb.Doc, request: str, read: set[int]) -> list[tuple[int, str]]:
    """A topic request: each quoted phrase is searched for; sections not yet read come back with the
    words around each hit."""
    out: list[tuple[int, str]] = []
    scope: set[int] | None = None
    group = rb.bi.FAR_GROUP_CITE if doc.id == "far" else rb.bi.CORP_GROUP_CITE if doc.id == "corporations_act" else None
    if group is not None:
        for m in group.finditer(request):
            scope = (scope or set()) | {doc.canonical(i) for i in doc.resolver.resolve(m.group(1))}
    for phrase in _QUOTED.findall(request):
        pos: dict[int, list[int]] = {}
        doc.search(phrase, positions=pos)
        for i in sorted(pos):
            c = doc.canonical(i)
            if c in read or any(c == k for k, _ in out) or (scope is not None and c not in scope):
                continue
            a, b = doc.nodes[i]["chars"]
            spans = [doc.text[max(a, p - rb.CONCORDANCE_WINDOW): min(b, p + rb.CONCORDANCE_WINDOW)]
                     for p in sorted(pos[i])[:3]]
            out.append((c, " … ".join(" ".join(rb.clean_law(t).split()) for t in spans)))
            if len(out) >= SUPPLEMENT_SEARCH_SECTIONS:
                return out
    return out


def supplement(model: rb.Model, doc: rb.Doc, question: str, requests: list[str], state: dict,
               log=lambda s: None) -> tuple[str, list[dict]]:
    """Answer a reader's requests. A request naming a provision is resolved by Python and answered
    with the requested paragraphs verbatim plus the model's form for that text; a request quoting
    words to search for returns every not-yet-read section containing them, with the words around
    each hit. The local model never decides what text the reader gets, only adds its reading."""
    listing = state["listing"]
    read = {f["node"] for f in state["forms"]}
    parts, record = [], []
    for req in requests:
        is_search = bool(_QUOTED.search(req)) and bool(re.search(r"\b(search|any other|other|all|every)\b", req, re.I))
        named = references_in(doc, req, None, groups=True)
        found = search_request(doc, req, read) if is_search or (_QUOTED.search(req) and not named) else []
        if is_search and found:
            named = []
        hits = named or ([] if _QUOTED.search(req) else resolve_pointer(doc, req, None))
        rec = {"request": req, "resolved": [doc.nodes[j]["key"] for j in hits],
               "searched": [doc.nodes[j]["key"] for j, _ in found]}
        record.append(rec)
        parts.append(f"### Request: {req}")
        if not hits and not found:
            parts += ["Nothing in the document matches this request.", ""]
        for j in hits[:4]:
            body = requested_text(doc, j, req)
            forms = [fill_form(model, doc, question, j, k, t, listing) for k, t in enumerate(split_units(body))]
            state["forms"].extend(forms)
            parts += [section_line(doc, j, body), "", "> " + body.replace("\n", "\n> "), ""]
        if found:
            parts.append(f"Sections not in the memo that contain the searched words ({len(found)}):")
            for j, snippet in found:
                form = fill_form(model, doc, question, j, 0, snippet, listing)
                state["forms"].append(form)
                parts.append(f"- {section_line(doc, j, snippet[:900])}: \"{md_inline(snippet[:900])}\"")
            parts.append("")
        log(f"request {req[:70]!r} -> named {rec['resolved']} searched {rec['searched'][:6]}")
    return "\n".join(parts), record


def save(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, default=str, indent=1), encoding="utf-8")
