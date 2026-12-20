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
        if low in self.labels and self.labels[low] == "GARBLED":
            return "not a label"                   # an unreadable answer: must count as PERSON
        if low in self.labels:
            return self.labels[low]
        words = set(low.replace(",", " ").split())
        for k, v in self.labels.items():
            if v in nc.IDENTIFIER and (k in low or (words and words <= set(k.replace(",", " ").split()))):
                return v                    # part of a name, or a phrase that contains one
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
    TEXT = ("Witnesses: Ángel Ruiz met Zoë Ødegaard; Jörg Müller-Öztürk, then O'Néill; "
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
        for s in ("Acme_Robotics_Offer_Summary.docx", "2024Acme_Robotics", "Mireille_Gölçük_CV.pdf",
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
        text = "Acme Robotics, Inc. hires. Acme Robotics pays. Acme Robotics Inc signs; ACME ROBOTICS, INC. signs."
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


class ReviewFindingsTest(unittest.TestCase):
    """Cases raised in the plan review."""

    def test_possessive_before_another_capitalised_word(self):
        text = "Under Mireille Dupont's Agreement the fee is due. The Customer's Chief Operating Officer signs."
        cands = nc.candidates(text)
        self.assertIn("Mireille Dupont", cands)
        self.assertNotIn("Mireille Dupont's Agreement", cands)
        out, r = run(text, LookupModel({"Mireille Dupont": "PERSON"}))
        self.assertNotIn("Dupont", out)

    def test_a_title_is_not_a_sentence_end(self):
        text = "Prices rose. Mr. Rose signed. Dr. Rose agreed."
        self.assertIn("Rose", nc.candidates(text))

    def test_gate_checks_short_names(self):
        r = redact.Redactor(None)
        r.add_names([("Zoë", "PERSON"), ("Ann", "PERSON")])
        self.assertTrue(r.check("Ann signed it."))
        self.assertTrue(r.check("Zoë signed it."))
        r2 = redact.Redactor(None)
        r2.add_names([("Commission", "PARTY")])
        self.assertEqual(r2.check(r2.redact("The Commission paid a commission.")), [])

    def test_short_name_arrives_before_the_full_name(self):
        r = redact.Redactor(None)
        r.add_names([("Pinecrest", "PARTY")])                      # document 1
        r.add_names([("Pinecrest Analytics, Inc.", "PARTY")])      # document 2
        out = r.redact("Pinecrest Analytics, Inc. and Pinecrest.")
        self.assertEqual(out, "[PARTY_1] and [PARTY_1].")

    def test_ambiguous_short_name_keeps_its_own_placeholder(self):
        r = redact.Redactor(None)
        r.add_names([("Acme Robotics", "PARTY"), ("Acme Foods", "PARTY"), ("Acme", "PARTY")])
        out = r.redact("Acme Robotics, Acme Foods and Acme.")
        self.assertEqual(len(set(r.table)), 3)
        self.assertNotIn("Acme", out)

    def test_generic_word_inside_a_company_name_is_not_redacted(self):
        text = 'Orrinvale Health Logistics Pty Ltd (the "Supplier") supplies. Health records are kept. Logistics matter.'
        out, r = run(text, LookupModel({"Orrinvale Health Logistics Pty Ltd": "ORGANISATION",
                                         "Health": "OTHER", "Logistics": "OTHER"}))
        self.assertNotIn("Orrinvale", out)
        self.assertIn("Health records", out)

    def test_defined_surname_of_a_person(self):
        text = 'This deed is made by Mireille Dupont ("Dupont"). Dupont pays the fee.'
        out, r = run(text, LookupModel({"Mireille Dupont": "PERSON", "Dupont": "DEFINED_TERM"}))
        self.assertNotIn("Dupont", out)
        self.assertEqual(r.check(out), [])

    def test_straight_and_curly_apostrophes(self):
        r = redact.Redactor({"entities": [{"name": "Siobhan O'Néill", "kind": "PERSON", "aliases": []}]})
        out = r.redact("Signed by Siobhan O’Néill.")
        self.assertNotIn("Néill", out)
        self.assertTrue(r.check("Signed by Siobhan O’Néill."))

    def test_decomposed_alias_matches_composed_text(self):
        r = redact.Redactor(None)
        r.add_names([(nfd("Zoë Ødegaard"), "PERSON")])
        out = r.redact("Zoë Ødegaard and " + nfd("Zoë Ødegaard"))
        self.assertEqual(set(r.table), {"[PERSON_1]"})
        self.assertNotIn("degaard", out)

    def test_known_name_inside_a_longer_word_does_not_split_a_phrase(self):
        matter = {"entities": [{"name": "Mark", "kind": "PERSON", "aliases": []}]}
        model = LookupModel({"Landmark Properties": "ORGANISATION"})
        found, _ = redact.model_identifiers("Landmark Properties leases the site.", model, matter)
        self.assertIn("Landmark Properties", model.asked)
        self.assertIn(("Landmark Properties", "PARTY"), found)

    def test_dotted_suffixes(self):
        r = redact.Redactor(None)
        r.add_names([("Pinecrest Pty. Ltd.", "PARTY"), ("Larkspur L.L.C.", "PARTY")])
        out = r.redact("Pinecrest Pty. Ltd., Pinecrest, Larkspur L.L.C. and Larkspur.")
        self.assertEqual(out, "[PARTY_1], [PARTY_1], [PARTY_2] and [PARTY_2].")
        self.assertTrue(redact.rk.is_suffix("L.L.C."))


class AgreedPlanCasesTest(unittest.TestCase):
    """Remaining cases from the agreed plan's test list."""

    def test_unicode_defined_term(self):
        self.assertIn("Ünterberg Holdings", nc.defined_terms('"Ünterberg Holdings" means the buyer group.'))

    def test_name_starting_with_a_digit(self):
        r = redact.Redactor(None)
        r.add_names([("3M", "PARTY")])
        self.assertEqual(r.redact("3M sent 3m_invoice.pdf"), "[PARTY_1] sent [PARTY_1]_invoice.pdf")

    def test_short_amount_does_not_block_other_text(self):
        r = redact.Redactor(None)
        r.redact("Pay $5 now.")
        self.assertEqual(r.check("A fee of [AMOUNT_1] applies; $5 is the rate."),
                         ["AMOUNT pattern still matches: '$5'"])        # the pattern, not the table value

    def test_whole_word_lowercase_check_for_defined_terms(self):
        text = 'The search tool ("Arc") is licensed. Arc runs nightly.'
        self.assertIn("Arc", nc.defined_terms(text))
        self.assertNotIn("Arc", nc.rule_kept_terms(nc.defined_terms(text), text))

    def test_cli_still_runs(self):
        import contextlib
        import io
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            doc, matter = Path(d) / "doc.txt", Path(d) / "matter.json"
            doc.write_text(FIXTURE, encoding="utf-8")
            matter.write_text(json.dumps({"entities": [{"name": "Acme Robotics, Inc.", "kind": "PARTY"}]}))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(nc.main([str(doc), str(matter), "--dry-run"]), 0)
        self.assertIn("KNOWN PARTY", buf.getvalue())

    def test_sentence_starts(self):
        self.assertNotIn("Overtime", nc.candidates("Overtime is paid weekly. All overtime needs approval."))
        self.assertNotIn("Overtime", nc.candidates("Rules:\n(a) Overtime is paid weekly; overtime is rare."))
        self.assertNotIn("Overtime", nc.candidates("Rules\n10.1 Overtime is paid weekly; overtime is rare."))
        self.assertIn("Rose", nc.candidates("Prices rose. J. Rose signed."))
        self.assertIn("Overtime", nc.candidates("Overtime is paid; overtime is rare.", {"overtime"}))

    def test_suffix_forms_share_one_placeholder(self):
        r = redact.Redactor(None)
        r.add_names([("Acme Robotics, Inc.", "PARTY"), ("Acme Robotics Pty. Ltd.", "PARTY"), ("Acme Robotics Inc", "PARTY")])
        out = r.redact("Acme Robotics, Inc.; Acme Robotics Pty. Ltd.; Acme Robotics Inc; Acme Robotics.")
        self.assertEqual(set(r.table), {"[PARTY_1]"})
        self.assertNotIn("Acme", out)

    def test_short_name_already_emitted_keeps_its_placeholder(self):
        r = redact.Redactor(None)
        r.add_names([("Pinecrest", "PARTY")])
        first = r.redact("Pinecrest pays.")                     # document 1 redacted first
        r.add_names([("Pinecrest Analytics, Inc.", "PARTY")])
        second = r.redact("Pinecrest Analytics, Inc. and Pinecrest.")
        self.assertEqual(first, "[PARTY_1] pays.")
        self.assertEqual(second, "[PARTY_2] and [PARTY_1].")
        self.assertEqual(r.check(first + second), [])

    def test_defined_short_names_share_the_placeholder(self):
        text = ('Pinecrest Analytics, Inc. ("Pinecrest") hires Mireille Dupont ("Dupont"). '
                "Pinecrest pays Dupont.")
        model = LookupModel({"Pinecrest Analytics, Inc.": "ORGANISATION", "Mireille Dupont": "PERSON",
                             "Pinecrest": "DEFINED_TERM", "Dupont": "DEFINED_TERM"})
        found, _ = redact.model_identifiers(text, model)
        self.assertTrue(all(isinstance(f, tuple) and len(f) == 2 for f in found))
        r = redact.Redactor(None)
        r.add_names(found)
        out = r.redact(text)
        self.assertEqual(out, '[PARTY_1] ("[PARTY_1]") hires [PERSON_1] ("[PERSON_1]"). [PARTY_1] pays [PERSON_1].')

    def test_matter_list_entity_is_not_relinked(self):
        r = redact.Redactor({"entities": [{"name": "Acme", "kind": "PARTY", "aliases": []}]})
        r.add_names([("Acme Robotics", "PARTY")])
        r.redact("Acme and Acme Robotics")
        self.assertEqual(sorted(r.table.values()), ["Acme", "Acme Robotics"])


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


DEFINED = {p: "DEFINED_TERM" for p in ("Agreement", "Separation Date", "Released Parties", "Confidential Information",
                                     "Effective Date", "Severance Period", "Business Day", "Business Days", "Company",
                                     "Employee", "Party", "Parties", "EEOC")}


def trial_model(default: str = "PERSON") -> "LookupModel":
    """The fixture's local model: right about the real names, wrong in the trial's ways, labels the
    agreement's defined terms DEFINED_TERM ("Acme" too, so the short-name rule is exercised), gives one
    unreadable answer, and calls everything else a person."""
    return LookupModel({**DEFINED, **TRUTH, **TRIAL_MISTAKES, "Acme": "DEFINED_TERM",
                        "Director of People": "GARBLED"}, default=default)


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
        # Defined terms, the trial's mistakes and true names labelled as such; the rest OTHER.
        st = agreement_stats(FIXTURE, trial_model(default="OTHER"))
        self.assertEqual(st["secrets_left"], [])
        self.assertEqual(st["ordinary_redacted"], 0)
        self.assertEqual(st["redactor"].check(st["out"]), [])
        self.assertIn("[PARTY_1]_Separation_Terms_v3.docx", st["out"])
        for term in ("Severance Period", "Effective Date", "Separation Date", "Confidential Information"):
            self.assertEqual(st["out"].count(term), FIXTURE.count(term), term)
        # one placeholder per entity: Acme (with "Acme", "ACME ROBOTICS, INC." and the file name), Mireille
        # Gölçük, Zoë D'Arcy-Ångström, Jörg Müller-Öztürk, Ángel Ruiz with his firm (one joined phrase,
        # see the plan's failure modes), Port Wenlow, Carraway County, Delaware and "State of Delaware" (two
        # phrases, two placeholders), and "Director of People", whose answer was unreadable and so counts
        # as a person.
        self.assertEqual(st["placeholders"], 10, st["redactor"].table)
        self.assertIn("Director of People", st["redactor"].table.values())

    def test_model_that_redacts_everything_unknown(self):
        # The pessimistic case: every phrase the model is unsure of counts as a person. Nothing leaks,
        # and the ordinary words and defined terms the rules keep never reach the model.
        model = trial_model()
        st = agreement_stats(FIXTURE, model)
        self.assertEqual(st["secrets_left"], [])
        self.assertEqual(st["ordinary_redacted"], 0)
        self.assertEqual(st["redactor"].check(st["out"]), [])
        for word in ("Employees", "Internet", "His", "Pacific Time", "US & Canada", "Commission", "Parties"):
            self.assertNotIn(word, model.asked)

    def test_decomposed_agreement(self):
        st = agreement_stats(nfd(FIXTURE), LookupModel({nfd(k): v for k, v in {**TRUTH, **TRIAL_MISTAKES}.items()}))
        self.assertEqual(st["secrets_left"], [])
        self.assertEqual(st["redactor"].check(st["out"]), [])


if __name__ == "__main__":
    unittest.main()
