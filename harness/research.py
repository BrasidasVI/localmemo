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

import chains
import memo_pipeline as mp
import rank_sections as rs
import route_by_type as rt
import run_branches as rb

CLOSE = 0.7                  # quoted: every section scoring at least this share of the question's best match
FEWEST = 3                   # quoted even below that share
MOST = 20                    # best matches the memo accounts for: quoted, or listed by name
NAMED = 9                    # rank_sections adds 10 to a section the question names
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
    sel = {"search": [extra] if extra else []}
    chain = mp.map_chain(doc, search, sel)
    linked = chains.find(doc, search, sel) if getattr(doc, "ruleset", doc.id) == "contract" else []
    told = chains.laws_in(linked)
    used = {_base(doc, i) for i in told}
    shown = [s["node"] for c in linked for s in c["steps"]]
    out = chains.render(doc, linked)

    def quote(row: dict, notes: list[str], text: str) -> None:
        used.add(_base(doc, row["node"]))
        shown.append(row["node"])
        out.extend([mp.section_line(doc, row["node"]), ""])
        for n in notes:
            out.extend([n, ""])
        out.extend([mp.quote_block(text), ""])

    laws = [x for x in chain["laws"] if x["node"] not in told]
    if laws:
        out += ["## Law that may override these terms (from the matter map)", "",
                "Savant linked these sections to the clauses below when it mapped the matter. "
                "Check that each one applies.", ""]
        for x in laws:
            notes = [f"Map note: {x['note']}"] if x["note"] else []
            if x["via"] is not None:
                notes.append(f"Linked from: {mp.section_line(doc, x['via'])}")
            quote(by_node[x["node"]], notes, mp._law_text(doc, x["node"], x["quote"]))
    wide = [x for x in chain["wide"] if _base(doc, x["node"]) not in used]
    defines = [x for x in wide if x["defines"]]
    if defines:
        out += ["## Definitions of words that law uses", ""]
        for x in defines:
            quote(by_node[x["node"]], [f"Defines: {', '.join(x['defines'])}"], _words(doc, by_node[x["node"]]))
    # Everything else by its own score; parts of one section once.
    rest, seen = [], set(used)
    for r in sorted(rows, key=lambda r: (-r["score"], r["node"])):
        # The user's own account must not outrank the documents it is about.
        if _base(doc, r["node"]) not in seen and not mp.is_account(doc, r["node"]):
            seen.add(_base(doc, r["node"]))
            rest.append(r)
    # A section the question names scores far above the rest, so it does not set the mark for them.
    best = max((r["score"] for r in rest if r["score"] < NAMED), default=0)
    close = [r for k, r in enumerate(rest[:MOST]) if k < FEWEST or r["score"] >= CLOSE * best]
    out += ["## Closest matches, best first", ""]
    for r in close:
        why = [w for w in r.get("why") or [] if not w.startswith("Savant's chain")]
        quote(r, [f"*Why it is here: {'; '.join(why)}*"] if why else [], _words(doc, r))
    if not rest:
        out += ["No section matches the words of this question.", ""]
    beside = [by_node[x["node"]] for x in wide if _base(doc, x["node"]) not in used]
    if beside:
        out += ["## Other rules in the same part of that law", "", "Name one in a follow-up to get its text.", ""]
        out += [f"- {mp.section_line(doc, r['node'])}" for r in beside] + [""]
        used |= {_base(doc, r["node"]) for r in beside}
    more = [r for r in rest[:MOST] if _base(doc, r["node"]) not in used]
    if more:
        out += ["## Next closest sections, not quoted", "", "Name one in a follow-up to get its text.", ""]
        out += [f"- {mp.section_line(doc, r['node'])}" for r in more] + [""]
    out += chains.render_facts(chains.open_facts(doc, search))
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
