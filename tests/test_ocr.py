"""OCR module: line assembly, which PDF pages need OCR, availability, image handling, and (when the OCR
extra is installed) the real engine. Runs with and without the OCR packages; fixtures are generated here."""
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT))
import ocr  # noqa: E402
import platforms  # noqa: E402

HAS_PIL = importlib.util.find_spec("PIL") is not None


# ---------------------------------------------------------------- hand-made PDFs

def build_pdf(pages: list[dict]) -> bytes:
    """A PDF written by hand. Each page: {"text": str | None, "image": None | "direct" | "form" | "cycle",
    "drawing": int (bytes of path drawing)}."""
    objs: list[bytes] = [b"", b""]                        # 1 catalog, 2 pages (filled in last)
    image = b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray " \
            b"/BitsPerComponent 8 /Length 1 >>\nstream\n\xff\nendstream"

    def add(obj: bytes) -> int:
        objs.append(obj)
        return len(objs)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    kids = []
    for spec in pages:
        content, xobjects = b"", b""
        if spec.get("image") == "direct":
            img = add(image)
            xobjects = b"/XObject << /Im1 %d 0 R >>" % img
            content += b"q 612 0 0 792 0 0 cm /Im1 Do Q\n"
        elif spec.get("image") in ("form", "cycle"):
            img = add(image)
            form_n = len(objs) + 1
            inner = b"/Fm1 %d 0 R" % form_n if spec["image"] == "cycle" else b""
            body = b"/Im1 Do"
            add(b"<< /Type /XObject /Subtype /Form /BBox [0 0 1 1] /Resources << /XObject << /Im1 %d 0 R %s >> >> "
                b"/Length %d >>\nstream\n%s\nendstream" % (img, inner, len(body), body))
            xobjects = b"/XObject << /Fm1 %d 0 R >>" % form_n
            content += b"q 612 0 0 792 0 0 cm /Fm1 Do Q\n"
        if spec.get("drawing"):
            content += b"0 0 m 1 1 l S\n" * (spec["drawing"] // 14 + 1)
        if spec.get("text"):
            y = 740
            for line in spec["text"].split("\n"):
                content += b"BT /F1 10 Tf 72 %d Td (%s) Tj ET\n" % (y, line.encode("latin-1"))
                y -= 12
        stream = add(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        res = b"<< /Font << /F1 %d 0 R >> %s >>" % (font, xobjects)
        kids.append(add(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R /Resources %s >>"
                        % (stream, res)))
    objs[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))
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
    return out.getvalue()


def pages_of(data: bytes):
    import pypdf
    reader = pypdf.PdfReader(io.BytesIO(data))
    return [(p, p.extract_text() or "") for p in reader.pages]


def long_text(n_lines=30):
    return "\n".join(f"Clause {i}: the Supplier shall deliver the goods on time." for i in range(n_lines))


# ---------------------------------------------------------------- tests

class AssembleTest(unittest.TestCase):
    def test_reading_order_same_line_merge_and_paragraphs(self):
        segs = [("world", 0.99, (300, 10, 400, 30)),       # same line as "Hello", given out of order
                ("Second line", 0.9, (10, 40, 200, 60)),
                ("Hello", 0.95, (10, 12, 100, 32)),
                ("New paragraph", 0.7, (10, 120, 220, 140))]
        lines = ocr.assemble_lines(segs)
        self.assertEqual([ln.text for ln in lines], ["Hello world", "Second line", "New paragraph"])
        self.assertEqual(lines[0].score, 0.95)              # a line scores as its weakest box
        self.assertEqual(lines[0].box, (10, 10, 400, 32))
        self.assertEqual(lines[0].weakest, ("Hello", (10, 12, 100, 32)))
        self.assertIsNone(lines[1].weakest)                 # read in one part
        self.assertEqual(ocr.lines_to_text(lines), "Hello world\nSecond line\n\nNew paragraph")

    def test_empty(self):
        self.assertEqual(ocr.assemble_lines([("  ", 0.9, (0, 0, 1, 1))]), [])
        self.assertEqual(ocr.lines_to_text([]), "")


class NeedsOCRTest(unittest.TestCase):
    def check(self, spec):
        (page, text), = pages_of(build_pdf([spec]))
        return ocr.needs_ocr(page, text)

    def test_image_pages(self):
        self.assertTrue(self.check({"image": "direct"}))
        self.assertTrue(self.check({"image": "form"}))          # Print to PDF nests the image in a Form
        self.assertTrue(self.check({"image": "cycle"}))         # a Form that uses itself does not hang

    def test_image_page_with_a_stamp_is_still_read(self):
        self.assertTrue(self.check({"image": "direct", "text": "Case 1:26-cv-00012 Document 4 Filed 03/02/26 Page 1"}))
        self.assertFalse(self.check({"image": "direct", "text": long_text(8)}))   # a letterhead image

    def test_text_pages_are_left_alone(self):
        self.assertFalse(self.check({"text": long_text()}))
        self.assertFalse(self.check({"text": "\n".join(["a"] * 60)}))           # many short lines
        self.assertFalse(self.check({}))                                          # blank

    def test_text_drawn_as_outlines(self):
        self.assertTrue(self.check({"drawing": 4000}))

    def test_broken_fonts(self):
        self.assertTrue(ocr.broken_text("�" * 40 + "ab"))
        self.assertTrue(ocr.broken_text(" x"))
        self.assertFalse(ocr.broken_text("a\nb\n\tc\r\n" * 50))   # whitespace never counts
        self.assertFalse(ocr.broken_text(""))
        page = SimpleNamespace(get=lambda k, d=None: None, get_contents=lambda: None)
        self.assertTrue(ocr.needs_ocr(page, "\x01\x02\x03\x04 hello"))


class StatusTest(unittest.TestCase):
    def test_unsupported_platforms(self):
        for plat, name in ((("win32", "arm64"), "Windows on ARM"), (("darwin", "x86_64"), "Intel Macs")):
            st = ocr.status(plat)
            self.assertEqual((st["available"], st["platform_supported"]), (False, False))
            self.assertIn(name, st["reason"])

    def test_missing_packages(self):
        with mock.patch.object(ocr, "_find", lambda name: None):
            st = ocr.status(("linux", "x86_64"))
        self.assertEqual((st["available"], st["platform_supported"], st["reason"]),
                         (False, True, "OCR is not turned on"))

    def test_missing_models_never_download(self):
        with tempfile.TemporaryDirectory() as d:
            pkg = Path(d) / "rapidocr"
            (pkg / "models").mkdir(parents=True)
            spec = SimpleNamespace(origin=str(pkg / "__init__.py"))
            with mock.patch.object(ocr, "_find", lambda name: spec):
                st = ocr.status(("linux", "x86_64"))
                self.assertFalse(st["available"])
                self.assertIn("models are missing", st["reason"])
                with mock.patch.object(ocr, "status", lambda: st):
                    with self.assertRaises(ocr.OCRError):
                        ocr._build_engine()             # refuses before rapidocr is even imported
                for f in ocr.MODEL_FILES.values():
                    (pkg / "models" / f).write_bytes(b"x")
                self.assertTrue(ocr.status(("linux", "x86_64"))["available"])   # nothing is cached

    def test_status_does_not_import_the_packages(self):
        before = set(sys.modules)
        ocr.status()
        self.assertFalse({"rapidocr", "pypdfium2", "onnxruntime", "PIL"} & (set(sys.modules) - before))

    def test_one_platform_list(self):
        import install
        self.assertIs(install.OCR_PLATFORMS, platforms.OCR_PLATFORMS)
        self.assertIs(ocr.platforms.OCR_PLATFORMS, platforms.OCR_PLATFORMS)
        self.assertNotIn(("win32", "arm64"), platforms.OCR_PLATFORMS)
        self.assertLess(platforms.OCR_PLATFORMS, platforms.DICTATION_PLATFORMS)


@unittest.skipUnless(HAS_PIL, "Pillow (from requirements-ocr.txt) is not installed")
class ImageTest(unittest.TestCase):
    def tiff(self, frames=3, size=(40, 20)):
        from PIL import Image
        ims = [Image.new("L", size, 255 - 40 * i) for i in range(frames)]
        buf = io.BytesIO()
        ims[0].save(buf, "TIFF", save_all=True, append_images=ims[1:])
        return buf.getvalue()

    def test_multi_page_tiff(self):
        data = self.tiff()
        self.assertEqual(ocr.probe_image(data), 3)
        frames = list(ocr.image_frames(data))
        self.assertEqual([f.shape for f in frames], [(20, 40, 3)] * 3)

    def test_huge_side_is_scaled_down(self):
        from PIL import Image
        buf = io.BytesIO()
        Image.new("1", (13_000, 40), 1).save(buf, "PNG")
        frame, = ocr.image_frames(buf.getvalue())
        self.assertLessEqual(max(frame.shape[:2]), ocr.MAX_SIDE)

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy is not installed")
    def test_snippet_is_cut_around_the_box(self):
        import numpy as np
        from PIL import Image
        page = np.full((3300, 2550, 3), 255, "uint8")
        for box in ((1236, 1153, 1330, 1244), (0, 0, 40, 40), (2500, 3280, 2550, 3300), (10, 1500, 2540, 1550)):
            im = Image.open(io.BytesIO(ocr.snippet(page, box)))
            self.assertGreaterEqual(im.width, 1270, box)
            self.assertLess(im.height, 600, box)
            self.assertGreater(len(im.getcolors(1 << 20)), 1, box)      # the outline is drawn

    def test_unreadable_and_bombs(self):
        with self.assertRaises(ocr.OCRError):
            ocr.probe_image(b"not an image")
        from PIL import Image
        data = self.tiff(frames=1, size=(200, 200))
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 10_000):    # 40,000 px: past the warning line
            with self.assertRaises(ocr.OCRError):
                ocr.probe_image(data)


@unittest.skipUnless(ocr.status()["available"], "the OCR extra is not installed")
class RealEngineTest(unittest.TestCase):
    PARAGRAPH = ("The Supplier must deliver the Goods to the Purchaser within thirty days of each order "
                 "and must notify the Purchaser in writing of any delay")

    def test_image_only_pdf_is_read(self):
        from PIL import Image, ImageDraw, ImageFont
        im = Image.new("L", (2550, 3300), 255)
        draw = ImageDraw.Draw(im)
        font = ImageFont.load_default(size=48)
        words = self.PARAGRAPH.split()
        for row in range(0, len(words), 7):
            draw.text((200, 300 + row * 12), " ".join(words[row:row + 7]), fill=0, font=font)
        buf = io.BytesIO()
        im.save(buf, "PDF", resolution=300)
        data = buf.getvalue()
        (page, text), = pages_of(data)
        self.assertTrue(ocr.needs_ocr(page, text))
        with ocr.pdf_renderer(data) as render:
            got = ocr.lines_to_text(ocr.ocr_image(render(0))).split()
        want = self.PARAGRAPH.split()
        hits = sum(1 for w in want if w in got)
        self.assertGreaterEqual(hits / len(want), 0.98, got)

    def test_selftest_and_no_downloads(self):
        self.assertTrue(ocr.selftest()[0])
        from rapidocr.utils import download_file
        with self.assertRaises(ocr.OCRError):
            download_file.DownloadFile.run(None)

    def test_check_script(self):
        import subprocess
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_ocr.py"), "--selftest"],
                           capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
