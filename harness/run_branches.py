#!/usr/bin/env python3
"""Answer questions with a small local model, driven by Python over the reference-only index.

The model never steers the search loop. Per question the script:
  1. SELECT   shows the model a shortlist of concept labels (no law text) and asks which to follow,
              plus extra search wordings.
  2. EXPAND   turns concepts and wordings into sections by exact text search (index), ranks them,
              and adds each top section's Savant override links and citing sections.
  3. EXTRACT  packs sections into fresh-context chunks (about 60% of the context window) and asks
              for notes with verbatim quotes and line references; quotes are checked against the
              text. References the notes mention are queued and read too (to depth 2).
  4. REDUCE   if the notes outgrow the context budget, merges them in batches until they fit.
  5. ANSWER   writes the answer from the verified notes and the document's global rules.

Usage: python harness/run_branches.py --questions eval/local_questions.json --models qwen3:8b
           [--only ID,...] [--num-ctx 16384] [--max-read-chars 300000] [--max-seconds 1500]
"""

from __future__ import annotations

import bisect
import argparse
import hashlib
import inspect
import json
import math
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_index as bi  # noqa: E402
import build_map as bm  # noqa: E402
import run_local as rl  # noqa: E402

CHARS_PER_TOKEN = 3.2          # conservative for legal text
CHUNK_SHARE = 0.60             # share of the context window given to excerpts in one call
OUTPUT_SCALE_MAX = 4.0        # output limits grow with the context, up to this factor
NOTES_SHARE = 0.45             # notes must fit in this share before the final answer
LAW_SHARE = 0.36               # verbatim law sheet share in "law" mode (decisions are added later)
SHORTLIST = 40                 # concepts shown to the model
MAX_FOLLOW_DEPTH = 2
STOP = rl.STOP_WORDS | {"we", "our", "us", "you", "your", "i", "my", "they", "their", "he", "she",
                        "her", "his", "need", "want", "like", "would", "get", "got", "say", "says"}


# ------------------------------------------------------------------ small helpers

def stem(word: str) -> str:
    for suffix in ("ings", "ing", "ies", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def tokens(text: str) -> set[str]:
    return {stem(w) for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOP and len(w) > 1}


def stem_pattern(word: str) -> re.Pattern:
    """Match a word and its inflections by a stem prefix (blocks/blocking/blocked for block)."""
    w = word.lower()
    root = stem(w)
    if len(root) > 5 and root.endswith("e"):
        root = root[:-1]
    return re.compile(rf"(?<![A-Za-z]){re.escape(root)}[a-z]{{0,6}}(?![A-Za-z])", re.I)


def _near(sorted_positions: list[int], pos: int, window: int) -> bool:
    k = bi.bisect.bisect_left(sorted_positions, pos - window)
    return k < len(sorted_positions) and sorted_positions[k] <= pos + window


def strip_json(text: str) -> dict:
    text = rl.strip_think(text or "")
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    try:
        return bm.extract_json_object(text)
    except ValueError:
        return {}


_GROUP_HEADING = re.compile(r"^(DIVISION|Chapter|CHAPTER|Part|PART|Subpart|SUBPART)\s+([0-9A-Z][0-9A-Z.]*)\s*[—–-]+\s*(.+)$", re.M)
_CONTINUES = re.compile(r"(,|-|\b(AND|OF|THE|FOR|AS|TO|IN|and|of|the|for|as|to|in))\s*$")


def group_titles(text: str) -> dict[tuple[str, str], str]:
    """First heading for each division/chapter/part/subpart id, with a wrapped second line joined."""
    titles: dict[tuple[str, str], str] = {}
    for m in _GROUP_HEADING.finditer(text):
        key = (m.group(1).lower(), m.group(2).rstrip("."))
        if key in titles:
            continue
        title = m.group(3).strip()
        nxt = text[m.end():m.end() + 200].lstrip("\n").split("\n", 1)[0].strip()
        all_caps_wrap = (title.isupper() and nxt.isupper() and len(nxt) < 60
                         and not re.match(r"(DIVISION|TITLE|SEC\.|PART|CHAPTER|H\. ?R\.)", nxt))
        if _CONTINUES.search(title) or all_caps_wrap:
            if nxt and len(nxt) < 90:
                title = (title[:-1] if title.endswith("-") else title + " ") + nxt
        title = re.sub(r"\s*\.{3,}.*$|\s+\d+$", "", title)      # contents dot leaders / page numbers
        if title.isupper():
            title = title.title()
        titles[key] = title[:90]
    return titles


_DEFINITION_PATTERNS = [
    re.compile(r"(?m)^([A-Za-z][A-Za-z0-9 \-’'/]{2,60}?)(?::| means\b| has the (?:same )?meaning\b| includes\b)"),
    re.compile(r"[Tt]he terms? (?:[“\"]|‘‘)([^”\"’]{2,60})(?:[”\"]|’’) (?:means|has the meaning|includes)"),
    re.compile(r"(?m)^([A-Z][A-Za-z0-9 \-’'/,()]{2,70})\n\s*(?:means|has the meaning|includes)\b"),
]
_BAD_EDGE = re.compile(r"^(means|includes|that|or|and|of|in|for|to|as|when)\b|\b(that|or|and|of|the|a|an|to|in|for|by|any)$|"
                       r"\b(means|used|this|these|editorial|which|be|is|are|from|who|herself|himself|if|any|what|it)\b|’|- ")


DEFINITION_SECTION = re.compile(r"definition|dictionary|interpretation|meaning of", re.I)
NOT_A_TERM = re.compile(r"\b(apply|applies|following|if|is|are|was|were|be|must|may|shall|will)\b")


def find_definitions(text: str, starts: list[int], labels: list[str] | None = None) -> dict[str, list[tuple[int, int]]]:
    """Defined term (lower case) -> [(node index, char offset of the definition)]. Only terms of
    two or more words, so ordinary words are never treated as defined terms."""
    import bisect
    out: dict[str, list[tuple[int, int]]] = {}
    for pat in _DEFINITION_PATTERNS:
        for m in pat.finditer(text):
            term = " ".join(m.group(1).lower().split())
            if (len(term.split()) < 2 or len(term) > 60 or term.startswith(("the ", "this ", "a ", "an "))
                    or _BAD_EDGE.search(term)):
                continue
            node = max(0, bisect.bisect_right(starts, m.start()) - 1)
            if m.group(0).rstrip().endswith(":") and (
                    not (labels and DEFINITION_SECTION.search(labels[node]))
                    or NOT_A_TERM.search(term)):
                continue
            out.setdefault(term, []).append((node, m.start()))
    return out


class MatterCorrupt(Exception):
    """A matter's frozen corpus or index does not match: it must be mapped again."""


class Doc:
    """One document: text, index, resolver and global-rule one-liners."""

    def __init__(self, doc_id: str, index_tag: str = ""):
        text = (bi.EXTRACT_DIR / f"{doc_id}.txt").read_text(encoding="utf-8")
        name = f"{doc_id}.index-{index_tag}.json" if index_tag else f"{doc_id}.index.json"
        index = json.loads((bi.MAPS_DIR / name).read_text(encoding="utf-8"))
        v1 = json.loads((bi.MAPS_DIR / f"{doc_id}.json").read_text(encoding="utf-8"))
        self._populate(doc_id, text, index, v1, ruleset=doc_id, title=v1.get("title", doc_id))

    def _populate(self, doc_id: str, text: str, index: dict, v1: dict, ruleset: str, title: str,
                  file_names: dict[str, str] | None = None) -> None:
        self.id = doc_id
        self.ruleset = ruleset
        self.file_names = file_names or {}
        self.text = text
        self.index = index
        self.nodes = self.index["nodes"]
        self.starts = [n["chars"][0] for n in self.nodes]
        self.resolver = bi.Resolver(ruleset, self.nodes, text if ruleset == "contract" else None)
        self.concepts = [c for c in self.index["concepts"] if c["nodes"]]
        self._concept_tokens = [tokens(c["label"] + " " + " ".join(c["search_words"])) for c in self.concepts]
        self.global_lines = [f"- {r.get('ref', '')}: {r.get('rule', '')}"
                             for r in v1.get("global_rules") or [] if isinstance(r, dict)]
        self.located = bi.locate_entries(self.resolver, v1.get("entries")) if ruleset == "contract" else []
        self.map_chains = bi.locate_chains(self.resolver, v1.get("chains")) if ruleset == "contract" else []
        self.open_facts = [f for f in v1.get("open_facts") or [] if isinstance(f, dict) and f.get("question")]
        self.title = title
        self.map_hash: str | None = None
        self.line_starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.files = self._file_lines()
        self.group_titles = group_titles(self.text)
        self.definitions = find_definitions(self.text, self.starts, [n.get("label", "") for n in self.nodes])

    @classmethod
    def from_matter(cls, folder: Path, title: str, map_hash: str | None = None) -> "Doc":
        """A mapped client matter, from the corpus frozen when Savant mapped it. Raises MatterCorrupt."""
        try:
            data = (folder / "corpus.txt").read_bytes()
            manifest = json.loads((folder / "corpus.json").read_text(encoding="utf-8"))
            index = json.loads((folder / "map.index.json").read_text(encoding="utf-8"))
            v1 = json.loads((folder / "map.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise MatterCorrupt(f"matter files unreadable: {type(exc).__name__}") from None
        if hashlib.sha256(data).hexdigest() != manifest.get("sha256"):
            raise MatterCorrupt("corpus.txt does not match its recorded hash")
        if map_hash is not None and manifest.get("map_hash") != map_hash:
            raise MatterCorrupt("corpus.json belongs to another map")
        text = data.decode("utf-8")
        n = len(text)
        for node in index.get("nodes") or []:
            a, b = node.get("chars") or (None, None)
            if not (isinstance(a, int) and isinstance(b, int) and 0 <= a <= b <= n + 1 and a <= n):
                raise MatterCorrupt("an index node points outside the matter text")
        names = {str(i): f.get("name", "") for i, f in enumerate(manifest.get("files") or [], 1)}
        doc = cls.__new__(cls)
        doc._populate(folder.name, text, index, v1, ruleset="contract", title=title, file_names=names)
        doc.map_hash = manifest.get("map_hash")
        return doc

    def _file_lines(self) -> dict[str, tuple[int, int]]:
        """The first and last line of each file's own text, as lines of the whole text: {"3": (120, 480)} in a
        client matter, {"": (1, n)} in a public document. The header lines between a matter's files
        (matters.join_corpus) and the blank line before each belong to no file."""
        n = len(self.line_starts)
        if self.ruleset == "contract":
            heads = [(x["key"][1:], x["lines"][0]) for x in self.nodes if x.get("lines") and re.fullmatch(r"D\d+", x["key"])]
            spans = {d: (a + 1, (heads[k + 1][1] if k + 1 < len(heads) else n + 1) - 1) for k, (d, a) in enumerate(heads)}
        else:
            spans = {"": (1, n)}
        return {d: (a, self._last_filled(a, b)) for d, (a, b) in spans.items()}

    def _last_filled(self, a: int, b: int) -> int:
        while b > a and not self.line(b).strip():
            b -= 1
        return b

    def line(self, n: int) -> str:
        """Line n (from 1) of the whole text, as stored, without its newline."""
        end = self.line_starts[n] - 1 if n < len(self.line_starts) else len(self.text)
        return self.text[self.line_starts[n - 1]:end]

    def line_at(self, char: int) -> int:
        return bisect.bisect_right(self.line_starts, char)

    def file_of(self, i: int) -> str:
        """The key in `files` of the file a section is in."""
        d = str((self.nodes[i].get("ctx") or {}).get("doc") or "") if self.ruleset == "contract" else ""
        return d if d in self.files else ""

    def where(self, i: int) -> str:
        """Plain location of a section, with the names of its division/chapter/part (or, in a client
        matter, the file it is in and the schedule it belongs to)."""
        ctx = self.nodes[i].get("ctx") or {}
        if getattr(self, "ruleset", self.id) == "contract":
            parts = []
            d = str(ctx.get("doc") or "")
            if d:
                parts.append(getattr(self, "file_names", {}).get(d) or f"Document {d}")
            scope = str(ctx.get("scope") or "")
            if scope:
                parts.append(scope.split(":", 1)[-1])
            return " › ".join(parts)
        parts = []
        for kind, value in ctx.items():
            if not value or kind == "title":
                continue
            name = self.group_titles.get((kind.lower(), str(value)))
            parts.append(f"{kind.capitalize()} {value}" + (f": {name}" if name else ""))
        return " › ".join(parts)

    def canonical(self, i: int) -> int:
        """A contents-list copy of a section resolves to the section body."""
        key = self.nodes[i]["key"]
        if "~" in key:
            return i
        j = self.resolver.by_key.get(key)
        return j if j is not None else i

    def node_text(self, i: int) -> str:
        a, b = self.nodes[i]["chars"]
        return self.text[a:b]

    def node_size(self, i: int) -> int:
        snip = getattr(self, "snippets", {}).get(i)
        if snip is not None:
            return len(snip)
        a, b = self.nodes[i]["chars"]
        return b - a

    def read_text(self, i: int) -> str:
        """What the reader sees: the concordance excerpts for a section if any, else the section."""
        snip = getattr(self, "snippets", {}).get(i)
        return snip if snip is not None else self.node_text(i)

    def ref_header(self, i: int) -> str:
        n = self.nodes[i]
        ctx = ", ".join(f"{k} {v}" for k, v in (n.get("ctx") or {}).items() if v)
        page = f" | p. {n['pages'][0]}" if n.get("pages") else ""
        return f"[ref {n['key']} | lines {n['lines'][0]}-{n['lines'][1]}{page} | {ctx}]"

    def search(self, phrase: str, window: int = 250, positions: dict | None = None) -> dict[int, int]:
        """Sections where the wording occurs: the exact phrase, or all of its content words (stemmed)
        within `window` characters of each other ("block pornography" finds "blocks the viewing ...
        of pornography")."""
        counts: dict[int, int] = {}

        def hit(pos: int) -> None:
            i = bi.bisect.bisect_right(self.starts, pos) - 1
            counts[i] = counts.get(i, 0) + 1
            if positions is not None:
                positions.setdefault(i, []).append(pos)

        acronym = phrase.isupper() and len(phrase) <= 8
        pattern = bi._variant_pattern(phrase, acronym=acronym)
        if pattern is not None:
            for m in pattern.finditer(self.text):
                hit(m.start())
        if acronym:
            return counts
        words = [w for w in re.findall(r"[A-Za-z0-9]+", phrase) if w.lower() not in STOP and len(w) > 2]
        if len(words) < 2:
            if words and not counts:
                for m in stem_pattern(words[0]).finditer(self.text):
                    hit(m.start())
            return counts
        words = words[:5]
        cache = {w: [m.start() for m in stem_pattern(w).finditer(self.text)] for w in words}

        def near_all(group: list[str]) -> None:
            positions = [cache[w] for w in group]
            if any(not ps for ps in positions):
                return
            order = sorted(range(len(positions)), key=lambda k: len(positions[k]))
            anchor, others = positions[order[0]], [positions[k] for k in order[1:]]
            for pos in anchor:
                if all(_near(ps, pos, window) for ps in others):
                    hit(pos)

        near_all(words)
        if len(counts) < 3 and len(words) >= 3:      # relax: allow one word to be missing
            for k in range(len(words)):
                near_all(words[:k] + words[k + 1:])
        return counts

    def shortlist(self, question: str, k: int = SHORTLIST) -> list[int]:
        """Concepts sharing the question's rarest words first (idf over concept vocabularies)."""
        if not hasattr(self, "_df"):
            self._df: dict[str, int] = {}
            for ct in self._concept_tokens:
                for t in ct:
                    self._df[t] = self._df.get(t, 0) + 1
        n = max(1, len(self._concept_tokens))
        q = tokens(question)
        scored = []
        for ci, ct in enumerate(self._concept_tokens):
            shared = q & ct
            if shared:
                score = (sum(math.log((1 + n) / (1 + self._df.get(t, 0))) for t in shared)
                         / math.sqrt(max(3, len(ct))))      # precision: long labels do not win by length
                scored.append((-score, len(self.concepts[ci]["nodes"]), ci))
        scored.sort()
        return [ci for _, _, ci in scored[:k]]


# ------------------------------------------------------------------ model calls

class Model:
    def __init__(self, name: str, host: str, num_ctx: int, chat_fn=rl.ollama_chat, show_fn=None):
        self.name, self.host, self.chat_fn = name, host, chat_fn
        info: dict = {}
        if show_fn is not None:
            try:
                info = show_fn(host, name) or {}
            except Exception as exc:  # noqa: BLE001 - fall back to defaults
                print(f"{name}: /api/show failed ({exc})", flush=True)
        limit = None
        for key, value in (info.get("model_info") or {}).items():
            if key.endswith(".context_length"):
                limit = int(value)
        self.num_ctx = min(num_ctx, limit) if limit else num_ctx
        self.thinking = "thinking" in (info.get("capabilities") or [])
        self.calls = 0
        self.prompt_tokens = 0
        self.output_tokens = 0
        self.trace_path: Path | None = None   # if set, every call is appended here as one JSON line

    def out(self, base: int) -> int:
        """Output limit for a step: `base` was sized for an 8k context. A larger context also carries
        larger inputs (more sections per extraction, longer law sheets), so the room to write grows with it,
        up to 4x, and still leaves most of the window for the input."""
        return int(base * max(1.0, min(OUTPUT_SCALE_MAX, self.num_ctx / 8192)))

    def chat(self, system: str, user: str, json_mode: bool, max_tokens: int, think: bool = False,
             timeout: float = 1800, temperature: float = 0.0) -> str:
        payload: dict[str, Any] = {
            "model": self.name,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "options": {"num_ctx": self.num_ctx, "temperature": temperature, "num_predict": max_tokens},
        }
        if json_mode:
            payload["format"] = "json"
        if self.thinking:
            payload["think"] = bool(think)
        response = self.chat_fn(self.host, payload, timeout=timeout)
        self.calls += 1
        self.prompt_tokens += int(response.get("prompt_eval_count") or 0)
        self.output_tokens += int(response.get("eval_count") or 0)
        message = response.get("message") or {}
        content = message.get("content") or ""
        if self.trace_path is not None:
            self._trace(system, user, payload, response, message, content)
        return content

    def _trace(self, system: str, user: str, payload: dict, response: dict, message: dict, content: str) -> None:
        """Keep the whole exchange, so a wrong answer can be traced to the step that lost the law."""
        step = next((f.function for f in inspect.stack()[2:6] if f.function != "chat"), "?")
        row = {"call": self.calls, "step": step, "think": payload.get("think"),
               "temperature": payload["options"]["temperature"], "max_tokens": payload["options"]["num_predict"],
               "prompt_tokens": response.get("prompt_eval_count"), "output_tokens": response.get("eval_count"),
               "done_reason": response.get("done_reason"),
               "hit_limit": response.get("done_reason") == "length",
               "system": system, "user": user, "thinking": message.get("thinking") or "", "content": content}
        try:
            with open(self.trace_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError as exc:
            print(f"  (trace not written: {exc})", flush=True)


# ------------------------------------------------------------------ the pipeline

def select(model: Model, doc: Doc, question: str) -> dict:
    ids = doc.shortlist(question)
    lines = []
    for n, ci in enumerate(ids):
        c = doc.concepts[ci]
        lines.append(f"{n}: {c['label']} — {len(c['nodes'])} sections — wordings: "
                     f"{'; '.join(c['variants'][:4])}")
    contract = getattr(doc, "ruleset", doc.id) == "contract"
    if contract:
        system = (f"You plan research in {doc.title}, a client matter. You see only an index of concepts, "
                  "not the documents. Pick what must be read to answer the question completely, including "
                  "sections of the matter's documents that could create exceptions, extend or narrow scope, "
                  "or change dates, amounts and thresholds.")
    else:
        system = (f"You plan research in {doc.title}. You see only an index of concepts, not the law. "
                  "Pick what must be read to answer the question completely, including provisions that "
                  "could create exceptions, extend or narrow scope, or change dates and thresholds.")
    phrase_source = ("the matter's agreements, letters and laws" if contract and doc.resolver.laws else
                     "a contract or agreement" if contract else "a statute")
    user = (f"Question:\n{question}\n\nConcept index (number: label — how many sections — wordings "
            "used in the document):\n" + ("\n".join(lines) or "(no matching concepts)") +
            "\n\nReturn JSON: {\"concepts\": [up to 8 numbers from the index], "
            f"\"search\": [up to 8 exact words or short phrases {phrase_source} would use for this question, "
            "including formal and abbreviated forms]}")
    raw = model.chat(system, user, json_mode=True, max_tokens=400)
    obj = strip_json(raw)
    chosen = []
    for value in obj.get("concepts") or []:
        try:
            n = int(value)
        except (TypeError, ValueError):
            continue
        if 0 <= n < len(ids) and ids[n] not in chosen:
            chosen.append(ids[n])
    if not chosen:
        chosen = ids[:5]
    search = [str(s).strip() for s in obj.get("search") or [] if isinstance(s, (str, int))]
    search = [s for s in search if 2 < len(s) <= 60][:8]
    return {"concepts": chosen[:8], "search": search, "shortlist": ids, "raw": raw}


def question_keywords(doc: Doc, question: str, k: int = 6) -> list[str]:
    """The question's rarest words that occur in the document (by number of sections containing
    them). Used as search sources by the script, independent of the model's choices."""
    words = sorted({w for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", question) if w.lower() not in STOP},
                   key=str.lower)
    scored = []
    for w in words:
        hits = doc.search(w)
        if hits and len(hits) <= max(3, len(doc.nodes) // 20):
            scored.append((len(hits), w))
    scored.sort()
    return [w for _, w in scored[:k]]


def rank_nodes(doc: Doc, selection: dict) -> tuple[list[int], list[list[int]]]:
    """Score sections by how many distinct, specific sources point at them. A concept and a search
    phrase with the same wording are one source. A term in a section's own heading counts three
    times, and in its chapter/part heading half again, as a lawyer scanning the contents would.
    Returns ranked nodes and the source lists (used for the completeness guarantee)."""
    named: dict[str, dict[int, int]] = {}
    for ci in selection["concepts"]:
        c = doc.concepts[ci]
        key = " ".join(sorted(tokens(c["label"]))) or c["label"].lower()
        src = named.setdefault(key, {})
        for i, n in c["nodes"]:
            src[int(i)] = max(src.get(int(i), 0), int(n))
    for phrase in selection["search"] + selection.get("keywords", []):
        hits = doc.search(phrase)
        if not hits:
            continue
        key = " ".join(sorted(tokens(phrase))) or phrase.lower()
        src = named.setdefault(key, {})
        for i, n in hits.items():
            src[i] = max(src.get(i, 0), n)
    scores: dict[int, float] = {}
    for key, src in named.items():
        if not src:
            continue
        want = set(key.split())
        weight = 1.0 / math.log2(2 + len(src))       # rarer sources count more
        for i, count in src.items():
            node = doc.nodes[i]
            bonus = 1.0
            if want and want <= tokens(node.get("label", "")):
                bonus = 3.0
            elif want and want <= tokens(" ".join(str(v) for v in (node.get("ctx") or {}).values())):
                bonus = 1.5
            scores[i] = scores.get(i, 0.0) + weight * bonus * (1 + 0.25 * math.log2(max(1, count)))
    ranked = sorted(scores, key=lambda i: (-scores[i], i))
    return ranked, [sorted(src) for src in named.values() if src]


def plan_reading(doc: Doc, ranked: list[int], sources: list[list[int]], budget: int,
                 complete_up_to: int = 25) -> list[tuple[int, int, str]]:
    """Reading queue of (node, depth, reason). Every section of a source with at most
    complete_up_to sections is included (the completeness guarantee); then the rest by rank;
    then the top sections' override links and citing sections."""
    queue: list[tuple[int, int, str]] = []
    seen: set[int] = set()
    used = 0

    def add(i: int, depth: int, why: str, force: bool = False) -> None:
        nonlocal used
        if not (0 <= i < len(doc.nodes)):
            return
        i = doc.canonical(i)
        if i in seen:
            return
        size = doc.node_size(i)
        if not force and used + size > budget:
            return
        seen.add(i)
        used += size
        queue.append((i, depth, why))

    # 1. Sections where two or more sources meet (concept intersections) come first, up to a
    #    third of the budget, so a noisy small source cannot crowd out the core provisions.
    hits: dict[int, int] = {}
    for src in sources:
        for i in src:
            hits[i] = hits.get(i, 0) + 1
    full = budget
    budget = int(full * 0.35)
    for i in ranked:
        if hits.get(i, 0) >= 2:
            add(i, 0, "matched by several terms")
    # 1b. Savant's override links from those sections (a silent modifier is the point of the map).
    budget = int(full * 0.45)
    for i, depth, why in list(queue):
        for j in doc.nodes[i].get("links", [])[:6]:
            add(j, 1, f"Savant link from {doc.nodes[i]['key']}")
    # 2. The completeness guarantee: every section of a specific (small) source, up to 80%.
    budget = int(full * 0.80)
    for src in sorted(sources, key=len):
        if len(src) <= complete_up_to:
            for i in sorted(src, key=lambda i: ranked.index(i) if i in ranked else 10**9):
                add(i, 0, "every occurrence of a specific term")
    budget = full
    for i in ranked:
        add(i, 0, "ranked match")
    for i in list(ranked[:10]):
        node = doc.nodes[i]
        for j in node.get("links", [])[:6]:
            add(j, 1, f"Savant link from {node['key']}")
        for j in node.get("cited_by", [])[:4]:
            add(j, 1, f"cites {node['key']}")
        home = (node.get("ctx") or {})
        outside = [j for j in node.get("group_cited_by", [])
                   if (doc.nodes[j].get("ctx") or {}).get("chapter", "") != home.get("chapter", "")
                   or (doc.nodes[j].get("ctx") or {}).get("part", "") != home.get("part", "")]
        for j in outside[:4]:
            add(j, 1, f"cites the chapter or part of {node['key']} from outside it")
    return queue


def pack(doc: Doc, items: list[tuple[int, int, str]], chunk_chars: int) -> list[list[tuple[int, int, str]]]:
    chunks, current, size = [], [], 0
    for item in items:
        s = doc.node_size(item[0]) + 120
        if current and size + s > chunk_chars:
            chunks.append(current)
            current, size = [], 0
        current.append(item)
        size += s
    if current:
        chunks.append(current)
    return chunks


SNAP_MIN_OVERLAP = 0.6
IRRELEVANT = re.compile(r"\b(does not (directly )?(mention|address|specify|relate to|discuss|concern|deal with)|"
                        r"not (directly )?relevant|unrelated|no mention|irrelevant)\b", re.I)


def closest_sentence(text: str, quote: str) -> tuple[float, str] | None:
    """The sentence (or clause) of text sharing most words with quote: (overlap share, sentence)."""
    want = tokens(quote)
    if len(want) < 3:
        return None
    best = None
    for sent in re.split(r"(?<=[.;:])\s+|\n(?=\s*\()", text):
        sent = " ".join(sent.split())
        if len(sent) < 15:
            continue
        overlap = len(want & tokens(sent)) / len(want)
        if best is None or overlap > best[0]:
            best = (overlap, sent[:400])
    return best


def extract(model: Model, doc: Doc, question: str, chunk: list[tuple[int, int, str]],
            carry: str) -> dict:
    excerpts = "\n\n".join(f"{doc.ref_header(i)} {doc.nodes[i]['label']}"
                           + (" (excerpts around the search term)" if i in getattr(doc, "snippets", {}) else "")
                           + f"\n{doc.read_text(i)}" for i, _, _ in chunk)
    system = (f"You are a careful legal researcher reading excerpts of {doc.title}. "
              "Rules that govern the whole document:\n" + "\n".join(doc.global_lines[:12]))
    user = (f"Question:\n{question}\n\n"
            + (f"Notes already taken on the earlier part of a section continued here:\n{carry}\n\n" if carry else "")
            + "Read the excerpts. Record every fact that helps answer the question: rules, exceptions, "
              "overrides, scope limits, definitions, thresholds, dates, and references to other "
              "provisions that may change the answer. Copy quotes exactly, word for word. "
              "Never record that a section is irrelevant or does not mention something: just leave it out. "
              f"Take at most {NOTES_PER_EXCERPT} notes from any one excerpt, choosing the ones that bear most "
              "directly on the question, and read every excerpt before writing: the relevant ones may come last.\n"
              "Return JSON: {\"notes\": [{\"ref\": \"the ref shown in the excerpt header\", "
              "\"quote\": \"exact words, under 40 words\", \"note\": \"why it matters\"}], "
              "\"follow\": [\"other provisions these excerpts mention that should be read\"]}. "
              "If nothing is relevant return {\"notes\": [], \"follow\": []}.\n\nExcerpts:\n" + excerpts)
    raw = model.chat(system, user, json_mode=True, max_tokens=model.out(2000))
    obj = strip_json(raw)
    if not obj.get("notes"):
        # A long answer can be cut off at the output limit; keep every complete note in it.
        salvaged = bm.salvage_array(raw, "notes")
        if salvaged:
            obj = {"notes": salvaged, "follow": obj.get("follow") or []}
    keys = {doc.nodes[i]["key"]: i for i, _, _ in chunk}
    chunk_text = {doc.nodes[i]["key"]: doc.read_text(i) for i, _, _ in chunk}
    notes = []
    for note in obj.get("notes") or []:
        if not isinstance(note, dict):
            continue
        ref = str(note.get("ref", "")).strip()
        ref = ref[4:].strip() if ref.lower().startswith("ref ") else ref
        ref = ref.split("|")[0].strip().strip("[]")
        quote = " ".join(str(note.get("quote", "")).split())
        target = ref if ref in keys else next((k for k in keys if quote and bm.normalize_text(quote)
                                               in bm.normalize_text(chunk_text[k])), None)
        verified = bool(quote and target and bm.normalize_text(quote) in bm.normalize_text(chunk_text[target]))
        snapped = False
        if quote and not verified:
            # A paraphrase: find the real sentence it came from (Python, by word overlap).
            best = None
            for k in ([target] if target else list(keys)):
                hit = closest_sentence(chunk_text[k], quote)
                if hit and (best is None or hit[0] > best[0]):
                    best = (hit[0], hit[1], k)
            if best and best[0] >= SNAP_MIN_OVERLAP:
                quote, target, verified, snapped = best[1], best[2], True, True
        i = keys.get(target) if target else None
        notes.append({
            "ref": target or ref, "lines": doc.nodes[i]["lines"] if i is not None else None,
            "where": doc.where(i) if i is not None else "",
            "quote": quote if verified else "", "unverified_quote": "" if verified else quote,
            "note": " ".join(str(note.get("note", "")).split())[:400], "verified": verified,
            "snapped": snapped,
        })
    notes = [n for n in notes if not IRRELEVANT.search(n["note"]) or OVERRIDE_WORDS.search(n["quote"] or "")]
    follow = [str(f) for f in obj.get("follow") or [] if isinstance(f, (str, int))][:10]
    return {"notes": notes, "follow": follow, "raw_len": len(raw)}


def render_notes(notes: list[dict]) -> str:
    out = []
    for n in notes:
        lines = f" lines {n['lines'][0]}-{n['lines'][1]}" if n.get("lines") else ""
        quote = f' "{n["quote"]}"' if n.get("quote") else ""
        where = f" | {n['where']}" if n.get("where") else ""
        out.append(f"- [{n['ref']}{lines}{where}]{quote} — {n['note']}")
    return "\n".join(out)


OVERRIDE_WORDS = re.compile(r"\b(despite|notwithstanding|does not apply|do not apply|applies to|apply to|"
                            r"only if|unless|except|extends?|instead|as if|subject to|in place of|"
                            r"treated as|deemed|not required|exempt|in force|commence|until|after)\b", re.I)


def prioritise_notes(notes: list[dict], node_rank: dict[str, int], budget_chars: int,
                     per_ref: int = 3) -> list[dict]:
    """Keep the notes most likely to matter, in Python: verified quotes, notes from the
    best-ranked sections, and notes using override language; at most per_ref per section."""
    def score(n: dict) -> float:
        rank = node_rank.get(str(n["ref"]).split("~")[0], 500)
        text = f"{n.get('quote', '')} {n.get('note', '')}"
        return ((3 if n.get("verified") else 0) + (2 if OVERRIDE_WORDS.search(text) else 0)
                + 3.0 / (1 + rank / 10))
    kept, per = [], {}
    # Coverage first: the best note from every section, best-ranked sections first, so a key
    # provision cannot be crowded out by several notes from another section.
    best_per_ref: dict[str, dict] = {}
    for n in sorted(notes, key=score, reverse=True):
        best_per_ref.setdefault(str(n["ref"]).split("~")[0], n)
    firsts = sorted(best_per_ref.values(),
                    key=lambda n: (-(2 if OVERRIDE_WORDS.search(n.get("quote", "") or "") else 0)
                                   + node_rank.get(str(n["ref"]).split("~")[0], 500) / 25.0))
    for n in firsts:
        if len(render_notes(kept + [n])) > budget_chars:
            continue
        per[str(n["ref"]).split("~")[0]] = 1
        kept.append(n)
    taken = {id(n) for n in kept}
    for n in sorted(notes, key=score, reverse=True):
        if id(n) in taken:
            continue
        ref = str(n["ref"]).split("~")[0]
        if per.get(ref, 0) >= per_ref:
            continue
        if len(render_notes(kept + [n])) > budget_chars:
            continue
        per[ref] = per.get(ref, 0) + 1
        kept.append(n)
    order = {id(n): i for i, n in enumerate(notes)}
    return sorted(kept, key=lambda n: order[id(n)])


def reduce_notes(model: Model, question: str, notes: list[dict], budget_chars: int) -> tuple[list[dict], int]:
    """Model-driven merge (kept for larger models; run_question uses prioritise_notes)."""
    rounds = 0
    while len(render_notes(notes)) > budget_chars and rounds < 4:
        rounds += 1
        batches, current = [], []
        for n in notes:
            current.append(n)
            if len(render_notes(current)) > budget_chars // 2:
                batches.append(current)
                current = []
        if current:
            batches.append(current)
        merged: list[dict] = []
        for batch in batches:
            raw = model.chat(
                "You merge research notes. Keep every note that could matter to the question, with its "
                "ref and quote unchanged. Drop duplicates and notes that do not bear on the question.",
                f"Question:\n{question}\n\nNotes:\n{render_notes(batch)}\n\n"
                "Return JSON: {\"keep\": [numbers of the notes to keep, counting from 1 in order]}",
                json_mode=True, max_tokens=600)
            keep = strip_json(raw).get("keep") or []
            picked = []
            for k in keep:
                try:
                    picked.append(batch[int(k) - 1])
                except (TypeError, ValueError, IndexError):
                    continue
            merged.extend(picked or batch[: max(1, len(batch) // 2)])
        if len(merged) >= len(notes):
            merged = merged[: max(1, len(merged) * 2 // 3)]
        notes = merged
    return notes, rounds


def answer(model: Model, doc: Doc, question: str, notes: list[dict]) -> str:
    system = (f"You are a careful lawyer answering from research notes on {doc.title}. {CANONS} "
              "Rules that govern the whole document:\n" + "\n".join(doc.global_lines[:12]))
    user = (f"Question:\n{question}\n\nResearch notes (each with its reference and an exact quote):\n"
            f"{render_notes(notes) or '(no relevant notes were found)'}\n\n"
            "Answer the question from these notes. Apply any note that overrides, extends, narrows "
            "or delays another provision, and any global rule above that changes how a provision "
            f"applies. Cite the refs you rely on, like {example_refs(notes)}. When the question asks for "
            "every instance, list every one the notes show. Say plainly if the notes do not settle a point.")
    text = rl.strip_think(model.chat(system, user, json_mode=False, max_tokens=model.out(2600), think=True,
                                     timeout=1200)).strip()
    if not text and model.thinking:
        # The model spent its whole budget thinking: ask again without thinking.
        text = rl.strip_think(model.chat(system, user, json_mode=False, max_tokens=model.out(1500),
                                         think=False, timeout=1200)).strip()
    return text


# ------------------------------------------------------------------ law-only answering
# The model's own commentary can carry an early misreading into the answer. In "law" mode the
# final calls see only the question and verbatim law, pulled from the document by Python.

_MARKER = re.compile(r"\n\s*(?:\((?:\d+[A-Z]?|[a-z]{1,4}|[A-Z]{1,2})\)|\d+\.\s|[A-Z][A-Z ,]{8,}\n)")
_MARK_DIGIT = re.compile(r"\n\s*\(\d+[A-Z]?\)")
_MARK_LETTER = re.compile(r"\n\s*\([a-z]\)")
_MARK_UPPER = re.compile(r"\n\s*\([A-Z]\)")
PASSAGE_MAX = 1200


def top_marker(text: str) -> re.Pattern:
    """The top-level subdivision style of a section: whichever kind of marker comes first."""
    m = _MARKER.search(text)
    if not m:
        return _MARKER
    head = m.group(0).strip()
    if re.match(r"\(\d", head):
        return _MARK_DIGIT
    if re.match(r"\([a-z]\)", head):
        return _MARK_LETTER
    if re.match(r"\([A-Z]\)", head):
        return _MARK_UPPER
    return _MARKER


_RUNNING_HEADERS = [
    re.compile(r"Authorised Version C\d+C\d+ registered \d\d/\d\d/\d{4}.*?Compilation date: \d\d/\d\d/\d{4}\n", re.S),
    re.compile(r"^\s*H\. ?R\. ?133\s*[—-]\s*\d+\s*$\n?", re.M),
]


def clean_law(text: str) -> str:
    """Remove page running headers so they cannot leak into a quoted passage."""
    for pat in _RUNNING_HEADERS:
        text = pat.sub("\n", text)
    return text


def law_passage(text: str, quote: str) -> str:
    """The subsection or paragraph of text that contains quote, verbatim (capped)."""
    text = clean_law(text)
    norm, index = bm.normalize_with_map(text)
    q = bm.normalize_text(quote)
    pos = norm.find(q) if q else -1
    if pos < 0:
        return quote
    start, end = index[pos], index[min(pos + len(q), len(index)) - 1] + 1
    marker = top_marker(text)
    back = [m.start() for m in marker.finditer(text, max(0, start - PASSAGE_MAX), start + 1)]
    stop = text.rfind(". ", 0, start)
    lo = back[-1] if back else max(stop + 2 if stop >= 0 else 0, start - PASSAGE_MAX // 3)
    fwd = marker.search(text, end, min(len(text), end + PASSAGE_MAX))
    hi = fwd.start() if fwd else min(len(text), (text.find(". ", end) + 1) or len(text),
                                     end + PASSAGE_MAX // 3)
    passage = " ".join(text[lo:hi].split())
    if len(passage) > PASSAGE_MAX:
        mid = passage.find(" ".join(quote.split())[:40])
        mid = max(0, mid - PASSAGE_MAX // 3)
        passage = "..." + passage[mid: mid + PASSAGE_MAX] + "..."
    return passage


def build_law_sheet(doc: Doc, notes: list[dict], budget_chars: int) -> list[dict]:
    """Verbatim passages for the kept notes, grouped by section, overlaps removed. Each entry is
    flagged when its wording can change another rule (Python, not the model, decides that)."""
    by_ref: dict[str, list[str]] = {}
    order: list[str] = []
    key_to_node = {n["key"]: i for i, n in enumerate(doc.nodes)}
    for n in notes:
        if not n.get("verified"):
            continue
        i = key_to_node.get(n["ref"])
        if i is None:
            continue
        passage = law_passage(doc.node_text(i), n["quote"])
        items = by_ref.setdefault(n["ref"], [])
        if n["ref"] not in order:
            order.append(n["ref"])
        if any(passage in p or p in passage for p in items):
            items[:] = [passage if p in passage else p for p in items]
            continue
        items.append(passage)
    # Figures follow: the subsections of each chosen section that state amounts, percentages,
    # dates or counts (the thresholds a rule turns on), even if the model quoted another part.
    for ref in order:
        extra = figure_passages(doc.node_text(key_to_node[ref]), by_ref[ref])
        by_ref[ref].extend(extra[:FIGURE_PASSAGES_PER_SECTION])
    sheet, used = [], 0
    for ref in order:
        i = key_to_node[ref]
        node = doc.nodes[i]
        text = " … ".join(dict.fromkeys(by_ref[ref]))
        entry = {"ref": ref, "heading": node["label"][:90], "lines": node.get("lines"), "where": doc.where(i),
                 "law": text, "flag": bool(OVERRIDE_WORDS.search(text))}
        size = len(text) + 140
        if used + size > budget_chars:
            continue
        used += size
        sheet.append(entry)
    # Definitions follow: defined terms used in the chosen law, with their definitions.
    scale = max(1.0, min(OUTPUT_SCALE_MAX, budget_chars / (8192 * LAW_SHARE * CHARS_PER_TOKEN)))
    for entry in definition_entries(doc, sheet, int(DEFINITIONS_PER_SHEET * scale)):
        size = len(entry["law"]) + 140
        if used + size > budget_chars * 1.15:
            break
        used += size
        sheet.append(entry)
    return sheet


FIGURE = re.compile(r"\$\s?\d|\d+(\.\d+)? ?(per ?cent|percent|%)|\b\d+ or more\b|\b(19|20)\d\d\b|"
                    r"\b\d+ (days|months|years|employees)\b|\bmillion\b|\bbillion\b", re.I)
FIGURE_PASSAGES_PER_SECTION = 2
DEFINITIONS_PER_SHEET = 4
NOTES_PER_EXCERPT = 5


def subsections(text: str) -> list[str]:
    text = clean_law(text)
    cuts = [0] + [m.start() for m in top_marker(text).finditer(text)] + [len(text)]
    return [" ".join(text[a:b].split()) for a, b in zip(cuts, cuts[1:]) if text[a:b].strip()]


def figure_passages(text: str, have: list[str]) -> list[str]:
    """Subsections stating figures that are not already in the chosen passages."""
    out = []
    for sub in subsections(text):
        if len(sub) < 30 or not FIGURE.search(sub):
            continue
        if any(sub[:80] in h or h[:80] in sub for h in have):
            continue
        out.append(sub[:PASSAGE_MAX])
    return out


def definition_entries(doc: Doc, sheet: list[dict], limit: int = DEFINITIONS_PER_SHEET) -> list[dict]:
    """Definitions of defined terms that appear in the law sheet. Terms used in provisions that
    limit or time another (flagged entries) come first; within each group the rarest terms in the
    whole document come first, because a term used everywhere ('financial year') is one the model
    already reads correctly, while a rare one ('second transitional period') is what a rule turns on."""
    text = " ".join(e["law"].lower() for e in sheet)
    flagged = " ".join(e["law"].lower() for e in sheet if e.get("flag"))
    counts = doc.__dict__.setdefault("_term_counts", {})
    lower = None
    found = []
    for term, places in getattr(doc, "definitions", {}).items():
        if term not in text:
            continue
        if term not in counts:
            lower = lower or doc.text.lower()
            counts[term] = lower.count(term)
        line = next((e["lines"][0] for e in sheet if term in e["law"].lower() and e.get("lines")), 0)
        node, offset = min(places, key=lambda p: abs(doc.nodes[p[0]]["lines"][0] - line))
        found.append((term not in flagged, counts[term], -len(term), term, node, offset))
    out = []
    for *_, term, node, offset in sorted(found)[:limit]:
        key = doc.nodes[node]["key"]
        body = clean_law(doc.text[offset: offset + PASSAGE_MAX])
        nxt = re.search(r"\n[a-z][a-z \-’']{2,60}(?: means\b|:)", body[20:])
        body = " ".join((body[: 20 + nxt.start()] if nxt else body).split())
        out.append({"ref": key, "heading": f"Definition of '{term}'", "lines": doc.nodes[node].get("lines"),
                    "where": doc.where(node), "law": body, "flag": False, "definition": True})
    return out


_PREVAILS = re.compile(r"\b(notwithstanding|despite)\b", re.I)
_YIELDS = re.compile(r"\bsubject to\b", re.I)
_CONDITION = re.compile(r"\b(does not apply|do not apply|only if|unless|except|exempt|not required)\b", re.I)
_TIMING = re.compile(r"\b(commence|in force|until|after|before|transitional|financial year(s)? (starting|beginning))\b", re.I)


def override_kind(text: str) -> str:
    """What the provision's own wording says about how it interacts with other rules."""
    if _PREVAILS.search(text):
        return "says it applies NOTWITHSTANDING/DESPITE other provisions: where they conflict, this one wins"
    if _YIELDS.search(text):
        return "says it is SUBJECT TO other provisions: where they conflict, those win"
    if _CONDITION.search(text):
        return "sets a condition, exception or exclusion"
    if _TIMING.search(text):
        return "sets when something starts, stops or applies"
    return "may limit, extend or change another rule"


def example_refs(sheet: list[dict]) -> str:
    refs = [f"[{e['ref'].split('~')[0]}]" for e in sheet[:2]]
    return " or ".join(refs) if refs else "[the ref shown]"


CANONS = ("How to read conflicts: a provision that applies 'notwithstanding' or 'despite' other "
          "provisions prevails over them; one that is 'subject to' another yields to it; a specific "
          "provision prevails over a general one; a transitional or commencement provision controls "
          "when a rule starts to apply.")


def render_law(sheet: list[dict]) -> str:
    out = []
    for n, e in enumerate(sheet, 1):
        lines = f" lines {e['lines'][0]}-{e['lines'][1]}" if e.get("lines") else ""
        flag = f"  ⚑ {override_kind(e['law'])}" if e["flag"] else ""
        where = f" | {e['where']}" if e.get("where") else ""
        out.append(f"L{n} [{e['ref']}{lines}{where}] {e['heading']}{flag}\n\"{e['law']}\"")
    return "\n\n".join(out)


DECIDE_EXAMPLE = """Worked example (an invented law, only to show the method):
Client: "We began selling widgets in 2024 and our turnover is $3m a year. Do we need a dealer licence for the year starting 1 July 2025?"
G1 In this Act, a year is a period of 12 months starting on 1 July.
L1 [s 4] "A seller with annual turnover of $2 million or more must hold a dealer licence."
L2 [s 30]  ⚑ says it applies NOTWITHSTANDING/DESPITE other provisions: where they conflict, this one wins
"Despite section 4, a seller that first sold widgets before 1 March 2025 does not need a dealer licence for a year beginning before 1 July 2026."
Decisions: {"decisions": [
 {"id": "G1", "conditions": [], "applies": "yes", "why": "the client's year starts 1 July 2025", "changes": [], "changed_by": []},
 {"id": "L1", "conditions": [{"condition": "annual turnover of $2 million or more", "fact": "$3m", "met": "yes"}], "applies": "yes", "why": "$3m is at least $2m, so a licence is needed unless something displaces this", "changes": [], "changed_by": ["L2"]},
 {"id": "L2", "conditions": [{"condition": "first sold before 1 March 2025", "fact": "began 2024", "met": "yes"}, {"condition": "year beginning before 1 July 2026", "fact": "year begins 1 July 2025", "met": "yes"}], "applies": "yes", "why": "every condition is met and it applies despite s 4, so no licence is needed for that year", "changes": ["L1"], "changed_by": []}]}
Result: no licence for the year starting 1 July 2025 (L2 displaces L1); L1 applies from the year starting 1 July 2026."""

def _parse_decisions(raw: str) -> list[dict]:
    out = []
    for d in strip_json(raw).get("decisions") or []:
        if not (isinstance(d, dict) and str(d.get("id", "")).upper()[:1] in ("L", "G")):
            continue
        conds = []
        for c in d.get("conditions") or []:
            if isinstance(c, dict):
                conds.append({"condition": " ".join(str(c.get("condition", "")).split())[:160],
                              "fact": " ".join(str(c.get("fact", "")).split())[:120],
                              "met": str(c.get("met", "unclear")).lower()[:8]})
        out.append({"id": str(d["id"]).upper().split()[0], "applies": str(d.get("applies", "unclear")).lower()[:10],
                    "conditions": conds[:6],
                    "why": " ".join(str(d.get("why", "")).split())[:240],
                    "changes": [str(x).upper() for x in d.get("changes") or []][:6],
                    "changed_by": [str(x).upper() for x in d.get("changed_by") or []][:6]})
    return out


def decide(model: Model, doc: Doc, question: str, sheet: list[dict]) -> list[dict]:
    """Fresh context: the question and verbatim law only. For each provision, a checklist of its
    conditions against the client's facts, then a decision."""
    system = f"You are a careful lawyer applying {doc.title} to a client's facts. {CANONS}"
    globals_ = "\n".join(f"G{n} {line.lstrip('- ')}" for n, line in enumerate(doc.global_lines[:12], 1))
    user = (f"{DECIDE_EXAMPLE}\n\nNow the real matter.\nClient's question:\n{question}\n\n"
            f"Rules that govern the whole document:\n{globals_}\n\n"
            f"The law that may matter (verbatim):\n{render_law(sheet)}\n\n"
            "For EACH numbered provision (G and L): list its conditions in its own words, match each "
            "to the client's facts (met yes/no/unclear), then decide whether it applies. Check whether "
            "it displaces, limits, delays or extends another numbered provision (changes) or is "
            "displaced by one (changed_by). If a provision states a rate, cap or threshold, compare or "
            "calculate with the client's numbers in 'why'. Return JSON only, in the same form as the "
            "example: {\"decisions\": [{\"id\": \"L1\", \"conditions\": [{\"condition\": \"...\", \"fact\": \"...\", "
            "\"met\": \"yes\"}], \"applies\": \"yes|no|unclear\", \"why\": \"...\", \"changes\": [], \"changed_by\": []}]}")
    try:
        raw = model.chat(system, user, json_mode=True, max_tokens=model.out(3000), think=True, timeout=1200)
        parsed = _parse_decisions(raw)
        if not parsed and model.thinking:
            parsed = _parse_decisions(model.chat(system, user, json_mode=True, max_tokens=model.out(2600),
                                                 think=False, timeout=1200))
    except Exception as exc:  # noqa: BLE001 - a failed call (e.g. a repetition loop) must not end the run
        print(f"  decide failed: {exc}", flush=True)
        parsed = []
    return parsed


def render_decisions(decisions: list[dict]) -> str:
    out = []
    for d in decisions:
        rel = "".join([f"; changes {', '.join(d['changes'])}" if d["changes"] else "",
                       f"; changed by {', '.join(d['changed_by'])}" if d["changed_by"] else ""])
        conds = "; ".join(f"{c['condition']} → {c['fact']} ({c['met']})" for c in d.get("conditions") or [])
        out.append(f"- {d['id']}: applies {d['applies']} — {d['why']}{rel}"
                   + (f"\n    conditions: {conds}" if conds else ""))
    return "\n".join(out)


# ------------------------------------------------------------------ answer check (Python)

_CITE = re.compile(r"\[([^\]]{1,40})\]")
_MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s*(million|billion|m\b|bn\b)?", re.I)
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s?(?:%|per ?cent|percent)", re.I)


def _money_values(text: str) -> set[float]:
    out = set()
    for m in _MONEY.finditer(text):
        v = float(m.group(1).replace(",", ""))
        unit = (m.group(2) or "").lower()
        v *= 1e9 if unit in ("billion", "bn") else 1e6 if unit in ("million", "m") else 1
        out.add(round(v, 2))
    return out


def check_answer(text: str, question: str, sheet: list[dict], doc: Doc) -> list[str]:
    """Problems Python can see: citations of provisions not in the law given, and dollar amounts
    that neither appear in the law/question nor follow from them by one multiplication or sum."""
    problems = []
    known = {e["ref"].split("~")[0].lower() for e in sheet}
    known |= {f"l{n}" for n in range(1, len(sheet) + 1)} | {f"g{n}" for n in range(1, 13)}
    known_text = " ".join(e["law"] for e in sheet).lower() + " " + " ".join(doc.global_lines).lower()
    bad = []
    for m in _CITE.finditer(text):
        ref = m.group(1).strip().lower()
        base = ref.split("~")[0].split(" lines")[0].split("(")[0].strip()
        if not base or base in known or base in known_text or any(base.startswith(k) for k in known if k):
            continue
        if re.fullmatch(r"[a-z]{0,3}\s?\d[\w.:-]*", base):
            bad.append(m.group(1).strip())
    if bad:
        problems.append("cites provisions that are not in the law provided: " + ", ".join(dict.fromkeys(bad)))
    source = " ".join(e["law"] for e in sheet) + " " + question
    have = _money_values(source)
    rates = {float(m.group(1)) / 100 for m in _PERCENT.finditer(source)}
    derivable = set(have)
    for a in have:
        for r in rates:
            derivable.add(round(a * r, 2))
        for b in have:
            derivable.add(round(a + b, 2))
            derivable.add(round(abs(a - b), 2))
    for n in range(2, 13):          # per-period figures over a year (quarters, months)
        derivable |= {round(a * n, 2) for a in list(derivable)[:200]}
    odd = [v for v in _money_values(text) if v not in derivable]
    if odd:
        problems.append("states dollar amounts that are not in the law or question and do not follow from "
                        "them: " + ", ".join(f"${v:,.0f}" for v in odd[:5]))
    wrong = wrong_percent_sums(text)
    if wrong:
        problems.append("has percentage calculations that do not add up: " + "; ".join(wrong[:3]))
    return problems


_CALC_FRAGMENT = re.compile(r"[^.;\n]+")
_CALC_MARK = re.compile(r"=|×|\*|\bx\b|\btimes\b|(?:%|per ?cent|percent)\s*of\s*\$", re.I)


def wrong_percent_sums(text: str) -> list[str]:
    """Worked calculations like '70% of $10,000 = $5,000': within one clause that shows a
    calculation, one percentage and two or more dollar amounts, some pair must agree (b = a x p)."""
    out = []
    for frag in _CALC_FRAGMENT.findall(text.replace("**", "")):
        if not _CALC_MARK.search(frag):
            continue
        rates = {float(m.group(1)) / 100 for m in _PERCENT.finditer(frag)}
        money = sorted(_money_values(frag))
        if len(rates) != 1 or len(money) < 2:
            continue
        r = rates.pop()
        if not any(abs(a * r - b) <= max(1.0, b * 0.005) for a in money for b in money if a != b):
            out.append(" ".join(frag.split())[:120])
    return out


def answer_from_law(model: Model, doc: Doc, question: str, sheet: list[dict],
                    decisions: list[dict]) -> str:
    system = (f"You are a careful lawyer answering from {doc.title}. {CANONS} "
              "Rules that govern the whole document:\n" + "\n".join(doc.global_lines[:12]))
    user = (f"Client's question:\n{question}\n\nThe law (verbatim):\n{render_law(sheet) or '(none found)'}\n\n"
            + (f"Your decisions on each provision:\n{render_decisions(decisions)}\n\n" if decisions else "")
            + "Answer the client. Where one provision limits, extends, delays or displaces another, the "
              f"more specific or overriding provision wins; say which and why. Cite refs like {example_refs(sheet)}. "
              "Show any calculation. When the question asks for every instance, list every one shown. "
              "Say plainly if the law above does not settle a point; do not rely on anything outside it.")
    text = rl.strip_think(model.chat(system, user, json_mode=False, max_tokens=model.out(1800), think=False,
                                     timeout=1200)).strip()
    problems = check_answer(text, question, sheet, doc)
    if problems and text:
        retry = (user + "\n\nA check of your previous draft found: " + "; ".join(problems)
                 + ". Write the answer again, using only the law above.")
        again = rl.strip_think(model.chat(system, retry, json_mode=False, max_tokens=model.out(1800), think=False,
                                          timeout=1200)).strip()
        if again and len(check_answer(again, question, sheet, doc)) <= len(problems):
            text = again
    return text


LISTING = re.compile(r"\b(every|all|complete list|each|list (them )?all|any (other|others)|which of)\b", re.I)
CONCORDANCE_RANGE = (26, 200)        # a phrase this common is skimmed in context, not read whole
CONCORDANCE_PHRASES = 2
CONCORDANCE_BUDGET = 60_000
CONCORDANCE_WINDOW = 350
CONCORDANCE_PER_SECTION = 1000


def question_phrases(question: str) -> list[str]:
    """Two-word phrases from the question itself (no stop words), so a listing question is still
    searched by its own terms when the planner drifts to other topics."""
    words = re.findall(r"[A-Za-z][A-Za-z-]+", question)
    out = []
    for a, b in zip(words, words[1:]):
        if a.lower() not in STOP and b.lower() not in STOP and len(a) > 2 and len(b) > 2:
            out.append(f"{a.lower()} {b.lower()}")
    return list(dict.fromkeys(out))


def concordance(doc: Doc, question: str, selection: dict, queued: set[int]) -> list[tuple[int, int, str]]:
    """For listing questions: excerpts around every hit of the phrases closest to the question's
    own words, for sections not already queued. Sets doc.snippets for those sections."""
    if not LISTING.search(question):
        return []
    qtok = tokens(question)
    cands = []
    for phrase in dict.fromkeys(question_phrases(question) + selection.get("search", []) + selection.get("keywords", [])):
        shared = len(tokens(phrase) & qtok)
        if not shared:
            continue
        pos: dict[int, list[int]] = {}
        hits = doc.search(phrase, positions=pos)
        if CONCORDANCE_RANGE[0] <= len(hits) <= CONCORDANCE_RANGE[1]:
            cands.append((-shared, len(hits), phrase, pos))
    items, used = [], 0
    for _, _, phrase, pos in sorted(cands, key=lambda c: (c[0], c[1]))[:CONCORDANCE_PHRASES]:
        for i in sorted(pos):
            i2 = doc.canonical(i)
            if i2 in queued or i2 != i:
                continue
            a, b = doc.nodes[i]["chars"]
            spans = []
            for p in sorted(pos[i]):
                lo, hi = max(a, p - CONCORDANCE_WINDOW), min(b, p + CONCORDANCE_WINDOW)
                if spans and lo <= spans[-1][1]:
                    spans[-1][1] = max(spans[-1][1], hi)
                else:
                    spans.append([lo, hi])
            text = " … ".join(" ".join(clean_law(doc.text[lo:hi]).split()) for lo, hi in spans)
            text = text[:CONCORDANCE_PER_SECTION]
            if used + len(text) > CONCORDANCE_BUDGET:
                return items
            doc.snippets[i] = text
            queued.add(i)
            used += len(text)
            items.append((i, 1, f"concordance: {phrase}"))
    return items


def run_question(model: Model, doc: Doc, question: str, max_read_chars: int, max_seconds: int,
                 log: Callable[[str], None] = lambda s: None, mode: str = "notes") -> dict:
    started = time.monotonic()
    chunk_chars = int(model.num_ctx * CHUNK_SHARE * CHARS_PER_TOKEN) - 5000
    notes_budget = int(model.num_ctx * NOTES_SHARE * CHARS_PER_TOKEN)

    sel = select(model, doc, question)
    sel["keywords"] = question_keywords(doc, question)
    ranked, sources = rank_nodes(doc, sel)
    queue = plan_reading(doc, ranked, sources, max_read_chars)
    doc.snippets = {}
    conc = concordance(doc, question, sel, {i for i, _, _ in queue})
    if conc:
        # Read the skimmed hits right after the core sections (intersections and Savant links).
        k = sum(1 for _, _, why in queue if why.startswith(("matched by several", "Savant link")))
        queue = queue[:k] + conc + queue[k:]
    log(f"selected {len(sel['concepts'])} concepts + {len(sel['search'])} wordings -> "
        f"{len(ranked)} candidate sections, {len(queue)} queued ({len(conc)} skimmed in context)")

    read: list[int] = []
    notes: list[dict] = []
    followed = 0
    stopped = "complete"
    pending = list(queue)
    queued = {i for i, _, _ in pending}
    chars_read = 0
    carry_by_base: dict[str, str] = {}
    while pending:
        if time.monotonic() - started > max_seconds:
            stopped = "max_seconds"
            break
        chunk = pack(doc, pending, chunk_chars)[0]
        pending = pending[len(chunk):]
        base_keys = {doc.nodes[i]["key"].split("~")[0] for i, _, _ in chunk}
        carry = "\n".join(carry_by_base.get(b, "") for b in base_keys if carry_by_base.get(b))
        result = extract(model, doc, question, chunk, carry[:3000])
        read.extend(i for i, _, _ in chunk)
        chars_read += sum(doc.node_size(i) for i, _, _ in chunk)
        notes.extend(result["notes"])
        for n in result["notes"]:
            base = str(n["ref"]).split("~")[0]
            carry_by_base[base] = (carry_by_base.get(base, "") + "\n" + render_notes([n]))[-3000:]
        depth = max(d for _, d, _ in chunk)
        if depth < MAX_FOLLOW_DEPTH:
            division = (doc.nodes[chunk[0][0]].get("ctx") or {}).get("division")
            for ref in result["follow"]:
                for j in doc.resolver.resolve(ref, division)[:3]:
                    j = doc.canonical(j)
                    if j not in queued and chars_read + doc.node_size(j) < max_read_chars * 1.15:
                        queued.add(j)
                        pending.append((j, depth + 1, f"followed from notes: {ref}"))
                        followed += 1
        log(f"  read {len(chunk)} sections ({chars_read:,} chars so far), {len(result['notes'])} notes, "
            f"{len(pending)} pending")

    seen, unique = set(), []
    for n in notes:
        key = (n["ref"], n["quote"] or n["note"])
        if key not in seen:
            seen.add(key)
            unique.append(n)
    node_rank = {}
    for pos, (i, _, _) in enumerate(queue):
        node_rank.setdefault(doc.nodes[i]["key"].split("~")[0], pos)
    reduced = prioritise_notes(unique, node_rank, notes_budget)
    reduce_rounds = 0 if len(reduced) == len(unique) else 1
    sheet, decisions, answers = [], [], {}
    if mode in ("notes", "both"):
        answers["notes"] = answer(model, doc, question, reduced)
    if mode in ("law", "both"):
        # Fresh contexts from here: the question plus verbatim law, no model commentary.
        sheet = build_law_sheet(doc, prioritise_notes(unique, node_rank, notes_budget * 2),
                                int(model.num_ctx * LAW_SHARE * CHARS_PER_TOKEN))
        decisions = decide(model, doc, question, sheet) if sheet else []
        answers["law"] = answer_from_law(model, doc, question, sheet, decisions)
    final = answers.get("notes", answers.get("law", ""))
    return {
        "mode": mode,
        "answers": answers,
        "law_sheet": sheet,
        "decisions": decisions,
        "answer": final,
        "seconds": round(time.monotonic() - started, 1),
        "stopped_by": stopped,
        "calls": model.calls,
        "selection": {"concepts": [doc.concepts[c]["label"] for c in sel["concepts"]],
                      "search": sel["search"], "keywords": sel["keywords"]},
        "candidates": len(ranked),
        "sections_read": len(read),
        "chars_read": chars_read,
        "followed": followed,
        "notes": len(unique),
        "notes_verified": sum(1 for n in unique if n["verified"]),
        "notes_used": len(reduced),
        "reduce_rounds": reduce_rounds,
        "read_refs": [doc.nodes[i]["key"] for i in read],
        "note_list": reduced,
        "all_notes": unique,
    }


# ------------------------------------------------------------------ CLI

def write_md(path: Path, q: dict, rec: dict) -> None:
    lines = [f"# {q['id']}", "", f"**Question:** {q['question']}", "", "**Answer:**", "",
             rec.get("answer") or f"(no answer) {rec.get('error', '')}", "", "## Research trail", "",
             f"- concepts: {rec.get('selection', {}).get('concepts')}",
             f"- extra wordings: {rec.get('selection', {}).get('search')}",
             f"- question keywords (script): {rec.get('selection', {}).get('keywords')}",
             f"- candidates {rec.get('candidates')}, sections read {rec.get('sections_read')} "
             f"({rec.get('chars_read', 0):,} chars), followed {rec.get('followed')}, "
             f"notes {rec.get('notes')} ({rec.get('notes_verified')} verified), "
             f"used {rec.get('notes_used')}, reduce rounds {rec.get('reduce_rounds')}, "
             f"calls {rec.get('calls')}, {rec.get('seconds')} s, {rec.get('stopped_by')}",
             f"- sections read: {', '.join(rec.get('read_refs') or [])}", "", "## Notes used", "",
             render_notes(rec.get("note_list") or [])]
    if rec.get("law_sheet"):
        lines += ["", "## Law sheet (verbatim, given to the fresh answer contexts)", "",
                  render_law(rec["law_sheet"]), "", "## Decisions", "",
                  render_decisions(rec.get("decisions") or []) or "(none parsed)"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--questions", required=True)
    ap.add_argument("--models", required=True)
    ap.add_argument("--only")
    ap.add_argument("--num-ctx", type=int, default=8192)
    ap.add_argument("--max-read-chars", type=int, default=150_000)
    ap.add_argument("--max-seconds", type=int, default=2400)
    ap.add_argument("--host", default="http://127.0.0.1:11434")
    ap.add_argument("--index-tag", default="", help="use maps/<doc>.index-<tag>.json")
    ap.add_argument("--answer-mode", choices=["notes", "law", "both"], default="both",
                    help="notes: answer from research notes; law: fresh contexts from verbatim law "
                         "with a decision step; both: one reading, both answers")
    args = ap.parse_args(argv)

    spec = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    questions = spec["questions"]
    if args.only:
        wanted = {s.strip() for s in args.only.split(",")}
        questions = [q for q in questions if q["id"] in wanted]
    tag = (f"-{args.index_tag}" if args.index_tag else "") + ("" if args.answer_mode == "notes" else f"-{args.answer_mode}")
    run_dir = ROOT / "runs" / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-branches{tag}"
    run_dir.mkdir(parents=True, exist_ok=True)
    print(f"Run directory: {run_dir}", flush=True)
    docs: dict[str, Doc] = {}
    previous = None
    with open(run_dir / "results.jsonl", "w", encoding="utf-8") as results:
        for name in [m.strip() for m in args.models.split(",") if m.strip()]:
            if previous:
                rl.unload_model(args.host, previous)
            previous = name
            for q in questions:
                if q["doc"] not in docs:
                    docs[q["doc"]] = Doc(q["doc"], args.index_tag)
                doc = docs[q["doc"]]
                model = Model(name, args.host, args.num_ctx, show_fn=rl.ollama_show)
                folder = name.replace(":", "_").replace("/", "_")
                model.trace_path = run_dir / folder / "trace" / f"{q['id']}.jsonl"
                model.trace_path.parent.mkdir(parents=True, exist_ok=True)
                print(f"{name} {q['id']}: num_ctx={model.num_ctx}", flush=True)
                try:
                    rec = run_question(model, doc, q["question"], args.max_read_chars, args.max_seconds,
                                       log=lambda s: print(f"  {s}", flush=True), mode=args.answer_mode)
                except Exception as exc:  # noqa: BLE001 - recorded, the run continues
                    rec = {"answer": "", "error": f"{type(exc).__name__}: {exc}", "stopped_by": "error",
                           "calls": model.calls}
                rec.update({"id": q["id"], "model": name,
                            "prompt_tokens": model.prompt_tokens, "output_tokens": model.output_tokens})
                for mode, text in (rec.get("answers") or {args.answer_mode: rec.get("answer", "")}).items():
                    one = dict(rec, answer=text, condition=f"branches-{mode}")
                    if mode != "law":
                        one.pop("law_sheet", None)
                        one.pop("decisions", None)
                    one.pop("answers", None)
                    folder = name.replace(":", "_").replace("/", "_")
                    out = run_dir / (f"{folder}/{mode}" if args.answer_mode == "both" else folder) / f"{q['id']}.md"
                    out.parent.mkdir(parents=True, exist_ok=True)
                    write_md(out, q, one)
                    results.write(json.dumps({k: v for k, v in one.items() if k != "note_list"},
                                             ensure_ascii=False) + "\n")
                results.flush()
                print(f"{name} {q['id']}: {rec.get('stopped_by')} in {rec.get('seconds')} s, "
                      f"{rec.get('sections_read')} sections, {rec.get('notes')} notes, "
                      f"{rec.get('calls')} calls", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
