"""
edit_file tool - Replace text in a file using exact string matching.

Adopted from AI-Builder: replaces the FIRST occurrence of original_text
with new_text. After failure, re-read the file to get fresh content.
"""

import os
import logging
from typing import Dict, Any
from walbert.tools.base import BaseTool, ToolResult

logger = logging.getLogger("walbert.tools.builtins.edit_file")


class EditFileTool(BaseTool):
    name = "edit_file"
    description = (
        "Replace text in a file. Finds the first occurrence of original_text "
        "and replaces it with new_text. The original_text must match exactly, "
        "including whitespace and indentation. After a failed edit, re-read the "
        "file to get the current content before retrying."
    )
    parameters: Dict[str, Any] = {
        "path": {"type": "string", "description": "Path to the file (relative to instance/)", "required": True},
        "original_text": {"type": "string", "description": "Exact text to find (including whitespace/indentation)", "required": True},
        "new_text": {"type": "string", "description": "Text to replace with", "required": True},
    }

    def execute(self, params: dict) -> ToolResult:
        path = params.get("path", "").strip()
        original_text = params.get("original_text", "")
        new_text = params.get("new_text", "")

        if not path:
            return ToolResult(False, "", error="Required parameter 'path' is missing or empty")
        if not original_text:
            return ToolResult(False, "", error="Required parameter 'original_text' is missing or empty")
        if new_text is None:
            new_text = ""

        # Resolve relative to instance/
        if not os.path.isabs(path):
            full_path = os.path.join("instance", path)
        else:
            full_path = path

        if not os.path.isfile(full_path):
            return ToolResult(False, "", error=f"File not found: {path}")

        try:
            with open(full_path, "r", encoding="utf-8") as f:
                content = f.read()

            if original_text not in content:
                # Show first 10 lines for context
                lines = content.split("\n")[:10]
                context = "\n".join(lines)
                return ToolResult(
                    False, "",
                    error=(
                        f"original_text not found in {path}. "
                        f"The file may have been modified. First 10 lines:\n{context}"
                    ),
                    summary=f"Edit failed: original_text not found in {path}"
                )

            new_content = content.replace(original_text, new_text, 1)

            # Atomic write
            tmp_path = full_path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(new_content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, full_path)

            # Count changes
            old_lines = content.count("\n") + (1 if content and not content.endswith("\n") else 0)
            new_lines = new_content.count("\n") + (1 if new_content and not new_content.endswith("\n") else 0)

            summary = f"Edited {path}: replaced 1 occurrence ({old_lines} -> {new_lines} lines)"

            return ToolResult(
                True,
                f"Successfully edited {path} (replaced 1 occurrence)",
                summary=summary
            )

        except Exception as e:
            return ToolResult(False, "", error=f"Error editing file: {e}")
