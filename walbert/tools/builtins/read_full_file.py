"""
read_full_file tool - Read a file's complete contents without truncation.

WARNING: This can return huge amounts of text and cause context overflow.
Only use for small-to-medium files (<~10000 chars) where complete content
is needed for correct editing.
"""

import os
import logging
from typing import Dict, Any
from walbert.tools.base import BaseTool, ToolResult

logger = logging.getLogger("walbert.tools.builtins.read_full_file")


class ReadFullFileTool(BaseTool):
    name = "read_full_file"
    description = (
        "Read the FULL contents of a file with no truncation. "
        "WARNING: This can return huge amounts of text and cause context overflow. "
        "Only use for small-to-medium files (<~10000 chars) where complete content is needed. "
        "For large files, use read_file instead."
    )
    parameters: Dict[str, Any] = {
        "path": {"type": "string", "description": "Path to the file to read (relative to instance/)", "required": True},
    }

    def execute(self, params: dict) -> ToolResult:
        path = params.get("path", "").strip()
        if not path:
            return ToolResult(False, "", error="Required parameter 'path' is missing or empty")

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

            summary = f"Read {path}: {total_chars} chars, {total_lines} lines, {total_bytes} bytes (full content)"

            return ToolResult(True, content, summary=summary)

        except PermissionError:
            return ToolResult(False, "", error=f"Permission denied: {path}")
        except Exception as e:
            return ToolResult(False, "", error=f"Error reading file: {e}")
