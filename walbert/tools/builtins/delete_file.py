"""
delete_file tool - Delete a file from the filesystem.
"""

import os
import logging
from typing import Dict, Any
from walbert.tools.base import BaseTool, ToolResult

logger = logging.getLogger("walbert.tools.builtins.delete_file")


class DeleteFileTool(BaseTool):
    name = "delete_file"
    description = (
        "Delete a file from the filesystem. Use with caution — this is permanent."
    )
    parameters: Dict[str, Any] = {
        "path": {"type": "string", "description": "Path to the file to delete (relative to instance/)", "required": True},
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
            os.remove(full_path)
            return ToolResult(True, f"Deleted {path}", summary=f"Deleted {path}")
        except Exception as e:
            return ToolResult(False, "", error=f"Error deleting file: {e}")
