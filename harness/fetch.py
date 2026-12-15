"""Guarded HTTP fetcher for the fetch_url tool.

Refuses non-public addresses (checked on every redirect hop), pins each connection to the
validated IP so DNS cannot change between check and connect, enforces size and time limits,
refuses binary formats, and extracts plain text from HTML or XML. Standard library only.
"""

from __future__ import annotations

import codecs
import io
import http.client
import ipaddress
import re
import socket
import ssl
import time
import zipfile
import zlib
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import urljoin, urlsplit

# Matches what Claude Code sent with curl in the original search (curl -A "Mozilla/5.0"), so both
# sides get the same treatment from sites that block script user agents.
DEFAULT_USER_AGENT = "Mozilla/5.0"
CHUNK = 64 * 1024


class FetchError(Exception):
    def __init__(self, code: str, message: str, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra

    def to_dict(self) -> dict:
        return {"error": self.code, "message": self.message, **self.extra}


def system_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> list[ipaddress.IPv4Address]:
    found = []
    if ip.ipv4_mapped is not None:
        found.append(ip.ipv4_mapped)
    if ip.sixtofour is not None:
        found.append(ip.sixtofour)
    if ip.teredo is not None:
        found.extend(ip.teredo)
    return found


def ip_is_public(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str.split("%", 1)[0])
    except ValueError:
        return False
    candidates = [ip]
    if isinstance(ip, ipaddress.IPv6Address):
        candidates.extend(_embedded_ipv4(ip))
    return all(c.is_global and not c.is_multicast for c in candidates)


@dataclass
class Policy:
    resolver: Callable[[str, int], list[str]] = system_resolver
    allow_ip: Callable[[str], bool] = ip_is_public
    # Large eCFR titles are built on request and can take over a minute before the first byte;
    # some official downloads (full titles, zip archives) exceed 50 MB.
    max_bytes: int = 200 * 1024 * 1024
    deadline: float = 600.0
    socket_timeout: float = 120.0
    max_zip_members: int = 5000
    max_redirects: int = 5
    user_agent: str = DEFAULT_USER_AGENT
    ssl_context: ssl.SSLContext = field(default_factory=ssl.create_default_context)


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, ip, port, timeout):
        super().__init__(host, port, timeout=timeout)
        self._pinned_ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, ip, port, timeout, context):
        super().__init__(host, port, timeout=timeout, context=context)
        self._pinned_ip = ip

    def connect(self):
        raw = socket.create_connection((self._pinned_ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


# ---------------------------------------------------------------- format detection

def _sniff_markup(body: bytes) -> str | None:
    head = body[:2048].lstrip().removeprefix(b"\xef\xbb\xbf").lstrip().lower()
    if head.startswith(b"<?xml"):
        return "html" if b"<html" in head else "xml"
    if head.startswith(b"<!doctype html") or head.startswith(b"<html") or b"<html" in head[:512]:
        return "html"
    return None


def _looks_binary(body: bytes) -> bool:
    sample = body[:4096]
    if not sample:
        return False
    if b"\x00" in sample:
        return True
    controls = sum(1 for b in sample if b < 9 or (13 < b < 32))
    return controls / len(sample) > 0.10


def detect_format(content_type: str, body: bytes) -> str:
    """Return html, xml, text, or a binary kind (pdf, zip, image, binary)."""
    if body.startswith(b"%PDF-"):
        return "pdf"
    if body.startswith(b"PK\x03\x04"):
        return "zip"
    if body.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8")):
        return "image"
    ct = content_type.split(";", 1)[0].strip().lower()
    if "pdf" in ct:
        return "pdf"
    if "zip" in ct:
        return "zip"
    if ct.startswith(("image/", "audio/", "video/")):
        return "image" if ct.startswith("image/") else "binary"
    if "html" in ct:
        return "html"
    if "xml" in ct:
        return _sniff_markup(body) or "xml"
    if ct.startswith("text/") or ct == "application/json":
        return _sniff_markup(body) or "text"
    if _looks_binary(body):
        return "binary"
    return _sniff_markup(body) or "text"


BINARY_FORMATS = {"image", "binary"}
TEXT_MEMBER_EXTENSIONS = (".xml", ".htm", ".html", ".xhtml", ".txt")

# ---------------------------------------------------------------- decoding

def _valid_codec(name: str | None) -> str | None:
    if not name:
        return None
    try:
        return codecs.lookup(name.strip().strip("\"'")).name
    except LookupError:
        return None


def pick_charset(content_type: str, body: bytes) -> str:
    m = re.search(r"charset=([^;\s]+)", content_type, re.I)
    if m and (c := _valid_codec(m.group(1))):
        return c
    head = body[:4096]
    m = re.search(rb"<meta[^>]+charset=[\"']?([A-Za-z0-9_.:-]+)", head, re.I)
    if m and (c := _valid_codec(m.group(1).decode("ascii", "ignore"))):
        return c
    m = re.search(rb"<\?xml[^>]+encoding=[\"']([A-Za-z0-9_.:-]+)", head, re.I)
    if m and (c := _valid_codec(m.group(1).decode("ascii", "ignore"))):
        return c
    return "utf-8"


# ---------------------------------------------------------------- text extraction

_BLOCK_TAGS = {
    "p", "div", "br", "hr", "li", "ul", "ol", "tr", "td", "th", "table", "section", "article",
    "header", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "dd", "dt",
    "dl", "title", "body", "html", "nav", "aside", "main", "form", "figure", "caption",
}
_SKIP_TAGS = {"script", "style", "noscript"}


class _TextExtractor(HTMLParser):
    def __init__(self, xml_mode: bool):
        super().__init__(convert_charrefs=True)
        self.xml_mode = xml_mode
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self.skip_depth += 1
        elif not self.xml_mode and tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if not self.xml_mode and tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS:
            self.skip_depth = max(0, self.skip_depth - 1)
        elif self.xml_mode or tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip_depth:
            self.parts.append(data)


def normalise_whitespace(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t\f\v ]+", " ", line).strip() for line in text.split("\n")]
    out = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", out).strip() + "\n"


_XML_DROP = re.compile(r"<!--.*?-->|<\?.*?\?>|<!DOCTYPE[^>]*>", re.S | re.I)
_XML_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)


def _xml_to_text(decoded: str) -> str:
    # XML has no raw-text elements, so a plain tag stripper is correct here; html.parser is not
    # (it treats <title> and <textarea> contents as text, and USLM wraps a whole title in <title>).
    import html as html_mod
    text = _XML_DROP.sub("", decoded)
    text = _XML_CDATA.sub(lambda m: m.group(1).replace("<", "&lt;").replace(">", "&gt;"), text)
    text = re.sub(r"</[^>]+>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return html_mod.unescape(text)


def extract_text(decoded: str, fmt: str) -> str:
    if fmt == "xml":
        return normalise_whitespace(_xml_to_text(decoded))
    if fmt == "html":
        parser = _TextExtractor(xml_mode=(fmt == "xml"))
        parser.feed(decoded)
        parser.close()
        decoded = "".join(parser.parts)
    return normalise_whitespace(decoded)


# ---------------------------------------------------------------- archives and PDFs

def _decode_and_extract(body: bytes, content_type: str, fmt: str) -> str:
    charset = pick_charset(content_type, body)
    return extract_text(body.decode(charset, errors="replace"), fmt)


def extract_zip(body: bytes, policy: "Policy", started: float) -> tuple[str, list[str]]:
    """Extract text from the HTML, XML and text members of a zip archive (no nesting)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(body))
    except zipfile.BadZipFile as e:
        raise FetchError("bad_archive", f"Not a readable zip archive: {e}")
    infos = [i for i in zf.infolist() if not i.is_dir()]
    if len(infos) > policy.max_zip_members:
        raise FetchError("too_many_members", f"Archive has {len(infos)} files; the limit is {policy.max_zip_members}")
    members = [i for i in infos if i.filename.lower().endswith(TEXT_MEMBER_EXTENSIONS)
               and ".." not in i.filename]
    if not members:
        raise FetchError("binary_format", "The archive contains no HTML, XML or text files",
                         detected="zip", hint="fetch an HTML, XML or plain-text version instead")
    if sum(i.file_size for i in members) > policy.max_bytes:
        raise FetchError("too_large", f"Archive text members exceed {policy.max_bytes} bytes uncompressed")
    parts, names, total = [], [], 0
    for info in sorted(members, key=lambda i: i.filename):
        if time.monotonic() - started > policy.deadline:
            raise FetchError("deadline", f"Download took longer than {policy.deadline:g} s")
        data = bytearray()
        with zf.open(info) as fh:
            while chunk := fh.read(CHUNK):
                data.extend(chunk)
                total += len(chunk)
                if total > policy.max_bytes:  # declared sizes can lie
                    raise FetchError("too_large", f"Archive text exceeds {policy.max_bytes} bytes uncompressed")
        data = bytes(data)
        fmt = detect_format("", data)
        if fmt in BINARY_FORMATS or fmt in ("pdf", "zip"):
            continue
        parts.append(f"===== {info.filename} =====\n" + _decode_and_extract(data, "", fmt))
        names.append(info.filename)
    if not parts:
        raise FetchError("binary_format", "The archive contains no readable text files", detected="zip",
                         hint="fetch an HTML, XML or plain-text version instead")
    return normalise_whitespace("\n\n".join(parts)), names


def extract_pdf(body: bytes, policy: "Policy", started: float) -> tuple[str, int]:
    """Extract the text layer of a PDF with pypdf. Scanned PDFs with no text layer are refused."""
    try:
        import logging
        from pypdf import PdfReader
        logging.getLogger("pypdf").setLevel(logging.ERROR)  # font-encoding warnings are noise here
    except ImportError:
        raise FetchError("binary_format", "PDF support is not installed", detected="pdf",
                         hint="fetch an HTML, XML or plain-text version of this document instead")
    try:
        reader = PdfReader(io.BytesIO(body))
        pages = []
        for page in reader.pages:
            if time.monotonic() - started > policy.deadline:
                raise FetchError("deadline", f"PDF text extraction took longer than {policy.deadline:g} s")
            pages.append(page.extract_text() or "")
    except FetchError:
        raise
    except Exception as e:
        raise FetchError("bad_pdf", f"Could not read the PDF: {type(e).__name__}: {e}")
    text = normalise_whitespace("\n\n".join(pages))
    if len(text.split()) < 20:
        raise FetchError("pdf_no_text", "The PDF has no usable text layer (it may be scanned)",
                         detected="pdf", hint="fetch an HTML, XML or plain-text version of this document instead")
    return text, len(pages)


# ---------------------------------------------------------------- fetching

def _read_body(resp, conn, policy: Policy, started: float) -> tuple[bytes, int]:
    encoding = (resp.getheader("Content-Encoding") or "identity").strip().lower()
    if encoding not in ("identity", "gzip", "x-gzip", "deflate", ""):
        raise FetchError("unsupported_encoding", f"Content-Encoding {encoding!r} is not supported")
    decomp = None
    if encoding in ("gzip", "x-gzip"):
        decomp = zlib.decompressobj(16 + zlib.MAX_WBITS)
    elif encoding == "deflate":
        decomp = zlib.decompressobj()

    wire = 0
    out = bytearray()

    def add_decoded(data: bytes):
        while data or (decomp and decomp.unconsumed_tail):
            room = policy.max_bytes - len(out) + 1
            if decomp is None:
                out.extend(data)
                data = b""
            else:
                chunk = decomp.decompress(data or decomp.unconsumed_tail, room)
                data = b""
                out.extend(chunk)
            if len(out) > policy.max_bytes:
                raise FetchError("too_large", f"Decoded body exceeds {policy.max_bytes} bytes")

    while True:
        left = policy.deadline - (time.monotonic() - started)
        if left <= 0:
            raise FetchError("deadline", f"Download took longer than {policy.deadline:g} s")
        if conn.sock is not None:
            conn.sock.settimeout(max(0.05, min(policy.socket_timeout, left)))
        try:
            data = resp.read1(CHUNK)
        except (socket.timeout, TimeoutError):
            if time.monotonic() - started >= policy.deadline:
                raise FetchError("deadline", f"Download took longer than {policy.deadline:g} s")
            raise FetchError("timeout", f"No data for {policy.socket_timeout:g} s")
        if not data:
            break
        wire += len(data)
        if wire > policy.max_bytes:
            raise FetchError("too_large", f"Body exceeds {policy.max_bytes} bytes on the wire")
        add_decoded(data)
    if decomp is not None:
        out.extend(decomp.flush())
        if len(out) > policy.max_bytes:
            raise FetchError("too_large", f"Decoded body exceeds {policy.max_bytes} bytes")
    return bytes(out), wire


def fetch(url: str, policy: Policy | None = None) -> dict:
    """Fetch url under policy. Returns a dict with raw bytes and extracted text, or raises FetchError."""
    policy = policy or Policy()
    started = time.monotonic()
    current = url
    for _hop in range(policy.max_redirects + 1):
        parts = urlsplit(current)
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https"):
            raise FetchError("bad_scheme", f"Only http and https URLs are allowed, got {scheme or 'none'!r}")
        host = parts.hostname
        if not host:
            raise FetchError("bad_url", "URL has no host")
        try:
            port = parts.port or (443 if scheme == "https" else 80)
        except ValueError:
            raise FetchError("bad_url", "Invalid port")
        try:
            ips = policy.resolver(host, port)
        except (socket.gaierror, OSError) as e:
            raise FetchError("dns_error", f"Could not resolve {host}: {e}")
        if not ips:
            raise FetchError("dns_error", f"No addresses for {host}")
        for ip in ips:
            if not policy.allow_ip(ip):
                raise FetchError("blocked_address", f"{host} resolves to a non-public address; refused")

        timeout = max(0.05, min(policy.socket_timeout, policy.deadline - (time.monotonic() - started)))
        if scheme == "https":
            conn = _PinnedHTTPSConnection(host, ips[0], port, timeout, policy.ssl_context)
        else:
            conn = _PinnedHTTPConnection(host, ips[0], port, timeout)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        try:
            conn.request("GET", path, headers={
                "User-Agent": policy.user_agent,
                "Accept-Encoding": "gzip, identity",
                "Accept": "text/html, application/xhtml+xml, application/xml, text/plain, */*;q=0.5",
            })
            resp = conn.getresponse()
            if resp.status in (301, 302, 303, 307, 308):
                location = resp.getheader("Location")
                conn.close()
                if not location:
                    raise FetchError("bad_redirect", f"HTTP {resp.status} without Location")
                current = urljoin(current, location)
                continue
            if resp.status >= 400:
                conn.close()
                raise FetchError("http_error", f"HTTP {resp.status} {resp.reason}", status=resp.status)
            content_type = resp.getheader("Content-Type") or ""
            body, wire = _read_body(resp, conn, policy, started)
        except FetchError:
            conn.close()
            raise
        except ssl.SSLError as e:
            conn.close()
            raise FetchError("tls_error", str(e))
        except (OSError, http.client.HTTPException) as e:
            conn.close()
            if time.monotonic() - started >= policy.deadline:
                raise FetchError("deadline", f"Download took longer than {policy.deadline:g} s")
            raise FetchError("network_error", f"{type(e).__name__}: {e}")
        conn.close()

        fmt = detect_format(content_type, body)
        if fmt in BINARY_FORMATS:
            raise FetchError("binary_format", "The document is a binary file and was not kept",
                             detected=fmt,
                             hint="fetch an HTML, XML, PDF or plain-text version of this document instead")
        result = {
            "final_url": current,
            "content_type": content_type,
            "format": fmt,
            "wire_bytes": wire,
            "decoded_bytes": len(body),
            "raw": body,
        }
        if fmt == "zip":
            result["text"], result["archive_members"] = extract_zip(body, policy, started)
        elif fmt == "pdf":
            result["text"], result["pdf_pages"] = extract_pdf(body, policy, started)
        else:
            result["charset"] = pick_charset(content_type, body)
            result["text"] = _decode_and_extract(body, content_type, fmt)
        return result
    raise FetchError("too_many_redirects", f"More than {policy.max_redirects} redirects")
