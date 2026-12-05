"""
Tool Parser - Parses [TOOL:tool_name] ... [TOOL_END] blocks.

Single format: each parameter is a key:value pair on its own line.
Multi-line values continue on subsequent lines until the next key: pattern.
"""

import re
import logging
from typing import List, Dict, Any

logger = logging.getLogger("walbert.tools.parser")

TOOL_START_RE = re.compile(r'\[TOOL:([a-zA-Z0-9_]+)\]')
TOOL_END_RE = re.compile(r'\[TOOL[_:]END\]', re.IGNORECASE)


def parse(text: str) -> List[Dict[str, Any]]:
    """Parse all [TOOL:name]...[TOOL_END] blocks from text."""
    tools = []
    pos = 0

    while pos < len(text):
        start_match = TOOL_START_RE.search(text, pos)
        if not start_match:
            break

        tool_name = start_match.group(1)
        content_start = start_match.end()

        end_match = TOOL_END_RE.search(text, content_start)
        if not end_match:
            content = text[content_start:content_start + 500].strip()
            end_pos = len(text)
            logger.warning(
                f"Tool '{tool_name}' missing [TOOL_END] tag, "
                f"truncating content to 500 chars"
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
    """Parse key:value pairs from tool content.

    - key:value  (single line)
    - key:       (multi-line until next key: or end)
    - key:       (empty value)

    Content >500 chars is likely prose, not params — truncate to limit damage.
    """
    if len(content) > 500:
        content = content[:500]
        logger.debug(
            "Truncating tool content to 500 chars "
            "(likely prose, not params)"
        )

    params = {}
    current_key = None
    current_value_lines = []
    lines = content.split('\n')

    for line in lines:
        stripped = line.rstrip()
        if not stripped:
            if current_key is not None:
                current_value_lines.append('')
            continue

        colon_idx = stripped.find(':')
        if colon_idx > 0 and not stripped[0].isspace() and \
           re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', stripped[:colon_idx]):
            if current_key is not None:
                params[current_key] = '\n'.join(current_value_lines).rstrip()

            current_key = stripped[:colon_idx].strip()
            value_part = stripped[colon_idx + 1:].strip()
            current_value_lines = [value_part] if value_part else []
        else:
            if current_key is not None:
                current_value_lines.append(line)
            else:
                logger.debug(
                    f"Skipping orphaned content: {stripped[:80]}"
                )

    if current_key is not None:
        params[current_key] = '\n'.join(current_value_lines).rstrip()

    return params
