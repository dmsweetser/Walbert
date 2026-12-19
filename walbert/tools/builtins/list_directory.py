"""
list_directory tool - List directory contents with size metadata.

Adopted from AI-Builder: returns file sizes and types for informed decisions.
"""

import os
import logging
from typing import Dict, Any
from walbert.tools.base import BaseTool, ToolResult

logger = logging.getLogger("walbert.tools.builtins.list_directory")


class ListDirectoryTool(BaseTool):
    name = "list_directory"
    description = (
        "List files and directories in the specified path. "
        "Returns file names, sizes, and types. Use this to explore the project structure "
        "before reading or editing files."
    )
    parameters: Dict[str, Any] = {
        "path": {"type": "string", "description": "Path to list (relative to instance/)", "required": True},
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

        if not os.path.isdir(full_path):
            return ToolResult(False, "", error=f"Directory not found: {path}")

        try:
            entries = []
            total_files = 0
            total_dirs = 0
            total_size = 0

            for entry in sorted(os.scandir(full_path), key=lambda e: (not e.is_dir(), e.name.lower())):
                if entry.is_dir():
                    total_dirs += 1
                    entries.append(f"  [DIR]  {entry.name}/")
                else:
                    total_files += 1
                    try:
                        size = entry.stat().st_size
                        total_size += size
                        size_str = f"{size:,}B"
                    except OSError:
                        size_str = "?"
                    entries.append(f"  [FILE] {entry.name} ({size_str})")

            summary = f"Listed {path}: {total_files} files, {total_dirs} dirs, {total_size:,} bytes total"
            content = f"{path}:\n" + "\n".join(entries) if entries else f"{path}: (empty)"

            return ToolResult(True, content, summary=summary)

        except PermissionError:
            return ToolResult(False, "", error=f"Permission denied: {path}")
        except Exception as e:
            return ToolResult(False, "", error=f"Error listing directory: {e}")
