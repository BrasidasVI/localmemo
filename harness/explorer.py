"""Override Explorer data: the modifiers recorded in a map, flattened into reviewable pairs.

A map (maps/<doc>.json for the public authorities, matters/<id>/map.json for a client matter) lists, for each
rule, the later provisions that change it. This module reads a map and returns one pair per modifier with:
what the user needs to find both quotes in the source (a structural label for public law, a file and line for a
client matter), whether each quote was found, and the kind of change grouped for display.

Read-only and local. It never calls Savant or the name model, never writes a file, and no error message it
raises contains map content (a client map holds real names).

Public offsets index into documents/.extracted/<doc>.txt, which is not in a fresh clone; the structural label
comes from the committed maps/<doc>.index-thes.json instead. A client map carries no offsets, so each quote is
located at read time in the matter's own text files (matters/<id>/text/<fid>.txt).
"""

from __future__ import annotations

import bisect
import json
import re
import sys
import threading
from collections import OrderedDict
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import build_map as bm  # noqa: E402
import matters  # noqa: E402

PUBLIC_IDS = ("caa2021", "corporations_act", "far")
MAPS_DIR = bm.ROOT / "maps"
EXTRACT_DIR = bm.EXTRACT_DIR

MAX_MAP_BYTES = 50 * 1024 * 1024
MAX_FIELD = 2000
SEARCH_BEFORE = 5000
SEARCH_AFTER = 5000
CONTEXT_CHARS = 1500
CLIENT_CACHE_CAP = 4

PAIR_ID = re.compile(r"^\d+:\d+$")
SIDES = ("rule", "mod")

GROUPS = {
    "override": "override", "exception": "override", "exclusion": "override", "alternative": "override",
    "limit": "limit", "condition": "limit", "requirement": "limit", "prohibition": "limit", "scope": "limit",
    "extension": "delay", "phase_in": "delay",
}


class ExplorerError(Exception):
    """An error with an HTTP status and a fixed message (never map content)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


_lock = threading.Lock()
_public: dict[str, tuple[tuple, dict]] = {}
_client: "OrderedDict[str, tuple[tuple, dict]]" = OrderedDict()
_extracted: dict[str, tuple[int, str]] = {}


# ------------------------------------------------------------------ small helpers

def group_of(kind) -> str:
    return GROUPS.get(kind.strip().lower(), "other") if isinstance(kind, str) else "other"


def _int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _cut(s, limit: int = MAX_FIELD):
    if not isinstance(s, str):
        return None
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _mtime(path: Path):
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def find_spans(locator: "bm.QuoteLocator", quote: str) -> list[tuple[int, int]]:
    """Every (start, end) of the quote in the locator's text. The end is exact across stripped line-break
    hyphens, collapsed whitespace and curly quotes, because it comes from the normalised-to-original map."""
    if not isinstance(quote, str) or not quote.strip():
        return []
    nq = bm.normalize_text(quote)
    if not nq:
        return []
    out: list[tuple[int, int]] = []
    pos = locator.normalized.find(nq)
    while pos >= 0:
        out.append((locator.index[pos], locator.index[pos + len(nq) - 1] + 1))
        pos = locator.normalized.find(nq, pos + 1)
    return out


def _line(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _kind_of(source_id) -> str:
    if source_id in PUBLIC_IDS:
        return "public"
    if isinstance(source_id, str) and matters.MATTER_ID.match(source_id):
        return "client"
    raise ExplorerError(404, "not found")


# ------------------------------------------------------------------ public: structural label from the index

_CTX_ORDER = (("chapter", "Chapter"), ("part", "Part"), ("subpart", "Subpart"),
              ("division", "Division"), ("title", "Title"))


def node_label(node: dict) -> str | None:
    ctx = node.get("ctx") if isinstance(node.get("ctx"), dict) else {}
    if ctx.get("division") == "0":
        label = "Act (front sections)"
    else:
        parts = [f"{word} {ctx[k]}" for k, word in _CTX_ORDER if ctx.get(k) not in (None, "")]
        label = " · ".join(parts) or (node.get("label") if isinstance(node.get("label"), str) else None)
    pages = node.get("pages")
    if label and isinstance(pages, list) and pages and isinstance(pages[0], (str, int)):
        label += f" · p {pages[0]}"
    return label


class _Index:
    """Bisect the committed section index by character offset."""

    def __init__(self, nodes: list):
        good = [n for n in nodes if isinstance(n, dict) and isinstance(n.get("chars"), list)
                and len(n["chars"]) == 2 and all(_int(x) is not None for x in n["chars"])]
        good.sort(key=lambda n: n["chars"][0])
        self.nodes = good
        self.starts = [n["chars"][0] for n in good]

    def label(self, offset: int | None) -> str | None:
        if offset is None or not self.nodes:
            return None
        i = bisect.bisect_right(self.starts, offset) - 1
        if i < 0 or offset >= self.nodes[i]["chars"][1]:
            return None
        return node_label(self.nodes[i])


# ------------------------------------------------------------------ building the payload

def _read_map(path: Path) -> dict:
    try:
        if path.stat().st_size > MAX_MAP_BYTES:
            raise ExplorerError(413, "map file too large")
        data = json.loads(path.read_text(encoding="utf-8"))
    except ExplorerError:
        raise
    except (OSError, ValueError):
        raise ExplorerError(422, "map file is unreadable") from None
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise ExplorerError(422, "map file is unreadable")
    return data


def _side(src: dict, text_key: str) -> dict:
    return {"ref": _cut(src.get("ref"), 300), "quote": _cut(src.get("quote")), "text": _cut(src.get(text_key)),
            "verified": False, "where": None, "locatable": False, "matches": None}


def _pairs(data: dict, resolve) -> tuple[list[dict], dict, dict]:
    """Flatten entries. resolve(pair_id, side_name, quote, src) -> (verified, where, locatable, matches, order_key, raw).
    Returns (pairs, raw by pair id, stats)."""
    pairs: list[dict] = []
    raw: dict[str, dict] = {}
    skipped = entries = 0
    for ei, e in enumerate(data["entries"]):
        if not isinstance(e, dict):
            skipped += 1
            continue
        entries += 1
        rule = e.get("rule") if isinstance(e.get("rule"), dict) else {}
        mods = e.get("modifiers") if isinstance(e.get("modifiers"), list) else []
        for mi, m in enumerate(mods):
            if not isinstance(m, dict):
                skipped += 1
                continue
            pid = f"{ei}:{mi}"
            rs, ms = _side(rule, "summary"), _side(m, "effect")
            keys = {}
            raw[pid] = {}
            for name, side, src in (("rule", rs, rule), ("mod", ms, m)):
                quote = src.get("quote") if isinstance(src.get("quote"), str) else None
                verified, where, locatable, matches, key, rawside = resolve(pid, name, quote, src)
                side.update(verified=verified, where=where, locatable=locatable, matches=matches)
                keys[name] = key
                raw[pid][name] = rawside
            kind = m.get("kind") if isinstance(m.get("kind"), str) else None
            pairs.append({
                "id": pid, "entryId": _cut(e.get("id") if isinstance(e.get("id"), str) else None, 200),
                "topic": _cut(e.get("topic")),
                "keywords": [k for k in (e.get("keywords") or []) if isinstance(k, str)][:12]
                if isinstance(e.get("keywords"), list) else [],
                "kind": kind, "group": group_of(kind), "silent": m.get("silent") is True,
                "verified": rs["verified"] and ms["verified"], "rule": rs, "mod": ms,
                "_key": (keys["rule"] is None, keys["rule"] or (0, 0), ei, mi),
            })
    pairs.sort(key=lambda p: p["_key"])
    by_group = {"override": 0, "limit": 0, "delay": 0, "other": 0}
    for order, p in enumerate(pairs):
        p["order"] = order
        del p["_key"]
        by_group[p["group"]] += 1
    stats = {"entries": entries, "modifiers": len(pairs), "silent": sum(1 for p in pairs if p["silent"]),
             "verifiedPairs": sum(1 for p in pairs if p["verified"]), "skipped": skipped, "byGroup": by_group}
    return pairs, raw, stats


def _build_public(sid: str) -> dict:
    mpath = MAPS_DIR / f"{sid}.json"
    if not mpath.is_file():
        raise ExplorerError(404, "not found")
    data = _read_map(mpath)
    ipath = MAPS_DIR / f"{sid}.index-thes.json"
    index = _Index([])
    if ipath.is_file():
        try:
            index = _Index(json.loads(ipath.read_text(encoding="utf-8")).get("nodes") or [])
        except (OSError, ValueError, AttributeError):
            index = _Index([])

    def resolve(pid, name, quote, src):
        off = _int(src.get("offset"))
        where = {"label": index.label(off), "ref": _cut(src.get("ref"), 300), "file": None, "line": None}
        return (src.get("verified") is True and off is not None, where, off is not None, None,
                None if off is None else (0, off), {"quote": quote, "offset": off, "ref": where["ref"]})

    pairs, raw, stats = _pairs(data, resolve)
    payload = {"sourceId": sid, "title": data.get("title") if isinstance(data.get("title"), str) else sid,
               "builtAt": data.get("built_utc") if isinstance(data.get("built_utc"), str) else None,
               "model": data.get("model") if isinstance(data.get("model"), str) else None,
               "stale": False, "stats": stats, "pairs": pairs}
    return {"data": payload, "raw": raw, "index": index}


def _build_client(sid: str, m: dict, folder: Path) -> dict:
    data = _read_map(folder / "map.json")
    texts: list[tuple[str, str]] = []
    locators = []
    for f in m.get("files", []):
        fid = f.get("id") if isinstance(f, dict) else None
        if not isinstance(fid, str) or not matters.FILE_ID.match(fid):
            continue
        try:
            text = (folder / "text" / f"{fid}.txt").read_text(encoding="utf-8")
        except OSError:
            continue                                  # a missing text file just means its quotes are not found
        texts.append((str(f.get("name") or fid), text))
        locators.append(bm.QuoteLocator(text))
    memo: dict[str, tuple[int, list[tuple[int, int, int]]]] = {}

    def locate(quote: str):
        if quote not in memo:
            hits = [(fi, s, e) for fi, loc in enumerate(locators) for s, e in find_spans(loc, quote)]
            memo[quote] = (len(hits), hits[:1])
        return memo[quote]

    def resolve(pid, name, quote, src):
        ref = _cut(src.get("ref"), 300)
        total, first = locate(quote) if quote else (0, [])
        if not first:
            return False, None, False, 0, None, {"span": None, "ref": ref}
        fi, s, e = first[0]
        where = {"label": None, "ref": ref, "file": texts[fi][0], "line": _line(texts[fi][1], s)}
        return True, where, True, total, (fi, s), {"span": (fi, s, e), "ref": ref}

    pairs, raw, stats = _pairs(data, resolve)
    payload = {"sourceId": sid, "title": m.get("name") if isinstance(m.get("name"), str) else sid,
               "builtAt": m.get("mapped_at"), "model": data.get("model") if isinstance(data.get("model"), str) else None,
               "stale": m.get("map_status") != "mapped", "stats": stats, "pairs": pairs}
    return {"data": payload, "raw": raw, "texts": texts}


# ------------------------------------------------------------------ cache and entry points

def invalidate(source_id: str) -> None:
    with _lock:
        _public.pop(source_id, None)
        _client.pop(source_id, None)
        _extracted.pop(source_id, None)


def _entry(sid: str) -> dict:
    kind = _kind_of(sid)
    if kind == "public":
        fp = (_mtime(MAPS_DIR / f"{sid}.json"), _mtime(MAPS_DIR / f"{sid}.index-thes.json"))
        with _lock:
            hit = _public.get(sid)
            if hit and hit[0] == fp:
                return hit[1]
        entry = _build_public(sid)
        with _lock:
            _public[sid] = (fp, entry)
        return entry
    try:
        m = matters.get(sid)
        folder = matters._folder(sid)
    except matters.MatterError:
        invalidate(sid)
        raise ExplorerError(404, "not found") from None
    mp = folder / "map.json"
    if not mp.is_file():
        invalidate(sid)
        raise ExplorerError(409, "not mapped")
    fids = [f.get("id") for f in m.get("files", []) if isinstance(f, dict)]
    fp = (_mtime(mp), _mtime(folder / "matter.json"),
          tuple(_mtime(folder / "text" / f"{fid}.txt") for fid in fids if isinstance(fid, str)))
    with _lock:
        hit = _client.get(sid)
        if hit and hit[0] == fp:
            _client.move_to_end(sid)
            return hit[1]
    entry = _build_client(sid, m, folder)
    with _lock:
        _client[sid] = (fp, entry)
        _client.move_to_end(sid)
        while len(_client) > CLIENT_CACHE_CAP:
            _client.popitem(last=False)
    return entry


def load(source_id) -> dict:
    return _entry(source_id)["data"]


def _snippet(text: str, ms: int, me: int) -> dict:
    a = text.rfind("\n", 0, max(0, ms - CONTEXT_CHARS)) + 1
    nb = text.find("\n", min(len(text), me + CONTEXT_CHARS))
    b = len(text) if nb < 0 else nb
    return {"text": text[a:b], "start": a, "startLine": _line(text, a), "matchStart": ms - a, "matchEnd": me - a}


def _extracted_text(sid: str) -> str | None:
    path = EXTRACT_DIR / f"{sid}.txt"
    stamp = _mtime(path)
    if stamp is None:
        return None
    with _lock:
        hit = _extracted.get(sid)
        if hit and hit[0] == stamp:
            return hit[1]
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    with _lock:
        _extracted[sid] = (stamp, text)
    return text


def context(source_id, pair_id, side) -> dict:
    kind = _kind_of(source_id)
    if side not in SIDES or not isinstance(pair_id, str) or not PAIR_ID.match(pair_id):
        raise ExplorerError(400, "bad request")
    entry = _entry(source_id)
    raw = entry["raw"].get(pair_id)
    if raw is None:
        raise ExplorerError(404, "not found")
    r = raw[side]
    if kind == "public":
        off, quote = r["offset"], r["quote"]
        if off is None or not quote:
            return {"available": False, "reason": "no_offset"}
        text = _extracted_text(source_id)
        if text is None:
            return {"available": False, "reason": "source_missing"}
        lo = max(0, off - SEARCH_BEFORE)
        hi = min(len(text), off + SEARCH_AFTER + len(quote))
        spans = find_spans(bm.QuoteLocator(text[lo:hi]), quote)
        if not spans:
            return {"available": False, "reason": "not_found"}
        s, e = min(spans, key=lambda se: abs(lo + se[0] - off))
        ms, me = lo + s, lo + e
        where = {"label": entry["index"].label(ms), "ref": r["ref"], "file": None, "line": _line(text, ms)}
        return {"available": True, **_snippet(text, ms, me), "where": where}
    span = r["span"]
    if span is None:
        return {"available": False, "reason": "not_found"}
    fi, s, e = span
    name, text = entry["texts"][fi]
    where = {"label": None, "ref": r["ref"], "file": name, "line": _line(text, s)}
    return {"available": True, **_snippet(text, s, e), "where": where}
