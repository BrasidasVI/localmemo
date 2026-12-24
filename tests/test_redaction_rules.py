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


class StatesTest(unittest.TestCase):
    """Test 12: states, provinces and territories are redacted by default."""

    def test_keep_list_never_holds_a_state(self):
        import redaction_keep as rk
        for name in rk.STATE_NAMES | {c.lower() for c in rk.STATE_CODES}:
            self.assertFalse(rk.is_kept(name), name)
            self.assertFalse(rk.is_kept(name.upper()), name)
        for code in ("CO", "SA", "NV", "CT", "MT", "AG"):
            self.assertFalse(rk.is_suffix(code), code)

    def test_codes_in_addresses_reach_the_model(self):
        model = LookupModel({}, default="PLACE")
        redact.model_identifiers("Write to 4 Hill Road, Springfield, IL 62704 or to Sydney NSW 2000.", model)
        self.assertIn("IL", model.asked)
        self.assertIn("NSW", model.asked)
        self.assertIn("Sydney", model.asked)                    # not "Sydney NSW"

    def test_found_states_are_redacted_and_gated(self):
        text = ("Offices: Adelaide, SA 5000; Denver, CO 80202; Reno, NV 89501; Hartford, CT 06103. A Delaware "
                "company, governed by the laws of the State of Delaware.")
        model = LookupModel({"SA": "PLACE", "CO": "PLACE", "NV": "PLACE", "CT": "PLACE", "Delaware": "PLACE",
                             "State of Delaware": "PLACE"}, default="PLACE")
        out, r = run(text, model)
        for code in ("SA", "CO", "NV", "CT", "Delaware"):
            self.assertNotRegex(out, rf"\b{code}\b")
        self.assertIn("State of [PLACE_", out)                   # split: Delaware's own placeholder
        self.assertEqual(r.check(out), [])
        for left in ("Adelaide, SA 5000.", "Reno, NV 89501.", "Hartford, CT 06103.", "Denver, CO 80202."):
            self.assertTrue(r.check(left), left)

    def test_capitalised_words_that_look_like_codes(self):
        text = "In this Agreement, the Co-founder signs. On 1 January it starts.\nIN WITNESS WHEREOF\n"
        r = redact.Redactor(None)
        r.add_names([("IN", "PLACE"), ("ON", "PLACE"), ("CO", "PLACE")])
        self.assertEqual(r.redact("In this Agreement, the Co-founder signs. On 1 January it starts."),
                         "In this Agreement, the Co-founder signs. On 1 January it starts.")
        self.assertEqual(r.check("In this Agreement, the Co-founder signs. On 1 January it starts."), [])
        self.assertNotIn("IN", nc.candidates(text))

    def test_two_letter_suffix_still_joins_a_company(self):
        self.assertIn("Larkspur Robotics, SA", nc.candidates("Larkspur Robotics, SA signs."))
        r = redact.Redactor(None)
        r.add_names([("Larkspur Robotics, SA", "PARTY")])
        self.assertEqual(r.redact("Larkspur Robotics, SA and Larkspur Robotics."), "[PARTY_1] and [PARTY_1].")


class JoinedNamesTest(unittest.TestCase):
    """Test 13: one entity, one placeholder, also when two names are joined."""

    def test_two_people_split_when_one_is_found_alone(self):
        r = redact.Redactor(None)
        r.add_names([("Mireille Dupont and Zoë Ødegaard", "PERSON"), ("Zoë Ødegaard", "PERSON")])
        out = r.redact("Mireille Dupont and Zoë Ødegaard met. Later Zoë Ødegaard left; Mireille Dupont stayed.")
        self.assertEqual(out, "[PERSON_1] and [PERSON_2] met. Later [PERSON_2] left; [PERSON_1] stayed.")

    def test_single_occurrence_stays_whole(self):
        r = redact.Redactor(None)
        r.add_names([("Ángel Ruiz of Bellweather & Strand LLP", "PERSON")])
        self.assertEqual(r.redact("Ask Ángel Ruiz of Bellweather & Strand LLP."), "Ask [PERSON_1].")

    def test_ampersand_and_particles_never_split(self):
        r = redact.Redactor(None)
        r.add_names([("Bellweather & Strand LLP", "PARTY"), ("Bellweather", "PERSON"),
                     ("Ludwig van Beethoven", "PERSON"), ("Beethoven", "PERSON")])
        out = r.redact("Bellweather & Strand LLP; Ludwig van Beethoven; Beethoven.")
        self.assertNotIn("van", out)
        self.assertNotIn("&", out)
        self.assertEqual(r.check(out), [])
        r = redact.Redactor(None)
        r.add_names([("Save the Children", "PARTY"), ("Children", "PARTY")])
        self.assertEqual(r.redact("Save the Children helps."), "[PARTY_1] helps.")

    def test_matter_list_name_never_splits(self):
        matter = {"entities": [{"name": "Bank of Larkspur", "kind": "PARTY", "aliases": []}]}
        r = redact.Redactor(matter)
        r.add_names([("Larkspur", "PLACE")])
        self.assertEqual(r.redact("Bank of Larkspur"), "[PARTY_1]")

    def test_emitted_joined_name_stays_whole(self):
        r = redact.Redactor(None)
        r.add_names([("Ángel Ruiz of Bellweather & Strand LLP", "PERSON")])
        first = r.redact("Ángel Ruiz of Bellweather & Strand LLP signs.")
        r.add_names([("Ángel Ruiz", "PERSON")])
        second = r.redact("Ángel Ruiz of Bellweather & Strand LLP and Ángel Ruiz.")
        self.assertEqual(first, "[PERSON_1] signs.")
        self.assertEqual(second, "[PERSON_1] and [PERSON_2].")

    def test_generic_head_is_not_redacted(self):
        r = redact.Redactor(None)
        r.add_names([("Bank of Larkspur", "PARTY"), ("Larkspur", "PLACE")])
        self.assertEqual(r.redact("Bank of Larkspur, in Larkspur."), "Bank of [PLACE_1], in [PLACE_1].")


class RunTogetherTest(unittest.TestCase):
    """Test 14: names written without spaces."""

    def test_run_together_names(self):
        matter = {"entities": [{"name": "Acme Robotics", "kind": "PARTY", "aliases": []},
                               {"name": "Mireille Dupont", "kind": "PERSON", "aliases": []}]}
        r = redact.Redactor(matter)
        for s in ("AcmeRobotics", "acmerobotics.pdf", "OfferAcmeRobotics.docx", "MireilleDupont", "ACMEROBOTICS"):
            out = r.redact(f"See {s} now.")
            self.assertNotRegex(out.lower(), "acme|robotics|mireille|dupont", s)
            self.assertTrue(r.check(f"See {s} now."), s)
        out = r.redact(nfd("CaféAcmeRobotics.pdf"))
        self.assertNotRegex(out.lower(), "acme|robotics")

    def test_camel_case_edges_but_not_inside_words(self):
        r = redact.Redactor({"entities": [{"name": "Acme", "kind": "PARTY", "aliases": []},
                                          {"name": "Ann", "kind": "PERSON", "aliases": []}]})
        self.assertEqual(r.redact("AcmeOffer.docx"), "[PARTY_1]Offer.docx")
        text = "Acmeville Annual report for Joanne."
        self.assertEqual(r.redact(text), text)
        self.assertEqual(r.check(text), [])
        r = redact.Redactor({"entities": [{"name": "Zoe", "kind": "PERSON", "aliases": []}]})
        self.assertEqual(r.redact(nfd("Zoë")), nfd("Zoë"))       # "Zoe" is not "Zoë" written apart

    def test_model_hits_keep_whole_word_edges(self):
        model = LookupModel({"Mark": "PERSON", "Landmark Properties": "ORGANISATION"})
        redact.model_identifiers("Mark signed. Landmark Properties paid.", model)
        self.assertIn("Landmark Properties", model.asked)


class CombiningMarksTest(unittest.TestCase):
    """Test 15: combining marks outside U+0300-U+036F."""

    NAME = "Ra\u1dc4mona Ve\u1ab0lasquez"            # invented; U+1DC4 and U+1AB0 are outside U+0300-U+036F

    def test_candidate_is_not_cut(self):
        for text in (f"Signed by {self.NAME} today.", nfd(f"Signed by {self.NAME} today.")):
            self.assertIn(nfd(self.NAME) if text != f"Signed by {self.NAME} today." else self.NAME,
                          nc.candidates(text))
        self.assertEqual(redact._words(self.NAME), ["ra\u1dc4mona", "ve\u1ab0lasquez"])
        model = LookupModel({self.NAME: "PERSON"})
        out, r = run(f"Signed by {self.NAME} today.", model)
        self.assertEqual(out, "Signed by [PERSON_1] today.")

    def test_matter_listed_names_in_other_scripts(self):
        for name in (self.NAME, "राम शर्मा", "דָּוִד"):
            r = redact.Redactor({"entities": [{"name": name, "kind": "PERSON", "aliases": []}]})
            for text in (f"Signed by {name}.", unicodedata.normalize("NFD", f"Signed by {name}.")):
                self.assertEqual(r.redact(text), "Signed by [PERSON_1].", name)
                self.assertTrue(r.check(text), name)
        r = redact.Redactor({"entities": [{"name": "Zoe", "kind": "PERSON", "aliases": []}]})
        self.assertEqual(r.redact(nfd("Zoë")), nfd("Zoë"))       # "Zoe" is not "Zoë"


class AddressesTest(unittest.TestCase):
    """Test 16: street addresses outside English."""

    def test_international_addresses(self):
        for addr in ("8 Rue Émile Zola, 69003 Lyon", "12 rue de la Paix, 75002 Paris", "12 rue d'Amsterdam",
                     "Calle Mayor 5", "Via Roma, 10", "Rua das Flores nº 7", "Hauptstraße 12, 10115 Berlin",
                     "Königsallee 4", nfd("Königsallee 4"), "8 Gölçük Street", "5 Place Bellecour, 69002 Lyon"):
            r = redact.Redactor(None)
            out = r.redact(f"Notices go to {addr} today.")
            self.assertEqual(out, "Notices go to [ADDRESS_1] today.", addr)
            self.assertTrue(r.check(f"Notices go to {addr} today."), addr)

    def test_prose_is_not_an_address(self):
        for text in ("Send it via email on 5 May.", "Via email on 5 May.", "Calle is a word here.",
                     "The Street was busy.", "During 2025 the fee rises.", "Covering 10 sites.",
                     "Staff 10 place orders weekly.", "Sent via email.", "Covering 10 days of leave.",
                     "Send it to 8 Rue\nÉmile Zola."):
            self.assertEqual(redact.Redactor(None).redact(text), text)
        for text, want in (("8 Rue Émile Zola is the office.", "[ADDRESS_1] is the office."),
                           ("8 Rue Émile Zola. Notices go there.", "[ADDRESS_1]. Notices go there.")):
            self.assertEqual(redact.Redactor(None).redact(text), want)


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
        self.assertRegex(st["out"], r"\[PARTY_\d+\]_Separation_Terms_v3\.docx")
        for term in ("Severance Period", "Effective Date", "Separation Date", "Confidential Information"):
            self.assertEqual(st["out"].count(term), FIXTURE.count(term), term)
        # one placeholder per entity (10): Acme (with "Acme", "ACME ROBOTICS, INC." and the file name),
        # Mireille Gölçük, Zoë D'Arcy-Ångström, Jörg Müller-Öztürk, Ángel Ruiz, Bellweather & Strand LLP
        # (split from "Ángel Ruiz of Bellweather & Strand LLP"), Port Wenlow, Carraway County, Delaware (also
        # in "the State of Delaware"), and "Director of People", whose answer was unreadable and so counts
        # as a person.
        self.assertEqual(st["placeholders"], 10, st["redactor"].table)
        table = st["redactor"].table
        ruiz = next(ph for ph, v in table.items() if v == "Ángel Ruiz")
        firm = next(ph for ph, v in table.items() if v == "Bellweather & Strand LLP")
        delaware = next(ph for ph, v in table.items() if v == "Delaware")
        self.assertIn(f"{ruiz} of {firm}", st["out"])
        self.assertEqual(st["out"].count(ruiz), 2)
        self.assertIn(f"State of {delaware}", st["out"])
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


class OverlayTest(unittest.TestCase):
    def setUp(self):
        self.r = redact.Redactor({})
        self.ph = lambda v: self.r._placeholder(redact.TEXT, v)

    def apply(self, text, spans, ranges):
        """spans as (start, end, placeholder); checks that coverage only grows and restore is exact."""
        for s, e, ph in spans:
            self.r.table[ph] = text[s:e]
        full, out, pos = [], "", 0
        for s, e, ph in spans:
            out += text[pos:s]
            full.append((s, e, len(out), len(out) + len(ph), ph))
            out += ph
            pos = e
        red, new = redact.overlay(text, full, ranges, self.ph)
        self.assertEqual(self.r.restore(red), text)
        want = {i for s, e, _ in spans for i in range(s, e)} | {i for s, e in ranges for i in range(s, e)}
        self.assertLessEqual(want, {i for s, e, *_ in new for i in range(s, e)})
        for s, e, a, b, ph in new:
            self.assertEqual((red[a:b], self.r.table[ph]), (ph, text[s:e]))
        return red

    def test_overlay(self):
        t = "one two three four"
        two = [(4, 7, "[PARTY_9]")]
        self.assertEqual(self.apply(t, two, [(5, 6)]), "one [PARTY_9] three four")
        self.assertEqual(self.apply(t, two, [(2, 5)]), "on[TEXT_1] three four")
        self.assertEqual(self.apply(t, two, [(6, 13)]), "one [TEXT_2] four")
        self.assertEqual(self.apply(t, two, [(2, 5), (6, 9)]), "on[TEXT_3]hree four")
        self.assertEqual(self.apply(t, [], [(0, 3), (3, 7)]), "[TEXT_4] three four")
        self.assertEqual(self.apply(t, two, [(0, len(t))]), "[TEXT_5]")
        self.assertEqual(self.apply("a\nb\nc", [], [(0, 3)]), "[TEXT_6]\nc")
        self.assertEqual(self.apply("Jose\u0301 x", [], [(0, 5)]), "[TEXT_7] x")

    def test_text_values_are_exact(self):
        a, b = self.ph("ABC"), self.ph("abc")
        self.assertNotEqual(a, b)
        self.assertEqual(self.r.restore(f"{a} {b}"), "ABC abc")
        self.r.table["[URL_1]"] = "x.com"
        c = self.ph("see [URL_1]")
        self.assertEqual(self.r.restore(f"{c} [URL_1]"), "see [URL_1] x.com")
        self.assertEqual(self.r.restore("[PARTY_77] stays"), "[PARTY_77] stays")

    def test_leaks_exact_and_every_occurrence(self):
        self.ph("whatever")
        self.assertEqual(self.r.leaks("a [TEXT_1] b", ["TEXT", "_1"]), [])
        (_, where), = self.r.leaks("see blue ledger", ["blue ledger"])
        self.assertEqual(where, (4, 15))
        self.r = redact.Redactor({"entities": [{"name": n, "kind": "PARTY"}
                                               for n in ("Harriet Quill", "Zebulon Trask")]})
        text = "Harriet Quill. " * 250 + "Zebulon Trask."
        found = self.r.leaks(text)
        self.assertEqual(len({p for p, _ in found}), 2)
        self.assertGreater(len(found), 100)
        self.assertEqual(len(self.r.check(text)), 2)


class RepairPropertyTest(unittest.TestCase):
    """Whatever the names and their surroundings, self-repair or "redact the whole line" clears the check."""
    NAMES = ["Orlanda", "Harriet Quill", "Zoë Brandt", "Jose\u0301 Pena", "Smythe-Kettle", "Quillon"]
    AROUND = ["kay@{}", "{}.com", "eu.{}.org/p", "@{}.", "{}'s.com", "$5.com {}", "{}", "x@{}.", "({}.com)",
              "{}\n.com", "a@\n{}", "help@{},{}", "[{}].com", "\U0001f600 {}@b"]

    def test_property(self):
        import random
        import matters
        rng = random.Random(7)
        files = [{"id": "f-1", "name": "a.txt"}]
        blocked = 0
        for case in range(400):
            picked = rng.sample(self.NAMES, rng.randint(1, 3))
            body = "".join(rng.choice(["", " ", "\n", "and ", "see "]) + rng.choice(self.AROUND).replace(
                "{}", rng.choice(picked)) for _ in range(rng.randint(1, 6)))
            for rounds in (5, 0):
                r = redact.Redactor({"entities": [{"name": n, "kind": "PARTY"} for n in picked]})
                old, matters.REPAIR_ROUNDS = matters.REPAIR_ROUNDS, rounds
                try:
                    exact = []
                    for _ in range(30):
                        (red,), (spans,), _r = matters._redact_bodies(r, files, [body], [False], exact)
                        self.assertEqual(r.restore(red), body)
                        items, _more, _m = matters.gate_documents(r, files, [body], [red], [spans], [False], exact)
                        if not items or rounds:
                            break
                        blocked += 1
                        exact.append(items[0]["lineText"])
                finally:
                    matters.REPAIR_ROUNDS = old
                self.assertEqual(r.leaks(red, exact), [], (case, rounds, body, red))
        self.assertGreater(blocked, 20)


if __name__ == "__main__":
    unittest.main()
