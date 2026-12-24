"""Control over redaction: files sent as is, the kept-as-written list, and editing a review without
the local model. No network: Savant is a scripted fake and the local name model a lookup table."""
import hashlib
import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))
import matters  # noqa: E402
import redact  # noqa: E402
from test_matters import ANSWER, Base, FakeNames, FakeSavant  # noqa: E402

AGREEMENT = ("The supplier, Alpha Corp, signs with the buyer, Beta Ltd, through the agent, Jo Smith, who works "
             "in Perth. Mail jo@alpha.example. The fee is $5,000 and the supplier, Alpha Corp, accepts it.\n")
STATUTE = ("Section 1. The Labor Commissioner, in Sacramento, may fine up to $10,000. "
           "See https://example.gov/rules. Zebulon Statute applies.\n")
NAMES = {"Alpha Corp": "ORGANISATION", "Beta Ltd": "ORGANISATION", "Jo Smith": "PERSON", "Perth": "PLACE",
         "Sacramento": "PLACE", "Labor Commissioner": "ORGANISATION", "Zebulon Statute": "ORGANISATION"}


class Raises:
    def __call__(self):
        raise AssertionError("the local name model must not be used")


class Control(Base):
    def setUp(self):
        super().setUp()
        self.m = self.new(matterNumber="MX-7731-A")
        self.mid = self.m["id"]
        matters._REAPPLYING.clear()
        self.names = FakeNames(NAMES)

    def tearDown(self):
        matters._REAPPLYING.clear()
        super().tearDown()

    def add(self, name, text):
        return matters.add_file(self.mid, name, text.encode(), None)[0]

    def prepare(self, factory=None):
        ev = []
        matters.begin_map(self.mid, "p")
        matters.run_prepare(self.mid, lambda k, **d: ev.append({"kind": k, **d}),
                            factory or (lambda: self.names), "fake-model")
        return ev

    def rev(self):
        return matters.current_review(self.mid)

    def prompt(self):
        return (self.rev()["_dir"] / "prompt.txt").read_text(encoding="utf-8")

    def edit(self, *ops, rid=None):
        return matters.reapply_review(self.mid, rid or self.rev()["review_id"], list(ops))

    def code(self, fn):
        with self.assertRaises(matters.MatterError) as cm:
            fn()
        return cm.exception.status


class SkipRedactionTest(Control):
    def setUp(self):
        super().setUp()
        self.a = self.add("agreement.txt", AGREEMENT)
        self.s = self.add("statute.txt", STATUTE)

    def skip(self, fid, value=True):
        return matters.set_file_redaction(self.mid, fid, value)

    def test_skipped_file_goes_as_is_and_the_model_never_reads_it(self):
        self.skip(self.s["id"])
        ev = self.prepare()
        self.assertEqual(ev[-1]["kind"], "review_ready", ev)
        prompt = self.prompt()
        self.assertIn(STATUTE.strip(), prompt)                         # verbatim, amounts and all
        self.assertNotIn("Alpha Corp", prompt)
        self.assertNotIn("Zebulon Statute", self.names.asked)
        self.assertNotIn("Sacramento", self.names.asked)
        self.assertIn("Alpha Corp", self.names.asked)
        files = {f["id"]: f for f in self.rev()["files"]}
        self.assertEqual((files[self.s["id"]]["redacted"], files[self.s["id"]]["replacements"]), (False, 0))
        self.assertTrue(files[self.a["id"]]["redacted"])
        summary = matters._review_summary(self.mid)
        self.assertEqual((summary["skippedFiles"], summary["skippedFileNames"]), (1, ["statute.txt"]))
        self.assertFalse([w for w in summary["warnings"] if "is sent as is" in w])      # nothing private in it

    def test_all_files_skipped_needs_no_local_model(self):
        self.skip(self.a["id"])
        self.skip(self.s["id"])
        ev = self.prepare(Raises())
        self.assertEqual(ev[-1]["kind"], "review_ready", ev)

    def test_send_uses_the_approved_bytes_with_the_skipped_file(self):
        self.skip(self.s["id"])
        rid = self.prepare()[-1]["reviewId"]
        client = FakeSavant(ANSWER)
        events = []
        rev = matters.begin_send(self.mid, "s", rid)
        matters.run_send(self.mid, rev, lambda k, **d: events.append({"kind": k, **d}), client)
        self.assertEqual(events[-1]["kind"], "done", events)
        self.assertEqual(len(client.prompts), 1)
        self.assertIn(STATUTE.strip(), client.prompts[0])
        self.assertNotIn("Jo Smith", client.prompts[0])

    def test_gate_does_not_read_skipped_text_but_still_checks_the_rest(self):
        m = matters.get(self.mid)
        r = redact.Redactor({"entities": [{"name": "Alpha Corp", "kind": "PARTY", "aliases": []}]})
        headers = matters.headers_for(m["files"])
        build = lambda bodies: matters.bm.build_slice_prompt(  # noqa: E731
            matters.TITLE, matters.join_corpus(headers, bodies), [])
        clean = ["Nothing private here.\n", "Pay $9,000 to a@b.example, see https://x.gov/a.\n"]
        problems, _ = matters.gate(m, r, build(clean), matters.TITLE, headers, clean, [False, True])
        self.assertEqual(problems, [])
        problems, _ = matters.gate(m, r, build(clean), matters.TITLE, headers, clean, [False, False])
        self.assertTrue(any("pattern still matches" in p for p in problems))
        leaky = ["Alpha Corp is here.\n", clean[1]]
        problems, _ = matters.gate(m, r, build(leaky), matters.TITLE, headers, leaky, [False, True])
        self.assertTrue(any("original value still present" in p for p in problems))

    def test_tampered_prompt_fails_the_integrity_check(self):
        m = matters.get(self.mid)
        r = redact.Redactor({})
        headers = matters.headers_for(m["files"])
        bodies = ["one\n", "two\n"]
        prompt = matters.bm.build_slice_prompt(matters.TITLE, matters.join_corpus(headers, bodies), [])
        problems, _ = matters.gate(m, r, prompt + "extra", matters.TITLE, headers, bodies, [False, False])
        self.assertIn("prompt does not match the prepared documents", problems)

    def test_warning_for_names_and_emails_in_a_skipped_file(self):
        matters.update(self.mid, matters.from_wire(
            {"entities": [{"name": "Acme Inc.", "kind": "PARTY", "aliases": []}]}, partial=True))
        f = self.add("memo.txt", "Acme Inc. wrote to ops@acme.example about MX-7731-A and $5,000 at https://a.example.\n")
        self.skip(f["id"])
        ev = self.prepare()
        w = [x for x in matters._review_summary(self.mid)["warnings"] if x.startswith("memo.txt is sent as is")]
        self.assertEqual(len(w), 1, ev)
        self.assertIn("2 names from your Redaction list", w[0])          # the entity and the matter number
        self.assertIn("1 email address", w[0])
        self.assertNotIn("amount", w[0])

    def test_file_name_warning_ignores_skipped_files(self):
        f = self.add("Labor Code.txt", "The Labor Code applies.\n")
        self.skip(f["id"])
        self.prepare()
        self.assertFalse([w for w in matters._review_summary(self.mid)["warnings"] if "Labor Code" in w])

    def test_toggle_changes_hash_drops_review_and_noop_keeps_it(self):
        h0 = matters.matter_hash(matters.get(self.mid), "x")
        self.prepare()
        self.assertIsNotNone(self.rev())
        self.skip(self.s["id"], False)                                  # no change
        self.assertIsNotNone(self.rev())
        m = self.skip(self.s["id"], True)
        self.assertIsNone(self.rev())
        self.assertEqual(m["map_status"], "needs_remap")
        self.assertNotEqual(h0, matters.matter_hash(m, "x"))
        self.assertTrue(matters.to_wire(m)["files"][1]["skipRedaction"])
        m = self.skip(self.s["id"], False)
        self.assertEqual(h0, matters.matter_hash(m, "x"))

    def test_toggle_errors(self):
        self.assertEqual(self.code(lambda: self.skip(self.s["id"], "yes")), 400)
        self.assertEqual(self.code(lambda: self.skip("f-" + "0" * 16)), 404)
        self.assertEqual(self.code(lambda: self.skip("nope")), 404)
        matters.ACTIVE[self.mid] = "job"
        self.assertEqual(self.code(lambda: self.skip(self.s["id"])), 409)
        matters.ACTIVE.clear()
        matters._REAPPLYING.add(self.mid)
        self.assertEqual(self.code(lambda: self.skip(self.s["id"])), 409)

    def test_hash_is_unchanged_for_a_matter_that_uses_neither_feature(self):
        m = matters.get(self.mid)
        old = hashlib.sha256(json.dumps({
            "files": [[f["sha256"], f["category"]] for f in m["files"]],
            "entities": json.dumps(m.get("entities", []), sort_keys=True),
            "matter_number": m.get("matter_number", ""), "names_model": "x",
            "pipeline": matters.PIPELINE_VERSION}, sort_keys=True).encode()).hexdigest()
        self.assertEqual(matters.matter_hash(m, "x"), old)
        m["never_redact"] = []
        self.assertEqual(matters.matter_hash(m, "x"), old)


class NeverRedactTest(Control):
    def setUp(self):
        super().setUp()
        self.add("agreement.txt", AGREEMENT)

    def patch(self, **body):
        return matters.update(self.mid, matters.from_wire(body, partial=True))

    def test_validation_and_wire(self):
        self.assertEqual(matters.get(self.mid)["never_redact"], [])
        m = self.patch(neverRedact=["Beta Ltd", "beta  ltd", "Acme"])
        self.assertEqual(matters.to_wire(m)["neverRedact"], ["Beta Ltd", "Acme"])
        self.assertEqual(self.code(lambda: self.patch(neverRedact="x")), 400)
        self.assertEqual(self.code(lambda: self.patch(neverRedact=["a"])), 400)
        m = self.patch(neverRedact=["jo@alpha.example", "$5,000"])          # any kind of value can be kept
        self.assertEqual(m["never_redact"], ["jo@alpha.example", "$5,000"])

    def test_matter_number_and_redaction_list_overlap_are_refused(self):
        self.patch(neverRedact=["mx-7731-a"])                             # the matter number too
        self.patch(neverRedact=["Beta Ltd"])
        ent = [{"name": "beta ltd", "kind": "PARTY", "aliases": []}]
        self.assertEqual(self.code(lambda: self.patch(entities=ent)), 422)
        self.patch(neverRedact=[])
        self.patch(entities=ent)
        self.assertEqual(self.code(lambda: self.patch(neverRedact=["Beta Ltd"])), 422)
        self.assertEqual(self.code(lambda: self.new(entities=ent, neverRedact=["Beta Ltd"])), 422)

    def test_a_found_name_on_the_list_is_not_redacted(self):
        self.patch(neverRedact=["Beta Ltd"])
        self.prepare()
        prompt = self.prompt()
        self.assertIn("Beta Ltd", prompt)
        self.assertNotIn("Alpha Corp", prompt)
        self.assertEqual(self.rev()["kept"], ["Beta Ltd"])
        self.assertIn(["Beta Ltd", "PARTY"], json.loads((self.rev()["_dir"] / "model_found.local.json").read_text()))

    def test_list_is_in_the_hash_and_drops_the_review_only_on_a_real_change(self):
        h0 = matters.matter_hash(matters.get(self.mid), "x")
        self.prepare()
        self.patch(neverRedact=[])
        self.assertIsNotNone(self.rev())                                # [] versus missing: no change
        m = self.patch(neverRedact=["Perth"])
        self.assertIsNone(self.rev())
        self.assertNotEqual(h0, matters.matter_hash(m, "x"))


class ReapplyTest(Control):
    def setUp(self):
        super().setUp()
        self.f = self.add("agreement.txt", AGREEMENT)
        self.prepare()
        self.first = self.rev()["review_id"]

    def test_keep_then_unkeep_a_model_found_name(self):
        m, unkept = self.edit({"op": "keep", "term": "Perth"})
        self.assertEqual((m["never_redact"], unkept), (["Perth"], []))
        self.assertNotEqual(self.rev()["review_id"], self.first)
        self.assertIn("Perth", self.prompt())
        self.assertEqual(self.rev()["kept"], ["Perth"])
        self.assertEqual(matters.get(self.mid)["map_status"], "awaiting_review")
        self.edit({"op": "unkeep", "term": "Perth"})
        self.assertNotIn("Perth", self.prompt())
        self.assertEqual(matters.get(self.mid)["never_redact"], [])
        self.assertEqual(self.names.asked.count("Perth"), 1)             # the model ran once, in prepare

    def test_old_review_id_can_no_longer_be_approved_or_edited(self):
        self.edit({"op": "keep", "term": "Perth"})
        self.assertEqual(self.code(lambda: matters.begin_send(self.mid, "s", self.first)), 409)
        self.assertEqual(self.code(lambda: self.edit({"op": "keep", "term": "Beta Ltd"}, rid=self.first)), 409)
        self.assertNotIn("Perth", "".join(matters.current_review(self.mid)["warnings"]))

    def test_approving_after_an_edit_sends_only_the_new_prompt(self):
        self.edit({"op": "keep", "term": "Perth"})
        client = FakeSavant(ANSWER)
        rev = matters.begin_send(self.mid, "s", self.rev()["review_id"])
        matters.run_send(self.mid, rev, lambda *a, **k: None, client)
        self.assertEqual(len(client.prompts), 1)
        self.assertIn("Perth", client.prompts[0])
        self.assertNotIn("Jo Smith", client.prompts[0])

    def test_keep_an_entity_with_aliases_promotes_an_alias(self):
        matters.update(self.mid, matters.from_wire({"entities": [
            {"name": "Alpha Corporation", "kind": "PARTY", "aliases": ["Alpha Corp"]}]}, partial=True))
        self.prepare()
        self.assertNotIn("Alpha Corp", self.prompt())
        self.edit({"op": "keep", "term": "Alpha Corporation"})
        ents = matters.get(self.mid)["entities"]
        self.assertEqual((ents[0]["name"], ents[0]["aliases"]), ("Alpha Corp", []))
        self.assertNotIn("Alpha Corp", self.prompt())                    # the spelling not kept stays hidden
        self.assertIn("Alpha Corporation", matters.get(self.mid)["never_redact"])

    def test_keep_a_list_entity_then_unkeep_redacts_it_again(self):
        matters.update(self.mid, matters.from_wire({"entities": [
            {"name": "Jo Smith", "kind": "PERSON", "aliases": []}]}, partial=True))
        self.prepare()
        self.edit({"op": "keep", "term": "Jo Smith"})
        self.assertIn("Jo Smith", self.prompt())
        self.assertEqual(matters.get(self.mid)["entities"], [])
        self.edit({"op": "unkeep", "term": "Jo Smith"})
        self.assertNotIn("Jo Smith", self.prompt())

    def test_unkeep_of_a_term_the_model_never_reported(self):
        self.patch_never(["agent", "Gamma Pty"])
        self.prepare()
        _, unkept = self.edit({"op": "unkeep", "term": "agent"}, {"op": "unkeep", "term": "Gamma Pty"})
        self.assertEqual(unkept, ["agent"])                             # "Gamma Pty" is in no file

    def patch_never(self, terms):
        matters.update(self.mid, matters.from_wire({"neverRedact": terms}, partial=True))

    def test_add_and_change_type(self):
        self.edit({"op": "add", "name": "agent", "kind": "OTHER"})
        self.assertIn("[OTHER_1]", self.prompt())
        self.edit({"op": "kind", "term": "Perth", "kind": "PARTY"})
        self.assertNotIn("[PLACE_", self.prompt())
        self.assertTrue(any(e["name"] == "Perth" and e["kind"] == "PARTY" for e in matters.get(self.mid)["entities"]))

    def test_merge_gives_one_placeholder_and_carries_aliases(self):
        self.edit({"op": "merge", "term": "Beta Ltd", "into": "Alpha Corp"})
        text = self.prompt()
        self.assertNotIn("Beta Ltd", text)
        ph = json.loads((self.rev()["_dir"] / "redaction_map.local.json").read_text())
        self.assertEqual(sorted(v for v in ph.values() if v in ("Alpha Corp", "Beta Ltd")), ["Alpha Corp"])
        ents = matters.get(self.mid)["entities"]
        self.assertEqual(ents, [{"name": "Alpha Corp", "kind": "PARTY", "aliases": ["Beta Ltd"]}])
        self.edit({"op": "merge", "term": "Perth", "into": "Alpha Corp"})
        self.assertEqual(matters.get(self.mid)["entities"][0]["aliases"], ["Beta Ltd", "Perth"])

    def test_edit_errors(self):
        for ops, status in [([{"op": "merge", "term": "Perth", "into": "perth"}], 400),
                            ([{"op": "merge", "term": "Perth", "into": "Nowhere"}], 400),
                            ([{"op": "kind", "term": "MX-7731-A", "kind": "PERSON"}], 422),
                            ([{"op": "merge", "term": "Perth", "into": "MX-7731-A"}], 422),
                            ([{"op": "explode", "term": "Perth"}], 400),
                            ([{"op": "keep"}], 400),
                            ([{"op": "keep", "term": "Perth", "x": 1}], 400),
                            ([{"op": "add", "name": "Foo", "kind": "NOPE"}], 400),
                            ([{"op": "add", "name": "F", "kind": "PERSON"}], 400),
                            ([], 400)]:
            with self.subTest(ops=ops):
                self.assertEqual(self.code(lambda: matters.reapply_review(self.mid, self.first, ops)), status)
        self.assertEqual(self.code(lambda: matters.reapply_review(self.mid, "nope", [{"op": "keep", "term": "Perth"}])), 400)
        self.assertEqual(self.rev()["review_id"], self.first)           # nothing changed
        self.assertEqual(matters.get(self.mid)["never_redact"], [])
        self.assertNotIn(self.mid, matters._REAPPLYING)

    def test_merging_into_an_alias_of_the_same_entity_is_refused(self):
        matters.update(self.mid, matters.from_wire({"entities": [
            {"name": "Alpha Corporation", "kind": "PARTY", "aliases": ["Alpha Corp"]}]}, partial=True))
        self.prepare()
        self.assertEqual(self.code(lambda: self.edit({"op": "merge", "term": "Alpha Corporation", "into": "Alpha Corp"})), 400)

    def test_no_review_and_legacy_review(self):
        (self.rev()["_dir"] / "model_found.local.json").unlink()
        self.assertEqual(self.code(lambda: self.edit({"op": "keep", "term": "Perth"})), 409)
        matters.discard_review(self.mid)
        self.assertEqual(self.code(lambda: self.edit({"op": "keep", "term": "Perth"}, rid=self.first)), 404)

    def test_edit_works_after_a_failed_send_and_clears_the_error(self):
        matters._set(self.mid, map_status="failed", map_error="boom")
        self.edit({"op": "keep", "term": "Perth"})
        m = matters.get(self.mid)
        self.assertEqual((m["map_status"], m["map_error"]), ("awaiting_review", None))

    def test_map_hash_is_not_touched_and_the_review_hash_is_new(self):
        matters._set(self.mid, map_hash="old-map")
        self.edit({"op": "keep", "term": "Perth"})
        m = matters.get(self.mid)
        self.assertEqual(m["map_hash"], "old-map")
        self.assertEqual(self.rev()["matter_hash"], matters.matter_hash(m, "fake-model"))

    def test_second_edit_works_and_the_new_preparation_is_complete(self):
        self.edit({"op": "keep", "term": "Perth"})
        self.edit({"op": "keep", "term": "Beta Ltd"})
        d = self.rev()["_dir"]
        for name in ("prompt.txt", "name_labels.local.json", "model_found.local.json", "names.local.json",
                     "spans.local.json", "redaction_map.local.json", "review.json"):
            self.assertTrue((d / name).is_file(), name)
        self.assertEqual(sorted(self.rev()["kept"]), ["Beta Ltd", "Perth"])
        self.assertEqual([p.name for p in (d.parent).iterdir() if p.is_dir()], [d.name])

    def test_a_gate_failure_changes_nothing(self):
        real = matters.gate
        matters.gate = lambda *a, **k: (["leak"], [])
        try:
            self.assertEqual(self.code(lambda: self.edit({"op": "keep", "term": "Perth"})), 422)
        finally:
            matters.gate = real
        self.assertEqual(self.rev()["review_id"], self.first)
        self.assertEqual(matters.get(self.mid)["never_redact"], [])
        self.assertNotIn(self.mid, matters._REAPPLYING)

    def test_a_matter_changed_in_between_is_refused_and_leaves_no_staged_folder(self):
        real = matters._stage_preparation

        def stage_then_change(mid, files, review):
            rid = real(mid, files, review)
            matters.update(mid, matters.from_wire({"description": "changed meanwhile"}, partial=True)) \
                if False else matters._set(mid, updated_at="2000-01-01T00:00:00Z")
            return rid
        matters._stage_preparation = stage_then_change
        try:
            self.assertEqual(self.code(lambda: self.edit({"op": "keep", "term": "Perth"})), 409)
        finally:
            matters._stage_preparation = real
        self.assertEqual(self.rev()["review_id"], self.first)
        self.assertEqual([p.name for p in (self.rev()["_dir"].parent).iterdir() if p.is_dir()], [self.first])
        self.assertNotIn(self.mid, matters._REAPPLYING)

    def test_a_failure_saving_the_matter_keeps_the_old_review_live(self):
        real = matters._save

        def boom(m):
            raise OSError("disk full")
        matters._save = boom
        try:
            with self.assertRaises(OSError):
                self.edit({"op": "keep", "term": "Perth"})
        finally:
            matters._save = real
        self.assertEqual(self.rev()["review_id"], self.first)
        self.assertEqual([p.name for p in (self.rev()["_dir"].parent).iterdir() if p.is_dir()], [self.first])
        self.assertNotIn(self.mid, matters._REAPPLYING)

    def test_nothing_else_can_run_while_a_review_is_being_updated(self):
        matters._REAPPLYING.add(self.mid)
        self.assertEqual(self.code(lambda: matters.begin_send(self.mid, "s", self.first)), 409)
        self.assertEqual(self.code(lambda: matters.begin_map(self.mid, "p")), 409)
        self.assertEqual(self.code(lambda: matters.discard_review(self.mid)), 409)
        self.assertEqual(self.code(lambda: matters.delete(self.mid)), 409)
        self.assertEqual(self.code(lambda: matters.add_file(self.mid, "x.txt", b"hello there", None)), 409)
        self.assertEqual(self.code(lambda: matters.remove_file(self.mid, self.f["id"])), 409)
        self.assertEqual(self.code(lambda: self.edit({"op": "keep", "term": "Perth"})), 409)


class ReviewWireTest(Control):
    def setUp(self):
        super().setUp()
        self.add("agreement.txt", AGREEMENT)
        self.s = self.add("statute.txt", STATUTE)
        matters.update(self.mid, matters.from_wire({"entities": [
            {"name": "Beta Ltd", "kind": "PARTY", "aliases": []}]}, partial=True))
        matters.set_file_redaction(self.mid, self.s["id"], True)
        self.prepare()
        self.fid = self.rev()["files"][0]["id"]

    def test_marks_have_a_source(self):
        out = matters.review_file(self.mid, self.fid)
        src = {m["canonical"]: m["source"] for m in out["marks"]}
        self.assertEqual(src["Beta Ltd"], "list")
        self.assertEqual(src["Alpha Corp"], "model")
        self.assertEqual(src["jo@alpha.example"], "pattern")
        self.assertEqual(src["$5,000"], "pattern")
        self.assertTrue(out["file"]["redacted"])
        self.assertIsInstance(out["redacted"], str)

    def test_a_skipped_file_is_flagged_and_keeps_the_body_string(self):
        out = matters.review_file(self.mid, self.s["id"])
        self.assertFalse(out["file"]["redacted"])
        self.assertEqual((out["marks"], out["spans"]["left"]), ([], []))
        self.assertEqual(out["redacted"], out["original"])
        old = matters.MAX_COMPARE_CHARS
        matters.MAX_COMPARE_CHARS = 5
        try:
            big = matters.review_file(self.mid, self.s["id"])
        finally:
            matters.MAX_COMPARE_CHARS = old
        self.assertEqual((big["tooLarge"], big["file"]["redacted"]), (True, False))

    def test_matter_number_mark(self):
        f = self.add("note.txt", "Our ref is MX-7731-A and Jo Smith agrees.\n")
        self.prepare()
        out = matters.review_file(self.mid, f["id"])
        self.assertEqual({m["canonical"]: m["source"] for m in out["marks"]}["MX-7731-A"], "matter_number")

    def test_search_counts_skipped_files_separately(self):
        out = matters.search_review(self.mid, "Zebulon")
        by = {f["id"]: f for f in out["files"]}
        self.assertEqual((by[self.s["id"]]["redacted"], by[self.s["id"]]["skipped"]), (1, True))
        self.assertEqual(out["totals"], {"original": 1, "redacted": 0})
        self.assertEqual(out["asIsHits"], 1)
        out = matters.search_review(self.mid, "Alpha Corp")
        self.assertEqual((out["totals"], out["asIsHits"]), ({"original": 2, "redacted": 0}, 0))
        self.assertFalse(by[self.fid]["skipped"])


class RoutesTest(Control):
    @classmethod
    def setUpClass(cls):
        import server
        cls.server = server
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def req(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": f"127.0.0.1:{self.port}"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode()          # as a browser sends it
            h.update({"Content-Type": "application/json", "Content-Length": str(len(data))})
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        return r.status, (json.loads(raw) if raw else None)

    def test_file_patch_and_review_edit_routes(self):
        f = self.add("agreement.txt", AGREEMENT)
        base = f"/api/matters/{self.mid}"
        self.assertEqual(self.req("PATCH", f"{base}/files/{f['id']}", {"skipRedaction": "x"})[0], 400)
        self.assertEqual(self.req("PATCH", f"{base}/files/{f['id']}", {"skipRedaction": True, "x": 1})[0], 400)
        self.assertEqual(self.req("PATCH", f"{base}/files/f-{'0' * 16}", {"skipRedaction": True})[0], 404)
        st, out = self.req("PATCH", f"{base}/files/{f['id']}", {"skipRedaction": True})
        self.assertEqual((st, out["matter"]["files"][0]["skipRedaction"]), (200, True))
        self.req("PATCH", f"{base}/files/{f['id']}", {"skipRedaction": False})
        self.prepare()
        rid = self.rev()["review_id"]
        self.assertEqual(self.req("POST", f"{base}/review/edit", {"reviewId": rid})[0], 400)
        self.assertEqual(self.req("POST", f"{base}/review/edit", {"reviewId": rid, "ops": [{"op": "keep", "term": "x"}], "z": 1})[0], 400)
        self.assertEqual(self.req("POST", f"{base}/review/edit",
                                  {"reviewId": "0" * 24, "ops": [{"op": "keep", "term": "Perth"}]})[0], 409)
        self.assertEqual(self.req("POST", f"{base}/review/edit",
                                  {"reviewId": rid, "ops": [{"op": "kind", "term": "jo@alpha.example",
                                                             "kind": "PERSON"}]})[0], 422)
        st, out = self.req("POST", f"{base}/review/edit", {"reviewId": rid, "ops": [{"op": "keep", "term": "Perth"}]})
        self.assertEqual(st, 200, out)
        self.assertEqual(out["matter"]["neverRedact"], ["Perth"])
        self.assertNotEqual(out["review"]["reviewId"], rid)
        self.assertEqual(out["review"]["kept"], ["Perth"])
        self.assertEqual(out["unkeptUnredacted"], [])
        matters.discard_review(self.mid)
        self.assertEqual(self.req("POST", f"{base}/review/edit", {"reviewId": rid, "ops": [{"op": "keep", "term": "Perth"}]})[0], 404)

    def test_exact_redaction_routes(self):
        from urllib.parse import quote
        long = "Side  letter\n" + "of May " * 45 + "ends"
        self.add("a.txt", f"{long}\n{long.upper()}\nWrite to kay@Orlanda today.\n")
        base = f"/api/matters/{self.mid}"
        self.names = FakeNames({"Orlanda": "ORGANISATION"})
        self.prepare()
        st, out = self.req("GET", f"{base}/review")
        self.assertEqual((st, out["problems"], out["problemsMore"], out["exact"]), (200, [], 0, []))
        self.assertEqual([x["line"] for x in out["repaired"]], [5])
        st, out = self.req("GET", f"{base}/review/search?exact=1&q={quote(long)}")
        self.assertEqual((st, out["files"][0]["original"]), (200, 1))        # as written, not in capitals
        self.assertEqual(self.req("GET", f"{base}/review/search?exact=1&q=.")[0], 400)
        texts = [f"{i:03}" + "é" * 597 for i in range(150)]
        st, out = self.req("PATCH", base, {"exactRedactions": texts})
        self.assertEqual((st, out.get("exactRedactions")), (200, texts), str(out)[:200])
        self.assertEqual(self.req("PATCH", base, {"exactRedactions": ["x"]})[0], 400)


class KeepAnyValueTest(Control):
    """Every kind of redaction can be kept as written, and undone."""

    TEXT = ("Alpha Corp pays $500 now, $500 million later and $5,000 at 18 Tannery Lane. Mail jo@alpha.example "
            "about MX-7731-A.\n")

    def setUp(self):
        super().setUp()
        self.add("a.txt", self.TEXT)
        self.prepare()

    def send(self):
        client, ev = FakeSavant(ANSWER), []
        rev = matters.begin_send(self.mid, "s", self.rev()["review_id"])
        matters.run_send(self.mid, rev, lambda k, **d: ev.append({"kind": k, **d}), client)
        self.assertEqual(ev[-1]["kind"], "done", ev)
        return client.prompts[0]

    def test_keep_patterns_and_the_matter_number_then_send(self):
        for value in ("$500", "18 Tannery Lane", "jo@alpha.example", "MX-7731-A"):
            self.assertNotIn(value + " ", self.prompt())
        self.edit(*[{"op": "keep", "term": t} for t in ("$500", "18 Tannery Lane", "jo@alpha.example",
                                                        "MX-7731-A")])
        sent = self.send()
        self.assertIn("pays $500 now", sent)
        self.assertIn("at 18 Tannery Lane. Mail jo@alpha.example about MX-7731-A.", sent)
        self.assertNotIn("$500 million", sent)                          # a different amount
        self.assertNotIn("$5,000", sent)
        self.assertNotIn("Alpha Corp", sent)

    def test_unkeep_redacts_it_again_as_the_same_kind(self):
        before = self.prompt()
        self.edit({"op": "keep", "term": "$5,000"})
        _, unkept = self.edit({"op": "unkeep", "term": "$5,000"})
        self.assertEqual((unkept, self.prompt()), ([], before))

    def test_redacting_inside_a_kept_value_stops_keeping_it(self):
        self.edit({"op": "keep", "term": "jo@alpha.example"})
        self.edit({"op": "exact", "text": "alpha.example"})
        self.assertEqual(matters.get(self.mid)["never_redact"], [])
        self.assertNotIn("alpha.example", self.prompt())

    def test_keep_a_place_the_final_check_flagged_or_widened(self):
        self.names = FakeNames(LEAKY_NAMES)
        old = matters.REPAIR_ROUNDS
        self.addCleanup(setattr, matters, "REPAIR_ROUNDS", old)
        self.add("b.txt", LEAKY)
        self.prepare()                                                  # widened automatically
        self.edit({"op": "keep", "term": "kay@Orlanda"})
        self.assertIn("kay@Orlanda", self.prompt())
        self.assertNotIn("Borealis", self.prompt())
        matters.REPAIR_ROUNDS = 0                                       # now left for the user
        matters.update(self.mid, matters.from_wire({"neverRedact": []}, partial=True))
        self.prepare()
        self.assertTrue(matters._review_summary(self.mid)["blocked"])
        self.edit(*[{"op": "keep", "term": p["keepText"]} for p in self.rev()["problems"]])
        self.assertFalse(matters._review_summary(self.mid)["blocked"])
        sent = self.send()
        self.assertIn("kay@Orlanda", sent)
        self.assertIn("sam@Borealis", sent)


LEAKY = "Write to kay@Orlanda today.\nThe price is agreed.\nCall sam@Borealis about it.\n"
LEAKY_NAMES = {"Orlanda": "ORGANISATION", "Borealis": "ORGANISATION"}


class RecoverTest(Control):
    """A redaction the final check refuses is kept, and the user can finish it."""

    def setUp(self):
        super().setUp()
        self.names = FakeNames(LEAKY_NAMES)

    def repair(self, rounds):
        old = matters.REPAIR_ROUNDS
        matters.REPAIR_ROUNDS = rounds
        self.addCleanup(setattr, matters, "REPAIR_ROUNDS", old)

    def exact(self, text):
        return self.edit({"op": "exact", "text": text})

    def send(self, client):
        ev = []
        rev = matters.begin_send(self.mid, "s", self.rev()["review_id"])
        matters.run_send(self.mid, rev, lambda k, **d: ev.append({"kind": k, **d}), client)
        return ev

    def test_known_dead_ends_are_repaired(self):
        self.names = FakeNames({"Acme": "ORGANISATION", "Widgets": "ORGANISATION"})
        self.add("Document 1.pdf.txt", "Buy from Acme or Widgets.\nhelp@Acme now; follow @widgets. Then visit Acme.com.\n")
        self.add("Document 1.txt", "Nothing private.\n")
        ev = self.prepare()
        self.assertEqual((ev[-1]["kind"], ev[-1].get("blocked")), ("review_ready", None), ev)
        self.assertNotIn("acme", self.prompt().lower())
        self.assertNotIn("widgets", self.prompt().lower())

    def test_two_problems_fixed_one_at_a_time_then_sent(self):
        self.repair(0)
        self.add("a.txt", LEAKY)
        ev = self.prepare()
        self.assertEqual((ev[-1]["blocked"], ev[-1]["problems"]), (True, 2))
        for private in ("Orlanda", "Borealis"):
            self.assertNotIn(private, json.dumps(ev))
        rev = self.rev()
        self.assertFalse((rev["_dir"] / "prompt.txt").exists())
        self.assertIsNone(rev["prompt_sha256"])
        self.assertEqual(matters.get(self.mid)["map_status"], "awaiting_review")
        summary = matters._review_summary(self.mid)
        self.assertEqual((summary["blocked"], summary["problems"], summary["repaired"]), (True, 2, 0))
        self.assertEqual(self.code(lambda: matters.begin_send(self.mid, "s", rev["review_id"])), 409)
        matters.ACTIVE.clear()
        matters.recover_stale()                                         # as after a restart
        self.assertEqual(self.rev()["review_id"], rev["review_id"])
        asked = len(self.names.asked)
        self.exact(rev["problems"][0]["term"])
        left, = self.rev()["problems"]
        self.assertEqual(left["term"], "sam@Borealis")
        self.exact(left["lineText"])
        self.assertFalse(matters._review_summary(self.mid)["blocked"])
        client = FakeSavant(ANSWER)
        self.assertEqual(self.send(client)[-1]["kind"], "done")
        for private in ("Orlanda", "kay@", "Borealis", "sam@", "Call"):
            self.assertNotIn(private, client.prompts[0])
        self.assertEqual(len(self.names.asked), asked)

    def test_more_problems_than_are_listed(self):
        self.repair(0)
        words = [a + b for a in ("Alder", "Birch", "Cedar", "Maple", "Rowan", "Hazel") for b in
                 ("dorf", "gate", "mond", "vik", "stad", "holm", "wick", "borg", "ness")][:51]
        self.names = FakeNames({w: "ORGANISATION" for w in words})
        self.add("a.txt", "".join(f"Write to x@{w} today.\n" for w in words[:50]))
        self.add("b.txt", f"Write to x@{words[50]} today.\n")
        ev = self.prepare()
        self.assertEqual((ev[-1]["kind"], ev[-1].get("blocked"), ev[-1].get("problems")), ("review_ready", True, 51), ev)
        rev = self.rev()
        self.assertEqual((len(rev["problems"]), rev["problemsMore"]), (50, 1))
        self.edit(*[{"op": "exact", "text": p["term"]} for p in rev["problems"][:20]])
        self.edit(*[{"op": "exact", "text": p["term"]} for p in self.rev()["problems"][:30]])
        left, = self.rev()["problems"]
        self.assertEqual((left["file"], left["term"], self.rev()["problemsMore"]), ("b.txt", f"x@{words[50]}", 0))

    def test_a_fault_outside_the_documents_is_never_saved(self):
        self.repair(0)
        self.add("a.txt", LEAKY)
        self.prepare()
        before = self.rev()["review_id"]
        old = matters.gate
        self.addCleanup(setattr, matters, "gate", old)
        matters.gate = lambda *a, **k: (["the title is not the template: secret"], [])
        self.assertEqual(self.code(lambda: self.exact("kay@Orlanda")), 422)
        self.assertEqual(self.rev()["review_id"], before)
        self.assertEqual(matters.get(self.mid).get("exact_redactions") or [], [])
        ev = self.prepare()
        self.assertEqual(ev[-1]["kind"], "error")
        self.assertNotIn("secret", ev[-1]["text"])

    def test_a_clean_review_is_never_made_blocked(self):
        self.repair(0)
        self.add("a.txt", "Meet kay@Orlanda today.\n")
        self.names = FakeNames({})
        self.prepare()
        before = self.rev()["review_id"]
        self.assertEqual(self.code(lambda: self.edit({"op": "add", "name": "Orlanda", "kind": "PARTY"})), 422)
        self.assertEqual(self.rev()["review_id"], before)
        self.assertTrue((self.rev()["_dir"] / "prompt.txt").exists())

    def test_words_of_the_fixed_instructions_do_not_block(self):
        self.add("a.txt", "The Client gave JSON to the Client in Perth.\n")
        matters.update(self.mid, matters.from_wire({"exactRedactions": ["Client", "JSON", "in"]}, partial=True))
        ev = self.prepare()
        self.assertEqual((ev[-1]["kind"], ev[-1].get("blocked")), ("review_ready", None), ev)
        matters.update(self.mid, matters.from_wire({"exactRedactions": [], "entities": [
            {"name": "Client", "kind": "party", "aliases": []}]}, partial=True))
        ev = self.prepare()
        self.assertEqual((ev[-1]["kind"], ev[-1].get("blocked")), ("review_ready", None), ev)
        self.assertNotIn("Client gave", self.prompt())
        self.assertEqual(self.send(FakeSavant(ANSWER))[-1]["kind"], "done")

    def test_a_header_off_the_template_still_blocks(self):
        m = matters.get(self.mid)
        problems = matters.gate_frame(m, "x", matters.TITLE, ["=== Document 1: Kestrelwood ==="], [""])
        self.assertTrue(problems)

    def test_exact_redactions(self):
        a = self.add("a.txt", "Side  letter\nof May stays. Side letter.\n")
        b = self.add("b.txt", "The side  letter; Side  letter\nof May.\n")
        c = self.add("c.txt", "Side  letter\nof May.\n")
        matters.set_file_redaction(self.mid, c["id"], True)
        base = matters.matter_hash(matters.get(self.mid), "x")
        self.prepare()
        text = "Side  letter\nof May"
        self.exact(f"  {text}\n")
        self.assertEqual(matters.to_wire(matters.get(self.mid))["exactRedactions"], [text])
        self.assertNotEqual(matters.matter_hash(matters.get(self.mid), "x"), base)
        files = {f["id"]: matters.review_file(self.mid, f["id"]) for f in (a, b, c)}
        self.assertEqual(files[a["id"]]["redacted"], "[TEXT_1] stays. Side letter.\n")
        self.assertEqual(files[b["id"]]["redacted"], "The side  letter; [TEXT_1].\n")
        self.assertEqual(files[c["id"]]["redacted"], files[c["id"]]["original"])
        self.assertEqual([mk["source"] for mk in files[a["id"]]["marks"] if mk["kind"] == "TEXT"], ["exact"])
        counts = {f["id"]: f["original"] for f in matters.search_review(self.mid, text, exact=True)["files"]}
        self.assertEqual(counts, {a["id"]: 1, b["id"]: 1, c["id"]: 1})
        # put back into the approved text: the check before sending refuses it
        rev = self.rev()
        self.edit({"op": "unexact", "text": text})
        self.assertNotIn("[TEXT_1]", self.prompt())
        self.assertEqual(matters.matter_hash(matters.get(self.mid), "x"), base)
        self.assertEqual(rev["exact"], [text])

    def test_the_check_before_sending_covers_exact_redactions(self):
        self.add("a.txt", "The blue ledger is here.\n")
        self.prepare()
        self.exact("blue ledger")
        rev = matters.begin_send(self.mid, "s", self.rev()["review_id"])
        for name in [n for n in rev["_dir"].rglob("*") if n.is_file() and n.suffix == ".txt"]:
            name.write_text(name.read_text(encoding="utf-8").replace("[TEXT_1]", "blue ledger"), encoding="utf-8")
        client, ev = FakeSavant(ANSWER), []
        matters.run_send(self.mid, rev, lambda k, **d: ev.append({"kind": k, **d}), client)
        self.assertEqual((ev[-1]["kind"], client.prompts), ("error", []))

    def test_exact_limits(self):
        for bad in ("a", "x" * 5001, "...", 5, None, " \n "):
            self.assertEqual(self.code(lambda: matters._exact_text(bad)), 400, bad)
        self.assertEqual(matters._exact_text(" a\r\nb\x00 "), "a\nb")
        self.assertEqual(self.code(lambda: matters.validate_exact([f"{i:04}" + "x" * 4990 for i in range(21)])), 400)
        self.assertEqual(self.code(lambda: matters.validate_exact([f"n{i}" for i in range(201)])), 400)
        self.assertEqual(matters.validate_exact(["ab", "AB", "ab"]), ["ab", "AB"])

    def test_an_entry_that_matches_nothing_is_reported_by_number(self):
        self.add("a.txt", "The blue ledger is here.\n")
        matters.update(self.mid, matters.from_wire({"exactRedactions": ["blue", "green ledger"]}, partial=True))
        ev = self.prepare()
        warnings = [w for w in self.rev()["warnings"] if w.startswith("Exact redaction")]
        self.assertEqual(len(warnings), 1)
        self.assertIn("Exact redaction 2 ", warnings[0])
        self.assertNotIn("green ledger", json.dumps(ev))

    def test_a_review_from_before_this_change(self):
        self.add("a.txt", AGREEMENT)
        self.names = FakeNames(NAMES)
        self.prepare()
        path = self.rev()["_dir"] / "review.json"
        old = json.loads(path.read_text(encoding="utf-8"))
        for k in ("problems", "problemsMore", "repaired", "exact"):
            old.pop(k)
        path.write_text(json.dumps(old), encoding="utf-8")
        summary = matters._review_summary(self.mid)
        self.assertEqual((summary["blocked"], summary["problems"], summary["repaired"]), (False, 0, 0))
        self.edit({"op": "exact", "text": "signs with"})
        self.assertEqual(self.send(FakeSavant(ANSWER))[-1]["kind"], "done")

    def test_line_of_a_problem_ending_at_a_line_break(self):
        self.repair(0)
        self.add("a.txt", "Write to kay@Orlanda\nThe next line.\n")
        self.prepare()
        item, = self.rev()["problems"]
        self.assertEqual((item["line"], item["endLine"], item["lineText"]), (1, 1, "Write to kay@Orlanda"))


class LabelCacheTest(Control):
    def test_only_new_phrases_are_asked(self):
        self.add("a.txt", AGREEMENT)
        self.prepare()
        self.assertIn("Alpha Corp", self.names.asked)
        first = self.prompt()
        self.names.asked.clear()
        calls = []
        self.prepare(lambda: calls.append(1) or self.names)
        self.assertEqual((calls, self.names.asked, self.prompt()), ([1], [], first))
        self.add("b.txt", "The carrier, Zed Freight, is new.\n")
        self.names.labels = {**NAMES, "Zed Freight": "ORGANISATION"}
        self.prepare()
        self.assertEqual(self.names.asked, ["Zed Freight"])

    def test_other_model_or_broken_file_is_ignored(self):
        self.add("a.txt", AGREEMENT)
        self.prepare()
        self.assertTrue(len(matters._LabelCache.load(self.mid, "fake-model")))
        self.assertEqual(len(matters._LabelCache.load(self.mid, "other")), 0)
        (matters.MATTERS_DIR / self.mid / "labels.local.json").write_text("{", encoding="utf-8")
        self.assertEqual(len(matters._LabelCache.load(self.mid, "fake-model")), 0)
        self.assertEqual(self.prepare()[-1]["kind"], "review_ready")

    def test_unreadable_answers_are_not_kept(self):
        self.add("a.txt", AGREEMENT)
        self.names.chat = lambda *a, **k: "sorry"
        self.prepare()
        self.assertEqual(len(matters._LabelCache.load(self.mid, "fake-model")), 0)


class RestartFlagTest(unittest.TestCase):
    def test_flag(self):
        import server
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.py"
            f.write_text("1")
            old = server.CODE_FOLDERS, server._CODE_AT_START
            try:
                server.CODE_FOLDERS = (Path(d),)
                server._CODE_AT_START = server._code_state()
                self.assertFalse(server.environment()["restart_needed"])
                os.utime(f, (1, 1))
                self.assertTrue(server.environment()["restart_needed"])
            finally:
                server.CODE_FOLDERS, server._CODE_AT_START = old


if __name__ == "__main__":
    unittest.main()
