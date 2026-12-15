import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

import fake_model as fm  # noqa: E402
import run_candidates as rc  # noqa: E402
import tools  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "sample_act.txt"
MEASURE = {"file_id": "doc_1"}


class LoopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self.tmp.name) / "run"
        self.run_dir.mkdir()
        self.ctx = tools.ToolContext(self.run_dir / "downloads")
        self.ctx.register_text(FIXTURE.read_text(encoding="utf-8"), "sample")
        self.sleeps = []

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, script, **kw):
        client = fm.FakeClient(script)
        meta = rc.run(client, "prompt", self.run_dir, self.ctx, sleep=self.sleeps.append, **kw)
        return client, meta

    def test_normal_run_and_parallel_calls(self):
        client, meta = self.go([
            fm.response(fm.web_search("q"), fm.fn_call("measure_document", MEASURE, "a"),
                        fm.fn_call("read_document", {"file_id": "doc_1", "offset": 0, "length": 10}, "b")),
            fm.response(fm.message("done")),
        ])
        self.assertEqual(meta["status"], "completed")
        self.assertEqual((self.run_dir / "final.md").read_text(), "done")
        second = client.requests[1]
        self.assertEqual({i["call_id"] for i in second["input"]}, {"a", "b"})
        self.assertEqual(meta["web_search_calls"], 1)
        self.assertEqual(meta["rounds"], 2)
        self.assertTrue((self.run_dir / "meta.json").exists())

    def test_max_rounds_cap(self):
        script = [fm.response(fm.fn_call("measure_document", MEASURE, f"c{i}")) for i in range(2)]
        script.append(fm.response(fm.message("wrapped")))
        client, meta = self.go(script, max_rounds=2)
        self.assertEqual(meta["status"], "capped")
        self.assertEqual(meta["caps_hit"], ["max_rounds"])
        wrap = client.requests[-1]
        self.assertEqual(wrap["tool_choice"], "none")
        self.assertEqual(wrap["input"][-1]["role"], "user")
        self.assertEqual((self.run_dir / "final.md").read_text(), "wrapped")

    def test_tool_cap_midway_through_round(self):
        client, meta = self.go([
            fm.response(fm.fn_call("measure_document", MEASURE, "x1"), fm.fn_call("measure_document", MEASURE, "x2"),
                        fm.fn_call("measure_document", MEASURE, "x3")),
            fm.response(fm.message("final")),
        ], max_tool_calls=2)
        self.assertEqual(meta["status"], "capped")
        wrap = client.requests[-1]
        outs = {i["call_id"]: i["output"] for i in wrap["input"] if i.get("type") == "function_call_output"}
        self.assertEqual(set(outs), {"x1", "x2", "x3"})
        self.assertIn("tool_budget_exhausted", outs["x3"])
        self.assertNotIn("tool_budget_exhausted", outs["x1"])
        self.assertEqual(wrap["tool_choice"], "none")
        self.assertEqual(sum(meta["tool_calls"].values()), 2)

    def test_retry_then_success(self):
        client, meta = self.go([
            fm.FakeAPIError(429, "slow down", {"retry-after": "3"}),
            fm.FakeAPIError(500, "oops"),
            fm.response(fm.message("ok")),
        ])
        self.assertEqual(meta["status"], "completed")
        self.assertEqual(self.sleeps[0], 3.0)
        self.assertEqual(len(self.sleeps), 2)

    def test_400_fails_fast(self):
        client, meta = self.go([fm.FakeAPIError(400, "tools cannot be combined"), fm.response(fm.message("x"))])
        self.assertEqual(meta["status"], "error")
        self.assertEqual(meta["error"]["status"], 400)
        self.assertEqual(self.sleeps, [])
        self.assertEqual(len(client.requests), 1)

    def test_retries_exhausted(self):
        _, meta = self.go([fm.FakeAPIError(503, "down")] * 4)
        self.assertEqual(meta["status"], "error")
        self.assertEqual(len(self.sleeps), 3)

    def test_incomplete_with_calls_not_run(self):
        client, meta = self.go([
            fm.response(fm.fn_call("measure_document", MEASURE, "z"), fm.message("partial"), status="incomplete"),
        ])
        self.assertEqual(meta["status"], "incomplete")
        self.assertEqual(meta["tool_calls"], {})
        self.assertEqual(len(client.requests), 1)
        self.assertEqual((self.run_dir / "final.md").read_text(), "partial")

    def test_failed_status(self):
        _, meta = self.go([fm.response(status="failed")])
        self.assertEqual(meta["status"], "error")

    def test_interrupt_writes_meta(self):
        _, meta = self.go([fm.response(fm.fn_call("measure_document", MEASURE, "k")), KeyboardInterrupt()])
        self.assertEqual(meta["status"], "interrupted")
        saved = json.loads((self.run_dir / "meta.json").read_text())
        self.assertEqual(saved["status"], "interrupted")

    def test_token_sums(self):
        _, meta = self.go([
            fm.response(fm.fn_call("measure_document", MEASURE, "t"),
                        usage={"input_tokens": 1000, "output_tokens": 50}),
            fm.response(fm.message("done"), usage={"input_tokens": 3000, "output_tokens": 70,
                                                    "output_tokens_details": {"reasoning_tokens": 40}}),
        ])
        self.assertEqual(meta["usage_totals"]["input_tokens"], 4000)
        self.assertEqual(meta["usage_totals"]["output_tokens"], 120)
        self.assertEqual(meta["usage_totals"]["reasoning_tokens"], 40)
        self.assertEqual(meta["peak_input_tokens"], 3000)

    def test_run_dirs_unique(self):
        base = Path(self.tmp.name) / "runs"
        dirs = {rc.make_run_dir(base) for _ in range(20)}
        self.assertEqual(len(dirs), 20)

    def test_secret_never_written(self):
        sentinel = "sk-SENTINEL-4f2a9c"
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"SUBQ_API_KEY": sentinel}), \
                mock.patch.object(rc, "ROOT", Path(self.tmp.name)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            (Path(self.tmp.name) / "tests" / "fixtures").mkdir(parents=True)
            (Path(self.tmp.name) / "tests" / "fixtures" / "sample_act.txt").write_text(FIXTURE.read_text())
            (Path(self.tmp.name) / "prompts").mkdir()
            (Path(self.tmp.name) / "prompts" / "candidates.md").write_text("prompt")
            code = rc.main(["--dry-run"])
        self.assertEqual(code, 0)
        self.assertNotIn(sentinel, out.getvalue() + err.getvalue())
        for f in (Path(self.tmp.name) / "runs").rglob("*"):
            if f.is_file():
                self.assertNotIn(sentinel.encode(), f.read_bytes(), f)


if __name__ == "__main__":
    unittest.main()
