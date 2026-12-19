"""Demo mode: the committed demo/ bundle, its read-only routes, and the fresh-clone case.

Run: .venv/bin/python -m unittest tests.test_demo   (standard library only)
"""
from __future__ import annotations

import http.client
import json
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import server  # noqa: E402
import build_demo_bundle as bdb  # noqa: E402
from test_public_docs import HOME_PATH_RE, SECRET_PATTERNS  # noqa: E402

MANIFEST = json.loads((ROOT / "demo" / "manifest.json").read_text(encoding="utf-8"))
ITEMS = MANIFEST["items"]
UNRESOLVED = {(q, d, k) for q, d, k in MANIFEST["unresolved"]}


def _items_flat(groups):
    return [it for g in groups for it in g["items"]]


class DemoBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def req(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, path, body=body, headers={"Host": f"127.0.0.1:{self.port}", **(headers or {})})
        r = conn.getresponse()
        data = r.read()
        conn.close()
        try:
            return r.status, json.loads(data)
        except ValueError:
            return r.status, data


class ListingTest(DemoBase):
    def test_three_items_in_manifest_order(self):
        groups = server.list_runs("demo")
        flat = _items_flat(groups)
        self.assertEqual(len(flat), 3)
        self.assertEqual(len(groups), 2)            # examples 1 and 2 share a run
        self.assertEqual([(i["run"], i["id"]) for i in flat], [(m["run"], m["id"]) for m in ITEMS])
        self.assertTrue(all(i["title"] and i["summary"] for i in flat))

    def test_every_item_has_both_readers_rounds_and_resolved(self):
        for it in ITEMS:
            d = server.item_detail(it["run"], it["model"], it["id"], scope="demo")
            self.assertTrue(d["memo"])
            self.assertEqual(sorted(d["readers"]), ["savant", "sonnet"])
            with_requests = 0
            for r in d["readers"].values():
                self.assertGreaterEqual(len(r["rounds"]), 1)
                for rd in r["rounds"]:
                    if rd["requests"]:
                        with_requests += 1
                        self.assertTrue(rd["resolved"], (it["id"], rd["round"]))
            self.assertGreaterEqual(with_requests, 1, it["id"])
            self.assertTrue(d["doc_title"] and d["doc_chars"])

    def test_demo_available(self):
        self.assertTrue(server.demo_available())
        self.assertTrue(server.environment()["demo_available"])


class RoutesTest(DemoBase):
    def test_get_routes(self):
        it = ITEMS[0]
        self.assertEqual(self.req("GET", "/api/demo/runs")[0], 200)
        self.assertEqual(self.req("GET", "/api/demo/manifest")[0], 200)
        self.assertEqual(self.req("GET", f"/api/demo/item/{it['run']}/{it['model']}/{it['id']}")[0], 200)
        self.assertEqual(self.req("GET", "/api/demo/item/nope/nope/nope")[0], 404)
        self.assertEqual(self.req("GET", "/api/demo/source/not_a_doc/s%2012")[0], 404)
        self.assertEqual(self.req("GET", "/api/demo/other")[0], 404)

    def test_read_only(self):
        called = []
        saved = (server.start_job, server.start_map_job, server.start_send_job)
        boom = lambda *a, **k: called.append(1)  # noqa: E731
        server.start_job = server.start_map_job = server.start_send_job = boom
        try:
            for path in ("/api/demo/runs", "/api/demo/manifest", "/api/demo/item/a/b/c", "/api/demo/source/far/52.204-13"):
                for method in ("POST", "PUT", "PATCH", "DELETE"):
                    status, _ = self.req(method, path, headers={"Content-Type": "application/json"}, body=b"{}")
                    self.assertIn(status, (404, 405, 501), (method, path, status))
        finally:
            server.start_job, server.start_map_job, server.start_send_job = saved
        self.assertEqual(called, [])

    def test_host_and_origin(self):
        self.assertEqual(self.req("GET", "/api/demo/runs", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.req("GET", "/api/demo/runs", headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.req("GET", "/api/runs", headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.req("GET", "/api/demo/runs", headers={"Origin": "http://127.0.0.1:5175"})[0], 200)
        self.assertEqual(self.req("GET", "/api/demo/runs")[0], 200)     # no Origin: same-origin page, curl


class CitationParityTest(DemoBase):
    def test_regexes_are_verbatim_ports(self):
        lib = ROOT / "app" / "web" / "src" / "lib"
        tsx = "".join((lib / f).read_text(encoding="utf-8") for f in ("refKeys.ts", "citations.tsx"))
        flat = re.sub(r"\s+", "", tsx)
        for name, pat in (("BRACKET_REF", bdb.BRACKET_REF), ("BARE_CORPS_REF", bdb.BARE_CORPS_REF),
                          ("BARE_FAR_REF", bdb.BARE_FAR_REF)):
            m = re.search(rf"const{name}=/(.*?)/g;", flat)
            self.assertIsNotNone(m, name)
            self.assertEqual(m.group(1), re.sub(r"\s+", "", pat.pattern), name)

    def test_normalize(self):
        for raw, want in (("ss 254SA(1)", "s 254SA"), ("s 12A, x", "s 12A"), ("52.204-13(d)(1)", "52.204-13"),
                          ("EE:212", "EE:212"), ("A:736(a)", "A:736"), ("not a ref", "not a ref")):
            self.assertEqual(server.normalize_ref_key(raw), want, raw)

    def test_suffix_and_ss_forms_resolve_alike(self):
        a = self.req("GET", "/api/demo/source/corporations_act/s%20254WA")
        b = self.req("GET", "/api/demo/source/corporations_act/s%20254WA~2")
        c = self.req("GET", "/api/demo/source/corporations_act/ss%20254WA")
        self.assertEqual(a[0], 200)
        self.assertEqual(a, b)
        self.assertEqual(a, c)


class FreshCloneTest(DemoBase):
    """No documents/.extracted and no runs/: the demo and /api/env must still work."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = (server.RUNS, server.rb.bi.EXTRACT_DIR, dict(server._docs), dict(server._meta_cache))
        server.RUNS = Path(self.tmp.name) / "runs"
        server.rb.bi.EXTRACT_DIR = Path(self.tmp.name) / "extracted"
        server._docs.clear()
        server._meta_cache.clear()

    def tearDown(self):
        server.RUNS, server.rb.bi.EXTRACT_DIR = self.saved[:2]
        server._docs.clear(), server._docs.update(self.saved[2])
        server._meta_cache.clear(), server._meta_cache.update(self.saved[3])
        self.tmp.cleanup()

    def test_env_and_demo_without_documents(self):
        status, env = self.req("GET", "/api/env")
        self.assertEqual(status, 200)
        self.assertTrue(env["demo_available"])
        self.assertEqual(self.req("GET", "/api/runs"), (200, []))
        self.assertEqual(self.req("GET", "/api/source/far/52.204-13")[0], 404)   # not a 500
        for it in ITEMS:
            self.assertEqual(self.req("GET", f"/api/demo/item/{it['run']}/{it['model']}/{it['id']}")[0], 200)

    def test_every_citation_in_the_demo_opens(self):
        questions = server.all_questions()
        for it in ITEMS:
            doc = questions[it["id"]]["doc"]
            d = server.item_detail(it["run"], it["model"], it["id"], scope="demo")
            texts = [d["memo"]] + [r["markdown"] for r in d["readers"].values()]
            for r in d["readers"].values():
                for rd in r["rounds"]:
                    texts.append(rd["reply"])
                    texts += rd["requests"]
                    for e in rd["resolved"]:
                        texts += e["resolved"] + e["searched"]
            keys = set()
            for t in texts:
                keys |= bdb.refs_in(t, doc)
            for e in (e for r in d["readers"].values() for rd in r["rounds"] for e in rd["resolved"]):
                keys |= {server.normalize_ref_key(g.split("~")[0]) for g in e["resolved"] + e["searched"]}
            self.assertTrue(keys)
            for key in keys:
                status, _ = self.req("GET", f"/api/demo/source/{doc}/{key.replace(' ', '%20')}")
                if (it["id"], doc, key) in UNRESOLVED:
                    self.assertEqual(status, 404, key)
                else:
                    self.assertEqual(status, 200, (it["id"], key))


class MetaCacheTest(DemoBase):
    def test_each_map_file_parsed_once(self):
        server._meta_cache.clear()
        opened = []
        real = server._read_json
        server._read_json = lambda p: (opened.append(Path(p).name), real(p))[1]
        try:
            for _ in range(3):
                server.environment()
                server.item_detail(ITEMS[0]["run"], ITEMS[0]["model"], ITEMS[0]["id"], scope="demo")
        finally:
            server._read_json = real
        self.assertEqual(len([n for n in opened if n.endswith(".index-thes.json")]), 0)   # env needs titles only
        titles = [n for n in opened if n in {f"{d}.json" for d in server.DOC_IDS}]
        self.assertEqual(len(titles), len(set(titles)))
        self.assertEqual(len(titles), len(server.DOC_IDS))

    def test_index_parsed_once_across_calls(self):
        server._meta_cache.clear()
        opened = []
        real = server._read_json
        server._read_json = lambda p: (opened.append(Path(p).name), real(p))[1]
        try:
            for _ in range(3):
                server._doc_field("far", "chars")
        finally:
            server._read_json = real
        self.assertEqual(opened, ["far.index-thes.json"])

    def test_chars_match_text_when_extracted_text_exists(self):
        for d in server.DOC_IDS:
            p = server.rb.bi.EXTRACT_DIR / f"{d}.txt"
            if not p.is_file():
                self.skipTest("documents/.extracted is not present")
            self.assertEqual(server._doc_field(d, "chars"), len(p.read_text(encoding="utf-8")))


class WorkspaceUnchangedTest(DemoBase):
    def test_runs_without_runs_dir(self):
        saved = server.RUNS
        server.RUNS = Path(tempfile.gettempdir()) / "does-not-exist-runs"
        try:
            self.assertEqual(server.list_runs(), [])
        finally:
            server.RUNS = saved

    def test_workspace_listing_ignores_demo(self):
        flat = _items_flat(server.list_runs())
        self.assertFalse(any("title" in i for i in flat))


class BundleIntegrityTest(unittest.TestCase):
    def test_memos_equal_the_committed_examples(self):
        for m in ITEMS:
            memo = ROOT / "demo" / "runs" / m["run"] / m["model"] / m["id"] / "memo.md"
            ex = ROOT / "results" / "examples" / m["example"] / "memo.md"
            self.assertEqual(memo.read_bytes(), ex.read_bytes(), m["id"])
            src = ROOT / "runs" / m["source_runs"][0] / m["model"] / m["id"] / "memo.md"
            if src.is_file():
                self.assertEqual(memo.read_bytes(), src.read_bytes(), m["id"])

    def test_no_demo_file_is_git_ignored(self):
        """.gitignore has `runs/`, which would also hide demo/runs/: a fresh clone would then lack the bundle."""
        import subprocess
        try:
            inside = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=ROOT,
                                    capture_output=True, text=True, check=True).stdout.strip() == "true"
        except (OSError, subprocess.CalledProcessError):
            inside = False
        if not inside:
            self.skipTest("not inside a git work-tree")
        files = [p.relative_to(ROOT).as_posix() for p in (ROOT / "demo").rglob("*") if p.is_file()]
        ignored = subprocess.run(["git", "check-ignore", "--stdin"], cwd=ROOT, input="\n".join(files),
                                 capture_output=True, text=True).stdout.split()
        self.assertEqual(ignored, [])

    def test_hygiene(self):
        files = [p for p in (ROOT / "demo").rglob("*") if p.is_file()]
        self.assertTrue(files)
        for p in files:
            self.assertNotIn("matters", p.relative_to(ROOT / "demo").parts)
            text = p.read_text(encoding="utf-8")
            self.assertIsNone(HOME_PATH_RE.search(text), p)
            for name, pat in SECRET_PATTERNS:
                self.assertIsNone(pat.search(text), (p, name))
            self.assertNotIn("reused_from", text)


if __name__ == "__main__":
    unittest.main()
