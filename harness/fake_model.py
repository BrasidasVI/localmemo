"""Scripted stand-in for the SubQ Responses client, for --dry-run and tests.

It enforces the one API rule the loop must respect: every function_call from the previous
response must be answered by a function_call_output in the next request.
"""

from __future__ import annotations

import itertools
import json


class FakeAPIError(Exception):
    """Mimics an openai.APIStatusError closely enough for the loop's retry logic."""

    def __init__(self, status_code: int, message: str, headers: dict | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.headers = headers or {}


class _Resp:
    def __init__(self, data: dict):
        self._data = data

    def model_dump(self, **_):
        return json.loads(json.dumps(self._data))


def fn_call(name: str, args: dict, call_id: str | None = None) -> dict:
    return {"type": "function_call", "name": name, "arguments": json.dumps(args),
            "call_id": call_id or f"call_{name}_{id(args)}", "status": "completed"}


def message(text: str) -> dict:
    return {"type": "message", "role": "assistant",
            "content": [{"type": "output_text", "text": text, "annotations": []}]}


def web_search(query: str) -> dict:
    return {"type": "web_search_call", "status": "completed", "action": {"type": "search", "query": query}}


def response(*items, status="completed", usage=None) -> dict:
    return {"status": status, "output": list(items),
            "usage": usage or {"input_tokens": 100, "output_tokens": 20,
                               "input_tokens_details": {"cached_tokens": 10},
                               "output_tokens_details": {"reasoning_tokens": 5}}}


class _Responses:
    def __init__(self, owner):
        self.owner = owner

    def create(self, **req):
        o = self.owner
        o.requests.append(json.loads(json.dumps(req, default=str)))
        if o.pending_call_ids is not None and req.get("previous_response_id") is None:
            raise FakeAPIError(400, "follow-up request without previous_response_id")
        if req.get("previous_response_id") is not None:
            if req["previous_response_id"] != o.last_id:
                raise FakeAPIError(400, "previous_response_id is not the latest response")
            answered = {i.get("call_id") for i in req.get("input", []) if isinstance(i, dict)
                        and i.get("type") == "function_call_output"}
            missing = set(o.pending_call_ids or []) - answered
            if missing:
                raise FakeAPIError(400, f"No tool output found for function call(s) {sorted(missing)}")
        step = next(o.script)
        if isinstance(step, BaseException):
            raise step
        data = dict(step)
        data["id"] = f"resp_{next(o.ids)}"
        o.last_id = data["id"]
        o.pending_call_ids = [i["call_id"] for i in data["output"] if i.get("type") == "function_call"]
        return _Resp(data)


class FakeClient:
    def __init__(self, script):
        self.script = iter(script)
        self.requests: list[dict] = []
        self.ids = itertools.count(1)
        self.last_id = None
        self.pending_call_ids = None
        self.responses = _Responses(self)


def dry_run_script(refused_url: str = "http://127.0.0.1/") -> list:
    """Default CLI dry run: a refused fetch, then tools on the registered fixture (doc_1)."""
    return [
        response(web_search("example search"), fn_call("fetch_url", {"url": refused_url}, "c1")),
        response(
            fn_call("measure_document", {"file_id": "doc_1"}, "c2"),
            fn_call("search_document", {"file_id": "doc_1", "pattern": r"notwithstanding",
                                        "case_insensitive": True, "max_matches": 5,
                                        "context_chars": 80}, "c3"),
        ),
        response(fn_call("read_document", {"file_id": "doc_1", "offset": 0, "length": 200}, "c4")),
        response(message("Dry run finished: all tools were called.")),
    ]
