"""Parse and validate LLM JSON output (E33): strip code fences / extra text, check indices."""
from __future__ import annotations

import json
import re
from typing import Any


class LLMOutputError(ValueError):
    """The model output could not be parsed as the expected JSON."""


def extract_json(text: str) -> Any:
    """Return the first JSON object/array in ``text``, tolerating code fences and surrounding prose."""
    if text is None:
        raise LLMOutputError("empty response")
    t = re.sub(r"```(?:json)?", "", text).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    starts = [i for i in (t.find("{"), t.find("[")) if i >= 0]
    if not starts:
        raise LLMOutputError("no JSON object found")
    start = min(starts)
    opener = t[start]
    closer = "}" if opener == "{" else "]"
    depth, in_str, esc = 0, False, False
    for i in range(start, len(t)):
        c = t[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == opener:
            depth += 1
        elif c == closer:
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(t[start:i + 1])
                except json.JSONDecodeError as e:
                    raise LLMOutputError(f"invalid JSON: {e}") from e
    raise LLMOutputError("unterminated JSON")


def valid_index(idx: Any, n: int) -> bool:
    """True if ``idx`` is an int in [0, n)."""
    return isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < n


def fix_span(text: str, span: Any, quote: str | None = None) -> tuple[int, int] | None:
    """Validate a [start, end) span; if wrong but ``quote`` occurs in ``text``, relocate it; else None."""
    if quote:
        pos = text.lower().find(quote.lower())
        if pos >= 0:
            if not (isinstance(span, (list, tuple)) and len(span) == 2 and text[span[0]:span[1]].lower() == quote.lower()):
                return (pos, pos + len(quote))
    if isinstance(span, (list, tuple)) and len(span) == 2 and all(isinstance(x, int) for x in span):
        s, e = span
        if 0 <= s < e <= len(text):
            return (s, e)
    return None
