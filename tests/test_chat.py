"""The local-only research chat: follow-up routing, the chat's files, and its HTTP routes.

Uses the committed FAR text and index with a fake local model behind the real run_branches.Model, so no
Ollama is needed. Run: .venv/bin/python -m unittest tests.test_chat
"""
from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "harness"))

import chat  # noqa: E402
import memo_pipeline as mp  # noqa: E402
import run_branches as rb  # noqa: E402
import server  # noqa: E402

HAVE_FAR = (rb.bi.EXTRACT_DIR / "far.txt").is_file()


def fake_chat_fn(host, payload, timeout=0):
    """A local model that marks every unit relevant and quotes its first words."""
    user = payload["messages"][-1]["content"]
    body = user.split("\n\n", 1)[-1]
    words = " ".join(body.split()[:8])
    reply = {"relevant": "yes", "findings": [{"quote": words, "label": "topic"}], "pointers": [],
             "items": [], "sections": [], "keywords": []}
    return {"message": {"content": json.dumps(reply)}, "prompt_eval_count": 10, "eval_count": 5}


def fake_model():
    return rb.Model("fake:1b", "http://127.0.0.1:1", 65536, chat_fn=fake_chat_fn)


_doc = None


def far():
    global _doc
    if _doc is None:
        _doc = server.get_doc("far")
    return _doc


@unittest.skipUnless(HAVE_FAR, "needs documents/.extracted/far.txt (committed)")
class Classify(unittest.TestCase):
    def test_named_reference_is_fetch(self):
        self.assertEqual(chat.classify(far(), "52.204-25"), ("fetch", ["52.204-25"]))

    def test_subsection_reference_keeps_the_paragraph(self):
        kind, req = chat.classify(far(), "Show me 52.204-25(d)")
        self.assertEqual((kind, req), ("fetch", ["Show me 52.204-25(d)"]))

    def test_quoted_term_keeps_its_quotes(self):
        kind, req = chat.classify(far(), 'What does "commercial product" mean?')
        self.assertEqual(kind, "fetch")
        self.assertIn('"commercial product"', req[0])

    def test_scoped_search_keeps_its_scope(self):
        kind, req = chat.classify(far(), 'search "business days" in Part 52')
        self.assertEqual(req, ['search "business days" in Part 52'])

    def test_mixed_message_sends_only_the_gated_lines_verbatim(self):
        msg = "Thanks, that helps.\n52.204-25(d)\nAlso, is there anything else I should know?\n" \
              '"business days" in Part 52'
        self.assertEqual(chat.classify(far(), msg),
                         ("fetch", ["52.204-25(d)", '"business days" in Part 52']))

    def test_more_than_ten_lines_are_capped(self):
        msg = "\n".join(f"52.204-{n}" for n in range(1, 16))
        kind, req = chat.classify(far(), msg)
        self.assertEqual(len(req), chat.MAX_REQUEST_LINES)

    def test_plain_sentence_is_research_even_though_search_matches_it(self):
        sentence = "What happens if the contractor delivers the goods late?"
        self.assertTrue(mp.resolve_pointer(far(), sentence, None))       # the fallback would fetch...
        self.assertEqual(chat.classify(far(), sentence), ("research", None))   # ...the gate does not


@unittest.skipUnless(HAVE_FAR, "needs documents/.extracted/far.txt (committed)")
class Conversation(unittest.TestCase):
    """build -> state.json -> load -> supplement(), end to end with the fake model."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name) / "20990101T000000Z-chat" / "fake_1b" / "live-test"
        cls.memo = chat.start(fake_model(), far(), "far",
                              "How many business days does a contractor have to report a cyber incident?",
                              cls.folder, "live-test", "fake:1b")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_01_files_and_state_shape(self):
        q = json.loads((self.folder / "question.json").read_text())
        self.assertEqual((q["doc"], q["model"], q["set"]), ("far", "fake:1b", "live"))
        st = chat.load_state(self.folder)
        self.assertEqual(st["version"], chat.STATE_VERSION)
        self.assertEqual(st["sections"][0]["kind"], "memo")
        self.assertTrue(st["forms"])
        self.assertTrue(all("node" in f and "text" not in f for f in st["forms"]))
        self.assertEqual(st["done"], sorted({f["node"] for f in st["forms"]}))
        self.assertEqual(chat.first_memo(self.folder, st), self.memo)

    def test_02_fetch_follow_up_resolves_the_subsection(self):
        entry = chat.followup(fake_model(), far(), self.folder, "52.204-25(d)")
        self.assertEqual((entry["kind"], entry["requests"], entry["chars_sent"]), ("fetch", ["52.204-25(d)"], 0))
        self.assertIn("## Follow-up 1:", entry["section_md"])
        self.assertIn("(#src=52.204-25&lines=", entry["section_md"])
        self.assertIn("(d)", entry["section_md"])

    def test_03_quoted_term_fetch(self):
        entry = chat.followup(fake_model(), far(), self.folder, 'search "business day" in 2.101')
        self.assertEqual(entry["kind"], "fetch")
        self.assertNotIn("Nothing in the document matches", entry["section_md"])

    def test_04_research_follow_up_and_merged_state(self):
        before = chat.load_state(self.folder)
        entry = chat.followup(fake_model(), far(), self.folder,
                              "Which contracting officer approvals are required before award?")
        self.assertEqual(entry["kind"], "research")
        self.assertTrue(entry["section_md"].startswith("## Follow-up 3:"))
        self.assertNotIn("\n# Research memo", entry["section_md"])       # the title was dropped
        st = chat.load_state(self.folder)
        self.assertEqual([s["kind"] for s in st["sections"]], ["memo", "fetch", "fetch", "research"])
        keys = [(f["node"], f.get("part", 0)) for f in st["forms"]]
        self.assertEqual(len(keys), len(set(keys)))                       # one form per (node, part)
        self.assertGreaterEqual(len(st["forms"]), len(before["forms"]))

    def test_05_followups_file_and_memo(self):
        lines = chat.read_followups(self.folder)
        self.assertEqual([e["n"] for e in lines], [1, 2, 3])
        for e in lines:
            self.assertEqual(set(e), {"n", "message", "kind", "requests", "section_md", "created", "chars_sent"})
        memo = (self.folder / "memo.md").read_text()
        self.assertTrue(memo.startswith(self.memo))
        self.assertEqual(memo.count("## Follow-up "), 3)

    def test_06_empty_message_is_refused(self):
        with self.assertRaises(ValueError):
            chat.followup(fake_model(), far(), self.folder, "   ")


class Routes(unittest.TestCase):
    """The HTTP side: no readers, follow-up guards, setup routes."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.runs = Path(cls.tmp.name) / "runs"
        cls.env = Path(cls.tmp.name) / ".env"
        cls.patches = [mock.patch.object(server, "RUNS", cls.runs),
                       mock.patch.object(server.config, "ENV_PATH", cls.env)]
        for p in cls.patches:
            p.start()
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        # A finished chat on disk, written by the real code with the fake model.
        cls.folder = cls.runs / "20990101T000000Z-chat" / "fake_1b" / "live-abc"
        if HAVE_FAR:
            chat.start(fake_model(), far(), "far", "What is a business day?", cls.folder, "live-abc", "fake:1b")
        cls.archived = cls.runs / "20990101T000000Z-memo-dialogue" / "fake_1b" / "live-old"
        cls.archived.mkdir(parents=True)
        (cls.archived / "memo.md").write_text("# memo")
        (cls.archived / "state.json").write_text("{}")

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        for p in cls.patches:
            p.stop()
        cls.tmp.cleanup()

    def req(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        data = json.dumps(body).encode() if isinstance(body, dict) else body
        h = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        if data is not None:
            h.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        try:
            return r.status, json.loads(raw)
        except ValueError:
            return r.status, raw

    def test_ask_needs_no_reader(self):
        with mock.patch.object(server, "start_job", return_value="job1") as sj:
            status, data = self.req("POST", "/api/ask", {"doc": "far", "question": "Q?", "model": "qwen3.5:4b"})
        self.assertEqual((status, data), (202, {"job": "job1"}))
        sj.assert_called_once_with("far", "Q?", "qwen3.5:4b")

    def test_ask_without_model_uses_the_default(self):
        with mock.patch.object(server, "start_job", return_value="j") as sj, \
                mock.patch.object(server.config, "local_model", return_value="qwen3.5:9b"):
            self.req("POST", "/api/ask", {"doc": "far", "question": "Q?"})
        self.assertEqual(sj.call_args.args[2], "qwen3.5:9b")

    def test_ask_rejects_oversized_body_and_foreign_origin(self):
        big = b'{"doc":"far","question":"' + b"x" * (server.MAX_JSON_BYTES + 10) + b'"}'
        self.assertEqual(self.req("POST", "/api/ask", big)[0], 413)
        status, _ = self.req("POST", "/api/ask", {"doc": "far", "question": "Q"},
                             headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)

    @unittest.skipUnless(HAVE_FAR, "needs the committed FAR text")
    def test_chat_listed_and_detailed_with_zero_sent(self):
        flat = [it for g in server.list_runs() for it in g["items"]]
        mine = [it for it in flat if it["id"] == "live-abc"]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["readers"], [])
        d = server.item_detail("20990101T000000Z-chat", "fake_1b", "live-abc")
        self.assertEqual((d["kind"], d["sent_total"], d["followups"], d["active_job"]), ("chat", 0, [], None))
        self.assertTrue(d["memo"].startswith("# Research memo"))

    @unittest.skipUnless(HAVE_FAR, "needs the committed FAR text")
    def test_active_job_found_through_a_symlinked_runs_folder(self):
        # macOS temp folders (/var -> /private/var) and symlinked home folders: the running follow-up is
        # recorded under the resolved path, and the item must find it from the unresolved one.
        link = Path(self.tmp.name) / "runs-link"
        link.symlink_to(self.runs, target_is_directory=True)
        try:
            with mock.patch.object(server, "RUNS", link):
                key = str(server.chat_folder("20990101T000000Z-chat", "fake_1b", "live-abc"))
                server._chat_active[key] = "job-x"
                try:
                    d = server.item_detail("20990101T000000Z-chat", "fake_1b", "live-abc")
                finally:
                    server._chat_active.pop(key, None)
            self.assertEqual(d["active_job"], "job-x")
        finally:
            link.unlink()

    @unittest.skipUnless(HAVE_FAR, "needs the committed FAR text")
    def test_followup_route_and_busy_409(self):
        gate = threading.Event()
        real = chat.followup

        def slow(*a, **k):
            gate.wait(10)
            return real(*a, **k)

        path = "/api/chat/20990101T000000Z-chat/fake_1b/live-abc/followup"
        with mock.patch.object(server.chat, "followup", slow), \
                mock.patch.object(server, "_local_model", lambda name: fake_model()):
            s1, d1 = self.req("POST", path, {"message": "52.204-25(d)"})
            self.assertEqual(s1, 202)
            s2, d2 = self.req("POST", path, {"message": "52.204-21"})
            self.assertEqual((s2, d2.get("job")), (409, d1["job"]), server._jobs[d1["job"]]["history"])
            detail = server.item_detail("20990101T000000Z-chat", "fake_1b", "live-abc")
            self.assertEqual(detail["active_job"], d1["job"])
            gate.set()
            for _ in range(200):
                if server._jobs[d1["job"]]["done"]:
                    break
                time.sleep(0.05)
        kinds = [e["kind"] for e in server._jobs[d1["job"]]["history"]]
        self.assertIn("followup", kinds, server._jobs[d1["job"]]["history"])
        self.assertIsNone(server.item_detail("20990101T000000Z-chat", "fake_1b", "live-abc")["active_job"])

    def test_followup_guards(self):
        cases = [("/api/chat/20990101T000000Z-chat/fake_1b/nope/followup", 404),
                 ("/api/chat/20990101T000000Z-memo-dialogue/fake_1b/live-old/followup", 403),
                 ("/api/chat/20261215T173223Z-memo-dialogue/qwen3.5_4b/X-opus-override/followup", 403),
                 ("/api/chat/..%2F..%2Fdemo/fake_1b/x/followup", 400)]
        for path, want in cases:
            with self.subTest(path=path):
                self.assertEqual(self.req("POST", path, {"message": "52.204-25"})[0], want)

    @unittest.skipUnless(HAVE_FAR, "needs the committed FAR text")
    def test_followup_empty_message_is_400(self):
        path = "/api/chat/20990101T000000Z-chat/fake_1b/live-abc/followup"
        self.assertEqual(self.req("POST", path, {"message": "  "})[0], 400)

    def test_pull_allowlist_and_one_at_a_time(self):
        self.assertEqual(self.req("POST", "/api/setup/pull", {"model": "llama3:70b"})[0], 400)
        gate = threading.Event()

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                gate.wait(10)
                yield b'{"status":"pulling manifest"}\n'
                yield b'{"status":"downloading","total":100,"completed":50}\n'
                yield b'{"status":"success"}\n'

        def opener(req, timeout=0):
            return Stream()

        real = server.start_pull
        with mock.patch.object(server, "start_pull", lambda m: real(m, opener=opener)):
            s1, d1 = self.req("POST", "/api/setup/pull", {"model": "qwen3.5:4b"})
            self.assertEqual(s1, 202)
            self.assertEqual(server.environment()["active_pull_job"], d1["job"])
            s2, d2 = self.req("POST", "/api/setup/pull", {"model": "qwen3.5:9b"})
            self.assertEqual((s2, d2.get("job")), (409, d1["job"]))
            gate.set()
            for _ in range(200):
                if server._jobs[d1["job"]]["done"]:
                    break
                time.sleep(0.05)
        kinds = [e["kind"] for e in server._jobs[d1["job"]]["history"]]
        self.assertEqual(kinds[-1], "done")
        self.assertIsNone(server.environment()["active_pull_job"])

    def test_pull_error_line_ends_the_job(self):
        def opener(req, timeout=0):
            class S:
                def __enter__(self):
                    return iter([b'{"error":"pull model manifest: file does not exist"}\n'])

                def __exit__(self, *a):
                    return False
            return S()

        job = server.start_pull("qwen3.5:9b", opener=opener)
        for _ in range(100):
            if server._jobs[job]["done"]:
                break
            time.sleep(0.05)
        last = server._jobs[job]["history"][-1]
        self.assertEqual(last["kind"], "error")
        self.assertIn("does not exist", last["text"])
        self.assertIsNone(server._pull["job"])

    def test_key_set_and_delete_never_echo_it(self):
        secret = "TESTKEY-0123456789abcdefghij"
        with mock.patch.dict(server.os.environ, {}, clear=False):
            server.os.environ.pop("SUBQ_API_KEY", None)
            self.env.write_text("LOCALMEMO_MODEL=qwen3.5:4b\n# keep me\n")
            status, data = self.req("POST", "/api/setup/key", {"key": secret})
            self.assertEqual((status, data), (200, {"savant": True}))
            self.assertNotIn(secret, json.dumps(data))
            self.assertEqual(server.os.environ.get("SUBQ_API_KEY"), secret)
            text = self.env.read_text()
            self.assertIn("# keep me", text)
            self.assertIn("LOCALMEMO_MODEL=qwen3.5:4b", text)
            self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
            env = self.req("GET", "/api/env")[1]
            self.assertTrue(env["savant"])
            self.assertNotIn(secret, json.dumps(env))
            status, data = self.req("DELETE", "/api/setup/key")
            self.assertEqual((status, data), (200, {"savant": False}))
            self.assertNotIn("SUBQ_API_KEY", server.os.environ)
            self.assertNotIn("SUBQ_API_KEY", self.env.read_text())
            self.assertIn("# keep me", self.env.read_text())

    def test_key_with_whitespace_or_newline_is_400(self):
        for bad in ("two words", "line\nINJECTED=1", "", "tab\there"):
            with self.subTest(bad=bad):
                self.assertEqual(self.req("POST", "/api/setup/key", {"key": bad})[0], 400)

    def test_env_schema(self):
        env = self.req("GET", "/api/env")[1]
        for k in ("default_model", "recommendation", "ollama", "local_models", "documents", "savant",
                  "active_pull_job", "docs", "demo_available", "model_sizes_gb"):
            self.assertIn(k, env)
        self.assertNotIn("claude_cli", env)
        self.assertIn(env["ollama"], ("running", "not_running"))
        self.assertEqual(set(env["documents"]), {"ready", "missing"})


if __name__ == "__main__":
    unittest.main()
