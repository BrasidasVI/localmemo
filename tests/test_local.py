import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

import build_map  # noqa: E402
import run_local  # noqa: E402
import tools  # noqa: E402


class BuildMapTests(unittest.TestCase):
    def test_locate_quote_normalises_curly_quotes_hyphenation_and_whitespace(self):
        doc = "The “Secretary” shall not do any-\n thing unnecessary."
        quote = '"Secretary" shall not do anything unnecessary.'
        offset, verified = build_map.locate_quote(doc, quote)
        self.assertTrue(verified)
        self.assertIsNotNone(offset)
        self.assertEqual(doc[offset], "“")

        self.assertTrue(build_map.locate_quote("It doesn’t apply.", "It doesn't apply.")[1])
        self.assertEqual(build_map.locate_quote("a  b\nc", "a b c"), (0, True))
        self.assertTrue(build_map.locate_quote("pre–emption", "pre-emption")[1])
        self.assertEqual(build_map.locate_quote("nothing here", "missing quote"), (None, False))

    def test_quote_locator_matches_locate_quote(self):
        doc = "The “Secretary” shall not do any-\n thing unnecessary. It doesn’t apply. pre–emption"
        locator = build_map.QuoteLocator(doc)
        for quote in ('"Secretary" shall not do anything unnecessary.',
                      "It doesn't apply.", "pre-emption", "missing quote"):
            with self.subTest(quote=quote):
                self.assertEqual(locator.locate(quote), build_map.locate_quote(doc, quote))

    def test_part_offsets_skip_table_of_contents(self):
        doc = ("Contents\n"
               "DIVISION A .... 1\n"
               "DIVISION B .... 2\n\n"
               "Intro.\n"
               "DIVISION A\nAlpha body.\n"
               "DIVISION B\nBeta body.")
        parts = [
            {"id": "a", "start_quote": "DIVISION A"},
            {"id": "b", "start_quote": "DIVISION B"},
        ]
        build_map.choose_part_offsets(parts, build_map.QuoteLocator(doc))
        self.assertEqual(parts[0]["offset"], doc.rfind("DIVISION A"))
        self.assertEqual(parts[1]["offset"], doc.rfind("DIVISION B"))
        self.assertLess(parts[0]["offset"], parts[1]["offset"])

    def test_extract_json_object_from_fenced_response(self):
        text = 'Here you go:\n```json\n{"a": {"b": 1}, "s": "}"}\n```\nDone.'
        self.assertEqual(build_map.extract_json_object(text), {"a": {"b": 1}, "s": "}"})
        with self.assertRaises(ValueError):
            build_map.extract_json_object("no object here")

    def test_streaming_parser_deltas_then_completed(self):
        usage = types.SimpleNamespace(input_tokens=10, output_tokens=5)
        response = types.SimpleNamespace(status="completed", usage=usage)
        events = [
            types.SimpleNamespace(type="response.output_text.delta", delta="Hello "),
            types.SimpleNamespace(type="response.output_text.delta", delta="world"),
            types.SimpleNamespace(type="response.completed", response=response),
        ]
        text, status, got_usage = build_map._read_stream(iter(events), "TEST")
        self.assertEqual(text, "Hello world")
        self.assertEqual(status, "completed")
        self.assertEqual(got_usage.output_tokens, 5)

    def test_streaming_parser_without_final_event_is_retryable(self):
        events = [types.SimpleNamespace(type="response.output_text.delta", delta="partial")]
        with self.assertRaises(build_map.SavantStreamError) as caught:
            build_map._read_stream(iter(events), "TEST")
        self.assertTrue(build_map._retryable(caught.exception))

    def test_slice_resume_reuses_checkpoints(self):
        class FakeResponses:
            def __init__(self):
                self.calls = 0

            def create(self, **kwargs):
                self.calls += 1
                payload = json.dumps({"entries": [], "groups": []})
                usage = types.SimpleNamespace(input_tokens=1, output_tokens=1)
                return iter([
                    types.SimpleNamespace(type="response.output_text.delta", delta=payload),
                    types.SimpleNamespace(
                        type="response.completed",
                        response=types.SimpleNamespace(status="completed", usage=usage),
                    ),
                ])

        client = types.SimpleNamespace(responses=FakeResponses())
        stats = {"input_tokens": 0, "output_tokens": 0}
        slices = [[{"id": "p1"}], [{"id": "p2"}]]

        with tempfile.TemporaryDirectory() as temp_dir:
            work_dir = Path(temp_dir) / "work"
            first = build_map.run_slice_calls(
                client, "title", "document", slices, "high", stats, work_dir, False, 1
            )
            self.assertEqual(client.responses.calls, 2)
            self.assertEqual(len(first), 2)
            self.assertTrue((work_dir / "slice-01.json").exists())

            second = build_map.run_slice_calls(
                client, "title", "document", slices, "high", stats, work_dir, True, 1
            )
            self.assertEqual(client.responses.calls, 2)
            self.assertEqual(len(second), 2)

            (work_dir / "slice-02.json").unlink()
            third = build_map.run_slice_calls(
                client, "title", "document", slices, "high", stats, work_dir, True, 1
            )
            self.assertEqual(client.responses.calls, 3)
            self.assertEqual(len(third), 2)


class RunLocalTests(unittest.TestCase):
    def test_parse_text_tool_valid_none_and_malformed(self):
        valid = '```tool\n{"name": "search_document", "arguments": {"pattern": "x"}}\n```'
        self.assertEqual(run_local.parse_text_tool(valid), {
            "name": "search_document",
            "arguments": {"pattern": "x"},
        })
        self.assertIsNone(run_local.parse_text_tool("Just an answer."))
        with self.assertRaises(run_local.ToolBlockError):
            run_local.parse_text_tool('```tool\n{"name": bad}\n```')

    def test_rank_map_keyword_match_beats_summary_only_match(self):
        map_data = {
            "entries": [
                {
                    "id": "A",
                    "topic": "filing",
                    "keywords": ["penalty"],
                    "rule": {"ref": "s1", "summary": "ordinary rule"},
                    "modifiers": [],
                },
                {
                    "id": "B",
                    "topic": "filing",
                    "keywords": [],
                    "rule": {"ref": "s2", "summary": "penalty applies"},
                    "modifiers": [],
                },
            ],
            "groups": [],
        }
        results = run_local.rank_map(map_data, "penalty", 5)
        self.assertEqual([item["id"] for item in results[:2]], ["A", "B"])
        self.assertEqual(len(run_local.rank_map(map_data, "penalty", 1)), 1)

    def test_rank_map_finds_modifier_effect(self):
        map_data = {
            "entries": [{
                "id": "A",
                "topic": "filing",
                "keywords": [],
                "rule": {"ref": "s1", "summary": "ordinary rule"},
                "modifiers": [{
                    "ref": "s9",
                    "effect": "waives the penalty",
                    "silent": True,
                }],
            }],
            "groups": [],
        }
        results = run_local.rank_map(map_data, "penalty", 5)
        self.assertEqual(results[0]["id"], "A")
        self.assertEqual(results[0]["silent_modifiers"], 1)
        self.assertIn("silent_modifiers=1", run_local.format_map_results(results))

    def test_trim_history_keeps_system_prompt_and_latest_messages(self):
        messages = [
            {"role": "system", "content": "SYS"},
            {"role": "tool", "content": "old " * 1000, "tool_name": "search_document"},
            {"role": "assistant", "content": "mid"},
            {"role": "tool", "content": "new " * 1000, "tool_name": "read_document"},
            {"role": "user", "content": "latest"},
        ]
        run_local.trim_history(messages, num_ctx=1000)
        self.assertEqual(messages[0]["content"], "SYS")
        self.assertEqual(messages[-1]["content"], "latest")
        self.assertEqual(messages[1]["content"], run_local.TRIM_PLACEHOLDER)

    def test_agent_loop_with_fake_ollama(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            ctx = tools.ToolContext(Path(temp_dir))
            ctx.register_text("alpha beta penalty", "doc")
            responses = [
                {
                    "message": {
                        "content": "",
                        "tool_calls": [{
                            "function": {
                                "name": "read_document",
                                "arguments": {"offset": 0, "length": 5},
                            }
                        }],
                    },
                    "prompt_eval_count": 11,
                    "eval_count": 4,
                },
                {
                    "message": {"content": "Final answer"},
                    "prompt_eval_count": 7,
                    "eval_count": 2,
                },
            ]

            def fake_chat(host, payload, timeout=None):
                self.assertEqual(host, "http://fake")
                self.assertFalse(payload["stream"])
                return responses.pop(0)

            record = run_local.agent_loop(
                "m", "nomap", "Where is alpha?", ctx, None,
                32768, 5, 60, "http://fake", "native",
                title="Doc", text_len=len("alpha beta penalty"), chat_fn=fake_chat,
            )
            self.assertEqual(record["rounds"], 1)
            self.assertEqual(record["tool_calls"], 1)
            self.assertEqual(record["answer"], "Final answer")
            self.assertEqual(record["stopped_by"], "answer")
            self.assertEqual(record["prompt_tokens"], 18)
            self.assertEqual(record["output_tokens"], 6)

    def test_strip_think_blocks(self):
        raw = "Before <think>secret</think> after."
        cleaned = run_local.strip_think(raw)
        self.assertNotIn("secret", cleaned)
        self.assertIn("Before", cleaned)
        self.assertIn("after", cleaned)
        self.assertNotIn("still hidden", run_local.strip_think("Visible <think>still hidden"))

    def test_configure_model_caps_num_ctx_and_chooses_protocol(self):
        info = {
            "model_info": {"phi4.context_length": 16384},
            "capabilities": ["completion"],
        }
        num_ctx, supports_tools = run_local.configure_model(32768, info)
        self.assertEqual(num_ctx, 16384)
        self.assertFalse(supports_tools)

        info = {
            "model_info": {"other.context_length": 65536},
            "capabilities": ["completion", "tools"],
        }
        num_ctx, supports_tools = run_local.configure_model(32768, info)
        self.assertEqual(num_ctx, 32768)
        self.assertTrue(supports_tools)

    def test_question_exception_is_recorded_and_next_question_runs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "documents" / ".extracted").mkdir(parents=True)
            (root / "documents" / ".extracted" / "d.txt").write_text(
                "some document", encoding="utf-8"
            )
            spec_path = root / "questions.json"
            spec_path.write_text(json.dumps({
                "documents": {"d": {"title": "Doc"}},
                "questions": [
                    {"id": "q1", "doc": "d", "question": "one"},
                    {"id": "q2", "doc": "d", "question": "two"},
                ],
            }), encoding="utf-8")
            good_record = {
                "protocol": "native",
                "seconds": 0.1,
                "rounds": 0,
                "tool_calls": 0,
                "tool_log": [],
                "prompt_tokens": 0,
                "output_tokens": 0,
                "stopped_by": "answer",
                "error": None,
                "answer": "ok",
                "raw_final_message": None,
                "num_ctx": 32768,
            }

            with mock.patch.object(run_local, "ROOT", root), \
                    mock.patch.object(run_local, "run_question",
                                      side_effect=[RuntimeError("boom"), good_record]):
                rc = run_local.main(
                    ["--questions", str(spec_path), "--models", "m", "--conditions", "nomap"],
                    show_fn=lambda host, model: None,
                )
            self.assertEqual(rc, 0)

            results_file = next((root / "runs").glob("*/results.jsonl"))
            rows = [json.loads(line) for line in results_file.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(rows[0]["stopped_by"], "error")
            self.assertIn("boom", rows[0]["error"])
            self.assertEqual(rows[1]["answer"], "ok")


if __name__ == "__main__":
    unittest.main()



class SliceSalvageTests(unittest.TestCase):
    def test_valid_response_is_returned_whole(self):
        text = '```json\n{"entries": [{"id": "a"}, {"id": "b"}], "groups": []}\n```'
        obj = build_map.parse_slice_response(text)
        self.assertEqual([e["id"] for e in obj["entries"]], ["a", "b"])
        self.assertNotIn("salvaged", obj)

    def test_truncated_response_keeps_every_complete_entry(self):
        text = '{"entries": [{"id": "a", "rule": {"q": "}"}}, {"id": "b"}, {"id": "c", "topic": "cut'
        obj = build_map.parse_slice_response(text)
        self.assertEqual([e["id"] for e in obj["entries"]], ["a", "b"])
        self.assertTrue(obj["salvaged"])

    def test_malformed_item_stops_salvage_not_whole_slice(self):
        text = '{"entries": [{"id": "a"}, {"id": "b"}, {"id": bad}], "groups": [{"name": "g"}]}'
        obj = build_map.parse_slice_response(text)
        self.assertEqual([e["id"] for e in obj["entries"]], ["a", "b"])

    def test_inner_object_alone_is_not_accepted(self):
        with self.assertRaises(ValueError):
            build_map.parse_slice_response('{"id": "only-one-entry", "topic": "x"}')


class LooseToolAndNudgeTests(unittest.TestCase):
    NAMES = {"search_document", "read_document"}

    def test_tool_written_as_text_is_recognised(self):
        text = '<tool> { "name": "search_document", "arguments": { "pattern": "x" } } </tool>'
        self.assertEqual(run_local.parse_loose_tool(text, self.NAMES),
                         {"name": "search_document", "arguments": {"pattern": "x"}})
        text = '{"name": "read_document", "parameters": {"offset": 0, "length": 9}}'
        self.assertEqual(run_local.parse_loose_tool(text, self.NAMES)["arguments"]["length"], 9)
        self.assertIsNone(run_local.parse_loose_tool('{"name": "rm_rf", "arguments": {}}', self.NAMES))
        self.assertIsNone(run_local.parse_loose_tool("No tool here.", self.NAMES))

    def test_nudges(self):
        self.assertIsNotNone(run_local.nudge_for("The answer is yes.", 0))
        self.assertIsNotNone(run_local.nudge_for("Let me search the document again for X.", 2))
        self.assertIsNone(run_local.nudge_for("The answer is yes, under s 208.", 2))

    def test_agent_loop_nudges_then_uses_text_tool_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = tools.ToolContext(Path(tmp))
            ctx.register_text("alpha beta penalty", "doc")
            replies = [
                {"message": {"content": "I think the answer is no."}},
                {"message": {"content": '<tool>{"name": "read_document", "arguments": {"offset": 0, "length": 5}}</tool>'}},
                {"message": {"content": "Final: alpha."}},
            ]
            sent = []

            def fake_chat(host, payload, timeout=None):
                sent.append([m["content"] for m in payload["messages"]])
                return replies.pop(0)

            record = run_local.agent_loop(
                "m", "nomap", "Q?", ctx, None, 32768, 10, 60, "http://fake", "native",
                title="t", text_len=18, chat_fn=fake_chat)
            self.assertEqual(record["nudges"], 1)
            self.assertEqual(record["loose_tool_calls"], 1)
            self.assertEqual(record["tool_calls"], 1)
            self.assertEqual(record["answer"], "Final: alpha.")
