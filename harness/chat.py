"""A research chat with the local model: a memo, then follow-ups, all on this computer.

A chat lives in runs/<stamp>-chat/<model>/<qid>/:
  question.json    {id, doc, question, model, created, set: "live"}
  memo.md          the memo; each follow-up is appended as "## Follow-up N: ..."
  state.json       the pipeline state supplement() reads (see save_state), plus the chat's sections
  followups.jsonl  one line per follow-up
  trace.jsonl      every local model call

A follow-up is either:
  fetch     the message names provisions or quotes words: Python fetches exactly that text
            (memo_pipeline.supplement) and the local model fills its form for it;
  documents "do you have access to ...?": Python lists the matter's documents, with no model call;
  research  anything else: researched afresh on the same document (research.answer), like the first message.
research.answer splits a message into its questions and sends each to code or to the local model by its type.
Nothing here calls a cloud model.

`doc` is any loaded document (run_branches.Doc); `doc_handle` is the id stored with the chat, so a later
client-matter document can use the same code.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import memo_pipeline as mp
import research

STATE_VERSION = 1
MAX_REQUEST_LINES = 10
FOLLOWUP_HINT = "Name a provision or put a term in quotes to fetch it; ask anything else to research it."
_FORM_KEYS_DROPPED = ("text",)       # the raw law a form was filled from; re-sliceable by node


# ---------------------------------------------------------------- routing

def classify(doc, message: str) -> tuple[str, list[str] | None]:
    """("fetch", request lines) or ("research", None).

    A line is a fetch request when it names a provision (memo_pipeline.references_in) or quotes words
    (memo_pipeline._QUOTED). Each such line is passed on whole, so supplement() still sees the quote
    marks, a subsection such as 52.204-25(d), the words around a defined term, and a scope such as
    "in Part 52". resolve_pointer() is never used here: its document search matches almost any
    sentence and would turn every question into a fetch."""
    lines = [ln.strip() for ln in message.splitlines() if ln.strip()]
    requests = [ln for ln in lines
                if mp._QUOTED.search(ln) or mp.references_in(doc, ln, None, groups=True)]
    if requests:
        return "fetch", requests[:MAX_REQUEST_LINES]
    return "research", None


_ASKS_ACCESS = re.compile(r"^\W*(?:(?:do|can|are) (?:you|we)|is there)\b.{0,20}?\b(?:have access to|access|see|read|open|have|there)\b(?P<what>.*)$", re.I)
_ASKS_LIST = re.compile(r"^\W*(?:what|which) (?:documents?|files?|sources?)\b.{0,12}\b(?:do you have|can you (?:see|read|access)|are (?:in|loaded|available|included))\b", re.I)
_DOC_FILLER = {"the", "a", "an", "my", "our", "this", "these", "that", "any", "all", "to", "of", "in", "and", "full",
               "copy", "text", "document", "documents", "file", "files", "matter", "loaded", "here", "pdf", "txt", "docx"}


def _name_words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", s.lower().replace("labour", "labor")) if w not in _DOC_FILLER}


def documents_asked(doc, message: str) -> list[str] | None:
    """For a message that only asks whether a document is loaded: the numbers of the matter's documents it
    names ([] when it names none). None for any other message."""
    names = getattr(doc, "file_names", None)
    text = " ".join(message.split())
    if not names or len(text.split()) > 16 or "\n" in message.strip():
        return None
    if _ASKS_LIST.match(text):
        return list(names)
    m = _ASKS_ACCESS.match(text)
    if not m or re.search(r"\b(whether|if|how|why|that says?|about|on|for|which)\b", m.group("what"), re.I):
        return None
    want = _name_words(m.group("what"))
    if not want:
        return list(names) if re.search(r"\b(documents?|files?|matter)\b", text, re.I) else None
    hits = [d for d, n in names.items() if want <= _name_words(n)]
    return hits if hits or re.search(r"\baccess\b", text, re.I) else None


def documents_answer(doc, asked: list[str]) -> str:
    def line(d: str) -> str:
        secs = [n["label"] for n in doc.nodes if n["key"].startswith(f"D{d}:§") and n.get("part") in (None, 1)]
        extra = f" — {len(secs):,} sections, {secs[0]} to {secs[-1]}" if secs else ""
        return f"- **{doc.file_names[d]}** [D{d}]{extra}"
    if asked:
        some = len(asked) < len(doc.file_names)
        return "\n".join(["Yes, this is in the matter:" if some and len(asked) == 1 else
                          "Yes, these are in the matter:" if some else "These documents are in the matter:", ""]
                         + [line(d) for d in asked]
                         + ["", "Ask a question about it, or name a section to get its exact text."])
    return "\n".join(["No document with that name is in this matter. It has:", ""] + [line(d) for d in doc.file_names])


# ---------------------------------------------------------------- state

def _clean_form(f: dict) -> dict:
    return {k: v for k, v in f.items() if k not in _FORM_KEYS_DROPPED}


def _build_stats(state: dict) -> dict:
    return {k: state.get(k) for k in ("listing", "seconds", "calls", "sections_read", "timed_out", "routes")
            if k in state}


def save_state(folder: Path, st: dict) -> None:
    out = dict(st)
    out["forms"] = [_clean_form(f) for f in st["forms"]]
    out["done"] = sorted({f["node"] for f in st["forms"]})
    mp.save(folder / "state.json", out)


def _index_version(doc) -> int:
    return (getattr(doc, "index", None) or {}).get("version", 1)


def _retire_nodes(st: dict, doc) -> None:
    """Forms saved against an older index point at sections that have since been renumbered. Keep them for
    the chat's counts under numbers no section can have."""
    if st.get("index_version", 1) != _index_version(doc):
        for f in st["forms"]:
            if f["node"] >= 0:
                f["node"] = -f["node"] - 1
        st["index_version"] = _index_version(doc)


def load_state(folder: Path) -> dict:
    st = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    if st.get("version") != STATE_VERSION:
        raise ValueError(f"unsupported chat state version {st.get('version')!r}")
    return st


def _merge_forms(existing: list[dict], new: list[dict]) -> list[dict]:
    """One form per (node, part): a later reading of the same text adds the quotes it found."""
    by_key = {(f["node"], f.get("part", 0)): f for f in existing}
    out = list(existing)
    for f in new:
        k = (f["node"], f.get("part", 0))
        old = by_key.get(k)
        if old is None:
            f = _clean_form(f)
            by_key[k] = f
            out.append(f)
            continue
        seen = {x["quote"] for x in old.get("findings", [])}
        old["findings"] = old.get("findings", []) + [x for x in f.get("findings", []) if x["quote"] not in seen]
        old["relevant"] = bool(old.get("relevant")) or bool(f.get("relevant"))
    return out


# ---------------------------------------------------------------- memo and follow-ups

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _map_hash(doc) -> dict:
    """The map a memo's line numbers belong to: they are wrong once the matter is mapped again."""
    h = getattr(doc, "map_hash", None)
    return {"map_hash": h} if h else {}


def start(model, doc, doc_handle: str, question: str, folder: Path, qid: str, model_name: str,
          log=lambda s: None, extra: dict | None = None) -> str:
    """Build the first memo and write the chat's files. Returns the memo. `extra` is kept in
    question.json (a client matter's title and map record, so the chat outlives the matter)."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "question.json").write_text(json.dumps(
        {**(extra or {}), "id": qid, "doc": doc_handle, "question": question, "model": model_name,
         "created": _now(), "set": "live", **_map_hash(doc)}), encoding="utf-8")
    memo, state = research.answer(model, doc, question, log=log)
    (folder / "memo.md").write_text(memo, encoding="utf-8")
    nodes = sorted({f["node"] for f in state["forms"]})
    save_state(folder, {"version": STATE_VERSION, "index_version": _index_version(doc), "doc": doc_handle, "question": question,
                        "memo_chars": len(memo), "listing": state["listing"], "forms": _merge_forms([], state["forms"]),
                        "open_pointers": state.get("open_pointers", []),
                        "sections": [{"n": 0, "kind": "memo", "question": question,
                                      "build": _build_stats(state), "nodes": nodes}]})
    return memo


def _demote(markdown: str) -> str:
    """A rendered memo as a section of the chat's memo: drop its title, push headings down a level."""
    lines = markdown.splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    return "\n".join(("#" + ln) if re.match(r"^#{2,5} ", ln) else ln for ln in lines).strip()


def followup(model, doc, folder: Path, message: str, log=lambda s: None) -> dict:
    """Answer one follow-up and append it to the chat. Returns the followups.jsonl entry."""
    message = message.strip()
    if not message:
        raise ValueError("empty message")
    st = load_state(folder)
    _retire_nodes(st, doc)
    n = len(st["sections"])
    asked = documents_asked(doc, message)
    kind, requests = classify(doc, message) if asked is None else ("documents", None)
    started = time.monotonic()
    calls_before = getattr(model, "calls", 0)
    if kind == "documents":
        body, new_forms, build = documents_answer(doc, asked), [], {"seconds": 0, "calls": 0}
    elif kind == "fetch":
        # supplement() reads state["listing"] and the nodes of state["forms"], and appends new forms.
        work = {"listing": st["listing"], "forms": list(st["forms"])}
        before = len(work["forms"])
        body, record = mp.supplement(model, doc, st["question"], requests, work, log=log)
        new_forms = work["forms"][before:]
        build = {"seconds": round(time.monotonic() - started, 1),
                 "calls": getattr(model, "calls", 0) - calls_before, "requests": record}
    else:
        memo, sub = research.answer(model, doc, message, log=log)
        body = _demote(memo)
        new_forms = sub["forms"]
        build = _build_stats(sub)
    title = message.splitlines()[0][:120]
    section_md = f"## Follow-up {n}: {title}\n\n{body.strip()}\n"
    st["forms"] = _merge_forms(st["forms"], new_forms)
    st["sections"].append({"n": n, "kind": kind, "question": message, "build": build,
                           "nodes": sorted({f["node"] for f in new_forms})})
    save_state(folder, st)
    with (folder / "memo.md").open("a", encoding="utf-8") as fh:
        fh.write("\n\n" + section_md)
    entry = {"n": n, "message": message, "kind": kind, "requests": requests or [],
             "section_md": section_md, "created": _now(), "chars_sent": 0, **_map_hash(doc)}
    with (folder / "followups.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_followups(folder: Path) -> list[dict]:
    p = folder / "followups.jsonl"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def first_memo(folder: Path, st: dict) -> str:
    """memo.md without the follow-ups appended to it (the UI shows those from followups.jsonl)."""
    memo = (folder / "memo.md").read_text(encoding="utf-8")
    n = st.get("memo_chars")
    return memo[:n] if isinstance(n, int) and 0 < n <= len(memo) else memo


def units(st: dict) -> dict:
    """The counts the UI shows for a chat: units read, relevant units, sections."""
    forms = st.get("forms", [])
    return {"units": len(forms), "relevant": sum(1 for f in forms if f.get("relevant")),
            "sections": len({f.get("node") for f in forms})}
