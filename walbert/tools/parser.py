"""
Tool Parser - Parses flat JSON tool calls from LLM responses.

Format: {"tool": "shell_run", "command": "ls -la"}
All parameters are top-level keys — no "params" wrapper.

Rejects legacy nested format: {"tool": "x", "params": {"path": "a"}}
"""

import json
import logging
import re
from typing import List, Dict, Any, Tuple, Optional

logger = logging.getLogger("walbert.tools.parser")

# Reserved keys that are NOT tool parameters
_RESERVED = {"tool", "params", "rationale"}


def _sanitize_newlines_in_strings(text: str) -> str:
    """Replace actual newlines/CRLF/CR with escaped \\n inside JSON strings.

    The LLM sometimes writes real newlines inside string values instead of
    the two-character sequence \\n.  This walker fixes them so json.loads()
    succeeds.
    """
    result = []
    in_string = False
    escape_next = False
    i = 0
    while i < len(text):
        ch = text[i]
        if escape_next:
            result.append(ch)
            escape_next = False
            i += 1
            continue
        if in_string:
            if ch == '\\':
                result.append(ch)
                escape_next = True
            elif ch == '"':
                result.append(ch)
                in_string = False
            elif ch == '\n':
                result.append('\\n')
            elif ch == '\r':
                if i + 1 < len(text) and text[i + 1] == '\n':
                    result.append('\\r\\n')
                    i += 1  # skip the LF after CR
                else:
                    result.append('\\r')
            elif ch == '\t':
                result.append('\\t')
            else:
                result.append(ch)
        else:
            if ch == '"':
                in_string = True
                result.append(ch)
            else:
                result.append(ch)
        i += 1
    return ''.join(result)


def _try_parse_json(text: str) -> Optional[Dict[str, Any]]:
    """Try to parse *text* as JSON, sanitising newlines first."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Second attempt after sanitising real newlines inside strings
    try:
        return json.loads(_sanitize_newlines_in_strings(text))
    except json.JSONDecodeError:
        return None


def _find_json_objects(text: str) -> List[str]:
    """Find all top-level JSON objects in *text* by tracking brace depth."""
    objects: List[str] = []
    depth = 0
    in_string = False
    escape_next = False
    start = None
    for i, ch in enumerate(text):
        if escape_next:
            escape_next = False
            continue
        if in_string:
            if ch == '\\':
                escape_next = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch == '{':
                if depth == 0:
                    start = i
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0 and start is not None:
                    candidate = text[start:i + 1]
                    if _try_parse_json(candidate) is not None:
                        objects.append(candidate)
                    start = None
            elif ch == '[':
                if depth == 0:
                    start = i
                depth += 1
            elif ch == ']':
                depth -= 1
                if depth == 0 and start is not None:
                    candidate = text[start:i + 1]
                    if _try_parse_json(candidate) is not None:
                        objects.append(candidate)
                    start = None
    return objects


def parse(response: str) -> List[Tuple[str, Dict[str, str], Optional[str]]]:
    """Parse tool calls from LLM response using flat JSON format.

    Format: {"tool": "x", "path": "a", "rationale": "b"}
    All parameters are top-level keys — no "params" wrapper.

    REJECTS legacy nested format: {"tool": "x", "params": {"path": "a"}}

    Returns a list of (tool_name, params_dict, rationale_or_None) tuples.
    """
    json_strs = _find_json_objects(response)

    calls: List[Tuple[str, Dict[str, str], Optional[str]]] = []
    for js in json_strs:
        obj = _try_parse_json(js)
        if obj is None:
            continue

        tool_name = obj.get("tool", "")
        if not tool_name:
            continue

        rationale = obj.get("rationale")

        # Reject legacy nested format: if the ONLY non-reserved key is "params"
        reserved = _RESERVED
        non_reserved = {k: v for k, v in obj.items() if k not in reserved}

        if "params" in obj and len(non_reserved) == 0:
            # Legacy nested format detected — reject it.
            continue

        # Flat format: all non-reserved keys are parameters
        # Convert all values to strings (LLM may send ints/bools)
        params: Dict[str, str] = {
            k: str(v) if not isinstance(v, str) else v
            for k, v in non_reserved.items()
        }

        calls.append((tool_name, params, rationale))

    return calls


def is_done(response: str) -> Tuple[bool, str]:
    """Check if the LLM has indicated completion via task_completed tool call.

    Flat format: {"tool": "task_completed", "summary": "..."}

    Returns (True, summary) if task_completed was found, (False, "") otherwise.
    """
    json_strs = _find_json_objects(response)

    for js in json_strs:
        obj = _try_parse_json(js)
        if obj is None:
            continue

        if obj.get("tool") != "task_completed":
            continue

        summary = obj.get("summary", "Task completed.")
        return True, summary

    return False, ""
