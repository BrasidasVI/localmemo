"""Client matters: storage, extraction, the redacted map pipeline, the contract index and the HTTP API.

No network: Savant is a scripted fake client and the local name model a lookup table.
"""
import http.client
import io
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "app"))
import build_index as bi  # noqa: E402
import matters  # noqa: E402

CONTRACT = (ROOT / "samples" / "private" / "supply_agreement.txt").read_text(encoding="utf-8")


# ------------------------------------------------------------------ fakes

class FakeNames:
    """Labels capitalised phrases by lookup; anything unknown is OTHER (kept)."""

    def __init__(self, labels=None):
        self.labels = labels or {}
        self.asked = []

    def chat(self, system, prompt, **kw):
        rows = [ln for ln in prompt.splitlines() if ln[:1].isdigit() and '. "' in ln]
        phrases = [ln.split('"')[1] for ln in rows]
        self.asked += phrases
        return json.dumps({"labels": [{"n": i + 1, "label": self.label(p, ln)}
                                      for i, (p, ln) in enumerate(zip(phrases, rows))]})

    def label(self, phrase, row):
        lab = self.labels.get(phrase, "OTHER")
        if isinstance(lab, tuple):              # (label, word the sentence must contain)
            lab = lab[0] if lab[1] in row else "OTHER"
        return lab


class FakeSavant:
    """client.responses.create(..., stream=True) -> events; records every prompt it was sent."""

    def __init__(self, answer=None, raw=None, delay=0.0):
        self.prompts, self.inputs = [], []
        self.raw = raw if raw is not None else json.dumps(answer or {"entries": []})
        self.delay = delay
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, model, input, reasoning, stream, store, prompt_cache_key=None):
        assert store is False                   # nothing of a matter may be stored at the service
        self.inputs.append(input)
        self.prompts.append(input if isinstance(input, str) else input[-1]["content"])
        if self.delay:
            time.sleep(self.delay)
        done = SimpleNamespace(type="response.completed",
                               response=SimpleNamespace(status="completed", usage={"input_tokens": 1234}))
        return iter([SimpleNamespace(type="response.output_text.delta", delta=self.raw), done])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._old = matters.MATTERS_DIR
        matters.MATTERS_DIR = self.tmp / "matters"
        matters.ACTIVE.clear()
        # The opening questions have their own tests (test_intake.py).
        p = mock.patch.object(matters.intake, "open_questions", lambda saved: [])
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        matters.MATTERS_DIR = self._old
        matters.ACTIVE.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def new(self, **kw):
        body = {"name": "Kestrelwood supply dispute", **kw}
        return matters.create(matters.from_wire(body, partial=False))

    def run_job(self, mid, client, names=None, factory=None, approve=True):
        """Prepare, then (if it stopped for review) approve and send, as the user would."""
        events = []
        emit = lambda kind, **d: events.append({"kind": kind, **d})  # noqa: E731
        matters.begin_map(mid, "job1")
        matters.run_prepare(mid, emit, factory or (lambda: names or FakeNames()), "fake-model")
        if approve and events and events[-1]["kind"] == "review_ready":
            rev = matters.begin_send(mid, "job2", events[-1]["reviewId"])
            matters.run_send(mid, rev, emit, client)
        return events


def docx_bytes(paragraphs, big=False):
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = f'<?xml version="1.0"?><w:document {w}><w:body>{body}</w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", xml + (" " * (matters.MAX_DOCX_XML_BYTES + 1) if big else ""))
    return buf.getvalue()


def pdf_bytes(text, password=None):
    """A one-page PDF with real text, written by hand (pypdf cannot lay out text)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + o + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    data = out.getvalue()
    if password:
        import pypdf
        w = pypdf.PdfWriter(clone_from=pypdf.PdfReader(io.BytesIO(data)))
        w.encrypt(password)
        b = io.BytesIO()
        w.write(b)
        data = b.getvalue()
    return data


# ------------------------------------------------------------------ store

class StoreTest(Base):
    def test_create_patch_delete_and_wire(self):
        m = self.new(matterNumber="2026-0412", entities=[{"name": "Acme Pty Ltd", "kind": "party", "aliases": ["Acme", " "]}])
        self.assertRegex(m["id"], r"^m-[0-9a-f]{12}$")
        self.assertEqual(m["entities"], [{"name": "Acme Pty Ltd", "kind": "PARTY", "aliases": ["Acme"]}])
        w = matters.to_wire(m)
        self.assertEqual((w["matterNumber"], w["mapStatus"], w["activeJobId"]), ("2026-0412", "pending", None))
        self.assertNotIn("matter_number", w)
        m2 = matters.update(m["id"], matters.from_wire({"name": "Renamed"}, partial=True))
        self.assertEqual((m2["name"], m2["matter_number"]), ("Renamed", "2026-0412"))
        self.assertEqual([x["id"] for x in matters.list_matters()], [m["id"]])
        matters.delete(m["id"])
        self.assertEqual(matters.list_matters(), [])

    def test_entity_validation(self):
        for bad in ([{"name": "", "kind": "PERSON"}], [{"name": "X", "kind": "ROBOT"}],
                    [{"name": "X", "kind": "PERSON", "aliases": "nope"}], "nope", [1]):
            with self.assertRaises(matters.MatterError) as cm:
                matters.validate_entities(bad)
            self.assertEqual(cm.exception.status, 400)
        with self.assertRaises(matters.MatterError):
            matters.from_wire({"name": "  "}, partial=False)

    def test_ids_and_paths(self):
        m = self.new()
        for bad in ("../x", "m-123", "f-0123456789abcdef", m["id"] + "/..", "m-ABCDEF012345"):
            with self.assertRaises(matters.MatterError) as cm:
                matters.get(bad)
            self.assertEqual(cm.exception.status, 404)
        with self.assertRaises(matters.MatterError):
            matters.remove_file(m["id"], m["id"])      # a matter id is not a file id
        self.assertEqual(matters.clean_filename("../../etc/passwd.txt"), "passwd.txt")
        self.assertEqual(matters.clean_filename("C:\\docs\\MSA.pdf"), "MSA.pdf")
        with self.assertRaises(matters.MatterError):
            matters.clean_filename("..")

    def test_atomic_write_leaves_no_temp_files(self):
        m = self.new()
        for i in range(5):
            matters.update(m["id"], {"name": f"n{i}"})
        names = sorted(p.name for p in (matters.MATTERS_DIR / m["id"]).iterdir())
        self.assertEqual(names, ["matter.json"])

    def test_recover_stale_only_at_startup(self):
        m = self.new()
        matters.add_file(m["id"], "a.txt", b"Some text.", None)
        matters.begin_map(m["id"], "live")
        # a normal read during a live job leaves it alone
        self.assertEqual(matters.get(m["id"])["map_status"], "mapping")
        self.assertEqual(matters.to_wire(matters.list_matters()[0])["activeJobId"], "live")
        self.assertEqual(matters.recover_stale(), 0)            # still active in this process
        matters.ACTIVE.clear()                                  # as after a restart
        self.assertEqual(matters.recover_stale(), 1)
        m = matters.get(m["id"])
        self.assertEqual((m["map_status"], m["map_error"]), ("needs_remap", "interrupted (server restarted)"))

    def test_409_while_mapping(self):
        m = self.new()
        f, _, _ = matters.add_file(m["id"], "a.txt", b"Some text.", None)
        matters.begin_map(m["id"], "live")
        for call in (lambda: matters.update(m["id"], {"name": "x"}), lambda: matters.delete(m["id"]),
                     lambda: matters.add_file(m["id"], "b.txt", b"more", None),
                     lambda: matters.remove_file(m["id"], f["id"]), lambda: matters.begin_map(m["id"], "again")):
            with self.assertRaises(matters.MatterError) as cm:
                call()
            self.assertEqual(cm.exception.status, 409)

    def test_patch_entities_or_number_needs_remap(self):
        m = self.new()
        matters.add_file(m["id"], "a.txt", b"Some text.", None)
        matters._set(m["id"], map_status="mapped")
        m = matters.update(m["id"], matters.from_wire({"matterNumber": "2026-1"}, partial=True))
        self.assertEqual(m["map_status"], "needs_remap")


# ------------------------------------------------------------------ extraction and files

class ExtractTest(Base):
    def test_text_types(self):
        self.assertEqual(matters.extract_text(b"\xef\xbb\xbfHello\r\nworld", ".txt"), "Hello\nworld\n")
        self.assertEqual(matters.extract_text("caf\xe9".encode("latin-1"), ".md"), "caf\xe9\n")
        html = b"<html><head><style>p{}</style><script>var secret=1</script></head><body><p>Clause 1</p><p>Clause 2</p></body></html>"
        out = matters.extract_text(html, ".html")
        self.assertIn("Clause 1", out)
        self.assertNotIn("secret", out)
        self.assertNotIn("p{}", out)
        self.assertIn("Term", matters.extract_text(b"<a><b>Term</b></a>", ".xml"))

    def test_docx(self):
        self.assertEqual(matters.extract_text(docx_bytes(["1. DEFINITIONS", "1.1 In this deed"]), ".docx"),
                         "1. DEFINITIONS\n1.1 In this deed\n")
        for bad in (docx_bytes(["x"], big=True), b"not a zip"):
            with self.assertRaises(matters.MatterError) as cm:
                matters.extract_text(bad, ".docx")
            self.assertEqual(cm.exception.status, 422)

    def test_pdf(self):
        self.assertIn("Liability is capped", matters.extract_text(pdf_bytes("Liability is capped"), ".pdf"))
        for bad in (b"%PDF-1.4 garbage", pdf_bytes("secret", password="pw")):
            with self.assertRaises(matters.MatterError) as cm:
                matters.extract_text(bad, ".pdf")
            self.assertEqual(cm.exception.status, 422)

    def test_unsupported_and_empty(self):
        with self.assertRaises(matters.MatterError) as cm:
            matters.file_ext("tool.exe")             # images are accepted now (read with OCR)
        self.assertEqual(cm.exception.status, 415)
        with self.assertRaises(matters.MatterError) as cm:
            matters.extract_text(b"  \n ", ".txt")
        self.assertEqual(cm.exception.status, 422)

    def test_dedup_and_no_orphans(self):
        m = self.new()
        f1, _, dup1 = matters.add_file(m["id"], "MSA.txt", b"Clause text", None)
        f2, m2, dup2 = matters.add_file(m["id"], "copy.txt", b"Clause text", None)
        self.assertEqual((dup1, dup2, f1["id"], len(m2["files"])), (False, True, f2["id"], 1))
        self.assertEqual(f1["category"], "Contract / Agreement")
        with self.assertRaises(matters.MatterError):
            matters.add_file(m["id"], "scan.pdf", b"%PDF broken", None)
        folder = matters.MATTERS_DIR / m["id"]
        self.assertEqual(len(list((folder / "files").iterdir())), 1)
        self.assertEqual(len(list((folder / "text").iterdir())), 1)
        m3 = matters.remove_file(m["id"], f1["id"])
        self.assertEqual((m3["map_status"], list((folder / "files").iterdir())), ("pending", []))


# ------------------------------------------------------------------ pipeline

ANSWER = {"entries": [
    {"id": "e1", "topic": "liability cap", "rule": {"ref": "clause 9.1", "summary": "Cap for [PARTY_1]", "quote": "total liability"},
     "modifiers": [{"ref": "9.4", "kind": "exception", "silent": True, "quote": "do not apply",
                    "effect": "Excluded for \"confidentiality\"\nbreaches by [PARTY_1]"}]},
    {"id": "e2", "topic": "prices", "rule": {"ref": "4.1", "summary": "Fixed", "quote": "prices"},
     "modifiers": [{"ref": "Schedule 2", "kind": "override", "silent": True, "quote": "CPI"}]}]}

CONTRACT_ENTITIES = [{"name": "Kestrelwood Fabrication Pty Ltd", "kind": "PARTY", "aliases": ["Kestrelwood"]}]
NAMES = {"Callum Strathdee": "PERSON", "Anika Brennan-Moss": "PERSON", "Tobias Fennimore-Grant": "PERSON",
         "Truganina": "PLACE", "Sydney": "PLACE", "Marlow Health": "ORGANISATION"}


class PipelineTest(Base):
    def setUp(self):
        super().setUp()
        self.m = self.new(matterNumber="KW-2026-0412", entities=CONTRACT_ENTITIES)
        self.mid = self.m["id"]

    def add(self, name, text, category=None):
        return matters.add_file(self.mid, name, text.encode(), category)[0]

    def test_full_run_sends_only_redacted_text(self):
        self.add("Kestrelwood supply dispute MSA.txt",
                 CONTRACT + "\nMatter KW-2026-0412. The end customer is Marlow Health.\n")
        # Marlow Health is found by the model only in document 2, but also occurs in document 1.
        self.add("side letter.txt", "1. SCOPE\n1.1 Marlow Health and Kestrelwood vary clause 9.1.\n")
        matters.update(self.mid, {"entities": CONTRACT_ENTITIES})
        names = FakeNames({**NAMES, "Marlow Health": ("ORGANISATION", "vary")})
        client = FakeSavant(ANSWER)
        ev = self.run_job(self.mid, client, names)
        self.assertEqual(ev[-1]["kind"], "done", ev)
        self.assertEqual(len(client.prompts), 1)
        sent = client.prompts[0]
        for private in ("Kestrelwood", "Callum Strathdee", "Anika Brennan-Moss", "KW-2026-0412", "Truganina",
                        "Kestrelwood supply dispute", "side letter", "MSA.txt", "0412 558 903", "$4,200,000", "Marlow Health"):
            self.assertNotIn(private.lower(), sent.lower(), private)
        self.assertIn("=== Document 1 (Contract / Agreement) ===\n", sent)
        self.assertIn("=== Document 2 (Research & Authorities) ===\n", sent)
        self.assertIn("Matter title: Client matter", sent)
        m = matters.get(self.mid)
        self.assertEqual((m["map_status"], m["input_tokens"], m["outbound_chars"]), ("mapped", 1234, len(sent)))
        self.assertNotIn(self.mid, matters.ACTIVE)
        folder = matters.MATTERS_DIR / self.mid
        self.assertEqual((folder / "redacted" / "prompt.txt").read_text(), sent)
        restored = json.loads((folder / "map.json").read_text())
        effect = restored["entries"][0]["modifiers"][0]["effect"]
        self.assertIn("Kestrelwood Fabrication Pty Ltd", effect)
        self.assertIn('"confidentiality"\n', effect)
        index = json.loads((folder / "map.index.json").read_text())
        self.assertEqual(index["doc_id"], self.mid)
        keys = {n["key"]: n for n in index["nodes"]}
        self.assertIn("D1:Schedule 2", keys)
        link_keys = {index["nodes"][j]["key"] for j in keys["D1:9.1"]["links"]}
        self.assertIn("D1:9.4", link_keys)
        egress = [e for e in ev if e["kind"] == "egress"]
        self.assertEqual(egress[0]["chars"], len(sent))

    def test_unchanged_matter_skips_savant(self):
        self.add("a.txt", CONTRACT)
        client = FakeSavant(ANSWER)
        self.run_job(self.mid, client)
        ev = self.run_job(self.mid, client)
        self.assertEqual(len(client.prompts), 1)
        self.assertEqual((ev[-1]["kind"], ev[-1].get("skipped")), ("done", True))
        self.assertEqual(matters.get(self.mid)["map_status"], "mapped")
        self.assertNotIn(self.mid, matters.ACTIVE)
        (matters.MATTERS_DIR / self.mid / "map.index.json").unlink()
        self.run_job(self.mid, client)
        self.assertEqual(len(client.prompts), 2)

    def test_category_changes_hash(self):
        f = self.add("a.txt", CONTRACT)
        m = matters.get(self.mid)
        h1 = matters.matter_hash(m, "x")
        m["files"][0]["category"] = "Pleadings & Motions"
        self.assertNotEqual(h1, matters.matter_hash(m, "x"))
        self.assertTrue(f)

    def test_common_file_name_warns_not_blocks(self):
        m = matters.create(matters.from_wire({"name": "Supply"}, partial=False))
        matters.add_file(m["id"], "Agreement.pdf", pdf_bytes("This Agreement starts today."), None)
        matters.add_file(m["id"], "Contract.txt", b"The Contract and the Supply terms.", None)
        client = FakeSavant(ANSWER)
        ev = self.run_job(m["id"], client)
        self.assertEqual(ev[-1]["kind"], "done", ev)
        warnings = " ".join(e["text"] for e in ev if e["kind"] == "warning")
        self.assertIn("'Agreement'", warnings)
        self.assertIn("matter name 'Supply'", warnings)

    def no_repair(self):
        """Self-repair off, so that what it would fix reaches the user."""
        old = matters.REPAIR_ROUNDS
        matters.REPAIR_ROUNDS = 0
        self.addCleanup(setattr, matters, "REPAIR_ROUNDS", old)

    def test_a_redaction_bug_is_repaired_or_blocked_and_never_sent(self):
        text = "Notice to Harriet Quill at the office.\n"
        fid = self.add("a.txt", text)["id"]
        names = FakeNames({"Harriet Quill": "PERSON"})
        orig = matters.redact.Redactor.redact_spans
        self.addCleanup(setattr, matters.redact.Redactor, "redact_spans", orig)

        def broken(self, text):                                 # finds the names but replaces nothing
            orig(self, text)
            return text, []
        matters.redact.Redactor.redact_spans = broken
        client = FakeSavant(ANSWER)
        ev = self.run_job(self.mid, client, names, approve=False)
        self.assertEqual(ev[-1]["kind"], "review_ready", ev)
        rev = matters.current_review(self.mid)
        self.assertEqual(rev["problems"], [])
        self.assertNotIn("Quill", (rev["_dir"] / "prompt.txt").read_text(encoding="utf-8"))
        covered = "".join(text[x["start"]:x["end"]] for x in rev["repaired"] if x["fileId"] == fid)
        self.assertIn("Harriet", covered)
        self.assertIn("Quill", covered)
        self.no_repair()
        ev = self.run_job(self.mid, client, names, approve=False)
        self.assertTrue(ev[-1]["blocked"], ev)
        rev = matters.current_review(self.mid)
        self.assertFalse((rev["_dir"] / "prompt.txt").exists())
        with self.assertRaises(matters.MatterError) as cm:
            matters.begin_send(self.mid, "s", rev["review_id"])
        self.assertEqual((cm.exception.status, str(cm.exception)), (409, "blocked"))
        self.assertEqual(client.prompts, [])

    def test_a_block_says_where_and_what_to_redact(self):
        self.add("ok.txt", "Nothing here.\n")
        self.add("mail.txt", "Dear [x] Harriet Quill,\nWrite to kay@Orlanda today.\n")
        names = FakeNames({"Harriet Quill": "PERSON", "Orlanda": "ORGANISATION"})
        ev = self.run_job(self.mid, FakeSavant(ANSWER), names, approve=False)
        self.assertEqual((ev[-1]["kind"], ev[-1].get("blocked")), ("review_ready", None))
        rep, = matters.current_review(self.mid)["repaired"]
        self.assertEqual((rep["file"], rep["line"], rep["end"] - rep["start"]), ("mail.txt", 2, len("kay@Orlanda")))
        self.no_repair()
        ev = self.run_job(self.mid, FakeSavant(ANSWER), names, approve=False)
        self.assertEqual((ev[-1]["kind"], ev[-1]["blocked"], ev[-1]["problems"]), ("review_ready", True, 1))
        self.assertNotIn("Orlanda", json.dumps(ev))
        rev = matters.current_review(self.mid)
        item, = rev["problems"]
        self.assertEqual((item["file"], item["line"], item["endLine"], item["original"], item["term"], item["lineText"]),
                         ("mail.txt", 2, 2, "Write to kay@Orlanda today.", "kay@Orlanda", "Write to kay@Orlanda today."))
        self.assertRegex(item["redacted"], r"^Write to kay@\[PARTY_\d\] today\.$")
        matters.reapply_review(self.mid, rev["review_id"], [{"op": "exact", "text": item["term"]}])
        rev = matters.current_review(self.mid)
        self.assertEqual(rev["problems"], [])
        self.assertTrue((rev["_dir"] / "prompt.txt").exists())

    def test_name_model_unavailable_fails_closed(self):
        self.add("a.txt", CONTRACT)
        client = FakeSavant(ANSWER)

        def broken():
            raise RuntimeError("Local name model unavailable (test); nothing was sent.")
        ev = self.run_job(self.mid, client, factory=broken)
        self.assertEqual(client.prompts, [])
        self.assertIn("unavailable", ev[-1]["text"])
        self.assertEqual(matters.get(self.mid)["map_status"], "failed")
        self.assertNotIn(self.mid, matters.ACTIVE)

    def test_ollama_probe_does_not_swallow(self):
        with self.assertRaises(RuntimeError):
            matters.ollama_names_model("qwen3.5:4b", host="http://127.0.0.1:9")

    def test_unreadable_answer(self):
        self.add("a.txt", CONTRACT)
        ev = self.run_job(self.mid, FakeSavant(raw="I cannot help with that."))
        self.assertEqual(ev[-1]["kind"], "error")
        self.assertTrue((matters.MATTERS_DIR / self.mid / "map.raw.txt").exists())
        m = matters.get(self.mid)
        self.assertEqual(m["map_status"], "failed")
        self.assertIn("map.raw.txt", m["map_error"])

    def test_size_cap(self):
        self.add("a.txt", CONTRACT)
        old = matters.MAX_PROMPT_TOKENS
        matters.MAX_PROMPT_TOKENS = 100
        try:
            client = FakeSavant(ANSWER)
            ev = self.run_job(self.mid, client)
        finally:
            matters.MAX_PROMPT_TOKENS = old
        self.assertEqual(client.prompts, [])
        self.assertIn("limit", ev[-1]["text"])

    def test_restore_tree_handles_quotes(self):
        r = matters.redact.Redactor({"entities": [{"name": 'Say "Hi" \\ Co\nLtd', "kind": "PARTY"}]})
        r.redact('Say "Hi" \\ Co\nLtd')
        out = matters.restore_tree({"a": ["[PARTY_1] x", {"b": "[PARTY_1]"}], "n": 3}, r)
        self.assertEqual(out, {"a": ['Say "Hi" \\ Co\nLtd x', {"b": 'Say "Hi" \\ Co\nLtd'}], "n": 3})


class ReviewTest(Base):
    """Prepare stops for approval; approval is bound to exactly what was prepared."""

    def setUp(self):
        super().setUp()
        self.m = self.new(matterNumber="KW-2026-0412", entities=CONTRACT_ENTITIES)
        self.mid = self.m["id"]
        self.f = matters.add_file(self.mid, "MSA.txt", CONTRACT.encode(), None)[0]

    def prepare(self, factory=None):
        ev = []
        matters.begin_map(self.mid, "p")
        matters.run_prepare(self.mid, lambda k, **d: ev.append({"kind": k, **d}),
                            factory or (lambda: FakeNames(NAMES)), "fake-model")
        return ev

    def send(self, review_id, client):
        ev = []
        rev = matters.begin_send(self.mid, "s", review_id)
        matters.run_send(self.mid, rev, lambda k, **d: ev.append({"kind": k, **d}), client)
        return ev

    def code(self, fn):
        with self.assertRaises(matters.MatterError) as cm:
            fn()
        return cm.exception.status

    def test_prepare_sends_nothing_and_approve_sends_exact_bytes(self):
        ev = self.prepare()
        self.assertEqual(ev[-1]["kind"], "review_ready")
        rid = ev[-1]["reviewId"]
        self.assertEqual(matters.get(self.mid)["map_status"], "awaiting_review")
        self.assertNotIn(self.mid, matters.ACTIVE)
        prompt = (matters.current_review(self.mid)["_dir"] / "prompt.txt").read_text(encoding="utf-8")
        client = FakeSavant(ANSWER)
        ev = self.send(rid, client)
        self.assertEqual(ev[-1]["kind"], "done", ev)
        self.assertEqual(client.prompts, [prompt])
        m = matters.get(self.mid)
        self.assertEqual(m["map_status"], "mapped")
        self.assertIsNone(matters.current_review(self.mid))
        sent = matters.MATTERS_DIR / self.mid / "redacted"
        self.assertEqual(sorted(x.name for x in sent.iterdir()),
                         ["name_labels.local.json", "names.local.json", "prompt.txt", "redaction_map.local.json"])
        self.assertEqual(self.prepare()[-1].get("skipped"), True)        # unchanged: no review, no send

    def test_wrong_or_stale_review_id(self):
        rid = self.prepare()[-1]["reviewId"]
        self.assertEqual(self.code(lambda: matters.begin_send(self.mid, "s", "0" * 24)), 409)
        self.assertEqual(self.code(lambda: matters.begin_send(self.mid, "s", "nope")), 400)
        matters.update(self.mid, matters.from_wire({"name": "Renamed"}, partial=True))   # not in the prompt
        self.assertEqual(matters.current_review(self.mid)["review_id"], rid)
        matters.update(self.mid, matters.from_wire({"entities": []}, partial=True))     # changes the text
        self.assertIsNone(matters.current_review(self.mid))
        self.assertEqual(matters.get(self.mid)["map_status"], "needs_remap")
        self.assertEqual(self.code(lambda: matters.begin_send(self.mid, "s", rid)), 404)

    def test_adding_or_removing_a_file_drops_the_review(self):
        rid = self.prepare()[-1]["reviewId"]
        f2 = matters.add_file(self.mid, "b.txt", b"Another clause.", None)[0]
        self.assertIsNone(matters.current_review(self.mid))
        self.prepare()
        matters.remove_file(self.mid, f2["id"])
        self.assertIsNone(matters.current_review(self.mid))
        self.assertEqual(self.code(lambda: matters.begin_send(self.mid, "s", rid)), 404)

    def test_tampered_prompt_is_refused(self):
        rid = self.prepare()[-1]["reviewId"]
        path = matters.current_review(self.mid)["_dir"] / "prompt.txt"
        path.write_text(path.read_text() + "Kestrelwood", encoding="utf-8")
        client = FakeSavant(ANSWER)
        self.assertEqual(self.code(lambda: matters.begin_send(self.mid, "s", rid)), 409)
        self.assertEqual(client.prompts, [])
        self.assertIsNone(matters.current_review(self.mid))

    def test_gate_rerun_at_send_blocks(self):
        rid = self.prepare()[-1]["reviewId"]
        d = matters.current_review(self.mid)["_dir"]
        names = json.loads((d / "names.local.json").read_text())
        names.append(["Business Day", "PERSON", "Business Day"])          # now "present" in the prompt
        (d / "names.local.json").write_text(json.dumps(names))
        client = FakeSavant(ANSWER)
        ev = self.send(rid, client)
        self.assertEqual((ev[-1]["kind"], ev[-1]["canRetry"], client.prompts), ("error", False, []))
        self.assertIsNone(matters.current_review(self.mid))
        self.assertEqual(matters.get(self.mid)["map_status"], "failed")

    def test_failed_reprepare_leaves_nothing_approvable(self):
        rid = self.prepare()[-1]["reviewId"]

        def broken():
            raise RuntimeError("Local name model unavailable (test); nothing was sent.")
        self.assertEqual(self.prepare(broken)[-1]["kind"], "error")
        self.assertIsNone(matters.current_review(self.mid))
        self.assertEqual(self.code(lambda: matters.begin_send(self.mid, "s", rid)), 404)

    def test_discard(self):
        self.prepare()
        self.assertEqual(matters.discard_review(self.mid)["map_status"], "needs_remap")
        self.assertEqual(self.code(lambda: matters.discard_review(self.mid)), 404)

    def test_send_failure_keeps_review_for_retry(self):
        rid = self.prepare()[-1]["reviewId"]
        ev = self.send(rid, FakeSavant(raw="not json"))
        self.assertEqual((ev[-1]["kind"], ev[-1]["canRetry"]), ("error", True))
        self.assertEqual(matters.get(self.mid)["map_status"], "failed")
        self.assertEqual(matters.current_review(self.mid)["review_id"], rid)
        self.assertEqual(self.send(rid, FakeSavant(ANSWER))[-1]["kind"], "done")

    def test_recover_stale_sending(self):
        rid = self.prepare()[-1]["reviewId"]
        matters.begin_send(self.mid, "s", rid)
        matters.ACTIVE.clear()                                         # as after a restart mid-send
        (matters.current_review(self.mid)["_dir"].parent / "junk.tmp-1").mkdir()
        self.assertEqual(matters.recover_stale(), 1)
        m = matters.get(self.mid)
        self.assertEqual(m["map_status"], "awaiting_review")
        self.assertIn("may or may not", m["map_error"])
        self.assertFalse((matters.MATTERS_DIR / self.mid / "review" / "junk.tmp-1").exists())

    def test_concurrent_approve_and_edit(self):
        for _ in range(5):
            rid = self.prepare()[-1]["reviewId"]
            barrier, results = threading.Barrier(3), []

            def approve():
                barrier.wait()
                try:
                    matters.begin_send(self.mid, "s", rid)
                    results.append("approve")
                except matters.MatterError:
                    pass

            def approve_again():
                barrier.wait()
                try:
                    matters.begin_send(self.mid, "s2", rid)
                    results.append("approve")
                except matters.MatterError:
                    pass

            def edit():
                barrier.wait()
                try:
                    matters.update(self.mid, {"entities": []})
                    results.append("edit")
                except matters.MatterError:
                    pass
            ts = [threading.Thread(target=f) for f in (approve, approve_again, edit)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(len(results), 1, results)
            matters.ACTIVE.clear()
            matters.update(self.mid, {"entities": CONTRACT_ENTITIES})
            m = matters.get(self.mid)
            matters._set(self.mid, map_status="needs_remap", map_hash=None)

    def test_comparison_aligns_and_marks(self):
        self.prepare()
        out = matters.review_file(self.mid, self.f["id"])
        o, r = out["original"], out["redacted"]
        self.assertEqual(len([x for x in out["rows"] if x["r"]]), r.count("\n") + 1)
        for a, b, ph in out["spans"]["left"]:
            self.assertNotIn("\n", ph)
        for a, b, ph in out["spans"]["right"]:
            self.assertEqual(r[a:b], ph)
        kest = next(mk for mk in out["marks"] if mk["canonical"] == "Kestrelwood Fabrication Pty Ltd")
        self.assertIn("Kestrelwood Fabrication Pty Ltd", kest["surfaces"])
        for row in out["rows"]:
            if row["op"] == "equal":
                self.assertEqual(o.split("\n")[row["l"] - 1], r.split("\n")[row["r"] - 1])
        self.assertEqual(self.code(lambda: matters.review_file(self.mid, "../x")), 404)
        self.assertEqual(self.code(lambda: matters.review_file(self.mid, "f-0000000000000000")), 404)

    def test_alignment_when_a_value_spans_lines(self):
        original = "Line one\nPay to Acme\nPty Ltd today.\nLast line\n"
        r = matters.redact.Redactor({"entities": [{"name": "Acme Pty Ltd", "kind": "PARTY", "aliases": []}]})
        r.names = [("Acme\nPty Ltd", "PARTY", "Acme Pty Ltd")]
        red, spans = r.redact_spans(original)
        self.assertEqual(red, "Line one\nPay to [PARTY_1] today.\nLast line\n")
        rows = matters.align_rows(original, red, spans)
        self.assertEqual(rows[:4], [{"l": 1, "r": 1, "op": "equal"}, {"l": 2, "r": 2, "op": "change"},
                                    {"l": 3, "r": None, "op": "left"}, {"l": 4, "r": 3, "op": "equal"}])
        self.assertEqual(original[spans[0][0]:spans[0][1]], "Acme\nPty Ltd")
        # a file that ends with a placeholder, and two placeholders side by side
        r2 = matters.redact.Redactor({"entities": [{"name": "Acme", "kind": "PARTY"}, {"name": "Beta", "kind": "PARTY"}]})
        red2, sp2 = r2.redact_spans("x Acme")
        self.assertEqual(matters.align_rows("x Acme", red2, sp2), [{"l": 1, "r": 1, "op": "change"}])
        red3, sp3 = r2.redact_spans("$5 $6\nok [SCHEDULE_1]\n")
        rows3 = matters.align_rows("$5 $6\nok [SCHEDULE_1]\n", red3, sp3)
        self.assertEqual([x["op"] for x in rows3], ["change", "equal", "equal"])

    def test_search(self):
        matters.add_file(self.mid, "b.txt", b"Notes: Kestrelwood\nFabrication and (a+b) items. Kestrelwoods.", None)
        self.prepare()
        res = matters.search_review(self.mid, "  kestrelwood   fabrication ")
        self.assertEqual(res["totals"]["redacted"], 0)
        self.assertGreater(res["totals"]["original"], 1)
        self.assertEqual(len(res["files"]), 2)
        res = matters.search_review(self.mid, "(a+b)")
        self.assertEqual(res["totals"], {"original": 1, "redacted": 1})
        res = matters.search_review(self.mid, "woods")
        self.assertTrue(res["partialWord"])
        for bad in ("   ", "a", "x" * 201, None):
            self.assertEqual(self.code(lambda bad=bad: matters.search_review(self.mid, bad)), 400)

    def test_redactor_from_saved_round_trip(self):
        r = matters.redact.Redactor({"entities": CONTRACT_ENTITIES})
        out = r.redact(CONTRACT)
        r2 = matters.redact.Redactor.from_saved(json.loads(json.dumps(r.table)), json.loads(json.dumps(r.names)))
        self.assertEqual((r2.check(out), r2.restore(out)), (r.check(out), r.restore(out)))
        self.assertEqual(r2._placeholder("PARTY", "Brand New Co"), f"[PARTY_{r._counts['PARTY'] + 1}]")


# ------------------------------------------------------------------ contract index

class ContractIndexTest(unittest.TestCase):
    def build(self, docs, v1=None):
        text = "".join(f"=== Document {n} (Contract / Agreement) ===\n{t}\n" for n, t in enumerate(docs, 1))
        return bi.build_from("contract", text, v1 or {}, doc_id="m-000000000000")

    def test_sample_contract_segments(self):
        d = self.build([CONTRACT], {"entries": [{"rule": {"ref": "4.1"}, "modifiers": [{"ref": "Schedule 2"}]}]})
        keys = [n["key"] for n in d["nodes"]]
        self.assertIn("D1:1", keys)
        self.assertIn("D1:Schedule 1", keys)
        self.assertEqual(keys.count("D1:1"), 1)
        sched = next(n for n in d["nodes"] if n["key"] == "D1:Schedule 2")
        self.assertGreater(sched["lines"][1] - sched["lines"][0], 3)    # its numbered items stay inside
        self.assertFalse([k for k in keys if k.startswith("D1:Schedule 2/")])
        by = {n["key"]: i for i, n in enumerate(d["nodes"])}
        self.assertIn(by["D1:Schedule 2"], d["nodes"][by["D1:4.1"]]["links"])
        self.assertEqual(d["doc_id"], "m-000000000000")

    def test_annexure_and_resolver(self):
        d = self.build(["1. TERMS\n1.1 Price is in Annexure a.\nANNEXURE A - FORMS\n1. Form one\n",
                        "1. SCOPE\n1.1 This letter varies clause 1.1 of the main deed.\n"],
                       {"entries": [
                           {"rule": {"ref": "1.1", "quote": "This letter varies"}, "modifiers": [{"ref": "Document 1 clause 1.1"}]},
                           {"rule": {"ref": "Document 1 cl 1.1"}, "modifiers": [{"ref": "Annexure A"}]}]})
        by = {n["key"]: i for i, n in enumerate(d["nodes"])}
        self.assertIn("D1:Annexure A", by)
        self.assertNotIn("D1:1~2", by)
        self.assertIn(by["D1:1.1"], d["nodes"][by["D2:1.1"]]["links"])        # quote settled the rule's document
        self.assertIn(by["D1:Annexure A"], d["nodes"][by["D1:1.1"]]["links"])
        self.assertIn(by["D1:Annexure A"], d["nodes"][by["D1:1.1"]]["cites"])

    def test_same_document_preferred_and_ambiguity_noted(self):
        d = self.build(["1. A\n1.1 See clause 1.2.\n1.2 B\n", "1. A\n1.1 See clause 1.2.\n1.2 B\n"],
                       {"entries": [{"rule": {"ref": "1.1"}, "modifiers": [{"ref": "1.2"}]}]})
        by = {n["key"]: i for i, n in enumerate(d["nodes"])}
        self.assertEqual(d["nodes"][by["D2:1.1"]]["cites"], [by["D2:1.2"]])
        self.assertIn(by["D1:1.2"], d["nodes"][by["D1:1.1"]]["links"])
        self.assertTrue(d.get("notes"))

    def test_quote_beats_same_document(self):
        d = self.build(["9. LIABILITY\n9.1 Liability is capped at the stated sum.\n1.1 Defined terms.\n",
                        "1. VARIATION\n1.1 The cap in clause 9.1 is varied upwards.\n"],
                       {"entries": [{"rule": {"ref": "9.1"}, "modifiers": [
                           {"ref": "Side Letter 1.1", "quote": "The cap in clause 9.1 is varied upwards"}]}]})
        by = {n["key"]: i for i, n in enumerate(d["nodes"])}
        self.assertIn(by["D2:1.1"], d["nodes"][by["D1:9.1"]]["links"])
        self.assertNotIn(by["D1:1.1"], d["nodes"][by["D1:9.1"]]["links"])

    def test_unknown_ruleset(self):
        with self.assertRaises(ValueError):
            bi.build_from("nope", "text\n", {})


@unittest.skipUnless(all((bi.EXTRACT_DIR / f"{d}.txt").exists() for d in ("far", "corporations_act", "caa2021"))
                     and __import__("os").environ.get("SAVANT_INDEX_REGRESSION") == "1",
                     "set SAVANT_INDEX_REGRESSION=1 with documents/.extracted present (takes minutes)")
class PublicIndexRegression(unittest.TestCase):
    def test_public_indexes_unchanged(self):
        # index-thes.json is the current build (kinds recorded) and must match exactly. The older
        # index.json predates concept tagging, so only its structure (nodes, links, globals) is compared.
        for d in ("far", "corporations_act", "caa2021"):
            want = json.loads((bi.MAPS_DIR / f"{d}.index-thes.json").read_text(encoding="utf-8"))
            got = bi.build(d, tuple(k for k in want["kinds"].split(",") if k))
            got["kinds"] = want["kinds"]
            got = json.loads(json.dumps(got, ensure_ascii=False))
            self.assertEqual(got, want, d)
            old = json.loads((bi.MAPS_DIR / f"{d}.index.json").read_text(encoding="utf-8"))
            for key in ("doc_id", "lines", "nodes", "globals"):
                self.assertEqual(got[key], old[key], f"{d} {key}")


# ------------------------------------------------------------------ HTTP

class HTTPTest(Base):
    @classmethod
    def setUpClass(cls):
        import server
        cls.server = server
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        super().setUp()
        self.client = FakeSavant(ANSWER, delay=0.3)
        self.server.SAVANT_CLIENT_FACTORY = lambda: self.client
        def slow_names():
            time.sleep(0.3)                     # long enough to observe the job while it runs
            return FakeNames(NAMES)
        self.server.NAMES_MODEL_FACTORY = slow_names

    def tearDown(self):
        self.server.SAVANT_CLIENT_FACTORY = None
        self.server.NAMES_MODEL_FACTORY = None
        super().tearDown()

    def req(self, method, path, body=None, headers=None, raw=False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        if body is not None and not raw:
            body = json.dumps(body).encode()
            h.setdefault("Content-Type", "application/json")
        if body is not None:
            h.setdefault("Content-Length", str(len(body)))
        conn.request(method, path, body=body, headers=h)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, (json.loads(data) if data else None)

    def upload(self, mid, name, data, category=None, headers=None):
        from urllib.parse import quote
        q = f"?name={quote(name)}" + (f"&category={quote(category)}" if category else "")
        return self.req("POST", f"/api/matters/{mid}/files{q}", data, headers, raw=True)

    def wait_done(self, job):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        conn.request("GET", f"/api/jobs/{job}/events", headers={"Host": f"127.0.0.1:{self.port}"})
        text = conn.getresponse().read().decode()
        conn.close()
        return [json.loads(ln[6:]) for ln in text.splitlines() if ln.startswith("data: ")]

    def test_routes_end_to_end(self):
        st, ms = self.req("GET", "/api/matters")
        self.assertEqual((st, len(ms["public"]), ms["client"]), (200, 3, []))
        st, m = self.req("POST", "/api/matters", {"name": "Kestrelwood", "entities": CONTRACT_ENTITIES})
        self.assertEqual(st, 201)
        mid = m["id"]
        st, out = self.upload(mid, "MSA.txt", CONTRACT.encode(), "Contract / Agreement")
        self.assertEqual((st, out["duplicate"], out["matter"]["mapStatus"]), (201, False, "needs_remap"))
        st, out = self.upload(mid, "MSA copy.txt", CONTRACT.encode())
        self.assertEqual((st, out["duplicate"]), (200, True))
        st, job = self.req("POST", f"/api/matters/{mid}/map", None, {"Content-Length": "0"})
        self.assertEqual(st, 202)
        # during the job: visible as mapping with its job id; every mutation refused
        st, live = self.req("GET", "/api/matters")
        self.assertEqual((live["client"][0]["mapStatus"], live["client"][0]["activeJobId"]), ("mapping", job["job"]))
        self.assert_busy(mid, out["file"]["id"])
        events = self.wait_done(job["job"])
        self.assertEqual(events[-1]["kind"], "review_ready", events)
        self.assertEqual(self.client.prompts, [])                    # nothing sent before approval
        st, m = self.req("GET", f"/api/matters/{mid}")
        self.assertEqual((m["mapStatus"], m["review"]["reviewId"]), ("awaiting_review", events[-1]["reviewId"]))
        st, rv = self.req("GET", f"/api/matters/{mid}/review")
        self.assertEqual((st, len(rv["files"])), (200, 1))
        fid = rv["files"][0]["id"]
        st, cmp_ = self.req("GET", f"/api/matters/{mid}/review/{fid}")
        self.assertEqual((st, cmp_["reviewId"]), (200, rv["reviewId"]))
        self.assertTrue(any(r["op"] == "change" for r in cmp_["rows"]))
        st, hits = self.req("GET", f"/api/matters/{mid}/review/search?q=Kestrelwood")
        self.assertEqual((st, hits["totals"]["redacted"]), (200, 0))
        self.assertGreater(hits["totals"]["original"], 0)
        self.assertEqual(self.req("GET", f"/api/matters/{mid}/review/search?q=%20")[0], 400)
        self.assertEqual(self.req("GET", f"/api/matters/{mid}/review/..%2Fx")[0], 404)
        self.assertEqual(self.req("POST", f"/api/matters/{mid}/approve", {"reviewId": "0" * 24})[0], 409)
        self.assertEqual(self.req("POST", f"/api/matters/{mid}/approve", {}, )[0], 400)
        st, job = self.req("POST", f"/api/matters/{mid}/approve", {"reviewId": rv["reviewId"]},
                           {"Origin": f"http://127.0.0.1:{self.port}"})
        self.assertEqual(st, 202)
        self.assertEqual(self.req("POST", f"/api/matters/{mid}/approve", {"reviewId": rv["reviewId"]})[0], 409)
        self.assert_busy(mid, out["file"]["id"])
        events = self.wait_done(job["job"])
        self.assertEqual(events[-1]["kind"], "done", events)
        self.assertEqual(len(self.client.prompts), 1)
        st, m = self.req("GET", f"/api/matters/{mid}")
        self.assertEqual((m["mapStatus"], m["activeJobId"], m["review"]), ("mapped", None, None))
        st, m = self.req("PATCH", f"/api/matters/{mid}", {"matterNumber": "2026-77"})
        self.assertEqual((st, m["mapStatus"]), (200, "needs_remap"))
        st, out = self.req("DELETE", f"/api/matters/{mid}/files/{m['files'][0]['id']}")
        self.assertEqual((st, out["matter"]["mapStatus"]), (200, "pending"))
        self.assertEqual(self.req("POST", f"/api/matters/{mid}/map", None, {"Content-Length": "0"})[0], 400)
        self.assertEqual(self.req("DELETE", f"/api/matters/{mid}")[0], 200)
        self.assertEqual(self.req("GET", f"/api/matters/{mid}")[0], 404)

    def assert_busy(self, mid, fid):
        self.assertEqual(self.req("PATCH", f"/api/matters/{mid}", {"name": "x"})[0], 409)
        self.assertEqual(self.upload(mid, "b.txt", b"other")[0], 409)
        self.assertEqual(self.req("DELETE", f"/api/matters/{mid}/files/{fid}")[0], 409)
        self.assertEqual(self.req("DELETE", f"/api/matters/{mid}")[0], 409)
        self.assertEqual(self.req("POST", f"/api/matters/{mid}/map", None, {"Content-Length": "0"})[0], 409)

    def test_origin_rule(self):
        for origin, ok in ((None, True), (f"http://127.0.0.1:5175", True), ("http://localhost:1234", True),
                           ("https://evil.com/?x=://127.0.0.1", False), ("null", False),
                           ("file://", False), ("http://127.0.0.1.evil.com", False)):
            h = {"Origin": origin} if origin else {}
            st, _ = self.req("POST", "/api/matters", {"name": "o"}, h)
            self.assertEqual(st, 201 if ok else 403, origin)
        st, m = self.req("POST", "/api/matters", {"name": "p"})
        for method in ("PATCH", "DELETE"):
            st, _ = self.req(method, f"/api/matters/{m['id']}", {"name": "z"} if method == "PATCH" else None,
                             {"Origin": "https://evil.com"})
            self.assertEqual(st, 403, method)

    def test_limits(self):
        st, m = self.req("POST", "/api/matters", {"name": "lim"})
        mid = m["id"]
        # 415 before reading the body: claim a huge body and send none
        st, _ = self.req("POST", f"/api/matters/{mid}/files?name=x.exe", None,
                         {"Content-Length": str(10 ** 9)}, raw=True)
        self.assertEqual(st, 415)
        st, _ = self.req("POST", f"/api/matters/{mid}/files?name=x.txt", None,
                         {"Content-Length": str(matters.MAX_UPLOAD_BYTES + 1)}, raw=True)
        self.assertEqual(st, 413)
        st, _ = self.req("POST", f"/api/matters/{mid}/files?name=x.txt&category=Nope", b"x", raw=True)
        self.assertEqual(st, 400)
        st, _ = self.req("POST", "/api/matters", b"{}", {"Content-Length": str(10 ** 7)}, raw=True)
        self.assertEqual(st, 413)
        st, _ = self.req("POST", "/api/matters", b"[1]", raw=True)
        self.assertEqual(st, 400)

    def test_send_needs_key_but_prepare_does_not(self):
        self.server.SAVANT_CLIENT_FACTORY = None
        old = __import__("os").environ.pop("SUBQ_API_KEY", None)
        try:
            st, m = self.req("POST", "/api/matters", {"name": "k"})
            self.upload(m["id"], "a.txt", b"Some clause text.")
            st, job = self.req("POST", f"/api/matters/{m['id']}/map", None, {"Content-Length": "0"})
            self.assertEqual(st, 202)
            self.assertEqual(self.wait_done(job["job"])[-1]["kind"], "review_ready")
            st, _ = self.req("POST", f"/api/matters/{m['id']}/approve", {"reviewId": "0" * 24})
        finally:
            if old is not None:
                __import__("os").environ["SUBQ_API_KEY"] = old
        self.assertEqual(st, 503)


if __name__ == "__main__":
    unittest.main()
