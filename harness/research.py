"""Research one message: split it into questions, route each by type, and write one memo.

  code   Python alone finds and quotes the sections (rank_sections.py). About a second.
  model  the local model reads the sections and fills forms (memo_pipeline.build). Minutes.
  ask    the question names nothing to look for: the user is asked to be more specific.
The local model picks each question's type (route_by_type.py); a Python table picks the route. Whether a
matter's map is up to date is checked before this runs (app/server.py, matters.askable).

answer() returns the memo and a state of the same shape as memo_pipeline.build(), so chat.py stores both alike."""
from __future__ import annotations

import json
import re
import time

import memo_pipeline as mp
import rank_sections as rs
import route_by_type as rt
import run_branches as rb

SHOWN = 10                   # best matches quoted; the comparison with the model was scored at 10 and 20
LISTED = 10                  # further matches named with their opening words
WHOLE_CHARS = 1800           # a section up to this long is quoted whole, else its best passage
KINDS = {"yes_no": "yes-or-no question", "one_thing": "question with one answer", "explanation": "request to explain",
         "which_wins": "question about which one applies", "possibly_several": "question that may have several answers",
         "complete_list": "request for a complete list", "summary": "request to summarize or compare",
         "unclear": "unclear question"}
HOW = {"code": "Python found these quotes; the local model did not read the documents",
       "model": "the local model read the sections",
       "ask": "nothing was searched"}


def ranker(doc) -> "rs.Ranker":
    """The document's ranker, built on first use and kept with the loaded document."""
    if getattr(doc, "ranker", None) is None:
        entries = None
        if not getattr(doc, "located", None):
            path = rb.bi.MAPS_DIR / f"{doc.id}.json"
            entries = json.loads(path.read_text(encoding="utf-8")).get("entries") if path.is_file() else None
        doc.ranker = rs.Ranker(doc, entries)
    return doc.ranker


def _base(doc, i: int) -> str:
    return doc.nodes[i]["key"].split("~")[0]


def _words(doc, row: dict) -> str:
    """A section whole, or its best passage when it is long. Always the document's own words."""
    whole = rb.clean_law(mp.whole_text(doc, row["node"])).strip()
    if len(whole) <= WHOLE_CHARS:
        return whole
    a, b = row["passage"]
    start, end = doc.nodes[row["node"]]["chars"]
    if b - a > WHOLE_CHARS:                                  # no passage matched: open at the beginning
        b = max(doc.text.rfind(" ", a, a + WHOLE_CHARS), a + 1)
    text = rb.clean_law(doc.text[a:b]).strip()
    return ("… " if doc.text[start:a].strip() else "") + text + (" …" if b < end or len(whole) > b - start else "")


def quotes(doc, search: str) -> tuple[str, dict]:
    """The memo body and state for a question answered by code alone.."""
    started = time.monotonic()
    rows = ranker(doc).research(search)
    by_node = {r["node"]: r for r in rows}
    extra = " ".join(mp.paired_terms(doc, search)) if getattr(doc.resolver, "laws", None) else ""
    chain = mp.map_chain(doc, search, {"search": [extra] if extra else []})
    used: set[str] = set()
    shown: list[int] = []
    out: list[str] = []

    def quote(row: dict, notes: list[str], text: str) -> None:
        used.add(_base(doc, row["node"]))
        shown.append(row["node"])
        out.extend([mp.section_line(doc, row["node"]), ""])
        for n in notes:
            out.extend([n, ""])
        out.extend([mp.quote_block(text), ""])

    if chain["laws"]:
        out += ["## Law that may override these terms (from the matter map)", "",
                "Savant linked these sections to the clauses below when it mapped the matter. "
                "Check that each one applies.", ""]
        for x in chain["laws"]:
            notes = [f"Map note: {x['note']}"] if x["note"] else []
            if x["via"] is not None:
                notes.append(f"Linked from: {mp.section_line(doc, x['via'])}")
            quote(by_node[x["node"]], notes, mp._law_text(doc, x["node"], x["quote"]))
    if chain["wide"]:
        out += ["## Definitions and rules that go with that law", ""]
        for x in chain["wide"]:
            if _base(doc, x["node"]) not in used:
                quote(by_node[x["node"]], [f"Defines: {', '.join(x['defines'])}"] if x["defines"] else [],
                      _words(doc, by_node[x["node"]]))
    # The clauses that led to the law come first, then everything else by score; parts of one section once.
    vias = [x["via"] for x in chain["laws"] if x["via"] is not None]
    rest, seen = [], set(used)
    for r in [by_node[i] for i in vias if i in by_node] + rows:
        if _base(doc, r["node"]) not in seen:
            seen.add(_base(doc, r["node"]))
            rest.append(r)
    out += ["## Closest matches, best first", ""]
    for r in rest[:SHOWN]:
        why = [w for w in r.get("why") or [] if not w.startswith("Savant's chain")]
        quote(r, [f"*Why it is here: {'; '.join(why)}*"] if why else [], _words(doc, r))
    if not rest:
        out += ["No section matches the words of this question.", ""]
    if rest[SHOWN:]:
        out += ["## More sections that may matter", "", "Name one in a follow-up to get its text.", ""]
        for r in rest[SHOWN:SHOWN + LISTED]:
            out.append(f"- {mp.section_line(doc, r['node'])}")
        out.append("")
    forms = [{"ref": doc.nodes[i]["key"], "node": i, "part": 0, "relevant": True, "findings": [], "items": [],
              "pointers": []} for i in dict.fromkeys(shown)]
    return "\n".join(out), {"listing": False, "forms": forms, "open_pointers": [], "sections_read": len(forms),
                            "seconds": round(time.monotonic() - started, 1), "timed_out": False, "calls": 0}


def _demote(markdown: str) -> str:
    return "\n".join("#" + ln if re.match(r"^#{2,5} ", ln) else ln for ln in markdown.splitlines())


def answer(model, doc, message: str, log=lambda s: None) -> tuple[str, dict]:
    """(memo, state) for a whole message."""
    started, calls = time.monotonic(), getattr(model, "calls", 0)
    message = message.strip()
    parts = rt.route(model, message)
    several = len(parts) > 1
    for p in parts:
        log(f"{KINDS[p['type']]} -> {p['route']}: {p['question'][:90]}")
    out = mp.memo_head(doc, message)
    states = []
    for n, p in enumerate(parts, 1):
        background = p.get("background", "")
        # A question such as "Is that right?" has nothing to search for without its message.
        search = f"{p['question']}\n{background}" if background and rt.thin(p["question"]) else p["question"]
        if p["route"] == "code":
            body, state = quotes(doc, search)
        elif p["route"] == "model":
            state = mp.build(model, doc, p["question"], log=log, background=background, search=search)
            body = "\n".join(mp.render_body(doc, state))
        else:
            body, state = p["say"] + "\n", None
        if state:
            states.append(state)
        if several:
            out += [f"## Question {n}: {p['question']}", ""]
            body = _demote(body)
        kind = KINDS[p["type"]]
        out += [f"*{kind[0].upper()}{kind[1:]}: {HOW[p['route']]}.*", "", body]
    return "\n".join(out), {
        "listing": any(s["listing"] for s in states), "forms": [f for s in states for f in s["forms"]],
        "open_pointers": [x for s in states for x in s["open_pointers"]],
        "sections_read": len({f["node"] for s in states for f in s["forms"]}),
        "timed_out": any(s["timed_out"] for s in states), "seconds": round(time.monotonic() - started, 1),
        "calls": getattr(model, "calls", 0) - calls,
        "routes": [{k: p[k] for k in ("question", "type", "ok", "route")} for p in parts]}
