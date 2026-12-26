"""Linked citations: where a quote is, the one-line summaries of unquoted sections, and the document route the
links open. Made-up documents. Run: .venv/bin/python -m unittest tests.test_links"""
from __future__ import annotations

import http.client
import json
import re
import sys
import threading
import unittest
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qs, quote, unquote

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / d) for d in ("app", "harness", "tests", "eval")]

import chains  # noqa: E402
import chat  # noqa: E402
import matters  # noqa: E402
import memo_pipeline as mp  # noqa: E402
import research  # noqa: E402
import run_branches as rb  # noqa: E402
import score_routed as sr  # noqa: E402
import server  # noqa: E402
from test_matter_ask import CONTRACT, SIDE_LETTER, Store, quoting_model  # noqa: E402
from test_matter_chain import LEASE, NAMED, entries, make  # noqa: E402

LINK = re.compile(r"\[((?:\\.|[^\]\\])*)\]\(#src=([^&)\s]+)&lines=(\d+)-(\d+)(?:&cols=(\d+)-(\d+))?\)")


def node(doc, key):
    return doc.resolver.by_key[key]


def plain(parts, ruleset="caa2021", title="Example Act"):
    """A public document of the given (key, part, label, text) sections."""
    text, nodes = "", []
    for key, part, label, body in parts:
        a = len(text)
        text += body + "\n"
        nodes.append({"key": key, "part": part, "label": label, "ctx": {}, "chars": [a, len(text)],
                      "lines": [text.count("\n", 0, a) + 1, text.count("\n")]})
    doc = rb.Doc.__new__(rb.Doc)
    doc.id = doc.ruleset = ruleset
    doc.title, doc.text, doc.nodes, doc.file_names, doc.map_hash = title, text, nodes, {}, None
    doc.line_starts = [0] + [m.end() for m in re.finditer("\n", text)]
    doc.files = doc._file_lines()
    by_key = {}
    for i, n in enumerate(nodes):
        by_key.setdefault(n["key"], i)
    doc.by_key, doc.resolver = by_key, SimpleNamespace(by_key=by_key, laws={})
    doc.located, doc.map_chains = [], []
    return doc


class Citation(unittest.TestCase):
    def test_the_address_decodes_to_the_key_and_the_label_is_escaped(self):
        for key in ("D1:§ 2.1/a", "s 292A", "W:Schedule 2 (b)"):
            doc = plain([(key, None, "7 Fees [draft] a_b <now>", "7 Fees\nPay on time.\nThen rest.")], title="My_File (v2) [x].txt")
            for q, lines in (("Pay on time.", (2, 2)), ("Pay on time. Then rest.", (2, 3)), ("", (1, 3))):
                m = LINK.fullmatch(mp.cite(doc, 0, q))
                self.assertEqual((unquote(m[2]), int(m[3]), int(m[4])), (key, *lines))
                self.assertTrue(m[1].startswith(r"My_File (v2) \[x\].txt, 7 Fees \[draft\] a_b \<now\>, line"), m[1])
        self.assertIn(", line 2](", mp.cite(doc, 0, "Pay on time."))

    def test_an_excerpt_runs_from_its_first_piece_to_its_last(self):
        body = "9 Notice\nOne notice must be sent.\nMiddle words go here now.\nThe second notice is final."
        doc = plain([("9", None, "9 Notice", body)])
        self.assertEqual(mp.lines_of(doc, 0, "… One notice must be sent. … The second notice is final. …(section continues; ask)"), (2, 4))

    def test_a_quote_inside_a_line_says_where_it_starts_and_ends(self):
        body = "9 Notice\n\U0001d11e One notice is sent. The next\none is final. Then nothing."
        doc = plain([("9", None, "9 Notice", body)])
        link = mp.cite(doc, 0, "The next one is final.")
        self.assertTrue(link.endswith("&lines=2-3&cols=23-13)"), link)
        self.assertTrue(mp.cite(doc, 0).endswith("&lines=1-3)"))

    def test_a_quote_across_two_parts_and_the_whole_section(self):
        doc = plain([("5", None, "5 Long", "5 Long\nFirst half of it"), ("5~2", 2, "5 Long", "goes on in the next part.\n"),
                     ("6", None, "6 Next", "6 Next\nOther.")])
        self.assertEqual(mp.lines_of(doc, 0, "half of it goes on in the next part"), (2, 3))
        self.assertEqual(mp.lines_of(doc, 1), (1, 3))                # the same from any part, no blank line at the end
        self.assertEqual(mp.cite(doc, 1), mp.cite(doc, 0).replace("5~2", "5"))


class Summary(unittest.TestCase):
    def test_map_first_then_effect_then_first_sentence_then_nothing(self):
        doc = make(LEASE + NAMED, entries("Example Housing Act 1994, section 3"))
        self.assertEqual(chains.about(doc, node(doc, "D1:2")), "The landlord may keep the deposit.")
        self.assertEqual(chains.about(doc, node(doc, "D2:§3")), "Such a term has no effect without proof of loss.")
        self.assertEqual(chains.about(doc, node(doc, "D2:§2")), "“A landlord must repair the roof within a reasonable time.”")
        self.assertEqual(chains.about(plain([("1", None, "1 Repealed", "1 Repealed\nNone.")]), 0), "")

    def test_a_whole_file_takes_only_an_entry_that_fits_the_question(self):
        doc = make(LEASE + NAMED, {"entries": []})
        root = node(doc, "D2")
        rule = lambda topic, s: {"entry": {"topic": topic, "rule": {"summary": s}}, "node": root, "mods": []}  # noqa: E731
        doc.located = [rule("roses", "Water the roses daily."), rule("chimney", "Sweep the chimney yearly.")]
        self.assertEqual(chains.about(doc, root, "Who sweeps the chimney?"), "Sweep the chimney yearly.")
        self.assertNotIn("yearly", chains.about(doc, root, "Is parking free?"))
        self.assertNotIn("roses", chains.about(doc, root, "Is parking free?"))

    def test_a_public_section_never_reads_a_map(self):
        doc = plain([("s 4", None, "4 Tolls", "4 Tolls\nEvery driver must pay the toll.")])
        doc.located = [{"entry": {"rule": {"summary": "From a map."}}, "node": 0, "mods": []}]
        self.assertEqual(chains.about(doc, 0), "“Every driver must pay the toll.”")

    def test_a_continuation_part_has_its_sections_summary(self):
        doc = plain([("5", None, "5 Long", "5 Long\nTolls are due daily. More."), ("5~2", 2, "5 Long", "The rest follows here.")])
        self.assertEqual(chains.about(doc, 1), chains.about(doc, 0))

    def test_first_sentences(self):
        for body, want in (
                ("3 Cites\n(a) See Sec. 4 of 12 U.S.C. Chapter 2 and No. 7 first. Then stop.",
                 "“See Sec. 4 of 12 U.S.C. Chapter 2 and No. 7 first.”"),
                ("3 Cites\n=x= *All* fees_ are [due] <now>. End.", r"“=x= \*All\* fees\_ are \[due\] \<now\>.”"),
                ("3 Cites\nChoose option a. Next one.", "“Choose option a.”"),
                ("3 Cites\nof tolls ..................... 12\n4 More ..... 13", ""),
                ("3 Cites\n" + "word " * 60, "“" + ("word " * 32)[:159].strip() + "…”")):
            got = chains.about(plain([("3", None, "3 Cites", body)]), 0)
            self.assertEqual(got, want)
            self.assertLessEqual(len(re.sub(r"\\", "", got)), chains.ABOUT + 3)

    def test_headers_never_leak(self):
        doc = make(LEASE + NAMED, {"entries": []})
        for i in range(len(doc.nodes)):
            self.assertNotIn("===", chains.about(doc, i))


class Memo(Store):
    def setUp(self):
        super().setUp()
        self.mid = self.matter([("msa.txt", CONTRACT), ("side.txt", SIDE_LETTER)])
        self.handle = f"matter:{self.mid}"
        self.doc = server.get_doc(self.handle)

    def check(self, memo, handle):
        """Every quote has its link, and the linked lines hold the quote."""
        blocks = [b for b in memo.split("\n\n")]
        quotes = [k for k, b in enumerate(blocks) if b.startswith("> ")]
        self.assertTrue(quotes)
        body = re.sub(r"## Related Provisions\n.*?(?=\n## |\Z)", "", memo, flags=re.S)
        self.assertEqual(len(LINK.findall(body)), len(quotes))       # one link for each quote
        for k in quotes:
            near = [m for b in blocks[max(k - 1, 0):k + 2] if not b.startswith(">") for m in LINK.findall(b)]
            self.assertTrue(near, blocks[k])
            words = mp.bm.normalize_text(" ".join(x.lstrip("> ") for x in blocks[k].splitlines())).strip("… ")
            found = []
            for _, key, a, b, c, d in near:
                got = server.document(handle, unquote(key), int(a), int(b) - int(a) + 1)
                self.assertEqual((got["first"], got["last"]), (int(a), int(b)))
                found.append(words in mp.bm.normalize_text("\n".join(got["lines"])))
                if c and found[-1]:                               # exactly the quote, from its first to its last word
                    rows = got["lines"]
                    rows[-1] = rows[-1][:int(d)]
                    rows[0] = rows[0][int(c):]
                    self.assertEqual(mp.bm.normalize_text("\n".join(rows)).strip(), words)
            self.assertTrue(any(found), blocks[k])

    def test_every_quote_links_to_its_own_lines(self):
        q = "Is the total liability capped?"
        self.check(research.quotes(self.doc, q)[0], self.handle)
        state = mp.build(quoting_model(), self.doc, q)
        self.check("\n".join(mp.render_body(self.doc, state)), self.handle)
        one = self.matter([("only.txt", CONTRACT)])
        self.check(research.quotes(server.get_doc(f"matter:{one}"), q)[0], f"matter:{one}")

    def test_a_public_document_links_too(self):
        doc = server.get_doc("far")
        self.check(research.quotes(doc, "When must a contractor report a cyber incident?")[0], "far")

    def test_a_fetched_section_links_too(self):
        body, _ = mp.supplement(quoting_model(), self.doc, "q", ["clause 9.1"], {"listing": False, "forms": []})
        self.check(body, self.handle)

    def test_related_provisions(self):
        memo = research.quotes(self.doc, "Is the total liability capped?")[0]
        head, tail = memo.split("## Related Provisions")
        rows = [ln for ln in tail.split("\n## ")[0].splitlines() if ln.startswith("- ")]
        keys = [LINK.search(r)[2] for r in rows]
        self.assertTrue(0 < len(rows) <= mp.RELATED)
        self.assertEqual(len(keys), len(set(keys)))
        self.assertFalse(set(keys) & {m[1] for m in LINK.findall(head)})
        for gone in ("Name one in a follow-up", "Next closest", "same part of that law"):
            self.assertNotIn(gone, memo)

    def test_related_order_and_parts_once(self):
        doc = plain([(str(n), None, f"{n} S", f"{n} S\nText of section {n}.") for n in range(1, 21)] +
                    [("20~2", 2, "20 S", "More of it.")])
        rows = mp.related(doc, [19, 20, 4, 3, *range(18)], {"4"})[2:-1]
        self.assertEqual([LINK.search(r)[2] for r in rows][:3], ["20", "5", "1"])
        self.assertEqual(len(rows), mp.RELATED)
        self.assertEqual(mp.related(doc, [3], {"4"}), [])

    def test_the_map_a_memo_was_written_from_is_kept(self):
        folder = self.tmp / "chat"
        chat.start(quoting_model(), self.doc, self.handle, "Is the total liability capped?", folder, "q", "fake:1b")
        self.assertTrue(self.doc.map_hash)
        self.assertEqual(json.loads((folder / "question.json").read_text())["map_hash"], self.doc.map_hash)
        entry = chat.followup(quoting_model(), self.doc, folder, "clause 9.1")
        self.assertEqual(entry["map_hash"], self.doc.map_hash)
        q = json.loads((folder / "question.json").read_text())
        self.assertEqual(server._matter_detail(q)["map_hash"], self.doc.map_hash)
        self.assertNotIn("map_hash", server._matter_detail({"doc": self.handle}))


class Route(Store):
    def setUp(self):
        super().setUp()
        long = "\n".join(f"Row {n} of the long file." for n in range(1, 1501))
        self.mid = self.matter([("msa.txt", CONTRACT), ("long.txt", long + "\n\n\n"), ("side.txt", SIDE_LETTER)])
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def get(self, key, query="", handle=None, route="document"):
        c = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1])
        c.request("GET", f"/api/{route}/{quote(handle or f'matter:{self.mid}', safe='')}/{quote(key, safe='')}{query}")
        r = c.getresponse()
        out = r.status, json.loads(r.read())
        c.close()
        return out

    def test_windows(self):
        s, d = self.get("D2")
        self.assertEqual((s, d["first"], d["last"], d["total"], d["title"]), (200, 1, 400, 1500, "long.txt"))
        self.assertEqual((d["section_label"], d["lines"][0]), ("", "Row 1 of the long file."))
        self.assertEqual(d["map_hash"], matters.get(self.mid)["map_hash"])
        for query, first, last in (("?from=1401", 1101, 1500), ("?from=99999&count=10", 1491, 1500), ("?from=-5&count=3", 1, 3),
                                   ("?from=2&count=5000", 2, 1001), ("?from=700&count=2", 700, 701)):
            d = self.get("D2", query)[1]
            self.assertEqual((d["first"], d["last"], len(d["lines"])), (first, last, last - first + 1), query)
            self.assertEqual(d["lines"][0], f"Row {first} of the long file.")
        for query in ("?count=0", "?count=-1", "?from=x", "?count=1.5", "?from="):
            self.assertEqual(self.get("D2", query)[0], 400, query)

    def test_only_its_own_file(self):
        doc = server.get_doc(f"matter:{self.mid}")
        for k, name in enumerate(("msa.txt", "long.txt", "side.txt"), 1):
            d = self.get(f"D{k}", "?from=1&count=1000")[1]
            self.assertFalse([ln for ln in d["lines"] if ln.startswith("=== ")])
            self.assertEqual(d["title"], name)
            self.assertTrue(d["lines"][-1].strip())
        self.assertEqual(self.get("D3")[1]["lines"], SIDE_LETTER.strip().split("\n"))
        for i, n in enumerate(doc.nodes):
            a, b = mp.lines_of(doc, i)
            self.assertTrue(1 <= a <= b <= doc.files[doc.file_of(i)][1] - doc.files[doc.file_of(i)][0] + 1, n["key"])

    def test_the_section_is_named_and_placed(self):
        d = self.get("D1:9.1")[1]
        self.assertEqual((d["key"], d["section"], d["section_label"], d["first"]), ("D1:9.1", [119, 119], "clause 9.1", 1))
        self.assertEqual(self.get("D1:9.1~2")[1]["key"], "D1:9.1")

    def test_refusals_match_the_source_route(self):
        self.assertEqual(self.get("D9:77"), (404, {"error": "not_found"}))
        self.assertEqual(self.get("D1", handle="other")[0], 404)
        for handle in ("matter:m-000000000000", f"matter:{self.mid}"):
            if handle.endswith(self.mid):
                matters.add_file(self.mid, "new.txt", b"1. NEW\n1.1 A new term.\n", "Contract / Agreement")
            a, b = self.get("D1", handle=handle), self.get("D1", handle=handle, route="source")
            self.assertEqual(a, b)
            self.assertIn(a[0], (404, 409))

    def test_damaged_matter(self):
        server._matter_docs.clear()
        (self.folder(self.mid) / "corpus.txt").write_text("changed", encoding="utf-8")
        self.assertEqual(self.get("D1")[0], 422)

    def test_public_document_and_a_key_with_a_slash(self):
        doc = plain([("A/1", None, "1 One", "1 One\nText."), ("2", None, "2 Two", "2 Two\nPart one."), ("2~2", 2, "2 Two", "Part two.")])
        with mock.patch.object(server, "get_doc", lambda d: doc):
            s, d = self.get("A/1", handle="far")
            self.assertEqual((s, d["key"], d["map_hash"], d["title"]), (200, "A/1", None, "Example Act"))
            self.assertEqual(self.get("2", handle="far")[1]["section"], [3, 5])


class Scoring(unittest.TestCase):
    def test_old_and_new_memos_score_the_same(self):
        old = ("## Related Passages\n\n**4.502 Policy** · lines 10–12 · [4.502]\n\n> Use it.\n\n"
               "## Next closest sections, not quoted\n\n- **9.1** · [9.104-1]\n")
        new = ("## Related Passages\n\n**4.502 Policy** · [FAR \\[2025\\], 52.204-21, lines 10–12](#src=4.502&lines=10-12)\n\n> Use it.\n\n"
               "## Related Provisions\n\n- “Be fit.” [FAR, 9.104-1, line 5](#src=9.104-1&lines=5-5)\n")
        args = (["4.502", "9.104-1"], ["Use it."], {}, set(), {"4.502", "9.104-1", "52.204-21"})
        self.assertEqual(sr.score(old, *args), sr.score(new, *args))
        self.assertEqual(sr.score(new, *args)[0], ["9.104-1"])


if __name__ == "__main__":
    unittest.main()
