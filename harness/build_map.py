#!/usr/bin/env python3
"""Build a general-purpose navigation map for one long document with Savant.

Usage: python harness/build_map.py <doc_id> [--effort low|high|max] [--max-slices N] [--dry-run]
The API key is read only from the SUBQ_API_KEY environment variable.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

SCENARIO = ROOT / "eval" / "scenario_questions.json"
EXTRACT_DIR = ROOT / "documents" / ".extracted"
MAPS_DIR = ROOT / "maps"
BASE_URL = "https://api.subq.ai/v1"
MODEL = "subq-savant-1.4"
RETRY_DELAYS = [15, 30, 60, 120]

_CHAR_MAP = {
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-",
    "\u2014": "-", "\u2015": "-", "\u2212": "-", "\u00a0": " ",
}


# ------------------------------------------------------------------ text helpers

def normalize_with_map(text: str) -> tuple[str, list[int]]:
    """Normalize text and keep, for every normalized character, its original index."""
    out: list[str] = []
    index: list[int] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "-":
            j = i + 1
            saw_newline = False
            while j < len(text) and text[j].isspace():
                if text[j] == "\n":
                    saw_newline = True
                j += 1
            if saw_newline and j < len(text):
                i = j
                continue
        mapped = _CHAR_MAP.get(ch, ch)
        if mapped.isspace():
            if out and out[-1] != " ":
                out.append(" ")
                index.append(i)
        else:
            out.append(mapped)
            index.append(i)
        i += 1
    if out and out[-1] == " ":
        out.pop()
        index.pop()
    return "".join(out), index


def normalize_text(text: str) -> str:
    return normalize_with_map(text)[0]


class QuoteLocator:
    """Normalize a document once and use it to locate many quotes quickly."""

    def __init__(self, text: str):
        self.text = text
        self.normalized, self.index = normalize_with_map(text)

    def locate(self, quote: str) -> tuple[int | None, bool]:
        if not isinstance(quote, str) or not quote.strip():
            return None, False
        normalized_quote = normalize_text(quote)
        if not normalized_quote:
            return None, False
        pos = self.normalized.find(normalized_quote)
        if pos < 0:
            return None, False
        return self.index[pos], True

    def find_all(self, quote: str) -> list[int]:
        """Return every original-text offset where the normalized quote occurs."""
        if not isinstance(quote, str) or not quote.strip():
            return []
        normalized_quote = normalize_text(quote)
        if not normalized_quote:
            return []
        offsets: list[int] = []
        start = 0
        while True:
            pos = self.normalized.find(normalized_quote, start)
            if pos < 0:
                break
            offsets.append(self.index[pos])
            start = pos + 1
        return offsets


def locate_quote(text: str, quote: str) -> tuple[int | None, bool]:
    """Locate a quote in text after normalization; return an approximate original offset."""
    return QuoteLocator(text).locate(quote)


def validate_quote_obj(obj: dict, locator: QuoteLocator | str) -> None:
    if isinstance(obj, dict) and isinstance(obj.get("quote"), str):
        if not isinstance(locator, QuoteLocator):
            locator = QuoteLocator(locator)
        offset, verified = locator.locate(obj["quote"])
        obj["offset"] = offset
        obj["verified"] = verified


def choose_part_offsets(parts: list[dict], locator: QuoteLocator) -> list[dict]:
    """Choose increasing part offsets, preferring body occurrences over the contents list.

    Greedy rule: walk the parts in outline order. For each part choose the LAST occurrence of
    its start_quote that is after the previous part's chosen offset and before the last
    occurrence of every later part's start_quote. A heading repeated in a table of contents
    therefore gets its body occurrence, not the contents occurrence.
    """
    occurrences: list[list[int]] = []
    for part in parts:
        if isinstance(part, dict):
            occurrences.append(locator.find_all(str(part.get("start_quote") or "")))
        else:
            occurrences.append([])

    last_occurrence = [max(items) if items else None for items in occurrences]
    previous = -1

    for i, part in enumerate(parts):
        if not isinstance(part, dict):
            continue
        candidates = [item for item in occurrences[i] if item > previous]
        upper_bound: int | None = None
        for later in last_occurrence[i + 1:]:
            if later is not None:
                upper_bound = later if upper_bound is None else min(upper_bound, later)
        bounded = [item for item in candidates if upper_bound is None or item < upper_bound]

        if bounded:
            chosen = max(bounded)
        elif candidates:
            chosen = min(candidates)
        elif occurrences[i]:
            chosen = occurrences[i][0]
        else:
            chosen = previous

        part["offset"] = chosen if chosen >= 0 else None
        part["verified"] = bool(occurrences[i] and chosen in occurrences[i])
        if chosen >= 0:
            previous = chosen
    return parts


def _matching_brace(text: str, start: int) -> int | None:
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
    return None


def extract_json_object(text: str) -> dict:
    """Extract the outermost JSON object from a model response, ignoring fences and prose."""
    start = 0
    while True:
        start = text.find("{", start)
        if start < 0:
            break
        end = _matching_brace(text, start)
        if end is not None:
            try:
                value = json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                value = None
            if isinstance(value, dict):
                return value
        start += 1
    raise ValueError("no JSON object found")


def salvage_array(text: str, key: str) -> list[dict]:
    """Recover the complete objects of a top-level array such as "entries" from a response that is
    not valid JSON as a whole (truncated, or one malformed item). Stops at the first bad item."""
    match = re.search(r'"' + re.escape(key) + r'"\s*:\s*\[', text)
    if not match:
        return []
    items: list[dict] = []
    pos = match.end()
    while True:
        while pos < len(text) and text[pos] in " \t\r\n,":
            pos += 1
        if pos >= len(text) or text[pos] != "{":
            break
        end = _matching_brace(text, pos)
        if end is None:
            break
        try:
            value = json.loads(text[pos:end + 1])
        except json.JSONDecodeError:
            break
        if isinstance(value, dict):
            items.append(value)
        pos = end + 1
    return items


def parse_slice_response(text: str) -> dict:
    """Parse a slice response. The result must hold an "entries" list; when the whole response is not
    valid JSON, salvage every complete entry and group instead of keeping one inner object."""
    try:
        obj = extract_json_object(text)
    except ValueError:
        obj = None
    if isinstance(obj, dict) and isinstance(obj.get("entries"), list):
        return obj
    entries = salvage_array(text, "entries")
    if not entries:
        raise ValueError("no entries list found")
    out = {"entries": entries, "groups": salvage_array(text, "groups"), "salvaged": True}
    for key in ("chains", "open_facts", "unlinked_terms"):          # only a client matter's map has these
        if found := salvage_array(text, key):
            out[key] = found
    return out


def _walk_quotes(obj: Any):
    if isinstance(obj, dict):
        if isinstance(obj.get("quote"), str):
            yield obj
        for value in obj.values():
            yield from _walk_quotes(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk_quotes(item)


# ------------------------------------------------------------------ prompts

def build_outline_prompt(title: str, text: str) -> str:
    return f"""You are building a general-purpose navigation map for a very long legal document.
Read the whole document and return its top-level structure.

Document title: {title}

Return ONLY a JSON object with this shape:
{{
  "parts": [
    {{"id": "part-id", "title": "short title", "start_quote": "short verbatim text that begins this part"}}
  ],
  "global_rules": [
    {{"ref": "provision reference", "rule": "one sentence", "quote": "short verbatim quote"}}
  ]
}}

parts: the document's top-level structure (for example divisions, chapters, parts, subchapters).
global_rules: provisions that govern how the WHOLE document is read - scope rules (such as
"references to 'this Act' in a division refer to that division"), interpretation rules,
definitions that apply throughout, and application, commencement or transitional rules that change
when other provisions apply.

Keep every quote short (under 30 words), verbatim and exactly as written. Return only JSON.

<document>
{text}
</document>
"""


def build_slice_prompt(title: str, text: str, slice_parts: list[dict]) -> str:
    part_lines = "\n".join(
        f"- {p.get('id', '')}: {p.get('title', '')}" for p in slice_parts
    ) or "- (no outline parts were available; map the whole document)"
    return f"""You are mapping one slice of a very long legal document. The WHOLE document is below so
that you can resolve cross-references anywhere. Map ONLY the provisions inside the listed parts.

Document title: {title}
Parts in this slice:
{part_lines}

Return ONLY a JSON object:
{{
  "entries": [
    {{
      "id": "s3-017",
      "topic": "short plain-English topic",
      "keywords": ["plain-English search words", "synonyms", "the document's own terms"],
      "rule": {{"ref": "section reference as written", "summary": "one or two sentences", "quote": "short verbatim quote"}},
      "modifiers": [
        {{"ref": "provision reference", "kind": "override", "effect": "one sentence", "silent": true, "quote": "short verbatim quote"}}
      ],
      "group": "optional group name"
    }}
  ],
  "groups": [
    {{"name": "group name", "description": "what the group is", "members": [
      {{"ref": "provision reference", "part": "part id", "quote": "short verbatim quote", "wording_note": "how this instance differs"}}
    ]}}
  ]
}}

Entry rules:
- Prefer breadth: return many short entries rather than long prose.
- topic is what a user would ask about. keywords should include synonyms and the document's own terms.
- rule.quote must be short, verbatim and from that provision.
- modifiers: capture EVERY provision elsewhere in the document that changes, limits, scopes, defines,
  delays or overrides the rule. This is the most important field. Modifiers may be ANYWHERE in the
  document, not only in this slice. Set "silent": true when the rule's own text does not mention the
  modifier. kind must be one of: override, exception, limit, scope, definition, phase_in, condition,
  extension, cross_reference.
- If an entry belongs to a set of near-identical or parallel provisions repeated across the document,
  set "group" and return a top-level groups list. The groups list must list EVERY instance in the
  whole document, including instances worded differently.

Keep every quote short (under 30 words) and verbatim. Return only JSON.

<document>
{text}
</document>
"""


ASK_FIRST = """
Before you write the map:
- Do steps 1 to 3 in full first. Then, if the documents leave open a fact that decides which law applies or how a
  chain ends, do NOT write the map yet. Return ONLY {"questions": [...]}, each item shaped like an open_facts
  item and following the open fact rules, and stop.
- The person's answers will come in the next message, and you will go on from where you stopped.
- If no such fact is missing, return the map now.
"""


def build_matter_prompt(title: str, text: str, ask: bool = True) -> str:
    """Map a client matter: whole chains from the matter's own terms to the law, beside the entries the index
    and the Override Explorer read. With `ask`, the model may first stop to ask for missing facts; the answers
    go in build_continue_prompt. The text is redacted before it gets here."""
    return f"""You are mapping a legal matter made of several documents. ALL of them are below. Your map will be used by
software that quotes the documents to a person who is not a lawyer, so what you miss, they will miss.

Matter title: {title}

Return ONLY a JSON object:
{{
  "entries": [
    {{
      "id": "e-017",
      "topic": "short plain-English topic",
      "keywords": ["plain-English search words", "synonyms", "the document's own terms"],
      "rule": {{"ref": "section reference as written", "summary": "one or two sentences", "quote": "short verbatim quote"}},
      "modifiers": [
        {{"ref": "provision reference", "kind": "override", "effect": "one sentence", "silent": true, "quote": "short verbatim quote"}}
      ],
      "group": "optional group name"
    }}
  ],
  "chains": [
    {{
      "topic": "short plain-English name of what is at stake",
      "keywords": ["words a person would use to ask about it"],
      "steps": [
        {{"name": "short name of the concept", "ref": "provision reference", "document": 1, "role": "term", "changes_step": null, "status": "signed",
          "effect": "what this step says", "silent": false, "quote": "short verbatim quote"}},
        {{"name": "short name of the concept", "ref": "provision reference", "document": 2, "role": "change", "changes_step": 1, "status": "never signed",
          "effect": "how it changes that step", "silent": true, "quote": "short verbatim quote"}},
        {{"name": "short name of the concept", "ref": "provision reference", "document": 3, "role": "law", "changes_step": 2, "status": "law",
          "effect": "how the law limits that step", "silent": true, "quote": "short verbatim quote"}}
      ]
    }}
  ],
  "open_facts": [
    {{"question": "a plain question the person could answer", "why": "what turns on the answer",
     "options": ["a likely answer", "another likely answer"], "refs": ["provision reference"]}}
  ],
  "unlinked_terms": [
    {{"ref": "provision reference", "quote": "short verbatim quote", "looked_for": "what was looked for and not found"}}
  ],
  "groups": [
    {{"name": "group name", "description": "what the group is", "members": [
      {{"ref": "provision reference", "part": "document", "quote": "short verbatim quote", "wording_note": "how this instance differs"}}
    ]}}
  ]
}}

Work in this order:
1. Read the facts one side stated, if there is such a document, and every contract, letter and e-mail.
2. List to yourself every important term in them: each payment, deadline, condition, release, waiver, assignment,
   restriction, penalty and termination right, and what each side is doing or refusing to do.
3. For each one, search the law and the other documents as the chain rules say, and write its chain.
4. Then write the entries.
{ASK_FIRST if ask else ""}
Chain rules:
- A chain follows ONE right, duty, payment or restriction from where it first appears to everything that decides
  what it is worth now. Write the whole chain, however many steps it takes. Never stop at a pair when another
  provision changes the result again.
- For each important term, look through ALL the documents for:
  (a) earlier or later documents that repeat, replace, narrow, add a condition to or contradict it, including
      e-mails and letters where a person states a position on it;
  (b) law that forbids, voids, limits or penalizes the term, or what a person is doing with it;
  (c) law that defines the words the term or that law depends on, such as what counts as a payment of that kind;
  (d) law that decides who is covered, who is excluded, and whether a person's status or location matters;
  (e) rules about whether that law can be waived, or changed by private agreement;
  (f) exceptions to any law already in the chain, and the deadlines and remedies that go with it.
- name is what the step is about in 2 to 7 plain words, such as "Release of wage claims" or "Resignation before
  30 days". Never use only a document's name or a section number.
- role is one of: term, change, position (what a person says, not a rule), fact, law, definition, coverage,
  no_waiver, exception, remedy.
- changes_step is the number of the earlier step this one acts on. Two steps may act on the same step.
- status says whether that document is in force: signed, never signed, draft, disputed, law, or unknown. Use
  signed or never signed only when a document says so. An unsigned document still belongs in a chain when a person
  relies on it or demands a signature.
- Include provisions that hurt either side. Do not decide who is right, or whether a payment, person or event
  falls within a law. When that is open, say in effect what it depends on, and add an open_facts question.
- Put the same law in as many chains as it affects.
- Never invent a link to fill a chain. If you found no law for an important term, list it in unlinked_terms.

Open fact rules:
- Ask for facts the documents do not settle and the law in a chain depends on, most important first. Ask about
  signatures, dates, places, amounts, what a payment was for, and a person's status when a law turns on them.
- One fact in each question, in words a person who is not a lawyer would understand. At most 12.
- Ask what happened, never for a legal conclusion such as whether someone acted in bad faith.
- options holds 2 to 4 short likely answers when the fact has them, such as yes, no or in part; otherwise leave it
  empty. The person can always answer in their own words, so never hint at which answer helps them.
- Never ask what the stated facts already answer, or a question they mark "Not answered".

Entry rules:
- Prefer breadth: return many short entries rather than long prose. Every link in a chain must also appear in an
  entry, as a modifier of the provision it changes.
- topic is what a user would ask about. keywords should include synonyms and the document's own terms.
- modifiers: capture EVERY provision elsewhere, in any document, that changes, limits, scopes, defines, delays or
  overrides the rule. Set "silent": true when the rule's own text does not mention the modifier. kind must be one
  of: override, exception, limit, scope, definition, phase_in, condition, extension, cross_reference.
- If an entry belongs to a set of near-identical or parallel provisions repeated across the documents, set "group"
  and list EVERY instance in groups, including instances worded differently.

Quotes and removed names:
- Every step, rule and modifier needs its own quote: under 30 words, verbatim, from that provision.
- A word and a number in square brackets, like [NAME_1], stand for something that was removed. Copy them exactly.
  Never say or guess what they stand for, even when the rest of the matter seems to make it obvious.

Return only JSON.

<document>
{text}
</document>
"""


def build_continue_prompt(header: str | None, body: str) -> str:
    """The next message to a model that has already read the matter: the person's stated facts as they are now,
    redacted, or no document (header None) when they answered nothing."""
    facts = (f"""The person has replied. Below is their statement of facts as it is now. It replaces any earlier version of
that document. "Not answered" means they chose not to say; do not ask about it again.

<document>
{header}
{body.rstrip()}
</document>""" if header else "The person chose not to answer any question. Do not ask about those facts again.")
    return f"""{facts}

Every other document is unchanged, and a word and a number in square brackets still stands for the same thing.
Go on from where you stopped, using what you have already worked out. Check every chain these facts affect, and
look again in the documents where they raise something new.

Return ONLY the complete map now, as the JSON object with entries, chains, open_facts, unlinked_terms and groups
described in the first message, following all of its rules. Return all of it, not only what changed. Do not return
questions: put any fact that is still missing in open_facts.
"""


def parse_questions(text: str) -> list | None:
    """The questions of a reply that stopped to ask, or None when it holds a map."""
    try:
        obj = extract_json_object(text)
    except ValueError:
        return None
    asked = obj.get("questions")
    return asked if isinstance(asked, list) and asked and not isinstance(obj.get("entries"), list) else None


# ------------------------------------------------------------------ API

class SavantStreamError(Exception):
    """The stream ended without a completed or incomplete event."""


def _status_code(exc: Exception) -> int | None:
    code = getattr(exc, "status_code", None)
    if code is None:
        response = getattr(exc, "response", None)
        code = getattr(response, "status_code", None)
    return code


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, SavantStreamError):
        return True
    name = type(exc).__name__.lower()
    if "connection" in name or "timeout" in name:
        return True
    code = _status_code(exc)
    return code == 429 or (code is not None and 500 <= code < 600)


def _retry_after(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    if response is None:
        return None
    value = getattr(response, "headers", {}).get("retry-after")
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _output_items(response, text: str) -> list[dict]:
    """A reply as it must be sent back to go on from it: its sealed reasoning, unchanged, and its message."""
    items = []
    for item in getattr(response, "output", None) or []:
        d = item.model_dump(mode="json", exclude_none=True) if hasattr(item, "model_dump") else dict(item)
        if d.get("type") in ("reasoning", "message"):
            items.append(d)
    if not any(d["type"] == "message" for d in items):
        items.append({"role": "assistant", "content": text})
    return items


def _read_stream(stream, label: str = "SAVANT", reply: list | None = None) -> tuple[str, str | None, Any]:
    """Read a Responses stream, returning text, status and usage. `reply` receives its items (_output_items)."""
    chunks: list[str] = []
    received = 0
    next_progress = 50_000
    final_response = None

    for event in stream:
        event_type = getattr(event, "type", "") or ""
        if event_type == "response.output_text.delta":
            delta = getattr(event, "delta", "") or ""
            chunks.append(delta)
            received += len(delta)
            while received >= next_progress:
                print(f"  {label}: received {next_progress:,} chars", flush=True)
                next_progress += 50_000
        elif event_type in ("response.completed", "response.incomplete"):
            final_response = getattr(event, "response", None)
        elif event_type in ("response.failed", "error"):
            detail = getattr(event, "error", None)
            if detail is None:
                response = getattr(event, "response", None)
                detail = getattr(response, "error", None) or response
            raise SavantStreamError(f"stream reported {event_type}: {detail}")

    if final_response is None:
        raise SavantStreamError("stream ended without a completed or incomplete event")
    if reply is not None:
        reply[:] = _output_items(final_response, "".join(chunks))
    return "".join(chunks), getattr(final_response, "status", None), getattr(final_response, "usage", None)


def call_savant(client, prompt: str | list, effort: str, label: str = "SAVANT", reply: list | None = None,
                cache_key: str | None = None):
    """One request, retried when that can help. `prompt` is text, or a conversation so far. Nothing is stored
    at the service: a conversation is kept by the caller and sent again (see _output_items)."""
    extra = {"prompt_cache_key": cache_key} if cache_key else {}
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            stream = client.responses.create(
                model=MODEL,
                input=prompt,
                reasoning={"effort": effort},
                stream=True,
                store=False,
                **extra,
            )
            return _read_stream(stream, label, reply)
        except Exception as exc:  # noqa: BLE001 - classified below
            if not _retryable(exc) or attempt == len(RETRY_DELAYS):
                raise
            delay = max(_retry_after(exc) or 0, RETRY_DELAYS[attempt])
            print(f"  {label}: API retry {attempt + 1}/{len(RETRY_DELAYS)} after {delay:.0f} s "
                  f"({type(exc).__name__})", flush=True)
            time.sleep(delay)
    raise AssertionError("unreachable")


def call_json(client, prompt: str, effort: str, label: str, stats: dict,
              lock: threading.Lock | None = None, parser=None,
              raw_path: Path | None = None) -> dict | None:
    parser = parser or extract_json_object
    concise = ("\n\nYour previous response was incomplete or not valid JSON. Return ONLY a shorter, "
               "valid JSON object. Keep quotes short and omit optional prose.")
    for attempt in range(2):
        text, status, usage = call_savant(
            client, prompt if attempt == 0 else prompt + concise, effort, label
        )
        input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
        if lock is None:
            stats["input_tokens"] += input_tokens
            stats["output_tokens"] += output_tokens
        else:
            with lock:
                stats["input_tokens"] += input_tokens
                stats["output_tokens"] += output_tokens
        if raw_path is not None:
            raw_path.with_name(f"{raw_path.stem}.raw{attempt + 1}.txt").write_text(text, encoding="utf-8")
        try:
            if status == "incomplete" and parser is extract_json_object:
                raise ValueError("response incomplete")
            obj = parser(text)
            if status == "incomplete" or obj.get("salvaged"):
                print(f"  {label}: response {'incomplete' if status == 'incomplete' else 'not valid JSON'}"
                      f"; salvaged {len(obj.get('entries') or [])} entries", flush=True)
            return obj
        except Exception as exc:  # noqa: BLE001 - retry once
            print(f"  {label}: could not parse JSON (status {status}: {exc})", flush=True)
        if attempt == 0:
            print(f"  {label}: retrying once with a request for concise JSON", flush=True)
    return None


# ------------------------------------------------------------------ planning and merging

def default_max_slices(doc_len: int) -> int:
    """One slice per 750,000 characters, at least 4 and at most 16."""
    return max(4, min(16, (doc_len + 749_999) // 750_000))


def plan_slices(parts: list[dict], max_slices: int, doc_len: int) -> list[list[dict]]:
    max_slices = max(1, int(max_slices))
    valid = [p for p in parts if isinstance(p, dict) and isinstance(p.get("offset"), int)]
    unverified = [p for p in parts if isinstance(p, dict) and not isinstance(p.get("offset"), int)]
    if not valid:
        return [unverified] if unverified else [[]]

    valid.sort(key=lambda p: p["offset"])
    items: list[tuple[dict, int]] = []
    for i, part in enumerate(valid):
        end = valid[i + 1]["offset"] if i + 1 < len(valid) else doc_len
        items.append((part, max(1, end - part["offset"])))

    n = min(max_slices, len(items))
    total = sum(weight for _, weight in items)
    target = total / n if n else total
    groups: list[list[dict]] = []
    current: list[dict] = []
    current_weight = 0
    for i, (part, weight) in enumerate(items):
        remaining_parts = len(items) - i
        remaining_slices_after = n - len(groups) - 1
        if (current and len(groups) < n - 1
                and current_weight + weight > target * 1.15
                and remaining_parts >= remaining_slices_after):
            groups.append(current)
            current = []
            current_weight = 0
        current.append(part)
        current_weight += weight
    if current:
        groups.append(current)
    if not groups:
        groups = [[]]
    groups[-1].extend(unverified)
    return groups


def _slice_path(work_dir: Path, slice_no: int) -> Path:
    return work_dir / f"slice-{slice_no:02d}.json"


def run_slice_calls(client, title: str, text: str, slices: list[list[dict]], effort: str,
                    stats: dict, work_dir: Path, resume: bool, parallel: int,
                    lock: threading.Lock | None = None) -> dict[int, dict]:
    """Run missing slice calls, checkpoint each success, and return slice objects by number."""
    work_dir.mkdir(parents=True, exist_ok=True)
    results: dict[int, dict] = {}
    jobs: list[tuple[int, list[dict], Path]] = []

    for slice_no, slice_parts in enumerate(slices, 1):
        path = _slice_path(work_dir, slice_no)
        if resume and path.exists():
            try:
                results[slice_no] = json.loads(path.read_text(encoding="utf-8"))
                print(f"SLICE {slice_no}/{len(slices)}: reusing {path.name}", flush=True)
                continue
            except Exception as exc:  # noqa: BLE001 - rerun a bad checkpoint
                print(f"SLICE {slice_no}: could not reuse {path.name} ({exc})", flush=True)
        jobs.append((slice_no, slice_parts, path))

    def run_job(job: tuple[int, list[dict], Path]) -> tuple[int, dict | None]:
        slice_no, slice_parts, path = job
        prompt = build_slice_prompt(title, text, slice_parts)
        print(f"SLICE {slice_no}/{len(slices)}: {len(slice_parts)} parts, "
              f"{len(prompt):,} prompt chars ...", flush=True)
        try:
            obj = call_json(client, prompt, effort, f"SLICE {slice_no}", stats, lock,
                            parser=parse_slice_response, raw_path=path)
        except Exception as exc:  # noqa: BLE001 - one failed slice must not stop the run
            print(f"  SLICE {slice_no}: failed ({type(exc).__name__}: {exc})", flush=True)
            return slice_no, None
        if isinstance(obj, dict):
            path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
        return slice_no, obj

    workers = min(4, max(1, int(parallel or 1)))
    if workers <= 1 or len(jobs) <= 1:
        for job in jobs:
            slice_no, obj = run_job(job)
            if obj is not None:
                results[slice_no] = obj
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(run_job, job) for job in jobs]
            for future in as_completed(futures):
                slice_no, obj = future.result()
                if obj is not None:
                    results[slice_no] = obj
    return results


def merge_groups(raw_groups: list[dict]) -> list[dict]:
    merged: dict[str, dict] = {}
    for group in raw_groups:
        if not isinstance(group, dict):
            continue
        name = str(group.get("name") or "unnamed")
        target = merged.setdefault(name, {
            "name": name,
            "description": "",
            "members": [],
        })
        if not target["description"] and group.get("description"):
            target["description"] = group["description"]
        seen = {
            normalize_text(m.get("quote", "")) or f"ref:{m.get('ref', '')}"
            for m in target["members"] if isinstance(m, dict)
        }
        for member in group.get("members") or []:
            if not isinstance(member, dict):
                continue
            key = normalize_text(member.get("quote", "")) or f"ref:{member.get('ref', '')}"
            if key in seen:
                continue
            seen.add(key)
            target["members"].append(member)
    return list(merged.values())


# ------------------------------------------------------------------ report

def write_report(path: Path, doc_id: str, title: str, data: dict) -> None:
    stats = data["stats"]
    total = stats["quotes_total"]
    rate = (stats["quotes_verified"] / total * 100) if total else 0.0
    lines = [
        f"# Map report: {doc_id}",
        "",
        f"- Title: {title}",
        f"- Built: {data['built_utc']}",
        f"- Model: {data['model']} (effort {data['effort']})",
        f"- Entries: {stats['entries']}",
        f"- Groups: {stats['groups']}",
        f"- Quotes verified: {stats['quotes_verified']}/{stats['quotes_total']} ({rate:.1f}%)",
        f"- Slices failed: {stats['slices_failed']}",
        f"- Input tokens: {stats['input_tokens']:,}",
        f"- Output tokens: {stats['output_tokens']:,}",
        f"- Seconds: {stats['seconds']}",
        "",
        "## Sample entries",
        "",
    ]
    for entry in data["entries"][:10]:
        rule = entry.get("rule") or {}
        modifiers = entry.get("modifiers") or []
        lines.append(f"- **{entry.get('id', '')}** {entry.get('topic', '')} "
                     f"({rule.get('ref', '')}): {rule.get('summary', '')} "
                     f"[{len(modifiers)} modifiers]")
    if not data["entries"]:
        lines.append("(no entries)")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ main

def load_scenario() -> dict:
    if not SCENARIO.exists():
        raise SystemExit(f"Missing question set: {SCENARIO}")
    return json.loads(SCENARIO.read_text(encoding="utf-8"))


def dry_run(doc_id: str, title: str, text: str, max_slices: int, effort: str) -> None:
    outline_prompt = build_outline_prompt(title, text)
    print(f"Document {doc_id}: {len(text):,} chars, ~{len(text) / 3.5:,.0f} tokens", flush=True)
    print(f"OUTLINE prompt: {len(outline_prompt):,} chars "
          f"(~{len(outline_prompt) / 3.5:,.0f} tokens), effort={effort}", flush=True)
    print(f"SLICE plan: up to {max_slices} slices (outline unknown in dry run; "
          f"showing equal-length provisional ranges)", flush=True)
    n = max(1, max_slices)
    for i in range(n):
        start = len(text) * i // n
        end = len(text) * (i + 1) // n
        prompt = build_slice_prompt(title, text, [
            {"id": f"dry-{i + 1}", "title": f"characters {start:,}-{end:,}"}
        ])
        print(f"  slice {i + 1}/{n}: chars {start:,}-{end:,}, "
              f"prompt {len(prompt):,} chars (~{len(prompt) / 3.5:,.0f} tokens)", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("doc_id")
    parser.add_argument("--effort", choices=["low", "high", "max"], default="high")
    parser.add_argument("--max-slices", type=int, default=None)
    parser.add_argument("--parallel", type=int, default=2)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    scenario = load_scenario()
    documents = scenario.get("documents") or {}
    if args.doc_id not in documents:
        raise SystemExit(f"Unknown document id {args.doc_id!r}; choose from: {', '.join(sorted(documents))}")
    title = documents[args.doc_id].get("title", args.doc_id)
    text_path = EXTRACT_DIR / f"{args.doc_id}.txt"
    if not text_path.exists():
        raise SystemExit(f"Missing extracted text: {text_path}. The public-law text is committed in documents/.extracted/; to rebuild it from the source files run harness/extract_docs.py.")
    text = text_path.read_text(encoding="utf-8")
    max_slices = args.max_slices if args.max_slices is not None else default_max_slices(len(text))

    if args.dry_run:
        dry_run(args.doc_id, title, text, max_slices, args.effort)
        return 0

    import config  # .env, as the app reads it
    config.load_env()
    key = os.environ.get("SUBQ_API_KEY")
    if not key:
        print("SUBQ_API_KEY is not set. Export it in your shell first.", file=sys.stderr)
        return 2

    import openai

    client = openai.OpenAI(api_key=key, base_url=BASE_URL, max_retries=0, timeout=3600)
    started = time.monotonic()
    stats = {
        "entries": 0, "groups": 0, "quotes_total": 0, "quotes_verified": 0,
        "slices_failed": 0, "input_tokens": 0, "output_tokens": 0, "seconds": 0,
    }
    stats_lock = threading.Lock()

    work_dir = MAPS_DIR / ".work" / args.doc_id
    if args.resume:
        work_dir.mkdir(parents=True, exist_ok=True)
    else:
        if work_dir.exists():
            shutil.rmtree(work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)

    print(f"Document {args.doc_id}: {len(text):,} chars; max slices {max_slices}, "
          f"parallel {min(4, max(1, args.parallel))}", flush=True)
    locator = QuoteLocator(text)

    outline_path = work_dir / "outline.json"
    outline_obj: dict | None = None
    if args.resume and outline_path.exists():
        try:
            outline_obj = json.loads(outline_path.read_text(encoding="utf-8"))
            print(f"OUTLINE: reusing {outline_path.name}", flush=True)
        except Exception as exc:  # noqa: BLE001 - rebuild a bad checkpoint
            print(f"OUTLINE: could not reuse {outline_path.name} ({exc})", flush=True)

    if outline_obj is None:
        outline_prompt = build_outline_prompt(title, text)
        print(f"OUTLINE call ({len(outline_prompt):,} prompt chars) ...", flush=True)
        outline_obj = call_json(client, outline_prompt, args.effort, "OUTLINE", stats) or {}
        outline_path.write_text(json.dumps(outline_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    parts = outline_obj.get("parts") if isinstance(outline_obj.get("parts"), list) else []
    global_rules = (outline_obj.get("global_rules")
                    if isinstance(outline_obj.get("global_rules"), list) else [])
    choose_part_offsets([p for p in parts if isinstance(p, dict)], locator)
    for rule in global_rules:
        if isinstance(rule, dict):
            validate_quote_obj(rule, locator)
    print(f"  {len(parts)} parts, {len(global_rules)} global rules", flush=True)

    slices = plan_slices(parts, max_slices, len(text))
    slice_results = run_slice_calls(
        client, title, text, slices, args.effort, stats, work_dir,
        args.resume, args.parallel, stats_lock,
    )

    entries: list[dict] = []
    raw_groups: list[dict] = []
    seen_ids: set[str] = set()

    for slice_no in range(1, len(slices) + 1):
        obj = slice_results.get(slice_no)
        if not isinstance(obj, dict):
            stats["slices_failed"] += 1
            print(f"  slice {slice_no} failed; continuing", flush=True)
            continue

        slice_entries = obj.get("entries") if isinstance(obj.get("entries"), list) else []
        for i, entry in enumerate(slice_entries):
            if not isinstance(entry, dict):
                continue
            base = str(entry.get("id") or f"s{slice_no}-{i:03d}")
            entry_id = base
            suffix = 1
            while entry_id in seen_ids:
                suffix += 1
                entry_id = f"{base}-{suffix}"
            seen_ids.add(entry_id)
            entry["id"] = entry_id
            rule = entry.get("rule")
            if isinstance(rule, dict):
                validate_quote_obj(rule, locator)
            for modifier in entry.get("modifiers") or []:
                if isinstance(modifier, dict):
                    validate_quote_obj(modifier, locator)
            entries.append(entry)

        slice_groups = obj.get("groups") if isinstance(obj.get("groups"), list) else []
        for group in slice_groups:
            if not isinstance(group, dict):
                continue
            for member in group.get("members") or []:
                if isinstance(member, dict):
                    validate_quote_obj(member, locator)
            raw_groups.append(group)
        print(f"  slice {slice_no}: {len(slice_entries)} entries, {len(slice_groups)} groups", flush=True)

    groups = merge_groups(raw_groups)
    data = {
        "doc_id": args.doc_id,
        "title": title,
        "built_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model": MODEL,
        "effort": args.effort,
        "outline": parts,
        "global_rules": global_rules,
        "entries": entries,
        "groups": groups,
        "stats": stats,
    }
    quote_objects = list(_walk_quotes(data))
    stats["entries"] = len(entries)
    stats["groups"] = len(groups)
    stats["quotes_total"] = len(quote_objects)
    stats["quotes_verified"] = sum(1 for obj in quote_objects if obj.get("verified"))
    stats["seconds"] = round(time.monotonic() - started, 1)

    MAPS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = MAPS_DIR / f"{args.doc_id}.json"
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(MAPS_DIR / f"{args.doc_id}.report.md", args.doc_id, title, data)

    rate = (stats["quotes_verified"] / stats["quotes_total"] * 100) if stats["quotes_total"] else 0.0
    print(f"Wrote {out_path} ({stats['entries']} entries, {stats['groups']} groups, "
          f"{stats['quotes_verified']}/{stats['quotes_total']} quotes verified "
          f"({rate:.1f}%), {stats['slices_failed']} failed slices, {stats['seconds']} s)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

