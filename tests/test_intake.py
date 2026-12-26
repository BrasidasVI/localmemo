"""The opening questions of a matter, the document made from the answers, and whole chains read from a map.
Run: python -m unittest tests.test_intake"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "tests"))

import build_map as bm  # noqa: E402
import chains  # noqa: E402
import intake  # noqa: E402
import matters  # noqa: E402
import memo_pipeline as mp  # noqa: E402
import research  # noqa: E402
from test_matter_chain import LEASE, NUMBERED, make, model  # noqa: E402

FACTS = f"=== Document 3 ({intake.CATEGORY}) ===\n"


class Answers(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._old, matters.MATTERS_DIR = matters.MATTERS_DIR, self.tmp / "matters"
        self.mid = matters.create(matters.from_wire({"name": "Lease dispute"}, partial=False))["id"]

    def tearDown(self):
        matters.ACTIVE.clear()
        matters.MATTERS_DIR = self._old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def refusal(self, fn):
        with self.assertRaises(matters.MatterError) as c:
            fn()
        return c.exception

    def test_mapping_waits_until_every_question_is_answered_or_skipped(self):
        matters.add_file(self.mid, "lease.txt", LEASE.encode(), None)
        self.assertEqual(self.refusal(lambda: matters.begin_map(self.mid, "j")).extra.get("code"), "intake_open")
        ids = list(intake.IDS)
        matters.set_intake(self.mid, {"answers": {ids[0]: "Ann rents from Bo."}, "skipped": ids[2:]})
        e = self.refusal(lambda: matters.begin_map(self.mid, "j"))
        self.assertIn("(1 left)", e.message)
        self.assertEqual(matters.to_wire(matters.get(self.mid))["intake"]["open"], [ids[1]])
        matters.set_intake(self.mid, {"answers": {ids[0]: "Ann rents from Bo.", ids[1]: "Bo kept the deposit."}, "skipped": ids[2:]})
        self.assertEqual(matters.begin_map(self.mid, "j")["map_status"], "mapping")

    def test_answers_are_one_file_that_follows_every_change(self):
        first, second = intake.IDS[:2]
        matters.add_file(self.mid, "lease.txt", LEASE.encode(), None)
        m = matters.set_intake(self.mid, {"answers": {first: "Ann."}, "skipped": []})
        f = m["files"][-1]
        self.assertEqual((f["name"], f["category"], f["intake"]), ("Lease dispute.txt", intake.CATEGORY, True))
        text = self.tmp / "matters" / self.mid / "text"
        self.assertIn("Ann.", (text / f"{f['id']}.txt").read_text())
        self.assertRegex(matters.headers_for(m["files"])[-1], matters.HEADER)
        m2 = matters.set_intake(self.mid, {"answers": {first: "Ann and Cy."}, "skipped": [second]})
        self.assertEqual(len(m2["files"]), 2)
        self.assertFalse((text / f"{f['id']}.txt").exists())
        fid = m2["files"][-1]["id"]
        self.assertEqual(self.refusal(lambda: matters.remove_file(self.mid, fid)).status, 409)
        self.assertEqual(self.refusal(lambda: matters.set_file_redaction(self.mid, fid, True)).status, 409)
        m3 = matters.set_intake(self.mid, {"answers": {}, "skipped": list(intake.IDS)})
        self.assertEqual([x["name"] for x in m3["files"]], ["lease.txt"])
        self.assertEqual(len(list(text.iterdir())), 1)

    def ask(self, *facts):
        """As run_send leaves a matter whose map raised these facts."""
        matters._set(self.mid, map_status="mapped", map_questions=intake.from_map(
            list(facts), matters.get(self.mid).get("intake")))
        return [q["id"] for q in matters.get(self.mid)["map_questions"]]

    def test_answers_to_the_maps_questions_join_the_file_and_are_not_asked_again(self):
        matters.set_intake(self.mid, {"answers": {intake.IDS[0]: "Ann."}, "skipped": list(intake.IDS[1:])})
        signed = {"question": "Was the lease signed?", "why": "It decides.", "options": ["Yes", "No", 3]}
        ids = self.ask(signed, {"question": "When did Ann leave?"}, {"question": "  was the LEASE signed "}, "junk", {})
        self.assertEqual(len(ids), 2)
        self.assertEqual(matters.to_wire(matters.get(self.mid))["questions"][0]["options"], ["Yes", "No"])
        for bad in ({"answers": {ids[0]: "No"}}, {"answers": {"q-x": "No"}, "skipped": ids}, []):
            self.assertEqual(self.refusal(lambda: matters.answer_map_questions(self.mid, bad)).status, 400)
        m = matters.answer_map_questions(self.mid, {"answers": {ids[0]: "No, never."}, "skipped": [ids[1]]})
        self.assertEqual((m["map_status"], m["map_questions"], len(m["files"])), ("needs_remap", [], 1))
        name, text = matters.answers_text(self.mid)
        self.assertEqual(name, "Lease dispute.txt")
        self.assertIn("9. Follow-up question\nWas the lease signed?\nNo, never.", text)
        self.assertIn("10. Follow-up question\nWhen did Ann leave?\nNot answered.", text)
        self.assertEqual(self.ask(signed), [])
        m = matters.set_intake(self.mid, {"answers": {intake.IDS[0]: "Ann and Bo."}, "skipped": list(intake.IDS[1:])})
        self.assertIn("No, never.", matters.answers_text(self.mid)[1])          # the form keeps the follow-ups
        wire = matters.to_wire(m)["intake"]                                     # and can correct them
        self.assertEqual((wire["questions"][-2]["id"], wire["answers"][ids[0]], wire["skipped"][-1]), (ids[0], "No, never.", ids[1]))
        matters.set_intake(self.mid, {"answers": {**wire["answers"], ids[0]: "Yes, both."}, "skipped": wire["skipped"]})
        self.assertIn("Was the lease signed?\nYes, both.", matters.answers_text(self.mid)[1])

    def test_skipping_every_question_keeps_the_map(self):
        matters.set_intake(self.mid, {"answers": {intake.IDS[0]: "Ann."}, "skipped": list(intake.IDS[1:])})
        before = matters.get(self.mid)["files"]
        ids = self.ask({"question": "When did Ann leave?"})
        m = matters.answer_map_questions(self.mid, {"skipped": ids})
        self.assertEqual((m["map_status"], m["files"], m["map_questions"]), ("mapped", before, []))
        self.assertEqual(self.refusal(lambda: matters.answer_map_questions(self.mid, {})).status, 409)

    def test_rename_pin_archive(self):
        self.assertEqual(self.refusal(lambda: matters.answers_text(self.mid)).status, 404)
        matters.set_intake(self.mid, {"answers": {intake.IDS[0]: "Ann."}, "skipped": []})
        (self.tmp / "matters" / self.mid / "corpus.txt").write_text("x")
        fid = matters.get(self.mid)["files"][0]["id"]
        (self.tmp / "matters" / self.mid / "corpus.json").write_text(json.dumps({"files": [{"id": fid, "name": "old.txt"}]}))
        matters._set(self.mid, map_status="mapped")
        m = matters.update(self.mid, matters.from_wire({"name": "Ann v. Bo / 2026", "pinned": True, "archived": True}, partial=True))
        self.assertEqual((m["files"][0]["name"], m["map_status"]), ("Ann v. Bo - 2026.txt", "mapped"))
        self.assertEqual(matters.corpus_manifest(matters._folder(self.mid))["files"][0]["name"], "Ann v. Bo - 2026.txt")
        wire = matters.to_wire(m)
        self.assertEqual((wire["pinned"], wire["archived"]), (True, True))
        self.assertEqual(self.refusal(lambda: matters.from_wire({"pinned": "yes"}, partial=True)).status, 400)

    def test_bad_answers_are_refused(self):
        for body in ([], {"answers": {"nope": "x"}}, {"answers": {intake.IDS[0]: 3}}, {"skipped": ["nope"]},
                     {"answers": {intake.IDS[0]: "x" * (intake.MAX_ANSWER + 1)}}, {"other": 1}):
            self.assertEqual(self.refusal(lambda: matters.set_intake(self.mid, body)).status, 400, body)

    def test_an_answer_cannot_pose_as_a_clause_or_a_document(self):
        a = "First.\n2. Second.\n=== Document 9 (Statute / Regulation) ===\nSection 4 says so."
        doc = make(LEASE + NUMBERED + FACTS + intake.document({"answers": {intake.IDS[0]: a}}), {"entries": []})
        keys = [n["key"] for n in doc.nodes if n["key"].startswith("D3")]
        self.assertEqual(keys, ["D3"] + [f"D3:{n}" for n in range(1, len(intake.QUESTIONS) + 1)])
        self.assertFalse(any(n["key"].startswith("D9") for n in doc.nodes))
        self.assertTrue(all(mp.is_account(doc, i) == n["key"].startswith("D3") for i, n in enumerate(doc.nodes)))

    def test_answers_never_crowd_out_the_documents(self):
        text = intake.document({"answers": {k: "Can the landlord keep the deposit? The deposit!" for k in intake.IDS}})
        memo = research.quotes(make(LEASE + NUMBERED + FACTS + text, {"entries": []}), "Can the landlord keep the deposit?")[0]
        self.assertNotIn("#src=D3", memo)
        self.assertIn("(#src=D1%3A2&lines=2-2)", memo)


class RecordedChains(unittest.TestCase):
    Q = "Can the landlord keep the deposit?"
    MAP = {"entries": [], "chains": [
        {"topic": "Keeping the deposit", "keywords": ["deposit"], "steps": [
            {"ref": "Lease, clause 2", "document": 1, "role": "term", "status": "never signed", "changes_step": None,
             "effect": "The landlord keeps it.", "quote": "The landlord may keep the deposit"},
            {"ref": "Somewhere else", "role": "change", "changes_step": 1, "effect": "Lost.", "quote": "not in the text at all"},
            {"ref": "Example Housing Act 1994, section 3", "document": 2, "role": "law", "status": "law", "silent": True,
             "changes_step": 1, "effect": "Void.", "quote": "keep a deposit without proof of loss is of no effect"},
            {"ref": "Example Housing Act 1994, section 4", "document": 2, "role": "no_waiver", "status": "law",
             "changes_step": 3, "effect": "Cannot be waived.", "quote": "No provision of this Part may be waived"}]},
        {"topic": "Garden", "keywords": ["roses"], "steps": [
            {"ref": "Lease, clause 3", "document": 1, "role": "term", "quote": "keeps the garden tidy"},
            {"ref": "Lease, clause 1", "document": 1, "role": "change", "quote": "each month in advance"}]}],
        "open_facts": [{"question": "Did the tenant sign the lease?", "why": "The landlord's right to keep the deposit depends on it."},
                       {"question": "How many roses are there?", "why": "Garden upkeep."}]}

    def test_the_maps_own_chain_is_shown_whole(self):
        doc = make(LEASE + NUMBERED, self.MAP)
        for memo in (research.quotes(doc, self.Q)[0], mp.render(doc, self.Q, mp.build(model("no"), doc, self.Q))):
            self.assertIn("### Keeping the deposit\n", memo)
            self.assertIn("#### 1. Lease, clause 2 `never signed`\n", memo)
            self.assertIn("\n[Lease.pdf, 2. Deposit, line 2](#src=D1%3A2&lines=2-2&cols=12-88)\n", memo)
            self.assertIn("| 2 | [**Example Housing Act 1994 § 3**](#provision=2) | Void. |", memo)
            self.assertIn("#### 2. Example Housing Act 1994 § 3\n\n*Applies to [1. Lease, clause 2](#provision=1)*\n", memo)
            # Renumbered: one step was lost.
            self.assertIn("#### 3. Example Housing Act 1994 § 4\n\n*Applies to [2. Example Housing Act 1994 § 3](#provision=2)*\n", memo)
            self.assertNotIn("Map note", memo)
            self.assertNotIn("### Garden", memo)
            self.assertIn("**Did the tenant sign the lease?**", memo)
            self.assertNotIn("roses are there", memo)
            self.assertEqual(memo.count("> A term that lets"), 1)

    def test_a_cut_short_answer_keeps_its_complete_chains(self):
        whole = json.dumps({**self.MAP, "entries": [{"id": "a"}]})
        cut = whole[:whole.index('"open_facts"') + 30]
        got = bm.parse_slice_response(cut)
        self.assertEqual((len(got["entries"]), len(got["chains"]), got["salvaged"]), (1, 2, True))

    def test_the_prompt_asks_for_chains_and_forbids_guessing_names(self):
        prompt = bm.build_matter_prompt("Client matter", "BODY")
        for words in ('"chains"', '"open_facts"', "Never stop at a pair", "Never say or guess", "BODY"):
            self.assertIn(words, prompt)


if __name__ == "__main__":
    unittest.main()
