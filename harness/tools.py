"""Local function tools given to Savant: fetch_url, measure_document, search_document, read_document.

Pure Python, no shell. Documents are stored under the run's downloads/ folder and referred to
only by opaque ids (doc_1, doc_2, ...); model input never forms a filesystem path.
"""

from __future__ import annotations

import json
import multiprocessing
import queue
import re
from pathlib import Path

import fetch as fetch_mod

MAX_OUTPUT_CHARS = 30_000
PREVIEW_CHARS = 2_000
MAX_PATTERN_LEN = 500
MATCH_COUNT_LIMIT = 10_000
REGEX_TIMEOUT = 10.0
MAX_MATCH_TEXT = 1_000
FILE_ID_RE = re.compile(r"^doc_\d+$")

PAGE_MARKER_PATTERNS = [
    r"^\s*\[\[Page \w+",            # GovInfo-style
    r"^\s*-\s*\d+\s*-\s*$",         # - 12 -
    r"^\s*Page \d+( of \d+)?\s*$",  # Page 12 / Page 12 of 300
    r"^\s*\f",                      # form feed
]
_PAGE_MARKER_RE = re.compile("|".join(f"(?:{p})" for p in PAGE_MARKER_PATTERNS), re.M)


def _fn(name, description, properties):
    return {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
        "strict": True,
    }


SCHEMAS = [
    _fn("fetch_url",
        "Download a public web document (HTML, XML, PDF with a text layer, plain text, or a zip archive "
        "of HTML/XML/text files) and save its extracted text for this session. "
        "Returns a file_id, the final URL, format, byte, word and character counts, and the first "
        "2,000 characters of extracted text. Never returns the full document. Images, scanned PDFs and "
        "other binary files are refused.",
        {"url": {"type": "string", "description": "An http or https URL."}}),
    _fn("measure_document",
        "Measure a downloaded document: words, characters, two token estimates (words x 1.3 and "
        "characters / 4) and their sorted range, and the count of page markers, if the text contains any.",
        {"file_id": {"type": "string", "description": "A file_id returned by fetch_url, e.g. doc_1."}}),
    _fn("search_document",
        "Search a downloaded document's extracted text with a Python regular expression. Returns the "
        "total number of matches (counting stops at 10,000) and up to max_matches snippets with "
        "character offsets usable with read_document.",
        {
            "file_id": {"type": "string", "description": "A file_id returned by fetch_url."},
            "pattern": {"type": "string", "description": "Python regex, at most 500 characters."},
            "case_insensitive": {"type": "boolean", "description": "Match ignoring case."},
            "max_matches": {"type": "integer", "description": "Snippets to return, 1 to 50."},
            "context_chars": {"type": "integer", "description": "Characters of context on each side, 0 to 1000."},
        }),
    _fn("read_document",
        "Read a slice of a downloaded document's extracted text, by character offset.",
        {
            "file_id": {"type": "string", "description": "A file_id returned by fetch_url."},
            "offset": {"type": "integer", "description": "Start character offset, 0 or more."},
            "length": {"type": "integer", "description": "Characters to read, 1 to 20,000."},
        }),
]
TOOL_NAMES = {s["name"] for s in SCHEMAS}


class ToolError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class ToolContext:
    def __init__(self, downloads_dir: Path, fetch_policy: fetch_mod.Policy | None = None,
                 regex_timeout: float = REGEX_TIMEOUT):
        self.downloads = Path(downloads_dir)
        self.downloads.mkdir(parents=True, exist_ok=True)
        self.registry: dict[str, Path] = {}
        self.counter = 0
        self.fetch_policy = fetch_policy or fetch_mod.Policy()
        self.regex_timeout = regex_timeout

    def register_text(self, text: str, name: str, raw: bytes | None = None) -> str:
        self.counter += 1
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)[:60] or "document"
        base = self.downloads / f"{self.counter}-{safe}"
        if raw is not None:
            base.with_suffix(".raw").write_bytes(raw)
        txt = base.with_suffix(".txt")
        txt.write_text(text, encoding="utf-8")
        file_id = f"doc_{self.counter}"
        self.registry[file_id] = txt
        return file_id

    def text_path(self, file_id) -> Path:
        if not isinstance(file_id, str) or not FILE_ID_RE.match(file_id) or file_id not in self.registry:
            raise ToolError("unknown_file_id", f"Unknown file_id {file_id!r}; use one returned by fetch_url")
        return self.registry[file_id]

    def read_text(self, file_id) -> str:
        return self.text_path(file_id).read_text(encoding="utf-8")


def _clamp(name, value, lo, hi, notes):
    if not isinstance(value, int) or isinstance(value, bool):
        raise ToolError("bad_argument", f"{name} must be an integer")
    clamped = min(max(value, lo), hi)
    if clamped != value:
        notes[name] = {"requested": value, "used": clamped}
    return clamped


def _safe_name_from_url(url: str) -> str:
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    tail = parts.path.rstrip("/").rsplit("/", 1)[-1] or parts.hostname or "document"
    return tail


# ---------------------------------------------------------------- tools

def tool_fetch_url(ctx: ToolContext, url):
    if not isinstance(url, str):
        raise ToolError("bad_argument", "url must be a string")
    try:
        result = fetch_mod.fetch(url, ctx.fetch_policy)
    except fetch_mod.FetchError as e:
        return e.to_dict()
    text = result["text"]
    file_id = ctx.register_text(text, _safe_name_from_url(result["final_url"]), raw=result["raw"])
    return {
        "file_id": file_id,
        "final_url": result["final_url"],
        "content_type": result["content_type"],
        "format": result["format"],
        "wire_bytes": result["wire_bytes"],
        "decoded_bytes": result["decoded_bytes"],
        "words": len(text.split()),
        "characters": len(text),
        "opening_text": text[:PREVIEW_CHARS],
        **({"archive_members": result["archive_members"][:50],
            "archive_member_count": len(result["archive_members"])} if "archive_members" in result else {}),
        **({"pdf_pages": result["pdf_pages"]} if "pdf_pages" in result else {}),
    }


def tool_measure_document(ctx: ToolContext, file_id):
    text = ctx.read_text(file_id)
    words = len(text.split())
    chars = len(text)
    from_words = round(words * 1.3)
    from_chars = round(chars / 4)
    return {
        "file_id": file_id,
        "words": words,
        "characters": chars,
        "tokens_from_words": from_words,
        "tokens_from_chars": from_chars,
        "token_range": sorted([from_words, from_chars]),
        "page_markers": len(_PAGE_MARKER_RE.findall(text)),
    }


def _search_worker(path: str, pattern: str, flags: int, max_matches: int, context_chars: int, q):
    try:
        text = Path(path).read_text(encoding="utf-8")
        rx = re.compile(pattern, flags)
        total = 0
        capped = False
        snippets = []
        for m in rx.finditer(text):
            total += 1
            if len(snippets) < max_matches:
                s, e = m.start(), m.end()
                snippets.append({
                    "start": s,
                    "end": e,
                    "before": text[max(0, s - context_chars):s],
                    "match": text[s:min(e, s + MAX_MATCH_TEXT)],
                    "after": text[e:e + context_chars],
                })
            if total >= MATCH_COUNT_LIMIT:
                capped = True
                break
        q.put({"total_matches": total, "count_capped_at_10000": capped, "snippets": snippets})
    except Exception as e:  # reported back to the parent
        q.put({"error": "search_failed", "message": f"{type(e).__name__}: {e}"})


def tool_search_document(ctx: ToolContext, file_id, pattern, case_insensitive, max_matches, context_chars):
    path = ctx.text_path(file_id)
    if not isinstance(pattern, str) or not pattern:
        raise ToolError("bad_argument", "pattern must be a non-empty string")
    if len(pattern) > MAX_PATTERN_LEN:
        raise ToolError("pattern_too_long", f"pattern is {len(pattern)} characters; the limit is {MAX_PATTERN_LEN}")
    flags = re.MULTILINE | (re.IGNORECASE if case_insensitive else 0)
    try:
        re.compile(pattern, flags)
    except re.error as e:
        raise ToolError("bad_pattern", f"Invalid regex: {e}")
    notes: dict = {}
    max_matches = _clamp("max_matches", max_matches, 1, 50, notes)
    context_chars = _clamp("context_chars", context_chars, 0, 1000, notes)

    mp = multiprocessing.get_context("spawn")
    q = mp.Queue()
    proc = mp.Process(target=_search_worker, args=(str(path), pattern, flags, max_matches, context_chars, q),
                      daemon=True)
    proc.start()
    try:
        result = q.get(timeout=ctx.regex_timeout)
    except queue.Empty:
        result = {"error": "regex_timeout",
                  "message": f"Search took longer than {ctx.regex_timeout:g} s; simplify the pattern"}
    finally:
        if proc.is_alive():
            proc.kill()
        proc.join(5)
        q.close()
    result["file_id"] = file_id
    if notes:
        result["clamped"] = notes
    return result


def tool_read_document(ctx: ToolContext, file_id, offset, length):
    text = ctx.read_text(file_id)
    notes: dict = {}
    offset = _clamp("offset", offset, 0, 10**12, notes)
    length = _clamp("length", length, 1, 20_000, notes)
    total = len(text)
    chunk = text[offset:offset + length]
    end = offset + len(chunk)
    out = {
        "file_id": file_id,
        "offset": offset,
        "total_chars": total,
        "text": chunk,
        "next_offset": end if end < total else None,
    }
    if notes:
        out["clamped"] = notes
    return out


_DISPATCH = {
    "fetch_url": tool_fetch_url,
    "measure_document": tool_measure_document,
    "search_document": tool_search_document,
    "read_document": tool_read_document,
}


def truncate(s: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(s) <= limit:
        return s
    return s[:limit] + f"...[truncated {len(s) - limit} chars]"


def dispatch(ctx: ToolContext, name: str, arguments: str) -> str:
    """Run one tool call. Always returns a JSON string (results or an error object), truncated."""
    try:
        if name not in _DISPATCH:
            raise ToolError("unknown_tool", f"No tool named {name!r}")
        try:
            args = json.loads(arguments) if arguments else {}
        except json.JSONDecodeError as e:
            raise ToolError("bad_arguments", f"Arguments are not valid JSON: {e}")
        if not isinstance(args, dict):
            raise ToolError("bad_arguments", "Arguments must be a JSON object")
        try:
            result = _DISPATCH[name](ctx, **args)
        except TypeError as e:
            raise ToolError("bad_arguments", str(e))
    except ToolError as e:
        result = {"error": e.code, "message": e.message}
    except Exception as e:
        result = {"error": "internal_error", "message": f"{type(e).__name__}: {e}"}
    return truncate(json.dumps(result, ensure_ascii=False))
