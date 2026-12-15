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


if __name__ == "__main__":
    unittest.main()
