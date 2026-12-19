"""
read_file tool - Read a file's contents with size metadata.

Adopted from AI-Builder: returns total character count, line count, and byte size
in the summary so the LLM can make informed decisions about truncation.
"""

import os
import logging
from typing import Dict, Any
from walbert.tools.base import BaseTool, ToolResult

logger = logging.getLogger("walbert.tools.builtins.read_file")

_DEFAULT_MAX_CHARS = 10000


class ReadFileTool(BaseTool):
    name = "read_file"
    description = (
        "Read a file's contents. Results are truncated to 10000 characters by default — "
        "the response summary includes the total character count, line count, and byte size "
        "so you know the file's full size. For files that must be read entirely (no truncation), "
        "use read_full_file. Always prefer read_file over read_full_file."
    )
    parameters: Dict[str, Any] = {
        "path": {"type": "string", "description": "Path to the file to read (relative to instance/)", "required": True},
        "max_chars": {"type": "string?", "description": "Maximum characters to return (default: 10000). Use a lower number for large files.", "required": False},
    }

    def execute(self, params: dict) -> ToolResult:
        path = params.get("path", "").strip()
        if not path:
            return ToolResult(False, "", error="Required parameter 'path' is missing or empty")

        max_chars = int(params.get("max_chars", 10000)) if params.get("max_chars") else _DEFAULT_MAX_CHARS

        # Resolve relative to instance/
        if not os.path.isabs(path):
            full_path = os.path.join("instance", path)
        else:
            full_path = path

        if not os.path.isfile(full_path):
            return ToolResult(False, "", error=f"File not found: {path}")

        try:
            with open(full_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()

            total_chars = len(content)
            total_lines = content.count("\n") + (1 if content and not content.endswith("\n") else 0)
            total_bytes = os.path.getsize(full_path)

            if max_chars > 0 and total_chars > max_chars:
                content = content[:max_chars] + f"\n\n... [TRUNCATED - output was too long, showing first {max_chars} of {total_chars} characters]"
                truncated = True
            else:
                truncated = False

            summary = f"Read {path}: {total_chars} chars, {total_lines} lines, {total_bytes} bytes"
            if truncated:
                summary += " (truncated)"

            return ToolResult(True, content, summary=summary)

        except PermissionError:
            return ToolResult(False, "", error=f"Permission denied: {path}")
        except Exception as e:
            return ToolResult(False, "", error=f"Error reading file: {e}")
