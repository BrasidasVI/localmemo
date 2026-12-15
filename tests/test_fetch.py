import gzip
import io
import zipfile
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

import fetch  # noqa: E402

CAP = 1024 * 1024


def make_pdf(text: str) -> bytes:
    """Build a minimal one-page PDF with a text layer, with a correct xref table."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def make_zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


PDF_TEXT = " ".join(f"Section {i} shall apply notwithstanding section {i + 1}." for i in range(8))
ZIP_OK = make_zip({"usc26.xml": "<?xml version='1.0'?><title><section>Tax imposed on income</section></title>",
                   "notes/readme.txt": "Release point notes text", "logo.png": b"\x89PNG fake"})
ZIP_BOMB = make_zip({"big.xml": b"<a>" + b"x" * (3 * CAP) + b"</a>"})
ZIP_NO_TEXT = make_zip({"logo.png": b"\x89PNG fake"})


def _loopback_ok(ip):
    """Test-only policy: allow the local fixture server, apply the normal rule to everything else."""
    return ip == "127.0.0.1" or fetch.ip_is_public(ip)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body: bytes, ctype: str, extra=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        p = self.path
        if p == "/html":
            self._send(b"<html><head><title>T</title><style>.x{}</style><script>evil()</script></head>"
                       b"<body><noscript>hidden</noscript><p>Hello &amp; welcome</p><div>Second</div></body></html>",
                       "text/html; charset=utf-8")
        elif p == "/xml":
            self._send(b"<?xml version='1.0'?><law><section><num>1</num><text>Shall apply</text></section></law>",
                       "application/xml")
        elif p == "/bomxml":
            self._send(b"\xef\xbb\xbf<?xml version='1.0'?><act><s>Text here</s></act>", "text/plain")
        elif p == "/latin1":
            self._send("Café résumé".encode("latin-1"), "text/plain; charset=iso-8859-1")
        elif p == "/pdf":
            self._send(make_pdf(PDF_TEXT), "application/pdf")
        elif p == "/badpdf":
            self._send(b"%PDF-1.7\n%binary garbage", "application/pdf")
        elif p == "/png":
            self._send(b"\x89PNG\r\n\x1a\nfake", "image/png")
        elif p == "/zip":
            self._send(ZIP_OK, "application/zip")
        elif p == "/zipbomb":
            self._send(ZIP_BOMB, "application/zip")
        elif p == "/zipnotext":
            self._send(ZIP_NO_TEXT, "application/zip")
        elif p == "/gzip":
            self._send(gzip.compress(b"compressed text body"), "text/plain", {"Content-Encoding": "gzip"})
        elif p == "/bomb":
            self._send(gzip.compress(b"\0" * (5 * CAP)), "text/plain", {"Content-Encoding": "gzip"})
        elif p == "/big":
            self._send(b"a" * (2 * CAP), "text/plain")
        elif p == "/slow":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "1000")
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b"x" * 10)
                    self.wfile.flush()
                    time.sleep(0.1)
            except (BrokenPipeError, ConnectionResetError):
                pass
        elif p == "/to-private":
            self._redirect("http://10.0.0.1/secret")
        elif p == "/to-file":
            self._redirect("file:///etc/passwd")
        elif p == "/loop":
            self._redirect("/loop")
        elif p == "/to-html":
            self._redirect("/html")
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()


class FetchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.policy = fetch.Policy(allow_ip=_loopback_ok, max_bytes=CAP, deadline=10)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def assertRefused(self, url, code, policy=None):
        with self.assertRaises(fetch.FetchError) as cm:
            fetch.fetch(url, policy or fetch.Policy())
        self.assertEqual(cm.exception.code, code, cm.exception.message)

    # --- guard
    def test_bad_schemes(self):
        self.assertRefused("file:///etc/passwd", "bad_scheme")
        self.assertRefused("ftp://example.com/x", "bad_scheme")

    def test_private_addresses_refused(self):
        for url in ["http://127.0.0.1/", "http://0.0.0.0/", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
                    "http://169.254.169.254/latest", "http://10.0.0.1/", "http://224.0.0.1/"]:
            with self.subTest(url=url):
                self.assertRefused(url, "blocked_address")

    def test_mixed_resolution_refused(self):
        policy = fetch.Policy(resolver=lambda h, p: ["93.184.216.34", "10.0.0.5"])
        self.assertRefused("http://example.com/", "blocked_address", policy)

    def test_default_policy_refuses_fixture_server(self):
        self.assertRefused(self.base + "/html", "blocked_address")

    def test_ip_is_public(self):
        self.assertTrue(fetch.ip_is_public("93.184.216.34"))
        self.assertFalse(fetch.ip_is_public("192.168.1.1"))
        self.assertFalse(fetch.ip_is_public("100.64.0.1"))
        self.assertFalse(fetch.ip_is_public("2002:7f00:1::1"))  # 6to4 wrapping 127.0.0.1

    # --- redirects
    def test_redirect_to_private_refused(self):
        self.assertRefused(self.base + "/to-private", "blocked_address", self.policy)

    def test_redirect_to_file_refused(self):
        self.assertRefused(self.base + "/to-file", "bad_scheme", self.policy)

    def test_redirect_loop_refused(self):
        self.assertRefused(self.base + "/loop", "too_many_redirects", self.policy)

    def test_redirect_followed(self):
        r = fetch.fetch(self.base + "/to-html", self.policy)
        self.assertTrue(r["final_url"].endswith("/html"))

    # --- formats and decoding
    def test_html_stripped(self):
        r = fetch.fetch(self.base + "/html", self.policy)
        self.assertEqual(r["format"], "html")
        self.assertIn("Hello & welcome", r["text"])
        self.assertIn("Second", r["text"])
        for gone in ("evil", "hidden", ".x{}", "<p>"):
            self.assertNotIn(gone, r["text"])

    def test_xml_stripped(self):
        r = fetch.fetch(self.base + "/xml", self.policy)
        self.assertEqual(r["format"], "xml")
        self.assertIn("Shall apply", r["text"])
        self.assertNotIn("<section>", r["text"])

    def test_xml_with_bom_served_as_text_plain(self):
        r = fetch.fetch(self.base + "/bomxml", self.policy)
        self.assertEqual(r["format"], "xml")
        self.assertNotIn("<s>", r["text"])

    def test_latin1(self):
        r = fetch.fetch(self.base + "/latin1", self.policy)
        self.assertIn("Café résumé", r["text"])

    def test_pdf_text_extracted(self):
        r = fetch.fetch(self.base + "/pdf", self.policy)
        self.assertEqual(r["format"], "pdf")
        self.assertEqual(r["pdf_pages"], 1)
        self.assertIn("notwithstanding section 3", r["text"])

    def test_bad_pdf(self):
        self.assertRefused(self.base + "/badpdf", "bad_pdf", self.policy)

    def test_image_refused(self):
        with self.assertRaises(fetch.FetchError) as cm:
            fetch.fetch(self.base + "/png", self.policy)
        self.assertEqual(cm.exception.code, "binary_format")
        self.assertEqual(cm.exception.to_dict()["detected"], "image")

    def test_zip_text_members_extracted(self):
        r = fetch.fetch(self.base + "/zip", self.policy)
        self.assertEqual(r["format"], "zip")
        self.assertEqual(r["archive_members"], ["notes/readme.txt", "usc26.xml"])
        self.assertIn("Tax imposed on income", r["text"])
        self.assertIn("Release point notes text", r["text"])
        self.assertNotIn("<section>", r["text"])

    def test_zip_bomb_capped(self):
        self.assertRefused(self.base + "/zipbomb", "too_large", self.policy)

    def test_zip_without_text(self):
        self.assertRefused(self.base + "/zipnotext", "binary_format", self.policy)

    def test_default_policy_matches_original_search(self):
        p = fetch.Policy()
        self.assertEqual(p.user_agent, "Mozilla/5.0")
        self.assertGreaterEqual(p.socket_timeout, 120)
        self.assertGreaterEqual(p.max_bytes, 200 * 1024 * 1024)

    def test_gzip_decoded(self):
        r = fetch.fetch(self.base + "/gzip", self.policy)
        self.assertIn("compressed text body", r["text"])

    def test_gzip_bomb_capped(self):
        self.assertRefused(self.base + "/bomb", "too_large", self.policy)

    def test_wire_cap(self):
        self.assertRefused(self.base + "/big", "too_large", self.policy)

    def test_deadline(self):
        policy = fetch.Policy(allow_ip=_loopback_ok, max_bytes=CAP, deadline=1.0)
        t = time.monotonic()
        self.assertRefused(self.base + "/slow", "deadline", policy)
        self.assertLess(time.monotonic() - t, 4)

    def test_http_error(self):
        self.assertRefused(self.base + "/missing", "http_error", self.policy)


if __name__ == "__main__":
    unittest.main()
