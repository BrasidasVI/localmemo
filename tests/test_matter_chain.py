"""Following the matter map from a question to the law that overrides a clause, on made-up matters: laws
in three heading styles, and a matter with no law in it. Run: python -m unittest tests.test_matter_chain"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "tests"))

import build_index as bi  # noqa: E402
import chains  # noqa: E402
import chat  # noqa: E402
import matters  # noqa: E402
import memo_pipeline as mp  # noqa: E402
import research  # noqa: E402
import run_branches as rb  # noqa: E402

LEASE = """=== Document 1 (Contract / Agreement) ===
1. Rent. The tenant pays 900 pounds each month in advance.
2. Deposit. The landlord may keep the deposit if the tenant leaves early for any reason.
3. Garden. The tenant keeps the garden tidy and waters the 12 roses.
"""
NUMBERED = """=== Document 2 (Statute / Regulation) ===
Example Housing Act 1994
1. In this Part "deposit" means money held as security for a tenant's obligations.
2. A landlord must repair the roof within a reasonable time.
30 days is the usual period, and this line is prose, not a section.
3. A term that lets a landlord keep a deposit without proof of loss is of no effect.
4. No provision of this Part may be waived by agreement, as section 3 shows.
5. A landlord must give a tenant a copy of the lease. See section 9 of the Example Tax Act 1990.
"""
WORDED = NUMBERED.replace("\n1. ", "\nSection 1. ").replace("\n2. ", "\nSection 2. ").replace(
    "\n3. ", "\nSection 3. ").replace("\n4. ", "\nSection 4. ").replace("\n5. ", "\nSection 5. ")
NAMED = WORDED
for _n in range(1, 6):
    NAMED = NAMED.replace(f"\nSection {_n}. ", f"\nExample Housing Act 1994 Section {_n}\n")


def entries(law_ref):
    return {"entries": [
        {"id": "a", "topic": "Early departure and the deposit", "keywords": ["deposit", "leaves early"],
         "rule": {"ref": "Lease, clause 2", "summary": "The landlord may keep the deposit.",
                  "quote": "The landlord may keep the deposit if the tenant leaves early"},
         "modifiers": [{"ref": law_ref, "kind": "limit", "silent": True,
                        "effect": "Such a term has no effect without proof of loss.",
                        "quote": "keep a deposit without proof of loss is of no effect"}] if law_ref else [
                       {"ref": "Lease, clause 1", "kind": "condition", "silent": True,
                        "effect": "Rent is paid in advance.", "quote": "each month in advance"}]},
        {"id": "b", "topic": "Garden upkeep", "keywords": ["garden", "roses"],
         "rule": {"ref": "Lease, clause 3", "summary": "Keep the garden tidy.", "quote": "keeps the garden tidy"},
         "modifiers": []}]}


def make(corpus, v1):
    index = bi.build_from("contract", corpus, v1, matters.concepts_from_entries(v1["entries"]), doc_id="m-x")
    matters._anchor_concepts(index, v1["entries"], corpus)
    doc = rb.Doc.__new__(rb.Doc)
    doc._populate("m-x", corpus, index, v1, ruleset="contract", title="Lease dispute",
                  file_names={"1": "Lease.pdf", "2": "Example_Housing_Act.txt"})
    return doc


def model(relevant="no", search=()):
    def reply(host, payload, timeout=0):
        return {"message": {"content": json.dumps(
            {"concepts": [], "search": list(search), "relevant": relevant, "findings": [], "pointers": []})},
            "prompt_eval_count": 1, "eval_count": 1}
    return rb.Model("fake:1b", "http://127.0.0.1:1", 65536, chat_fn=reply)


class Chain(unittest.TestCase):
    Q = "Can the landlord keep the deposit?"

    def test_every_heading_style_reaches_the_law(self):
        for style, law in (("numbered", NUMBERED), ("worded", WORDED), ("named", NAMED)):
            with self.subTest(style):
                doc = make(LEASE + law, entries("Example Housing Act 1994, section 3"))
                key = lambda i: doc.nodes[i]["key"]  # noqa: E731
                self.assertEqual([n["key"] for n in doc.nodes if "§" in n["key"]], [f"D2:§{n}" for n in range(1, 6)])
                self.assertEqual(doc.resolver.laws, {"2": "example housing act 1994"})
                c = mp.map_chain(doc, self.Q)
                self.assertEqual([(key(x["node"]), key(x["via"])) for x in c["laws"]], [("D2:§3", "D1:2")])
                wide = {key(x["node"]): x["defines"] for x in c["wide"]}
                self.assertEqual(wide["D2:§1"], ["deposit"])
                self.assertIn("D2:§4", wide)
                self.assertNotIn("D2:§5", wide)

    def test_another_law_is_never_taken_for_this_one(self):
        r = make(LEASE + NUMBERED, entries("Example Housing Act 1994, section 3")).resolver
        self.assertEqual(r.resolve("section 3 of the Penal Code"), [])
        self.assertEqual(r.resolve("Example Tax Act 1990 section 3"), [])
        self.assertEqual(r.nodes[r.resolve("section 3 of the Example Housing Act")[0]]["key"], "D2:§3")
        self.assertEqual(r.nodes[r.resolve("clause 3")[0]]["key"], "D1:3")

    def test_linked_law_survives_a_no_from_the_local_model(self):
        doc = make(LEASE + NUMBERED, entries("Example Housing Act 1994, section 3"))
        memo = mp.render(doc, self.Q, mp.build(model("no"), doc, self.Q))
        self.assertIn("> A term that lets a landlord keep a deposit without proof of loss is of no effect.", memo)
        self.assertLess(memo.index("## Governing Provisions"), memo.index("## Provisions found"))

    def test_search_terms_find_a_chain_the_question_does_not_name(self):
        doc = make(LEASE + NUMBERED, entries("Example Housing Act 1994, section 3"))
        q = "Do I get my money back after moving out?"
        self.assertEqual(mp.map_chain(doc, q)["laws"], [])
        state = mp.build(model("no", search=["deposit", "security deposit"]), doc, q)
        self.assertEqual([doc.nodes[x["node"]]["key"] for x in state["chain"]["laws"]], ["D2:§3"])

    def test_a_law_pairs_the_readers_word_with_its_own(self):
        law = NUMBERED + ("6. No person shall ask about a tenant's nationality or residence status.\n"
                          "7. A letting agent may not record nationality or residence status.\n"
                          "8. This Part applies regardless of residence status.\n")
        doc = make(LEASE + law, entries("Example Housing Act 1994, section 3"))
        self.assertEqual(mp.paired_terms(doc, "Does my nationality matter?"), ["residence status"])
        self.assertEqual(mp.paired_terms(doc, "Can the landlord keep the deposit?"), [])

    def test_matter_without_a_law(self):
        doc = make(LEASE, entries(None))
        c = mp.map_chain(doc, self.Q)
        self.assertEqual((c["laws"], c["wide"]), ([], []))
        self.assertEqual([x["quote"] for x in c["documents"]], ["each month in advance"])
        memo = mp.render(doc, self.Q, mp.build(model("no"), doc, self.Q))
        self.assertNotIn("Related Statutory Provisions", memo)
        self.assertIn("### Rent is paid in advance.", memo)

    def test_finding_layout_label_section_quote(self):
        doc = make(LEASE, {"entries": []})
        i = doc.resolver.by_key["D1:2"]
        state = {"listing": False, "forms": [{"ref": "D1:2", "node": i, "part": 0, "relevant": True, "items": [],
                 "pointers": [], "findings": [{"quote": "The landlord may keep the deposit", "verified": True,
                                               "label": "Keeping the deposit"}]}]}
        memo = mp.render(doc, self.Q, state)
        at = [memo.index(x) for x in ("### Lease.pdf", "#### Keeping the deposit", "**2. Deposit**", "> The landlord may")]
        self.assertEqual(at, sorted(at))
        self.assertIn("#### Keeping the deposit\n\n**2. Deposit**", memo)


class WholeChains(unittest.TestCase):
    """Offer term -> agreement clause -> another clause -> law, joined from the map's pairs."""
    OFFER = "=== Document 1 (Contract / Agreement) ===\n1. Leaving bonus. If the tenant leaves early Homes will pay 500 pounds.\n"
    DEED = ("=== Document 2 (Contract / Agreement) ===\n1. Payment. The landlord pays 500 pounds once the tenant signs this deed.\n"
            "2. Release. The tenant gives up every claim to the deposit.\n3. Pets. No pets are allowed in the flat.\n")
    LAW = NUMBERED.replace("Document 2", "Document 3") + "6. Section 3 does not apply to a holiday let.\n"
    Q = "Must I sign the deed to get the leaving bonus?"

    def build(self, extra=()):
        def e(topic, ref, quote, *mods):
            return {"topic": topic, "keywords": [], "rule": {"ref": ref, "summary": topic, "quote": quote}, "modifiers": [
                {"ref": r, "quote": q, "effect": f, "kind": k, "silent": True} for r, q, f, k in mods]}
        return make(self.OFFER + self.DEED + self.LAW, {"entries": [
            e("Leaving bonus", "Document 1, clause 1", "If the tenant leaves early Homes, Ltd. will pay 500 pounds",
              ("Document 2, clause 1", "once the tenant signs this deed", "Payment now needs a signature.", "override")),
            e("Signing payment", "Document 2, clause 1", "The landlord pays 500 pounds once the tenant signs",
              ("Document 2, clause 2", "gives up every claim to the deposit", "Signing releases the deposit.", "condition")),
            e("Release", "Document 2, clause 2", "gives up every claim to the deposit",
              ("Example Housing Act 1994, section 3", "keep a deposit without proof of loss is of no effect", "Void without proof.", "limit")),
            *extra]})

    def test_pairs_become_one_chain_in_order_with_quotes(self):
        doc = self.build()
        found = chains.find(doc, self.Q)
        self.assertEqual([[doc.nodes[s["node"]]["key"] for s in c["steps"]] for c in found], [["D1:1", "D2:1", "D2:2", "D3:§3"]])
        memo = "\n".join(chains.render(doc, found))
        at = [memo.index(x) for x in ("#### 1. Leaving bonus", "#### 2. Signing payment", "#### 3. Release", "#### 4. Example Housing Act 1994 § 3")]
        self.assertEqual(at, sorted(at))
        at = [memo.index(x) for x in ("#### 1. Leaving bonus", "> The landlord pays 500 pounds once the tenant signs this deed.", "> The tenant gives up every claim to the deposit", "> A term that lets")]
        self.assertEqual(at, sorted(at))
        self.assertIn("| Void without proof. |\n", memo)
        self.assertNotIn("Homes, Ltd.", memo)                    # the text's words, not the restored name
        text = mp.bm.normalize_text(doc.text)
        for ln in memo.splitlines():
            if ln.strip().startswith("> "):
                self.assertIn(mp.bm.normalize_text(ln.strip()[2:]), text)

    def test_both_kinds_of_memo_show_it_and_quote_the_law_once(self):
        doc = self.build()
        for memo in (research.quotes(doc, self.Q)[0], mp.render(doc, self.Q, mp.build(model("no"), doc, self.Q))):
            self.assertIn("## Governing Provisions", memo)
            self.assertEqual(memo.count("> A term that lets"), 1)
            self.assertNotIn("## Related Statutory Provisions", memo)

    def test_the_laws_own_exception_is_shown(self):
        doc = self.build([{"topic": "Void deposit terms", "keywords": [], "rule": {
            "ref": "Example Housing Act 1994, section 3", "quote": "A term that lets a landlord keep a deposit"}, "modifiers": [
            {"ref": "Example Housing Act 1994, section 3", "kind": "exception", "effect": "Needs proof of loss.",
             "quote": "without proof of loss"}]}])
        self.assertIn("Exception: Needs proof of loss.", "\n".join(chains.render(doc, chains.find(doc, self.Q))))

    def test_unrelated_question_has_no_chain(self):
        self.assertEqual(chains.find(self.build(), "Are pets allowed?"), [])


class Labels(unittest.TestCase):
    def test_a_law_leads_with_its_section_and_its_reference_is_not_repeated(self):
        doc = make(LEASE + NAMED, {"entries": []})
        step = lambda **k: {"node": doc.resolver.by_key["D2:§3"], "topic": "", "law": True, **k}  # noqa: E731
        self.assertEqual(chains._label(doc, step(ref="Example Housing Act 1994, section 3")), "Example Housing Act 1994 § 3")
        self.assertEqual(chains._label(doc, step(name="Keeping a deposit")), "Example Housing Act 1994 § 3: Keeping a deposit")


class Lines(unittest.TestCase):
    def test_lines_are_counted_in_the_file_and_narrowed_to_the_quote(self):
        doc = make(LEASE + NUMBERED, {"entries": []})
        i = doc.resolver.by_key["D2:§3"]
        body = NUMBERED.split("\n", 1)[1].split("\n")
        a, b = mp.lines_of(doc, i, "without proof of loss is of no effect")
        self.assertEqual(a, b)
        self.assertIn("without proof of loss", body[a - 1])
        self.assertEqual(mp.lines_of(doc, i, "words that are not there"), mp.lines_of(doc, i))


class DocumentsAsked(unittest.TestCase):
    def setUp(self):
        self.doc = make(LEASE + NUMBERED, entries("Example Housing Act 1994, section 3"))

    def test_routing(self):
        for text, want in (("Do you have access to the Example Housing Act?", ["2"]), ("Can you see the lease?", ["1"]),
                           ("Do you have access to the Penal Code?", []), ("What documents do you have?", ["1", "2"]),
                           ("Do you have anything on deposits?", None), ("Can the landlord keep the deposit?", None),
                           ("Can you see whether the lease allows pets?", None)):
            self.assertEqual(chat.documents_asked(self.doc, text), want, text)

    def test_answer(self):
        self.assertIn("5 sections", chat.documents_answer(self.doc, ["2"]))
        self.assertIn("No document with that name", chat.documents_answer(self.doc, []))


class RefreshIndex(unittest.TestCase):
    def test_old_index_is_rebuilt_once_from_the_frozen_text(self):
        import hashlib
        text, v1 = LEASE + NUMBERED, entries("Example Housing Act 1994, section 3")
        with tempfile.TemporaryDirectory() as t:
            f = Path(t)
            (f / "corpus.txt").write_text(text, encoding="utf-8")
            (f / "corpus.json").write_text(json.dumps({"sha256": hashlib.sha256(text.encode()).hexdigest()}))
            (f / "map.json").write_text(json.dumps(v1))
            (f / "map.index.json").write_text('{"nodes": []}')
            self.assertTrue(matters.refresh_index(f, "m-x"))
            self.assertFalse(matters.refresh_index(f, "m-x"))
            self.assertIn("D2:§3", [n["key"] for n in rb.Doc.from_matter(f, "x").nodes])
            (f / "corpus.txt").write_text(text + "changed", encoding="utf-8")
            (f / "map.index.json").write_text('{"nodes": []}')
            self.assertFalse(matters.refresh_index(f, "m-x"))      # damaged: left for from_matter to report


if __name__ == "__main__":
    unittest.main()
