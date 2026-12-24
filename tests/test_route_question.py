"""The question router: the map check comes first, then ordinary -> code and list -> model.
Made-up matter, scripted model. Run: python -m unittest tests.test_route_question"""
from __future__ import annotations

import json
import unittest

from tests.test_matter_ask import CONTRACT, SIDE_LETTER, Store, matters, run_map

import route_by_type as rt
import route_question as rq


class Scripted:
    def __init__(self, reply):
        self.reply, self.calls = reply, 0

    def chat(self, *a, **k):
        self.calls += 1
        return self.reply


class Route(Store):
    def test_new_file_stops_questions_until_it_is_mapped(self):
        mid = self.matter([("msa.txt", CONTRACT)])
        model = Scripted(json.dumps({"form": "one yes or no", "type": "ordinary"}))
        self.assertEqual(rq.route(model, matters.get(mid), "Can we end it?")["route"], "code")
        matters.add_file(mid, "side.txt", SIDE_LETTER.encode(), "Contract / Agreement")
        got = rq.route(model, matters.get(mid), "Can we end it?")
        self.assertEqual((got["route"], model.calls), ("stop", 1))          # the model was not asked
        self.assertIn("map again", got["reason"])
        self.assertEqual(run_map(mid)[-1]["kind"], "done")
        self.assertEqual(rq.route(model, matters.get(mid), "Can we end it?")["route"], "code")

    def test_list_goes_to_the_model_and_nonsense_to_code(self):
        self.assertEqual(rq.classify(Scripted('{"type": "list"}'), "q")["type"], "list")
        for bad in ("", "no idea", '{"type": "both"}'):
            got = rq.classify(Scripted(bad), "q")
            self.assertEqual((got["type"], got["ok"]), ("ordinary", False))

    def test_type_table_decides_and_unreadable_goes_to_the_model(self):
        self.assertEqual(set(rt.ROUTES.values()), {"code", "model", "ask"})
        for name, want in rt.ROUTES.items():
            if name == "unclear":
                continue
            got = rt.route(Scripted(json.dumps({"type": name})), "How much is it?")
            self.assertEqual([(p["question"], p["route"]) for p in got], [("How much is it?", want)])
        self.assertEqual(rt.route(Scripted("no idea"), "q")[0]["route"], "model")

    def test_unclear_only_for_a_whole_message_with_no_subject(self):
        unclear = Scripted('{"type": "unclear"}')
        got = rt.route(unclear, "Can they do that?")[0]
        self.assertEqual(got["route"], "ask")
        self.assertIn("Can they do that?", got["say"])
        self.assertEqual(rt.classify(unclear, "Can the landlord keep the deposit?")["type"], rt.UNSURE)
        self.assertEqual(rt.classify(unclear, "Can they do that?", "They kept {my} pay. Can they do that?")["type"], rt.UNSURE)


if __name__ == "__main__":
    unittest.main()
