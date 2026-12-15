#!/usr/bin/env python3
"""Run small local Ollama models on a question set, with or without the document map.

Usage: python harness/run_local.py --questions eval/<file>.json --models gemma3:12b,llama3.1:8b
           --conditions nomap,map [--only ID1,ID2] [--num-ctx 32768] [--max-rounds 20]
           [--max-seconds 900] [--host http://127.0.0.1:11434]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import tools  # noqa: E402

MAX_TOOL_RESULT = 6_000
TRIM_PLACEHOLDER = "[earlier tool output removed to save space]"
DEFAULT_NUM_CTX = 32_768
STOP_WORDS = {
    "a", "an", "the", "of", "to", "in", "for", "and", "or", "is", "are", "was", "were",
    "under", "section", "sections", "act", "this", "that", "these", "those", "with", "by",
    "on", "as", "at", "from", "be", "been", "being", "it", "its", "not", "any", "all",
    "may", "must", "shall", "can", "could", "would", "should", "if", "then", "than",
    "which", "who", "what", "when", "where", "how", "does", "do", "did", "has", "have",
    "had", "into", "about", "over", "after", "before", "also", "such", "other",
}
_THINK_RE = re.compile(r"<think\b[^>]*>.*?</think\s*>", re.S | re.I)
_OPEN_THINK_RE = re.compile(r"<think\b[^>]*>.*$", re.S | re.I)


class OllamaHTTPError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status = status
        self.body = body


class OllamaToolsUnsupported(Exception):
    """Raised when a native-tools request is rejected by the model."""


class ToolBlockError(ValueError):
    """Raised when a text-protocol tool block is present but malformed."""


# ------------------------------------------------------------------ HTTP

def _post_json(host: str, path: str, payload: dict, timeout: float = 3600) -> dict:
    url = host.rstrip("/") + path
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise OllamaHTTPError(exc.code, body) from exc
    except urllib.error.URLError as exc:
        raise ConnectionError(str(exc.reason)) from exc


def ollama_chat(host: str, payload: dict, timeout: float = 3600) -> dict:
    return _post_json(host, "/api/chat", payload, timeout)


def ollama_show(host: str, model: str, timeout: float = 60) -> dict:
    return _post_json(host, "/api/show", {"model": model}, timeout)


def unload_model(host: str, model: str) -> None:
    try:
        _post_json(host, "/api/generate", {"model": model, "keep_alive": 0}, timeout=60)
    except Exception as exc:  # noqa: BLE001 - unloading is best effort
        print(f"  (could not unload {model}: {exc})", file=sys.stderr, flush=True)


def _model_context_length(model_info: dict) -> int | None:
    lengths: list[int] = []
    for key, value in (model_info or {}).items():
        if isinstance(key, str) and key.endswith(".context_length"):
            try:
                number = int(value)
            except (TypeError, ValueError):
                continue
            if number > 0:
                lengths.append(number)
    return max(lengths) if lengths else None


def configure_model(default_num_ctx: int, info: dict) -> tuple[int, bool]:
    """Return (num_ctx, supports_tools) from an /api/show reply."""
    info = info or {}
    context_length = _model_context_length(info.get("model_info") or {})
    num_ctx = min(default_num_ctx, context_length) if context_length else default_num_ctx
    capabilities = info.get("capabilities") or []
    return num_ctx, ("tools" in capabilities)


def strip_think(text: str) -> str:
    """Remove <think>...</think> blocks (and an unclosed trailing <think>) from model content."""
    if not isinstance(text, str):
        return text or ""
    cleaned = _THINK_RE.sub("", text)
    cleaned = _OPEN_THINK_RE.sub("", cleaned)
    return cleaned.strip()


# ------------------------------------------------------------------ tool schemas

def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


def tool_schemas(condition: str) -> list[dict]:
    schemas = [
        _tool(
            "search_document",
            "Search the document text with a Python regular expression. Returns the match count "
            "and snippets with character offsets usable with read_document.",
            {
                "pattern": {"type": "string", "description": "Python regular expression."},
                "case_insensitive": {"type": "boolean", "description": "Ignore case."},
                "max_matches": {"type": "integer", "description": "Snippets to return, 1 to 20."},
                "context_chars": {"type": "integer", "description": "Context on each side, 0 to 300."},
            },
            ["pattern"],
        ),
        _tool(
            "read_document",
            "Read a slice of the document text by character offset.",
            {
                "offset": {"type": "integer", "description": "Start character offset, 0 or more."},
                "length": {"type": "integer", "description": "Characters to read, 1 to 6000."},
            },
            ["offset", "length"],
        ),
    ]
    if condition == "map":
        schemas.extend([
            _tool(
                "search_map",
                "Search the document map for entries and groups relevant to a query.",
                {
                    "query": {"type": "string", "description": "Plain-English search query."},
                    "max_results": {"type": "integer", "description": "Results to return, 1 to 15."},
                },
                ["query"],
            ),
            _tool(
                "get_map_entry",
                "Get the full map entry or group by id.",
                {"id": {"type": "string", "description": "Entry id, or group:<name>."}},
                ["id"],
            ),
        ])
    return schemas


# ------------------------------------------------------------------ map search

def _tokens(text: str) -> list[str]:
    return [
        token for token in re.findall(r"[a-z0-9]+", (text or "").lower())
        if token not in STOP_WORDS and len(token) > 1
    ]


def _one_line(text: str, limit: int = 220) -> str:
    line = " ".join((text or "").split())
    return line if len(line) <= limit else line[:limit].rstrip() + "..."


def rank_map(map_data: dict, query: str, max_results: int = 8) -> list[dict]:
    """Rank map entries and groups by keyword overlap, keywords/topics first."""
    max_results = min(max(int(max_results or 8), 1), 15)
    query_tokens = set(_tokens(query))
    if not query_tokens:
        return []
    results: list[dict] = []
    for entry in map_data.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        rule = entry.get("rule") or {}
        modifiers = [m for m in (entry.get("modifiers") or []) if isinstance(m, dict)]
        score = 0
        score += 3 * len(query_tokens & set(_tokens(entry.get("topic", ""))))
        score += 3 * len(query_tokens & set(_tokens(" ".join(entry.get("keywords") or []))))
        score += 1 * len(query_tokens & set(_tokens(rule.get("summary", ""))))
        score += 2 * len(query_tokens & set(_tokens(entry.get("group", ""))))
        score += 1 * len(query_tokens & set(_tokens(" ".join(str(m.get("effect", "")) for m in modifiers))))
        score += 2 * len(query_tokens & set(_tokens(" ".join(str(m.get("ref", "")) for m in modifiers))))
        if score:
            silent = sum(1 for modifier in modifiers if modifier.get("silent"))
            results.append({
                "kind": "entry",
                "score": score,
                "id": entry.get("id", ""),
                "topic": entry.get("topic", ""),
                "rule_ref": rule.get("ref", ""),
                "summary": rule.get("summary", ""),
                "modifiers": len(modifiers),
                "silent_modifiers": silent,
                "group": entry.get("group", ""),
                "details": [
                    f"{'SILENT ' if m.get('silent') else ''}{m.get('kind', 'modifier')} "
                    f"{m.get('ref', '')}: {_one_line(str(m.get('effect', '')), 160)}"
                    for m in sorted(modifiers, key=lambda m: (
                        -len(query_tokens & set(_tokens(f"{m.get('ref', '')} {m.get('effect', '')} {m.get('kind', '')}"))),
                        not m.get("silent")))[:MAX_INLINE_DETAILS]
                ],
            })
    for group in map_data.get("groups") or []:
        if not isinstance(group, dict):
            continue
        name = group.get("name", "")
        description = group.get("description", "")
        score = 3 * len(query_tokens & set(_tokens(f"{name} {description}")))
        member_text = " ".join(
            f"{m.get('quote', '')} {m.get('wording_note', '')}"
            for m in (group.get("members") or []) if isinstance(m, dict)
        )
        score += 1 * len(query_tokens & set(_tokens(member_text)))
        if score:
            results.append({
                "kind": "group",
                "score": score,
                "id": f"group:{name}",
                "topic": "group",
                "rule_ref": "",
                "summary": description,
                "modifiers": len(group.get("members") or []),
                "silent_modifiers": 0,
                "group": name,
                "details": [
                    f"member {m.get('ref', '')} ({m.get('part', '')})"
                    for m in (group.get("members") or []) if isinstance(m, dict)
                ][:MAX_GROUP_MEMBERS_INLINE],
            })
    results.sort(key=lambda item: (-item["score"], item["id"]))
    return results[:max_results]


MAX_INLINE_DETAILS = 8
TOP_RESULTS_WITH_FULL_DETAILS = 3
DETAILS_FOR_OTHER_RESULTS = 2
MAX_GROUP_MEMBERS_INLINE = 15


def format_map_results(results: list[dict]) -> str:
    if not results:
        return "No matching map entries."
    lines = []
    for rank, result in enumerate(results):
        if result["kind"] == "entry":
            line = (f"{result['id']} | topic={result['topic']} | ref={result['rule_ref']} | "
                    f"modifiers={result['modifiers']} | silent_modifiers={result['silent_modifiers']} | "
                    f"{_one_line(result['summary'])}")
            if result["group"]:
                line += f" | group={result['group']}"
        else:
            line = (f"{result['id']} | topic=group | members={result['modifiers']} | "
                    f"{_one_line(result['summary'])}")
        lines.append(line)
        details = result.get("details") or []
        if rank >= TOP_RESULTS_WITH_FULL_DETAILS:
            details = details[:DETAILS_FOR_OTHER_RESULTS]
        lines.extend(f"    - {detail}" for detail in details)
    return "\n".join(lines)


def get_map_entry_text(map_data: dict, entry_id: str) -> str:
    if entry_id.startswith("group:"):
        name = entry_id[6:]
        for group in map_data.get("groups") or []:
            if isinstance(group, dict) and group.get("name") == name:
                return json.dumps(group, ensure_ascii=False, indent=2)
    for group in map_data.get("groups") or []:
        if isinstance(group, dict) and group.get("name") == entry_id:
            return json.dumps(group, ensure_ascii=False, indent=2)
    for entry in map_data.get("entries") or []:
        if isinstance(entry, dict) and entry.get("id") == entry_id:
            return json.dumps(entry, ensure_ascii=False, indent=2)
    return json.dumps({"error": "not_found", "message": f"No entry or group with id {entry_id!r}"})


# ------------------------------------------------------------------ tool execution

def truncate_tool_result(text: str, limit: int = MAX_TOOL_RESULT) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[truncated {len(text) - limit} chars]"


def _bool_arg(value) -> bool:
    """Models often send booleans as strings ("false"); bool("false") would be True."""
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "y")
    return bool(value)


def _int_arg(args: dict, name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(args.get(name, default))
    except (TypeError, ValueError):
        value = default
    return min(max(value, low), high)


def execute_tool(name: str, args: dict, ctx: tools.ToolContext, map_data: dict | None) -> str:
    try:
        if name == "search_document":
            result = tools.tool_search_document(
                ctx, "doc_1",
                str(args.get("pattern", "")),
                _bool_arg(args.get("case_insensitive", False)),
                _int_arg(args, "max_matches", 10, 1, 20),
                _int_arg(args, "context_chars", 200, 0, 300),
            )
        elif name == "read_document":
            result = tools.tool_read_document(
                ctx, "doc_1",
                _int_arg(args, "offset", 0, 0, 10**12),
                _int_arg(args, "length", 4000, 1, 6000),
            )
        elif name == "search_map":
            if map_data is None:
                raise tools.ToolError("map_unavailable", "No document map is available")
            results = rank_map(map_data, str(args.get("query", "")),
                               _int_arg(args, "max_results", 8, 1, 15))
            return truncate_tool_result(format_map_results(results))
        elif name == "get_map_entry":
            if map_data is None:
                raise tools.ToolError("map_unavailable", "No document map is available")
            return truncate_tool_result(get_map_entry_text(map_data, str(args.get("id", ""))))
        else:
            result = {"error": "unknown_tool", "message": f"No tool named {name!r}"}
    except tools.ToolError as exc:
        result = {"error": exc.code, "message": exc.message}
    except Exception as exc:  # noqa: BLE001 - returned to the model
        result = {"error": "internal_error", "message": f"{type(exc).__name__}: {exc}"}
    if isinstance(result, dict):
        return truncate_tool_result(json.dumps(result, ensure_ascii=False))
    return truncate_tool_result(str(result))


# ------------------------------------------------------------------ text protocol

_TOOL_BLOCK_RE = re.compile(r"```tool\s*(.*?)```", re.S)


def parse_text_tool(content: str) -> dict | None:
    match = _TOOL_BLOCK_RE.search(content or "")
    if not match:
        return None
    raw = match.group(1).strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ToolBlockError(f"Malformed tool JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        raise ToolBlockError("Tool block must be an object with a string 'name'")
    arguments = data.get("arguments", {})
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ToolBlockError("'arguments' must be an object")
    return {"name": data["name"], "arguments": arguments}


MAX_NUDGES = 2
_INTENT_RE = re.compile(
    r"\b(let me|let's|i will|i'll|i need to|we need to|i should|i would need to)\b[^.\n]{0,60}?"
    r"\b(search|look|check|find|review|read)\b", re.I)


def parse_loose_tool(content: str, names: set[str]) -> dict | None:
    """Find a tool call written as plain text (e.g. <tool>{...}</tool>, a ```json block, or bare
    JSON) by a model whose native tool calls the server did not parse. Returns {name, arguments}."""
    decoder = json.JSONDecoder()
    text = content or ""
    pos = text.find("{")
    while pos >= 0:
        try:
            value, _ = decoder.raw_decode(text, pos)
        except json.JSONDecodeError:
            value = None
        if isinstance(value, dict):
            inner = value.get("function") if isinstance(value.get("function"), dict) else value
            name = inner.get("name") if isinstance(inner.get("name"), str) else (
                value.get("function") if isinstance(value.get("function"), str) else None)
            if name in names:
                args = inner.get("arguments", inner.get("parameters", {}))
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {}
                return {"name": name, "arguments": args if isinstance(args, dict) else {}}
        pos = text.find("{", pos + 1)
    return None


def nudge_for(visible: str, tool_calls_so_far: int) -> str | None:
    """A short reminder when a model answers without ever searching, or says it will search but
    does not call a tool. Applied identically in every condition."""
    if tool_calls_so_far == 0:
        return ("You have not searched the document yet. Use the tools to search it before "
                "answering: call a tool now.")
    if _INTENT_RE.search(visible or ""):
        return "Go ahead: call the tool now instead of describing the search."
    return None


# ------------------------------------------------------------------ context trimming

def _estimate_tokens(messages: list[dict]) -> float:
    total = 0.0
    for message in messages:
        total += len(str(message.get("content") or "")) / 3.5
        for call in message.get("tool_calls") or []:
            total += len(json.dumps(call)) / 3.5
    return total


def _is_tool_result(message: dict) -> bool:
    if message.get("role") == "tool":
        return True
    return (message.get("role") == "user"
            and str(message.get("content", "")).startswith("TOOL RESULT ("))


def trim_history(messages: list[dict], num_ctx: int) -> list[dict]:
    """Replace the oldest tool results until the context fits, keeping system and latest messages."""
    limit = num_ctx * 0.85
    cursor = 1
    while _estimate_tokens(messages) > limit:
        replaced = False
        while cursor < len(messages) - 1:
            message = messages[cursor]
            cursor += 1
            if _is_tool_result(message) and message.get("content") != TRIM_PLACEHOLDER:
                message["content"] = TRIM_PLACEHOLDER
                replaced = True
                break
        if not replaced:
            break
    return messages


# ------------------------------------------------------------------ prompts and loop

def map_overview(map_data: dict) -> str:
    outline = map_data.get("outline") or []
    if isinstance(outline, dict):
        outline = outline.get("parts") or []
    lines: list[str] = []
    if outline:
        lines.append("Outline:")
        for part in outline:
            if isinstance(part, dict):
                lines.append(f"- {part.get('id', '')}: {part.get('title', '')}")
    rules = map_data.get("global_rules") or []
    if rules:
        lines.append("Global rules:")
        for rule in rules:
            if isinstance(rule, dict):
                lines.append(f"- {rule.get('ref', '')}: {rule.get('rule', '')}")
    text = "\n".join(lines) or "(no outline or global rules)"
    if len(text) > 12_000:
        text = text[:12_000] + "\n...[map overview truncated]"
    return text


def build_system_prompt(title: str, text_len: int, condition: str,
                        map_data: dict | None, protocol: str) -> str:
    lines = [
        f"Document: {title}",
        f"Length: {text_len:,} characters.",
        "The user's question is about this document.",
        "",
        "Tools:",
        "- search_document(pattern, case_insensitive, max_matches, context_chars): search the "
        "document text with a regular expression; returns matches and offsets.",
        "- read_document(offset, length): read a slice of the document text by character offset.",
    ]
    if condition == "map":
        lines.extend([
            "- search_map(query, max_results): search the document map for relevant entries and groups.",
            "- get_map_entry(id): get a full map entry or group by id.",
        ])
    if protocol == "text":
        lines.extend([
            "",
            "To use a tool, emit exactly one block per turn:",
            "```tool",
            '{"name": "...", "arguments": {...}}',
            "```",
            "After a tool result, either call another tool or give your final answer.",
        ])
    lines.extend(["", "Search the document before answering. Cite the provisions you rely on."])
    if condition == "map":
        lines.extend(["", "Document map overview:", map_overview(map_data or {})])
    return "\n".join(lines)


def _remaining_timeout(started: float, max_seconds: int) -> float:
    return max(1.0, max_seconds - (time.monotonic() - started) + 30.0)


def agent_loop(model: str, condition: str, question: str, ctx: tools.ToolContext,
               map_data: dict | None, num_ctx: int, max_rounds: int, max_seconds: int,
               host: str, protocol: str, title: str, text_len: int,
               chat_fn: Callable[..., dict] = ollama_chat) -> dict:
    started = time.monotonic()
    system_prompt = build_system_prompt(
        title=title,
        text_len=text_len,
        condition=condition,
        map_data=map_data,
        protocol=protocol,
    )
    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": question},
    ]
    rounds = 0
    nudges = 0
    loose_calls = 0
    tool_names = {schema["function"]["name"] for schema in tool_schemas(condition)}
    tool_log: list[dict] = []
    prompt_tokens = 0
    output_tokens = 0
    stopped_by = "answer"
    error: str | None = None
    answer = ""
    raw_final_message: str | None = None

    while True:
        if time.monotonic() - started > max_seconds:
            stopped_by = "max_seconds"
            break
        if rounds >= max_rounds:
            stopped_by = "max_rounds"
            break

        trim_history(messages, num_ctx)
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"num_ctx": num_ctx, "temperature": 0},
        }
        if protocol == "native":
            payload["tools"] = tool_schemas(condition)

        try:
            response = chat_fn(host, payload, timeout=_remaining_timeout(started, max_seconds))
        except OllamaHTTPError as exc:
            if protocol == "native" and exc.status == 400 and "does not support tools" in exc.body.lower():
                raise OllamaToolsUnsupported(str(exc)) from exc
            error = f"{type(exc).__name__}: {exc}"
            stopped_by = "error"
            break
        except Exception as exc:  # noqa: BLE001 - recorded in the result
            error = f"{type(exc).__name__}: {exc}"
            stopped_by = "error"
            break

        prompt_tokens += int(response.get("prompt_eval_count") or 0)
        output_tokens += int(response.get("eval_count") or 0)
        message = response.get("message") or {}
        content = message.get("content") or ""
        visible = strip_think(content)
        calls = message.get("tool_calls") or []
        if protocol == "native" and not calls:
            loose = parse_loose_tool(visible, tool_names)
            if loose is not None:
                calls = [{"function": loose}]
                loose_calls += 1

        if protocol == "native" and calls:
            messages.append({"role": "assistant", "content": visible, "tool_calls": calls})
            for call in calls:
                function = call.get("function") or {}
                name = function.get("name") or "unknown"
                args = function.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {"_raw": args}
                if not isinstance(args, dict):
                    args = {}
                result = execute_tool(name, args, ctx, map_data)
                tool_log.append({
                    "round": rounds + 1,
                    "tool": name,
                    "arguments": args,
                    "result_length": len(result),
                })
                messages.append({"role": "tool", "content": result, "tool_name": name})
            rounds += 1
            continue

        if protocol == "text":
            try:
                call = parse_text_tool(visible)
            except ToolBlockError as exc:
                messages.append({"role": "assistant", "content": visible})
                messages.append({
                    "role": "user",
                    "content": f"TOOL RESULT (parse_error): {exc}. "
                               f"Emit one valid ```tool block or answer.",
                })
                rounds += 1
                continue
            if call is None:
                call = parse_loose_tool(visible, tool_names)
                if call is not None:
                    loose_calls += 1
            if call is not None:
                messages.append({"role": "assistant", "content": visible})
                name = call["name"]
                args = call["arguments"]
                result = execute_tool(name, args, ctx, map_data)
                tool_log.append({
                    "round": rounds + 1,
                    "tool": name,
                    "arguments": args,
                    "result_length": len(result),
                })
                messages.append({
                    "role": "user",
                    "content": f"TOOL RESULT ({name}): {result}",
                })
                rounds += 1
                continue

        nudge = nudge_for(visible, len(tool_log))
        if nudge and nudges < MAX_NUDGES:
            nudges += 1
            messages.append({"role": "assistant", "content": visible})
            messages.append({"role": "user", "content": nudge})
            rounds += 1
            continue

        answer = visible
        if answer != content:
            raw_final_message = content
        stopped_by = "answer"
        break

    if stopped_by in ("max_rounds", "max_seconds"):
        messages.append({"role": "user", "content": "Stop using tools now and give your best final answer."})
        trim_history(messages, num_ctx)
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"num_ctx": num_ctx, "temperature": 0},
        }
        try:
            response = chat_fn(host, payload, timeout=_remaining_timeout(started, max_seconds))
            prompt_tokens += int(response.get("prompt_eval_count") or 0)
            output_tokens += int(response.get("eval_count") or 0)
            final_content = (response.get("message") or {}).get("content") or ""
            answer = strip_think(final_content)
            if answer != final_content:
                raw_final_message = final_content
        except Exception as exc:  # noqa: BLE001 - recorded in the result
            error = f"{type(exc).__name__}: {exc}"
            stopped_by = "error"

    return {
        "protocol": protocol,
        "seconds": round(time.monotonic() - started, 1),
        "rounds": rounds,
        "tool_calls": len(tool_log),
        "tool_log": tool_log,
        "nudges": nudges,
        "loose_tool_calls": loose_calls,
        "prompt_tokens": prompt_tokens,
        "output_tokens": output_tokens,
        "stopped_by": stopped_by,
        "error": error,
        "answer": answer,
        "raw_final_message": raw_final_message,
    }


# ------------------------------------------------------------------ run orchestration

def run_question(model: str, condition: str, question: dict, doc_text: str,
                 map_data: dict | None, args: argparse.Namespace, protocol: str,
                 chat_fn: Callable[..., dict] = ollama_chat,
                 num_ctx: int | None = None) -> dict:
    effective_num_ctx = args.num_ctx if num_ctx is None else num_ctx
    with tempfile.TemporaryDirectory(prefix="local-tools-") as temp_dir:
        ctx = tools.ToolContext(Path(temp_dir))
        ctx.register_text(doc_text, f"{question['doc']}.txt")
        record = agent_loop(
            model, condition, question["question"], ctx, map_data,
            effective_num_ctx, args.max_rounds, args.max_seconds, args.host, protocol,
            title=question.get("doc", ""), text_len=len(doc_text), chat_fn=chat_fn,
        )
    record.update({
        "id": question["id"],
        "model": model,
        "condition": condition,
        "num_ctx": effective_num_ctx,
    })
    return record


def _error_record(exc: Exception, protocol: str, num_ctx: int) -> dict:
    return {
        "protocol": protocol,
        "seconds": 0.0,
        "rounds": 0,
        "tool_calls": 0,
        "tool_log": [],
        "prompt_tokens": 0,
        "output_tokens": 0,
        "stopped_by": "error",
        "error": f"{type(exc).__name__}: {exc}",
        "answer": "",
        "raw_final_message": None,
        "num_ctx": num_ctx,
    }


def write_question_md(path: Path, question: dict, record: dict) -> None:
    lines = [
        f"# {question['id']}",
        "",
        f"**Question:** {question['question']}",
        "",
        "**Answer:**",
        "",
        record.get("answer") or f"(no answer) {record.get('error') or ''}",
        "",
        "## Tool calls",
        "",
    ]
    log = record.get("tool_log") or []
    if log:
        for item in log:
            lines.append(f"- round {item['round']}: `{item['tool']}` "
                         f"{json.dumps(item['arguments'], ensure_ascii=False)} "
                         f"-> {item['result_length']} chars")
    else:
        lines.append("(none)")
    raw = record.get("raw_final_message")
    if raw:
        lines.extend(["", "## Raw final message", "", "```", raw, "```"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_document_text(doc_id: str, doc_spec: dict) -> str:
    path = ROOT / "documents" / ".extracted" / f"{doc_id}.txt"
    if path.exists():
        return path.read_text(encoding="utf-8")
    if not doc_spec.get("files"):
        raise SystemExit(f"Missing extracted text for {doc_id}: {path}")
    import run_baseline
    return run_baseline.document_text(doc_id, doc_spec)


def main(argv: list[str] | None = None,
         show_fn: Callable[..., dict] = ollama_show) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--questions", required=True)
    parser.add_argument("--models", required=True, help="comma-separated Ollama model names")
    parser.add_argument("--conditions", required=True, help="nomap,map")
    parser.add_argument("--only", help="comma-separated question ids")
    parser.add_argument("--num-ctx", type=int, default=DEFAULT_NUM_CTX)
    parser.add_argument("--max-rounds", type=int, default=20)
    parser.add_argument("--max-seconds", type=int, default=900)
    parser.add_argument("--host", default="http://127.0.0.1:11434")
    args = parser.parse_args(argv)

    spec = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    documents = spec.get("documents") or {}
    questions = spec.get("questions") or []
    if args.only:
        wanted = {item.strip() for item in args.only.split(",")}
        questions = [q for q in questions if q.get("id") in wanted]
        if not questions:
            raise SystemExit(f"No questions match {args.only}")

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    conditions = [c.strip() for c in args.conditions.split(",") if c.strip()]
    for condition in conditions:
        if condition not in ("nomap", "map"):
            raise SystemExit(f"Unknown condition {condition!r}; use nomap or map")

    run_dir = ROOT / "runs" / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-local"
    run_dir.mkdir(parents=True, exist_ok=True)
    results_path = run_dir / "results.jsonl"
    print(f"Run directory: {run_dir}", flush=True)

    map_cache: dict[str, dict] = {}
    doc_cache: dict[str, str] = {}
    previous_model: str | None = None

    with open(results_path, "w", encoding="utf-8") as results:
        for model in models:
            if previous_model is not None:
                unload_model(args.host, previous_model)
            previous_model = model
            model_dir = run_dir / model.replace(":", "_").replace("/", "_")
            protocol: str | None = None
            model_num_ctx = args.num_ctx

            try:
                info = show_fn(args.host, model)
            except Exception as exc:  # noqa: BLE001 - keep the old fallback
                info = None
                print(f"{model}: /api/show unavailable ({exc}); using num_ctx={model_num_ctx}",
                      flush=True)

            if info is not None:
                model_num_ctx, supports_tools = configure_model(args.num_ctx, info)
                print(f"{model}: num_ctx={model_num_ctx}", flush=True)
                if not supports_tools:
                    protocol = "text"
                    print(f"{model}: tools not listed by /api/show; using the text tool protocol",
                          flush=True)

            for condition in conditions:
                for question in questions:
                    doc_id = question["doc"]
                    map_data = None
                    if condition == "map":
                        map_path = ROOT / "maps" / f"{doc_id}.json"
                        if not map_path.exists():
                            print(f"{model} {condition} {question['id']}: skipped "
                                  f"(missing {map_path})", flush=True)
                            continue
                        if doc_id not in map_cache:
                            map_cache[doc_id] = json.loads(map_path.read_text(encoding="utf-8"))
                        map_data = map_cache[doc_id]

                    if doc_id not in doc_cache:
                        doc_cache[doc_id] = load_document_text(doc_id, documents.get(doc_id, {}))
                    doc_text = doc_cache[doc_id]

                    while True:
                        chosen = protocol or "native"
                        try:
                            record = run_question(
                                model, condition, question, doc_text, map_data, args, chosen,
                                num_ctx=model_num_ctx,
                            )
                            protocol = chosen
                            break
                        except OllamaToolsUnsupported as exc:
                            if chosen == "text":
                                record = _error_record(exc, chosen, model_num_ctx)
                                break
                            protocol = "text"
                            print(f"{model}: tools not supported; switching to the text tool protocol",
                                  flush=True)
                        except Exception as exc:  # noqa: BLE001 - record and continue
                            record = _error_record(exc, chosen, model_num_ctx)
                            break

                    record.update({
                        "id": question["id"],
                        "model": model,
                        "condition": condition,
                    })
                    output_path = model_dir / condition / f"{question['id']}.md"
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    write_question_md(output_path, question, record)
                    result = {
                        key: record.get(key)
                        for key in ("id", "model", "condition", "protocol", "num_ctx", "seconds",
                                    "rounds", "tool_calls", "nudges", "loose_tool_calls", "prompt_tokens", "output_tokens",
                                    "stopped_by", "error", "answer")
                    }
                    results.write(json.dumps(result, ensure_ascii=False) + "\n")
                    results.flush()
                    print(f"{model} {condition} {question['id']}: {record['stopped_by']} "
                          f"in {record['seconds']} s, {record['tool_calls']} tool calls", flush=True)

    print(f"Results: {results_path}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

