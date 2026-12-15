import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

import tools  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "sample_act.txt"


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ctx = tools.ToolContext(Path(self.tmp.name) / "downloads")
        self.doc = self.ctx.register_text(FIXTURE.read_text(encoding="utf-8"), "sample")

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, name, **args):
        return json.loads(tools.dispatch(self.ctx, name, json.dumps(args)))

    def test_schemas_strict(self):
        for s in tools.SCHEMAS:
            with self.subTest(tool=s["name"]):
                params = s["parameters"]
                self.assertTrue(s["strict"])
                self.assertFalse(params["additionalProperties"])
                self.assertEqual(set(params["required"]), set(params["properties"]))
                for prop in params["properties"].values():
                    self.assertNotIn("minimum", prop)
                    self.assertNotIn("maximum", prop)
                    self.assertTrue(prop["description"])
        search = next(s for s in tools.SCHEMAS if s["name"] == "search_document")
        self.assertIn("1 to 50", search["parameters"]["properties"]["max_matches"]["description"])

    def test_measure_range_sorted(self):
        r = self.call("measure_document", file_id=self.doc)
        self.assertEqual(r["token_range"], sorted(r["token_range"]))
        self.assertGreater(r["words"], 10)

    def test_search_offsets_roundtrip_and_case(self):
        r = self.call("search_document", file_id=self.doc, pattern="notwithstanding", case_insensitive=True,
                      max_matches=10, context_chars=20)
        self.assertEqual(r["total_matches"], 2)
        for s in r["snippets"]:
            got = self.call("read_document", file_id=self.doc, offset=s["start"], length=s["end"] - s["start"])
            self.assertEqual(got["text"], s["match"])
        r2 = self.call("search_document", file_id=self.doc, pattern="notwithstanding", case_insensitive=False,
                       max_matches=10, context_chars=20)
        self.assertEqual(r2["total_matches"], 0)

    def test_regex_timeout(self):
        ctx = tools.ToolContext(Path(self.tmp.name) / "d2", regex_timeout=2.0)
        doc = ctx.register_text("a" * 40 + "b", "evil")
        t = time.monotonic()
        r = json.loads(tools.dispatch(ctx, "search_document", json.dumps(
            {"file_id": doc, "pattern": "(a+)+$", "case_insensitive": False, "max_matches": 1,
             "context_chars": 0})))
        self.assertEqual(r["error"], "regex_timeout")
        self.assertLess(time.monotonic() - t, 8)

    def test_pattern_too_long_and_invalid(self):
        r = self.call("search_document", file_id=self.doc, pattern="a" * 501, case_insensitive=False,
                      max_matches=1, context_chars=0)
        self.assertEqual(r["error"], "pattern_too_long")
        r = self.call("search_document", file_id=self.doc, pattern="(", case_insensitive=False,
                      max_matches=1, context_chars=0)
        self.assertEqual(r["error"], "bad_pattern")

    def test_clamping(self):
        r = self.call("search_document", file_id=self.doc, pattern="SEC", case_insensitive=False,
                      max_matches=500, context_chars=5000)
        self.assertEqual(r["clamped"]["max_matches"]["used"], 50)
        self.assertEqual(r["clamped"]["context_chars"]["used"], 1000)
        r = self.call("read_document", file_id=self.doc, offset=0, length=99999)
        self.assertEqual(r["clamped"]["length"]["used"], 20000)

    def test_read_past_end(self):
        r = self.call("read_document", file_id=self.doc, offset=10**9, length=10)
        self.assertEqual(r["text"], "")
        self.assertIn("total_chars", r)
        self.assertNotIn("error", r)

    def test_bad_file_ids(self):
        for fid in ("../x", "/etc/passwd", "doc_99", "doc_1/../x"):
            with self.subTest(fid=fid):
                r = self.call("measure_document", file_id=fid)
                self.assertEqual(r["error"], "unknown_file_id")

    def test_errors_are_json(self):
        self.assertEqual(json.loads(tools.dispatch(self.ctx, "nope", "{}"))["error"], "unknown_tool")
        self.assertEqual(json.loads(tools.dispatch(self.ctx, "read_document", "{bad"))["error"], "bad_arguments")
        self.assertEqual(json.loads(tools.dispatch(self.ctx, "read_document", '{"x": 1}'))["error"],
                         "bad_arguments")

    def test_fetch_refusal_is_tool_error(self):
        r = self.call("fetch_url", url="http://127.0.0.1/")
        self.assertEqual(r["error"], "blocked_address")

    def test_truncation(self):
        out = tools.truncate("x" * 30_050)
        self.assertTrue(out.endswith("...[truncated 50 chars]"))
        self.assertEqual(len(out), 30_000 + len("...[truncated 50 chars]"))
        big = self.ctx.register_text("y" * 50_000, "big")
        raw = tools.dispatch(self.ctx, "read_document", json.dumps({"file_id": big, "offset": 0, "length": 20000}))
        self.assertLessEqual(len(raw), 30_100)


if __name__ == "__main__":
    unittest.main()
