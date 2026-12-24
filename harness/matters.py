#!/usr/bin/env python3
"""Client matters: local storage, case-file extraction and redacted single-pass Savant mapping.

A matter is a folder under matters/<id>/ (git-ignored). Raw files, extracted text, the placeholder
table and the restored map never leave this machine. Mapping sends one prompt to Savant, built
only from redacted file bodies under fixed "=== Document N (category) ===" headers and a fixed
title, after a leak gate on the full outgoing prompt.

app/server.py calls this module; the HTTP layer stays standard-library only.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import secrets
import shutil
import threading
import uuid
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable
from xml.etree import ElementTree

import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_index as bi  # noqa: E402
import build_map as bm  # noqa: E402
import intake  # noqa: E402
import ocr  # noqa: E402  (standard library only at import; the OCR packages load when OCR runs)
import redact  # noqa: E402

MATTERS_DIR = ROOT / "matters"
PIPELINE_VERSION = 5                         # bump when redaction or the map instructions change: forces a re-map
TITLE = "Client matter"                      # the only title Savant ever sees
CHARS_PER_TOKEN = 3.2                        # legal text, as in run_branches.py
MAX_PROMPT_TOKENS = 3_200_000                # leaves >= 0.8M of the 4M window for output
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024


def names_model_name_default() -> str:
    """The local model that finds names to redact: SAVANT_NAMES_MODEL, else the app's local model.
    Resolved at call time, so a .env loaded after import (and the model install.py chose) apply."""
    import config
    return (os.environ.get("SAVANT_NAMES_MODEL") or "").strip() or config.local_model()

CATEGORIES = ("Statute / Regulation", "Contract / Agreement", "Pleadings & Motions",
              "Discovery / Exhibits", "Research & Authorities")
HEADER_CATEGORIES = CATEGORIES + (intake.CATEGORY,)        # the last is only ever given to the user's own answers
TEXT_EXTENSIONS = (".txt", ".md", ".pdf", ".docx", ".html", ".htm", ".xml")
EXTENSIONS = TEXT_EXTENSIONS + ocr.IMAGE_EXTENSIONS       # images are read with OCR
ENTITY_KINDS = ("PERSON", "PARTY", "PLACE", "MATTER_REF", "OTHER")
STATUSES = ("pending", "needs_remap", "mapping", "awaiting_review", "sending", "mapped", "failed")
REVIEW_ID = re.compile(r"^[0-9a-f]{24}$")
MAX_COMPARE_CHARS = 5 * 1024 * 1024

MATTER_ID = re.compile(r"^m-[0-9a-f]{12}$")
FILE_ID = re.compile(r"^f-[0-9a-f]{16}$")
HEADER = re.compile(r"^=== Document \d+ \((?:" + "|".join(re.escape(c) for c in HEADER_CATEGORIES) + r")\) ===$")

# The three public authorities mapped once ahead of time (static: no document files needed).
PUBLIC_AUTHORITIES = [
    {"id": "far", "name": "Federal Acquisition Regulation", "kind": "public_authority", "docId": "far",
     "description": "48 CFR Chapter 1 (eCFR as of 2025-01-01) — Public authority mapped once by Savant.",
     "mapStatus": "mapped", "hasMap": True, "askable": True, "askableReason": None,
     "estimatedTokens": 1_639_769,
     "files": [{"id": "far-ecfr", "name": "FAR_48_CFR_Ch1_2025.xml", "sizeBytes": 6_559_076,
                "category": "Statute / Regulation", "addedAt": "Pre-mapped"}],
     "updatedAt": "Pre-mapped"},
    {"id": "corporations_act", "name": "Corporations Act 2001 (Cth)", "kind": "public_authority",
     "docId": "corporations_act",
     "description": "Compilation No. 149, Volumes 1–7 — Australian federal statute mapped once by Savant.",
     "mapStatus": "mapped", "hasMap": True, "askable": True, "askableReason": None,
     "estimatedTokens": 1_980_000,
     "files": [{"id": "corps-act-vol1-7", "name": "Corporations_Act_2001_Vol1-7.txt", "sizeBytes": 7_920_000,
                "category": "Statute / Regulation", "addedAt": "Pre-mapped"}],
     "updatedAt": "Pre-mapped"},
    {"id": "caa2021", "name": "Consolidated Appropriations Act, 2021", "kind": "public_authority",
     "docId": "caa2021",
     "description": "H.R. 133 / Pub. L. 116-260 (Enrolled Bill) — Public authority mapped once by Savant.",
     "mapStatus": "mapped", "hasMap": True, "askable": True, "askableReason": None,
     "estimatedTokens": 1_550_000,
     "files": [{"id": "caa2021-hr133", "name": "HR133_CAA_2021_Enrolled.txt", "sizeBytes": 6_200_000,
                "category": "Statute / Regulation", "addedAt": "Pre-mapped"}],
     "updatedAt": "Pre-mapped"},
]

ACTIVE: dict[str, str] = {}                  # matter id -> running map job id (this process only)
_REAPPLYING: set[str] = set()                # matters whose review is being re-applied (this process only)
PATTERN_KINDS = frozenset(k for k, _ in redact.PATTERNS)
MAX_EDIT_OPS = 50
OCR_ACTIVE: dict[str, threading.Thread] = {}  # matter id -> its OCR worker (this process only)
_ocr_cancel: dict[str, threading.Event] = {}  # set when the matter is deleted, so its worker stops
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class MatterError(Exception):
    """A refusal with an HTTP status for the server to pass on."""

    def __init__(self, http_status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = http_status, message, extra


# ------------------------------------------------------------------ storage helpers

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def lock(mid: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(mid, threading.Lock())


def _folder(mid: str) -> Path:
    if not isinstance(mid, str) or not MATTER_ID.match(mid):
        raise MatterError(404, "not found")
    base = MATTERS_DIR.resolve()
    p = (MATTERS_DIR / mid).resolve()
    if p.parent != base:
        raise MatterError(404, "not found")
    return p


def _inside(folder: Path, rel: str) -> Path:
    p = (folder / rel).resolve()
    if folder not in p.parents:
        raise MatterError(400, "bad path")
    return p


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _load(mid: str) -> dict:
    p = _folder(mid) / "matter.json"
    if not p.is_file():
        raise MatterError(404, "not found")
    return json.loads(p.read_text(encoding="utf-8"))


def _save(m: dict) -> None:
    _write_json(_folder(m["id"]) / "matter.json", m)


def _refuse_if_active(mid: str) -> None:
    """409 while a job runs or a review is being re-applied. Call it under lock(mid)."""
    if mid in ACTIVE:
        raise MatterError(409, "this matter is being mapped; wait for it to finish", job=ACTIVE[mid])
    if mid in _REAPPLYING:
        raise MatterError(409, "busy", reason="the redaction is being updated; wait a moment")


# ------------------------------------------------------------------ validation and wire format

def _clean_str(value, field: str, max_len: int, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise MatterError(400, f"{field} must be text")
    value = " ".join(value.split()) if field != "description" else value.strip()
    if required and not value:
        raise MatterError(400, f"{field} is required")
    if len(value) > max_len:
        raise MatterError(400, f"{field} is longer than {max_len} characters")
    return value


def validate_entities(value) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 200:
        raise MatterError(400, "entities must be a list of at most 200 items")
    out = []
    for n, e in enumerate(value, 1):
        if not isinstance(e, dict):
            raise MatterError(400, f"entities[{n}] must be an object")
        name = _clean_str(e.get("name"), f"entities[{n}].name", 200, required=True)
        kind = str(e.get("kind") or "").upper()
        if kind not in ENTITY_KINDS:
            raise MatterError(400, f"entities[{n}].kind must be one of {', '.join(ENTITY_KINDS)}")
        aliases_in = e.get("aliases") or []
        if not isinstance(aliases_in, list):
            raise MatterError(400, f"entities[{n}].aliases must be a list")
        aliases = []
        for a in aliases_in:
            if not isinstance(a, str):
                raise MatterError(400, f"entities[{n}].aliases must be text")
            a = " ".join(a.split())
            if len(a) >= 2 and a.lower() != name.lower() and a not in aliases:
                aliases.append(a[:200])
        out.append({"name": name, "kind": kind, "aliases": aliases})
    return out


def _norm_term(s: str) -> str:
    return " ".join(s.split()).lower()


def validate_never_redact(value) -> list[str]:
    """The "kept as written" list: values the user chose to leave as they are, of any kind."""
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 200:
        raise MatterError(400, "neverRedact must be a list of at most 200 terms")
    out, seen = [], set()
    for n, t in enumerate(value, 1):
        if not isinstance(t, str):
            raise MatterError(400, f"neverRedact[{n}] must be text")
        t = " ".join(t.split())
        if not 2 <= len(t) <= MAX_EXACT_LEN:
            raise MatterError(400, f"neverRedact[{n}] must be 2 to {MAX_EXACT_LEN:,} characters")
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    if sum(map(len, out)) > MAX_EXACT_TOTAL:
        raise MatterError(400, "Too much kept text; remove some entries")
    return out


MAX_EXACT_LEN = 5_000
MAX_EXACT_ITEMS = 200
MAX_EXACT_TOTAL = 100_000          # characters; with the byte limit, keeps a PATCH well under the server's body limit
MAX_EXACT_BYTES = 180_000


def _exact_text(value) -> str:
    """Text to redact exactly as it is written. Only the ends are trimmed: spaces and line breaks inside it count."""
    if not isinstance(value, str):
        raise MatterError(400, "an exact redaction must be text")
    value = value.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "").strip()
    if not 2 <= len(value) <= MAX_EXACT_LEN:
        raise MatterError(400, f"an exact redaction must be 2 to {MAX_EXACT_LEN:,} characters")
    if not any(c.isalnum() for c in value):
        raise MatterError(400, "an exact redaction needs at least one letter or number")
    return value


def validate_exact(value) -> list[str]:
    """The matter's exact redactions: literal text, redacted wherever it appears."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise MatterError(400, "exactRedactions must be a list")
    out = list(dict.fromkeys(_exact_text(v) for v in value))
    if len(out) > MAX_EXACT_ITEMS or sum(map(len, out)) > MAX_EXACT_TOTAL \
            or sum(len(json.dumps(v, ensure_ascii=False).encode("utf-8")) for v in out) > MAX_EXACT_BYTES:
        raise MatterError(400, "Too much exact redaction text; remove some entries, or redact a shorter phrase instead")
    return out


def check_kept_terms(entities: list[dict], never: list[str]) -> None:
    """The kept-as-written list must not hold anything on the Redaction list."""
    listed = {_norm_term(a) for e in entities for a in [e["name"]] + list(e.get("aliases", []))}
    for t in never:
        if _norm_term(t) in listed:
            raise MatterError(422, f"'{t}' is on the Redaction list; remove it there first.")


def from_wire(body: dict, partial: bool) -> dict:
    """POST/PATCH body (camelCase) -> validated snake_case fields."""
    if not isinstance(body, dict):
        raise MatterError(400, "expected a JSON object")
    out = {}
    if not partial or "name" in body:
        out["name"] = _clean_str(body.get("name"), "name", 200, required=True)
    if not partial or "matterNumber" in body:
        out["matter_number"] = _clean_str(body.get("matterNumber"), "matterNumber", 100)
    if not partial or "description" in body:
        out["description"] = _clean_str(body.get("description"), "description", 2000)
    if not partial or "entities" in body:
        out["entities"] = validate_entities(body.get("entities"))
    if not partial or "neverRedact" in body:
        out["never_redact"] = validate_never_redact(body.get("neverRedact"))
    for k in ("pinned", "archived"):
        if k in body:
            if not isinstance(body[k], bool):
                raise MatterError(400, f"{k} must be true or false")
            out[k] = body[k]
    if "exactRedactions" in body:
        out["exact_redactions"] = validate_exact(body.get("exactRedactions"))
    return out


def _estimate(m: dict) -> int:
    if m.get("estimated_tokens"):
        return m["estimated_tokens"]
    return math.ceil(sum(f.get("chars", 0) for f in m.get("files", [])) / CHARS_PER_TOKEN)


def to_wire(m: dict) -> dict:
    return {
        "id": m["id"], "name": m["name"], "matterNumber": m.get("matter_number") or None,
        "kind": "client_matter", "description": m.get("description", ""),
        "entities": m.get("entities", []), "neverRedact": m.get("never_redact") or [],
        "exactRedactions": m.get("exact_redactions") or [],
        "createdAt": m.get("created_at"), "updatedAt": m.get("updated_at"),
        "mapStatus": m.get("map_status", "pending"), "mapError": m.get("map_error"),
        "mappedAt": m.get("mapped_at"), "outboundChars": m.get("outbound_chars"),
        "estimatedTokens": _estimate(m), "inputTokens": m.get("input_tokens"),
        "activeJobId": ACTIVE.get(m["id"]),
        "ocrActive": ocr_active(m),
        "review": _review_summary(m["id"]),
        "hasMap": (_folder(m["id"]) / "map.json").is_file(),
        **dict(zip(("askable", "askableReason"), askable(m)[:2])),
        "pinned": bool(m.get("pinned")), "archived": bool(m.get("archived")),
        "intake": intake.to_wire(m.get("intake")), "questions": m.get("map_questions") or [],
        "paused": bool(m.get("map_paused")),
        "files": [{"id": f["id"], "name": f["name"], "sizeBytes": f["size_bytes"], "category": f["category"],
                   "ext": f["ext"], "chars": f["chars"], "addedAt": f["added_at"],
                   "skipRedaction": bool(f.get("skip_redaction")), "intake": bool(f.get("intake")),
                   "textStatus": text_status(f), "textError": f.get("text_error"), "ocr": _ocr_wire(f)}
                  for f in m.get("files", [])],
    }


def text_status(f: dict) -> str:
    """"ready", "reading" (OCR running or queued) or "failed". Files from before OCR existed are ready."""
    return f.get("text_status") or "ready"


def _ocr_wire(f: dict) -> dict | None:
    o = f.get("ocr")
    if not isinstance(o, dict):
        return None
    return {"pagesOcr": len(o.get("pages") or []), "pagesTotal": o.get("total"), "done": o.get("done", 0),
            "lowConfidence": o.get("low_confidence", 0), "flagged": o.get("flagged", 0),
            "reviewed": o.get("reviewed", 0),
            "check": o.get("check"), "checkReason": o.get("check_reason")}


def ocr_active(m: dict) -> bool:
    """A file is being read, or its OCR check is waiting for a worker that is running."""
    files = m.get("files", [])
    if any(text_status(f) == "reading" for f in files):
        return True
    return m["id"] in OCR_ACTIVE and any((f.get("ocr") or {}).get("check") == "pending" for f in files)


# ------------------------------------------------------------------ asking questions over a matter

def corpus_manifest(folder: Path) -> dict | None:
    """corpus.json, if it and corpus.txt are both there and it parses; else None."""
    try:
        if not (folder / "corpus.txt").is_file():
            return None
        data = json.loads((folder / "corpus.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def askable(m: dict) -> tuple[bool, str | None, int]:
    """Can a question be asked over this matter now? (ok, reason, HTTP status for a refusal).
    Cheap: existence and the map hash only. The full integrity check is run_branches.Doc.from_matter."""
    mid = m["id"]
    folder = _folder(mid)
    status = m.get("map_status", "pending")
    has_map = (folder / "map.json").is_file() and (folder / "map.index.json").is_file()
    if mid in ACTIVE or status in ("mapping", "sending"):
        return False, "Mapping in progress.", 409
    if any(text_status(f) != "ready" for f in m.get("files", [])):
        return False, "A file is still being read (OCR), or could not be read.", 409
    if status == "awaiting_review":
        return False, "Waiting for your approval.", 409
    if status == "failed":
        return False, "Mapping failed: map again.", 409
    if status == "needs_remap" and has_map:
        return False, "Files changed since the map: map again.", 409
    if status != "mapped" or not has_map:
        return False, "Not mapped yet.", 409
    man = corpus_manifest(folder)
    if man is None or man.get("map_hash") != m.get("map_hash"):
        return False, "Map again to ask questions.", 409
    return True, None, 200


def _anchor_concepts(index: dict, entries: list, text: str | None = None) -> None:
    """Give each concept built from a map entry the nodes the entry itself points to, so a concept whose
    keywords are paraphrases (absent from the text) is not dropped. Text hits stay first."""
    by_label = {c["label"].lower(): c for c in index.get("concepts", [])}
    resolver = bi.Resolver("contract", index["nodes"], text)
    for x in bi.locate_entries(resolver, entries):
        c = by_label.get(" ".join(str(x["entry"].get("topic") or "").split()).lower())
        if c is None:
            continue
        targets = [n for n in [x["node"]] + [n for _, n in x["mods"]] if n is not None]
        have = {int(n) for n, _ in c["nodes"]}
        for t in targets:
            if t not in have:
                c["nodes"].append([t, 1])
                have.add(t)


def concepts_from_entries(entries: list) -> list[dict]:
    out = []
    for e in entries or []:
        if isinstance(e, dict) and isinstance(e.get("topic"), str) and e["topic"].strip():
            kws = [k for k in e.get("keywords") or [] if isinstance(k, str)]
            out.append({"label": e["topic"], "variants": kws, "plain": [e["topic"]], "acronyms": []})
    return out


def refresh_index(folder: Path, mid: str) -> bool:
    """Rebuild an index written by an older version from the frozen corpus and the saved map. Local
    only: nothing is sent. Damaged files are left for Doc.from_matter to report. Call under lock(mid)."""
    try:
        index = json.loads((folder / "map.index.json").read_text(encoding="utf-8"))
        if index.get("version") == bi.INDEX_VERSION:
            return False
        data = (folder / "corpus.txt").read_bytes()
        if hashlib.sha256(data).hexdigest() != json.loads((folder / "corpus.json").read_text(encoding="utf-8")).get("sha256"):
            return False
        v1 = json.loads((folder / "map.json").read_text(encoding="utf-8"))
        text = data.decode("utf-8")
    except (OSError, ValueError, AttributeError):
        return False
    entries = v1.get("entries") or []
    index = bi.build_from("contract", text, v1, concepts_from_entries(entries), doc_id=mid)
    _anchor_concepts(index, entries, text)
    _write_json(folder / "map.index.json", index)
    return True


# ------------------------------------------------------------------ matters

def list_matters() -> list[dict]:
    out = []
    if MATTERS_DIR.is_dir():
        for p in MATTERS_DIR.iterdir():
            if MATTER_ID.match(p.name) and (p / "matter.json").is_file():
                try:
                    out.append(json.loads((p / "matter.json").read_text(encoding="utf-8")))
                except (OSError, json.JSONDecodeError):
                    continue
    out.sort(key=lambda m: m.get("created_at") or "", reverse=True)
    return out


def get(mid: str) -> dict:
    return _load(mid)


def create(fields: dict) -> dict:
    check_kept_terms(fields.get("entities", []), fields.get("never_redact", []))
    mid = f"m-{uuid.uuid4().hex[:12]}"
    now = _now()
    m = {"id": mid, "name": fields["name"], "matter_number": fields.get("matter_number", ""),
         "kind": "client_matter",
         "description": fields.get("description") or "Private client matter — redacted locally before Savant mapping.",
         "entities": fields.get("entities", []), "never_redact": fields.get("never_redact", []),
         "exact_redactions": fields.get("exact_redactions", []),
         "created_at": now, "updated_at": now,
         "map_status": "pending", "map_error": None, "map_hash": None, "mapped_at": None,
         "outbound_chars": None, "estimated_tokens": None, "input_tokens": None, "files": []}
    with lock(mid):
        _folder(mid).mkdir(parents=True, exist_ok=False)
        _save(m)
    return m


def update(mid: str, fields: dict) -> dict:
    with lock(mid):
        _refuse_if_active(mid)
        m = _load(mid)
        check_kept_terms(fields.get("entities", m.get("entities", [])),
                         fields.get("never_redact", m.get("never_redact") or []))
        changes_text = (any(k in fields and fields[k] != m.get(k) for k in ("entities", "matter_number"))
                        or any(k in fields and fields[k] != (m.get(k) or [])
                               for k in ("never_redact", "exact_redactions")))
        m.update(fields)
        if "name" in fields:
            _rename_intake(mid, m)
        if changes_text:
            _drop_review(mid, m)
        m["updated_at"] = _now()
        _save(m)
        return m


def _rename_intake(mid: str, m: dict) -> None:
    """The file of answers is named after the matter, also in the record of what was mapped."""
    f = next((f for f in m["files"] if f.get("intake")), None)
    if f is None:
        return
    f["name"] = intake.file_name(m["name"])
    folder = _folder(mid)
    man = corpus_manifest(folder)
    for x in (man or {}).get("files") or []:
        if x.get("id") == f["id"] and x.get("name") != f["name"]:
            x["name"] = f["name"]
            _write_json(folder / "corpus.json", man)


def delete(mid: str) -> None:
    with lock(mid):
        _refuse_if_active(mid)
        folder = _folder(mid)
        if not (folder / "matter.json").is_file():
            raise MatterError(404, "not found")
        _ocr_cancel.setdefault(mid, threading.Event()).set()   # a running OCR worker stops, writing nothing
        shutil.rmtree(folder)
        if mid not in OCR_ACTIVE:
            _ocr_cancel.pop(mid, None)
    with _locks_guard:
        _locks.pop(mid, None)


def recover_stale() -> int:
    """Run once at server start. A matter left 'mapping' or 'sending' by a previous process is not;
    half-written or superseded preparation folders are removed."""
    n = 0
    for m in list_matters():
        mid = m["id"]
        if mid in ACTIVE:
            continue
        with lock(mid):
            m = _load(mid)
            _clean_review_dir(mid)
            if mid not in OCR_ACTIVE and _recover_ocr_files(mid, m):
                _save(m)                       # not counted: OCR resumes when the server starts its worker
            st = m.get("map_status")
            if st == "mapping":
                _drop_review(mid, m)
                m["map_error"] = "interrupted (server restarted)"
            elif st == "sending":
                rev = current_review(mid)
                if rev and rev["matter_hash"] == matter_hash(m, rev["names_model"]) and _prompt_ok(mid, rev):
                    m["map_status"] = "awaiting_review"
                else:
                    _drop_review(mid, m)
                m["map_error"] = "The previous send was interrupted and may or may not have reached Savant."
            elif st == "awaiting_review" and not current_review(mid):
                _drop_review(mid, m)
            else:
                continue
            _save(m)
            n += 1
    return n


def _recover_ocr_files(mid: str, m: dict) -> bool:
    """Files left 'reading' by a previous process start again from the first page; one whose original is
    gone cannot be read. True if anything changed."""
    changed = False
    folder = _folder(mid)
    for f in m.get("files", []):
        if text_status(f) != "reading":
            continue
        if not _inside(folder, f"files/{f['id']}{f['ext']}").is_file():
            f["text_status"], f["text_error"] = "failed", "The original file is missing; remove it and add it again."
        else:
            f.setdefault("ocr", {})["done"] = 0
        changed = True
    return changed


def pending_ocr_matters() -> list[str]:
    """Matters with a file to read or an OCR check to run: the server starts their workers at start-up."""
    return [m["id"] for m in list_matters()
            if any(text_status(f) == "reading" or ((f.get("ocr") or {}).get("check") == "pending"
                                                    and text_status(f) == "ready") for f in m.get("files", []))]


# ------------------------------------------------------------------ files

def clean_filename(name) -> str:
    if not isinstance(name, str):
        raise MatterError(400, "file name is required")
    name = PureWindowsPath(PurePosixPath(name).name).name
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    if not name or name in (".", ".."):
        raise MatterError(400, "file name is required")
    return name[:200]


def file_ext(name: str) -> str:
    ext = Path(name).suffix.lower()
    if ext not in EXTENSIONS:
        raise MatterError(415, f"unsupported file type {ext or '(none)'}; use {', '.join(EXTENSIONS)}")
    return ext


def infer_category(name: str) -> str:
    """Same filename rules as inferCategory in app/web/src/lib/matters.ts."""
    lower = name.lower()
    if re.search(r"(agreement|contract|msa|nda|lease|deed|schedule)", lower):
        return "Contract / Agreement"
    if re.search(r"(complaint|motion|order|pleading|brief|answer)", lower):
        return "Pleadings & Motions"
    if re.search(r"(exhibit|discovery|deposition|production|email|statement)", lower):
        return "Discovery / Exhibits"
    if re.search(r"(act|statute|code|cfr|reg|bill)", lower):
        return "Statute / Regulation"
    return "Research & Authorities"


def check_category(category) -> str | None:
    if category in (None, ""):
        return None
    if category not in CATEGORIES:
        raise MatterError(400, f"category must be one of: {'; '.join(CATEGORIES)}")
    return category


class _TextFromHTML(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article",
             "table", "ul", "ol", "blockquote", "pre", "title"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _normalise_text(text: str) -> str:
    """The clean-up every extracted text gets, whether it came from a text layer or from OCR."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _pdf_pages(data: bytes) -> tuple[list[str], list]:
    """pypdf's text for each page, and the pages. Raises MatterError 422 for an unreadable PDF."""
    try:
        import pypdf
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise MatterError(422, "the PDF is encrypted; save an unencrypted copy and upload that")
        pages = list(reader.pages)
        return [(page.extract_text() or "") for page in pages], pages
    except MatterError:
        raise
    except Exception as exc:  # noqa: BLE001 - any pypdf failure means unreadable
        raise MatterError(422, f"the PDF could not be read ({type(exc).__name__})") from None


def extract_text(data: bytes, ext: str) -> str:
    """Plain text from an uploaded file that needs no OCR, on this machine. Raises MatterError 415/422."""
    ext = ext.lower()
    if ext in (".txt", ".md"):
        text = _decode(data)
    elif ext == ".pdf":
        text = "\n".join(_pdf_pages(data)[0])
    elif ext == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                try:
                    info = zf.getinfo("word/document.xml")
                except KeyError:
                    raise MatterError(422, "not a Word document (word/document.xml is missing)") from None
                if info.file_size > MAX_DOCX_XML_BYTES:
                    raise MatterError(422, "the Word document's text part is too large")
                xml = zf.read(info)
            root = ElementTree.fromstring(xml)
        except MatterError:
            raise
        except (zipfile.BadZipFile, ElementTree.ParseError, OSError, ValueError) as exc:
            raise MatterError(422, f"the Word document could not be read ({type(exc).__name__})") from None
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paras = []
        for p in root.iter(f"{w}p"):
            bits = []
            for el in p.iter():
                if el.tag == f"{w}t" and el.text:
                    bits.append(el.text)
                elif el.tag == f"{w}tab":
                    bits.append("\t")
                elif el.tag in (f"{w}br", f"{w}cr"):
                    bits.append("\n")
            paras.append("".join(bits))
        text = "\n".join(paras)
    elif ext in (".html", ".htm", ".xml"):
        parser = _TextFromHTML()
        parser.feed(_decode(data))
        parser.close()
        text = "".join(parser.parts)
    else:
        raise MatterError(415, f"unsupported file type {ext}")
    text = _normalise_text(text)
    if not text:
        raise MatterError(422, "no extractable text: the file is empty")
    return text + "\n"


def classify(data: bytes, ext: str) -> tuple[str, Any]:
    """("text", text) for a file read now, or ("needs_ocr", {"kind", "pages", "total"}) for one that
    needs OCR: an image, or a PDF with a page that is a picture, has almost no text, or has a broken text
    layer. A PDF that needs no OCR is extracted exactly as before."""
    ext = ext.lower()
    if ext in ocr.IMAGE_EXTENSIONS:
        return "needs_ocr", {"kind": "image"}
    if ext != ".pdf":
        return "text", extract_text(data, ext)
    texts, pages = _pdf_pages(data)
    flags = []
    for page, text in zip(pages, texts):
        try:
            flags.append(ocr.needs_ocr(page, text))
        except Exception:  # noqa: BLE001 - a page whose structure cannot be checked keeps its text layer
            flags.append(False)
    if any(flags):
        return "needs_ocr", {"kind": "pdf", "pages": [i for i, f in enumerate(flags) if f], "total": len(pages)}
    text = _normalise_text("\n".join(texts))
    if not text:
        raise MatterError(422, "no extractable text: the PDF's pages are blank")
    return "text", text + "\n"


def _ocr_required(kind: str, st: dict) -> MatterError:
    if not st["platform_supported"]:
        msg = (f"OCR is not available on this kind of computer ({st['reason']}), so scanned or image-only "
               "files can't be read.")
    elif kind == "image":
        msg = "Images need OCR to be read. Turn on OCR in Settings to read it."
    else:
        msg = ("This PDF has no readable text: its pages are images (it was scanned, or printed to PDF as "
               "pictures). Turn on OCR in Settings to read it.")
    return MatterError(422, msg, code="ocr_required", ocr=st)


def _ocr_plan(found: dict, data: bytes) -> dict:
    """Every check a file needing OCR must pass before anything is written. Raises MatterError 422."""
    st = ocr.status()
    if not st["available"]:
        raise _ocr_required(found["kind"], st)
    if found["kind"] == "image":
        try:
            n = ocr.probe_image(data)
        except ocr.OCRError as exc:
            raise MatterError(422, str(exc)) from None
        pages, total = list(range(n)), n
    else:
        pages, total = found["pages"], found["total"]
    if len(pages) > ocr.MAX_OCR_PAGES:
        raise MatterError(422, f"This file has {len(pages)} pages to read; the limit is {ocr.MAX_OCR_PAGES}. "
                               "Split it and add the parts.")
    return {"pages": pages, "done": 0, "total": total, "check": "pending"}


def add_file(mid: str, filename: str, data: bytes, category: str | None) -> tuple[dict, dict, bool]:
    """Store an upload after extracting its text. Returns (file, matter, duplicate). A file that needs
    OCR is stored with text_status "reading"; ensure_ocr_worker(mid) then reads it in the background."""
    name = clean_filename(filename)
    ext = file_ext(name)
    category = check_category(category) or infer_category(name)
    sha = hashlib.sha256(data).hexdigest()
    with lock(mid):
        _refuse_if_active(mid)
        m = _load(mid)
        for f in m["files"]:
            if f["sha256"] == sha:
                return f, m, True
        kind, found = classify(data, ext)     # before anything is written
        plan = _ocr_plan(found, data) if kind == "needs_ocr" else None
        folder = _folder(mid)
        fid = f"f-{sha[:16]}"
        raw_path = _inside(folder, f"files/{fid}{ext}")
        text_path = _inside(folder, f"text/{fid}.txt")
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            raw_path.write_bytes(data)
            f = {"id": fid, "name": name, "size_bytes": len(data), "sha256": sha, "category": category,
                 "ext": ext, "chars": 0 if plan else len(found), "added_at": _now()}
            if plan:
                f["text_status"], f["ocr"] = "reading", plan
            else:
                _write_text(text_path, found)
            m["files"].append(f)
            _drop_review(mid, m)
            m["updated_at"] = f["added_at"]
            _save(m)
        except Exception:
            raw_path.unlink(missing_ok=True)
            text_path.unlink(missing_ok=True)
            raise
        return f, m, False


def set_intake(mid: str, body) -> dict:
    """Save the answers to the opening questions and rebuild the document made from them. Part-answered
    is fine to save; begin_map refuses until every question is answered or skipped."""
    with lock(mid):
        _refuse_if_active(mid)
        m = _load(mid)
        old = m.get("intake") or {}
        try:
            saved = intake.validate(body, old.get("followups"))
        except ValueError as exc:
            raise MatterError(400, str(exc)) from None
        if all(saved[k] == old.get(k) for k in saved):
            return m
        return _write_intake(mid, m, {**old, **saved})


def answer_map_questions(mid: str, body) -> dict:
    """The user's replies to the questions the last map raised. Answers are added to the document of answers,
    so Savant must go on with them; skipping them all changes nothing that was already mapped."""
    with lock(mid):
        _refuse_if_active(mid)
        m = _load(mid)
        if not m.get("map_questions"):
            raise MatterError(409, "there are no questions to answer")
        try:
            replies = intake.reply(m["map_questions"], body)
        except ValueError as exc:
            raise MatterError(400, str(exc)) from None
        old = m.get("intake") or {}
        saved = {**old, "followups": (old.get("followups") or []) + replies}
        paused = m.pop("map_paused", False)                     # Savant has not written the map yet
        m["map_questions"] = []
        if paused or any(q["answer"] for q in replies):
            return _write_intake(mid, m, saved)
        m["intake"], m["updated_at"] = saved, _now()
        _save(m)
        return m


def answers_text(mid: str) -> tuple[str, str]:
    """(file name, text) of the user's answers, to export."""
    m = _load(mid)
    text = intake.document(m.get("intake") or {})
    if not text:
        raise MatterError(404, "no question has been answered yet")
    return intake.file_name(m["name"]), text


def _write_intake(mid: str, m: dict, saved: dict) -> dict:
    """Store the answers and make the matter's file of them match. Caller holds the lock."""
    folder = _folder(mid)
    at = next((k for k, f in enumerate(m["files"]) if f.get("intake")), len(m["files"]))
    old = m["files"][at] if at < len(m["files"]) else None
    text = intake.document(saved)
    data = text.encode("utf-8")
    # Named from the matter too: a user's own upload with the same words must not share its files on disk.
    sha = hashlib.sha256(b"intake\0" + data).hexdigest()
    fid = f"f-{sha[:16]}"
    m["intake"] = saved
    m["updated_at"] = _now()
    if (old or {}).get("sha256") != (sha if text else None):
        if text:
            for rel in (f"files/{fid}.txt", f"text/{fid}.txt"):
                path = _inside(folder, rel)
                path.parent.mkdir(parents=True, exist_ok=True)
                _write_text(path, text)
            m["files"][at:at + 1] = [{"id": fid, "name": intake.file_name(m["name"]), "size_bytes": len(data),
                                      "sha256": sha, "category": intake.CATEGORY, "ext": ".txt", "chars": len(text),
                                      "added_at": m["updated_at"], "intake": True}]
        else:
            del m["files"][at]
        _drop_review(mid, m)
    _save(m)
    if old and old["id"] not in {f["id"] for f in m["files"]}:
        _inside(folder, f"files/{old['id']}.txt").unlink(missing_ok=True)
        _inside(folder, f"text/{old['id']}.txt").unlink(missing_ok=True)
    return m


def remove_file(mid: str, fid: str) -> dict:
    if not isinstance(fid, str) or not FILE_ID.match(fid):
        raise MatterError(404, "not found")
    with lock(mid):
        _refuse_if_active(mid)
        m = _load(mid)
        hit = next((f for f in m["files"] if f["id"] == fid), None)
        if hit is None:
            raise MatterError(404, "not found")
        if hit.get("intake"):
            raise MatterError(409, "this file is made from your answers; change or skip them instead")
        folder = _folder(mid)
        m["files"] = [f for f in m["files"] if f["id"] != fid]
        _drop_review(mid, m)
        m["updated_at"] = _now()
        _save(m)
        _inside(folder, f"files/{fid}{hit['ext']}").unlink(missing_ok=True)
        _inside(folder, f"text/{fid}.txt").unlink(missing_ok=True)
        _inside(folder, f"ocr/{fid}.json").unlink(missing_ok=True)
        return m


def set_file_redaction(mid: str, fid: str, skip) -> dict:
    """Choose whether a file is redacted (the default) or sent to Savant exactly as it is."""
    if not isinstance(fid, str) or not FILE_ID.match(fid):
        raise MatterError(404, "not found")
    if not isinstance(skip, bool):
        raise MatterError(400, "skipRedaction must be true or false")
    with lock(mid):
        _refuse_if_active(mid)
        m = _load(mid)
        hit = next((f for f in m["files"] if f["id"] == fid), None)
        if hit is None:
            raise MatterError(404, "not found")
        if skip and hit.get("intake"):
            raise MatterError(409, "your answers are always redacted")
        if bool(hit.get("skip_redaction")) == skip:
            return m                                    # no change: keep the review
        hit["skip_redaction"] = skip
        _drop_review(mid, m)
        m["updated_at"] = _now()
        _save(m)
        return m


# ------------------------------------------------------------------ OCR: background reading, then a check
#
# One worker thread per matter reads its "reading" files in upload order, one page at a time, then runs the
# local model's check over the OCR'd lines. It never takes ACTIVE, so uploads, removals and edits stay
# allowed. Before every write it re-checks, under the matter's lock, that the matter and the file still
# exist and the matter is not being deleted; it creates only text/ and ocr/ inside an existing folder, so a
# deleted matter is never recreated.
#
# matters/<id>/ocr/<file_id>.json:
#   {"engine", "pages": [{"page_index", "method": "text"|"ocr",
#                         "lines": [{"line_index", "text", "score", "flags": [...],
#                                    "box", "weak": {"text", "box"},    where it is on the page image, in pixels
#                                    "reviewed": true, "ocr_text"}]}]}   (0-based)
# "box" is missing in files read before it was stored. "weak" is the least certain part of a line read in
# several. "reviewed" is set once the user confirmed or corrected the line; "ocr_text" is then what OCR read,
# when the user changed it ("text" is "" for a line the user removed).

OCR_PAGE_READER: Callable | None = None       # tests: (data, ext, indices) -> iterator of (index, [ocr.Line])
CHECK_CHUNK = 60
MAX_OCR_LINE = 2000                           # characters in a line the user corrects
CHECK_SYSTEM = ("You check text that OCR read from scanned pages. Almost every line is correct. Find words that "
                'OCR misread: wrong letters or digits inside a word (for example "Supp1ier", "agreernent", "tbe", '
                '"0ctober", "part!es"), or one word wrongly split ("pay ment"). Names, email and web addresses, '
                "dates, numbers and codes are not errors. Do not correct anything. Answer only with a JSON object: "
                '{"flagged": [{"n": line number, "word": "the misread word exactly as written"}]}, or '
                '{"flagged": []} if there are none.')
_ADDRESS = re.compile(r"(https?://|www\.|@|\.(?:com|org|net|gov|edu)\b)", re.I)


def word_counts(lines: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in lines:
        for tok in line.split():
            t = tok.strip(".,;:\"'()[]!?").lower()
            if t:
                counts[t] = counts.get(t, 0) + 1
    return counts


def plausible_misread(line: str, word, counts: dict[str, int] | None = None) -> bool:
    """Keep a flag from the local model only when the word it names is really in the line and could be an
    OCR misreading. A small model otherwise flags names, addresses, dates and ordinary words on lines read
    correctly (on real scanned emails, 26-55 of 353 correct lines). counts: how often each word occurs in
    the file; a misreading is rarely repeated exactly, so a word seen twice is taken as real."""
    if not isinstance(word, str):
        return False
    w = word.strip().strip(".,;:\"'()[]")
    if len(w) < 2 or w not in line:
        return False
    if any(w in tok and _ADDRESS.search(tok) for tok in line.split()):
        return False                                    # inside a web or email address
    if re.fullmatch(r"[\d\s.,:/$%#()+-]+", w) or not re.search(r"[A-Za-z]", w):
        return False                                    # a number, date, time or amount
    if re.search(r"[A-Za-z][0-9!|]|[0-9!|][A-Za-z]", w):
        return True                                     # Supp1ier, 0ctober, part!es
    if " " in w:
        return True                                     # a word split in two: "pay ment"
    if w[0].isupper():
        return False                                    # a capitalised word is most likely a name
    if counts and counts.get(w.lower(), 0) >= 2:
        return False                                    # seen elsewhere in the file: a real word
    first = line.split()[0].strip(".,;:\"'()[]!?") if line.split() else ""
    return w != first                                   # a lowercase first word continues a sentence


def _read_ocr_pages(data: bytes, ext: str, indices: list[int]):
    """(page index, lines) for each page or frame to OCR, in order."""
    if ext in ocr.IMAGE_EXTENSIONS:
        wanted = set(indices)
        for n, frame in enumerate(ocr.image_frames(data)):
            if n in wanted:
                yield n, ocr.ocr_image(frame)
        return
    with ocr.pdf_renderer(data) as render:
        for i in indices:
            yield i, ocr.ocr_image(render(i))


def _default_check_model():
    """The app's local model through Ollama, or None when Ollama or the model is not there."""
    import urllib.request
    import config
    import run_branches as rb
    import run_local as rl
    name, host = config.local_model(), config.ollama_host()
    try:
        with urllib.request.urlopen(f"{host}/api/tags", timeout=5) as resp:
            names = {x.get("name") for x in json.load(resp).get("models", [])}
        if name not in names and f"{name}:latest" not in names:
            return None
        return rb.Model(name, host, 8192, show_fn=rl.ollama_show)
    except Exception:  # noqa: BLE001
        return None


OCR_CHECK_MODEL_FACTORY: Callable[[], Any] = _default_check_model
# Ollama can be slow to answer while it loads or runs a model; try again before skipping the check.
CHECK_MODEL_RETRY_DELAYS: tuple[float, ...] = (3.0, 10.0)


def ensure_ocr_worker(mid: str) -> None:
    """Start the matter's OCR worker unless one is running (it picks up new files itself) or the matter is
    being deleted."""
    lk = lock(mid)
    with lk:
        ev = _ocr_cancel.get(mid)
        if ev is not None and ev.is_set():
            return
        t = OCR_ACTIVE.get(mid)
        if t is not None and t.is_alive():
            return
        cancel = _ocr_cancel.setdefault(mid, threading.Event())
        t = threading.Thread(target=_ocr_worker, args=(mid, lk, cancel), daemon=True, name=f"ocr-{mid}")
        OCR_ACTIVE[mid] = t
        t.start()


def _entry(m: dict, fid: str) -> dict | None:
    return next((f for f in m.get("files", []) if f["id"] == fid), None)


def _still_there(mid: str, cancel: threading.Event, fid: str | None = None, status: str | None = None):
    """The matter (and the file, in this status), if OCR should still write; else None. Caller holds the
    lock."""
    if cancel.is_set():
        return None
    try:
        if not (_folder(mid) / "matter.json").is_file():
            return None
        m = _load(mid)
    except (MatterError, OSError, ValueError):
        return None
    if fid is not None:
        f = _entry(m, fid)
        if f is None or (status is not None and text_status(f) != status):
            return None
    return m


def _write_inside(mid: str, sub: str, name: str, text: str) -> None:
    """Write matters/<id>/<sub>/<name>, creating only <sub>: never the matter folder itself."""
    folder = _folder(mid)
    (folder / sub).mkdir(exist_ok=True)
    _write_text(_inside(folder, f"{sub}/{name}"), text)


def _ocr_worker(mid: str, lk: threading.Lock, cancel: threading.Event) -> None:
    me = threading.current_thread()
    try:
        while True:
            with lk:
                m = _still_there(mid, cancel)
                if m is None:
                    return
                job = next((f for f in m["files"] if text_status(f) == "reading"), None)
                check = None if job else next(
                    (f for f in m["files"] if text_status(f) == "ready"
                     and (f.get("ocr") or {}).get("check") == "pending"), None)
                if job is None and check is None:
                    if OCR_ACTIVE.get(mid) is me:       # deciding and leaving under the lock: no lost upload
                        OCR_ACTIVE.pop(mid, None)
                    return
            if job is not None:
                _ocr_one(mid, lk, cancel, job)
            else:
                _check_one(mid, lk, cancel, check)
    except Exception as exc:  # noqa: BLE001 - a worker must never die silently with files left reading
        print(f"OCR worker for {mid} stopped: {type(exc).__name__}: {exc}", flush=True)
    finally:
        with lk:
            if OCR_ACTIVE.get(mid) is me:
                OCR_ACTIVE.pop(mid, None)
            if mid not in OCR_ACTIVE:
                _ocr_cancel.pop(mid, None)


def _fail_file(mid: str, lk, cancel, fid: str, message: str) -> None:
    with lk:
        m = _still_there(mid, cancel, fid, "reading")
        if m is None:
            return
        f = _entry(m, fid)
        f["text_status"], f["text_error"] = "failed", message
        f.get("ocr", {})["check"] = None
        m["updated_at"] = _now()
        _save(m)


def _marks(ln) -> dict:
    """Where an ocr.Line sits on its page image, for its row in ocr/<id>.json."""
    out = {}
    if ln.box:
        out["box"] = [round(v) for v in ln.box]
    if ln.weakest and ln.score < ocr.LOW_CONFIDENCE:
        out["weak"] = {"text": ln.weakest[0], "box": [round(v) for v in ln.weakest[1]]}
    return out


def _ocr_one(mid: str, lk, cancel, f: dict) -> None:
    fid, ext = f["id"], f["ext"]
    plan = f.get("ocr") or {}
    indices = [int(i) for i in plan.get("pages") or []]
    try:
        data = _inside(_folder(mid), f"files/{fid}{ext}").read_bytes()
    except OSError:
        return _fail_file(mid, lk, cancel, fid, "The original file is missing; remove it and add it again.")
    page_lines: dict[int, list] = {}
    try:
        texts = _pdf_pages(data)[0] if ext == ".pdf" else []
        reader = OCR_PAGE_READER or _read_ocr_pages
        for done, (i, lines) in enumerate(reader(data, ext, indices), 1):
            page_lines[i] = lines
            with lk:
                m = _still_there(mid, cancel, fid, "reading")
                if m is None:
                    return                      # removed, or the matter deleted: write nothing
                _entry(m, fid)["ocr"]["done"] = done
                _save(m)
        total = len(texts) if ext == ".pdf" else len(indices)
        pages, parts, low = [], [], 0
        for i in range(total):
            if i in page_lines:
                lines = page_lines[i]
                parts.append(ocr.lines_to_text(lines))
                rows = []
                for n, ln in enumerate(lines):
                    flags = ["low_confidence"] if ln.score < ocr.LOW_CONFIDENCE else []
                    low += bool(flags)
                    rows.append({"line_index": n, "text": ln.text, "score": round(float(ln.score), 4),
                                 "flags": flags, **_marks(ln)})
                pages.append({"page_index": i, "method": "ocr", "lines": rows})
            else:
                parts.append(texts[i] if i < len(texts) else "")
                pages.append({"page_index": i, "method": "text", "lines": []})
        text = _normalise_text("\n".join(parts))
    except MatterError as exc:
        return _fail_file(mid, lk, cancel, fid, exc.message)
    except Exception as exc:  # noqa: BLE001
        return _fail_file(mid, lk, cancel, fid, f"OCR failed: {exc}" if isinstance(exc, ocr.OCRError)
                          else f"OCR failed ({type(exc).__name__}: {exc})")
    if not text:
        return _fail_file(mid, lk, cancel, fid, "No text could be recognised in this file.")
    text += "\n"
    with lk:
        m = _still_there(mid, cancel, fid, "reading")
        if m is None:
            return
        _write_inside(mid, "text", f"{fid}.txt", text)
        _write_inside(mid, "ocr", f"{fid}.json",
                      json.dumps({"engine": ocr.ENGINE_NAME, "pages": pages}, indent=1, ensure_ascii=False))
        e = _entry(m, fid)
        e["text_status"], e["chars"] = "ready", len(text)
        e.pop("text_error", None)
        e["ocr"].update({"done": len(indices), "engine": ocr.ENGINE_NAME, "low_confidence": low, "flagged": low})
        m["updated_at"] = _now()
        _save(m)


def _skip_checks(mid: str, lk, cancel, reason: str, only: str | None = None) -> None:
    with lk:
        m = _still_there(mid, cancel)
        if m is None:
            return
        for f in m["files"]:
            o = f.get("ocr") or {}
            if o.get("check") == "pending" and (only is None or f["id"] == only):
                o["check"], o["check_reason"] = "skipped", reason
        _save(m)


def _load_sidecar(mid: str, fid: str) -> dict:
    return json.loads(_inside(_folder(mid), f"ocr/{fid}.json").read_text(encoding="utf-8"))


def _check_one(mid: str, lk, cancel, f: dict) -> None:
    """The local model flags OCR lines that look garbled. It never changes the text: text/<id>.txt is not
    touched, only flags in ocr/<id>.json."""
    import run_branches as rb
    fid = f["id"]
    if mid in ACTIVE:
        return _skip_checks(mid, lk, cancel, "mapping started")
    model = None
    for delay in (0.0, *CHECK_MODEL_RETRY_DELAYS):
        if delay and cancel.wait(delay):
            return
        try:
            model = OCR_CHECK_MODEL_FACTORY()
        except Exception:  # noqa: BLE001
            model = None
        if model is not None:
            break
    if model is None:
        return _skip_checks(mid, lk, cancel, "local model not running", only=fid)
    with lk:
        if _still_there(mid, cancel, fid, "ready") is None:
            return
        try:
            sidecar = _load_sidecar(mid, fid)
        except (OSError, ValueError, MatterError):
            sidecar = None
    if sidecar is None:
        return _skip_checks(mid, lk, cancel, "the OCR details are missing", only=fid)
    rows = [(p["page_index"], ln["line_index"], ln["text"]) for p in sidecar.get("pages", [])
            if p.get("method") == "ocr" for ln in p.get("lines", [])]
    counts = word_counts([text for _, _, text in rows])
    flagged: dict[tuple[int, int], str] = {}
    for start in range(0, len(rows), CHECK_CHUNK):
        with lk:
            m = _still_there(mid, cancel, fid, "ready")
            if m is None:
                return
            if any(text_status(x) == "reading" for x in m["files"]):
                return                          # new files are read first; this check runs again after
        if mid in ACTIVE:
            return _skip_checks(mid, lk, cancel, "mapping started")
        chunk = rows[start:start + CHECK_CHUNK]
        user = "\n".join(f"{n}: {text}" for n, (_, _, text) in enumerate(chunk, 1))
        try:
            reply = rb.strip_json(model.chat(CHECK_SYSTEM, user, json_mode=True, max_tokens=600, think=False,
                                             timeout=120))
        except Exception:  # noqa: BLE001 - a chunk that times out or fails keeps its confidence flags only
            continue
        found = reply.get("flagged") if isinstance(reply, dict) else None
        if not isinstance(found, list):
            continue
        for item in found:
            n = item.get("n") if isinstance(item, dict) else None
            if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(chunk) \
                    and plausible_misread(chunk[n - 1][2], item.get("word"), counts):
                flagged[chunk[n - 1][:2]] = item["word"].strip()
    with lk:
        m = _still_there(mid, cancel, fid, "ready")
        if m is None:
            return
        try:
            sidecar = _load_sidecar(mid, fid)
        except (OSError, ValueError):
            return
        count = 0
        for p in sidecar.get("pages", []):
            for ln in p.get("lines", []):
                key = (p["page_index"], ln["line_index"])
                if key in flagged and "model_check" not in ln["flags"] and not ln.get("reviewed"):
                    ln["flags"].append("model_check")
                    ln["suspect"] = flagged[key]
                count += bool(ln["flags"]) and not ln.get("reviewed")
        _write_inside(mid, "ocr", f"{fid}.json", json.dumps(sidecar, indent=1, ensure_ascii=False))
        o = _entry(m, fid)["ocr"]
        o.update({"check": "done", "flagged": count})
        o.pop("check_reason", None)
        _save(m)


def ocr_lines(mid: str, fid: str) -> list[dict]:
    """The lines of an OCR'd file to check (low confidence, or flagged by the local model), 1-based."""
    if not isinstance(fid, str) or not FILE_ID.match(fid):
        raise MatterError(404, "not found")
    m = _load(mid)
    if _entry(m, fid) is None:
        raise MatterError(404, "not found")
    out = []
    for p in _sidecar_or_404(mid, fid).get("pages", []):
        lines = p.get("lines", [])
        for n, ln in enumerate(lines):
            if not ln.get("flags"):
                continue
            row = {"page": p["page_index"] + 1, "line": ln["line_index"] + 1, "text": ln["text"],
                   "score": ln["score"], "flags": ln["flags"], "reviewed": bool(ln.get("reviewed")),
                   "before": next((x["text"] for x in reversed(lines[:n]) if x["text"]), None),
                   "after": next((x["text"] for x in lines[n + 1:] if x["text"]), None)}
            if ln.get("suspect"):
                row["suspect"] = ln["suspect"]
            if ln.get("weak"):
                row["weak"] = ln["weak"]["text"]
            if "ocr_text" in ln:
                row["ocrText"] = ln["ocr_text"]
            out.append(row)
    return out


def _sidecar_or_404(mid: str, fid: str) -> dict:
    try:
        return _load_sidecar(mid, fid)
    except (OSError, ValueError):
        raise MatterError(404, "this file was not read with OCR") from None


def _flagged_line(sidecar: dict, page: int, line: int) -> dict:
    """The flagged line at a 1-based page and line."""
    for p in sidecar.get("pages", []):
        for ln in p.get("lines", []):
            if (p["page_index"] + 1, ln["line_index"] + 1) == (page, line) and ln.get("flags"):
                return ln
    raise MatterError(404, "not found")


_relocated: dict[tuple[str, int], list[dict]] = {}     # (file id, page index) -> _marks of each line
_relocate_lock = threading.Lock()


def _relocate(fid: str, image, index: int, line_index: int, text: str) -> dict:
    """_marks of a line in a file read before positions were stored: read its page again, once."""
    with _relocate_lock:                        # several pictures of one page are asked for at once
        rows = _relocated.get((fid, index))
        if rows is None:
            rows = [{"text": ln.text, **_marks(ln)} for ln in ocr.ocr_image(image)]
            _relocated[(fid, index)] = rows
    row = rows[line_index] if line_index < len(rows) else {}
    return row if row.get("text") == text else {}


def ocr_line_image(mid: str, fid: str, page: int, line: int) -> bytes:
    """A PNG of a flagged line on its page, with the part OCR was unsure of outlined."""
    path, f = raw_file(mid, fid)
    ln = _flagged_line(_sidecar_or_404(mid, fid), page, line)
    try:
        image = ocr.page_image(path.read_bytes(), f["ext"], page - 1)
        marks = ln if ln.get("box") else _relocate(fid, image, page - 1, line - 1, ln.get("ocr_text", ln["text"]))
        box = marks["weak"]["box"] if marks.get("weak") and "low_confidence" in ln["flags"] else marks.get("box")
        if box is None:
            raise MatterError(404, "this line could not be found on the page")
        return ocr.snippet(image, box)
    except (ocr.OCRError, ImportError) as exc:
        raise MatterError(404, f"the page could not be shown: {exc}") from None


def _replace_text_line(text: str, sidecar: dict, page_texts: list[str], page: int, line: int, new: str) -> str:
    """The file's text with one OCR line replaced ("" removes it; a removed line can be put back).

    The text is every page's lines in order, cleaned up in ways that only touch blank lines and line ends. So
    a line is found by counting the lines with text before it, never by searching for what it says."""
    rows = text.split("\n")
    filled = [i for i, r in enumerate(rows) if r.strip()]
    before, old, total = None, "", 0
    for p in sidecar["pages"]:
        if p["method"] == "ocr":
            for ln in p["lines"]:
                if (p["page_index"] + 1, ln["line_index"] + 1) == (page, line):
                    before, old = total, ln["text"]
                total += bool(ln["text"])
        else:
            i = p["page_index"]
            layer = _normalise_text(page_texts[i]) if i < len(page_texts) else ""
            total += sum(1 for r in layer.split("\n") if r.strip())
    if before is None or total != len(filled) or (old and rows[filled[before]].strip() != old):
        raise MatterError(409, "This line could not be found in the file's text. Remove the file and add it again.")
    if old:
        rows[filled[before]:filled[before] + 1] = [new] if new else []
    elif new:
        rows.insert(filled[before] if before < len(filled) else len(rows), new)
    return _normalise_text("\n".join(rows))


def review_ocr_line(mid: str, fid: str, page: int, line: int, text) -> dict:
    """The user checked a flagged line: text as it is confirms it, other text corrects it, "" removes it.
    A correction changes the file's text, so the matter needs mapping again."""
    if not isinstance(fid, str) or not FILE_ID.match(fid):
        raise MatterError(404, "not found")
    if not isinstance(text, str):
        raise MatterError(400, "text must be a string")
    text = " ".join(text.replace("\x00", "").split())
    if len(text) > MAX_OCR_LINE:
        raise MatterError(400, f"a line can have at most {MAX_OCR_LINE} characters")
    with lock(mid):
        m = _load(mid)
        f = _entry(m, fid)
        if f is None or text_status(f) != "ready":
            raise MatterError(404, "not found")
        sidecar = _sidecar_or_404(mid, fid)
        ln = _flagged_line(sidecar, page, line)
        changed = text != ln["text"]
        if changed:
            _refuse_if_active(mid)              # confirming changes no text, so it is always allowed
            folder = _folder(mid)
            page_texts = []
            if any(p["method"] != "ocr" for p in sidecar["pages"]):
                page_texts = _pdf_pages(_inside(folder, f"files/{fid}{f['ext']}").read_bytes())[0]
            full = _replace_text_line(_inside(folder, f"text/{fid}.txt").read_text(encoding="utf-8"),
                                      sidecar, page_texts, page, line, text)
            if not full:
                raise MatterError(400, "This is the only text in the file. Remove the file instead.")
            full += "\n"
            original = ln.pop("ocr_text", ln["text"])
            if text != original:
                ln["ocr_text"] = original
            ln["text"] = text
            _write_inside(mid, "text", f"{fid}.txt", full)
            f["chars"] = len(full)
            f["text_sha256"] = hashlib.sha256(full.encode("utf-8")).hexdigest()
            _drop_review(mid, m)
            m["updated_at"] = _now()
        ln["reviewed"] = True
        _write_inside(mid, "ocr", f"{fid}.json", json.dumps(sidecar, indent=1, ensure_ascii=False))
        flagged = [x for p in sidecar["pages"] for x in p["lines"] if x.get("flags")]
        done = sum(1 for x in flagged if x.get("reviewed"))
        f["ocr"].update({"flagged": len(flagged) - done, "reviewed": done})
        _save(m)
        return m


RAW_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
             ".webp": "image/webp", ".tif": "image/tiff", ".tiff": "image/tiff"}


def raw_file(mid: str, fid: str) -> tuple[Path, dict]:
    """The stored original of a PDF or image file, for "Open original". Other types are never served."""
    if not isinstance(fid, str) or not FILE_ID.match(fid):
        raise MatterError(404, "not found")
    m = _load(mid)
    f = _entry(m, fid)
    if f is None or f.get("ext") not in RAW_TYPES:
        raise MatterError(404, "not found")
    path = _inside(_folder(mid), f"files/{fid}{f['ext']}")
    if not path.is_file():
        raise MatterError(404, "not found")
    return path, f


# ------------------------------------------------------------------ map pipeline

def matter_hash(m: dict, names_model: str) -> str:
    body = {"files": [[f["sha256"], f["category"]] for f in m["files"]],
            "entities": json.dumps(m.get("entities", []), sort_keys=True),
            "matter_number": m.get("matter_number", ""), "names_model": names_model,
            "pipeline": PIPELINE_VERSION}
    # Added only when they apply, so a matter that uses neither keeps the hash it always had.
    skip = sorted(f["id"] for f in m["files"] if f.get("skip_redaction"))
    if skip:
        body["skip"] = skip
    never = sorted({_norm_term(t) for t in (m.get("never_redact") or [])})
    if never:
        body["never"] = never
    edited = {f["id"]: f["text_sha256"] for f in m["files"] if f.get("text_sha256")}    # corrected OCR text
    if edited:
        body["edited"] = edited
    if m.get("exact_redactions"):
        body["exact"] = sorted(m["exact_redactions"])
    canon = json.dumps(body, sort_keys=True)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def redaction_entities(m: dict) -> list[dict]:
    ents = list(m.get("entities", []))
    num = (m.get("matter_number") or "").strip()
    kept = {_norm_term(t) for t in (m.get("never_redact") or [])}
    if len(num) >= 4 and _norm_term(num) not in kept:
        ents.append({"name": num, "kind": "MATTER_REF", "aliases": []})
    return ents


def _template_words() -> set[str]:
    """Words of the fixed, public parts of the prompt: never private, so never names."""
    fixed = bm.build_matter_prompt(TITLE, "") + " " + " ".join(HEADER_CATEGORIES) + " Document"
    return {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'’-]+", fixed)}


def _asks(m: dict) -> bool:
    """Whether Savant may stop to ask before it maps: once for a matter. Later questions come with the map."""
    return not (m.get("intake") or {}).get("followups")


def headers_for(files: list[dict]) -> list[str]:
    return [f"=== Document {n} ({f['category']}) ===" for n, f in enumerate(files, 1)]


def join_corpus(headers: list[str], bodies: list[str]) -> str:
    return "\n".join(f"{h}\n{b.rstrip()}\n" for h, b in zip(headers, bodies))


def redact_matter(m: dict, bodies: list[str], model, log: Callable[[str], None] = lambda s: None,
                  skipped: list[bool] | None = None, found_out: list | None = None, cache: dict | None = None,
                  labelled: Callable[[], None] = lambda: None, repaired_out: list | None = None):
    """Two passes over the file bodies (never the headers): find every name in every file, then
    redact every file with the complete set. Returns (redactor, redacted_bodies, labels, spans),
    spans[i] being file i's exact replacements (see Redactor.redact_spans).

    A file in `skipped` is sent as it is: the local model never reads it, nothing in it is replaced,
    and names found in other files are not applied to it. Terms on the matter's never-redact list are
    dropped from the model's findings. `found_out`, if given, receives every (phrase, kind) the model
    found (before the never-redact filter), so a review can be re-applied without the model.
    `cache` holds the model's earlier labels; `labelled` is called when it has finished, before anything is
    redacted. `repaired_out`, if given, receives what self-repair widened (see _redact_bodies)."""
    matter = {"entities": redaction_entities(m), "keep": m.get("never_redact") or []}
    r = redact.Redactor(matter)
    r.reserve(*(_turn_names(m["id"]) if m.get("id") else ({}, [])))
    fixed = _template_words()
    never = {_norm_term(t) for t in (m.get("never_redact") or [])}
    skipped = list(skipped) if skipped else [False] * len(bodies)
    labels: dict[str, str] = {}
    for n, (body, skip) in enumerate(zip(bodies, skipped), 1):
        if skip:
            log(f"Document {n}: sent as is (redaction skipped)")
            continue
        found, lab = redact.model_identifiers(body, model, matter, cache)
        labels.update(lab)
        keep = [(p, k) for p, k in found if p.lower() not in fixed]
        dropped = len(found) - len(keep)
        if found_out is not None:
            found_out.extend(keep)
        used = [(p, k) for p, k in keep if _norm_term(p) not in never]
        r.add_names(used)
        log(f"Local name model checked Document {n}: {len(used)} identifiers found"
            + (f" ({dropped} common prompt words ignored)" if dropped else "")
            + (f" ({len(keep) - len(used)} kept as written)" if len(keep) != len(used) else ""))
    labelled()
    red_bodies, spans, repaired = _redact_bodies(r, m["files"], bodies, skipped, m.get("exact_redactions") or [])
    if repaired_out is not None:
        repaired_out.extend(repaired)
    return r, red_bodies, labels, spans


def _variants(s: str) -> set[str]:
    s = s.strip()
    return {v for v in (s, re.sub(r"[_\-.]+", " ", s).strip()) if len(v) >= 4}


_AS_IS_PATTERNS = (("EMAIL", "email address", "email addresses"), ("PHONE", "phone number", "phone numbers"),
                   ("ACCOUNT", "bank detail", "bank details"), ("ABN", "company or tax ID", "company or tax IDs"))


def _as_is_warning(m: dict, name: str, body: str) -> str | None:
    """A non-blocking note for a file sent as it is: what in it would normally have been redacted.
    Amounts, web addresses and street addresses are not counted: statutes are full of them."""
    names = 0
    for e in redaction_entities(m):
        for a in [e["name"]] + list(e.get("aliases", [])):
            names += len(re.findall(rf"(?<![\w-]){re.escape(a)}(?![\w-])", body, re.I))
    parts = [f"{names} name{'s' if names != 1 else ''} from your Redaction list"] if names else []
    pats = dict(redact.PATTERNS)
    for kind, one, many in _AS_IS_PATTERNS:
        n = sum(1 for _ in pats[kind].finditer(body))
        if n:
            parts.append(f"{n} {one if n == 1 else many}")
    return f"{name} is sent as is but contains {', '.join(parts)}." if parts else None


def gate_frame(m: dict, prompt: str, title: str, headers: list[str], redacted_bodies: list[str]) -> list[str]:
    """Problems outside the documents: everything around them must be exactly the fixed template."""
    problems = []
    if prompt != bm.build_matter_prompt(title, join_corpus(headers, redacted_bodies), _asks(m)):
        problems.append("prompt does not match the prepared documents")
    if title != TITLE:
        problems.append("title is not the fixed template")
    for h in [ln for ln in prompt.split("\n") if ln.startswith("=== Document ")]:
        if not HEADER.match(h):
            problems.append(f"document header does not match the template: {h[:80]!r}")
    private = _variants(m.get("name", "")) | _variants(m.get("matter_number", ""))
    for f in m["files"]:
        private |= _variants(Path(f["name"]).stem)
    fixed_vocab = (" ".join(HEADER_CATEGORIES) + " === document " + TITLE).lower()
    # A header that is wholly the template holds only a number and a fixed category, whatever a file is called.
    for h in [h for h in headers if not HEADER.fullmatch(h)] + [title]:
        low = h.lower()
        # A private string that is also fixed wording (a file called "Contract.pdf") is not a leak.
        if any(p.lower() in low and p.lower() not in fixed_vocab for p in private):
            problems.append("a header or the title contains the matter name, number or a file name")
    return problems


def gate(m: dict, r: redact.Redactor, prompt: str, title: str, headers: list[str],
         redacted_bodies: list[str], skipped: list[bool] | None = None, exact=()) -> tuple[list[str], list[str]]:
    """(blocking problems, warnings) for the outgoing prompt. Files in `skipped` are sent as they are:
    the leak check does not read their text (a statute is full of amounts and addresses), but the
    prompt must still be exactly the prepared documents, and the header checks cover every file.
    The user's `exact` redactions are looked for in the documents only, never in the fixed text around them."""
    skipped = list(skipped) if skipped else [False] * len(redacted_bodies)
    problems = gate_frame(m, prompt, title, headers, redacted_bodies)
    kept = [h for h, s in zip(headers, skipped) if not s]
    whole = r.check(bm.build_matter_prompt(
        title, join_corpus(kept, [b for b, s in zip(redacted_bodies, skipped) if not s]), _asks(m)))
    if whole and title == TITLE and all(HEADER.fullmatch(h) for h in kept):
        # "Client" on the Redaction list also matches our own instructions. That text is fixed and private to
        # no one; the documents themselves are checked one by one below.
        fixed = set(r.check(bm.build_matter_prompt(title, join_corpus(kept, [""] * len(kept)), _asks(m))))
        whole = [p for p in whole if p not in fixed]
    problems += whole
    for b, s in zip(redacted_bodies, skipped):
        if not s:
            problems += [p for p, _ in r.leaks(b, exact)]
    problems = list(dict.fromkeys(problems))
    stems = set()
    for f in m["files"]:
        stems |= _variants(Path(f["name"]).stem)
    warnings = []
    joined = "\n".join(b for b, s in zip(redacted_bodies, skipped) if not s).lower()
    for v in sorted(_variants(m.get("name", ""))):
        if v.lower() in joined:
            warnings.append(f"matter name {v!r} appears in document text; add it to the Redaction list if it is private")
    for v in sorted(stems):
        if v.lower() in joined:
            warnings.append(f"file name {v!r} appears in document text; add it to the Redaction list if it is private")
    for f, body, skip in zip(m["files"], redacted_bodies, skipped):
        if skip and (w := _as_is_warning(m, f["name"], body)):
            warnings.append(w)
    return problems, warnings


MAX_LEAK_ITEMS = 50
TERM_EDGES = ".,;:!?()[]<>{}\"'“”‘’"


def _leak_reason(problem: str) -> str:
    if problem.startswith("original value still present"):
        return "This was redacted elsewhere, but is still readable here."
    if problem.startswith("exact redaction still present"):
        return "You chose to redact this text, but it is still readable here."
    if problem.startswith("part of an email or web address"):
        return "Only part of an email or web address was redacted; the rest is still readable."
    kind = problem.split(" ")[0].lower()
    return f"This still looks like {'an' if kind[0] in 'aeiou' else 'a'} {kind} after redaction."


def _widen(body: str, start: int, end: int) -> tuple[int, int]:
    """A range grown at both ends to the whole run of non-space characters it is in."""
    while start > 0 and not body[start - 1].isspace():
        start -= 1
    while end < len(body) and not body[end].isspace():
        end += 1
    return start, end


def gate_documents(r: redact.Redactor, files: list[dict], bodies: list[str], red_bodies: list[str],
                   spans: list[list], skipped: list[bool], exact=()) -> tuple[list[dict], int, set[str]]:
    """What the leak check finds in each document, for the user to fix: (items, how many more there are, every
    message). An item says where (in the original), why, and what to redact: `term`, the whole word, and
    `lineText`, the whole line, both exactly as in the original. Items hold private text."""
    items, messages = [], set()
    for f, body, red, sp, skip in zip(files, bodies, red_bodies, spans, skipped):
        if skip:
            continue
        for problem, where in r.leaks(red, exact):
            messages.add(problem)
            item = {"fileId": f["id"], "file": f["name"], "reason": _leak_reason(problem), "problem": problem}
            if where:
                start, end = _original_range(sp, *where)
                first, last = body.rfind("\n", 0, start) + 1, body.find("\n", max(start, end - 1))
                item.update(start=start, end=end, line=body.count("\n", 0, start) + 1,
                            endLine=body.count("\n", 0, max(start, end - 1)) + 1,
                            original=_line_at(body, start), redacted=_line_at(red, where[0]))
                a, b = _widen(body, start, end)
                for name, text in (("term", body[a:b].strip(TERM_EDGES)),
                                   ("lineText", body[first:len(body) if last < 0 else last])):
                    try:
                        item[name] = _exact_text(text)
                    except MatterError:
                        pass                            # too short or too long to redact as one piece
                # What "Keep as written" keeps: the whole word, with its punctuation only if the check needs it.
                term = body[a:b].strip(TERM_EDGES)
                keep = " ".join((term if body[start:end] in term else body[a:b]).split())
                if 2 <= len(keep) <= MAX_EXACT_LEN:
                    item["keepText"] = keep
            if item not in items:
                items.append(item)
    return items[:MAX_LEAK_ITEMS], max(0, len(items) - MAX_LEAK_ITEMS), messages


REPAIR_ROUNDS = 5


def _redact_bodies(r: redact.Redactor, files: list[dict], bodies: list[str], skipped: list[bool],
                   exact=()) -> tuple[list[str], list[list], list[dict]]:
    """Redact every body that is not sent as is: names and patterns, then the user's exact redactions, then
    whatever the leak check still finds, widened to the whole word. Returns (redacted bodies, spans, repaired):
    `repaired` lists what was widened. gate() still decides whether the result may be sent."""
    red_bodies, spans, repaired = [], [], []

    def text_placeholder(value: str) -> str:
        return r._placeholder(redact.TEXT, value)

    for f, body, skip in zip(files, bodies, skipped):
        if skip:
            red_bodies.append(body)
            spans.append([])
            continue
        red, sp = r.redact_spans(body)
        kept = r.kept_ranges(body)
        ranges = [m.span() for value in exact for m in re.finditer(re.escape(value), body)
                  if not redact.within(kept, *m.span())]
        if ranges:
            red, sp = redact.overlay(body, sp, ranges, text_placeholder)
        red_bodies.append(red)
        spans.append(sp)
    # After every body is redacted: the check looks for every value found in any of them.
    for n, (f, body, skip) in enumerate(zip(files, bodies, skipped)):
        if skip:
            continue
        for _ in range(REPAIR_ROUNDS):
            found = [(p, _original_range(spans[n], *where)) for p, where in r.leaks(red_bodies[n], exact) if where]
            if not found:
                break
            ranges = []
            for problem, (start, end) in found:
                a, b = _widen(body, start, end)
                ranges.append((a, b))
                entry = {"fileId": f["id"], "file": f["name"], "line": body.count("\n", 0, a) + 1,
                         "start": a, "end": b, "reason": _leak_reason(problem)}
                if not any((x["fileId"], x["start"], x["end"]) == (f["id"], a, b) for x in repaired):
                    repaired.append(entry)
            red_bodies[n], spans[n] = redact.overlay(body, spans[n], ranges, text_placeholder)
    return red_bodies, spans, repaired


def _exact_warnings(exact: list[str], bodies: list[str], skipped: list[bool]) -> list[str]:
    """Exact redactions that no longer do anything. By number: warnings are also sent as job events."""
    return [f"Exact redaction {n} in the list no longer matches any file; check that its text is still redacted"
            for n, value in enumerate(exact, 1)
            if not any(value in b for b, s in zip(bodies, skipped) if not s)]


def _blocked(rev: dict) -> bool:
    return bool(rev.get("problems") or rev.get("problemsMore"))


INTERNAL_FAULT = ("LocalMemo could not check the redacted text, so nothing was sent. This is a fault in LocalMemo, not "
                  "in your files: please report “{what}”.")


def _fault_kind(problem: str) -> str:
    """A frame problem without the private text it may quote."""
    return problem.split(":")[0]


def _original_range(spans: list, start: int, end: int) -> tuple[int, int]:
    """A range of the redacted text as a range of the original, taking in every placeholder it touches."""
    a, b, shift = None, None, 0                  # shift: original position minus redacted position
    for o0, o1, r0, r1, _ in spans:
        if a is None and start < r1:
            a = o0 if start >= r0 else start + shift
        if b is None and end <= r1:
            b = o1 if end > r0 else end + shift
        shift = o1 - r1
    return (start + shift if a is None else a), (end + shift if b is None else b)


def _line_at(text: str, pos: int, width: int = 240) -> str:
    """The line at pos, cut to about width characters around it."""
    a = text.rfind("\n", 0, pos) + 1
    b = text.find("\n", pos)
    b = len(text) if b < 0 else b
    lo, hi = max(a, pos - width // 2), min(b, pos + width // 2)
    return ("…" if lo > a else "") + text[lo:hi].strip() + ("…" if hi < b else "")


def restore_tree(obj, r: redact.Redactor):
    if isinstance(obj, str):
        return r.restore(obj)
    if isinstance(obj, list):
        return [restore_tree(x, r) for x in obj]
    if isinstance(obj, dict):
        return {k: restore_tree(v, r) for k, v in obj.items()}
    return obj


def _usage_input_tokens(usage) -> int | None:
    if usage is None:
        return None
    v = usage.get("input_tokens") if isinstance(usage, dict) else getattr(usage, "input_tokens", None)
    return int(v) if isinstance(v, (int, float)) else None


def ollama_names_model(name: str | None = None, host: str | None = None):
    """Production factory: probe Ollama without swallowing errors, then build the model."""
    import urllib.request
    import config
    import run_branches as rb
    import run_local as rl
    name = name or names_model_name_default()
    host = host or config.ollama_host()
    try:
        with urllib.request.urlopen(f"{host}/api/tags", timeout=5) as resp:
            names = {x.get("name") for x in json.load(resp).get("models", [])}
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Local name model unavailable (Ollama at {host}: {type(exc).__name__}); "
                           "nothing was sent.") from None
    if name not in names and f"{name}:latest" not in names:
        raise RuntimeError(f"Local name model unavailable (model {name} is not installed in Ollama at {host}); "
                           "nothing was sent.")
    return rb.Model(name, host, 8192, show_fn=rl.ollama_show)


# ------------------------------------------------------------------ preparation (awaiting review)
#
# matters/<id>/review/<review_id>/  immutable once renamed into place:
#   prompt.txt, redaction_map.local.json, name_labels.local.json, names.local.json, spans.local.json,
#   files/<file_id>.redacted.txt, review.json
# matters/<id>/review/current       names the live preparation (replaced atomically)

def _review_root(mid: str) -> Path:
    return _folder(mid) / "review"


def current_review(mid: str) -> dict | None:
    """The live preparation's review.json (with "_dir"), or None."""
    root = _review_root(mid)
    try:
        rid = (root / "current").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not REVIEW_ID.match(rid):
        return None
    try:
        rev = json.loads((root / rid / "review.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    rev["_dir"] = root / rid
    return rev


def _review_or_409(mid: str, review_id: str | None = None) -> dict:
    rev = current_review(mid)
    if rev is None:
        raise MatterError(404, "no redaction is waiting for review")
    if review_id is not None and review_id != rev["review_id"]:
        raise MatterError(409, "review_changed", status=_load(mid).get("map_status"))
    return rev


def _review_summary(mid: str) -> dict | None:
    rev = current_review(mid)
    if rev is None:
        return None
    return {"reviewId": rev["review_id"], "createdAt": rev["created_at"],
            "replacements": sum(f["replacements"] for f in rev["files"]), "files": len(rev["files"]),
            "outboundChars": rev["outbound_chars"], "estimatedTokens": rev["estimated_tokens"],
            "warnings": rev["warnings"], "blocked": _blocked(rev),
            "problems": len(rev.get("problems") or []) + (rev.get("problemsMore") or 0),
            "repaired": len(rev.get("repaired") or []),
            "skippedFiles": len(rev.get("skipped_names") or []), "skippedFileNames": rev.get("skipped_names") or [],
            "kept": rev.get("kept") or [],
            "newChars": rev.get("continue_chars")}


def _drop_review(mid: str, m: dict) -> None:
    """Delete the preparation (caller holds the lock) and mark the matter as needing a map."""
    root = _review_root(mid)
    (root / "current").unlink(missing_ok=True)
    if root.is_dir():
        shutil.rmtree(root, ignore_errors=True)
    m["map_status"] = "needs_remap" if m.get("files") else "pending"


def _clean_review_dir(mid: str) -> None:
    """Remove temp folders and preparations that 'current' does not name (caller holds the lock)."""
    root = _review_root(mid)
    if not root.is_dir():
        return
    keep = None
    try:
        keep = (root / "current").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    for p in root.iterdir():
        if p.is_dir() and p.name != keep:
            shutil.rmtree(p, ignore_errors=True)
        elif p.is_file() and p.name != "current":
            p.unlink(missing_ok=True)


def _prompt_ok(mid: str, rev: dict) -> bool:
    try:
        data = (rev["_dir"] / "prompt.txt").read_bytes()
    except OSError:
        return False
    return hashlib.sha256(data).hexdigest() == rev["prompt_sha256"]


def _fsync_write(path: Path, data: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


def _stage_preparation(mid: str, files: dict[str, str], review: dict) -> str:
    """Write a complete preparation folder next to the others, without making it current.
    Returns its review id. The caller must either point 'current' at it or delete it."""
    rid = secrets.token_hex(12)
    root = _review_root(mid)
    tmp = root / f"{rid}.tmp-{secrets.token_hex(4)}"
    try:
        for rel, text in files.items():
            _fsync_write(_inside(tmp, rel), text)
        review = {**review, "review_id": rid}
        _fsync_write(tmp / "review.json", json.dumps(review, indent=1, ensure_ascii=False))
        os.rename(tmp, root / rid)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return rid


def _point_current(mid: str, rid: str) -> None:
    """Make a staged preparation the live one, then clean up the rest. Caller holds lock(mid)."""
    root = _review_root(mid)
    ptr = root / f"current.tmp-{secrets.token_hex(4)}"
    ptr.write_text(rid, encoding="utf-8")
    os.replace(ptr, root / "current")
    _clean_review_dir(mid)


def _write_preparation(mid: str, files: dict[str, str], review: dict) -> str:
    """Write a preparation folder, then point 'current' at it. Returns the review id."""
    rid = _stage_preparation(mid, files, review)
    with lock(mid):
        _point_current(mid, rid)
    return rid


# ------------------------------------------------------------------ going on from an earlier request
#
# matters/<id>/turn.json   the conversation of the last request that worked, all of it redacted text: what was
# sent, Savant's sealed reasoning and its reply. Nothing is stored at Savant, so this is sent again to go on.

def _load_turn(mid: str) -> dict | None:
    try:
        turn = json.loads((_folder(mid) / "turn.json").read_text(encoding="utf-8"))
        return turn if isinstance(turn["items"], list) and isinstance(turn["table"], dict) and turn["key"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _turn_names(mid: str) -> tuple[dict, list]:
    """The placeholder table and names of the last request, for Redactor.reserve."""
    turn = _load_turn(mid) or {}
    return turn.get("table") or {}, turn.get("names") or []


def _sent_documents(files: list[dict], red_bodies: list[str]) -> list[list]:
    """Every document but the user's answers, as sent: [number, category, digest of the redacted text]."""
    return [[n, f["category"], hashlib.sha256(b.encode("utf-8")).hexdigest()]
            for n, (f, b) in enumerate(zip(files, red_bodies), 1) if not f.get("intake")]


def _facts_message(m: dict, headers: list[str], red_bodies: list[str]) -> str:
    """The message that goes on from the last request: the user's answers and Savant's questions, as redacted."""
    for f, h, b in zip(m["files"], headers, red_bodies):
        if f.get("intake"):
            return bm.build_continue_prompt(h, b)
    return bm.build_continue_prompt(None, "")


def _continuation(m: dict, r: redact.Redactor, red_bodies: list[str]) -> str | None:
    """The next message, when Savant can go on from what it has read; None when it must read the matter again:
    another document, or any redaction in one, has changed, or its own reply holds something now redacted."""
    turn = _load_turn(m["id"])
    if turn is None or turn.get("documents") != _sent_documents(m["files"], red_bodies):
        return None
    said = "\n".join(json.dumps(x, ensure_ascii=False) for x in turn["items"][1:])
    known = {redact.key(n[0]) for n in turn.get("names") or []}
    if any(redact.key(n[0]) not in known and any(True for _ in redact.name_matches(said, n[0], redact._mode(n)))
           for n in r.names):
        return None
    if any(t not in (turn.get("exact") or []) and t in said for t in m.get("exact_redactions") or []):
        return None
    text = _facts_message(m, headers_for(m["files"]), red_bodies)
    size = len(text) + sum(len(json.dumps(x, ensure_ascii=False)) for x in turn["items"])
    return text if size / CHARS_PER_TOKEN <= MAX_PROMPT_TOKENS else None


def _assemble_preparation(m: dict, names_model_name: str, h: str, r: redact.Redactor, bodies: list[str],
                          red_bodies: list[str], labels: dict, spans: list, found: list, warnings: list[str],
                          skipped: list[bool], prompt: str, est: int, items: list[dict], more: int,
                          repaired: list[dict]) -> tuple[dict[str, str], dict]:
    """The files and review.json of a preparation. Prepare and re-apply both build theirs here. With problems
    left (`items`, and `more` beyond them) it is blocked: it has no prompt.txt, so there is nothing to send."""
    files = {"prompt.txt": prompt,
             "redaction_map.local.json": json.dumps(r.table, indent=1, ensure_ascii=False),
             "name_labels.local.json": json.dumps(labels, indent=1, ensure_ascii=False),
             "names.local.json": json.dumps(r.names, ensure_ascii=False),
             "spans.local.json": json.dumps({f["id"]: sp for f, sp in zip(m["files"], spans)}),
             "model_found.local.json": json.dumps([[p, k] for p, k in found], ensure_ascii=False)}
    for f, body in zip(m["files"], red_bodies):
        files[f"files/{f['id']}.redacted.txt"] = body
    review = {"matter_hash": h, "names_model": names_model_name,
              "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
              "created_at": _now(), "warnings": warnings,
              "files": [{"id": f["id"], "name": f["name"], "category": f["category"],
                         "replacements": len(sp), "chars": len(b), "redacted_chars": len(rb),
                         "redacted": not skip}
                        for f, sp, b, rb, skip in zip(m["files"], spans, bodies, red_bodies, skipped)],
              "outbound_chars": len(prompt), "estimated_tokens": est,
              "values_replaced": len(r.table),
              "kept": list(m.get("never_redact") or []),
              "skipped_names": [f["name"] for f, skip in zip(m["files"], skipped) if skip],
              "exact": list(m.get("exact_redactions") or []),
              "problems": items, "problemsMore": more, "repaired": repaired}
    more_facts = None if _blocked(review) else _continuation(m, r, red_bodies)
    if more_facts is not None:
        files["continue.txt"] = more_facts
        review["continue_sha256"] = hashlib.sha256(more_facts.encode("utf-8")).hexdigest()
        review["continue_chars"] = len(more_facts)
        review["turn_key"] = _load_turn(m["id"])["key"]
    if _blocked(review):
        del files["prompt.txt"]
        review["prompt_sha256"] = None
    return files, review


def _dedupe_found(found: list) -> list:
    seen, out = set(), []
    for p, k in found:
        if (_norm_term(p), k) not in seen:
            seen.add((_norm_term(p), k))
            out.append((p, k))
    return out


# ------------------------------------------------------------------ prepare: local only, nothing is sent

def begin_map(mid: str, job_id: str) -> dict:
    """Start a prepare job: drop any older preparation, move to 'mapping'. Raises 400/404/409."""
    with lock(mid):
        m = _load(mid)
        _refuse_if_active(mid)
        if not m["files"]:
            raise MatterError(400, "add at least one case file before mapping")
        left = intake.open_questions(m.get("intake"))
        if left:
            raise MatterError(409, f"answer or skip the questions about this matter first ({len(left)} left)",
                              code="intake_open")
        if m.get("map_paused") and m.get("map_questions"):
            raise MatterError(409, "answer or skip Savant's questions first", code="questions_open")
        if any(text_status(f) == "reading" for f in m["files"]):
            raise MatterError(409, "a file is still being read (OCR); wait for it to finish")
        if any(text_status(f) == "failed" for f in m["files"]):
            raise MatterError(400, "remove the file that could not be read first")
        _drop_review(mid, m)                  # a failed re-prepare must never leave an old one approvable
        m["map_status"] = "mapping"
        m["map_error"] = None
        _save(m)
        ACTIVE[mid] = job_id
        return m


def _set(mid: str, **fields) -> dict:
    with lock(mid):
        m = _load(mid)
        m.update(fields)
        _save(m)
        return m


def _fail_message(exc: Exception) -> str:
    return exc.message if isinstance(exc, MatterError) else str(exc) or type(exc).__name__


class _LabelCache(dict):
    """The local model's labels for one matter, {(phrase, sentence): label}, so that preparing it again asks
    only about new phrases. Kept in matters/<id>/labels.local.json, for one model and one wording of the task."""

    def __init__(self, key: str, entries=()):
        super().__init__(entries)
        self.key, self.used = key, set()

    @staticmethod
    def _path(mid: str) -> Path:
        return _inside(_folder(mid), "labels.local.json")

    @classmethod
    def load(cls, mid: str, names_model_name: str) -> "_LabelCache":
        import name_classify as nc
        key = hashlib.sha256(f"{names_model_name}\n{nc.PROMPT}".encode("utf-8")).hexdigest()
        try:
            data = json.loads(cls._path(mid).read_text(encoding="utf-8"))
            if data["key"] == key:
                return cls(key, {(str(p), str(s)): str(label) for p, s, label in data["entries"]})
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return cls(key)

    def get(self, item, default=None):
        self.used.add(item)
        return super().get(item, default)

    def save(self, mid: str) -> None:
        """Keep the labels these files used. The matter's folder is never created here."""
        entries = [[p, s, label] for (p, s), label in self.items() if (p, s) in self.used]
        with lock(mid):
            if (_folder(mid) / "matter.json").is_file():
                _write_json(self._path(mid), {"key": self.key, "entries": entries})


def run_prepare(mid: str, emit: Callable[..., None], names_model_factory: Callable[[], Any],
                names_model_name: str | None = None) -> None:
    """Redact and check on this machine, then stop at 'awaiting_review'. Never calls Savant.
    begin_map() must have succeeded first. Always leaves ACTIVE clear."""
    names_model_name = names_model_name or names_model_name_default()
    try:
        m = _load(mid)
        folder = _folder(mid)
        h = matter_hash(m, names_model_name)
        man = corpus_manifest(folder)
        if (h == m.get("map_hash") and (folder / "map.json").is_file() and (folder / "map.index.json").is_file()
                and man is not None and man.get("map_hash") == h):
            _set(mid, map_status="mapped", map_error=None)
            emit("done", skipped=True, matter=mid,
                 text="Nothing changed since the last map; Savant was not called.")
            return

        bodies = [_inside(folder, f"text/{f['id']}.txt").read_text(encoding="utf-8") for f in m["files"]]
        skipped = [bool(f.get("skip_redaction")) for f in m["files"]]
        model = None
        if not all(skipped):                       # a matter sent entirely as is needs no local model
            emit("stage", stage="names", text=f"Checking the local name model ({names_model_name})")
            model = names_model_factory()
        emit("stage", stage="redact",
             text=f"Redacting {len(bodies)} document{'s' if len(bodies) != 1 else ''} on this machine")
        found: list = []
        repaired: list = []
        exact = m.get("exact_redactions") or []
        cache = _LabelCache.load(mid, names_model_name)
        r, red_bodies, labels, spans = redact_matter(
            m, bodies, model, log=lambda s: emit("log", text=s), skipped=skipped, found_out=found,
            cache=cache, labelled=lambda: cache.save(mid), repaired_out=repaired)
        headers = headers_for(m["files"])
        prompt = bm.build_matter_prompt(TITLE, join_corpus(headers, red_bodies), _asks(m))

        problems, warnings = gate(m, r, prompt, TITLE, headers, red_bodies, skipped, exact=exact)
        items, more, messages = gate_documents(r, m["files"], bodies, red_bodies, spans, skipped, exact)
        frame = [p for p in problems if p not in messages]
        if frame:
            raise RuntimeError(INTERNAL_FAULT.format(what=_fault_kind(frame[0])))
        warnings += _exact_warnings(exact, bodies, skipped)
        for w in warnings:
            emit("warning", text=w)
        est = math.ceil(len(prompt) / CHARS_PER_TOKEN)
        if est > MAX_PROMPT_TOKENS:
            raise RuntimeError(f"The redacted matter is about {est:,} tokens; the limit is "
                               f"{MAX_PROMPT_TOKENS:,}. Nothing was sent.")

        files, review = _assemble_preparation(m, names_model_name, h, r, bodies, red_bodies, labels, spans,
                                              _dedupe_found(found), warnings, skipped, prompt, est, items, more,
                                              repaired)
        rid = _write_preparation(mid, files, review)
        with lock(mid):
            m = _load(mid)
            rev = current_review(mid)
            if rev is None or rev["review_id"] != rid or matter_hash(m, names_model_name) != h:
                raise RuntimeError("The matter changed while it was being prepared; prepare it again.")
            m["map_status"] = "awaiting_review"
            m["map_error"] = None
            _save(m)
        if _blocked(review):
            count = len(items) + more
            emit("review_ready", matter=mid, reviewId=rid, blocked=True, problems=count, files=len(m["files"]),
                 text=f"Redaction ready, but {count} place{'s need' if count != 1 else ' needs'} fixing before it "
                      "can be sent. Nothing has been sent.")
            return
        emit("review_ready", matter=mid, reviewId=rid, outboundChars=len(prompt), estimatedTokens=est,
             replacements=sum(len(sp) for sp in spans), files=len(m["files"]), warnings=warnings,
             text=f"Redacted on this machine: {sum(len(sp) for sp in spans)} replacements, "
                  f"{len(prompt):,} characters ready. Nothing has been sent; review and approve to send.")
    except Exception as exc:  # report every failure; the matter records it
        msg = _fail_message(exc)
        try:
            with lock(mid):
                m = _load(mid)
                _drop_review(mid, m)
                m["map_status"], m["map_error"] = "failed", msg
                _save(m)
        except Exception:  # noqa: BLE001 - the matter may have vanished
            pass
        emit("error", text=msg)
    finally:
        ACTIVE.pop(mid, None)


# ------------------------------------------------------------------ approve and send

def begin_send(mid: str, job_id: str, review_id) -> dict:
    """The approval binding. Under the lock: the live preparation must be the one the user approved,
    the matter must be unchanged since, and the prompt file intact. Then 'sending' + ACTIVE."""
    if not isinstance(review_id, str) or not REVIEW_ID.match(review_id):
        raise MatterError(400, "reviewId is required")
    with lock(mid):
        m = _load(mid)
        if mid in ACTIVE or mid in _REAPPLYING:
            raise MatterError(409, "busy", status=m.get("map_status"), job=ACTIVE.get(mid))
        rev = current_review(mid)
        if rev is None:
            raise MatterError(404, "no redaction is waiting for approval", status=m.get("map_status"))
        if m.get("map_status") not in ("awaiting_review", "failed"):
            raise MatterError(409, "wrong_status", status=m.get("map_status"))
        if review_id != rev["review_id"] or rev["matter_hash"] != matter_hash(m, rev["names_model"]):
            raise MatterError(409, "stale_review", status=m.get("map_status"))
        if _blocked(rev):                     # before _prompt_ok: it has no prompt, on purpose
            raise MatterError(409, "blocked", status=m.get("map_status"),
                              reason="some places still need fixing before this can be sent")
        if not _prompt_ok(mid, rev):
            _drop_review(mid, m)
            m["map_status"], m["map_error"] = "failed", "The prepared text was changed on disk; prepare again."
            _save(m)
            raise MatterError(409, "stale_review", status="failed")
        m["map_status"] = "sending"
        m["map_error"] = None
        _save(m)
        ACTIVE[mid] = job_id
        return rev


def run_send(mid: str, rev: dict, emit: Callable[..., None], client) -> None:
    """Send exactly the approved prompt. begin_send() must have succeeded first."""
    keep_review = True
    try:
        folder = _folder(mid)
        d = rev["_dir"]
        data = (d / "prompt.txt").read_bytes()                      # read once; these bytes are sent
        if hashlib.sha256(data).hexdigest() != rev["prompt_sha256"]:
            keep_review = False
            raise RuntimeError("The prepared text was changed on disk; nothing was sent. Prepare again.")
        prompt = data.decode("utf-8")
        table = json.loads((d / "redaction_map.local.json").read_text(encoding="utf-8"))
        names = json.loads((d / "names.local.json").read_text(encoding="utf-8"))
        m = _load(mid)
        r = redact.Redactor.from_saved(table, names, m.get("never_redact") or [])
        headers = [f"=== Document {n} ({f['category']}) ===" for n, f in enumerate(rev["files"], 1)]
        red_bodies = [(d / "files" / f"{f['id']}.redacted.txt").read_text(encoding="utf-8") for f in rev["files"]]
        problems, _ = gate(m, r, prompt, TITLE, headers, red_bodies,
                           [not f.get("redacted", True) for f in rev["files"]], exact=rev.get("exact") or [])
        if problems:
            keep_review = False
            raise RuntimeError(f"Blocked at send: the leak check found {len(problems)} problem(s). Nothing was sent.")

        turn, go_on = _load_turn(mid), None
        if rev.get("continue_sha256") and turn and turn["key"] == rev.get("turn_key"):
            go_on = (d / "continue.txt").read_text(encoding="utf-8")
            if hashlib.sha256(go_on.encode("utf-8")).hexdigest() != rev["continue_sha256"] \
                    or go_on != _facts_message(m, headers, red_bodies):
                keep_review = False
                raise RuntimeError("The prepared text was changed on disk; nothing was sent. Prepare again.")

        def ask(items: list[dict]) -> tuple:
            size = sum(len(x["content"]) if isinstance(x.get("content"), str) else len(json.dumps(x)) for x in items)
            emit("egress", reader="savant", chars=size, tokens=math.ceil(size / CHARS_PER_TOKEN),
                 text=f"Sending the approved text to Savant: {size:,} characters"
                      + (f", {len(go_on):,} of them new" if len(items) > 1 else ""))
            emit("stage", stage="savant", text="Savant is going on from where it stopped" if len(items) > 1
                 else "Savant is mapping the matter")
            said: list[dict] = []
            return items, said, *bm.call_savant(client, items, "high", label=f"MATTER {mid}", reply=said,
                                                cache_key=key)

        key = turn["key"] if go_on else secrets.token_hex(12)              # random: says nothing about the matter
        whole = [{"role": "user", "content": prompt}]
        try:
            items, said, raw, status, usage = ask([*turn["items"], {"role": "user", "content": go_on}]
                                                  if go_on else whole)
        except Exception as exc:
            if not go_on or bm._status_code(exc) not in (400, 404, 413, 422):
                raise
            emit("log", text="Savant could not go on from where it stopped, so it reads the whole matter again.")
            go_on = None
            items, said, raw, status, usage = ask(whole)
        if go_on:                                 # its reply may still name what only the earlier text held
            r.table = {**turn["table"], **r.table}
        turn = {"key": key, "items": [*items, *said], "table": r.table, "names": r.names,
                "exact": rev.get("exact") or [], "documents": _sent_documents(m["files"], red_bodies)}

        asked = bm.parse_questions(raw)
        if asked is not None:
            questions = intake.from_map(restore_tree(asked, r), m.get("intake"))
            if not questions:
                raise RuntimeError("Savant asked only questions that were already answered. Send it again.")
            _write_json(folder / "turn.json", turn)
            with lock(mid):
                m = _load(mid)
                _drop_review(mid, m)
                m.update(map_error=None, map_questions=questions, map_paused=True)
                _save(m)
            n = len(questions)
            emit("done", matter=mid, questions=n, text=f"Savant has {n} question{'s' if n != 1 else ''} for you "
                                                       "before it writes the map.")
            return
        try:
            parsed = bm.parse_slice_response(raw)
        except ValueError as exc:
            _write_text(folder / "map.raw.txt", raw)
            raise RuntimeError(f"Savant's answer could not be read ({exc}); saved as map.raw.txt") from None
        _write_json(folder / "turn.json", turn)
        sent = folder / "redacted"
        _write_text(sent / "prompt.txt", prompt)
        for name in ("redaction_map.local.json", "name_labels.local.json", "names.local.json"):
            _write_text(sent / name, (d / name).read_text(encoding="utf-8"))
        _write_json(folder / "map.redacted.json", parsed)
        restored = restore_tree(parsed, r)
        _write_json(folder / "map.json", restored)

        emit("stage", stage="index", text="Building the local index")
        files_by_id = {f["id"]: f for f in m["files"]}
        missing = [f["id"] for f in rev["files"] if f["id"] not in files_by_id]
        if missing:
            raise RuntimeError(f"{len(missing)} approved file(s) are no longer in the matter; map again.")
        bodies = [_inside(folder, f"text/{f['id']}.txt").read_text(encoding="utf-8") for f in rev["files"]]
        corpus = join_corpus(headers, bodies)
        entries = restored.get("entries") or []
        index = bi.build_from("contract", corpus, restored, concepts_from_entries(entries), doc_id=mid)
        _anchor_concepts(index, entries, corpus)
        _write_json(folder / "map.index.json", index)
        _write_text(folder / "corpus.txt", corpus)
        _write_json(folder / "corpus.json", {
            "files": [{"id": f["id"], "name": files_by_id[f["id"]]["name"], "category": f["category"],
                       "header": h} for f, h in zip(rev["files"], headers)],
            "map_hash": rev["matter_hash"], "sha256": hashlib.sha256(corpus.encode("utf-8")).hexdigest(),
            "chars": len(corpus)})

        entries = len(parsed.get("entries") or [])
        with lock(mid):
            m = _load(mid)
            _drop_review(mid, m)
            m.update(map_status="mapped", map_hash=rev["matter_hash"], mapped_at=_now(),
                     outbound_chars=len(prompt), estimated_tokens=rev["estimated_tokens"],
                     input_tokens=_usage_input_tokens(usage), map_error=None, map_paused=False,
                     map_questions=intake.from_map(restored.get("open_facts"), m.get("intake")))
            _save(m)
        emit("done", matter=mid, entries=entries, status=status, salvaged=bool(parsed.get("salvaged")),
             text=f"Mapped: {entries} entries, {index['stats']['link_edges']} cross-references indexed")
    except Exception as exc:
        msg = _fail_message(exc)
        try:
            with lock(mid):
                m = _load(mid)
                if not keep_review:
                    _drop_review(mid, m)
                m["map_status"], m["map_error"] = "failed", msg
                _save(m)
        except Exception:  # noqa: BLE001
            pass
        emit("error", text=msg, canRetry=keep_review)
    finally:
        ACTIVE.pop(mid, None)


def discard_review(mid: str) -> dict:
    with lock(mid):
        _refuse_if_active(mid)
        m = _load(mid)
        if current_review(mid) is None:
            raise MatterError(404, "no redaction is waiting for review")
        _drop_review(mid, m)
        m["map_error"] = None
        _save(m)
        return m


# ------------------------------------------------------------------ edit a review without the local model

_OP_KEYS = {"keep": {"op", "term"}, "unkeep": {"op", "term"}, "add": {"op", "name", "kind"},
            "kind": {"op", "term", "kind"}, "merge": {"op", "term", "into"},
            "exact": {"op", "text"}, "unexact": {"op", "text"}}


def _op_text(op: dict, key: str, limit: int = 200) -> str:
    v = op.get(key)
    if not isinstance(v, str):
        raise MatterError(400, f"{op.get('op')}: {key} must be text")
    v = " ".join(v.split())
    if not 2 <= len(v) <= limit:
        raise MatterError(400, f"{op.get('op')}: {key} must be 2 to {limit:,} characters")
    return v


def validate_ops(ops) -> list[dict]:
    if not isinstance(ops, list) or not 1 <= len(ops) <= MAX_EDIT_OPS:
        raise MatterError(400, f"ops must be a list of 1 to {MAX_EDIT_OPS} edits")
    out = []
    for op in ops:
        if not isinstance(op, dict) or op.get("op") not in _OP_KEYS or set(op) - _OP_KEYS[op["op"]]:
            raise MatterError(400, "unknown edit")
        clean = {"op": op["op"]}
        for key in _OP_KEYS[op["op"]] - {"op"}:
            if key == "kind":
                kind = str(op.get("kind") or "").upper()
                if kind not in ENTITY_KINDS:
                    raise MatterError(400, f"kind must be one of {', '.join(ENTITY_KINDS)}")
                clean["kind"] = kind
            elif key == "text":
                clean["text"] = _exact_text(op.get("text"))
            else:
                clean[key] = _op_text(op, key, MAX_EXACT_LEN if op["op"] in ("keep", "unkeep") else 200)
        if set(clean) != _OP_KEYS[op["op"]]:
            raise MatterError(400, f"{op['op']}: missing field")
        out.append(clean)
    return out


def _holder(ents: list[dict], term: str) -> int | None:
    """Index of the entity that has `term` as its name or an alias."""
    t = _norm_term(term)
    for i, e in enumerate(ents):
        if _norm_term(e["name"]) == t or any(_norm_term(a) == t for a in e.get("aliases", [])):
            return i
    return None


def _strip_alias(ents: list[dict], term: str, keep_index: int | None = None) -> None:
    t = _norm_term(term)
    for i, e in enumerate(ents):
        if i != keep_index:
            e["aliases"] = [a for a in e.get("aliases", []) if _norm_term(a) != t]


def _without(terms: list[str], *drop: str) -> list[str]:
    d = {_norm_term(x) for x in drop}
    return [t for t in terms if _norm_term(t) not in d]


def apply_ops(ops: list[dict], ents: list[dict], never: list[str], found: list, names: list,
              protected: set[str], automatic: set[str] = frozenset()) -> tuple[list[dict], list[str], list, list[str]]:
    """Apply review edits to copies of the Redaction list, the kept-as-written list and the local
    model's findings. Returns (entities, never, found, kept-terms-the-model-never-reported).
    `automatic` are values redacted without being a name (patterns, the matter number, widened text):
    they are never recorded as names. `protected` ones cannot have their type changed or be merged."""
    ents = [{"name": e["name"], "kind": e["kind"], "aliases": list(e.get("aliases", []))} for e in ents]
    never, found, unkept = list(never), [tuple(x) for x in found], []
    kind_of = {_norm_term(a): k for a, k, *_ in (tuple(n) for n in names)}

    def refuse_protected(*terms: str) -> None:
        for t in terms:
            if _norm_term(t) in protected or any(pat.fullmatch(t) for _, pat in redact.PATTERNS):
                raise MatterError(422, f"'{t}' is always redacted and cannot be changed here")

    for op in ops:
        kind_op = op["op"]
        if kind_op == "keep":
            t = op["term"]
            i = _holder(ents, t)
            kind = ents[i]["kind"] if i is not None else kind_of.get(_norm_term(t), "OTHER")
            is_name = i is not None or (_norm_term(t) not in automatic
                                        and not any(pat.fullmatch(t) for _, pat in redact.PATTERNS))
            if i is not None:
                e = ents[i]
                if _norm_term(e["name"]) == _norm_term(t):
                    if e["aliases"]:                    # other spellings stay redacted
                        e["name"], e["aliases"] = e["aliases"][0], e["aliases"][1:]
                    else:
                        del ents[i]
                _strip_alias(ents, t)
            if is_name and not any(_norm_term(p) == _norm_term(t) for p, _k in found):
                found.append((t, kind))                 # so "undo" can bring it back
            never = _without(never, t) + [t]
        elif kind_op == "unkeep":
            t = op["term"]
            if any(_norm_term(x) == _norm_term(t) for x in never):
                never = _without(never, t)
                if not any(_norm_term(p) == _norm_term(t) for p, _k in found):
                    unkept.append(t)
        elif kind_op == "add":
            name = op["name"]
            _strip_alias(ents, name)
            never = _without(never, name)
            i = next((j for j, e in enumerate(ents) if _norm_term(e["name"]) == _norm_term(name)), None)
            if i is None:
                ents.append({"name": name, "kind": op["kind"], "aliases": []})
            else:
                ents[i]["kind"] = op["kind"]
        elif kind_op == "kind":
            t = op["term"]
            refuse_protected(t)
            i = _holder(ents, t)
            if i is not None and _norm_term(ents[i]["name"]) == _norm_term(t):
                ents[i]["kind"] = op["kind"]
            else:
                _strip_alias(ents, t)
                ents.append({"name": t, "kind": op["kind"], "aliases": []})
            never = _without(never, t)
        else:                                           # merge
            t, u = op["term"], op["into"]
            if _norm_term(t) == _norm_term(u):
                raise MatterError(400, "merge: choose a different identifier")
            refuse_protected(t, u)
            ui = _holder(ents, u)
            if ui is None:
                kind = kind_of.get(_norm_term(u))
                if kind is None:
                    raise MatterError(400, f"merge: '{u}' is not an identifier in this review")
                ents.append({"name": u, "kind": kind, "aliases": []})
                ui = len(ents) - 1
            ti = _holder(ents, t)
            if ti == ui:
                raise MatterError(400, "merge: these are already the same identifier")
            target = ents[ui]
            carried = []
            if ti is not None and _norm_term(ents[ti]["name"]) == _norm_term(t):
                carried = list(ents[ti]["aliases"])
                moved = ents[ti]
                ents = [e for e in ents if e is not moved]
                ui = next(j for j, e in enumerate(ents) if e is target)
                target = ents[ui]
            _strip_alias(ents, t)
            for a in [t] + carried:
                if not any(_norm_term(x) == _norm_term(a) for x in [target["name"]] + target["aliases"]):
                    target["aliases"].append(a)
            never = _without(never, t, u, *carried)
    return ents, never, found, unkept


def reapply_review(mid: str, review_id, ops) -> tuple[dict, list[str]]:
    """Apply edits to the live review without the local model and make the result the live review
    (a new review id, to be approved again). Returns (matter, kept terms the model never reported).
    Raises MatterError; on any error the old review and the matter are untouched."""
    if not isinstance(review_id, str) or not REVIEW_ID.match(review_id):
        raise MatterError(400, "reviewId is required")
    ops = validate_ops(ops)
    with lock(mid):
        _refuse_if_active(mid)
        m = _load(mid)
        rev = current_review(mid)
        if rev is None:
            raise MatterError(404, "no redaction is waiting for review")
        if (rev["review_id"] != review_id or m.get("map_status") not in ("awaiting_review", "failed")
                or rev["matter_hash"] != matter_hash(m, rev["names_model"])):
            raise MatterError(409, "stale_review", status=m.get("map_status"))
        d = rev["_dir"]
        if not (d / "model_found.local.json").is_file():
            raise MatterError(409, "prepare_again")
        snapshot = (m.get("updated_at"), matter_hash(m, rev["names_model"]))
        _REAPPLYING.add(mid)
    rid = None
    committed = False
    try:
        found = json.loads((d / "model_found.local.json").read_text(encoding="utf-8"))
        names = json.loads((d / "names.local.json").read_text(encoding="utf-8"))
        table = json.loads((d / "redaction_map.local.json").read_text(encoding="utf-8"))
        labels_text = (d / "name_labels.local.json").read_text(encoding="utf-8")
        num = (m.get("matter_number") or "").strip()
        protected = {_norm_term(v) for ph, v in table.items()
                     if (redact.PLACEHOLDER.fullmatch(ph) or [None, ""])[1] in PATTERN_KINDS | {"MATTER_REF"}}
        if len(num) >= 4:
            protected.add(_norm_term(num))
        automatic = protected | {_norm_term(v) for ph, v in table.items() if ph.startswith(f"[{redact.TEXT}_")}
        exact = list(m.get("exact_redactions") or [])
        for op in ops:
            if op["op"] == "exact":
                exact.append(op["text"])
            elif op["op"] == "unexact":
                exact = [t for t in exact if t != op["text"]]
        exact = validate_exact(exact)
        added = [op["text"] for op in ops if op["op"] == "exact"]
        ops = [op for op in ops if op["op"] not in ("exact", "unexact")]
        ents, never, found, unkept = apply_ops(ops, m.get("entities", []), m.get("never_redact") or [],
                                               found, names, protected, automatic)
        # The newest choice wins: redacting text that sits inside a kept value stops keeping that value.
        never = [k for k in never if not any(redact.kept_regex(t).search(k) for t in added)]
        ents = validate_entities(ents)
        never = validate_never_redact(never)
        check_kept_terms(ents, never)
        m2 = {**m, "entities": ents, "never_redact": never, "exact_redactions": exact}
        folder = _folder(mid)
        skipped = [bool(f.get("skip_redaction")) for f in m["files"]]
        bodies = [_inside(folder, f"text/{f['id']}.txt").read_text(encoding="utf-8") for f in m["files"]]
        r = redact.Redactor({"entities": redaction_entities(m2), "keep": never})
        r.reserve(*_turn_names(mid))
        drop = {_norm_term(t) for t in never}
        r.add_names([(p, k) for p, k in found if _norm_term(p) not in drop])
        red_bodies, spans, repaired = _redact_bodies(r, m["files"], bodies, skipped, exact)
        # Only say "add it to the Redaction list" about a term that is in fact still readable.
        unkept = [t for t in unkept
                  if any(redact.kept_regex(t).search(b) for b, s in zip(red_bodies, skipped) if not s)]
        headers = headers_for(m["files"])
        prompt = bm.build_matter_prompt(TITLE, join_corpus(headers, red_bodies), _asks(m))
        problems, warnings = gate(m2, r, prompt, TITLE, headers, red_bodies, skipped, exact=exact)
        items, more, messages = gate_documents(r, m["files"], bodies, red_bodies, spans, skipped, exact)
        # A blocked review may be fixed one place at a time, so what is left is saved with it. A clean review
        # is never turned into a blocked one, and a problem outside the documents is never saved.
        if any(p not in messages for p in problems) or ((items or more) and not _blocked(rev)):
            raise MatterError(422, "blocked by the leak check; nothing was changed", problems=problems[:20])
        warnings += _exact_warnings(exact, bodies, skipped)
        est = math.ceil(len(prompt) / CHARS_PER_TOKEN)
        if est > MAX_PROMPT_TOKENS:
            raise MatterError(422, f"the redacted matter would be about {est:,} tokens; the limit is "
                                   f"{MAX_PROMPT_TOKENS:,}")
        h2 = matter_hash(m2, rev["names_model"])
        files, review = _assemble_preparation(m2, rev["names_model"], h2, r, bodies, red_bodies, {}, spans,
                                              _dedupe_found(found), warnings, skipped, prompt, est, items, more,
                                              repaired)
        files["name_labels.local.json"] = labels_text            # the model's labels carry forward unchanged
        rid = _stage_preparation(mid, files, review)
        with lock(mid):
            if not (_folder(mid) / "matter.json").is_file():
                raise MatterError(409, "matter_changed")
            cur_m, cur_rev = _load(mid), current_review(mid)
            if (cur_m.get("updated_at"), matter_hash(cur_m, rev["names_model"])) != snapshot \
                    or cur_rev is None or cur_rev["review_id"] != review_id:
                raise MatterError(409, "matter_changed")
            cur_m.update(entities=ents, never_redact=never, exact_redactions=exact, updated_at=_now(),
                         map_status="awaiting_review", map_error=None)   # map_hash is not touched
            _save(cur_m)
            _point_current(mid, rid)
            committed = True
        return cur_m, unkept
    finally:
        if rid and not committed:
            shutil.rmtree(_review_root(mid) / rid, ignore_errors=True)
        _REAPPLYING.discard(mid)


# ------------------------------------------------------------------ comparison and search

def _line_starts(text: str) -> list[int]:
    out = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            out.append(i + 1)
    return out


def align_rows(original: str, redacted: str, spans: list) -> list[dict]:
    """Split-diff rows {l, r, op} (1-based line numbers). Text outside the spans is identical on both
    sides, so every redacted line start maps to an exact original offset; original lines with no
    redacted counterpart (a replaced value that spanned a line break) become one-sided rows."""
    import bisect
    o_starts, r_starts = _line_starts(original), _line_starts(redacted)
    # map a redacted offset that is not inside a placeholder to its original offset
    r_bounds = [(sp[2], sp[3], sp[0], sp[1]) for sp in spans]
    r_span_starts = [b[0] for b in r_bounds]

    def to_orig(roff: int) -> int:
        k = bisect.bisect_right(r_span_starts, roff) - 1
        if k < 0:
            return roff
        rs, re_, os_, oe = r_bounds[k]
        return oe + (roff - re_) if roff >= re_ else os_
    changed_r: set[int] = set()
    changed_o: set[int] = set()
    for os_, oe, rs, re_, _ph in spans:
        for ln in range(bisect.bisect_right(r_starts, rs), bisect.bisect_right(r_starts, max(rs, re_ - 1)) + 1):
            changed_r.add(ln)
        for ln in range(bisect.bisect_right(o_starts, os_), bisect.bisect_right(o_starts, max(os_, oe - 1)) + 1):
            changed_o.add(ln)
    rows: list[dict] = []
    o_line = 1
    for r_line, rs in enumerate(r_starts, 1):
        o_here = bisect.bisect_right(o_starts, to_orig(rs))
        while o_line < o_here:                                   # swallowed original lines
            rows.append({"l": o_line, "r": None, "op": "left"})
            o_line += 1
        op = "change" if (r_line in changed_r or o_here in changed_o) else "equal"
        rows.append({"l": o_here, "r": r_line, "op": op})
        o_line = o_here + 1
    while o_line <= len(o_starts):
        rows.append({"l": o_line, "r": None, "op": "left"})
        o_line += 1
    return rows


def review_file(mid: str, fid: str) -> dict:
    rev = _review_or_409(mid)
    meta = next((f for f in rev["files"] if f["id"] == fid), None)
    if not isinstance(fid, str) or not FILE_ID.match(fid) or meta is None:
        raise MatterError(404, "not found")
    folder, d = _folder(mid), rev["_dir"]
    try:
        original = _inside(folder, f"text/{fid}.txt").read_text(encoding="utf-8")
        redacted = (d / "files" / f"{fid}.redacted.txt").read_text(encoding="utf-8")
        spans = json.loads((d / "spans.local.json").read_text(encoding="utf-8")).get(fid, [])
        table = json.loads((d / "redaction_map.local.json").read_text(encoding="utf-8"))
    except OSError:
        raise MatterError(409, "review_changed") from None
    out = {"reviewId": rev["review_id"], "file": {k: meta[k] for k in ("id", "name", "category", "replacements")}}
    out["file"]["redacted"] = meta.get("redacted", True)
    if len(original) > MAX_COMPARE_CHARS:
        return {**out, "tooLarge": True}
    m = _load(mid)
    listed = {_norm_term(a) for e in m.get("entities", []) for a in [e["name"]] + list(e.get("aliases", []))}
    num = _norm_term(m.get("matter_number") or "")
    marks: dict[str, dict] = {}
    for os_, oe, _rs, _re, ph in spans:
        kind = (redact.PLACEHOLDER.fullmatch(ph) or [None, "OTHER"])[1]
        canon = _norm_term(table.get(ph, ""))
        source = (("exact" if table.get(ph) in (rev.get("exact") or []) else "repaired") if kind == redact.TEXT
                  else "pattern" if kind in PATTERN_KINDS else "matter_number" if num and canon == num
                  else "list" if canon in listed else "model")
        mk = marks.setdefault(ph, {"placeholder": ph, "canonical": table.get(ph, ""), "kind": kind,
                                   "source": source, "count": 0, "surfaces": []})
        mk["count"] += 1
        surface = original[os_:oe]
        if surface not in mk["surfaces"] and len(mk["surfaces"]) < 10:
            mk["surfaces"].append(surface)
    return {**out, "original": original, "redacted": redacted,
            "rows": align_rows(original, redacted, spans),
            "spans": {"left": [[a, b, ph] for a, b, _, _, ph in spans],
                      "right": [[c, d_, ph] for _, _, c, d_, ph in spans]},
            "marks": sorted(marks.values(), key=lambda x: -x["count"])}


def search_pattern(q) -> re.Pattern:
    q = (q or "").strip() if isinstance(q, str) else ""
    if not 2 <= len(q) <= 200:
        raise MatterError(400, "search for 2 to 200 characters")
    return re.compile(r"\s+".join(re.escape(t) for t in q.split()), re.I)


def search_review(mid: str, q, exact: bool = False) -> dict:
    """Count q in the original and redacted text of every file. `exact`: as it is written, for a redaction the
    user is about to add; otherwise in any case, with any spacing."""
    if exact:
        q = _exact_text(q)
        pat = re.compile(re.escape(q))
    else:
        pat = search_pattern(q)
    rev = _review_or_409(mid)
    folder, d = _folder(mid), rev["_dir"]
    files, tot_o, tot_r, as_is, partial = [], 0, 0, 0, False
    for f in rev["files"]:
        try:
            original = _inside(folder, f"text/{f['id']}.txt").read_text(encoding="utf-8")
            redacted = (d / "files" / f"{f['id']}.redacted.txt").read_text(encoding="utf-8")
        except OSError:
            raise MatterError(409, "review_changed") from None
        skipped = not f.get("redacted", True)
        hits_r = list(pat.finditer(redacted))
        if not skipped:
            for h in hits_r:
                before = redacted[h.start() - 1] if h.start() else " "
                after = redacted[h.end()] if h.end() < len(redacted) else " "
                if before.isalnum() or after.isalnum():
                    partial = True
        n_o = sum(1 for _ in pat.finditer(original))
        files.append({"id": f["id"], "original": n_o, "redacted": len(hits_r), "skipped": skipped})
        tot_o += n_o
        if skipped:
            as_is += len(hits_r)
        else:
            tot_r += len(hits_r)
    return {"reviewId": rev["review_id"], "q": q.strip(), "files": files,
            "totals": {"original": tot_o, "redacted": tot_r}, "asIsHits": as_is, "partialWord": partial}
