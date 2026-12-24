#!/usr/bin/env python3
"""Third router under test: the local model names the type of question, Python decides who works on it.

A message is split into its questions first. The model only picks a type from TYPES; ROUTES maps each type to
"code" (harness/rank_sections.py), "model" (harness/memo_pipeline.py) or "ask" (the user is asked to be more
specific; the message's other questions still go ahead). A question with hardly any words of its own, such as
"Is that right?", is typed with the whole message as background; only a message that is nothing but such a question can be unclear. A question that may have one answer
or several counts as a list, and so does an unreadable reply: a slow answer beats a missing item."""
from __future__ import annotations

import re

import run_branches as rb

# type -> (route, description shown to the model, two examples)
TYPES = {
    "yes_no": ("code", "can be answered yes or no, with a reason",
               ["Can they raise the price without telling us?", "Is there a rule against pets?"]),
    "one_thing": ("code", "asks for one amount, date, length of time, meaning, method or name, and there can only be one",
                  ["How much is the deposit?", "What does \"premises\" mean?"]),
    "explanation": ("code", "asks why, or what happens in one situation",
                    ["What happens if the payment bounces?", "Why was the request refused?"]),
    "which_wins": ("code", "asks which of two or more named things applies or takes priority",
                   ["Does the email or the contract control?", "Which date counts, the 3rd or the 10th?"]),
    "possibly_several": ("model", "asks who, what, which, where or when, and the documents could hold one answer or several",
                         ["Who must approve a transfer?", "What do I need to file?"]),
    "complete_list": ("model", "asks for all of something, a count, or every place something appears",
                      ["List the tenant's duties.", "How many warnings were sent?"]),
    "summary": ("model", "asks to summarize, or to compare whole documents or drafts",
                ["Summarize the emails about the refund.", "What changed between the two versions?"]),
    "unclear": ("ask", "nobody could tell what the person wants to know, even with the background: it points to "
                       "\"it\", \"that\" or \"they\" and nothing says what that is, or it names no subject at all",
                ["Can they do that?", "What about the other one?"]),
}
ROUTES = {name: t[0] for name, t in TYPES.items()}
UNSURE = "possibly_several"

SPLIT_SYSTEM = "You separate a message into the questions it asks. You do not answer them."
SPLIT = """List the separate questions in this message.

- Facts, background and what someone else said are not questions.
- Two requests are separate only if each needs its own answer. "Is that right, and why?" is one question. "Can I leave, and what would it cost?" is two.
- Details about the same things stay together: "Which reports are due, to whom and by when?" is one question. So is a question followed by an instruction such as "don't leave anything out".
- Copy the person's own words, including words like "list", "every" and "all". Change a word only to replace "it" or "they" with what is meant.

Message:
{message}

Return JSON only: {{"questions": ["...", "..."]}}"""

TYPE_SYSTEM = "You sort questions about legal documents by type. You do not answer them."
TYPE = """Types:
{types}

How to choose:
- If it can be answered yes or no, choose yes_no, even when the reasons are long or it says "any", "all" or "every".
- If you cannot tell whether there is one answer or several, choose possibly_several, not one_thing.

Question:
{question}

Return JSON only: {{"type": "one of: {names}"}}"""
# Extra text only for a question with almost no words of its own: the whole message if it was split out of
# one, else the "unclear" type. Offering "unclear" every time made the model worse at spotting lists.
THIN_WORDS = 2
NO_SUBJECT = """
Choose unclear only if nothing here says what the question is about. Not knowing the answer, or not having seen the document, does not make it unclear.

Return JSON only"""
BACKGROUND = """
The person's whole message, for background. Words like "it", "that" and "they" in the question refer to things in it:
{message}

Return JSON only"""
ASK = ("I couldn't tell what \"{question}\" refers to. Try naming the person, document or event, for example: "
       "\"Can the landlord keep my deposit if I leave early?\"")


def split(model: "rb.Model", message: str) -> list[str]:
    """The message's questions. A message with one question is kept word for word."""
    obj = rb.strip_json(model.chat(SPLIT_SYSTEM, SPLIT.format(message=message.strip()), json_mode=True, max_tokens=600))
    out = list(dict.fromkeys(" ".join(q.split()) for q in obj.get("questions") or [] if isinstance(q, str) and q.strip()))
    return out if len(out) > 1 else [message.strip()]


def thin(question: str) -> bool:
    """Two or fewer words that say anything: "Can they do that?", "Is it valid?"."""
    return len({w for w in re.findall(r"[a-z]+", question.lower()) if len(w) > 2 and w not in rb.STOP}) <= THIN_WORDS


def classify(model: "rb.Model", question: str, message: str = "") -> dict:
    """{"type", "ok"}. `message` is the whole message when the question was split out of one."""
    offer, prompt = {k: v for k, v in TYPES.items() if k != "unclear"}, TYPE
    if thin(question) and message:              # its meaning is in the message, so it is never called unclear
        prompt = TYPE.replace("\nReturn JSON only", BACKGROUND.format(message=re.sub(r"[{}]", "", message.strip())), 1)
    elif thin(question):
        offer, prompt = TYPES, TYPE.replace("\nReturn JSON only", NO_SUBJECT, 1)
    types = "\n".join(f"- {name}: {d}. Examples: {' / '.join(ex)}" for name, (_, d, ex) in offer.items())
    obj = rb.strip_json(model.chat(TYPE_SYSTEM, prompt.format(types=types, question=question.strip(), names=", ".join(offer)),
                                   json_mode=True, max_tokens=40))
    kind = str(obj.get("type") or "").strip().lower()
    return {"type": kind if kind in offer else UNSURE, "ok": kind in offer}


def route(model: "rb.Model", message: str) -> list[dict]:
    """[{question, type, ok, route, background?, say?}]. The map check stays in route_question.route.
    `background` is the whole message, for whoever researches the question; `say` is shown to the user."""
    questions = split(model, message)
    out = []
    for q in questions:
        got = classify(model, q, message if len(questions) > 1 else "")
        r = {"question": q, **got, "route": ROUTES[got["type"]]}
        if len(questions) > 1:
            r["background"] = message.strip()
        if r["route"] == "ask":
            r["say"] = ASK.format(question=q)
        out.append(r)
    return out
