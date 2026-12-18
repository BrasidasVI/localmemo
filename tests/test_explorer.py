"""Override Explorer: pairs from a map, locations, context windows, caching and the HTTP routes.

No network. The real committed public maps are used for counts; everything else is built in a temp folder.
"""
import http.client
import json
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "app"))
import build_map as bm  # noqa: E402
import explorer  # noqa: E402
import matters  # noqa: E402

FILE_A = ("1. Supply\nThe Supplier shall deliver the goods within 30 days of the order.\n"
          "2. Payment\nThe Cus-\ntomer shall pay ‘within 14 days’ of invoice.\n")
FILE_B = "Side letter\nThe Supplier shall deliver the goods within 30 days of the order.\nVaried: 45 days.\n"


def map_json(entries, **extra):
    return {"entries": entries, **extra}


def entry(eid, rule_quote, mods, **kw):
    return {"id": eid, "topic": "t " + str(eid), "keywords": ["k"],
            "rule": {"ref": "cl 1", "summary": "rule summary", "quote": rule_quote}, "modifiers": mods, **kw}


def mod(quote, kind="override", silent=True, ref="cl 9"):
    return {"ref": ref, "kind": kind, "effect": "changes it", "silent": silent, "quote": quote}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._old = (matters.MATTERS_DIR, explorer.MAPS_DIR, explorer.EXTRACT_DIR)
        matters.MATTERS_DIR = self.tmp / "matters"
        explorer.MAPS_DIR = self.tmp / "maps"
        explorer.EXTRACT_DIR = self.tmp / "extracted"
        explorer.MAPS_DIR.mkdir()
        explorer.EXTRACT_DIR.mkdir()
        for sid in list(explorer._public) + list(explorer._client):
            explorer.invalidate(sid)
        explorer._extracted.clear()

    def tearDown(self):
        matters.MATTERS_DIR, explorer.MAPS_DIR, explorer.EXTRACT_DIR = self._old
        for sid in list(explorer._public) + list(explorer._client):
            explorer.invalidate(sid)
        explorer._extracted.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def matter(self, files=(("MSA.txt", FILE_A), ("Side.txt", FILE_B)), data=None, status="mapped"):
        m = matters.create(matters.from_wire({"name": "Kestrelwood dispute"}, partial=False))
        for name, text in files:
            matters.add_file(m["id"], name, text.encode(), None)
        if data is not None:
            self.write_map(m["id"], data)
        m = matters.get(m["id"])
        m["map_status"] = status
        m["mapped_at"] = "2026-12-17T00:00:00Z"
        matters._save(m)
        return m["id"]

    def write_map(self, mid, data):
        raw = data if isinstance(data, str) else json.dumps(data)
        (matters._folder(mid) / "map.json").write_text(raw, encoding="utf-8")


# ------------------------------------------------------------------ grouping and shape

class GroupingTest(unittest.TestCase):
    def test_groups(self):
        want = {"override": "override", "exception": "override", "exclusion": "override",
                "alternative": "override", "limit": "limit", "condition": "limit", "requirement": "limit",
                "prohibition": "limit", "scope": "limit", "extension": "delay", "phase_in": "delay",
                "definition": "other", "cross_reference": "other", "procedure": "other"}
        for kind, group in want.items():
            self.assertEqual(explorer.group_of(kind), group, kind)

    def test_odd_kinds_are_other(self):
        for kind in (None, 3, "", "made_up", ["override"]):
            self.assertEqual(explorer.group_of(kind), "other")
        self.assertEqual(explorer.group_of(" Override "), "override")


class RealMapsTest(unittest.TestCase):
    def test_counts_and_ids(self):
        tot = silent = pairs = 0
        for sid in explorer.PUBLIC_IDS:
            d = explorer.load(sid)
            tot += d["stats"]["entries"]
            silent += d["stats"]["silent"]
            pairs += len(d["pairs"])
            ids = [p["id"] for p in d["pairs"]]
            self.assertEqual(len(ids), len(set(ids)))
            self.assertTrue(all(explorer.PAIR_ID.match(i) for i in ids))
            self.assertEqual([p["order"] for p in d["pairs"]], list(range(len(ids))))
            self.assertFalse(d["stale"])
            self.assertEqual(sum(d["stats"]["byGroup"].values()), len(ids))
        self.assertEqual((tot, pairs, silent), (989, 2323, 1597))

    def test_null_positions_sort_last_and_do_not_raise(self):
        d = explorer.load("caa2021")
        flags = [p["rule"]["locatable"] for p in d["pairs"]]
        self.assertIn(False, flags)
        first_bad = flags.index(False)
        self.assertFalse(any(flags[first_bad:]))
        bad = d["pairs"][first_bad]
        self.assertIsNone(bad["rule"]["where"]["label"])

    def test_where_uses_the_section_index_not_the_outline(self):
        d = explorer.load("caa2021")
        p = next(p for p in d["pairs"] if p["entryId"] == "act-s3")
        self.assertTrue(p["mod"]["where"]["label"].startswith("Division E"), p["mod"]["where"])
        self.assertTrue(p["rule"]["where"]["label"].startswith("Act (front sections)"))
        self.assertEqual(p["mod"]["where"]["ref"], "Division E sec. 749")

    def test_other_documents_get_their_own_prefixes(self):
        far = explorer.load("far")["pairs"]
        self.assertTrue(any((p["rule"]["where"]["label"] or "").startswith("Part ") for p in far))
        corp = explorer.load("corporations_act")["pairs"]
        self.assertTrue(any((p["rule"]["where"]["label"] or "").startswith("Chapter ") for p in corp))


# ------------------------------------------------------------------ public maps built in a temp folder

class PublicSyntheticTest(Base):
    def put(self, sid, entries, nodes=None, text=None):
        (explorer.MAPS_DIR / f"{sid}.json").write_text(json.dumps(
            {"title": "T", "built_utc": "2026-01-01T00:00:00Z", "model": "m", "entries": entries}))
        if nodes is not None:
            (explorer.MAPS_DIR / f"{sid}.index-thes.json").write_text(json.dumps({"nodes": nodes}))
        if text is not None:
            (explorer.EXTRACT_DIR / f"{sid}.txt").write_text(text, encoding="utf-8")

    def e(self, off, moff, quote="deliver the goods", mquote="within 45 days"):
        return {"id": "e", "topic": "t", "rule": {"ref": "s 1", "summary": "S", "quote": quote, "offset": off,
                                                   "verified": off is not None},
                "modifiers": [{"ref": "s 9", "kind": "limit", "effect": "E", "silent": True, "quote": mquote,
                               "offset": moff, "verified": moff is not None}]}

    NODES = [{"key": "a", "ctx": {"chapter": "2", "part": "2D.1"}, "chars": [100, 400], "pages": ["7"]},
             {"key": "b", "ctx": {"division": "0"}, "chars": [400, 600], "pages": []},
             {"key": "c", "ctx": {}, "label": "Front matter", "chars": [0, 100], "pages": []}]

    def test_labels(self):
        self.put("far", [self.e(150, 450)], self.NODES)
        p = explorer.load("far")["pairs"][0]
        self.assertEqual(p["rule"]["where"]["label"], "Chapter 2 · Part 2D.1 · p 7")
        self.assertEqual(p["mod"]["where"]["label"], "Act (front sections)")
        self.assertEqual(p["rule"]["where"]["ref"], "s 1")

    def test_outside_every_span_keeps_the_ref(self):
        self.put("far", [self.e(5000, 700)], self.NODES)
        p = explorer.load("far")["pairs"][0]
        self.assertIsNone(p["rule"]["where"]["label"])
        self.assertEqual(p["rule"]["where"]["ref"], "s 1")
        self.assertTrue(p["rule"]["locatable"])

    def test_no_index_file_never_mislabels(self):
        self.put("far", [self.e(150, 450)])
        p = explorer.load("far")["pairs"][0]
        self.assertIsNone(p["rule"]["where"]["label"])

    def test_context_found_missing_and_no_offset(self):
        text = "x" * 300 + "\nThe Supplier shall deliver the goods in time.\n" + "y" * 300 + "\n"
        self.put("far", [self.e(310, None)], self.NODES, text)
        pid = explorer.load("far")["pairs"][0]["id"]
        c = explorer.context("far", pid, "rule")
        self.assertTrue(c["available"])
        self.assertEqual(c["text"][c["matchStart"]:c["matchEnd"]], "deliver the goods")
        self.assertEqual(explorer.context("far", pid, "mod"), {"available": False, "reason": "no_offset"})
        (explorer.EXTRACT_DIR / "far.txt").unlink()
        explorer._extracted.clear()
        self.assertEqual(explorer.context("far", pid, "rule"), {"available": False, "reason": "source_missing"})

    def test_context_offset_shifted_and_upper_edge(self):
        text = "a" * 9000 + " deliver the goods " + "b" * 9000
        at = text.index("deliver")
        for stored in (at - 40, at + 40, at - 5000, at + 4900):
            self.put("far", [self.e(stored, None)], self.NODES, text)
            explorer.invalidate("far")
            pid = explorer.load("far")["pairs"][0]["id"]
            c = explorer.context("far", pid, "rule")
            self.assertTrue(c["available"], stored)
            self.assertEqual(c["text"][c["matchStart"]:c["matchEnd"]], "deliver the goods")

    def test_nearest_of_two_occurrences(self):
        text = "deliver the goods" + "." * 4000 + "deliver the goods" + "." * 100
        second = text.rindex("deliver")
        self.put("far", [self.e(second + 10, None)], self.NODES, text)
        c = explorer.context("far", "0:0", "rule")
        self.assertEqual(c["start"] + c["matchStart"], second)

    def test_highlight_spans_hyphen_break_and_curly_quotes(self):
        text = "Intro\nThe Cus-\ntomer shall pay ‘within 14 days’ of invoice.\nEnd\n"
        quote = "Customer shall pay 'within 14 days' of invoice"
        self.put("far", [self.e(text.index("Cus"), None, quote=quote)], self.NODES, text)
        c = explorer.context("far", "0:0", "rule")
        got = c["text"][c["matchStart"]:c["matchEnd"]]
        self.assertTrue(got.startswith("Cus-\ntomer") and got.endswith("of invoice"), got)

    def test_window_is_clamped_and_snaps_to_lines(self):
        text = "short line\ndeliver the goods\nlast"
        self.put("far", [self.e(11, None)], self.NODES, text)
        c = explorer.context("far", "0:0", "rule")
        self.assertEqual((c["start"], c["startLine"]), (0, 1))
        self.assertEqual(c["text"], text)
        big = ("line\n" * 2000) + "deliver the goods\n" + ("line\n" * 2000)
        self.put("far", [self.e(big.index("deliver"), None)], self.NODES, big)
        explorer.invalidate("far")
        c = explorer.context("far", "0:0", "rule")
        self.assertTrue(c["start"] == 0 or big[c["start"] - 1] == "\n")
        self.assertTrue(c["text"].endswith("line"))
        self.assertLess(len(c["text"]), 3300)

    def test_not_found_when_text_differs(self):
        self.put("far", [self.e(10, None)], self.NODES, "nothing here at all")
        self.assertEqual(explorer.context("far", "0:0", "rule"), {"available": False, "reason": "not_found"})

    def test_bad_arguments(self):
        self.put("far", [self.e(10, 20)], self.NODES, "x")
        for side, pid in (("both", "0:0"), (None, "0:0"), ("rule", "abc"), ("rule", None), ("rule", "0:0:0"),
                          ("rule", "../0")):
            with self.assertRaises(explorer.ExplorerError) as cm:
                explorer.context("far", pid, side)
            self.assertEqual(cm.exception.status, 400, (side, pid))
        with self.assertRaises(explorer.ExplorerError) as cm:
            explorer.context("far", "7:7", "rule")
        self.assertEqual(cm.exception.status, 404)

    def test_oversized_quote_is_cut_in_the_list_but_whole_in_context(self):
        quote = "deliver the goods " * 300
        text = "pre " + quote + " post"
        self.put("far", [self.e(4, None, quote=quote)], self.NODES, text)
        p = explorer.load("far")["pairs"][0]
        self.assertEqual(len(p["rule"]["quote"]), explorer.MAX_FIELD)
        self.assertTrue(p["rule"]["quote"].endswith("…"))
        c = explorer.context("far", "0:0", "rule")
        self.assertEqual(c["text"][c["matchStart"]:c["matchEnd"]].strip(), quote.strip())

    def test_cache_refreshes_when_the_map_changes(self):
        self.put("far", [self.e(1, 2)], self.NODES)
        self.assertEqual(len(explorer.load("far")["pairs"]), 1)
        self.put("far", [self.e(1, 2), self.e(3, 4)], self.NODES)
        (explorer.MAPS_DIR / "far.json").touch()
        self.assertEqual(len(explorer.load("far")["pairs"]), 2)
        self.assertEqual(len(explorer._public), 1)


# ------------------------------------------------------------------ client matters

class ClientTest(Base):
    def test_locations_and_matches(self):
        data = map_json([
            entry("a", "deliver the goods within 30 days", [mod("within 14 days", ref="cl 2")]),
            entry("b", "Varied: 45 days", [mod("not in any file")]),
        ])
        mid = self.matter(data=data)
        d = explorer.load(mid)
        p0 = next(p for p in d["pairs"] if p["id"] == "0:0")
        self.assertEqual(p0["rule"]["where"], {"label": None, "ref": "cl 1", "file": "MSA.txt", "line": 2})
        self.assertEqual(p0["rule"]["matches"], 2)
        self.assertEqual(p0["mod"]["where"]["file"], "MSA.txt")        # curly quotes still match
        self.assertEqual(p0["mod"]["where"]["line"], 5)                # after the hyphenated line break
        self.assertTrue(p0["verified"])
        p1 = next(p for p in d["pairs"] if p["id"] == "1:0")
        self.assertEqual(p1["rule"]["where"]["file"], "Side.txt")
        self.assertFalse(p1["mod"]["verified"])
        self.assertIsNone(p1["mod"]["where"])
        self.assertEqual(p1["mod"]["matches"], 0)
        self.assertFalse(p1["verified"])
        self.assertEqual(d["stats"]["verifiedPairs"], 1)
        self.assertEqual((d["title"], d["builtAt"], d["model"]), ("Kestrelwood dispute", "2026-12-17T00:00:00Z", None))
        self.assertFalse(d["stale"])

    def test_model_comes_from_the_map_when_present(self):
        mid = self.matter(data=map_json([], model="subq-savant-1.4"))
        self.assertEqual(explorer.load(mid)["model"], "subq-savant-1.4")

    def test_awkward_entry_ids_give_unique_pair_ids_and_working_context(self):
        weird = ["", None, "a b", "x/y", "Kestrelwood Pty Ltd", "dup", "dup"]
        entries = [entry(w, "deliver the goods", [mod("within 14 days"), mod("within 30 days")]) for w in weird]
        for e, w in zip(entries, weird):
            if w is None:
                del e["id"]
        mid = self.matter(data=map_json(entries))
        d = explorer.load(mid)
        ids = [p["id"] for p in d["pairs"]]
        self.assertEqual(len(ids), 14)
        self.assertEqual(len(set(ids)), 14)
        for pid in ids:
            c = explorer.context(mid, pid, "mod")
            self.assertTrue(c["available"], pid)
            self.assertEqual(c["where"]["file"], "MSA.txt")

    def test_context_returns_file_and_line_without_renormalising(self):
        mid = self.matter(data=map_json([entry("a", "deliver the goods", [mod("Varied: 45 days")])]))
        explorer.load(mid)
        with mock.patch.object(bm, "QuoteLocator", side_effect=AssertionError("re-normalised")):
            c = explorer.context(mid, "0:0", "mod")
        self.assertEqual((c["where"]["file"], c["where"]["line"]), ("Side.txt", 3))
        self.assertEqual(c["text"][c["matchStart"]:c["matchEnd"]], "Varied: 45 days")

    def test_unverified_side_has_no_context(self):
        mid = self.matter(data=map_json([entry("a", "deliver the goods", [mod("no such text")])]))
        self.assertEqual(explorer.context(mid, "0:0", "mod"), {"available": False, "reason": "not_found"})

    def test_stale_and_not_mapped(self):
        data = map_json([entry("a", "deliver the goods", [mod("45 days")])])
        mid = self.matter(data=data, status="needs_remap")
        self.assertTrue(explorer.load(mid)["stale"])
        none = self.matter()
        with self.assertRaises(explorer.ExplorerError) as cm:
            explorer.load(none)
        self.assertEqual(cm.exception.status, 409)

    def test_status_change_and_text_change_refresh_the_entry(self):
        mid = self.matter(data=map_json([entry("a", "deliver the goods", [mod("45 days")])]))
        self.assertFalse(explorer.load(mid)["stale"])
        m = matters.get(mid)
        m["map_status"] = "needs_remap"
        matters._save(m)
        self.assertTrue(explorer.load(mid)["stale"])
        fid = m["files"][1]["id"]
        (matters._folder(mid) / "text" / f"{fid}.txt").write_text("changed\n", encoding="utf-8")
        d = explorer.load(mid)
        self.assertFalse(d["pairs"][0]["mod"]["verified"])
        self.assertEqual(len(explorer._client), 1)

    def test_missing_text_file_is_treated_as_absent(self):
        mid = self.matter(data=map_json([entry("a", "deliver the goods", [mod("Varied: 45 days")])]))
        fid = matters.get(mid)["files"][1]["id"]
        (matters._folder(mid) / "text" / f"{fid}.txt").unlink()
        d = explorer.load(mid)
        self.assertEqual(d["pairs"][0]["rule"]["where"]["file"], "MSA.txt")
        self.assertFalse(d["pairs"][0]["mod"]["verified"])

    def test_unknown_and_unsafe_ids(self):
        for sid in ("m-000000000000", "nope", "../maps/far", "m-../x", "", None, "far/../caa2021", "FAR"):
            with self.assertRaises(explorer.ExplorerError) as cm:
                explorer.load(sid)
            self.assertEqual(cm.exception.status, 404, sid)

    def test_bad_ids_are_rejected_before_any_file_is_opened(self):
        with mock.patch("pathlib.Path.read_text", side_effect=AssertionError("opened")), \
                mock.patch("pathlib.Path.stat", side_effect=AssertionError("stat")), \
                mock.patch("builtins.open", side_effect=AssertionError("opened")):
            for sid in ("../far", "far/x", "m-zzzzzzzzzzzz", "..", None):
                with self.assertRaises(explorer.ExplorerError):
                    explorer.load(sid)

    def test_malformed_maps(self):
        cases = ["{not json", json.dumps([1, 2]), json.dumps({"entries": "x"}), json.dumps({}), ""]
        for raw in cases:
            mid = self.matter(data=raw)
            with self.assertRaises(explorer.ExplorerError) as cm:
                explorer.load(mid)
            self.assertEqual(cm.exception.status, 422, raw)
            self.assertNotIn("not json", cm.exception.message)

    def test_odd_entries_are_skipped_or_normalised(self):
        data = map_json([
            5, "x", None,
            {"id": "norule", "modifiers": [mod("45 days")]},
            {"id": "nolist", "rule": {"quote": "deliver the goods"}, "modifiers": "oops"},
            entry("mixed", "deliver the goods", [7, mod("45 days", kind=None), None, mod(None)]),
        ])
        mid = self.matter(data=data)
        d = explorer.load(mid)
        self.assertEqual(d["stats"]["skipped"], 3 + 2)
        self.assertEqual(d["stats"]["entries"], 3)
        self.assertEqual(len(d["pairs"]), 3)
        norule = next(p for p in d["pairs"] if p["entryId"] == "norule")
        self.assertIsNone(norule["rule"]["ref"])
        self.assertFalse(norule["rule"]["verified"])
        self.assertEqual(norule["group"], "override")
        self.assertTrue(all(p["group"] in ("override", "other") for p in d["pairs"]))

    def test_errors_never_contain_map_content(self):
        mid = self.matter(data='{"entries": [ {"rule": "Kestrelwood Pty Ltd" ')
        with self.assertRaises(explorer.ExplorerError) as cm:
            explorer.load(mid)
        self.assertNotIn("Kestrelwood", cm.exception.message)

    def test_oversized_map_is_413(self):
        mid = self.matter(data=map_json([]))
        with mock.patch.object(explorer, "MAX_MAP_BYTES", 5):
            with self.assertRaises(explorer.ExplorerError) as cm:
                explorer.load(mid)
        self.assertEqual(cm.exception.status, 413)

    def test_client_cache_is_bounded_and_invalidation_evicts(self):
        ids = [self.matter(data=map_json([entry("a", "deliver the goods", [mod("45 days")])])) for _ in range(6)]
        for mid in ids:
            explorer.load(mid)
        self.assertEqual(len(explorer._client), explorer.CLIENT_CACHE_CAP)
        self.assertNotIn(ids[0], explorer._client)
        last = ids[-1]
        explorer.invalidate(last)
        self.assertNotIn(last, explorer._client)
        explorer.load(last)
        shutil.rmtree(matters._folder(last))
        with self.assertRaises(explorer.ExplorerError) as cm:
            explorer.load(last)
        self.assertEqual(cm.exception.status, 404)
        self.assertNotIn(last, explorer._client)

    def test_concurrent_loads_agree(self):
        mid = self.matter(data=map_json([entry("a", "deliver the goods", [mod("45 days")] * 5)]))
        out, errs = [], []

        def work():
            try:
                out.append(json.dumps(explorer.load(mid), sort_keys=True))
            except Exception as exc:  # noqa: BLE001
                errs.append(exc)

        threads = [threading.Thread(target=work) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(errs, [])
        self.assertEqual(len(set(out)), 1)


class WireTest(Base):
    def test_has_map_follows_the_file(self):
        mid = self.matter()
        self.assertFalse(matters.to_wire(matters.get(mid))["hasMap"])
        self.write_map(mid, map_json([]))
        self.assertTrue(matters.to_wire(matters.get(mid))["hasMap"])
        self.assertTrue(all(a["hasMap"] for a in matters.PUBLIC_AUTHORITIES))


# ------------------------------------------------------------------ HTTP

class HTTPTest(Base):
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

    def setUp(self):
        super().setUp()

        explorer.MAPS_DIR, explorer.EXTRACT_DIR = self._old[1], self._old[2]   # the real public maps

        def boom():
            raise AssertionError("the explorer must not reach Savant or the name model")
        self.server.SAVANT_CLIENT_FACTORY = boom
        self.server.NAMES_MODEL_FACTORY = boom

    def tearDown(self):
        self.server.SAVANT_CLIENT_FACTORY = None
        self.server.NAMES_MODEL_FACTORY = None
        super().tearDown()

    def req(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        if body is not None:
            h["Content-Length"] = str(len(body))
        conn.request(method, path, body=body, headers=h)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        try:
            return r.status, json.loads(data) if data else None
        except ValueError:
            return r.status, None

    def test_public_and_client_routes(self):
        st, d = self.req("GET", "/api/explorer/far")
        self.assertEqual((st, d["stats"]["entries"]), (200, 314))
        pid = next(p["id"] for p in d["pairs"] if p["rule"]["locatable"])
        st, c = self.req("GET", f"/api/explorer/far/context?pair={pid}&side=rule")
        self.assertEqual(st, 200)
        self.assertIn("available", c)
        mid = self.matter(data=map_json([entry("a", "deliver the goods", [mod("45 days")])]))
        st, d = self.req("GET", f"/api/explorer/{mid}")
        self.assertEqual((st, len(d["pairs"])), (200, 1))
        st, c = self.req("GET", f"/api/explorer/{mid}/context?pair=0:0&side=mod")
        self.assertEqual((st, c["available"]), (200, True))

    def test_errors(self):
        self.assertEqual(self.req("GET", "/api/explorer/nope")[0], 404)
        self.assertEqual(self.req("GET", "/api/explorer/m-000000000000")[0], 404)
        self.assertEqual(self.req("GET", "/api/explorer/far/context?pair=0:0&side=x")[0], 400)
        self.assertEqual(self.req("GET", "/api/explorer/far/context?pair=99999:0&side=rule")[0], 404)
        self.assertEqual(self.req("GET", "/api/explorer/far/other")[0], 404)
        mid = self.matter()
        self.assertEqual(self.req("GET", f"/api/explorer/{mid}")[0], 409)
        bad = self.matter(data="{oops")
        st, d = self.req("GET", f"/api/explorer/{bad}")
        self.assertEqual((st, d["error"]), (422, "map file is unreadable"))

    def test_guards_and_no_writes(self):
        self.assertEqual(self.req("GET", "/api/explorer/far", {"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.req("GET", "/api/explorer/far", {"Host": "evil.example"})[0], 403)
        for method in ("POST", "PATCH", "DELETE"):
            st, _ = self.req(method, "/api/explorer/far", body=b"{}" if method != "DELETE" else None)
            self.assertIn(st, (404, 405), method)

    def test_deleting_a_matter_evicts_its_cache(self):
        mid = self.matter(data=map_json([entry("a", "deliver the goods", [mod("45 days")])]))
        self.assertEqual(self.req("GET", f"/api/explorer/{mid}")[0], 200)
        self.assertIn(mid, explorer._client)
        self.assertEqual(self.req("DELETE", f"/api/matters/{mid}")[0], 200)
        self.assertNotIn(mid, explorer._client)
        self.assertEqual(self.req("GET", f"/api/explorer/{mid}")[0], 404)


if __name__ == "__main__":
    unittest.main()
