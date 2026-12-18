"""Savant legal research: local web app.

Runs on this machine only (127.0.0.1). Standard library only, so it can later be packaged as a desktop
program without a dependency tree. Two modes:

- Replay: browse finished memo-dialogue runs in runs/ (question, how the memo was built, the memo with
  every cited provision clickable to its source text, each reader's rounds, and what was sent out).
- Live: ask a new question; the local model builds the memo and the chosen readers answer, with progress
  streamed to the page. Live runs are saved in runs/ like any other and appear in Replay.

Start:  .venv/bin/python app/server.py [--port 8765]
For the Savant reader, start it with SUBQ_API_KEY in the environment (e.g. set -a; . ./.env; set +a).
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
_APP = Path(__file__).resolve().parent
# The built React app (app/web/dist) wins when it exists; app/static is the old page.
STATIC = _APP / "web" / "dist" if (_APP / "web" / "dist" / "index.html").is_file() else _APP / "static"
RUNS = ROOT / "runs"
DEMO = ROOT / "demo"   # committed, read-only worked examples (scripts/build_demo_bundle.py)
sys.path.insert(0, str(ROOT / "harness"))

import explorer  # noqa: E402
import matters  # noqa: E402
import memo_dialogue as md  # noqa: E402
import memo_pipeline as mp  # noqa: E402
import run_branches as rb  # noqa: E402

# Dictation is optional: a broken or missing import never stops the server.
sys.path.insert(0, str(_APP))
try:
    import dictation  # noqa: E402
except Exception:  # noqa: BLE001
    dictation = None
DICTATION = None  # a dictation.DictationService, created and started in main()
MAX_AUDIO_BYTES = 15 * 1024 * 1024
MAX_JSON_BYTES = 256 * 1024
# Map jobs: the Savant client and the local name model are made by these (tests replace them).
SAVANT_CLIENT_FACTORY = None
NAMES_MODEL_FACTORY = None

DOC_IDS = ("caa2021", "corporations_act", "far")
QUESTION_FILES = ("local_questions.json", "fresh_questions.json")
READERS = ("sonnet", "savant", "opus")
_SAFE = re.compile(r"^[A-Za-z0-9._:\-]+$")

_docs: dict[str, rb.Doc] = {}
_docs_lock = threading.Lock()
_meta_cache: dict[tuple[str, str, str], object] = {}   # (scope, doc_id, field) -> value


class SourceUnavailable(Exception):
    """The source text cannot be served (the extracted document is not on this machine)."""


def runs_root(scope: str = "workspace") -> Path:
    return DEMO / "runs" if scope == "demo" else RUNS


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _doc_field(doc_id: str, field: str, scope: str = "workspace"):
    """A document's "title" or text length ("chars"), without needing documents/.extracted (git-ignored).
    Each map file is parsed at most once per process, and the large index only when the length is asked for."""
    key = (scope, doc_id, field)
    with _docs_lock:
        if key in _meta_cache:
            return _meta_cache[key]
    if scope == "demo":
        value = _read_json(DEMO / "docs.json")[doc_id][field]
    elif field == "title":
        value = _read_json(rb.bi.MAPS_DIR / f"{doc_id}.json").get("title", doc_id)
    else:
        nodes = _read_json(rb.bi.MAPS_DIR / f"{doc_id}.index-thes.json")["nodes"]
        value = max(n["chars"][1] for n in nodes) - 1     # the index ends one past the text length
    with _docs_lock:
        _meta_cache[key] = value
    return value


def load_manifest() -> list[dict]:
    p = DEMO / "manifest.json"
    return _read_json(p).get("items", []) if p.is_file() else []


def demo_available() -> bool:
    try:
        return (DEMO / "sources.json").is_file() and (DEMO / "docs.json").is_file() and bool(list_runs("demo"))
    except (OSError, ValueError, KeyError):
        return False


# Port of normalizeRefKey in app/web/src/lib/citations.tsx: keep the two in step.
_REF_KEY = re.compile(r"^([A-Z]{1,3}:L?\d+[A-Za-z0-9.\-]*?|s{1,2} \d+[A-Z]{0,4}|\d{1,2}\.\d{3,4}(?:-\d+)?)(?=$|[\s(,;])")


def normalize_ref_key(inner: str) -> str:
    m = _REF_KEY.match(inner)
    return re.sub(r"^ss ", "s ", m.group(1)) if m else inner
_jobs: dict[str, dict] = {}


def get_doc(doc_id: str) -> rb.Doc:
    with _docs_lock:
        if doc_id not in _docs:
            doc = rb.Doc(doc_id, "thes")
            doc.by_key = {}
            for j, n in enumerate(doc.nodes):
                doc.by_key.setdefault(n["key"].split("~")[0], j)
            _docs[doc_id] = doc
        return _docs[doc_id]


def all_questions() -> dict[str, dict]:
    out = {}
    for name in QUESTION_FILES:
        p = ROOT / "eval" / name
        if p.exists():
            for q in json.loads(p.read_text(encoding="utf-8"))["questions"]:
                out[q["id"]] = {"id": q["id"], "doc": q["doc"], "question": q["question"],
                                "set": "fresh" if name.startswith("fresh") else "original"}
    return out


def list_runs(scope: str = "workspace") -> list[dict]:
    """Every memo-dialogue run folder with its question folders, newest first.
    In the demo scope: the demo bundle only, in manifest order, each item with its title and summary."""
    root = runs_root(scope)
    questions = all_questions()
    runs = []
    for run in sorted(root.glob("*-memo-dialogue"), reverse=True):
        items = []
        for memo in sorted(run.glob("*/*/memo.md")):
            qid, model = memo.parent.name, memo.parent.parent.name
            readers = [r for r in READERS if (memo.parent / f"{r}.md").exists()]
            q = questions.get(qid) or _live_question(memo.parent)
            if not readers or not q:
                continue
            items.append({"run": run.name, "model": model, "id": qid, "doc": q["doc"],
                          "question": q["question"], "set": q.get("set", "live"), "readers": readers})
        if items:
            runs.append({"run": run.name, "items": items})
    # One entry per memo: a later run that re-read the same memo (memo_dialogue --reuse) adds its
    # readers to the run that built it.
    seen: dict[tuple, dict] = {}
    for run in reversed(runs):
        keep = []
        for it in run["items"]:
            k = (it["id"], it["model"], _memo_hash(root / it["run"] / it["model"] / it["id"]))
            if k in seen:
                seen[k]["readers"] = list(dict.fromkeys(seen[k]["readers"] + it["readers"]))
            else:
                seen[k] = it
                keep.append(it)
        run["items"] = keep
    runs = [r for r in runs if r["items"]]
    if scope == "demo":
        order = {(m["run"], m["model"], m["id"]): i for i, m in enumerate(load_manifest())}
        meta = {(m["run"], m["model"], m["id"]): m for m in load_manifest()}
        for r in runs:
            for it in r["items"]:
                m = meta.get((it["run"], it["model"], it["id"]), {})
                it["title"], it["summary"] = m.get("title", it["id"]), m.get("summary", "")
            r["items"].sort(key=lambda it: order.get((it["run"], it["model"], it["id"]), 99))
        runs.sort(key=lambda r: min(order.get((it["run"], it["model"], it["id"]), 99) for it in r["items"]))
    return runs


def _memo_hash(folder: Path) -> str:
    import hashlib
    return hashlib.sha1((folder / "memo.md").read_bytes()).hexdigest()


def sibling_folders(run: str, model: str, qid: str, scope: str = "workspace") -> list[Path]:
    """This run's folder, then other runs' folders holding the same memo for the same question."""
    root = runs_root(scope)
    first = root / run / model / qid
    h = _memo_hash(first)
    out = [first]
    for other in sorted(root.glob(f"*-memo-dialogue/{model}/{qid}/memo.md")):
        if other.parent != first and _memo_hash(other.parent) == h:
            out.append(other.parent)
    return out


def _live_question(folder: Path) -> dict | None:
    p = folder / "question.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def load_results(run: str, scope: str = "workspace") -> dict[tuple[str, str], dict]:
    out = {}
    p = runs_root(scope) / run / "results.jsonl"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                out[(r["model"].replace(":", "_").replace("/", "_"), r["id"])] = r
    return out


def item_detail(run: str, model: str, qid: str, scope: str = "workspace") -> dict:
    folder = runs_root(scope) / run / model / qid
    if not (folder / "memo.md").exists():
        raise KeyError(qid)
    q = all_questions().get(qid) or _live_question(folder) or {}
    memo = (folder / "memo.md").read_text(encoding="utf-8")
    result = load_results(run, scope).get((model, qid), {})
    build = result.get("build", {})
    readers = {}
    for r in READERS:
        for f in sibling_folders(run, model, qid, scope):
            if (f / f"{r}.md").exists():
                break
        else:
            continue
        p = f / f"{r}.md"
        rounds = (load_results(f.parent.parent.name, scope).get((model, qid)) or {}).get(r) or []
        readers[r] = {"markdown": p.read_text(encoding="utf-8"),
                      "rounds": [{"round": x.get("round"), "prompt_chars": x.get("prompt_chars"),
                                  "requests": x.get("requests") or [],
                                  "resolved": x.get("resolved") or [],
                                  "reply": x.get("reply", "")} for x in rounds]}
    known = q.get("doc") in DOC_IDS
    return {"run": run, "model": model, "id": qid, "question": q.get("question", ""), "doc": q.get("doc"),
            "doc_title": _doc_field(q["doc"], "title", scope) if known else q.get("doc"),
            "doc_chars": _doc_field(q["doc"], "chars", scope) if known else None, "memo": memo,
            "build": {k: build.get(k) for k in ("listing", "seconds", "calls", "sections_read", "timed_out")
                      if k in build},
            "units": _count_forms(folder), "readers": readers}


def _count_forms(folder: Path) -> dict:
    p = folder / "forms.json"
    if not p.exists():
        return {}
    forms = json.loads(p.read_text(encoding="utf-8")).get("forms", [])
    return {"units": len(forms), "relevant": sum(1 for f in forms if f.get("relevant")),
            "sections": len({f.get("node") for f in forms})}


def demo_source(doc_id: str, key: str) -> dict:
    """A pre-extracted provision from demo/sources.json. Never touches documents/."""
    if doc_id not in DOC_IDS:
        raise KeyError(doc_id)
    sources = _read_json(DEMO / "sources.json")
    return sources[doc_id][normalize_ref_key(key.split("~")[0])]


def source(doc_id: str, key: str) -> dict:
    try:
        doc = get_doc(doc_id)
    except FileNotFoundError:
        raise SourceUnavailable("source text not extracted; see README setup") from None
    base = key.split("~")[0]
    j = doc.by_key.get(base)
    if j is None:
        hits = mp.references_in(doc, key, None)
        if not hits:
            raise KeyError(key)
        j = hits[0]
    text = rb.clean_law(mp.whole_text(doc, j))
    return {"key": doc.nodes[j]["key"].split("~")[0], "label": doc.nodes[j].get("label", ""),
            "where": doc.where(j), "text": text[:60000], "truncated": len(text) > 60000}


# ---------------------------------------------------------------- live jobs

def start_job(doc_id: str, question: str, readers: list[str], model_name: str) -> str:
    job_id = uuid.uuid4().hex[:12]
    events: queue.Queue = queue.Queue()
    job = {"id": job_id, "events": events, "history": [], "done": False}
    _jobs[job_id] = job

    def emit(kind: str, **data):
        ev = {"t": round(time.time(), 2), "kind": kind, **data}
        job["history"].append(ev)
        events.put(ev)

    def work():
        try:
            client = None
            if "savant" in readers:
                key = os.environ.get("SUBQ_API_KEY")
                if not key:
                    raise RuntimeError("The Savant reader needs SUBQ_API_KEY in the server's environment.")
                import openai
                client = openai.OpenAI(api_key=key, base_url=md.mj.bm.BASE_URL, max_retries=0, timeout=3600)
            doc = get_doc(doc_id)
            run = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-memo-dialogue"
            model = rb.Model(model_name, os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434"), 65536,
                             show_fn=md.rl.ollama_show)
            qid = f"live-{job_id}"
            folder = RUNS / run / model_name.replace(":", "_").replace("/", "_") / qid
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "question.json").write_text(json.dumps({"id": qid, "doc": doc_id, "question": question,
                                                              "set": "live"}), encoding="utf-8")
            model.trace_path = folder / "trace.jsonl"
            emit("stage", stage="build", text=f"Local model {model_name} is reading {doc.title}")
            log = lambda s: emit("log", text=s)  # noqa: E731
            state = mp.build(model, doc, question, log=log)
            memo = mp.render(doc, question, state)
            (folder / "memo.md").write_text(memo, encoding="utf-8")
            emit("stage", stage="memo", text=f"Memo ready: {len(memo):,} characters, {state['calls']} local "
                                             f"model calls, {state['seconds']} s")
            q = {"id": qid, "question": question}
            result = {"id": qid, "model": model_name, "memo_chars": len(memo),
                      "build": {k: v for k, v in state.items() if k != "forms"}}
            original_ask = md.ask

            def logged_ask(reader, client_, prompt):
                emit("egress", reader=reader, chars=len(prompt),
                     text=f"Sent to {reader}: {len(prompt):,} characters (memo and supplements only)")
                return original_ask(reader, client_, prompt)

            md.ask = logged_ask
            try:
                for reader in readers:
                    emit("stage", stage="reader", text=f"{reader} is reading the memo")
                    result[reader] = md.dialogue(reader, client, model, doc, q, memo, state, folder, log)
            finally:
                md.ask = original_ask
            mp.save(folder / "forms.json", {"forms": [{k: v for k, v in f.items() if k != "text"}
                                                      for f in state["forms"]]})
            with (RUNS / run / "results.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(result, ensure_ascii=False, default=str) + "\n")
            emit("done", run=run, model=folder.parent.name, id=qid)
        except Exception as e:  # report every failure to the page
            emit("error", text=f"{type(e).__name__}: {e}")
        finally:
            job["done"] = True

    threading.Thread(target=work, daemon=True).start()
    return job_id


def _new_job() -> tuple[str, dict, callable]:
    job_id = uuid.uuid4().hex[:12]
    job = {"id": job_id, "events": queue.Queue(), "history": [], "done": False}

    def emit(kind: str, **data):
        ev = {"t": round(time.time(), 2), "kind": kind, **data}
        job["history"].append(ev)
        job["events"].put(ev)

    return job_id, job, emit


def _savant_client():
    if SAVANT_CLIENT_FACTORY is not None:
        return SAVANT_CLIENT_FACTORY()
    import openai
    return openai.OpenAI(api_key=os.environ["SUBQ_API_KEY"], base_url=md.mj.bm.BASE_URL, max_retries=0,
                         timeout=3600)


def start_map_job(matter_id: str) -> str:
    """Prepare: redact and check on this machine, then wait for approval. Never calls Savant."""
    job_id, job, emit = _new_job()
    matters.begin_map(matter_id, job_id)          # raises MatterError on 400/404/409
    _jobs[job_id] = job

    def work():
        try:
            matters.run_prepare(matter_id, emit, NAMES_MODEL_FACTORY or matters.ollama_names_model)
        finally:
            job["done"] = True

    threading.Thread(target=work, daemon=True).start()
    return job_id


def start_send_job(matter_id: str, review_id) -> str:
    """Send exactly the approved preparation to Savant."""
    job_id, job, emit = _new_job()
    rev = matters.begin_send(matter_id, job_id, review_id)   # the approval binding; raises 400/404/409
    _jobs[job_id] = job

    def work():
        try:
            try:
                client = _savant_client()
            except Exception as e:  # noqa: BLE001
                err = f"Savant client could not be created: {type(e).__name__}: {e}"
                matters._set(matter_id, map_status="failed", map_error=err)
                matters.ACTIVE.pop(matter_id, None)
                emit("error", text=err, canRetry=True)
                return
            matters.run_send(matter_id, rev, emit, client)
        finally:
            job["done"] = True

    threading.Thread(target=work, daemon=True).start()
    return job_id


def environment() -> dict:
    import urllib.request
    try:
        host = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
        with urllib.request.urlopen(f"{host}/api/tags", timeout=2) as r:
            models = [m["name"] for m in json.load(r).get("models", [])]
    except OSError:
        models = []
    return {"local_models": models,
            "savant": bool(os.environ.get("SUBQ_API_KEY")),
            "claude_cli": bool(shutil.which("claude")),
            "docs": [{"id": d, "title": _doc_field(d, "title")} for d in DOC_IDS],
            "demo_available": demo_available()}


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "SavantLocal/1"

    def log_message(self, fmt, *args):  # quiet
        pass

    def _json(self, obj, status=HTTPStatus.OK):
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _static(self, rel: str):
        p = (STATIC / (rel or "index.html")).resolve()
        if STATIC.resolve() not in p.parents or not p.is_file():
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
                 ".json": "application/json", ".woff2": "font/woff2", ".woff": "font/woff",
                 ".png": "image/png", ".ico": "image/x-icon",
                 ".webmanifest": "application/manifest+json"}.get(p.suffix, "application/octet-stream")
        body = p.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _host_ok(self) -> bool:
        # Refuse requests addressed to any other host name (DNS-rebinding guard).
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def do_GET(self):
        if not self._host_ok():
            return self._json({"error": "forbidden"}, HTTPStatus.FORBIDDEN)
        path = unquote(urlparse(self.path).path)
        parts = [p for p in path.split("/") if p]
        if parts and parts[0] == "api" and not self._origin_ok():
            return self._json({"error": "forbidden"}, HTTPStatus.FORBIDDEN)
        try:
            if not parts or parts[0] != "api":
                return self._static("/".join(parts))
            if parts[1:2] == ["demo"]:
                return self._get_demo(parts[2:])
            if parts[1:] == ["runs"]:
                return self._json(list_runs())
            if parts[1:2] == ["env"]:
                return self._json(environment())
            if parts[1:] == ["matters"]:
                return self._json({"public": matters.PUBLIC_AUTHORITIES,
                                   "client": [matters.to_wire(m) for m in matters.list_matters()]})
            if parts[1] == "matters" and len(parts) == 3:
                return self._json(matters.to_wire(matters.get(parts[2])))
            if parts[1] == "matters" and len(parts) >= 4 and parts[3] == "review":
                return self._get_review(parts)
            if parts[1:2] == ["explorer"] and len(parts) in (3, 4) and (len(parts) == 3 or parts[3] == "context"):
                return self._get_explorer(parts)
            if parts[1:] == ["dictation", "status"]:
                return self._json(DICTATION.status() if DICTATION else
                                  {"state": "unavailable", "model": "", "reason": "dictation is not loaded"})
            if parts[1] == "item" and len(parts) == 5 and all(_SAFE.match(p) for p in parts[2:]):
                return self._json(item_detail(*parts[2:]))
            if parts[1] == "source" and len(parts) == 4 and parts[2] in DOC_IDS:
                return self._json(source(parts[2], parts[3]))
            if parts[1] == "jobs" and len(parts) == 4 and parts[3] == "events":
                return self._stream(parts[2])
        except SourceUnavailable as e:
            return self._json({"error": str(e)}, HTTPStatus.NOT_FOUND)
        except KeyError:
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except matters.MatterError as e:
            return self._json({"error": e.message, **e.extra}, e.status)
        except explorer.ExplorerError as e:
            return self._json({"error": e.message}, e.status)
        return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def _get_explorer(self, parts: list[str]):
        """Overrides recorded in a map, for a public authority or a mapped client matter. Read-only: no job,
        no Savant call, no name-model call."""
        if len(parts) == 3:
            return self._json(explorer.load(parts[2]))
        q = parse_qs(urlparse(self.path).query)
        return self._json(explorer.context(parts[2], (q.get("pair") or [None])[0], (q.get("side") or [None])[0]))

    def _get_demo(self, rest: list[str]):
        """Read-only demo routes. Registered for GET only: no POST/PATCH/DELETE branch exists for them,
        and nothing here reaches jobs, matters or dictation."""
        if not demo_available():
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        try:
            if rest == ["runs"]:
                return self._json(list_runs("demo"))
            if rest == ["manifest"]:
                return self._json(load_manifest())
            if rest == ["answers"]:
                return self._json(_read_json(DEMO / "answers.json"))
            if rest[:1] == ["item"] and len(rest) == 4 and all(_SAFE.match(p) for p in rest[1:]):
                return self._json(item_detail(*rest[1:], scope="demo"))
            if rest[:1] == ["source"] and len(rest) == 3 and rest[1] in DOC_IDS:
                return self._json(demo_source(rest[1], rest[2]))
        except KeyError:
            pass
        return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def _get_review(self, parts: list[str]):
        """Comparison data for the redaction waiting for approval. Local only; never calls Savant."""
        mid = parts[2]
        if len(parts) == 4:
            rev = matters._review_or_409(mid)
            wire = {k: v for k, v in rev.items() if not k.startswith("_") and k not in ("matter_hash", "prompt_sha256")}
            return self._json({"reviewId": rev["review_id"], **(matters._review_summary(mid) or {}),
                               "files": wire["files"]})
        if len(parts) == 5 and parts[4] == "search":            # before the file route
            q = (parse_qs(urlparse(self.path).query).get("q") or [""])[0]
            return self._json(matters.search_review(mid, q))
        if len(parts) == 5:
            return self._json(matters.review_file(mid, parts[4]))
        raise KeyError(self.path)

    def _origin_ok(self) -> bool:
        """No Origin (same-origin GET, curl) is allowed; otherwise http(s) on a loopback host, any port
        (the Vite dev server on 5175 proxies here)."""
        origin = self.headers.get("Origin")
        if origin is None or origin == "":
            return True
        try:
            u = urlparse(origin)
            return u.scheme in ("http", "https") and u.hostname in ("127.0.0.1", "localhost")
        except ValueError:
            return False

    def _gate(self) -> bool:
        if not self._host_ok() or not self._origin_ok():
            self.close_connection = True
            self._json({"error": "forbidden"}, HTTPStatus.FORBIDDEN)
            return False
        return True

    def do_POST(self):
        # One gate for every POST: Host, then Origin, then dispatch through a table of known routes.
        if not self._gate():
            return None
        path = urlparse(self.path).path
        routes = {"/api/ask": self._post_ask, "/api/dictation/transcribe": self._post_transcribe,
                  "/api/matters": self._post_matter}
        route = routes.get(path)
        parts = [p for p in path.split("/") if p]
        if route is None and len(parts) == 4 and parts[:2] == ["api", "matters"]:
            route = {"files": lambda: self._post_files(parts[2]), "map": lambda: self._post_map(parts[2]),
                     "approve": lambda: self._post_approve(parts[2])}.get(parts[3])
        if route is None and parts[:2] == ["api", "matters"] and parts[3:] == ["review", "discard"]:
            route = lambda: self._post_discard(parts[2])  # noqa: E731
        if route is None:
            self.close_connection = True
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        return self._matter_call(route)

    def do_PATCH(self):
        if not self._gate():
            return None
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        if len(parts) == 3 and parts[:2] == ["api", "matters"]:
            return self._matter_call(lambda: self._patch_matter(parts[2]))
        return self._reject(HTTPStatus.NOT_FOUND, "not found")

    def do_DELETE(self):
        if not self._gate():
            return None
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        if len(parts) == 3 and parts[:2] == ["api", "matters"]:
            return self._matter_call(lambda: self._delete_matter(parts[2]))
        if len(parts) == 5 and parts[:2] == ["api", "matters"] and parts[3] == "files":
            return self._matter_call(lambda: self._json(
                {"matter": matters.to_wire(matters.remove_file(parts[2], parts[4]))}))
        return self._reject(HTTPStatus.NOT_FOUND, "not found")

    def _matter_call(self, fn):
        try:
            return fn()
        except matters.MatterError as e:
            return self._reject(e.status, e.message, **e.extra)

    def _content_length(self, limit: int) -> int:
        """Content-Length, checked: required, no Transfer-Encoding, digits, at most limit."""
        if self.headers.get("Transfer-Encoding") is not None:
            raise matters.MatterError(HTTPStatus.LENGTH_REQUIRED, "Content-Length is required")
        raw = self.headers.get("Content-Length")
        if raw is None:
            raise matters.MatterError(HTTPStatus.LENGTH_REQUIRED, "Content-Length is required")
        if not re.fullmatch(r"[0-9]{1,10}", raw.strip()):
            raise matters.MatterError(HTTPStatus.BAD_REQUEST, "bad Content-Length")
        n = int(raw)
        if n > limit:
            raise matters.MatterError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "request body too large")
        return n

    def _read_exact(self, n: int) -> bytes:
        body = self.rfile.read(n) if n else b""
        if len(body) != n:
            raise matters.MatterError(HTTPStatus.BAD_REQUEST, "incomplete body")
        return body

    def _read_json_body(self) -> dict:
        body = self._read_exact(self._content_length(MAX_JSON_BYTES))
        try:
            data = json.loads(body or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise matters.MatterError(HTTPStatus.BAD_REQUEST, "body is not valid JSON") from None
        if not isinstance(data, dict):
            raise matters.MatterError(HTTPStatus.BAD_REQUEST, "expected a JSON object")
        return data

    def _post_matter(self):
        m = matters.create(matters.from_wire(self._read_json_body(), partial=False))
        return self._json(matters.to_wire(m), HTTPStatus.CREATED)

    def _patch_matter(self, mid: str):
        fields = matters.from_wire(self._read_json_body(), partial=True)
        return self._json(matters.to_wire(matters.update(mid, fields)))

    def _delete_matter(self, mid: str):
        matters.delete(mid)
        explorer.invalidate(mid)
        return self._json({"deleted": mid})

    def _post_files(self, mid: str):
        # Everything that can be decided from the URL and headers is checked before the body is read.
        matters.get(mid)
        q = parse_qs(urlparse(self.path).query)
        name = matters.clean_filename((q.get("name") or [None])[0])
        ext = matters.file_ext(name)
        category = matters.check_category((q.get("category") or [None])[0])
        if mid in matters.ACTIVE:
            raise matters.MatterError(HTTPStatus.CONFLICT, "this matter is being mapped; wait for it to finish",
                                      job=matters.ACTIVE[mid])
        data = self._read_exact(self._content_length(matters.MAX_UPLOAD_BYTES))
        f, m, duplicate = matters.add_file(mid, name, data, category)
        wire_file = next(x for x in matters.to_wire(m)["files"] if x["id"] == f["id"])
        status = HTTPStatus.OK if duplicate else HTTPStatus.CREATED
        return self._json({"duplicate": duplicate, "file": wire_file, "matter": matters.to_wire(m)}, status)

    def _post_map(self, mid: str):
        # Prepare runs on this machine only, so it needs no API key. A body, if any, is not used;
        # read it so the connection stays in step.
        n = self._content_length(MAX_JSON_BYTES) if self.headers.get("Content-Length") else 0
        self._read_exact(n)
        job = start_map_job(mid)
        return self._json({"job": job}, HTTPStatus.ACCEPTED)

    def _post_approve(self, mid: str):
        if SAVANT_CLIENT_FACTORY is None and not os.environ.get("SUBQ_API_KEY"):
            raise matters.MatterError(HTTPStatus.SERVICE_UNAVAILABLE,
                                      "Sending needs SUBQ_API_KEY in the server's environment.")
        body = self._read_json_body()
        job = start_send_job(mid, body.get("reviewId"))
        return self._json({"job": job}, HTTPStatus.ACCEPTED)

    def _post_discard(self, mid: str):
        n = self._content_length(MAX_JSON_BYTES) if self.headers.get("Content-Length") else 0
        self._read_exact(n)
        m = matters.discard_review(mid)
        return self._json({"status": m["map_status"]})

    def _post_ask(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(min(length, 100_000)) or b"{}")
        doc_id, question = body.get("doc"), (body.get("question") or "").strip()
        readers = [r for r in body.get("readers", []) if r in READERS]
        if doc_id not in DOC_IDS or not question or not readers:
            return self._json({"error": "choose a document, a question and at least one reader"},
                              HTTPStatus.BAD_REQUEST)
        job = start_job(doc_id, question, readers, body.get("model") or "qwen3.5:4b")
        return self._json({"job": job})

    def _reject(self, http_status, message, **extra):
        # Unread request bytes must not be taken for the next request on this connection.
        self.close_connection = True
        return self._json({"error": message, **extra}, http_status)

    def _post_transcribe(self):
        """Audio in, text out. Every check runs before the body is read. Nothing is written to disk."""
        svc = DICTATION
        if svc is None or svc.state != "ready":
            st = svc.status() if svc else {"state": "unavailable", "reason": "dictation is not loaded"}
            return self._reject(HTTPStatus.SERVICE_UNAVAILABLE, st["reason"] or st["state"],
                                state=st["state"], reason=st["reason"])
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype not in dictation.DEMUXERS:
            return self._reject(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "unsupported audio type")
        if self.headers.get("Transfer-Encoding") is not None:
            return self._reject(HTTPStatus.LENGTH_REQUIRED, "Content-Length is required")
        raw = self.headers.get("Content-Length")
        if raw is None:
            return self._reject(HTTPStatus.LENGTH_REQUIRED, "Content-Length is required")
        if not re.fullmatch(r"[0-9]{1,10}", raw.strip()):
            return self._reject(HTTPStatus.BAD_REQUEST, "bad Content-Length")
        n = int(raw)
        if n > MAX_AUDIO_BYTES:
            return self._reject(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "audio too large")
        if n == 0:
            return self._json({"text": ""})
        body = self.rfile.read(n)
        if len(body) != n:
            return self._reject(HTTPStatus.BAD_REQUEST, "incomplete body")
        try:
            return self._json({"text": svc.transcribe(body, ctype)})
        except dictation.DictationError as e:
            return self._json({"error": e.message}, e.status)

    def _stream(self, job_id: str):
        job = _jobs.get(job_id)
        if not job:
            raise KeyError(job_id)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        sent = 0
        try:
            while True:
                while sent < len(job["history"]):
                    self.wfile.write(f"data: {json.dumps(job['history'][sent])}\n\n".encode("utf-8"))
                    sent += 1
                self.wfile.flush()
                if job["done"] and sent >= len(job["history"]):
                    return
                try:
                    job["events"].get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": keep-alive\n\n")
        except (BrokenPipeError, ConnectionResetError):
            return


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args(argv)
    global DICTATION
    if dictation is not None:
        DICTATION = dictation.DictationService()
        DICTATION.start()  # checks, then loads the speech model in the background
    stale = matters.recover_stale()
    if stale:
        print(f"{stale} matter(s) left mapping by a previous run were reset to needs re-map", flush=True)
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Open http://127.0.0.1:{args.port}/  (this machine only; Ctrl+C to stop)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
