"""OCR in client matters: refusals while OCR is off, the background worker, the local model's check (flags
only), deletion and removal during OCR, recovery, map guards, and the HTTP routes. The OCR engine is a fake
page reader, so these run without the OCR packages."""
import http.client
import io
import json
import re
import sys
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import matters  # noqa: E402
import ocr  # noqa: E402
from test_matters import Base, docx_bytes, pdf_bytes  # noqa: E402
from test_ocr import build_pdf, long_text  # noqa: E402

AVAILABLE = {"available": True, "platform_supported": True, "reason": None}
OFF = {"available": False, "platform_supported": True, "reason": "OCR is not turned on"}
UNSUPPORTED = {"available": False, "platform_supported": False, "reason": "its packages have no build for Windows on ARM"}


def lines(*texts, score=0.97):
    return [ocr.Line(t, score, 10.0 * i, 10.0 * i + 8) for i, t in enumerate(texts)]


class FakeReader:
    """Stands in for the OCR engine: page index -> lines. Can hold each page until released, or fail."""

    def __init__(self, pages=None, hold=False, error=None):
        self.pages = pages or {}
        self.hold = threading.Event() if hold else None
        self.started = threading.Event()
        self.error = error
        self.calls = []

    def __call__(self, data, ext, indices):
        self.calls.append((ext, list(indices)))
        for i in indices:
            self.started.set()
            if self.hold is not None:
                self.hold.wait(10)
            if self.error:
                raise self.error
            yield i, self.pages.get(i, lines(f"Recognised text on page {i + 1}."))


class FakeCheck:
    """A .chat() model: records its arguments and answers from a script (or raises)."""

    def __init__(self, replies=None):
        self.replies = list(replies or [])
        self.calls = []

    def chat(self, system, user, json_mode, max_tokens, think=False, timeout=1800, temperature=0.0):
        self.calls.append({"system": system, "user": user, "json_mode": json_mode, "max_tokens": max_tokens,
                           "think": think, "timeout": timeout})
        r = self.replies.pop(0) if self.replies else '{"flagged": []}'
        if isinstance(r, Exception):
            raise r
        return r


def wait_until(pred, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


class OCRBase(Base):
    def setUp(self):
        super().setUp()
        self.status = AVAILABLE
        self.patches = [mock.patch.object(ocr, "status", lambda *a: self.status),
                        mock.patch.object(ocr, "probe_image", lambda data: 2)]
        for p in self.patches:
            p.start()
        self.reader = FakeReader()
        matters.OCR_PAGE_READER = lambda *a: self.reader(*a)
        self.check_model = None
        matters.OCR_CHECK_MODEL_FACTORY = lambda: self.check_model
        self.patches.append(mock.patch.object(matters, "CHECK_MODEL_RETRY_DELAYS", (0.01, 0.01)))
        self.patches[-1].start()

    def tearDown(self):
        for t in list(matters.OCR_ACTIVE.values()):
            if self.reader.hold is not None:
                self.reader.hold.set()
            t.join(10)
        for p in self.patches:
            p.stop()
        matters.OCR_PAGE_READER = None
        matters.OCR_CHECK_MODEL_FACTORY = matters._default_check_model
        matters.OCR_ACTIVE.clear()
        matters._ocr_cancel.clear()
        super().tearDown()

    def folder(self, mid):
        return matters.MATTERS_DIR / mid

    def add(self, mid, name, data):
        f, m, dup = matters.add_file(mid, name, data, None)
        if matters.text_status(f) == "reading":
            matters.ensure_ocr_worker(mid)
        return f

    def settle(self, mid):
        self.assertTrue(wait_until(lambda: mid not in matters.OCR_ACTIVE), "the OCR worker did not finish")
        return matters.get(mid)

    def entry(self, mid, fid):
        return next(f for f in matters.get(mid)["files"] if f["id"] == fid)


IMAGE_PDF = build_pdf([{"image": "form"}, {"image": "direct"}])
MIXED_PDF = build_pdf([{"text": long_text()}, {"image": "direct"}])


class RefusalTest(OCRBase):
    def test_ocr_off_refuses_with_a_reason_and_writes_nothing(self):
        self.status = OFF
        m = self.new()
        for name, data, says in (("scan.pdf", IMAGE_PDF, "printed to PDF as pictures"),
                                 ("photo.jpg", b"\xff\xd8jpeg", "Images need OCR")):
            with self.assertRaises(matters.MatterError) as cm:
                matters.add_file(m["id"], name, data, None)
            e = cm.exception
            self.assertEqual((e.status, e.extra["code"], e.extra["ocr"]), (422, "ocr_required", OFF))
            self.assertIn(says, e.message)
            self.assertIn("Turn on OCR in Settings", e.message)
        self.assertEqual(matters.get(m["id"])["files"], [])
        self.assertFalse((self.folder(m["id"]) / "files").exists())

    def test_unsupported_computer_says_so(self):
        self.status = UNSUPPORTED
        m = self.new()
        with self.assertRaises(matters.MatterError) as cm:
            matters.add_file(m["id"], "scan.pdf", IMAGE_PDF, None)
        self.assertIn("not available on this kind of computer (its packages have no build for Windows on ARM)",
                      cm.exception.message)

    def test_unreadable_pdfs_keep_todays_refusals(self):
        m = self.new()
        for status in (AVAILABLE, OFF):
            self.status = status
            for bad, says in ((b"%PDF-1.4 garbage", "could not be read"),
                              (pdf_bytes("secret", password="pw"), "encrypted"),
                              (build_pdf([{}]), "no extractable text")):
                with self.assertRaises(matters.MatterError) as cm:
                    matters.add_file(m["id"], "x.pdf", bad, None)
                self.assertEqual(cm.exception.status, 422)
                self.assertIn(says, cm.exception.message)
                self.assertNotIn("code", cm.exception.extra)

    def test_page_cap_and_unreadable_images(self):
        m = self.new()
        with mock.patch.object(ocr, "MAX_OCR_PAGES", 1):
            with self.assertRaises(matters.MatterError) as cm:
                matters.add_file(m["id"], "scan.pdf", IMAGE_PDF, None)
        self.assertIn("2 pages to read; the limit is 1", cm.exception.message)

        def bad(data):
            raise ocr.OCRError("This image could not be read.")
        with mock.patch.object(ocr, "probe_image", bad):
            with self.assertRaises(matters.MatterError) as cm:
                matters.add_file(m["id"], "x.png", b"junk", None)
        self.assertEqual((cm.exception.status, cm.exception.message), (422, "This image could not be read."))
        self.assertEqual(matters.get(m["id"])["files"], [])

    def test_text_files_are_unchanged(self):
        """The shared clean-up gives exactly what extract_text gave before OCR existed."""
        def old(data, ext):
            text = {".txt": lambda: data.decode("utf-8-sig"),
                    ".pdf": lambda: "\n".join(matters._pdf_pages(data)[0])}.get(ext)
            text = text() if text else None
            if text is None:
                return None
            text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
            text = re.sub(r"[ \t]+\n", "\n", text)
            return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
        for data, ext in ((b"A  \r\nB\r\n\r\n\r\n\r\nC\x00 \t\n", ".txt"), (pdf_bytes("Liability is capped"), ".pdf"),
                          (build_pdf([{"text": long_text()}, {"text": long_text(3)}]), ".pdf")):
            self.assertEqual(matters.extract_text(data, ext), old(data, ext))
            self.assertEqual(matters.classify(data, ext), ("text", old(data, ext)))
        self.assertIn("Liability", matters.extract_text(docx_bytes(["Liability is capped"]), ".docx"))
        with self.assertRaises(matters.MatterError) as cm:
            matters.file_ext("tool.exe")
        self.assertEqual(cm.exception.status, 415)
        for ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"):
            self.assertEqual(matters.file_ext("x" + ext), ext)


class WorkerTest(OCRBase):
    def test_image_pdf_is_read_in_the_background(self):
        m = self.new()
        f, m2, dup = matters.add_file(m["id"], "scan.pdf", IMAGE_PDF, None)
        self.assertEqual((dup, f["text_status"], f["chars"], f["ocr"]["pages"]), (False, "reading", 0, [0, 1]))
        self.assertEqual(matters.to_wire(m2)["ocrActive"], True)
        matters.ensure_ocr_worker(m["id"])
        m3 = self.settle(m["id"])
        e = m3["files"][0]
        self.assertEqual((e["text_status"], e["ocr"]["done"], e["ocr"]["engine"], e["ocr"]["check"]),
                         ("ready", 2, ocr.ENGINE_NAME, "skipped"))
        self.assertEqual(e["ocr"]["check_reason"], "local model not running")
        text = (self.folder(m["id"]) / "text" / f"{f['id']}.txt").read_text()
        self.assertEqual(text, "Recognised text on page 1.\nRecognised text on page 2.\n")
        self.assertEqual(e["chars"], len(text))
        side = json.loads((self.folder(m["id"]) / "ocr" / f"{f['id']}.json").read_text())
        self.assertEqual([(p["page_index"], p["method"]) for p in side["pages"]], [(0, "ocr"), (1, "ocr")])
        self.assertEqual(side["pages"][1]["lines"][0]["line_index"], 0)
        w = matters.to_wire(m3)
        self.assertEqual(w["ocrActive"], False)
        self.assertEqual(w["files"][0]["textStatus"], "ready")
        self.assertEqual(w["files"][0]["ocr"]["pagesOcr"], 2)

    def test_mixed_pdf_keeps_its_text_layer(self):
        m = self.new()
        f = self.add(m["id"], "mixed.pdf", MIXED_PDF)
        self.assertEqual(f["ocr"]["pages"], [1])
        self.settle(m["id"])
        text = (self.folder(m["id"]) / "text" / f"{f['id']}.txt").read_text()
        page1 = matters._pdf_pages(MIXED_PDF)[0][0]
        self.assertEqual(text, matters._normalise_text(page1 + "\nRecognised text on page 2.") + "\n")
        self.assertEqual(self.reader.calls, [(".pdf", [1])])

    def test_low_confidence_lines_are_flagged(self):
        self.reader.pages = {0: lines("Clear line", "Sm|udged lme", score=0.97)}
        self.reader.pages[0][1].score = 0.6
        m = self.new()
        f = self.add(m["id"], "scan.png", b"png")
        self.settle(m["id"])
        e = self.entry(m["id"], f["id"])
        self.assertEqual((e["ocr"]["low_confidence"], e["ocr"]["flagged"]), (1, 1))
        got = matters.ocr_lines(m["id"], f["id"])
        self.assertEqual(got, [{"page": 1, "line": 2, "text": "Sm|udged lme", "score": 0.6,
                                "flags": ["low_confidence"], "reviewed": False,
                                "before": "Clear line", "after": None}])

    def test_empty_and_failed_ocr(self):
        m = self.new()
        self.reader.pages = {0: [], 1: []}
        f = self.add(m["id"], "blank.pdf", IMAGE_PDF)
        self.settle(m["id"])
        e = self.entry(m["id"], f["id"])
        self.assertEqual((e["text_status"], e["text_error"]), ("failed", "No text could be recognised in this file."))
        self.reader = FakeReader(error=RuntimeError("engine crashed"))
        f2 = self.add(m["id"], "other.png", b"img")
        self.settle(m["id"])
        e2 = self.entry(m["id"], f2["id"])
        self.assertEqual(e2["text_status"], "failed")
        self.assertIn("engine crashed", e2["text_error"])
        self.assertFalse((self.folder(m["id"]) / "text" / f"{f2['id']}.txt").exists())

    def test_removing_a_file_mid_ocr_writes_nothing(self):
        self.reader = FakeReader(hold=True)
        m = self.new()
        f = self.add(m["id"], "scan.pdf", IMAGE_PDF)
        self.assertTrue(self.reader.started.wait(5))
        matters.remove_file(m["id"], f["id"])         # allowed while OCR runs
        self.reader.hold.set()
        self.settle(m["id"])
        folder = self.folder(m["id"])
        self.assertFalse((folder / "text" / f"{f['id']}.txt").exists())
        self.assertFalse((folder / "ocr" / f"{f['id']}.json").exists())

    def test_deleting_the_matter_mid_ocr(self):
        self.reader = FakeReader(hold=True)
        m = self.new()
        self.add(m["id"], "scan.pdf", IMAGE_PDF)
        self.assertTrue(self.reader.started.wait(5))
        worker = matters.OCR_ACTIVE[m["id"]]
        matters.delete(m["id"])
        self.assertTrue(matters._ocr_cancel[m["id"]].is_set())
        self.reader.hold.set()
        worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertFalse(self.folder(m["id"]).exists())          # never recreated
        self.assertNotIn(m["id"], matters.OCR_ACTIVE)
        self.assertNotIn(m["id"], matters._ocr_cancel)
        matters.ensure_ocr_worker(m["id"])                          # harmless after deletion
        self.assertTrue(wait_until(lambda: m["id"] not in matters.OCR_ACTIVE))
        self.assertFalse(self.folder(m["id"]).exists())

    def test_delete_while_mapping_is_refused_and_sets_no_flag(self):
        m = self.new()
        matters.ACTIVE[m["id"]] = "job"
        with self.assertRaises(matters.MatterError) as cm:
            matters.delete(m["id"])
        self.assertEqual(cm.exception.status, 409)
        self.assertNotIn(m["id"], matters._ocr_cancel)

    def test_a_running_worker_picks_up_new_uploads(self):
        self.reader = FakeReader(hold=True)
        m = self.new()
        f1 = self.add(m["id"], "a.pdf", IMAGE_PDF)
        self.assertTrue(self.reader.started.wait(5))
        worker = matters.OCR_ACTIVE[m["id"]]
        f2 = self.add(m["id"], "b.png", b"png")                     # no second worker
        self.assertIs(matters.OCR_ACTIVE[m["id"]], worker)
        self.reader.hold.set()
        m2 = self.settle(m["id"])
        self.assertEqual([matters.text_status(f) for f in m2["files"]], ["ready", "ready"])
        self.assertEqual([c[0] for c in self.reader.calls], [".pdf", ".png"])
        self.assertEqual({f1["id"], f2["id"]}, {f["id"] for f in m2["files"]})

    def test_map_and_ask_wait_for_ocr(self):
        self.reader = FakeReader(hold=True)
        m = self.new()
        matters.add_file(m["id"], "a.txt", b"Some text.", None)
        self.add(m["id"], "scan.pdf", IMAGE_PDF)
        self.assertTrue(self.reader.started.wait(5))
        with self.assertRaises(matters.MatterError) as cm:
            matters.begin_map(m["id"], "job")
        self.assertEqual(cm.exception.status, 409)
        self.assertIn("still being read", cm.exception.message)
        self.assertEqual(matters.askable(matters.get(m["id"]))[0], False)
        self.reader.error = RuntimeError("bad page")
        self.reader.hold.set()
        self.settle(m["id"])
        with self.assertRaises(matters.MatterError) as cm:
            matters.begin_map(m["id"], "job")
        self.assertEqual((cm.exception.status, cm.exception.message),
                         (400, "remove the file that could not be read first"))
        self.assertNotIn(m["id"], matters.ACTIVE)

    def test_recovery(self):
        m = self.new()
        old = matters.add_file(m["id"], "a.txt", b"Some text.", None)[0]
        f, _, _ = matters.add_file(m["id"], "scan.pdf", IMAGE_PDF, None)     # queued, no worker started
        g, _, _ = matters.add_file(m["id"], "gone.png", b"png", None)
        with matters.lock(m["id"]):
            mm = matters.get(m["id"])
            matters._entry(mm, f["id"])["ocr"]["done"] = 1
            matters._save(mm)
        (self.folder(m["id"]) / "files" / f"{g['id']}.png").unlink()
        self.assertEqual(matters.recover_stale(), 0)                          # still an int, not counting OCR
        mm = matters.get(m["id"])
        self.assertEqual(self.entry(m["id"], f["id"])["ocr"]["done"], 0)
        self.assertEqual(self.entry(m["id"], g["id"])["text_status"], "failed")
        self.assertEqual(matters.text_status(self.entry(m["id"], old["id"])), "ready")   # no text_status: ready
        self.assertNotIn("text_status", self.entry(m["id"], old["id"]))
        self.assertEqual(matters.pending_ocr_matters(), [m["id"]])
        matters.ensure_ocr_worker(m["id"])
        self.settle(m["id"])
        self.assertEqual(matters.pending_ocr_matters(), [])
        self.assertEqual(mm["map_status"], "needs_remap")


class PlausibleTest(unittest.TestCase):
    def test_only_likely_misreadings_are_kept(self):
        ok = matters.plausible_misread
        line = "Tbe Supp1ier sent agreernent to jo@example.com via www.example.com on 4/12/31 for $18,400 to Moira"
        for word in ("Supp1ier", "agreernent", "agreernent."):
            self.assertTrue(ok(line, word), word)
        self.assertTrue(ok("Any notlce must be in wrlting and s1gned by both part!es.", "part!es"))
        self.assertTrue(ok("The Purchaser must pay ment in full", "pay ment"))
        for word in ("Moira", "jo@example.com", "example", "www.example.com", "4/12/31", "$18,400", "absent", "", None,
                     "x", 7):
            self.assertFalse(ok(line, word), word)

    def test_ordinary_words_are_not_kept(self):
        ok = matters.plausible_misread
        counts = matters.word_counts(["the question of pay", "a question, specifically, of terms"])
        self.assertFalse(ok("question, specifically, of terms", "question,", counts))   # seen twice in the file
        self.assertFalse(ok("of the agreement we signed", "of", {}))           # a sentence carried over a line
        self.assertTrue(ok("I haven't recieved it", "recieved", counts))        # seen once, mid-line: kept
        self.assertFalse(ok("tbe agreement", "tbe", {}))   # cost of the line-start rule: a misread first word is dropped
        self.assertTrue(ok("The Purchaser must pay ment in full", "pay ment", counts))


class CheckTest(OCRBase):
    def read(self, pages):
        self.reader.pages = pages
        m = self.new()
        f = self.add(m["id"], "scan.pdf", IMAGE_PDF)
        self.settle(m["id"])
        return m["id"], f["id"]

    def text_of(self, mid, fid):
        return (self.folder(mid) / "text" / f"{fid}.txt").read_bytes()

    def test_flags_only_and_maps_numbers_back(self):
        self.check_model = FakeCheck([json.dumps({"flagged": [
            {"n": 2, "word": "G4rbl3d"}, {"n": 0, "word": "x"}, {"n": 99, "word": "x"}, "x", True,
            {"n": 1, "word": "Fine"},          # a capitalised word: most likely a name, not kept
            {"n": 3, "word": "missing"},       # not in the line
            {"n": True, "word": "line"}]})])
        mid, fid = self.read({0: lines("Fine line", "G4rbl3d l1ne"), 1: lines("Another fine line")})
        e = self.entry(mid, fid)
        self.assertEqual((e["ocr"]["check"], e["ocr"]["flagged"]), ("done", 1))
        call, = self.check_model.calls
        self.assertEqual((call["system"], call["json_mode"], call["max_tokens"], call["think"], call["timeout"]),
                         (matters.CHECK_SYSTEM, True, 600, False, 120))
        self.assertEqual(call["user"], "1: Fine line\n2: G4rbl3d l1ne\n3: Another fine line")
        self.assertEqual(matters.ocr_lines(mid, fid),
                         [{"page": 1, "line": 2, "text": "G4rbl3d l1ne", "score": 0.97, "flags": ["model_check"],
                           "reviewed": False, "before": "Fine line", "after": None, "suspect": "G4rbl3d"}])
        self.assertEqual(self.text_of(mid, fid), b"Fine line\nG4rbl3d l1ne\nAnother fine line\n")

    def test_text_is_never_changed(self):
        self.check_model = FakeCheck(['{"flagged": [{"n": 1, "word": "words"}], "corrected": ["Something else"]}'])
        mid, fid = self.read({0: lines("Original words"), 1: []})
        self.assertEqual(self.text_of(mid, fid), b"Original words\n")

    def test_bad_replies_are_ignored(self):
        for reply in ('[{"n": 1, "word": "One"}]', '{"flagged": 1}', '{"flagged": [1, 2]}', '{}', 'not json'):
            self.check_model = FakeCheck([reply])
            mid, fid = self.read({0: lines("One", "Two"), 1: []})
            self.assertEqual(self.entry(mid, fid)["ocr"]["flagged"], 0, reply)

    def test_chunks_and_a_failed_chunk(self):
        self.check_model = FakeCheck([TimeoutError("slow"), '{"flagged": [{"n": 1, "word": "lme"}]}'])
        many = [f"Line {i}" for i in range(matters.CHECK_CHUNK + 5)]
        many[matters.CHECK_CHUNK] += " lme"
        mid, fid = self.read({0: lines(*many), 1: []})
        self.assertEqual(len(self.check_model.calls), 2)
        got = matters.ocr_lines(mid, fid)
        self.assertEqual([(g["line"], g["flags"]) for g in got], [(matters.CHECK_CHUNK + 1, ["model_check"])])
        self.assertEqual(self.entry(mid, fid)["ocr"]["check"], "done")

    def test_a_slow_model_is_tried_again(self):
        model = FakeCheck([json.dumps({"flagged": []})])
        answers = [None, model]
        matters.OCR_CHECK_MODEL_FACTORY = lambda: answers.pop(0)
        mid, fid = self.read({0: lines("Fine line")})
        self.assertEqual(self.entry(mid, fid)["ocr"]["check"], "done")
        self.assertEqual(len(model.calls), 1)

    def test_mapping_stops_the_check(self):
        m = self.new()
        gate = threading.Event()

        def factory():
            matters.ACTIVE[m["id"]] = "job"       # mapping starts while the check is being set up
            gate.set()
            return FakeCheck()
        matters.OCR_CHECK_MODEL_FACTORY = factory
        f = self.add(m["id"], "scan.png", b"png")
        self.settle(m["id"])
        e = self.entry(m["id"], f["id"])
        self.assertEqual((e["ocr"]["check"], e["ocr"]["check_reason"]), ("skipped", "mapping started"))
        matters.ACTIVE.clear()

    def test_new_files_are_read_before_the_check_goes_on(self):
        m = self.new()
        order = []

        class Model(FakeCheck):
            def chat(s, *a, **k):
                order.append("check")
                return super().chat(*a, **k)
        self.check_model = Model()
        hold = FakeReader(hold=True)
        hold.hold.set()
        real = self.reader

        def reader(data, ext, indices):
            order.append(f"ocr{ext}")
            if ext == ".pdf":
                matters.add_file(m["id"], "late.png", b"late", None)   # arrives while the first is read
            return real(data, ext, indices)
        matters.OCR_PAGE_READER = reader
        self.add(m["id"], "scan.pdf", IMAGE_PDF)
        m2 = self.settle(m["id"])
        self.assertEqual(order, ["ocr.pdf", "ocr.png", "check", "check"])
        self.assertEqual([f["ocr"]["check"] for f in m2["files"]], ["done", "done"])


class OCRReviewTest(OCRBase):
    """The user confirms, corrects or removes a flagged line."""

    def read(self, pages, name="scan.pdf", data=IMAGE_PDF):
        self.reader.pages = pages
        mid = self.new()["id"]
        fid = self.add(mid, name, data)["id"]
        self.settle(mid)
        return mid, fid

    def unsure(self, *texts, at):
        out = lines(*texts)
        for i in at:
            out[i].score = 0.6
        return out

    def text_of(self, mid, fid):
        return (self.folder(mid) / "text" / f"{fid}.txt").read_text(encoding="utf-8")

    def counts(self, mid, fid):
        o = self.entry(mid, fid)["ocr"]
        return o["flagged"], o["reviewed"]

    def test_confirm_changes_no_text_and_keeps_the_map(self):
        mid, fid = self.read({0: self.unsure("Same", "Same", at=[1]), 1: []})
        m = matters._load(mid)
        m["map_status"] = "mapped"
        matters._save(m)
        before, h = self.text_of(mid, fid), matters.matter_hash(m, "x")
        matters.ACTIVE[mid] = "job"                    # confirming is allowed while mapping
        try:
            m = matters.review_ocr_line(mid, fid, 1, 2, "Same")
            with self.assertRaises(matters.MatterError) as e:
                matters.review_ocr_line(mid, fid, 1, 2, "Other")
            self.assertEqual(e.exception.status, 409)
        finally:
            matters.ACTIVE.pop(mid)
        self.assertEqual((m["map_status"], matters.matter_hash(m, "x"), self.text_of(mid, fid)),
                         ("mapped", h, before))
        self.assertEqual(self.counts(mid, fid), (0, 1))
        self.assertTrue(matters.ocr_lines(mid, fid)[0]["reviewed"])

    def test_correct_the_right_one_of_equal_lines_then_remove_and_restore(self):
        mid, fid = self.read({0: self.unsure("Total", "0", "0", at=[2]), 1: lines("0", "End")})
        h = matters.matter_hash(matters._load(mid), "x")
        m = matters.review_ocr_line(mid, fid, 1, 3, "  O \n K ")
        self.assertEqual(self.text_of(mid, fid), "Total\n0\nO K\n0\nEnd\n")
        self.assertEqual(m["map_status"], "needs_remap")
        self.assertNotEqual(matters.matter_hash(m, "x"), h)       # or a map would be skipped as unchanged
        self.assertEqual(self.entry(mid, fid)["chars"], len(self.text_of(mid, fid)))
        self.assertEqual(matters.ocr_lines(mid, fid)[0]["ocrText"], "0")
        matters.review_ocr_line(mid, fid, 1, 3, "")
        self.assertEqual(self.text_of(mid, fid), "Total\n0\n0\nEnd\n")
        matters.review_ocr_line(mid, fid, 1, 3, "0!")
        self.assertEqual(self.text_of(mid, fid), "Total\n0\n0!\n0\nEnd\n")
        matters.review_ocr_line(mid, fid, 1, 3, "0")
        self.assertNotIn("ocrText", matters.ocr_lines(mid, fid)[0])
        self.assertEqual(self.counts(mid, fid), (0, 1))

    def test_line_after_a_text_layer_page(self):
        mid, fid = self.read({1: self.unsure("Read", "Lne", at=[1])}, "mixed.pdf", MIXED_PDF)
        before = self.text_of(mid, fid)
        matters.review_ocr_line(mid, fid, 2, 2, "Line")
        self.assertEqual(self.text_of(mid, fid), before[:-len("Lne\n")] + "Line\n")

    def test_refusals(self):
        mid, fid = self.read({0: self.unsure("Only", at=[0]), 1: []})
        for args, status in (((1, 1, ""), 400), ((1, 1, None), 400), ((1, 1, "x" * 2001), 400),
                             ((1, 2, "x"), 404), ((9, 1, "x"), 404)):
            with self.assertRaises(matters.MatterError) as e:
                matters.review_ocr_line(mid, fid, *args)
            self.assertEqual(e.exception.status, status, args)
        (self.folder(mid) / "text" / f"{fid}.txt").write_text("Something else\n")
        with self.assertRaises(matters.MatterError) as e:
            matters.review_ocr_line(mid, fid, 1, 1, "x")
        self.assertEqual(e.exception.status, 409)
        self.assertEqual(self.text_of(mid, fid), "Something else\n")


class OCRHTTPTest(OCRBase):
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
        try:
            parsed = json.loads(data) if data else None
        except ValueError:
            parsed = data
        return r.status, parsed, r

    def upload(self, mid, name, data):
        from urllib.parse import quote
        return self.req("POST", f"/api/matters/{mid}/files?name={quote(name)}", data, raw=True)

    def events(self, job):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        conn.request("GET", f"/api/jobs/{job}/events", headers={"Host": f"127.0.0.1:{self.port}"})
        text = conn.getresponse().read().decode()
        conn.close()
        return [json.loads(ln[6:]) for ln in text.splitlines() if ln.startswith("data: ")]

    def test_upload_statuses(self):
        mid = self.new()["id"]
        st, out, _ = self.upload(mid, "a.txt", b"Some text.")
        self.assertEqual((st, out["file"]["textStatus"]), (201, "ready"))
        st, out, _ = self.upload(mid, "a copy.txt", b"Some text.")
        self.assertEqual(st, 200)
        st, out, _ = self.upload(mid, "scan.pdf", IMAGE_PDF)
        self.assertEqual((st, out["duplicate"], out["file"]["textStatus"]), (202, False, "reading"))
        self.settle(mid)
        st, m, _ = self.req("GET", f"/api/matters/{mid}")
        self.assertEqual([f["textStatus"] for f in m["files"]], ["ready", "ready"])

    def test_ocr_off_refusals_carry_the_code(self):
        self.status = OFF
        mid = self.new()["id"]
        st, out, _ = self.upload(mid, "scan.pdf", IMAGE_PDF)
        self.assertEqual((st, out["code"], out["ocr"]["available"]), (422, "ocr_required", False))
        # an image is refused before its body is read: send headers that promise a body never sent
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.putrequest("POST", f"/api/matters/{mid}/files?name=photo.png")
        conn.putheader("Host", f"127.0.0.1:{self.port}")
        conn.putheader("Content-Length", str(10_000_000))
        conn.endheaders()
        r = conn.getresponse()
        body = json.loads(r.read())
        conn.close()
        self.assertEqual((r.status, body["code"]), (422, "ocr_required"))
        self.assertIn("Images need OCR", body["error"])

    def test_ocr_lines_and_raw_files(self):
        self.reader.pages = {0: lines("Blurry", score=0.5), 1: lines("Sharp")}
        mid = self.new()["id"]
        st, out, _ = self.upload(mid, "Scan – é.pdf", IMAGE_PDF)
        fid = out["file"]["id"]
        self.settle(mid)
        st, got, _ = self.req("GET", f"/api/matters/{mid}/files/{fid}/ocr")
        self.assertEqual((st, got["lines"][0]["page"], got["lines"][0]["line"]), (200, 1, 1))
        st, body, r = self.req("GET", f"/api/matters/{mid}/files/{fid}/raw")
        self.assertEqual((st, body), (200, IMAGE_PDF))
        self.assertEqual(r.getheader("Content-Type"), "application/pdf")
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
        self.assertEqual(r.getheader("Cache-Control"), "no-store")
        self.assertNotIn("sandbox", r.getheader("Content-Security-Policy"))
        self.assertIn("default-src 'none'", r.getheader("Content-Security-Policy"))
        self.assertTrue(r.getheader("Content-Disposition").startswith('inline; filename="Scan _ _.pdf"'))
        self.assertIn("filename*=UTF-8''Scan%20%E2%80%93%20%C3%A9.pdf", r.getheader("Content-Disposition"))
        for name, ctype, disp in (("p.png", "image/png", "inline"), ("p.tiff", "image/tiff", "attachment")):
            st, out, _ = self.upload(mid, name, name.encode())
            self.settle(mid)
            st, body, r = self.req("GET", f"/api/matters/{mid}/files/{out['file']['id']}/raw")
            self.assertEqual((st, r.getheader("Content-Type")), (200, ctype))
            self.assertTrue(r.getheader("Content-Security-Policy").startswith("sandbox"))
            self.assertTrue(r.getheader("Content-Disposition").startswith(disp))
        for name, data in (("n.md", b"# notes"), ("p.html", b"<script>alert(1)</script> text"),
                           ("d.xml", b"<a>text</a>"), ("t.txt", b"plain")):
            st, out, _ = self.upload(mid, name, data)
            self.assertEqual(self.req("GET", f"/api/matters/{mid}/files/{out['file']['id']}/raw")[0], 404)
        self.assertEqual(self.req("GET", f"/api/matters/{mid}/files/{out['file']['id']}/ocr")[0], 404)
        for bad in ("..%2f..%2fmatter.json", "f-zz", "f-0123456789abcdef"):
            self.assertIn(self.req("GET", f"/api/matters/{mid}/files/{bad}/raw")[0], (400, 404))
        self.assertEqual(self.req("GET", f"/api/matters/{mid}/files/{fid}/raw",
                                  headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.req("GET", f"/api/matters/{mid}/files/{fid}/raw",
                                  headers={"Host": "evil.example"})[0], 403)

    def test_review_a_line_and_its_picture(self):
        self.reader.pages = {0: lines("Blurry", score=0.5), 1: lines("Sharp")}
        mid = self.new()["id"]
        fid = self.upload(mid, "scan.pdf", IMAGE_PDF)[1]["file"]["id"]
        self.settle(mid)
        base = f"/api/matters/{mid}/files/{fid}/ocr"
        with mock.patch.object(matters, "ocr_line_image", lambda *a: b"PNG" if a == (mid, fid, 1, 1) else None):
            st, body, r = self.req("GET", f"{base}/1/1/image")
        self.assertEqual((st, body, r.getheader("Content-Type"), r.getheader("Cache-Control")),
                         (200, b"PNG", "image/png", "no-store"))
        for bad in ("2/1", "x/1", "1/-1"):
            self.assertEqual(self.req("GET", f"{base}/{bad}/image")[0], 404)
        self.assertEqual(self.req("PATCH", f"{base}/1/1", {"text": "a", "b": 1})[0], 400)
        self.assertEqual(self.req("PATCH", f"{base}/1/1", {"text": "a"},
                                  headers={"Origin": "https://evil.example"})[0], 403)
        st, out, _ = self.req("PATCH", f"{base}/1/1", {"text": "Clear"})
        self.assertEqual((st, out["lines"][0]["text"], out["lines"][0]["reviewed"]), (200, "Clear", True))
        self.assertEqual(out["matter"]["files"][0]["ocr"]["flagged"], 0)

    def test_setup_status_and_install_job(self):
        st, out, _ = self.req("GET", "/api/setup/ocr")
        self.assertEqual((st, out["available"], out["active_job"]), (200, True, None))
        seen = []
        release = threading.Event()

        def pip(argv, on_line):
            seen.append(argv)
            on_line("Collecting rapidocr==3.10.1")
            release.wait(5)
            return 0
        with mock.patch.object(self.server, "OCR_PIP", pip), \
                mock.patch.object(self.server, "_ocr_selftest_in_process", lambda: False), \
                mock.patch.object(self.server, "_ocr_selftest_subprocess", lambda: True):
            st, out, _ = self.req("POST", "/api/setup/ocr", {"requirements": "evil.txt"})   # drained, ignored
            self.assertEqual(st, 202)
            job = out["job"]
            self.assertEqual(self.req("GET", "/api/setup/ocr")[1]["active_job"], job)
            self.assertEqual(self.req("POST", "/api/setup/ocr", None, {"Content-Length": "0"})[0], 409)
            release.set()
            ev = self.events(job)
        self.assertEqual(seen[0][-2:], ["-r", str(ROOT / "requirements-ocr.txt")])
        self.assertIn("--only-binary=:all:", seen[0])
        self.assertIn("progress", [e["kind"] for e in ev])
        self.assertEqual((ev[-1]["kind"], ev[-1]["restartRequired"]), ("done", True))
        self.assertIsNone(self.req("GET", "/api/setup/ocr")[1]["active_job"])

    def test_install_failures(self):
        with mock.patch.object(self.server, "OCR_PIP", lambda argv, on_line: (on_line("ERROR: no wheel"), 1)[1]):
            ev = self.events(self.req("POST", "/api/setup/ocr", None, {"Content-Length": "0"})[1]["job"])
        self.assertEqual(ev[-1]["kind"], "error")
        self.assertIn("ERROR: no wheel", ev[-1]["text"])
        self.status = UNSUPPORTED
        self.assertEqual(self.req("POST", "/api/setup/ocr", None, {"Content-Length": "0"})[0], 400)


if __name__ == "__main__":
    unittest.main()
