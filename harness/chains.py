"""Whole chains from the matter map: a term, what changed it in the matter's other documents, and the law
that limits the result, each step with its own quote.

A map records pairs (a rule and one thing that changes it). This joins pairs that meet at the same clause:
offer term <- agreement clause <- another clause <- statute. Python only; every quote is checked against the
text, and the notes between steps are the map's own. A chain is never ranked against ordinary matches, so a
statute that shares no words with the question cannot be pushed out by one that does."""
from __future__ import annotations

import memo_pipeline as mp
import run_branches as rb

HOPS = 2                     # clause -> clause steps between the first term and the law
MAX_CHAINS = 4
SIDE_SHARE = 0.5             # a chain that reaches no law needs a topic this close to the best-matching one
SIDE_STEPS = 3
EXCEPTIONS = 2


def _doc_of(doc, i: int):
    return (doc.nodes[i].get("ctx") or {}).get("doc")


def _text(x) -> str:
    return " ".join(str(x or "").split())


def _step(node: int, topic="", note="", kind="", silent=False, quotes=()) -> dict:
    return {"node": node, "topic": _text(topic), "note": _text(note), "kind": _text(kind).replace("_", " "),
            "silent": bool(silent), "quotes": list(dict.fromkeys(q for q in map(_text, quotes) if q))}


def _walk(doc, seed: dict, ruled: dict) -> list[list[tuple]]:
    """Every path [(entry, link into it or None), ...] from a seed through specific clauses, shortest first."""
    paths, frontier = [[(seed, None)]], [[(seed, None)]]
    for _ in range(HOPS):
        step = []
        for path in frontier:
            been = {x["node"] for x, _ in path}
            for m, n in path[-1][0]["mods"]:
                # Only through a specific clause: a whole e-mail or summary carries unrelated rules.
                if n is None or n in been or mp.in_statute(doc, n) or ":" not in doc.nodes[n]["key"]:
                    continue
                step += [path + [(y, m)] for y in ruled.get(n, [])]
        paths += step
        frontier = step
    return paths


def _steps(path: list[tuple]) -> list[dict]:
    out = []
    for x, m in path:
        rule = x["entry"].get("rule") or {}
        m = m or {}
        out.append(_step(x["node"], x["entry"].get("topic"), m.get("effect"), m.get("kind"), m.get("silent"),
                         [m.get("quote"), rule.get("quote")]))
    return out


def _law_step(doc, m: dict, n: int, ruled: dict) -> dict:
    s = _step(n, "", m.get("effect"), m.get("kind"), m.get("silent"), [m.get("quote")])
    s["law"] = True
    # A law's own exceptions belong beside it: they are what the other side will point to.
    s["exceptions"] = [{"note": _text(e.get("effect")), "quote": _text(e.get("quote"))}
                       for y in ruled.get(n, []) for e, k in y["mods"]
                       if k == n and str(e.get("kind")) == "exception"][:EXCEPTIONS]
    return s


def find(doc, question: str, sel: dict | None = None) -> list[dict]:
    """[{steps: [step, ...]}] for the map topics this question leads to, best first."""
    seeds = mp.scored_seeds(doc, question, sel or {})
    if not seeds:
        return []
    ruled: dict[int, list[dict]] = {}
    for x in doc.located:
        if x["node"] is not None:
            ruled.setdefault(x["node"], []).append(x)
    best: dict[int, tuple] = {}                               # the entry that names the law -> its best chain
    side = []
    for order, (score, seed) in enumerate(seeds):
        if mp.in_statute(doc, seed["node"]):
            continue                                          # the caller quotes a law the question names itself
        reached = set()
        for path in _walk(doc, seed, ruled):
            last = path[-1][0]
            laws: dict[int, dict] = {}
            for m, n in last["mods"]:
                if n is not None and mp.in_statute(doc, n):
                    laws.setdefault(n, m)
            if not laws or id(last) in reached:
                continue
            reached.add(id(last))
            # Several topics can lead to the same law. The longest route tells the most; between equals, start
            # from the term that most other places change.
            rank = (len(path), len(seed["mods"]), -order)
            if id(last) not in best or rank > best[id(last)][0]:
                best[id(last)] = (rank, order, _steps(path) + [_law_step(doc, m, n, ruled) | {"of": len(path)} for n, m in laws.items()])
        if not reached and score >= SIDE_SHARE * seeds[0][0]:
            here = _doc_of(doc, seed["node"])
            across = [_step(n, "", m.get("effect"), m.get("kind"), m.get("silent"), [m.get("quote")]) | {"of": 1}
                      for m, n in seed["mods"] if n is not None and _doc_of(doc, n) != here]
            if across:
                side.append((order, _steps([(seed, None)]) + across[:SIDE_STEPS]))
    out = [steps for _, _, steps in sorted(best.values(), key=lambda t: t[1])]
    told = {s["node"] for steps in out for s in steps}
    out += [steps for _, steps in side if not {s["node"] for s in steps} <= told]
    return [{"steps": steps} for steps in out[:MAX_CHAINS]]


def laws_in(chains: list[dict]) -> set[int]:
    return {s["node"] for c in chains for s in c["steps"] if s.get("law")}


def _name(doc, s: dict) -> str:
    if s["topic"]:
        return s["topic"]
    label = doc.nodes[s["node"]].get("label", "")
    if label.startswith("=== ") or not label:
        label = doc.where(s["node"])
    return label.replace("*", "").strip()[:60]


def _nearest(text: str, quote: str) -> str:
    """The longest run of a quote's words, six or more, that is in the text. A name restored after redaction
    ("Example, Inc." for the text's "Example") breaks an otherwise exact quote."""
    w = quote.split()
    for size in range(len(w), 5, -1):
        for a in range(len(w) - size + 1):
            run = " ".join(w[a:a + size])
            if mp.verify_exact(text, run):
                return run
    return ""


def _words(doc, s: dict) -> list[str]:
    if s.get("law"):
        return [mp._law_text(doc, s["node"], (s["quotes"] or [""])[0])]
    text = doc.node_text(s["node"])
    out: list[str] = []
    for q in s["quotes"]:
        q = _nearest(text, q)                                 # what is printed is always the text's own sentence
        if q:
            full = mp.full_sentence(text, q)
            if not any(full in o or o in full for o in out):
                out.append(full)
    return out


def render(doc, chains: list[dict]) -> list[str]:
    if not chains:
        return []
    out = ["## How the documents and the law connect (from the matter map)", "",
           "Each note says which step it changes. The notes are Savant's and can be wrong; the quotes "
           "are the documents' own words. Check that each connection applies.", ""]
    for c in chains:
        steps = c["steps"]
        names = list(dict.fromkeys(_name(doc, s) for s in steps))
        out += [f"### {' → '.join(names)}", ""]
        for k, s in enumerate(steps, 1):
            out += [f"{k}. {mp.section_line(doc, s['node'])}", ""]
            if s["note"]:
                of = s.get("of", k - 1)
                kind = s["kind"] or "link"
                silent = f"; step {of} does not mention it" if s["silent"] else ""
                out += [f"Map note ({kind}, on step {of}{silent}): {s['note']}", ""]
            quotes = _words(doc, s)
            for q in quotes:
                out += [mp.quote_block(q), ""]
            if not quotes:
                out += ["*The map's quote was not found word for word here. Open the section to check it.*", ""]
            shown = " ".join(" ".join(q.split()) for q in quotes)
            text = rb.clean_law(mp.whole_text(doc, s["node"])) if s.get("exceptions") else ""
            for e in s.get("exceptions") or []:
                if e["quote"] and mp.verify_exact(text, e["quote"]):
                    out += [f"Exception (map note): {e['note']}", ""]
                    if e["quote"] not in shown:
                        out += [mp.quote_block(rb.law_passage(text, e["quote"])), ""]
    return out
