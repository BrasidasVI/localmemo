#!/usr/bin/env python3
"""Decide how a question should be researched. Decides only: nothing here does the research.

1. Is the matter's map up to date with its files? (code; if not, stop and say why)
2. Is it an ordinary question or a list question? (the local model reads the question, never the documents)
3. ordinary -> "code" (harness/rank_sections.py), list -> "model" (harness/memo_pipeline.py)"""
from __future__ import annotations

import run_branches as rb

ROUTES = {"ordinary": "code", "list": "model"}
SYSTEM = "You sort legal research questions into two types. You do not answer them."
PROMPT = """Decide which type this question is.

"list": the person wants a complete collection of separate items (duties, deadlines, sections, exceptions, payments, parties...) gathered from across the documents. Leaving one item out would make the answer wrong.

"ordinary": the person wants one point settled: yes or no, whether something is allowed, how much, when, who, what a term means, or how a rule applies to their situation. It stays ordinary when the answer needs several sections, has conditions, or the question contains words like "all", "any" or "every".

Judge what a finished answer would look like, not the wording. A long story that ends in one point to settle is ordinary. A short question whose answer is an inventory is a list, including where something appears, or on which grounds or in which circumstances something can happen: the documents may hold several.

Question:
{question}

Return JSON only: {{"form": "the form of a finished answer, e.g. 'one yes or no with a reason' or 'several separate items'; never the answer itself", "type": "list" or "ordinary"}}"""


def classify(model: "rb.Model", question: str) -> dict:
    """{"type", "form", "ok"}. An unreadable reply counts as ordinary, the default route."""
    obj = rb.strip_json(model.chat(SYSTEM, PROMPT.format(question=question.strip()), json_mode=True, max_tokens=120))
    kind = str(obj.get("type") or "").strip().lower()
    return {"type": kind if kind in ROUTES else "ordinary", "ok": kind in ROUTES,
            "form": " ".join(str(obj.get("form") or "").split())[:160]}


def route(model: "rb.Model", matter: dict, question: str) -> dict:
    """{"route": "stop"|"code"|"model", ...}. The model is not called when the map is out of date."""
    import matters
    ready, reason, _ = matters.askable(matter)
    if not ready:
        return {"route": "stop", "reason": reason}
    got = classify(model, question)
    return {"route": ROUTES[got["type"]], **got}
