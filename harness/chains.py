"""Whole chains from the matter map: a term, what changed it in the matter's other documents, and the law
that limits the result, each step with its own quote.

A matter's map records whole chains. Maps made before it did hold only pairs (a rule and one thing that changes
it); for those, and for a question no recorded chain fits, pairs that meet at the same clause are joined:
offer term <- agreement clause <- another clause <- statute. Python only; every quote is checked against the
text, and the notes between steps are the map's own. A chain is never ranked against ordinary matches, so a
statute that shares no words with the question cannot be pushed out by one that does."""
from __future__ import annotations

import re

import memo_pipeline as mp
import run_branches as rb

HOPS = 2                     # clause -> clause steps between the first term and the law
MAX_CHAINS = 4
SIDE_SHARE = 0.5             # a chain that reaches no law needs a topic this close to the best-matching one
SIDE_STEPS = 3
FACTS = 5                    # open facts named in one memo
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
        out.append(_step(x["node"], x["entry"].get("topic"), m.get("effect") or rule.get("summary"), m.get("kind"), m.get("silent"),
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


def _generic(doc) -> set:
    return rb.tokens(" ".join(doc.resolver.laws.values()) + " california section law legal agreement")


def _match(doc, rows: list[str], question: str, sel: dict) -> list[float]:
    """How well each text fits the question: shared words, rare ones for more. Zero when none is shared."""
    vocab = [rb.tokens(r) for r in rows]
    asked = rb.tokens(question) - _generic(doc)
    more = rb.tokens(" ".join(sel.get("search") or [])) - _generic(doc) - asked
    df: dict[str, int] = {}
    for v in vocab:
        for t in v:
            df[t] = df.get(t, 0) + 1
    rare = lambda t: rb.math.log(1 + (1 + len(rows)) / (1 + df[t]))  # noqa: E731
    return [sum(rare(t) for t in asked & v) + 0.6 * sum(rare(t) for t in more & v) for v in vocab]


def _recorded(doc, question: str, sel: dict) -> list[list[dict]]:
    """The chains the map itself holds for this question, best first."""
    rows = getattr(doc, "map_chains", None) or []
    texts = []
    for x in rows:
        c = x["chain"]
        texts.append(" ".join([_text(c.get("topic"))] + [_text(k) for k in c.get("keywords") or []] +
                              [_text(s.get("effect")) for s, _ in x["steps"]]))
    scores = _match(doc, texts, question, sel)
    best = max(scores, default=0)
    out = []
    for k in sorted(range(len(rows)), key=lambda k: (-scores[k], k)):
        if not best or scores[k] < SIDE_SHARE * best or len(out) == MAX_CHAINS:
            break
        steps, number = [], {}
        for old, (s, n) in enumerate(rows[k]["steps"], 1):
            if n is None:                                     # nowhere to point the reader to
                continue
            st = _step(n, "" if steps else rows[k]["chain"].get("topic"), s.get("effect"), s.get("role"), s.get("silent"),
                       [s.get("quote")])
            st["name"], st["ref"] = _text(s.get("name")), _text(s.get("ref"))
            of = s.get("changes_step")
            if isinstance(of, int) and of in number:
                st["of"] = number[of]
            else:
                st["of"] = None                               # a first term, or a step whose target was dropped
            if mp.in_statute(doc, n):
                st["law"] = True
            elif _text(s.get("status")).lower() not in ("", "law", "unknown"):
                st["status"] = _text(s["status"])
            steps.append(st)
            number[old] = len(steps)
        if len(steps) > 1:
            out.append(steps)
    return out


def open_facts(doc, question: str) -> list[dict]:
    """Facts the law depends on that the documents do not settle, for this question."""
    rows = getattr(doc, "open_facts", None) or []
    scores = _match(doc, [f"{_text(f.get('question'))} {_text(f.get('why'))}" for f in rows], question, {})
    best = max(scores, default=0)
    keep = [k for k in range(len(rows)) if best and scores[k] >= SIDE_SHARE * best]
    return [rows[k] for k in keep[:FACTS]]                   # in the map's own order: most important first


def render_facts(facts: list[dict]) -> list[str]:
    if not facts:
        return []
    out = ["## Unresolved Facts", ""]
    for f in facts:
        why = _text(f.get("why"))
        out.append(f"- **{_text(f['question'])}**{' ' + why if why else ''}")
    return out + [""]


def find(doc, question: str, sel: dict | None = None) -> list[dict]:
    """[{steps: [step, ...]}] for this question, best first: chains the map holds, then joined pairs that
    reach a law those do not."""
    sel = sel or {}
    out = [{"steps": steps} for steps in _recorded(doc, question, sel)]
    told = {s["node"] for c in out for s in c["steps"]}
    for c in _joined(doc, question, sel):
        laws = {s["node"] for s in c["steps"] if s.get("law")}
        if not out or (laws and not laws <= told):
            out.append(c)
    return out[:MAX_CHAINS]


def _joined(doc, question: str, sel: dict | None = None) -> list[dict]:
    """Chains made by joining the map's pairs."""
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


def _ref(ref) -> str:
    """A reference as a name: "2. General Release of Claims, subd. a" -> "General Release of Claims"."""
    return re.sub(r",? subd\..*$", "", re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", _text(ref))).strip(" .")


def _name(doc, s: dict) -> str:
    """The concept a step is about, never just the document it is in: the map's own name for the step, else the
    topic of the map entry for the same provision, else its reference."""
    if s.get("name"):
        return s["name"]
    if mp.is_account(doc, s["node"]):
        return "Client's statement"
    here = [x["entry"] for x in getattr(doc, "located", None) or [] if x["node"] == s["node"]]
    for e in here:
        if s.get("ref") and _ref((e.get("rule") or {}).get("ref")).lower() == _ref(s["ref"]).lower() and _text(e.get("topic")):
            return _text(e["topic"])
    if s.get("ref"):
        return _ref(s["ref"])
    if s["topic"]:
        return s["topic"]
    if len(here) == 1 and _text(here[0].get("topic")):
        return _text(here[0]["topic"])
    label = doc.nodes[s["node"]].get("label", "")
    return (doc.where(s["node"]) if label.startswith("=== ") or not label else _ref(label)).replace("*", "")[:80]


def _title(law: str) -> str:
    """A law's name, which the resolver keeps in lower case."""
    return re.sub(r"(?<=\s)(Of|And|The|For|In|On|To)\b", lambda m: m.group().lower(),
                  re.sub(r"\b[a-z]", lambda m: m.group().upper(), law))


def _label(doc, s: dict) -> str:
    """The name the memo prints. A law always leads with its section number, the user's own answers with theirs."""
    i = s["node"]
    name, key = _name(doc, s), doc.nodes[i]["key"].split("~")[0]
    if mp.in_statute(doc, i):
        num, label = key.split("§", 1)[1], doc.nodes[i].get("label", "")
        law = re.match(rf"(.+?),? Section {re.escape(num)}\b", label)
        title = law.group(1) if law else _title(doc.resolver.laws.get(key[1:].split(":")[0]) or doc.where(i))
        same = re.search(rf"(?:section|sec\.|§|^)\s*{re.escape(num)}\b", name, re.I)
        return f"{title} § {num}" + ("" if same or name in label else f": {name}")
    if mp.is_account(doc, i) and ":" in key:
        return f"Client's statement, item {key.split(':')[1]}" + (f": {s['name']}" if s.get("name") else "")
    return name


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
        # Only the sentence the map points to; the citation leads to the rest of the section.
        text = rb.clean_law(mp.whole_text(doc, s["node"]))
        for q in s["quotes"]:
            if mp.verify_exact(text, q):
                label = doc.nodes[s["node"]].get("label", "")
                return [mp.full_sentence(text, q).removeprefix(label).strip()]
        return [mp._law_text(doc, s["node"], (s["quotes"] or [""])[0])]
    text = doc.node_text(s["node"])
    out: list[str] = []
    for q in s["quotes"]:
        q = _nearest(text, q)                                 # what is printed is always the text's own sentence
        if q:
            full = mp.full_sentence(text, q)
            if mp.is_account(doc, s["node"]):                 # its heading is not part of the answer
                head = re.sub(r"^\d+\.\s*", "", doc.nodes[s["node"]].get("label", ""))
                full = full.removeprefix(head).strip() or full
            if not any(full in o or o in full for o in out):
                out.append(full)
    return out


HEADING_WORDS = 7            # a clause heading is no longer than this, its number included
ABOUT = 160                  # longest first sentence used as a summary
# A full stop after one of these does not end a sentence. Single capital letters (U.S.C.) are handled beside it.
_ABBREVIATION = re.compile(r"(?:(?:^|[\s(])(?:Secs?|Nos?|Inc|Co|Corp|Ltd|Art|e\.g|i\.e|v|et seq)|(?:^|[\s.(])(?-i:[A-Z]))$", re.I)


def _first_sentence(doc, i: int) -> str:
    """A section's first sentence in the document's own words, without its number and heading; "" if none."""
    text = doc.text[slice(*mp._section(doc, i))]
    if text.startswith("=== "):
        text = text.partition("\n")[2]
    text = rb.clean_law(text).strip()
    head, _, rest = text.partition("\n")
    label = mp.heading(doc.nodes[i].get("label", ""))
    if not doc.nodes[i].get("label", "").startswith("=== "):
        numbered = mp._file_root(doc, i) is not None and re.match(r"\d+(?:\.\d+)*\.?\s", label)
        if numbered and len(label.split()) > HEADING_WORDS:      # a clause that opens with its text, not a heading
            text = text[len(numbered.group()):]
        elif rest.strip() and not re.match(r"SEC\.", head) and (             # "SEC. 5. The Secretary ..." is its text
                rb.bi.CON_STATUTE.match(head.strip()) or head.strip().startswith(label.rstrip(". …"))):
            text = rest.lstrip()
            if not head.rstrip().endswith("."):              # a heading that runs on to the next lines
                text = re.sub(r"\A(?:[a-z][^\n]{0,70}\n){1,2}", "", text)
        elif numbered and text.startswith(label + "."):
            text = text[len(label) + 1:].lstrip() or text
        text = re.sub(r"\A(?:(?:Section|Sec\.|SEC\.|§)\s*[\w.-]*\w\.?|\d+(?:\.\d+)*\.?)\s+", "", text)
        text = re.sub(r"\A(?:[^a-z\n]{4,}\n)+", "", text)      # a heading in capitals
    text = _text(re.sub(r"(?<=\w)-\n(?=\w)", "", text))
    text = re.sub(r"\A(?:\(\w{1,4}\)\s*)+", "", text)
    for m in re.finditer(r"[.;:](?=\s+[A-Z0-9(“\"]|$)", text):
        if not (m.group() == "." and _ABBREVIATION.search(text[:m.start()])):
            text = text[:m.end()]
            break
    if len(text.split()) < 3 or "....." in text:             # nothing left, or a line of a table of contents
        return ""
    if len(text) <= ABOUT:
        return text
    cut = text.rfind(" ", 0, ABOUT)
    return text[:cut if cut > 0 else ABOUT].rstrip(" ,;:") + "…"


def about(doc, i: int, question: str = "", sel: dict | None = None) -> str:
    """One line on what a section is about: the map's summary of it, else the map's effect for a place that
    points to it, else its own first sentence in quotation marks, else nothing. Never the local model's words."""
    i = doc.canonical(i)
    base = doc.nodes[i]["key"].split("~")[0]
    contract = getattr(doc, "ruleset", doc.id) == "contract"
    here = lambda n: n is not None and doc.nodes[n]["key"].split("~")[0] == base  # noqa: E731
    located = doc.located if contract else []
    rules = [(x["entry"], (x["entry"].get("rule") or {}).get("summary")) for x in located if here(x["node"])]
    effects = [(x["entry"], m.get("effect")) for x in located for m, n in x["mods"] if here(n)]
    effects += [(x["chain"], s.get("effect")) for x in (doc.map_chains if contract else []) for s, n in x["steps"] if here(n)]
    for rows in (rules, effects):
        rows = [(e, _text(t)) for e, t in rows if _text(t)]
        if not rows:
            continue
        scores = _match(doc, [" ".join([_text(e.get("topic")), *map(_text, e.get("keywords") or []), t]) for e, t in rows],
                        question, sel or {})
        k = max(range(len(rows)), key=lambda k: (scores[k], -k))
        if scores[k] > 0 or ":" in base:                      # a whole file has many entries: only one that fits
            return mp.md_inline(rows[k][1])
    words = _first_sentence(doc, i)
    return f"“{mp.md_inline(words)}”" if words else ""


RELATION = {"change": "Changes", "override": "Changes", "condition": "Adds a condition to", "exception": "Exception to",
            "position": "Responds to", "remedy": "Remedy for", "fact": "Bears on", "definition": "Defines words in"}


def _cell(text: str) -> str:
    return mp._md(text).replace("[", "\\[").replace("]", "\\]")


def render(doc, chains: list[dict]) -> list[str]:
    """The provisions that govern the question: for each chain a summary table, then every provision under the
    same number with the one it acts on, its quote and where it is. The order and the summaries are the map's;
    the quotes are the documents' own words. "#provision=n" links are followed by the app (LegalMarkdown.tsx)."""
    if not chains:
        return []
    out = ["## Governing Provisions", ""]
    said: set[str] = set()
    for c in chains:
        steps = c["steps"]
        labels = [_label(doc, s) for s in steps]
        status = [f" `{s['status']}`" if s.get("status") else "" for s in steps]
        out += [f"### {steps[0]['topic'] or _name(doc, steps[0])}", "",
                "| # | Provision | Effect |", "|---|---|---|"]
        out += [f"| {n} | [**{_cell(name)}**](#provision={n}){st} | {_cell(s['note'])} |"
                for n, (s, name, st) in enumerate(zip(steps, labels, status), 1)] + [""]
        for n, (s, name, st) in enumerate(zip(steps, labels, status), 1):
            out += [f"#### {n}. {name}{st}", ""]
            of = s.get("of", n - 1)                           # joined pairs: each step acts on the one before
            if of:
                how = RELATION.get(s["kind"], "Applies to")
                if s.get("law") and s["kind"] not in ("remedy", "exception", "definition"):
                    how = "Applies to"
                out += [f"*{how} [{of}. {_cell(labels[of - 1])}](#provision={of})*", ""]
            quotes = _words(doc, s)
            for q in quotes:
                out += ["*Quoted above.*" if q in said else mp.quote_block(q), "", mp.cite(doc, s["node"], q), ""]
            if not quotes:
                out += ["*Exact wording not found here. Open the section to check it.*", "", mp.cite(doc, s["node"]), ""]
            said.update(quotes)
            shown = " ".join(" ".join(q.split()) for q in quotes)
            text = rb.clean_law(mp.whole_text(doc, s["node"])) if s.get("exceptions") else ""
            for e in s.get("exceptions") or []:
                if e["quote"] and mp.verify_exact(text, e["quote"]):
                    out += [f"Exception: {e['note']}", ""]
                    if e["quote"] not in shown:
                        words = rb.law_passage(text, e["quote"])
                        out += [mp.quote_block(words), "", mp.cite(doc, s["node"], words), ""]
    return out
