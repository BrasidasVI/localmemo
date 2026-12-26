"""A message through the whole chat: split, routed by type, answered by code, the local model or a request to
be more specific. Made-up matter, scripted model. Run: python -m unittest tests.test_research"""
from __future__ import annotations

import json
import unittest

from tests.test_matter_ask import CONTRACT, SIDE_LETTER, Store, chat, matters, mp, rb, server, text_quoting_chat_fn

import research
import route_by_type as rt


class Research(Store):
    def setUp(self):
        super().setUp()
        self.mid = self.matter([("msa.txt", CONTRACT), ("side.txt", SIDE_LETTER)])
        self.doc = server.get_doc(f"matter:{self.mid}")
        self.folder_ = self.tmp / "chat"
        self.forms: list[str] = []

    def model(self, types: dict, questions: list[str] | None = None):
        """Splits into `questions`, gives each question its type from `types`, and fills every form."""
        def chat_fn(host, payload, timeout=0):
            system, user = (m["content"] for m in payload["messages"][-2:])
            if system == rt.SPLIT_SYSTEM:
                reply = {"questions": questions or []}
            elif system == rt.TYPE_SYSTEM:
                asked = user.split("\nQuestion:\n", 1)[1].split("\n", 1)[0]
                reply = {"type": types[asked]}
            else:
                self.forms.append(user)
                return text_quoting_chat_fn(host, payload, timeout)
            return {"message": {"content": json.dumps(reply)}, "prompt_eval_count": 1, "eval_count": 1}
        return rb.Model("fake:1b", "http://127.0.0.1:1", 65536, chat_fn=chat_fn)

    def start(self, message, types, questions=None):
        memo = chat.start(self.model(types, questions), self.doc, f"matter:{self.mid}", message, self.folder_, "q", "fake:1b")
        return memo, chat.load_state(self.folder_)

    def test_code_question_never_shows_the_model_a_document(self):
        q = "Is the total liability capped?"
        memo, st = self.start(q, {q: "yes_no"})
        self.assertEqual(self.forms, [])
        self.assertEqual(st["sections"][0]["build"]["routes"][0]["route"], "code")
        self.assertNotIn(q, memo)                                  # the chat already shows the question
        self.assertNotIn("Yes-or-no", memo)
        self.assertIn("(#src=D1%3A9.1&lines=119-119)", memo)
        text = mp.bm.normalize_text(self.doc.text)
        quoted = [ln[2:] for ln in memo.splitlines() if ln.startswith("> ")]
        self.assertTrue(quoted)
        for ln in quoted:
            self.assertIn(mp.bm.normalize_text(ln.strip("… ")), text)

    def test_number_of_quotes_follows_the_scores(self):
        class Fixed:
            def __init__(self, scores): self.scores = scores
            def research(self, q):
                return [{"node": i, "score": s, "passage": self.at(i), "why": []} for i, s in enumerate(self.scores)]
        Fixed.at = lambda _, i: tuple(self.doc.nodes[i]["chars"])
        n = min(8, len({x["key"].split("~")[0] for x in self.doc.nodes}))
        for scores, want in (([1.0] + [0.1] * (n - 1), 3), ([1.0, .9, .8, .75, .71] + [0.1] * (n - 5), 5),
                             ([11.0, 1.0, .9, .8, .75] + [0.1] * (n - 5), 5)):
            self.doc.ranker = Fixed(scores)
            memo, state = research.quotes(self.doc, "zzz")
            self.assertEqual(len(state["forms"]), want)
            self.assertEqual(memo.split("## Related Provisions")[1].count("\n- "), n - want)

    def test_list_question_is_read_by_the_model(self):
        q = "List the supplier's duties."
        memo, st = self.start(q, {q: "complete_list"})
        self.assertTrue(self.forms)
        self.assertIn("## Provisions found (verbatim)", memo)
        self.assertEqual(st["sections"][0]["build"]["routes"][0]["route"], "model")

    def test_unclear_message_asks_and_the_chat_goes_on(self):
        q = "Can they do that?"
        memo, st = self.start(q, {q: "unclear"})
        self.assertIn("I couldn't tell what \"Can they do that?\" refers to", memo)
        self.assertEqual((self.forms, st["forms"]), ([], []))
        q = "Is the total liability capped?"
        entry = chat.followup(self.model({q: "yes_no"}), self.doc, self.folder_, q)
        self.assertEqual(entry["kind"], "research")
        self.assertIn("(#src=D1%3A9.1&lines=119-119)", entry["section_md"])

    def test_two_questions_get_a_part_each_and_the_model_sees_the_message(self):
        a, b = "Is the total liability capped?", "Which notices must we send?"
        message = f"The supplier was late in spring. {a} {b}"
        memo, st = self.start(message, {a: "yes_no", b: "possibly_several"}, [a, b])
        self.assertLess(memo.index(f"## Question 1: {a}"), memo.index(f"## Question 2: {b}"))
        self.assertEqual([r["route"] for r in st["sections"][0]["build"]["routes"]], ["code", "model"])
        reads = [f for f in self.forms if f.startswith("Question:\n")]
        self.assertTrue(reads and all(b in f and "late in spring" in f for f in reads))
        keys = [(f["node"], f.get("part", 0)) for f in st["forms"]]
        self.assertEqual(len(keys), len(set(keys)))

    def test_out_of_date_map_stops_before_any_job(self):
        matters.add_file(self.mid, "new.txt", b"1. NEW\n1.1 A new term.\n", "Contract / Agreement")
        with self.assertRaises(server.ChatError):
            server.start_job(f"matter:{self.mid}", "Is liability capped?", "fake:1b")


if __name__ == "__main__":
    unittest.main()
