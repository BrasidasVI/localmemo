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
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_map as bm  # noqa: E402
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

def form_prompt(doc: rb.Doc, question: str, header: str, text: str, listing: bool) -> tuple[str, str]:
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
    user = (f"Question:\n{question}\n\nProvision {header}:\n{text}\n\n"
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
              listing: bool) -> dict:
    key = doc.nodes[i]["key"]
    header = f"[{key}{f' part {part + 1}' if part else ''} | {doc.where(i)}]"
    system, user = form_prompt(doc, question, header, text, listing)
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

_CON_KEY = re.compile(r"\bD\d+(?::(?:(?:Schedule|Annexure|Appendix)\s+[A-Z0-9]+\b|\d+(?:\.\d+)*))?(?![\w:])")
_DOC_AFTER = re.compile(r"^\s*,?\s*(?:of|in)\s+(?:the\s+)?Document\s+(\d+)\b", re.I)
_DOC_BEFORE = re.compile(r"\bDocument\s+(\d+)\s*[,:]?\s*$", re.I)


def _contract_refs(text: str) -> list[str]:
    """References in a client matter: the memo's own keys (D2:9.1, D1:Schedule 2, D3) and clause or
    schedule citations. "Document N" counts only together with a clause or schedule ("clause 9.1 of
    Document 2", "Document 2, Schedule 1"): a question about "Document 2" is not a fetch request."""
    found = [m.group(0) for m in _CON_KEY.finditer(text)]
    taken = [m.span() for m in _CON_KEY.finditer(text)]
    for m in rb.bi.CON_CITE.finditer(text):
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
        found = _contract_refs(text)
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


# ------------------------------------------------------------------ the run

def read_units(model, doc, question, nodes, listing, log, started, max_seconds, done):
    forms = []
    for i in nodes:
        if i in done:
            continue
        done.add(i)
        for part, text in enumerate(units_of(doc, i)):
            if time.monotonic() - started > max_seconds:
                return forms, True
            forms.append(fill_form(model, doc, question, i, part, text, listing))
    return forms, False


def build(model: rb.Model, doc: rb.Doc, question: str, max_read_chars: int = 150_000,
          max_seconds: int = 3600, log=lambda s: None) -> dict:
    started = time.monotonic()
    listing = bool(rb.LISTING.search(question))
    sel = rb.select(model, doc, question)
    sel["keywords"] = rb.question_keywords(doc, question)
    ranked, sources = rb.rank_nodes(doc, sel)
    queue = rb.plan_reading(doc, ranked, sources, max_read_chars)
    doc.snippets = {}
    conc = rb.concordance(doc, question, sel, {i for i, _, _ in queue})
    doc.snippets = {}                                   # units always read whole sections
    order = [i for i, _, _ in conc] + [i for i, _, _ in queue]   # literal question wording first
    nodes = list(dict.fromkeys(doc.canonical(i) for i in order))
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
    forms, timed_out = read_units(model, doc, question, nodes, listing, log, started, max_seconds, done)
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
        more, timed_out = read_units(model, doc, question, new, listing, log, started, max_seconds, done)
        forms.extend(more)
        log(f"pointer round {rnd + 1}: {len(new)} sections, {sum(f['relevant'] for f in more)} relevant units")
    seen = set()
    open_pointers = [p for p in open_pointers if not (p["pointer"] in seen or seen.add(p["pointer"]))]
    return {"listing": listing, "selection": sel, "forms": forms, "open_pointers": open_pointers,
            "seconds": round(time.monotonic() - started, 1), "timed_out": timed_out,
            "calls": model.calls, "sections_read": len(done)}


# ------------------------------------------------------------------ memo (Python only)

def _md(s: str) -> str:
    return s.replace("|", "\\|")


def render(doc: rb.Doc, question: str, state: dict, title_note: str = "") -> str:
    forms = state["forms"]
    rel = [f for f in forms if f["relevant"]]
    out = [f"# Research memo — {doc.title}{title_note}", "", "## Question", "", question, ""]
    if doc.global_lines:
        heading = ("## Rules that apply across the matter's documents (from the matter map)"
                   if getattr(doc, "ruleset", doc.id) == "contract"
                   else "## Rules that govern the whole document (from the document map)")
        out += [heading, ""] + doc.global_lines[:12] + [""]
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
    out += ["## Provisions found (verbatim), by place in the document", ""]
    groups: dict[str, list[dict]] = {}
    for f in rel:
        groups.setdefault(doc.where(f["node"]) or "(no part)", []).append(f)
    for where, fs in groups.items():
        out += [f"### {where}", ""]
        by_ref: dict[str, list[dict]] = {}
        for f in fs:
            by_ref.setdefault(f["ref"].split("~")[0], []).append(f)
        for ref, parts in by_ref.items():
            n = doc.nodes[parts[0]["node"]]
            lines = f", lines {n['lines'][0]}–{n['lines'][1]}" if n.get("lines") else ""
            out.append(f"**[{ref}]** {n.get('label', '')[:100]}{lines}")
            for f in parts:
                for x in f["findings"]:
                    if x["verified"]:
                        if x.get("label"):
                            out.append(f"*{_md(x['label'])}*  ")
                        out.append(f"> \"{x['quote']}\"")
            out.append("")
    if state.get("open_pointers"):
        out += ["## Open pointers (referred to but not retrieved)", ""]
        out += [f"- {p['pointer']} (from {p['from'].split('~')[0]})" for p in state["open_pointers"][:30]]
        out.append("")
    checked = sorted({f["ref"].split("~")[0] for f in forms} - {f["ref"].split("~")[0] for f in rel})
    out += ["## Sections read and judged not relevant", "", ", ".join(checked) or "(none)", ""]
    return "\n".join(out)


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
            n = doc.nodes[j]
            body = requested_text(doc, j, req)
            forms = [fill_form(model, doc, question, j, k, t, listing) for k, t in enumerate(split_units(body))]
            state["forms"].extend(forms)
            parts.append(f"**[{n['key'].split('~')[0]}]** {n.get('label', '')[:100]} — {doc.where(j)}")
            parts += ["", "Text:", "", "> " + body.replace("\n", "\n> "), ""]
        if found:
            parts.append(f"Sections not in the memo that contain the searched words ({len(found)}):")
            for j, snippet in found:
                n = doc.nodes[j]
                form = fill_form(model, doc, question, j, 0, snippet, listing)
                state["forms"].append(form)
                parts.append(f"- **[{n['key'].split('~')[0]}]** {n.get('label', '')[:90]}: \"{snippet[:900]}\"")
            parts.append("")
        log(f"request {req[:70]!r} -> named {rec['resolved']} searched {rec['searched'][:6]}")
    return "\n".join(parts), record


def save(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, default=str, indent=1), encoding="utf-8")
