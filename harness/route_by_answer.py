#!/usr/bin/env python3
"""Second router under test: split a message into its questions, then try sample answers on each one.

The local model never names a route. It drafts three pretend answers to the question (a verdict, one fact, a
list), says which reads naturally, and code turns those judgements into a route per question."""
from __future__ import annotations

import run_branches as rb

SPLIT_SYSTEM = "You separate a message into the questions it asks. You do not answer them."
SPLIT = """List the separate questions in this message.

- Facts, background and what someone else said are not questions. Put what a question needs from them into the question.
- Two requests are separate only if each needs its own answer. "Is that right, and why?" is one question. "Can I leave, and what would it cost?" is two.
- Details about the same things stay together: "Which reports are due, to whom and by when?" is one question. So is a question followed by an instruction such as "don't leave anything out".
- Keep the person's own words where you can. Never add a question that was not asked.

Message:
{message}

Return JSON only: {{"questions": ["...", "..."]}}"""

FIT_SYSTEM = "You work out what kind of answer a question needs. You have no documents, so any answer you draft is pretend."
FIT = """Question:
{question}

Draft three pretend answers to this question, inventing details:
A. a verdict that starts with Yes or No
B. one fact or explanation: a single name, amount, date, meaning, choice or outcome
C. a list of separate items, as if collected from different places in the documents

Then judge each draft: does it read as a natural and complete answer to the question?
- A is natural only if the question can be answered yes or no.
- B is natural if one thing settles the question, even if conditions apply.
- C is natural if the person expects several items and would be let down if one were left out. It is not natural when the items are only reasons for a verdict.

Return JSON only: {{"draft_A": "under 12 words", "draft_B": "under 12 words", "draft_C": ["item", "item"], "A_natural": true/false, "B_natural": true/false, "C_natural": true/false, "best": "A or B or C"}}"""
KINDS = {"A": "yes_no", "B": "fact", "C": "list"}


def split(model: "rb.Model", message: str) -> list[str]:
    obj = rb.strip_json(model.chat(SPLIT_SYSTEM, SPLIT.format(message=message.strip()), json_mode=True, max_tokens=3000))
    out = [" ".join(q.split()) for q in obj.get("questions") or [] if isinstance(q, str) and q.strip()]
    return list(dict.fromkeys(out)) or [message.strip()]


def fits(model: "rb.Model", question: str) -> dict:
    """{"yes_no", "fact", "list": bool, "best": kind or ""}. The drafts are invented and never leave here."""
    obj = rb.strip_json(model.chat(FIT_SYSTEM, FIT.format(question=question), json_mode=True, max_tokens=300))
    out = {kind: str(obj.get(f"{k}_natural")).strip().lower() in ("true", "yes") for k, kind in KINDS.items()}
    return {**out, "best": KINDS.get(str(obj.get("best") or "").strip().upper()[:1], "")}


def decide(fit: dict) -> str:
    """A list goes to the model when a list makes sense and is the best of the three; else code."""
    return "model" if fit["list"] and fit["best"] == "list" else "code"


def route(model: "rb.Model", message: str) -> list[dict]:
    """[{question, fits, route}], one per question found. The map check stays in route_question.route."""
    out = []
    for q in split(model, message):
        f = fits(model, q)
        out.append({"question": q, "fits": f, "route": decide(f)})
    return out
