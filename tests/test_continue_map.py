"""Savant may stop to ask before it maps, then go on from where it stopped with the redacted answers."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "harness"))

import intake  # noqa: E402
import matters  # noqa: E402
from test_matters import Base, FakeNames  # noqa: E402

LEASE = "1. Rent. Marta Quill pays Oakmere Lettings each month.\n2. Deposit. Oakmere Lettings may keep the deposit.\n"
NAMES = {"Marta Quill": "PERSON", "Oakmere Lettings": "ORGANISATION", "Tobias Wren": "PERSON"}
ASK = {"questions": [{"question": "Did [PERSON_1] sign the lease?", "why": "It binds only who signed.",
                      "options": ["Yes", "No"]}, {"question": "When did the tenant leave?"}]}
MAP = {"entries": [{"id": "e-1", "topic": "Rent", "keywords": ["rent"], "modifiers": [],
                    "rule": {"ref": "1", "summary": "[PERSON_1] pays", "quote": "1. Rent."}}]}
SEALED = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "sealed"}


class Rejected(Exception):
    status_code = 400


class Savant:
    """Replies in turn; an exception in the list is raised."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.responses = SimpleNamespace(create=self.create)

    def create(self, **req):
        self.calls.append(req)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        text = json.dumps(reply)
        output = [SEALED, {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}]
        return iter([SimpleNamespace(type="response.output_text.delta", delta=text),
                     SimpleNamespace(type="response.completed", response=SimpleNamespace(
                         status="completed", usage={"input_tokens": 9}, output=output))])


class GoingOn(Base):
    def setUp(self):
        super().setUp()
        self.mid = self.new()["id"]
        matters.add_file(self.mid, "lease.txt", LEASE.encode(), None)

    def go(self, client, approve=True):
        return self.run_job(self.mid, client, FakeNames(NAMES), approve=approve)

    def pause(self, *later):
        client = Savant(ASK, *later)
        events = self.go(client)
        self.assertEqual((events[-1]["kind"], events[-1].get("questions")), ("done", 2))
        return client, [q["id"] for q in matters.get(self.mid)["map_questions"]]

    def test_questions_and_answers_are_redacted_and_the_same_conversation_goes_on(self):
        client, ids = self.pause(MAP)
        wire = matters.to_wire(matters.get(self.mid))
        self.assertEqual((wire["paused"], wire["mapStatus"], wire["askable"]), (True, "needs_remap", False))
        self.assertEqual(wire["questions"][0]["question"], "Did Marta Quill sign the lease?")
        with self.assertRaises(matters.MatterError) as c:
            matters.begin_map(self.mid, "j")
        self.assertEqual(c.exception.extra.get("code"), "questions_open")
        matters.answer_map_questions(self.mid, {
            "answers": {ids[0]: "No. Tobias Wren signed for Marta Quill, tobias@wren.example."}, "skipped": [ids[1]]})
        events = self.go(client)
        self.assertEqual(events[-1]["kind"], "done", events[-1])
        first, second = client.calls
        self.assertEqual(second["input"][:3], [*first["input"], SEALED, second["input"][2]])
        self.assertIn("questions", second["input"][2]["content"][0]["text"])
        new = second["input"][-1]["content"]
        self.assertIn("Did [PERSON_1] sign the lease?\nNo. [PERSON_2] signed for [PERSON_1], [EMAIL_1].", new)
        self.assertIn("When did the tenant leave?\nNot answered.", new)
        self.assertNotIn("1. Rent.", new)
        for private in ("Marta", "Quill", "Tobias", "Wren", "Oakmere"):
            self.assertNotIn(private, json.dumps(client.calls[1]["input"]))
        self.assertEqual((first["store"], second["store"]), (False, False))
        self.assertEqual(first["prompt_cache_key"], second["prompt_cache_key"])
        self.assertNotIn(self.mid, second["prompt_cache_key"])
        m = matters.get(self.mid)
        self.assertEqual((m["map_status"], m["map_questions"], matters.to_wire(m)["paused"]), ("mapped", [], False))
        saved = json.loads((matters._folder(self.mid) / "map.json").read_text())
        self.assertEqual(saved["entries"][0]["rule"]["summary"], "Marta Quill pays")

    def test_a_longer_name_in_an_answer_does_not_rename_what_was_sent(self):
        client, ids = self.pause(MAP)
        matters.answer_map_questions(self.mid, {"answers": {ids[0]: "Dame Marta Quill signed."}, "skipped": [ids[1]]})
        self.run_job(self.mid, client, FakeNames({**NAMES, "Dame Marta Quill": "PERSON"}))
        self.assertEqual(len(client.calls[1]["input"]), 4)
        self.assertNotIn("Quill", client.calls[1]["input"][-1]["content"])

    def test_a_sentence_opener_is_not_part_of_a_name(self):
        import name_classify as nc
        for text in ("Only Marta Quill signed it.", "Did Marta Quill sign it?", "Was Marta Quill there?"):
            self.assertIn("Marta Quill", nc.candidates("It is so.\n" + text))
        self.assertIn("Will Quill", nc.candidates("Will Quill signed it."))

    def test_skipping_every_question_still_goes_on(self):
        client, ids = self.pause(MAP)
        matters.answer_map_questions(self.mid, {"skipped": ids})
        self.go(client)
        self.assertIn("chose not to answer", client.calls[1]["input"][-1]["content"])
        self.assertEqual(matters.get(self.mid)["map_status"], "mapped")

    def test_the_review_shows_what_is_new(self):
        client, ids = self.pause()
        matters.answer_map_questions(self.mid, {"answers": {ids[0]: "No."}, "skipped": [ids[1]]})
        self.go(client, approve=False)
        rev = matters._review_summary(self.mid)
        self.assertTrue(0 < rev["newChars"] < rev["outboundChars"])
        self.assertEqual(len(client.calls), 1)                                  # nothing goes before approval

    def test_it_starts_over_when_what_was_read_has_changed(self):
        def another_file():
            matters.add_file(self.mid, "letter.txt", b"The deposit is late.", None)

        def another_redaction():
            matters.update(self.mid, {"exact_redactions": ["each month"]})
        for change in (another_file, another_redaction):
            with self.subTest(change.__name__):
                self.tearDown()
                self.setUp()
                client, ids = self.pause(MAP)
                matters.answer_map_questions(self.mid, {"answers": {ids[0]: "No."}, "skipped": [ids[1]]})
                change()
                self.go(client)
                self.assertEqual(len(client.calls[1]["input"]), 1)
                text = client.calls[1]["input"][0]["content"]
                self.assertIn("1. Rent.", text)
                self.assertIn("sign the lease?\nNo.", text)
                self.assertNotIn("Before you write the map", text)              # it asks only once

    def test_a_name_first_found_in_an_answer_but_already_sent_starts_over(self):
        names = {k: v for k, v in NAMES.items() if k != "Marta Quill"}
        client = Savant({"questions": [{"question": "Did Marta Quill sign?"}]}, MAP)
        self.run_job(self.mid, client, FakeNames(names))
        q = matters.get(self.mid)["map_questions"][0]["id"]
        matters.answer_map_questions(self.mid, {"answers": {q: "Yes."}})
        matters.update(self.mid, {"entities": [{"name": "Marta Quill", "kind": "PERSON", "aliases": []}]})
        self.run_job(self.mid, client, FakeNames(names))
        self.assertEqual(len(client.calls[1]["input"]), 1)
        self.assertNotIn("Marta", client.calls[1]["input"][0]["content"])

    def test_a_refused_conversation_falls_back_to_the_whole_matter(self):
        client, ids = self.pause(Rejected("bad reasoning item"), MAP)
        matters.answer_map_questions(self.mid, {"answers": {ids[0]: "No."}, "skipped": [ids[1]]})
        self.assertEqual(self.go(client)[-1]["kind"], "done")
        self.assertEqual([len(c["input"]) for c in client.calls], [1, 4, 1])

    def test_a_changed_message_on_disk_is_never_sent(self):
        client, ids = self.pause(MAP)
        matters.answer_map_questions(self.mid, {"answers": {ids[0]: "No."}, "skipped": [ids[1]]})
        self.go(client, approve=False)
        rev = matters.current_review(self.mid)
        (rev["_dir"] / "continue.txt").write_text("Marta Quill")
        events = []
        matters.run_send(self.mid, matters.begin_send(self.mid, "j", rev["review_id"]),
                         lambda kind, **d: events.append(kind), client)
        self.assertEqual((events[-1], len(client.calls)), ("error", 1))

    def test_a_correction_after_the_map_goes_on_too_and_keeps_every_placeholder(self):
        matters.set_intake(self.mid, {"answers": {intake.IDS[0]: "Tobias Wren helped."}, "skipped": []})
        client = Savant(MAP, MAP)
        self.go(client)
        matters.set_intake(self.mid, {"answers": {intake.IDS[0]: "Marta Quill, helped by Tobias Wren."}, "skipped": []})
        self.go(client)
        sent = client.calls[1]["input"]
        self.assertEqual(len(sent), 4)
        old = matters._load_turn(self.mid)["table"]
        ph = {v: k for k, v in old.items()}
        self.assertIn(f"{ph['Tobias Wren']} helped.", sent[0]["content"])
        self.assertIn(f"{ph['Marta Quill']}, helped by {ph['Tobias Wren']}.", sent[-1]["content"])


if __name__ == "__main__":
    unittest.main()
