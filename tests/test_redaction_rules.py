"""Rules that decide what is redacted: accented names, names inside file strings, ordinary words,
and one placeholder per entity. All names and text here are invented.

Each class matches one problem from docs/plans/redaction-rules.md. Every leak test also runs the
send-time gate (Redactor.check), which must flag whatever redaction would have replaced.
"""
import json
import sys
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
import name_classify as nc  # noqa: E402
import redact  # noqa: E402

FIXTURE = (ROOT / "tests" / "fixtures" / "redaction_agreement.txt").read_text(encoding="utf-8")


class LookupModel:
    """A local-model stand-in. Labels by lookup (case-insensitive). A phrase made only of words from a
    listed phrase gets that phrase's label, as a real model would label "Mireille" in a name.
    `default` is the label for anything else."""

    def __init__(self, labels: dict[str, str], default: str = "OTHER"):
        self.labels = {k.lower(): v for k, v in labels.items()}
        self.default = default
        self.asked: list[str] = []

    def label(self, phrase: str) -> str:
        low = phrase.lower()
        if low in self.labels:
            return self.labels[low]
        words = set(low.replace(",", " ").split())
        for k, v in self.labels.items():
            if words and words <= set(k.replace(",", " ").split()) and v in nc.IDENTIFIER:
                return v
        return self.default

    def chat(self, system, prompt, **kw):
        rows = [ln for ln in prompt.splitlines() if ln[:1].isdigit() and '. "' in ln]
        phrases = [ln.split('"')[1] for ln in rows]
        self.asked += phrases
        return json.dumps({"labels": [{"n": i + 1, "label": self.label(p)} for i, p in enumerate(phrases)]})


def run(text: str, model, matter: dict | None = None) -> tuple[str, redact.Redactor]:
    found, _ = redact.model_identifiers(text, model, matter)
    r = redact.Redactor(matter)
    r.add_names(found)
    return r.redact(text), r


def nfd(s: str) -> str:
    return unicodedata.normalize("NFD", s)


# ------------------------------------------------------------------ 1. accented names

class AccentedNamesTest(unittest.TestCase):
    TEXT = ("Witnesses: Ángel Ruiz met Zoë Ødegaard and Jörg Müller-Öztürk, then O'Néill and "
            "Zoë D'Arcy-Ångström signed. Mireille Gölçük agreed. ÉCOLE NOTES follow.")

    def test_candidates_keep_whole_accented_names(self):
        cands = nc.candidates(self.TEXT)
        for name in ("Ángel Ruiz", "Zoë Ødegaard", "Jörg Müller-Öztürk", "O'Néill", "Zoë D'Arcy-Ångström",
                     "Mireille Gölçük", "ÉCOLE NOTES"):
            self.assertIn(name, cands)

    def test_decomposed_accents_in_the_document(self):
        text = nfd(self.TEXT)
        cands = nc.candidates(text)
        self.assertIn(nfd("Mireille Gölçük"), cands)
        self.assertIn(nfd("Zoë Ødegaard"), cands)

    def test_accented_names_are_redacted_and_gated(self):
        model = LookupModel({"Ángel Ruiz": "PERSON", "Zoë Ødegaard": "PERSON", "Jörg Müller-Öztürk": "PERSON",
                             "O'Néill": "PERSON", "Zoë D'Arcy-Ångström": "PERSON", "Mireille Gölçük": "PERSON"})
        out, r = run(self.TEXT, model)
        for piece in ("Ángel", "Ruiz", "Zoë", "Ødegaard", "Jörg", "Müller", "Öztürk", "Néill", "D'Arcy",
                      "Ångström", "Gölçük", "Mireille"):
            self.assertNotIn(piece, out)
        self.assertEqual(r.check(out), [])

    def test_known_accented_name_in_decomposed_text(self):
        r = redact.Redactor({"entities": [{"name": "Mireille Gölçük", "kind": "PERSON", "aliases": []}]})
        text = "Signed by " + nfd("Mireille Gölçük") + " and MIREILLE GÖLÇÜK."
        out = r.redact(text)
        self.assertNotIn("Mireille", out)
        self.assertNotIn("MIREILLE", out)
        self.assertEqual(r.check(out), [])
        self.assertTrue(r.check("Signed by " + nfd("Mireille Gölçük")))     # the gate sees NFD too


# ------------------------------------------------------------------ 2. names inside file strings

class SeparatorTest(unittest.TestCase):
    MATTER = {"entities": [{"name": "Acme Robotics", "kind": "PARTY", "aliases": []},
                           {"name": "Mireille Gölçük", "kind": "PERSON", "aliases": []},
                           {"name": "Ann", "kind": "PERSON", "aliases": []}]}

    def test_known_names_inside_file_strings(self):
        r = redact.Redactor(self.MATTER)
        for s in ("Acme_Robotics_Offer_Key_Terms.docx", "2024Acme_Robotics", "Mireille_Gölçük_CV.pdf",
                  "Acme-Robotics", "acme_robotics.pdf", "ACME.ROBOTICS", "draft_Ann.txt"):
            out = r.redact(f"See {s} attached.")
            for word in ("Acme", "Robotics", "Mireille", "Gölçük", "Ann"):
                self.assertNotIn(word.lower(), out.lower(), (s, out))
            self.assertEqual(r.check(out), [], s)
            self.assertTrue(r.check(f"See {s} attached."), f"gate missed {s}")

    def test_no_match_inside_ordinary_words(self):
        r = redact.Redactor(self.MATTER)
        text = "The Annual review for Joanne at Acmeville and Roboticsworld."
        self.assertEqual(r.redact(text), text)
        self.assertEqual(r.check(text), [])


# ------------------------------------------------------------------ 3. ordinary words

class CaseRuleTest(unittest.TestCase):
    def test_found_organisation_matched_only_when_capitalised(self):
        r = redact.Redactor(None)
        r.add_names([("Larkspur Commission", "PARTY")])
        text = "The Larkspur Commission (LARKSPUR COMMISSION) files larkspur_commission_2023.pdf; a larkspur commission."
        out = r.redact(text)
        self.assertEqual(out.count("[PARTY_1]"), 3)
        self.assertIn("a larkspur commission.", out)
        self.assertEqual(r.check(out), [])

    def test_found_person_still_any_case(self):
        r = redact.Redactor(None)
        r.add_names([("Mireille Dupont", "PERSON")])
        out = r.redact("cc: mireille dupont; Mireille Dupont.")
        self.assertNotIn("dupont", out.lower())
        self.assertEqual(r.check(out), [])

    def test_matter_list_stays_any_case(self):
        r = redact.Redactor({"entities": [{"name": "Larkspur", "kind": "PARTY", "aliases": []}]})
        out = r.redact("larkspur and Larkspur")
        self.assertNotIn("arkspur", out)
        self.assertTrue(r.check("larkspur"))

    def test_saved_names_keep_their_mode(self):
        r = redact.Redactor({"entities": [{"name": "Larkspur", "kind": "PARTY", "aliases": []}]})
        r.add_names([("Pinecrest Commission", "PARTY")])
        out = r.redact("Larkspur, Pinecrest Commission; a pinecrest commission.")
        r2 = redact.Redactor.from_saved(json.loads(json.dumps(r.table)), json.loads(json.dumps(r.names)))
        self.assertEqual(r2.check(out), [])
        self.assertEqual(r2.redact("a pinecrest commission"), "a pinecrest commission")
        old = redact.Redactor.from_saved({}, [["Pinecrest Commission", "PARTY", "Pinecrest Commission"]])
        self.assertTrue(old.check("a pinecrest commission"))        # an old 3-field entry: strictest mode


class DefinedTermsTest(unittest.TestCase):
    def test_quoted_and_bracketed_definitions(self):
        for text in ('"Parties" means the Company and the Employee. The parties agree.',
                     "“Parties” means the Company and the Employee. The parties agree.",
                     'Between A and B (together, the "Parties"). The parties agree.',
                     'Between A and B (each a "Party" and together the "Parties"). A party may.'):
            defs = nc.defined_terms(text)
            self.assertTrue(nc.kept_by_rule("Parties", defs), text)
            self.assertTrue(nc.kept_by_rule("the Parties", defs), text)

    def test_plurals_both_ways(self):
        self.assertTrue(nc.kept_by_rule("Parties", {"Party"}))
        self.assertTrue(nc.kept_by_rule("Party", {"Parties"}))
        self.assertTrue(nc.kept_by_rule("Employees", {"Employee"}))
        self.assertTrue(nc.kept_by_rule("Copies", {"Copy"}))

    def test_defined_short_name_is_still_redacted(self):
        text = 'This deal is between Pinecrest Analytics, Inc. ("Pinecrest") and Mireille Dupont. Pinecrest pays.'
        model = LookupModel({"Pinecrest Analytics, Inc.": "ORGANISATION", "Mireille Dupont": "PERSON"})
        out, r = run(text, model)
        self.assertNotIn("Pinecrest", out)
        self.assertEqual(r.check(out), [])


class KeepListTest(unittest.TestCase):
    # The trial's false positives, in invented text. The model wrongly labels every one an identifier.
    WRONG = {"Employees": "ORGANISATION", "Representatives": "ORGANISATION", "Copies": "ORGANISATION",
             "Internet": "ORGANISATION", "His": "PERSON", "Pacific Time": "PLACE", "US & Canada": "PLACE",
             "Commission": "ORGANISATION", "EEOC": "ORGANISATION", "Governmental Agency": "ORGANISATION",
             "Parties": "ORGANISATION"}
    TEXT = ("Employees must return laptops. Representatives may attend. Copies are not kept. "
            "Internet access ends at 5 p.m. Pacific Time. His pay stops. Support covers the US & Canada. "
            "The Commission may investigate; the EEOC may too. Any Governmental Agency may ask. "
            "The Parties agree. All employees, representatives and copies of records are covered. "
            "Ask a governmental agency, or a federal, state or local agency; use the internet; a commission.")

    def test_trial_false_positives_are_kept(self):
        model = LookupModel(self.WRONG)
        out, r = run(self.TEXT, model)
        self.assertEqual(out, self.TEXT)
        for word in self.WRONG:
            self.assertNotIn(word, model.asked)

    def test_keep_list_needs_the_whole_phrase(self):
        import redaction_keep as rk
        self.assertTrue(rk.is_kept("the Commission"))
        self.assertTrue(rk.is_kept("PACIFIC TIME"))
        self.assertFalse(rk.is_kept("Larkspur Commission"))
        self.assertFalse(rk.is_kept("Pacific Time Logistics"))

    def test_no_given_names_on_the_keep_list(self):
        import redaction_keep as rk
        for name in ("Hope", "Rose", "Grant", "Mark", "May", "Bill", "Will", "Faith", "Joy", "Victoria",
                     "Georgia", "Austin", "Jordan", "Sydney", "Florence", "Chase", "Major", "King", "Price",
                     "Mireille", "Ann", "June", "April", "Ray", "Dean", "Bishop", "Lane", "Hunter"):
            self.assertFalse(rk.is_kept(name), name)

    def test_listed_name_beats_the_keep_list(self):
        matter = {"entities": [{"name": "Commission", "kind": "PARTY", "aliases": []}]}
        out, r = run("The Commission pays.", LookupModel({}), matter)
        self.assertNotIn("Commission", out)


class SentenceStartTest(unittest.TestCase):
    def test_capitalised_ordinary_word_at_sentence_start_is_dropped(self):
        text = "Hourly staff are paid weekly. Overtime is paid monthly. All overtime needs approval."
        self.assertNotIn("Overtime", nc.candidates(text))

    def test_a_name_used_mid_sentence_is_kept(self):
        text = "Prices rose sharply. Rose signed the deed. The deed was sent to Rose by post."
        self.assertIn("Rose", nc.candidates(text))

    def test_a_name_never_used_in_lowercase_is_kept(self):
        self.assertIn("Larkspur", nc.candidates("Larkspur signed. The deed was sent."))


# ------------------------------------------------------------------ 4. one entity, one placeholder

class OnePlaceholderTest(unittest.TestCase):
    def test_possessive_shares_the_placeholder(self):
        text = "Mireille Dupont's car belongs to Mireille Dupont. MIREILLE DUPONT’S keys too."
        out, r = run(text, LookupModel({"Mireille Dupont": "PERSON"}))
        self.assertEqual(out, "[PERSON_1]'s car belongs to [PERSON_1]. [PERSON_1]’S keys too.")
        self.assertEqual(len(r.table), 1)
        self.assertEqual(r.check(out), [])

    def test_company_suffix_shares_the_placeholder(self):
        text = "Acme Robotics, Inc. hires. Acme Robotics pays. Acme Robotics Inc and ACME ROBOTICS, INC. sign."
        out, r = run(text, LookupModel({"Acme Robotics, Inc.": "ORGANISATION", "Acme Robotics": "ORGANISATION",
                                        "Inc": "ORGANISATION"}))
        self.assertEqual(set(r.table), {"[PARTY_1]"}, r.table)
        self.assertNotIn("Acme", out)
        self.assertNotIn("ACME", out)
        self.assertEqual(r.check(out), [])

    def test_suffix_alone_is_never_a_name(self):
        r = redact.Redactor(None)
        r.add_names([("Inc", "PARTY"), ("LLC", "PARTY"), ("Pty Ltd", "PARTY")])
        self.assertEqual(r.names, [])


# ------------------------------------------------------------------ the synthetic agreement

TRUTH = {"Acme Robotics, Inc.": "ORGANISATION", "Acme": "ORGANISATION", "Mireille Gölçük": "PERSON",
         "Zoë D'Arcy-Ångström": "PERSON", "Ángel Ruiz": "PERSON", "Bellweather & Strand LLP": "ORGANISATION",
         "Jörg Müller-Öztürk": "PERSON", "Port Wenlow": "PLACE", "Carraway County": "PLACE", "Delaware": "PLACE"}
TRIAL_MISTAKES = {"Employees": "ORGANISATION", "Representatives": "ORGANISATION", "Copies": "ORGANISATION",
                  "Parties": "ORGANISATION", "Internet": "ORGANISATION", "His": "PERSON",
                  "Pacific Time": "PLACE", "US & Canada": "PLACE", "Commission": "ORGANISATION",
                  "EEOC": "ORGANISATION", "Equal Employment Opportunity Commission": "ORGANISATION"}
SECRETS = ("Acme", "ACME", "Mireille", "Gölçük", "Zoë", "D'Arcy", "Ångström", "Ángel", "Ruiz", "Bellweather",
           "Jörg", "Müller", "Öztürk", "Port Wenlow", "Carraway")
ORDINARY = ("employees", "Employees", "representatives", "Representatives", "Parties", "copies", "Copies",
            "governmental agency", "local agency", "Internet", "His or her", "Pacific Time", "US & Canada",
            "Commission", "EEOC")


def agreement_stats(text: str, model) -> dict:
    """Counts for the before/after comparison in the plan's report."""
    found, _ = redact.model_identifiers(text, model)
    r = redact.Redactor(None)
    r.add_names(found)
    out, spans = r.redact_spans(text)
    names = [s for s in spans if not s[4].startswith(("[AMOUNT", "[EMAIL", "[URL", "[PHONE", "[ADDRESS", "[ABN", "[ACCOUNT"))]
    return {"out": out, "redactor": r, "replacements": len(names),
            "placeholders": len({s[4] for s in names}),
            "ordinary_redacted": sum(text.count(w) - out.count(w) for w in ORDINARY),
            "secrets_left": [s for s in SECRETS if s in out or s in unicodedata.normalize("NFC", out)]}


class SyntheticAgreementTest(unittest.TestCase):
    def test_trial_like_model(self):
        st = agreement_stats(FIXTURE, LookupModel({**TRUTH, **TRIAL_MISTAKES}))
        self.assertEqual(st["secrets_left"], [])
        self.assertEqual(st["ordinary_redacted"], 0)
        self.assertEqual(st["redactor"].check(st["out"]), [])
        self.assertIn("[PARTY_1]_Separation_Terms_v3.docx", st["out"])
        # one placeholder per entity: Acme (and its suffix forms), 7 people, firm and places
        self.assertEqual(st["placeholders"], 9, st["redactor"].table)

    def test_model_that_redacts_everything_unknown(self):
        # The pessimistic case: every phrase the model is unsure of counts as a person. Nothing leaks.
        st = agreement_stats(FIXTURE, LookupModel({**TRUTH, **TRIAL_MISTAKES}, default="PERSON"))
        self.assertEqual(st["secrets_left"], [])
        self.assertEqual(st["redactor"].check(st["out"]), [])

    def test_decomposed_agreement(self):
        st = agreement_stats(nfd(FIXTURE), LookupModel({nfd(k): v for k, v in {**TRUTH, **TRIAL_MISTAKES}.items()}))
        self.assertEqual(st["secrets_left"], [])
        self.assertEqual(st["redactor"].check(st["out"]), [])


if __name__ == "__main__":
    unittest.main()
