"""Asking questions over a mapped client matter: the frozen corpus, the matter as a document, contract
citations, retrieval on small indexes, and the HTTP routes (ask, follow-up, source, item, delete).

No network: Savant is a scripted fake client, the name model a lookup table and the local model a fake
behind the real run_branches.Model. Run: .venv/bin/python -m unittest tests.test_matter_ask
"""
from __future__ import annotations

import hashlib
import http.client
import json
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "tests"))

import chat  # noqa: E402
import matters  # noqa: E402
import memo_pipeline as mp  # noqa: E402
import run_branches as rb  # noqa: E402
import server  # noqa: E402
from test_chat import fake_model  # noqa: E402
from test_matters import ANSWER, CONTRACT, CONTRACT_ENTITIES, NAMES, FakeNames, FakeSavant  # noqa: E402

SIDE_LETTER = ("1. SCOPE\n1.1 This letter varies the liability cap in clause 9.1 of Document 1.\n"
               "9. LIABILITY\n9.1 The varied cap is twice the annual charges.\n")
LETTER = ("Dear Sir or Madam,\nWe write about the late deliveries last quarter and the service credits "
          "that followed.\nYours faithfully,\nThe Supplier\n")
PARAPHRASE = {"entries": ANSWER["entries"] + [
    {"id": "e3", "topic": "maximum exposure", "keywords": ["most we could ever owe", "ceiling on damages"],
     "rule": {"ref": "D1:9.1", "summary": "Cap", "quote": "total liability"}, "modifiers": []}]}


def text_quoting_chat_fn(host, payload, timeout=0):
    """Like test_chat's fake, but quotes the provision's own first words (after its header line)."""
    user = payload["messages"][-1]["content"]
    body = user.split("\n\nProvision ", 1)[-1].split(":\n", 1)[-1].split("\n\nFill in", 1)[0]
    reply = {"relevant": "yes", "findings": [{"quote": " ".join(body.split()[:8]), "label": "topic"}],
             "pointers": [], "items": [], "sections": [], "keywords": []}
    return {"message": {"content": json.dumps(reply)}, "prompt_eval_count": 10, "eval_count": 5}


def quoting_model():
    return rb.Model("fake:1b", "http://127.0.0.1:1", 65536, chat_fn=text_quoting_chat_fn)


def run_map(mid, answer=None):
    """Prepare and approve, as the user would. Returns the events."""
    events = []
    emit = lambda kind, **d: events.append({"kind": kind, **d})  # noqa: E731
    matters.begin_map(mid, "job1")
    matters.run_prepare(mid, emit, lambda: FakeNames(NAMES), "fake-model")
    if events and events[-1]["kind"] == "review_ready":
        rev = matters.begin_send(mid, "job2", events[-1]["reviewId"])
        matters.run_send(mid, rev, emit, FakeSavant(answer or ANSWER))
    return events


class Store(unittest.TestCase):
    """A temporary matters folder per test."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._old = matters.MATTERS_DIR
        matters.MATTERS_DIR = self.tmp / "matters"
        matters.ACTIVE.clear()
        # The opening questions have their own tests (test_intake.py).
        p = mock.patch.object(matters.intake, "open_questions", lambda saved: [])
        p.start()
        self.addCleanup(p.stop)
        server._matter_docs.clear()

    def tearDown(self):
        matters.MATTERS_DIR = self._old
        matters.ACTIVE.clear()
        server._matter_docs.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def matter(self, files, answer=None, name="Kestrelwood supply dispute", mapped=True):
        m = matters.create(matters.from_wire({"name": name, "entities": CONTRACT_ENTITIES}, partial=False))
        for fname, text in files:
            matters.add_file(m["id"], fname, text.encode(), "Contract / Agreement")
        if mapped:
            ev = run_map(m["id"], answer)
            self.assertEqual(ev[-1]["kind"], "done", ev)
        return m["id"]

    def folder(self, mid):
        return matters.MATTERS_DIR / mid


# ------------------------------------------------------------------ the frozen corpus

class Corpus(Store):
    def test_send_freezes_the_corpus(self):
        mid = self.matter([("msa.txt", CONTRACT), ("side.txt", SIDE_LETTER)])
        f = self.folder(mid)
        text = (f / "corpus.txt").read_bytes()
        man = json.loads((f / "corpus.json").read_text())
        self.assertEqual(man["sha256"], hashlib.sha256(text).hexdigest())
        self.assertEqual(man["chars"], len(text.decode()))
        self.assertEqual(man["map_hash"], matters.get(mid)["map_hash"])
        self.assertEqual([x["name"] for x in man["files"]], ["msa.txt", "side.txt"])
        self.assertTrue(man["files"][0]["header"].startswith("=== Document 1 "))
        n = len(text.decode())
        for node in json.loads((f / "map.index.json").read_text())["nodes"]:
            a, b = node["chars"]
            self.assertTrue(0 <= a <= b <= n + 1 and a <= n, node["key"])

    def test_missing_approved_file_fails_the_send(self):
        mid = self.matter([("msa.txt", CONTRACT), ("side.txt", SIDE_LETTER)], mapped=False)
        events = []
        emit = lambda kind, **d: events.append({"kind": kind, **d})  # noqa: E731
        matters.begin_map(mid, "j1")
        matters.run_prepare(mid, emit, lambda: FakeNames(NAMES), "fake-model")
        rev = matters.begin_send(mid, "j2", events[-1]["reviewId"])
        m = matters.get(mid)
        matters._set(mid, files=m["files"][:1])          # a file vanished between approval and the index
        matters.run_send(mid, rev, emit, FakeSavant(ANSWER))
        self.assertEqual(events[-1]["kind"], "error")
        self.assertIn("no longer in the matter", events[-1]["text"])
        self.assertFalse((self.folder(mid) / "corpus.txt").exists())

    def test_concepts_from_entries_and_anchored(self):
        mid = self.matter([("msa.txt", CONTRACT)], PARAPHRASE)
        index = json.loads((self.folder(mid) / "map.index.json").read_text())
        by_label = {c["label"]: c for c in index["concepts"]}
        self.assertIn("liability cap", by_label)
        cap = by_label["maximum exposure"]                # keywords absent from the text
        self.assertEqual(cap["variants"], [])
        keys = {index["nodes"][i]["key"] for i, _ in cap["nodes"]}
        self.assertIn("D1:9.1", keys)
        doc = rb.Doc.from_matter(self.folder(mid), "x")
        self.assertIn("maximum exposure", [c["label"] for c in doc.concepts])

    def test_legacy_matter_is_prepared_again_not_skipped(self):
        mid = self.matter([("msa.txt", CONTRACT)])
        (self.folder(mid) / "corpus.txt").unlink()
        events = []
        matters.begin_map(mid, "j")
        matters.run_prepare(mid, lambda kind, **d: events.append({"kind": kind, **d}),
                            lambda: FakeNames(NAMES), "fake-model")
        self.assertEqual(events[-1]["kind"], "review_ready")
        self.assertEqual(matters.get(mid)["map_status"], "awaiting_review")

    def test_current_matter_is_still_skipped(self):
        mid = self.matter([("msa.txt", CONTRACT)])
        events = run_map(mid)
        self.assertEqual((events[-1]["kind"], events[-1].get("skipped")), ("done", True))


class Askable(Store):
    def reason(self, mid):
        w = matters.to_wire(matters.get(mid))
        return w["askable"], w["askableReason"]

    def test_every_status(self):
        mid = self.matter([("msa.txt", CONTRACT)])
        self.assertEqual(self.reason(mid), (True, None))
        cases = {"pending": "Not mapped yet.", "mapping": "Mapping in progress.",
                 "sending": "Mapping in progress.", "awaiting_review": "Waiting for your approval.",
                 "failed": "Mapping failed: map again.", "needs_remap": "Files changed since the map: map again."}
        self.assertEqual(set(cases) | {"mapped"}, set(matters.STATUSES))
        for status, why in cases.items():
            matters._set(mid, map_status=status)
            self.assertEqual(self.reason(mid), (False, why), status)
        matters._set(mid, map_status="mapped")
        matters.ACTIVE[mid] = "job"
        self.assertEqual(self.reason(mid), (False, "Mapping in progress."))
        matters.ACTIVE.clear()

    def test_never_mapped_and_legacy_and_mismatch(self):
        fresh = self.matter([("msa.txt", CONTRACT)], mapped=False)
        self.assertEqual(self.reason(fresh), (False, "Not mapped yet."))
        matters._set(fresh, map_status="needs_remap")
        self.assertEqual(self.reason(fresh), (False, "Not mapped yet."))
        mid = self.matter([("msa.txt", CONTRACT)])
        (self.folder(mid) / "corpus.json").unlink()
        self.assertEqual(self.reason(mid), (False, "Map again to ask questions."))
        mid2 = self.matter([("msa.txt", CONTRACT)])
        matters._set(mid2, map_hash="0" * 64)
        self.assertEqual(self.reason(mid2), (False, "Map again to ask questions."))

    def test_adding_a_file_after_mapping(self):
        mid = self.matter([("msa.txt", CONTRACT)])
        matters.add_file(mid, "side.txt", SIDE_LETTER.encode(), None)
        self.assertEqual(self.reason(mid), (False, "Files changed since the map: map again."))

    def test_public_authorities_are_askable(self):
        for p in matters.PUBLIC_AUTHORITIES:
            self.assertEqual((p["askable"], p["askableReason"]), (True, None))


# ------------------------------------------------------------------ the matter as a document

class MatterDoc(Store):
    def setUp(self):
        super().setUp()
        self.mid = self.matter([("msa.txt", CONTRACT), ("side.txt", SIDE_LETTER), ("letter.txt", LETTER)])
        self.doc = rb.Doc.from_matter(self.folder(self.mid), "Kestrelwood supply dispute")

    def key(self, i):
        return self.doc.nodes[i]["key"]

    def test_attributes_match_a_bundled_doc(self):
        for attr in ("id", "text", "index", "nodes", "starts", "resolver", "concepts", "_concept_tokens",
                     "global_lines", "title", "group_titles", "definitions", "ruleset", "file_names"):
            self.assertTrue(hasattr(self.doc, attr), attr)
        self.assertEqual((self.doc.ruleset, self.doc.title), ("contract", "Kestrelwood supply dispute"))
        self.assertEqual(self.doc.file_names, {"1": "msa.txt", "2": "side.txt", "3": "letter.txt"})

    def test_where_names_the_file(self):
        j = self.doc.resolver.by_key["D1:Schedule 2"]
        self.assertEqual(self.doc.where(j), "msa.txt › Schedule 2")
        self.assertEqual(self.doc.where(self.doc.resolver.by_key["D2:9.1"]), "side.txt")

    def test_tampered_corpus_is_refused(self):
        p = self.folder(self.mid) / "corpus.txt"
        p.write_text(p.read_text() + "x")
        with self.assertRaises(rb.MatterCorrupt):
            rb.Doc.from_matter(self.folder(self.mid), "x")

    def test_resolver_explicit_keys(self):
        r = self.doc.resolver
        self.assertEqual(self.key(r.resolve("D2:9.1")[0]), "D2:9.1")
        self.assertEqual(self.key(r.resolve("[D1:Schedule 2]")[0]), "D1:Schedule 2")
        self.assertEqual(self.key(r.resolve("D1:schedule 2")[0]), "D1:Schedule 2")
        self.assertEqual(self.key(r.resolve("D3")[0]), "D3")
        self.assertEqual(self.key(r.resolve("clause 9.1 of Document 2")[0]), "D2:9.1")
        self.assertEqual(r.resolve("D9:1.1"), [])

    def test_references_in_and_here(self):
        found = [self.key(j) for j in mp.references_in(self.doc, "See D1:9.4 and Schedule 2.", None)]
        self.assertEqual(found[:2], ["D1:9.4", "D1:Schedule 2"])
        # "clause 9.1" is in documents 1 and 2: the citing unit's document wins.
        self.assertEqual(self.key(mp.references_in(self.doc, "clause 9.1", None, here="2")[0]), "D2:9.1")
        self.assertEqual(self.key(mp.references_in(self.doc, "clause 9.1", None, here="1")[0]), "D1:9.1")
        self.assertEqual(self.key(mp.references_in(self.doc, "Document 2, clause 9.1", None)[0]), "D2:9.1")

    def test_classify(self):
        self.assertEqual(chat.classify(self.doc, "Show me clause 9.4")[0], "fetch")
        self.assertEqual(chat.classify(self.doc, "D2:9.1")[0], "fetch")
        self.assertEqual(chat.classify(self.doc, "What does Document 2 say about liability?")[0], "research")

    def test_question_keywords_on_a_small_matter(self):
        self.assertLess(len(self.doc.nodes), 200)
        self.assertTrue(rb.question_keywords(self.doc, "Are service credits owed for late deliveries?"))

    def test_small_matter_is_read_whole(self):
        state = mp.build(quoting_model(), self.doc, "Is liability capped?")
        canon = {self.doc.canonical(i) for i in range(len(self.doc.nodes))}
        self.assertEqual(state["sections_read"], len(canon))
        memo = mp.render(self.doc, "Is liability capped?", state)
        self.assertIn("Research memo — Kestrelwood supply dispute", memo)
        verified = [x for f in state["forms"] for x in f["findings"] if x["verified"]]
        self.assertTrue(verified)
        for x in verified:
            self.assertIn(" ".join(x["quote"].split()[:3]), " ".join(self.doc.text.split()))

    def test_empty_plan_reads_in_order_up_to_the_budget(self):
        with mock.patch.object(rb, "plan_reading", return_value=[]), \
                mock.patch.object(rb, "concordance", return_value=[]):
            budget = self.doc.node_size(0) + self.doc.node_size(1) + 1
            state = mp.build(fake_model(), self.doc, "q?", max_read_chars=budget)
        first = [f["node"] for f in state["forms"]][:2]
        self.assertEqual(first, [self.doc.canonical(0), self.doc.canonical(1)])

    def test_large_matter_keeps_its_plan(self):
        target = self.doc.resolver.by_key["D1:9.1"]
        with mock.patch.object(rb, "plan_reading", return_value=[(target, 0, "plan")]), \
                mock.patch.object(rb, "concordance", return_value=[]):
            state = mp.build(fake_model(), self.doc, "q?", max_read_chars=10)   # the matter does not fit
        self.assertEqual(state["forms"][0]["node"], target)
        self.assertLess(state["sections_read"], 6)


# ------------------------------------------------------------------ HTTP

def _no_savant():
    raise AssertionError("Savant must not be called when asking")


class Routes(Store):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        super().setUp()
        self.patches = [mock.patch.object(server, "RUNS", self.tmp / "runs"),
                        mock.patch.object(server, "SAVANT_CLIENT_FACTORY", _no_savant),
                        mock.patch.object(matters.bm, "call_savant", side_effect=AssertionError("no Savant")),
                        mock.patch.object(server, "_local_model", lambda name: quoting_model())]
        self.mid = self.matter([("msa.txt", CONTRACT), ("side.txt", SIDE_LETTER)])   # mapped before Savant is blocked
        self.handle = f"matter:{self.mid}"
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        super().tearDown()

    def req(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": f"127.0.0.1:{self.port}"}
        data = json.dumps(body).encode() if body is not None else None
        if data is not None:
            h["Content-Type"] = "application/json"
            h["Content-Length"] = str(len(data))
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        return r.status, (json.loads(raw) if raw else None)

    def events(self, job):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.request("GET", f"/api/jobs/{job}/events", headers={"Host": f"127.0.0.1:{self.port}"})
        text = conn.getresponse().read().decode()
        conn.close()
        return [json.loads(ln[6:]) for ln in text.splitlines() if ln.startswith("data: ")]

    def ask(self, question="Is liability capped?"):
        status, data = self.req("POST", "/api/ask", {"doc": self.handle, "question": question, "model": "fake:1b"})
        self.assertEqual(status, 202, data)
        done = self.events(data["job"])[-1]
        self.assertEqual(done["kind"] if "kind" in done else done.get("type"), "done", done)
        return done

    def test_ask_follow_up_source_and_item(self):
        done = self.ask()
        run, model, qid = done["run"], done["model"], done["id"]
        d = server.item_detail(run, model, qid)
        self.assertEqual((d["doc"], d["doc_title"], d["sent_total"]), (self.handle, "Kestrelwood supply dispute", 0))
        m = matters.get(self.mid)
        self.assertEqual(d["egress"], {"kind": "matter", "outbound_chars": m["outbound_chars"],
                                       "mapped_at": m["mapped_at"]})
        self.assertTrue(d["memo"].startswith("# Research memo — Kestrelwood supply dispute"))
        # fetch, then research
        for msg, route in (("Show me clause 9.4", "fetch"), ("Are there any exceptions to the cap?", "research")):
            status, data = self.req("POST", f"/api/chat/{run}/{model}/{qid}/followup", {"message": msg})
            self.assertEqual(status, 202, data)
            evs = self.events(data["job"])
            self.assertEqual([e.get("route") for e in evs if e.get("route")], [route])
            self.assertEqual(evs[-1].get("kind", evs[-1].get("type")), "done", evs[-1])
        # the source viewer
        status, src = self.req("GET", f"/api/source/{self.handle}/D1:9.1")
        self.assertEqual(status, 200, src)
        self.assertEqual((src["key"], src["where"]), ("D1:9.1", "msa.txt"))
        # the matter is deleted: the chat stays readable, follow-ups and sources are refused
        self.assertEqual(self.req("DELETE", f"/api/matters/{self.mid}")[0], 200)
        d2 = server.item_detail(run, model, qid)
        self.assertEqual((d2["doc_title"], d2["doc_chars"], d2["egress"]),
                         (d["doc_title"], d["doc_chars"], d["egress"]))
        status, _ = self.req("POST", f"/api/chat/{run}/{model}/{qid}/followup", {"message": "clause 9.4"})
        self.assertEqual(status, 404)
        self.assertEqual(self.req("GET", f"/api/source/{self.handle}/D1:9.1")[0], 404)

    def test_refusals_are_synchronous(self):
        jobs_before = set(server._jobs)

        def status(handle):
            return self.req("POST", "/api/ask", {"doc": handle, "question": "Q?", "model": "fake:1b"})[0]

        self.assertEqual(status("matter:../etc"), 400)
        self.assertEqual(status("matter:m-000000000000"), 404)
        for st, code in (("pending", 409), ("awaiting_review", 409), ("failed", 409), ("needs_remap", 409),
                         ("mapping", 409)):
            matters._set(self.mid, map_status=st)
            self.assertEqual(status(self.handle), code, st)
        matters._set(self.mid, map_status="mapped")
        matters.ACTIVE[self.mid] = "j"
        self.assertEqual(status(self.handle), 409)
        matters.ACTIVE.clear()
        (self.folder(self.mid) / "corpus.json").rename(self.folder(self.mid) / "corpus.bak")
        self.assertEqual(status(self.handle), 409)                       # legacy
        (self.folder(self.mid) / "corpus.bak").rename(self.folder(self.mid) / "corpus.json")
        p = self.folder(self.mid) / "corpus.txt"
        p.write_text(p.read_text() + "tampered")
        self.assertEqual(status(self.handle), 422)
        self.assertEqual(set(server._jobs), jobs_before)                  # no job was created

    def test_remap_evicts_the_cached_doc(self):
        first = server.get_doc(self.handle)
        self.assertIs(server.get_doc(self.handle), first)
        matters.add_file(self.mid, "letter.txt", LETTER.encode(), None)
        with mock.patch.object(matters.bm, "call_savant", side_effect=lambda *a, **k: (json.dumps(ANSWER), "completed", {})):
            self.assertEqual(run_map(self.mid)[-1]["kind"], "done")
        second = server.get_doc(self.handle)
        self.assertIsNot(second, first)
        self.assertEqual(len(second.file_names), 3)


class RefKeys(unittest.TestCase):
    def test_contract_keys(self):
        for inner, want in (("D1", "D1"), ("D1:9.1", "D1:9.1"), ("D2:Schedule 2", "D2:Schedule 2"),
                            ("D1:9.1 (liability)", "D1:9.1"), ("D12:Annexure A", "D12:Annexure A"),
                            ("s 292A", "s 292A"), ("52.204-25", "52.204-25"), ("EE:207", "EE:207")):
            self.assertEqual(server.normalize_ref_key(inner), want, inner)


if __name__ == "__main__":
    unittest.main()
