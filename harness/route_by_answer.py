#!/usr/bin/env python3
"""Second router under test: split a message into its questions, then try sample answers on each one.

The local model never names a route. It says whether each kind of answer would make sense, one kind at a
time and without seeing the others, and code turns those yes/no judgements into a route per question."""
from __future__ import annotations

import run_branches as rb

SPLIT_SYSTEM = "You separate a message into the questions it asks. You do not answer them."
SPLIT = """List the separate questions in this message.

- Facts, background and what someone else said are not questions. Put what a question needs from them into the question.
- Two requests are separate only if each needs its own answer. "Is that right, and why?" is one question. "How much is it and when is it due?" is two.
- Keep the person's own words where you can. Never add a question that was not asked.

Message:
{message}

Return JSON only: {{"questions": ["...", "..."]}}"""

FIT_SYSTEM = "You check whether a kind of answer makes sense for a question. You do not answer the question."
# kind -> what the sample answer looks like. The samples are about nothing in particular on purpose.
SAMPLES = {
    "yes_no": 'one verdict:\n"Yes, because clause 4 allows it." or "No, unless both sides agreed in writing."',
    "fact": 'one fact or one explanation:\n"$4,000." or "The buyer." or "It means a delay of over 30 days." or "The deposit is forfeited, because ..."',
    "list": 'a list of separate items, where leaving one out would make the answer incomplete:\n"1. ... (clause 2)\n2. ... (clause 7)\n3. ... (schedule B)"',
}
FIT = """Question:
{question}

Sample answer, {sample}

If someone answered the question in this form, would it fully give the person what they asked for? Judge the form only, not the facts in the sample.
Return JSON only: {{"fits": true or false}}"""


def split(model: "rb.Model", message: str) -> list[str]:
    obj = rb.strip_json(model.chat(SPLIT_SYSTEM, SPLIT.format(message=message.strip()), json_mode=True, max_tokens=600))
    out = [" ".join(q.split()) for q in obj.get("questions") or [] if isinstance(q, str) and q.strip()]
    return list(dict.fromkeys(out)) or [message.strip()]


def fits(model: "rb.Model", question: str) -> dict[str, bool]:
    out = {}
    for kind, sample in SAMPLES.items():
        obj = rb.strip_json(model.chat(FIT_SYSTEM, FIT.format(question=question, sample=sample), json_mode=True, max_tokens=20))
        out[kind] = str(obj.get("fits")).strip().lower() in ("true", "yes")
    return out


def decide(fit: dict[str, bool]) -> str:
    """list -> "model"; a verdict or single fact -> "code". A verdict wins over a list: "Can they do X?" may
    have several reasons but settles one point. Nothing fits -> "code", the default."""
    return "model" if fit["list"] and not fit["yes_no"] else "code"


def route(model: "rb.Model", message: str) -> list[dict]:
    """[{question, fits, route}], one per question found. The map check stays in route_question.route."""
    out = []
    for q in split(model, message):
        f = fits(model, q)
        out.append({"question": q, "fits": f, "route": decide(f)})
    return out
