import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

import build_index as bi  # noqa: E402
import run_branches as rb  # noqa: E402

CAA = """H. R. 133
DIVISION A—AGRICULTURE
DIVISION B—COMMERCE
SEC. 2. TABLE OF CONTENTS.
SEC. 3. REFERENCES.
Except as expressly provided otherwise, any reference to "this Act" contained in any
division of this Act shall be treated as referring only to the provisions of that division.
DIVISION A—AGRICULTURE
SEC. 713. (a) None of the funds made available in this Act
may be used to maintain a computer network unless such network
blocks the viewing of pornography.
H. R. 133—38
SEC. 714. EXTENSION OF THINGS
AND OTHER THINGS.
(a) IN GENERAL.—See section 713 of this Act.
DIVISION B—COMMERCE
SEC. 713. Something else entirely about pornography.
"""

CORP = """Chapter 2E Related party transactions
208 Need for member approval for financial benefit ............448
208 Need for member approval for financial benefit
(1) For a public company to give a financial benefit, see sections 210 and 211.
12 Corporations Act 2001
210 Arm's length terms
Member approval is not needed.
738ZK Related party transactions—proprietary companies
Chapter 2E applies to a proprietary company with CSF shareholders.
"""


class SegmentationTests(unittest.TestCase):
    def test_caa_front_matter_divisions_pages_and_wrapped_titles(self):
        nodes = bi.segment("caa2021", CAA)
        keys = [n["key"] for n in nodes]
        self.assertIn("0:3", keys)                   # front matter, not the last contents division
        self.assertIn("A:713", keys)
        self.assertIn("B:713", keys)                 # same number, different division
        sec714 = next(n for n in nodes if n["key"] == "A:714")
        self.assertIn("AND OTHER THINGS", sec714["label"])   # wrapped title joins the label
        self.assertIn("38", sec714["pages"])
        self.assertFalse(any("133—38" in n["label"] for n in nodes))

    def test_corp_skips_contents_lines_and_running_headers(self):
        nodes = bi.segment("corporations_act", CORP)
        r = bi.Resolver("corporations_act", nodes)
        body = nodes[r.by_key["s 208"]]
        self.assertGreater(body["lines"][1], body["lines"][0])
        self.assertEqual(body["ctx"]["chapter"], "2E")
        self.assertNotIn("s 12", r.by_key)

    def test_citations_and_resolver(self):
        nodes = bi.segment("corporations_act", CORP)
        r = bi.Resolver("corporations_act", nodes)
        found = bi.citations("corporations_act", CORP, nodes[r.by_key["s 208"]], r, r.by_key["s 208"])
        self.assertIn(r.by_key["s 210"], found)
        zk = bi.citations("corporations_act", CORP, nodes[r.by_key["s 738ZK"]], r, r.by_key["s 738ZK"])
        self.assertIn(("group", "chapter 2e"), zk)
        self.assertEqual(r.resolve("subsection 738ZK(1)"), [r.by_key["s 738ZK"]])
        caa_nodes = bi.segment("caa2021", CAA)
        cr = bi.Resolver("caa2021", caa_nodes)
        self.assertEqual(cr.resolve("Sec. 713", division="B"), [cr.by_key["B:713"]])
        self.assertEqual(cr.resolve("Division A, Sec. 713"), [cr.by_key["A:713"]])
        cites = bi.citations("caa2021", CAA, caa_nodes[cr.by_key["A:714"]], cr, cr.by_key["A:714"])
        self.assertEqual(cites, {cr.by_key["A:713"]})

    def test_concept_index_finds_every_wording_and_acronyms(self):
        nodes = bi.segment("corporations_act", CORP)
        starts = [n["chars"][0] for n in nodes]
        concepts = bi.concept_index([{
            "label": "Crowd-sourced funding", "variants": ["crowd-sourced funding"], "plain": ["crowdfunding"],
            "acronyms": [{"short": "CSF", "long": "crowd-sourced funding"}]}], CORP, starts)
        r = bi.Resolver("corporations_act", nodes)
        self.assertEqual([i for i, _ in concepts[0]["nodes"]], [r.by_key["s 738ZK"]])
        self.assertIn("CSF", concepts[0]["variants"])
        self.assertIn("crowdfunding", concepts[0]["search_words"])


class FakeDoc(rb.Doc):
    def __init__(self):
        self.id, self.title = "corporations_act", "Test Act"
        self.text = CORP
        self.nodes = bi.segment("corporations_act", CORP)
        self.starts = [n["chars"][0] for n in self.nodes]
        self.resolver = bi.Resolver("corporations_act", self.nodes)
        for i, n in enumerate(self.nodes):
            n["links"], n["cited_by"] = [], []
        self.resolver_208 = self.resolver.by_key["s 208"]
        self.nodes[self.resolver_208]["links"] = [self.resolver.by_key["s 738ZK"]]
        self.concepts = bi.concept_index([{"label": "member approval for related party benefit",
                                           "variants": ["member approval"]}], CORP, self.starts)
        self._concept_tokens = [rb.tokens(c["label"] + " " + " ".join(c["search_words"])) for c in self.concepts]
        self.global_lines = ["- s 9: definitions apply throughout"]
        self.group_titles = rb.group_titles(CORP)


class PipelineTests(unittest.TestCase):
    def test_pipeline_selects_reads_links_verifies_and_answers(self):
        doc = FakeDoc()
        prompts = []

        def fake_chat(host, payload, timeout=None):
            user = payload["messages"][1]["content"]
            prompts.append(user)
            if "Concept index" in user:
                content = json.dumps({"concepts": [0], "search": ["financial benefit"]})
            elif "Excerpts:" in user:
                notes = []
                if "738ZK" in user:
                    notes.append({"ref": "s 738ZK", "quote": "Chapter 2E applies to a proprietary company",
                                  "note": "extends to Pty Ltd with CSF shareholders"})
                if "[ref s 208" in user:
                    notes.append({"ref": "s 208", "quote": "made up words", "note": "approval needed"})
                content = json.dumps({"notes": notes, "follow": ["s 210"]})
            else:
                content = "Member approval is needed [s 208] [s 738ZK]."
            return {"message": {"content": content}, "prompt_eval_count": 1, "eval_count": 1}

        model = rb.Model("m", "http://fake", 16384, chat_fn=fake_chat)
        rec = rb.run_question(model, doc, "Can our Pty Ltd lend money to a director? Member approval?",
                              300_000, 600)
        self.assertIn("s 738ZK", rec["read_refs"])            # reached through the Savant link
        self.assertTrue(any(n["ref"] == "s 738ZK" and n["verified"] for n in rec["note_list"]))
        self.assertTrue(any(n["ref"] == "s 208" and not n["verified"] for n in rec["note_list"]))
        self.assertIn("[s 738ZK]", rec["answer"])
        self.assertNotIn("Chapter 2E applies", prompts[0])    # the planner never sees law text

    def test_pack_respects_chunk_size(self):
        doc = FakeDoc()
        items = [(i, 0, "") for i in range(len(doc.nodes))]
        chunks = rb.pack(doc, items, 200)
        self.assertEqual(sum(len(c) for c in chunks), len(items))
        self.assertGreater(len(chunks), 1)

    def test_reduce_shrinks_notes_to_budget(self):
        notes = [{"ref": f"s {i}", "lines": [i, i], "quote": "q" * 80, "note": "n" * 80, "verified": True}
                 for i in range(60)]

        def fake_chat(host, payload, timeout=None):
            return {"message": {"content": json.dumps({"keep": [1, 2, 3]})}}

        model = rb.Model("m", "http://fake", 16384, chat_fn=fake_chat)
        kept, rounds = rb.reduce_notes(model, "q", notes, 3000)
        self.assertLessEqual(len(rb.render_notes(kept)), 3000)
        self.assertGreaterEqual(rounds, 1)


if __name__ == "__main__":
    unittest.main()


class PrioritiseTests(unittest.TestCase):
    def test_override_and_verified_notes_survive_budget(self):
        notes = [{"ref": f"s {i}", "lines": [i, i], "quote": "", "note": "background " * 8, "verified": False}
                 for i in range(40)]
        notes.append({"ref": "s 738ZK", "lines": [1, 2], "verified": True, "note": "extends Chapter 2E",
                      "quote": "Chapter 2E applies to a proprietary company as if it were a public company"})
        kept = rb.prioritise_notes(notes, {"s 208": 0, "s 738ZK": 30}, 1500)
        self.assertTrue(any(n["ref"] == "s 738ZK" for n in kept))
        self.assertLessEqual(len(rb.render_notes(kept)), 1500)


class ProximitySearchTests(unittest.TestCase):
    def test_words_near_each_other_match_inflections(self):
        doc = FakeDoc()
        doc.text = ("SEC. 713. None of the funds may be used unless such network blocks the viewing, "
                    "downloading, and exchanging of pornography.\\nSEC. 714. Pornography is mentioned here. "
                    + "x " * 400 + "and a block appears far away.")
        doc.starts = [0, doc.text.index("SEC. 714")]
        hits = doc.search("block pornography")
        self.assertEqual(sorted(hits), [0])
        self.assertEqual(sorted(doc.search("first-class air travel")), [])


class ReadingOrderAndAnswerTests(unittest.TestCase):
    def test_intersections_read_before_noisy_small_sources(self):
        doc = FakeDoc()
        n = len(doc.nodes)
        core = doc.resolver.by_key["s 208"]
        others = [i for i in range(n) if i != core]
        # A small, noisy source whose sections would fill the budget if read first.
        noisy = others[:5]
        big_a = [core] + others[5:]
        big_b = [core] + others[6:]
        ranked = [core] + others
        size = doc.node_size(core) + sum(doc.node_size(i) for i in noisy[:1])
        queue = rb.plan_reading(doc, ranked, [noisy, big_a, big_b], budget=size * 2)
        self.assertEqual(queue[0][0], doc.canonical(core))

    def test_answer_retries_without_thinking_when_empty(self):
        doc = FakeDoc()
        calls = []

        def fake_chat(host, payload, timeout=None):
            calls.append(payload.get("think"))
            content = "<think>long reasoning</think>" if payload.get("think") else "Final answer."
            return {"message": {"content": content}}

        model = rb.Model("m", "http://fake", 8192, chat_fn=fake_chat,
                         show_fn=lambda h, m: {"capabilities": ["thinking"]})
        self.assertEqual(rb.answer(model, doc, "q?", []), "Final answer.")
        self.assertEqual(calls, [True, False])


class LawModeTests(unittest.TestCase):
    TEXT = ("208 Need for member approval\n(1) For a public company, or an entity that the public "
            "company controls, to give a financial benefit to a related party of the public company:\n"
            "(a) the public company must obtain the approval of the public company's members.\n"
            "(2) Member approval is not needed if the benefit falls within an exception.\n")

    def test_passage_is_the_whole_subsection_verbatim(self):
        p = rb.law_passage(self.TEXT, "must obtain the approval")
        self.assertIn("(a) the public company must obtain the approval of the public company's members.", p)
        self.assertNotIn("Member approval is not needed", p)

    def test_missing_quote_falls_back_to_quote(self):
        self.assertEqual(rb.law_passage(self.TEXT, "words not there"), "words not there")

    def test_law_mode_pipeline_uses_only_verbatim_law_in_fresh_calls(self):
        doc = FakeDoc()
        prompts = []

        def fake_chat(host, payload, timeout=None):
            user = payload["messages"][1]["content"]
            prompts.append(user)
            if "Concept index" in user:
                content = json.dumps({"concepts": [0], "search": ["financial benefit"]})
            elif "Excerpts:" in user:
                notes = []
                if "738ZK" in user:
                    notes.append({"ref": "s 738ZK", "quote": "Chapter 2E applies to a proprietary company",
                                  "note": "MODEL COMMENTARY"})
                content = json.dumps({"notes": notes, "follow": []})
            elif "For EACH numbered provision" in user:
                content = json.dumps({"decisions": [{"id": "L1", "applies": "yes", "why": "CSF company",
                                                     "changes": ["L2"]}]})
            else:
                content = "Member approval is needed [s 738ZK]."
            return {"message": {"content": content}}

        model = rb.Model("m", "http://fake", 16384, chat_fn=fake_chat)
        rec = rb.run_question(model, doc, "Can our Pty Ltd lend money to a director? Member approval?",
                              300_000, 600, mode="law")
        self.assertEqual(rec["mode"], "law")
        self.assertTrue(rec["law_sheet"])
        self.assertEqual(rec["decisions"][0]["changes"], ["L2"])
        final_prompt = prompts[-1]
        self.assertIn("Chapter 2E applies to a proprietary company", final_prompt)
        self.assertIn("L1: applies yes", final_prompt)
        self.assertNotIn("MODEL COMMENTARY", final_prompt)
        self.assertNotIn("MODEL COMMENTARY", prompts[-2])


class HandoffQualityTests(unittest.TestCase):
    TEXT = ("(1) Despite subsection 250N(1), a public company registered under this Part must hold "
            "its first AGM after registration in the calendar year of its registration.\n"
            "(2) An offence based on subsection (1) is an offence of strict liability.\n")

    def test_paraphrase_snaps_to_real_sentence(self):
        overlap, sent = rb.closest_sentence(self.TEXT, "company registered under this Part must hold first AGM in calendar year of registration")
        self.assertGreaterEqual(overlap, rb.SNAP_MIN_OVERLAP)
        self.assertTrue(sent.startswith("(1) Despite subsection 250N(1)"))

    def test_irrelevant_notes_are_recognised(self):
        self.assertTrue(rb.IRRELEVANT.search("This section does not mention pornography blocking."))
        self.assertFalse(rb.IRRELEVANT.search("Chapter 2E applies to the company."))

    def test_every_section_keeps_one_note_before_extras(self):
        notes = [{"ref": "s 1", "quote": f"q{i} words here", "note": "n", "verified": True} for i in range(6)]
        notes.append({"ref": "s 601BR", "quote": "", "note": "first AGM in calendar year", "verified": False})
        kept = rb.prioritise_notes(notes, {"s 1": 0, "s 601BR": 30}, budget_chars=len(rb.render_notes(notes[:2] + notes[-1:])))
        self.assertIn("s 601BR", [n["ref"] for n in kept])


class LocationTests(unittest.TestCase):
    def test_group_titles_join_wrapped_lines(self):
        text = "DIVISION C—DEPARTMENT OF DEFENSE APPROPRIATIONS\nACT, 2021\nDIVISION E—FINANCIAL SERVICES AND GENERAL\nGOVERNMENT\n"
        titles = rb.group_titles(text)
        self.assertEqual(titles[("division", "E")], "Financial Services And General Government")
        self.assertIn(("division", "C"), titles)


class OverrideKindTests(unittest.TestCase):
    def test_kinds(self):
        self.assertIn("wins", rb.override_kind("Notwithstanding any other terms of this contract, the Contractor shall not assign"))
        self.assertIn("those win", rb.override_kind("Subject to section 5, the company may"))
        self.assertIn("condition", rb.override_kind("This section does not apply to a proprietary company"))

    def test_example_refs_come_from_the_document(self):
        self.assertEqual(rb.example_refs([{"ref": "52.232-12~2"}, {"ref": "32.802"}]), "[52.232-12] or [32.802]")


class Round3Tests(unittest.TestCase):
    def test_check_flags_unknown_refs_and_underived_amounts(self):
        sheet = [{"ref": "EE:207", "law": "the credit is 70 percent of qualified wages, up to $10,000 per quarter"}]
        doc = FakeDoc()
        ok = rb.check_answer("The credit is $7,000 per employee [EE:207].", "q", sheet, doc)
        self.assertEqual(ok, [])
        bad = rb.check_answer("The cap is $6,000 [s 208].", "q", sheet, doc)
        self.assertEqual(len(bad), 2)

    def test_check_flags_wrong_percentage_arithmetic(self):
        self.assertEqual(rb.wrong_percent_sums("The maximum is $7,000 ($10,000 cap x 70% rate)."), [])
        self.assertEqual(rb.wrong_percent_sums("$6,000 (wage cap) × 40% (credit rate) = **$2,400**."), [])
        self.assertEqual(len(rb.wrong_percent_sums("70% of wages up to $10,000 = $5,000 per employee")), 1)
        self.assertEqual(rb.wrong_percent_sums("The CFO says $5,000; the rate is 70%."), [])

    def test_rare_definitions_used_in_limiting_law_come_first(self):
        doc = FakeDoc()
        doc.text = ("financial year means a year. " * 50 + "second transitional period means 1 July 2026 to "
                    "30 June 2027. small company limited by guarantee means a company.")
        doc.nodes = [{"key": "s 1", "lines": [1, 2]}]
        doc.definitions = {"financial year": [(0, 0)], "second transitional period": [(0, doc.text.find("second"))],
                           "small company limited by guarantee": [(0, doc.text.find("small"))]}
        doc.where = lambda i: ""
        sheet = [{"ref": "s 1707B", "lines": [1, 2], "flag": True,
                  "law": "applies if the financial year commences during the second transitional period"},
                 {"ref": "s 45A", "lines": [1, 2], "flag": False, "law": "a small company limited by guarantee"}]
        got = [e["heading"] for e in rb.definition_entries(doc, sheet, 1)]
        self.assertEqual(got, ["Definition of 'second transitional period'"])

    def test_figure_passages_add_threshold_subsections(self):
        text = ("296B Climate\n(1) The statements must include matters.\n(2) This subsection applies if "
                "the consolidated revenue is $200 million or more and there are 250 or more employees.\n")
        extra = rb.figure_passages(text, ["(1) The statements must include matters."])
        self.assertEqual(len(extra), 1)
        self.assertIn("$200 million", extra[0])

    def test_definitions_found_in_text(self):
        text = "1707 Definitions\nIn this Part:\nsecond transitional period means the period that:\n(a) starts on 1 July 2026.\n"
        defs = rb.find_definitions(text, [0], ["1707 Definitions"])
        self.assertIn("second transitional period", defs)


class ConcordanceTests(unittest.TestCase):
    def test_only_listing_questions_get_concordance(self):
        doc = FakeDoc()
        doc.snippets = {}
        self.assertEqual(rb.concordance(doc, "Can we lend to a director?", {"search": ["director"]}, set()), [])

    def test_excerpts_are_used_for_reading(self):
        doc = FakeDoc()
        doc.snippets = {0: "short excerpt"}
        self.assertEqual(doc.read_text(0), "short excerpt")
        self.assertEqual(doc.node_size(0), len("short excerpt"))


class TruncatedExtractionTests(unittest.TestCase):
    def test_cut_off_json_keeps_complete_notes(self):
        doc = FakeDoc()
        i = doc.resolver.by_key["s 738ZK"]
        cut = ('{"notes": [{"ref": "s 738ZK", "quote": "Chapter 2E applies to a proprietary company", '
               '"note": "extends Chapter 2E"}, {"ref": "s 738ZK", "quote": "as if refer')

        def fake_chat(host, payload, timeout=None):
            return {"message": {"content": cut}}

        model = rb.Model("m", "http://fake", 16384, chat_fn=fake_chat)
        res = rb.extract(model, doc, "q?", [(i, 0, "x")], "")
        self.assertEqual(len(res["notes"]), 1)
        self.assertTrue(res["notes"][0]["verified"])
