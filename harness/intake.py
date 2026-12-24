"""Questions about a new matter, answered by the user in their own words before it can be mapped.

A lawyer asks a client what happened; a client does not know which facts matter. Every question must be
answered or deliberately skipped. The answers become one document of the matter, named after it, which is
redacted, reviewed and sent for mapping like any other file. Questions the map raises are added to it once
they are answered."""
from __future__ import annotations

import hashlib
import re

CATEGORY = "Client's Statement of Facts"
MAX_ANSWER = 6000
UNKNOWN = "Not answered."
MAX_QUESTIONS = 12           # from one map
MAX_OPTIONS = 4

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


def _clean(v) -> str:
    if not isinstance(v, str):
        raise ValueError("an answer must be text")
    v = re.sub(r"[^\S\n]+", " ", v.replace("\r\n", "\n").replace("\r", "\n"))
    v = "".join(c for c in v if c == "\n" or c.isprintable()).strip()
    if len(v) > MAX_ANSWER:
        raise ValueError(f"an answer can be at most {MAX_ANSWER:,} characters")
    return v


def _line(v, limit: int) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(v or "")).split())[:limit]


def file_name(matter_name: str) -> str:
    """The matter's own name, without the characters a file name cannot hold."""
    return (re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", matter_name).strip(" .-")[:120] or "Matter") + ".txt"


def from_map(open_facts, saved: dict | None) -> list[dict]:
    """The questions a new map raises, without any the user has already answered or skipped."""
    seen = {q["id"] for q in (saved or {}).get("followups") or []}
    out = []
    for f in open_facts if isinstance(open_facts, list) else []:
        text = _line(f.get("question"), 500) if isinstance(f, dict) else ""
        if not text:
            continue
        qid = "q-" + hashlib.sha256(re.sub(r"\W+", " ", text.lower()).strip().encode()).hexdigest()[:12]
        if qid in seen:
            continue
        seen.add(qid)
        options = f.get("options") if isinstance(f.get("options"), list) else []
        options = list(dict.fromkeys(o for o in (_line(o, 200) for o in options if isinstance(o, str)) if o))
        out.append({"id": qid, "question": text, "why": _line(f.get("why"), 500),
                    "options": options[:MAX_OPTIONS] if len(options) > 1 else []})
    return out[:MAX_QUESTIONS]


def reply(pending: list[dict], body) -> list[dict]:
    """The user's replies to every pending question, as followups; a skipped one has no answer. ValueError if bad."""
    if not isinstance(body, dict) or set(body) - {"answers", "skipped"}:
        raise ValueError("expected answers and skipped")
    answers, skipped = body.get("answers") or {}, body.get("skipped") or []
    ids = {q["id"] for q in pending}
    if not isinstance(answers, dict) or not isinstance(skipped, list) or any(k not in ids for k in [*answers, *skipped]):
        raise ValueError("these questions have changed; reload the matter")
    out = []
    for q in pending:
        text = _clean(answers.get(q["id"], ""))
        if not text and q["id"] not in skipped:
            raise ValueError("answer or skip every question")
        out.append({"id": q["id"], "question": q["question"], "answer": text})
    return out


def validate(body, followups: list[dict] | None = None) -> dict:
    """{"answers": {id: text}, "skipped": [id]} -> the same, cleaned. An answer wins over a skip. ValueError if bad.
    Earlier follow-up questions can be changed the same way; one the body does not mention stays as it was."""
    if not isinstance(body, dict) or set(body) - {"answers", "skipped"}:
        raise ValueError("expected answers and skipped")
    answers, skipped = body.get("answers") or {}, body.get("skipped") or []
    if not isinstance(answers, dict) or not isinstance(skipped, list):
        raise ValueError("expected answers and skipped")
    if any(k not in IDS and k not in {q["id"] for q in followups or []} for k in [*answers, *skipped]):
        raise ValueError("unknown question")
    out = {}
    for k in IDS:
        v = _clean(answers.get(k, ""))
        if v:
            out[k] = v
    saved = {"answers": out, "skipped": [k for k in IDS if k in skipped and k not in out]}
    if followups:
        saved["followups"] = [{**q, "answer": _clean(answers.get(q["id"], ""))}
                              if q["id"] in answers or q["id"] in skipped else q for q in followups]
    return saved


def open_questions(saved: dict | None) -> list[str]:
    saved = saved or {}
    return [k for k in IDS if k not in (saved.get("answers") or {}) and k not in (saved.get("skipped") or [])]


def document(saved: dict) -> str:
    """The answers as one numbered document, or "" when nothing was answered."""
    answers, more = saved.get("answers") or {}, saved.get("followups") or []
    if not answers and not any(q["answer"] for q in more):
        return ""

    def safe(text: str) -> str:
        # A line that starts like a clause or a document header must not become one.
        return re.sub(r"(?m)^\s*(?=\d|===|(?:Schedule|Annexure|Appendix|Section|Article)\b)", "- ", text)
    out = ["Facts stated by one side in answer to standard questions. They are that person's account, not proof.", ""]
    for n, (k, heading, question, _) in enumerate(QUESTIONS, 1):
        out += [f"{n}. {heading}", question, safe(answers.get(k, UNKNOWN)), ""]
    for n, q in enumerate(more, len(QUESTIONS) + 1):
        out += [f"{n}. Follow-up question", safe(q["question"]), safe(q["answer"] or UNKNOWN), ""]
    return "\n".join(out).rstrip() + "\n"


def to_wire(saved: dict | None) -> dict:
    saved = saved or {}
    more = saved.get("followups") or []
    return {"questions": [{"id": k, "question": q, "hint": h} for k, _, q, h in QUESTIONS]
            + [{"id": q["id"], "question": q["question"], "hint": "Asked by Savant after mapping."} for q in more],
            "answers": {**(saved.get("answers") or {}), **{q["id"]: q["answer"] for q in more if q["answer"]}},
            "skipped": (saved.get("skipped") or []) + [q["id"] for q in more if not q["answer"]],
            "open": open_questions(saved), "canExport": bool(document(saved))}
