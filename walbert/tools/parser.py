"""
Tool Parser - Parses [TOOL_START][TOOL_NAME]...[TOOL_END] blocks.

Format:
    [TOOL_START]
    tool_name
    [PARAM]
    param_name
    param_value
    [PARAM]
    another_param
    another_value
    [TOOL_END]
"""

import re
import logging
from typing import List, Dict, Any

logger = logging.getLogger("walbert.tools.parser")

TOOL_START_RE = re.compile(r'\[TOOL_START\]')
TOOL_NAME_RE = re.compile(r'^([a-zA-Z_][a-zA-Z0-9_]*)')
PARAM_RE = re.compile(r'\[PARAM\]')
TOOL_END_RE = re.compile(r'\[TOOL_END\]')


def parse(text: str) -> List[Dict[str, Any]]:
    """Parse all [TOOL_START]...[TOOL_END] blocks from text.

    Returns a list of dicts with 'name' and 'params' keys.
    """
    tools = []
    pos = 0

    while pos < len(text):
        start_match = TOOL_START_RE.search(text, pos)
        if not start_match:
            break

        # After [TOOL_START], expect tool name on next line(s)
        after_start = text[start_match.end():]
        name_match = TOOL_NAME_RE.match(after_start.lstrip())
        if not name_match:
            # Not a valid tool block — skip past [TOOL_START]
            pos = start_match.end()
            continue

        tool_name = name_match.group(1)
        # Find the end of the tool name line to get content start
        first_nl = after_start.find('\n')
        if first_nl == -1:
            # No newline after tool name — content starts right after name
            content_start = start_match.end() + len(after_start)
        else:
            content_start = start_match.end() + first_nl + 1

        end_match = TOOL_END_RE.search(text, content_start)
        if not end_match:
            content = text[content_start:content_start + 8192].strip()
            end_pos = len(text)
            logger.warning(
                f"Tool '{tool_name}' missing [TOOL_END] tag, "
                f"truncating content to 8192 chars"
            )
        else:
            content = text[content_start:end_match.start()].strip()
            end_pos = end_match.end()

        params = _parse_params(content)
        tools.append({
            "name": tool_name,
            "params": params,
        })

        pos = end_pos

    return tools


def _parse_params(content: str) -> Dict[str, str]:
    """Parse [PARAM] name value blocks from content.

    Params are sequential:
        [PARAM]
        param_name
        param_value
        [PARAM]
        next_name
        next_value
    """
    params = {}
    current_name = None
    lines = content.split('\n')
    i = 0

    while i < len(lines):
        line = lines[i].strip()

        if line == '[PARAM]':
            # Next non-empty line is the param name
            i += 1
            while i < len(lines) and not lines[i].strip():
                i += 1
            if i >= len(lines):
                logger.warning("Unexpected end of content after [PARAM]")
                break
            current_name = lines[i].strip()
            i += 1
            # Next non-empty line is the param value
            while i < len(lines) and not lines[i].strip():
                i += 1
            if i >= len(lines):
                params[current_name] = ''
                logger.warning(f"Param '{current_name}' has no value")
                break
            value = lines[i].strip()
            # Collect continuation lines (non-empty, non-[PARAM] lines)
            i += 1
            while i < len(lines):
                next_line = lines[i].strip()
                if next_line == '[PARAM]':
                    break
                if next_line:
                    value += '\n' + next_line
                i += 1
            params[current_name] = value

        else:
            # Skip orphaned lines outside [PARAM] blocks
            if line:
                logger.debug(f"Skipping orphaned content: {line[:80]}")
            i += 1

    return params
