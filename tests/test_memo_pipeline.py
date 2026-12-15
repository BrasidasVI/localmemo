import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "harness"))

import memo_dialogue as md  # noqa: E402
import memo_pipeline as mp  # noqa: E402


class MemoPipelineTests(unittest.TestCase):
    def test_split_units_respects_limit_and_keeps_text(self):
        text = "\n".join(f"({chr(97 + k)}) " + "word " * 300 for k in range(6))
        units = mp.split_units(text, 4000)
        self.assertTrue(all(len(u) <= 4000 for u in units))
        self.assertEqual("".join(units).replace("\n", "").replace(" ", ""), text.replace("\n", "").replace(" ", ""))

    def test_slice_marker_takes_paragraph_to_next_sibling(self):
        text = ("(a) Definitions. See paragraph (c) of this clause. (b) Scope. Words. "
                "(c) Reporting. (1) Within one business day report. (i) Detail. (d) Other. End.")
        got = mp._slice_marker(text, "(c)")
        self.assertTrue(got.startswith("(c) Reporting"))
        self.assertIn("(i) Detail", got)
        self.assertNotIn("(d) Other", got)

    def test_verify_quote_exact_and_snapped(self):
        text = "The Contractor shall report within one business day from the date of identification."
        self.assertEqual(mp.verify_quote(text, "report within one business day")[1], True)
        q, ok = mp.verify_quote(text, "The Contractor must report within one business day from the date")
        self.assertTrue(ok)
        self.assertIn("shall report", q)
        self.assertFalse(mp.verify_quote(text, "an invented sentence about something else entirely")[1])

    def test_parse_requests(self):
        reply = "Missing parts.\nREQUEST: 52.204-25(d)\n- REQUEST: search \"business days\" in Part 52\nANSWER later"
        self.assertEqual(md.parse_requests(reply), ["52.204-25(d)", "search \"business days\" in Part 52"])


if __name__ == "__main__":
    unittest.main()


class PhraseWindowTest(unittest.TestCase):
    def test_long_section_returns_the_quoted_definition(self):
        filler = "\n".join(f"Term {i} means something ordinary for the purposes of this part." for i in range(600))
        text = filler + "\nMicro-purchase threshold\nmeans $10,000, except (4) institutions of higher education.\n" + filler
        got = mp._phrase_window(text, '2.101 — the complete definition of "Micro-purchase threshold," every item')
        self.assertIsNotNone(got)
        self.assertIn("institutions of higher education", got)
        self.assertLessEqual(len(got), mp.SUPPLEMENT_SECTION_CHARS + 80)

    def test_no_quoted_phrase_gives_none(self):
        self.assertIsNone(mp._phrase_window("some text", "2.101 the whole definition"))


class LabelTest(unittest.TestCase):
    def test_topic_label_kept(self):
        self.assertTrue(mp.label_ok("Deadline to report covered telecom equipment", "within one business day"))

    def test_conclusions_dropped(self):
        q = "an entity must prepare a sustainability report for a financial year if"
        self.assertFalse(mp.label_ok("The CFO is correct that the company must report", q))
        self.assertFalse(mp.label_ok("A 40% drop fails the 25% threshold", "not less than a 25 percent reduction"))

    def test_number_must_be_in_quote(self):
        self.assertTrue(mp.label_ok("Three business day reporting deadline", "within 3 business days"))
        self.assertFalse(mp.label_ok("Reporting within 5 days", "within 3 business days"))
