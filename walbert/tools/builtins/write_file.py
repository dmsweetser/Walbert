"""
write_file tool - Write a file with atomic writes (tmp + rename + fsync).

Adopted from AI-Builder: creates parent directories, writes atomically.
"""

import os
import logging
from typing import Dict, Any
from walbert.tools.base import BaseTool, ToolResult

logger = logging.getLogger("walbert.tools.builtins.write_file")


class WriteFileTool(BaseTool):
    name = "write_file"
    description = (
        "Write content to a file. Creates parent directories if needed. "
        "Uses atomic write (tmp file + rename + fsync) to prevent corruption. "
        "OVERWRITES the entire file — do NOT use for appending."
    )
    parameters: Dict[str, Any] = {
        "path": {"type": "string", "description": "Path to write to (relative to instance/)", "required": True},
        "content": {"type": "string", "description": "Full content to write to the file", "required": True},
    }

    def execute(self, params: dict) -> ToolResult:
        path = params.get("path", "").strip()
        content = params.get("content", "")
        if not path:
            return ToolResult(False, "", error="Required parameter 'path' is missing or empty")
        if content is None:
            content = ""

        # Resolve relative to instance/
        if not os.path.isabs(path):
            full_path = os.path.join("instance", path)
        else:
            full_path = path

        try:
            # Create parent directories
            parent_dir = os.path.dirname(full_path)
            if parent_dir:
                os.makedirs(parent_dir, exist_ok=True)

            # Atomic write: tmp + rename + fsync
            tmp_path = full_path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, full_path)

            total_chars = len(content)
            total_lines = content.count("\n") + (1 if content and not content.endswith("\n") else 0)
            total_bytes = os.path.getsize(full_path)

            summary = f"Wrote {path}: {total_chars} chars, {total_lines} lines, {total_bytes} bytes"

            return ToolResult(True, f"Successfully wrote {path} ({total_chars} chars, {total_lines} lines)", summary=summary)

        except Exception as e:
            return ToolResult(False, "", error=f"Error writing file: {e}")
