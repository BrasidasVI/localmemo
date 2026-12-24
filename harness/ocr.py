"""Optional OCR: read scanned PDFs, PDFs printed as images, and image files, on this computer.

RapidOCR (onnxruntime, PP-OCR models) reads page images. Its models ship inside the rapidocr package and
are loaded by explicit path; its downloader is disabled before the engine is built, so OCR never touches
the network. The OCR packages are an optional extra (requirements-ocr.txt): only this module imports them,
and only inside the functions that need them. pypdf (a base dependency) is enough to decide which PDF pages
need OCR, so a file can be refused with a clear reason while OCR is off.
"""
from __future__ import annotations

import contextlib
import importlib.util
import logging
import statistics
import sys
import threading
import unicodedata
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent))

import platforms  # noqa: E402

ENGINE_NAME = "rapidocr 3.10.1 PP-OCRv6_small"
MODEL_FILES = {"det": "PP-OCRv6_det_small.onnx", "cls": "ch_ppocr_mobile_v2.0_cls_mobile.onnx",
               "rec": "PP-OCRv6_rec_small.onnx"}
REQUIRED_MODULES = ("rapidocr", "pypdfium2", "PIL", "onnxruntime", "numpy")
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp")

DPI = 300                      # PDF pages are rendered at this resolution
MAX_OCR_PAGES = 300            # pages or frames to OCR in one file
MAX_SIDE = 12_000              # a page or image is scaled down until no side is longer than this, in pixels
LOW_CONFIDENCE = 0.85          # lines scored below this are flagged for the user to check
MIN_TEXT_CHARS = 200           # an image page with less text than this is OCR'd (e-filing stamps, Bates numbers)
BROKEN_FONT_RATIO = 0.30       # share of unreadable characters that marks a text layer as broken
DRAWN_PAGE_BYTES = 1_000       # a page with no text but this much drawing is OCR'd (text drawn as outlines)
PARAGRAPH_GAP = 1.5            # a vertical gap this many median line heights long starts a new paragraph

SELFTEST_TEXT = "LocalMemo reads scanned pages on this computer"
SELFTEST_WORDS = ("LocalMemo", "reads", "scanned", "pages", "computer")
SELFTEST_IMAGE = Path(__file__).resolve().parent.parent / "app" / "ocr_selftest.png"

PLATFORM_NAMES = {("win32", "arm64"): "Windows on ARM", ("darwin", "x86_64"): "Intel Macs"}


class OCRError(Exception):
    """OCR could not run, or a file could not be read for OCR. The message is meant for the user."""


# ---------------------------------------------------------------- availability

def _platform() -> tuple[str, str]:
    return platforms.current_platform()


def _find(name: str):
    try:
        return importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return None


def model_dir() -> Path | None:
    """rapidocr's bundled models folder, found without importing rapidocr."""
    spec = _find("rapidocr")
    if spec is None or not spec.origin:
        return None
    return Path(spec.origin).resolve().parent / "models"


def platform_text(plat: tuple[str, str]) -> str:
    return PLATFORM_NAMES.get(plat, f"{plat[0]} on {plat[1]}")


def status(platform_id: tuple[str, str] | None = None) -> dict:
    """Whether OCR can run here. Never imports the OCR packages and caches nothing, so it is cheap and
    always current (after an install, or when a test patches the platform or the model folder)."""
    plat = platform_id or _platform()
    if plat not in platforms.OCR_PLATFORMS:
        return {"available": False, "platform_supported": False,
                "reason": f"its packages have no build for {platform_text(plat)}"}
    missing = [m for m in REQUIRED_MODULES if _find(m) is None]
    if missing:
        return {"available": False, "platform_supported": True, "reason": "OCR is not turned on"}
    d = model_dir()
    if d is None or not all((d / f).is_file() for f in MODEL_FILES.values()):
        return {"available": False, "platform_supported": True,
                "reason": "the OCR models are missing; turn OCR on again in Settings"}
    return {"available": True, "platform_supported": True, "reason": None}


# ---------------------------------------------------------------- which PDF pages need OCR

def _unreadable(ch: str) -> bool:
    return ch == "�" or unicodedata.category(ch) in ("Co", "Cc")


def broken_text(text: str) -> bool:
    """A text layer whose fonts do not say which letters they draw: mostly U+FFFD, private-use or control
    characters. Whitespace (including \\n, \\r and \\t) is never counted."""
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return False
    return sum(1 for c in chars if _unreadable(c)) / len(chars) > BROKEN_FONT_RATIO


def _has_image(resources, seen: set) -> bool:
    """An image XObject in these resources, or in any Form XObject they use (Print to PDF often nests the
    page image in a Form). Cycles are stopped by tracking visited objects."""
    try:
        resources = resources.get_object() if resources is not None else None
        xobjects = resources.get("/XObject") if resources is not None else None
        xobjects = xobjects.get_object() if xobjects is not None else None
    except Exception:  # noqa: BLE001 - a damaged resource dictionary has no images we can find
        return False
    if not xobjects:
        return False
    for ref in xobjects.values():
        key = (ref.idnum, ref.generation) if hasattr(ref, "idnum") else id(ref)
        if key in seen:
            continue
        seen.add(key)
        try:
            obj = ref.get_object()
            subtype = obj.get("/Subtype")
        except Exception:  # noqa: BLE001
            continue
        if subtype == "/Image":
            return True
        if subtype == "/Form" and _has_image(obj.get("/Resources"), seen):
            return True
    return False


def has_image(page) -> bool:
    return _has_image(page.get("/Resources"), set())


def _content_bytes(page) -> int:
    try:
        contents = page.get_contents()
        return len(contents.get_data()) if contents is not None else 0
    except Exception:  # noqa: BLE001
        return 0


def needs_ocr(page, text: str) -> bool:
    """Does this pypdf page need OCR, given the text pypdf extracted from it?"""
    solid = sum(1 for c in text if not c.isspace())
    if broken_text(text):
        return True
    if solid < MIN_TEXT_CHARS and has_image(page):
        return True
    return solid == 0 and _content_bytes(page) >= DRAWN_PAGE_BYTES


# ---------------------------------------------------------------- lines from OCR boxes

@dataclass
class Line:
    text: str
    score: float
    top: float
    bottom: float
    segments: list = field(default_factory=list, repr=False)      # (x0, text, score, box), left to right

    @property
    def box(self) -> tuple[float, float, float, float] | None:
        """(x0, y0, x1, y1) of the whole line on its page image."""
        boxes = [s[3] for s in self.segments]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))

    @property
    def weakest(self) -> tuple[str, tuple] | None:
        """(text, box) of the part OCR was least sure of, when the line was read in several parts."""
        if len(self.segments) < 2:
            return None
        _, text, _, box = min(self.segments, key=lambda s: s[2])
        return text, box


def assemble_lines(segments: list[tuple[str, float, tuple[float, float, float, float]]]) -> list[Line]:
    """Join OCR boxes (text, score, (x0, y0, x1, y1)) into visual lines in reading order: by top, a box
    joining the line its vertical centre falls in, then left to right within the line."""
    lines: list[Line] = []
    for text, score, (x0, y0, x1, y1) in sorted(segments, key=lambda s: (s[2][1], s[2][0])):
        text = " ".join(str(text).split())
        if not text:
            continue
        centre = (y0 + y1) / 2
        for line in reversed(lines[-3:]):
            if line.top <= centre <= line.bottom:
                line.segments.append((x0, text, score, (x0, y0, x1, y1)))
                line.top, line.bottom = min(line.top, y0), max(line.bottom, y1)
                break
        else:
            lines.append(Line("", 0.0, y0, y1, [(x0, text, score, (x0, y0, x1, y1))]))
    for line in lines:
        line.segments.sort(key=lambda s: s[0])
        line.text = " ".join(s[1] for s in line.segments)
        line.score = min(s[2] for s in line.segments)
    return lines


def lines_to_text(lines: list[Line]) -> str:
    """One text line per visual line; a blank line where the gap is a paragraph break."""
    if not lines:
        return ""
    height = statistics.median(max(1.0, ln.bottom - ln.top) for ln in lines)
    out = [lines[0].text]
    for prev, ln in zip(lines, lines[1:]):
        if ln.top - prev.bottom > PARAGRAPH_GAP * height:
            out.append("")
        out.append(ln.text)
    return "\n".join(out)


# ---------------------------------------------------------------- the engine

_engine = None
_engine_lock = threading.Lock()      # building the engine
_run_lock = threading.Lock()         # one OCR at a time, so the computer stays usable
_pdf_lock = threading.Lock()         # PDFium is not thread-safe: every call into it holds this


def _refuse_download(*args, **kwargs):
    raise OCRError("OCR tried to download a file. LocalMemo never lets OCR use the network.")


def _build_engine():
    st = status()
    if not st["available"]:
        raise OCRError(f"OCR is not available: {st['reason']}.")
    d = model_dir()
    from rapidocr import RapidOCR
    from rapidocr.utils import download_file
    # Belt and braces: the explicit model paths below already skip every download path in rapidocr.
    download_file.DownloadFile.run = classmethod(_refuse_download)
    logging.getLogger("RapidOCR").setLevel(logging.WARNING)
    return RapidOCR(params={"Global.log_level": "warning",
                            "Det.model_path": str(d / MODEL_FILES["det"]),
                            "Cls.model_path": str(d / MODEL_FILES["cls"]),
                            "Rec.model_path": str(d / MODEL_FILES["rec"])})


def engine():
    global _engine
    with _engine_lock:
        if _engine is None:
            try:
                _engine = _build_engine()
            except OCRError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise OCRError(f"OCR could not start: {type(exc).__name__}: {exc}. Restart LocalMemo; if that "
                               "does not help, turn OCR on again in Settings.") from None
        return _engine


def ocr_image(image) -> list[Line]:
    """OCR one page image (a BGR numpy array) into lines in reading order."""
    eng = engine()
    with _run_lock:
        result = eng(image)
    boxes = getattr(result, "boxes", None)
    texts = getattr(result, "txts", None) or ()
    scores = getattr(result, "scores", None) or ()
    if boxes is None or not len(texts):
        return []
    segments = []
    for box, text, score in zip(boxes, texts, scores):
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        segments.append((text, float(score), (min(xs), min(ys), max(xs), max(ys))))
    return assemble_lines(segments)


# ---------------------------------------------------------------- page images

@contextlib.contextmanager
def pdf_renderer(data: bytes, dpi: int = DPI) -> Iterator[Callable[[int], object]]:
    """render(index) -> the page as a BGR numpy array, at dpi, no side longer than MAX_SIDE."""
    import pypdfium2 as pdfium
    with _pdf_lock:
        pdf = pdfium.PdfDocument(data)
    try:
        def render(index: int):
            with _pdf_lock:
                page = pdf[index]
                try:
                    w, h = page.get_size()
                    scale = min(dpi / 72, MAX_SIDE / max(w, h, 1))
                    bitmap = page.render(scale=scale)       # BGR, as OpenCV and RapidOCR expect
                    try:
                        return bitmap.to_numpy().copy()
                    finally:
                        bitmap.close()
                finally:
                    page.close()
        yield render
    finally:
        with _pdf_lock:
            pdf.close()


@contextlib.contextmanager
def _open_image(data: bytes):
    from PIL import Image
    import io
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            im = Image.open(io.BytesIO(data))
            im.load()
    except Exception:  # noqa: BLE001 - unreadable, truncated, or a decompression bomb
        raise OCRError("This image could not be read.") from None
    try:
        yield im
    finally:
        im.close()


def probe_image(data: bytes) -> int:
    """The number of frames (pages) in an image file. OCRError if it cannot be read."""
    with _open_image(data) as im:
        n = int(getattr(im, "n_frames", 1) or 0)
    if n < 1:
        raise OCRError("This image could not be read.")
    return n


def _frame_to_bgr(frame):
    import numpy as np
    from PIL import ImageOps
    frame = ImageOps.exif_transpose(frame).convert("RGB")
    if max(frame.size) > MAX_SIDE:
        frame.thumbnail((MAX_SIDE, MAX_SIDE))
    return np.ascontiguousarray(np.asarray(frame)[:, :, ::-1])


def image_frames(data: bytes) -> Iterator[object]:
    """Each frame of an image (each page of a multi-page TIFF) as a BGR numpy array."""
    from PIL import ImageSequence
    with _open_image(data) as im:
        for n, frame in enumerate(ImageSequence.Iterator(im)):
            if n >= MAX_OCR_PAGES:
                break
            yield _frame_to_bgr(frame.copy())


def page_image(data: bytes, ext: str, index: int):
    """One page of a PDF, or one frame of an image file, exactly as OCR saw it (so OCR's boxes fit it)."""
    if ext in IMAGE_EXTENSIONS:
        for n, frame in enumerate(image_frames(data)):
            if n == index:
                return frame
        raise OCRError("This page could not be found.")
    with pdf_renderer(data) as render:
        return render(index)


def snippet(image, box) -> bytes:
    """A PNG of the part of a page image around box, with the box outlined. At least half the page wide,
    so there is something recognisable around a short line."""
    from PIL import Image, ImageDraw
    import io
    h, w = image.shape[:2]
    x0, y0, x1, y1 = box
    pad = max(2.0 * (y1 - y0), 0.05 * w)
    half = max((x1 - x0) / 2 + pad, w / 4)
    centre = min(max((x0 + x1) / 2, half), max(w - half, half))
    left, right = max(0, int(centre - half)), min(w, int(centre + half))
    top, bottom = max(0, int(y0 - pad)), min(h, int(y1 + pad))
    im = Image.fromarray(image[top:bottom, left:right, ::-1].copy())
    stroke = max(2, w // 500)
    gap = 2 * stroke
    ImageDraw.Draw(im).rectangle((max(0, x0 - left - gap), max(0, y0 - top - gap),
                                  min(im.width - 1, x1 - left + gap), min(im.height - 1, y1 - top + gap)),
                                 outline=(217, 70, 40), width=stroke)
    im.thumbnail((1600, 1600))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- self-test

def selftest(path: Path = SELFTEST_IMAGE) -> tuple[bool, str]:
    """OCR the bundled test image. (ok, recognised text)."""
    text = lines_to_text(ocr_image(next(image_frames(path.read_bytes()))))
    found = {w.strip(".,").lower() for w in text.split()}
    return all(w.lower() in found for w in SELFTEST_WORDS), text
