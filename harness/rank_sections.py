#!/usr/bin/env python3
"""Rank a document's sections for a question with arithmetic only: no language model.

Three signals, each scaled to 0..1 and added up with fixed weights:
  text      BM25 over short passages: how strongly a section's own words match the question's
  concepts  Savant's vocabulary for the document (legal term <-> everyday wording), so a question that says
            "deposit" reaches sections that say "security"; also widens the text search at a lower weight
  map       Savant's map entries: a rule whose topic matches lifts the rule and everything that modifies it
An optional fourth signal, `meaning`, takes passage similarities from an embedding model (see embed.py).

Every ranked section carries its reasons, so a reader can see why it is there."""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

import run_branches as rb

PASSAGE_CHARS = 1100
K1, B = 1.2, 0.6
CONCEPTS_USED = 8            # best-matching concepts that count for a question
ENTRIES_USED = 12            # best-matching map entries
EXPANSION = 0.25             # weight of a synonym next to the question's own word
MODIFIER_SHARE = 0.8         # what a linked section inherits from the entry that links it
WEIGHTS = {"text": 1.0, "concepts": 0.25, "map": 0.7, "meaning": 1.0}
LINK_FROM = 15               # the best sections pass part of their score along Savant's links and citations
LINK_SHARE = 0.3
CITE_SHARE = 0.3
_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)*")
_FILLER = {"act", "law", "section", "question", "does", "can", "must", "may", "shall", "please", "list", "under",
           "provision", "complete", "give", "find", "relevant", "say", "about", "whether", "there", "right"}


def words(text: str) -> list[str]:
    return [rb.stem(w) for w in _WORD.findall(text.lower()) if w not in rb.STOP and len(w) > 1]


def passages_of(text: str, limit: int = PASSAGE_CHARS) -> list[tuple[int, int]]:
    """Offsets of pieces of about `limit` characters, cut at a line end or sentence end."""
    out, a = [], 0
    while a < len(text):
        b = min(len(text), a + limit)
        if b < len(text):
            cut = max(text.rfind("\n", a + limit // 2, b), text.rfind(". ", a + limit // 2, b) + 1)
            b = cut if cut > a else b
        if text[a:b].strip():
            out.append((a, b))
        a = max(b, a + 1)
    return out


class _Bm25:
    def __init__(self, rows: list[list[str]]):
        self.post: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self.size = [len(r) for r in rows]
        self.mean = sum(self.size) / max(1, len(rows))
        for k, r in enumerate(rows):
            for t, n in Counter(r).items():
                self.post[t].append((k, n))

    def idf(self, t: str) -> float:
        n, df = len(self.size), len(self.post.get(t, ()))
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def scores(self, query: dict[str, float]) -> dict[int, float]:
        out: dict[int, float] = defaultdict(float)
        for t, w in query.items():
            if t not in self.post:
                continue
            idf = self.idf(t)
            for k, n in self.post[t]:
                out[k] += w * idf * n * (K1 + 1) / (n + K1 * (1 - B + B * self.size[k] / self.mean))
        return out


class Ranker:
    """Built once per document (a few seconds for a million-word act), then answers in milliseconds."""

    def __init__(self, doc: "rb.Doc", entries: list | None = None):
        self.doc = doc
        self.passages: list[tuple[int, int, int]] = []        # node, start, end (offsets in doc.text)
        for i, n in enumerate(doc.nodes):
            if doc.canonical(i) != i:                          # a contents list repeats the headings
                continue
            a0 = n["chars"][0]
            self.passages += [(i, a0 + a, a0 + b) for a, b in passages_of(doc.node_text(i))]
        labels = [words(n.get("label", "")) for n in doc.nodes]
        self.text = _Bm25([words(doc.text[a:b]) + labels[i] for i, a, b in self.passages])
        self.concepts = _Bm25([words(" ".join([c["label"], *c.get("search_words", []), *c.get("variants", [])]))
                               for c in doc.concepts])
        self.located = self._locate(entries)
        self.entries = _Bm25([words(self._entry_text(x["entry"])) for x in self.located])

    @staticmethod
    def _entry_text(e: dict) -> str:
        rule = e.get("rule") or {}
        return " ".join([str(e.get("topic") or "")] * 2 + [str(k) for k in e.get("keywords") or []] +
                        [str(rule.get("summary") or "")] + [str(m.get("effect") or "") for m in e.get("modifiers") or []
                                                           if isinstance(m, dict)])

    def _locate(self, entries: list | None) -> list[dict]:
        if getattr(self.doc, "located", None):
            return self.doc.located
        out = []
        for e in entries or []:
            if not isinstance(e, dict):
                continue
            rule = e.get("rule") or {}

            def place(x):
                hit = self.doc.resolver.resolve(str(x.get("ref", "")), quote=x.get("quote"))
                return hit[0] if hit else None
            out.append({"entry": e, "node": place(rule),
                        "mods": [(m, place(m)) for m in e.get("modifiers") or [] if isinstance(m, dict)]})
        return out

    # ---------------------------------------------------------------- one question
    def query(self, question: str) -> dict[str, float]:
        q = {t: 1.0 for t in words(question) if t not in _FILLER and not re.fullmatch(r"\d{1,3}", t)}
        law = getattr(self.doc.resolver, "laws", None) or {}
        for t in words(" ".join(law.values())):                # "Labor Code" names the law, not the rule
            if t in q:
                q[t] = 0.2
        return q

    def rank(self, question: str, weights: dict | None = None, meaning: dict[int, float] | None = None) -> list[dict]:
        """[{node, score, parts, passage, why}] best first. `meaning` is passage index -> similarity (0..1)."""
        w = {**WEIGHTS, **(weights or {})}
        q = self.query(question)
        reasons: dict[int, list[str]] = defaultdict(list)

        concept: dict[int, float] = defaultdict(float)
        wide = dict(q)
        best = sorted(self.concepts.scores(q).items(), key=lambda kv: (-kv[1], kv[0]))[:CONCEPTS_USED]
        for ci, s in best:
            c = self.doc.concepts[ci]
            s /= best[0][1]
            rare = 1 / math.log2(2 + len(c["nodes"]))
            for i, _ in c["nodes"]:
                concept[self.doc.canonical(int(i))] += s * rare
                reasons[self.doc.canonical(int(i))].append(f"topic: {c['label']}")
            for t in words(" ".join(c.get("variants", []))):
                wide.setdefault(t, EXPANSION * s)

        linked: dict[int, float] = defaultdict(float)
        found = sorted(self.entries.scores(q).items(), key=lambda kv: (-kv[1], kv[0]))[:ENTRIES_USED]
        for k, s in found:
            x, s = self.located[k], s / found[0][1]
            topic = str(x["entry"].get("topic") or "")
            for n, share in [(x["node"], 1.0)] + [(n, MODIFIER_SHARE) for _, n in x["mods"]]:
                if n is not None:
                    n = self.doc.canonical(n)
                    linked[n] = max(linked[n], s * share)
                    reasons[n].append(f"Savant's map: {topic}")

        text: dict[int, float] = {}
        where: dict[int, int] = {}
        for k, s in self.text.scores(wide).items():
            i = self.passages[k][0]
            if s > text.get(i, 0):
                text[i], where[i] = s, k
        sense: dict[int, float] = {}
        for k, s in (meaning or {}).items():
            i = self.passages[k][0]
            if s > sense.get(i, -1):
                sense[i] = s
                if i not in where or w["meaning"] >= w["text"]:
                    where[i] = k
        parts = {"text": text, "concepts": concept, "map": linked, "meaning": sense}
        top = {name: max(v.values(), default=0) or 1 for name, v in parts.items()}
        nodes = set().union(*parts.values())
        out = []
        for i in nodes:
            got = {name: v.get(i, 0) / top[name] for name, v in parts.items()}
            out.append({"node": i, "score": sum(w[n] * v for n, v in got.items()), "parts": got,
                        "passage": self.passages[where[i]][1:] if i in where else tuple(self.doc.nodes[i]["chars"]),
                        "why": list(dict.fromkeys(reasons.get(i, [])))[:2]})
        out.sort(key=lambda r: (-r["score"], r["node"]))
        return self._follow(question, out, w)

    def research(self, question: str, weights: dict | None = None, meaning: dict[int, float] | None = None) -> list[dict]:
        """The order a reader should see: law that Savant linked to the clauses in question, the definitions
        and rules that go with it, then everything else by score. A matter's links carry more than its
        wording does: the law that voids a clause rarely shares the question's words."""
        import memo_pipeline as mp
        extra = " ".join(mp.paired_terms(self.doc, question)) if getattr(self.doc.resolver, "laws", None) else ""
        ranked = self.rank(f"{question} {extra}", weights, meaning)
        if not getattr(self.doc, "located", None):
            return ranked
        # The best map topics stand in for the search terms a language model used to propose.
        chain = mp.map_chain(self.doc, question, {"search": [extra] if extra else []})
        rows = {r["node"]: r for r in ranked}
        first = []
        for kind in ("laws", "wide"):
            for x in chain[kind]:
                r = dict(rows.get(x["node"]) or {"node": x["node"], "score": 0.0, "parts": {}, "passage":
                                                 tuple(self.doc.nodes[x["node"]]["chars"])})
                via = self.doc.nodes[x["via"]]["key"] if x.get("via") is not None else "the question's topic"
                r["why"] = [f"Savant's chain from {via}" if kind == "laws" else f"goes with {via}"]
                first.append(r)
        seen = {r["node"] for r in first}
        return first + [r for r in ranked if r["node"] not in seen]

    def _follow(self, question: str, ranked: list[dict], w: dict) -> list[dict]:
        """Sections the question names go first; the best sections lift what they are linked to."""
        import memo_pipeline as mp                              # it imports this module's callers
        rows = {r["node"]: r for r in ranked}

        def row(i: int) -> dict:
            return rows.setdefault(i, {"node": i, "score": 0.0, "parts": {}, "why": [],
                                       "passage": tuple(self.doc.nodes[i]["chars"])})
        lift: dict[int, tuple[float, str]] = {}
        for r in ranked[:LINK_FROM]:
            n = self.doc.nodes[r["node"]]
            for kind, share in (("links", w.get("links", LINK_SHARE)), ("cites", w.get("cites", CITE_SHARE)),
                                ("cited_by", w.get("cites", CITE_SHARE))):
                near = {self.doc.canonical(j) for j in n.get(kind) or []} - {r["node"]}
                if len(near) > 12:                               # a hub cited everywhere says little
                    share *= 12 / len(near)
                for j in near:
                    s = share * r["score"]
                    if s > lift.get(j, (0, ""))[0]:
                        lift[j] = (s, f"{'linked by Savant to' if kind == 'links' else 'cited with'} {n['key']}")
        for j, (s, why) in lift.items():
            r = row(j)
            r["score"] += s
            r["why"] = (r["why"] + [why])[:3]
        for j in dict.fromkeys(mp.references_in(self.doc, question, None)):
            r = row(self.doc.canonical(j))
            r["score"] += 10
            r["why"] = ["named in the question"] + r["why"][:2]
        return sorted(rows.values(), key=lambda r: (-r["score"], r["node"]))
