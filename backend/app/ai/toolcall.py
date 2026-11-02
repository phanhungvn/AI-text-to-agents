"""Strict text-based tool-call protocol.

The model must answer with exactly one JSON object:

    {"type": "tool_call", "tool": "...", "arguments": {...}}
    {"type": "final", "message": "...", "artifacts": ["file.docx"]}

Anything that cannot be authenticated as one of those two shapes is *never*
executed. There is deliberately no regex that guesses a command from prose.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

MAX_REPAIRS = 2
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.I)


@dataclass(frozen=True)
class ParsedCall:
    kind: str  # tool_call | final
    tool: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    message: str = ""
    artifacts: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParseFailure:
    reason: str


def parse(text: str) -> ParsedCall | ParseFailure:
    if not isinstance(text, str) or not text.strip():
        return ParseFailure("Model trả về nội dung rỗng.")
    candidate = _unwrap(text)
    try:
        value = json.loads(candidate)
    except ValueError:
        extracted = _first_object(candidate)
        if extracted is None:
            return ParseFailure("Phản hồi không phải một JSON object hợp lệ.")
        try:
            value = json.loads(extracted)
        except ValueError:
            return ParseFailure("Phản hồi chứa JSON hỏng.")
    if not isinstance(value, dict):
        return ParseFailure("Phản hồi phải là một JSON object.")
    return _validate(value)


def _validate(value: dict[str, Any]) -> ParsedCall | ParseFailure:
    kind = value.get("type")
    if kind == "tool_call":
        tool = value.get("tool")
        arguments = value.get("arguments", {})
        if not isinstance(tool, str) or not tool.strip():
            return ParseFailure("tool_call thiếu tên công cụ.")
        if not isinstance(arguments, dict):
            return ParseFailure("arguments phải là một JSON object.")
        return ParsedCall(kind="tool_call", tool=tool.strip(), arguments=arguments)
    if kind == "final":
        message = value.get("message")
        if not isinstance(message, str) or not message.strip():
            return ParseFailure("final thiếu message.")
        raw_artifacts = value.get("artifacts") or []
        artifacts = tuple(a for a in raw_artifacts if isinstance(a, str))[:50] \
            if isinstance(raw_artifacts, list) else ()
        return ParsedCall(kind="final", message=message.strip(), artifacts=artifacts)
    return ParseFailure(f"Loại phản hồi không được hỗ trợ: {kind!r}")


def _unwrap(text: str) -> str:
    stripped = text.strip()
    stripped = _FENCE_RE.sub("", stripped)
    return stripped.strip()


def _first_object(text: str) -> str | None:
    """Return the first balanced {...} block, ignoring prose around it."""
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
    return None


REPAIR_INSTRUCTION = (
    "Phản hồi trước của bạn không tuân thủ định dạng. Hãy trả lời LẠI bằng đúng một "
    "JSON object duy nhất, không kèm markdown, không kèm giải thích. Hai dạng được phép:\n"
    '{"type":"tool_call","tool":"<tên công cụ>","arguments":{...}}\n'
    '{"type":"final","message":"<nội dung cho người dùng>","artifacts":["<file>"]}\n'
    "Nếu bạn không chắc chắn, hãy dùng dạng final."
)
