"""Questions about a new matter, answered by the user in their own words before it can be mapped.

A lawyer asks a client what happened; a client does not know which facts matter. Every question must be
answered or deliberately skipped. The answers become one document of the matter, "Your answers", which is
redacted, reviewed and sent for mapping like any other file."""
from __future__ import annotations

import re

FILE_NAME = "Your answers.txt"
CATEGORY = "Client's Statement of Facts"
MAX_ANSWER = 6000
UNKNOWN = "Not answered."

# (id, short heading used in the document, question, hint). Ids are stored with the matter: never reuse one.
QUESTIONS = (
    ("people", "People and sides", "Who is involved, and which side are you on?",
     "Names, companies and what each one is to the others, such as employer, tenant or buyer."),
    ("story", "What happened and the outcome wanted", "What happened, and what do you want to find out or get?",
     "A few sentences in the order things happened."),
    ("signed", "Signatures", "Which documents were signed, by whom and when? Which were never signed?",
     "Include drafts, offers and anything one side asked for and the other refused."),
    ("places", "Places", "Where does each person live, and where did the work or events take place?",
     "If it was more than one place, say roughly how much was in each. This can decide which law applies."),
    ("promises", "Promises, payments and performance", "What was promised, and what has been paid or done so far?",
     "Include promises made out loud or by message, amounts and dates."),
    ("other_side", "The other side's position", "What does the other side say?",
     "Their reasons, demands or threats, even if you think they are wrong."),
    ("dates", "Deadlines", "Are there any deadlines, notices or court dates?",
     "Dates you were given, and dates you gave."),
    ("status", "Other facts about the people", "Is there anything about the people involved that could change their rights?",
     "For example age, job status, licences, union membership, disability, or citizenship and visa status."),
)
IDS = tuple(q[0] for q in QUESTIONS)


def validate(body) -> dict:
    """{"answers": {id: text}, "skipped": [id]} -> the same, cleaned. An answer wins over a skip. ValueError if bad."""
    if not isinstance(body, dict) or set(body) - {"answers", "skipped"}:
        raise ValueError("expected answers and skipped")
    answers, skipped = body.get("answers") or {}, body.get("skipped") or []
    if not isinstance(answers, dict) or not isinstance(skipped, list):
        raise ValueError("expected answers and skipped")
    if any(k not in IDS for k in [*answers, *skipped]):
        raise ValueError("unknown question")
    out = {}
    for k in IDS:
        v = answers.get(k, "")
        if not isinstance(v, str):
            raise ValueError("an answer must be text")
        v = re.sub(r"[^\S\n]+", " ", v.replace("\r\n", "\n").replace("\r", "\n"))
        v = "".join(c for c in v if c == "\n" or c.isprintable()).strip()
        if len(v) > MAX_ANSWER:
            raise ValueError(f"an answer can be at most {MAX_ANSWER:,} characters")
        if v:
            out[k] = v
    return {"answers": out, "skipped": [k for k in IDS if k in skipped and k not in out]}


def open_questions(saved: dict | None) -> list[str]:
    saved = saved or {}
    return [k for k in IDS if k not in (saved.get("answers") or {}) and k not in (saved.get("skipped") or [])]


def document(saved: dict) -> str:
    """The answers as one numbered document, or "" when nothing was answered."""
    answers = saved.get("answers") or {}
    if not answers:
        return ""
    out = ["Facts stated by one side in answer to standard questions. They are that person's account, not proof.", ""]
    for n, (k, heading, question, _) in enumerate(QUESTIONS, 1):
        # A line of an answer that starts like a clause or a document header must not become one.
        text = re.sub(r"(?m)^\s*(?=\d|===|(?:Schedule|Annexure|Appendix|Section|Article)\b)", "- ", answers.get(k, UNKNOWN))
        out += [f"{n}. {heading}", question, text, ""]
    return "\n".join(out).rstrip() + "\n"


def to_wire(saved: dict | None) -> dict:
    saved = saved or {}
    return {"questions": [{"id": k, "question": q, "hint": h} for k, _, q, h in QUESTIONS],
            "answers": saved.get("answers") or {}, "skipped": saved.get("skipped") or [],
            "open": open_questions(saved)}
