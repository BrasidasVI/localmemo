"""The local model's name labels feed the redaction and the check before sending."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "harness"))
import redact  # noqa: E402

DOC = ("Master Supply Agreement between Acme Pty Ltd (Supplier) and Bluegum Foods (Buyer).\n"
       "Notices go to Priya Raman, Chief Operating Officer, at the Wollongong depot.\n"
       "The Supplier must comply with the Competition and Consumer Act.\n")
MATTER = {"entities": [{"name": "Acme Pty Ltd", "kind": "PARTY", "aliases": ["Acme"]}]}

TRUTH = {"Priya Raman": "PERSON", "Chief Operating Officer": "JOB_TITLE", "Wollongong": "PLACE",
         "Bluegum Foods": "ORGANISATION", "Competition and Consumer Act": "LEGAL_TERM"}


class FakeModel:
    """Labels by lookup; records what it was asked."""

    def __init__(self, broken=False):
        self.asked, self.broken = [], broken

    def chat(self, system, prompt, **kw):
        lines = [ln for ln in prompt.splitlines() if ln[:1].isdigit() and ". \"" in ln]
        phrases = [ln.split('"')[1] for ln in lines]
        self.asked += phrases
        if self.broken:
            return "not json"
        return json.dumps({"labels": [{"n": i + 1, "label": TRUTH.get(p, "OTHER")} for i, p in enumerate(phrases)]})


class ModelIdentifiersTest(unittest.TestCase):
    def test_identifiers_redacted_and_roles_kept(self):
        model = FakeModel()
        found, labels = redact.model_identifiers(DOC, model, MATTER)
        r = redact.Redactor(MATTER)
        r.add_names(found)
        out = r.redact(DOC)
        for name in ("Acme", "Priya Raman", "Wollongong", "Bluegum Foods"):
            self.assertNotIn(name, out)
        self.assertIn("Chief Operating Officer", out)
        self.assertIn("Competition and Consumer Act", out)
        self.assertEqual(r.check(out), [])

    def test_matter_list_and_defined_terms_not_sent_to_model(self):
        model = FakeModel()
        redact.model_identifiers(DOC, model, MATTER)
        self.assertFalse(any("Acme" in p for p in model.asked))
        self.assertNotIn("Supplier", model.asked)
        self.assertNotIn("Buyer", model.asked)

    def test_name_joined_to_a_listed_name_is_still_labelled(self):
        doc = "1.1 Marlow Health and Acme vary clause 9.1.\n"
        model = FakeModel()
        TRUTH["Marlow Health"] = "ORGANISATION"
        try:
            found, _ = redact.model_identifiers(doc, model, MATTER)
        finally:
            del TRUTH["Marlow Health"]
        self.assertIn("Marlow Health", model.asked)
        self.assertFalse(any("Acme" in p for p in model.asked))
        r = redact.Redactor(MATTER)
        r.add_names(found)
        out = r.redact(doc)
        self.assertNotIn("Marlow", out)
        self.assertEqual(r.check(out), [])

    def test_patterns_run_before_names(self):
        # The local model once labelled "ABN" and a street name as identifiers; redacting those first
        # split the pattern matches and left the ABN digits and the postcode in the outgoing text.
        doc = "Acme Pty Ltd (ABN 41 602 778 315) of 18 Tannery Lane, Smithfield NSW 2164 (Supplier)\n"
        r = redact.Redactor(MATTER)
        r.add_names([("ABN", "PARTY"), ("Tannery Lane", "PLACE"), ("Smithfield", "PLACE")])
        out = r.redact(doc)
        for leaked in ("41 602 778 315", "2164", "18 "):
            self.assertNotIn(leaked, out)
        self.assertIn("[ABN_1]", out)
        self.assertIn("[ADDRESS_1]", out)
        self.assertEqual(r.restore(out), doc.replace("Acme Pty Ltd", "Acme Pty Ltd"))
        self.assertEqual(r.check(out), [])

    def test_unreadable_answer_means_redact(self):
        found, labels = redact.model_identifiers(DOC, FakeModel(broken=True), MATTER)
        self.assertTrue(labels)
        self.assertTrue(all(v == "PERSON" for v in labels.values()))
        r = redact.Redactor(MATTER)
        r.add_names(found)
        self.assertNotIn("Chief Operating Officer", r.redact(DOC))

    def test_check_blocks_a_model_found_name_left_in_text(self):
        r = redact.Redactor(MATTER)
        r.add_names([("Priya Raman", "PERSON")])
        self.assertTrue(any("Priya Raman" in p for p in r.check("Call Priya Raman.")))


class BareDomainTest(unittest.TestCase):
    """A web address without "www." whose site name is a redacted name: one placeholder for all of it."""

    def test_whole_address_is_replaced(self):
        for text, address in (("Visit Docusign.com, click", "Docusign.com"),
                              ("See eu.docusign.com/a/b now", "eu.docusign.com/a/b"),
                              ("At my-Docusign.com.au.", "my-Docusign.com.au"),
                              ("Docusign.com", "Docusign.com")):
            r = redact.Redactor()
            r.add_names([("Docusign", "PERSON")])
            out, spans = r.redact_spans(text)
            self.assertEqual(out, text.replace(address, "[URL_1]"))
            self.assertEqual((r.check(out), r.restore(out)), ([], text))
            (a, b, c, d, ph), = spans
            self.assertEqual((text[a:b], out[c:d]), (address, ph))

    def test_name_of_several_words_and_other_uses(self):
        r = redact.Redactor()
        r.add_names([("Acme Robotics", "PARTY")])
        out = r.redact("Acme Robotics.com is run by Acme Robotics. Communications go there.")
        self.assertEqual(out, "[URL_1] is run by [PARTY_1]. Communications go there.")
        self.assertEqual(r.check(out), [])

    def test_long_rules_are_not_slow(self):
        r = redact.Redactor()
        r.add_names([("Docusign", "PARTY")])
        self.assertEqual(r.redact("a-" * 20000 + "- Docusign.com"), "a-" * 20000 + "- [URL_1]")


if __name__ == "__main__":
    unittest.main()
