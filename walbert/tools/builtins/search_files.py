"""
search_files tool - Find files by name pattern.

Adopted from AI-Builder: finds files by glob pattern across the project.
"""

import os
import fnmatch
import logging
from typing import Dict, Any
from walbert.tools.base import BaseTool, ToolResult

logger = logging.getLogger("walbert.tools.builtins.search_files")


class SearchFilesTool(BaseTool):
    name = "search_files"
    description = (
        "Find files by name pattern (glob). "
        "Use this to locate files by name, extension, or partial name. "
        "Example: '*.py' finds all Python files, 'test_*' finds test files."
    )
    parameters: Dict[str, Any] = {
        "pattern": {"type": "string", "description": "Glob pattern to match filenames (e.g., '*.py', 'test_*', '*config*')", "required": True},
        "path": {"type": "string?", "description": "Root path to search in (relative to instance/, default: .)", "required": False},
    }

    def execute(self, params: dict) -> ToolResult:
        pattern = params.get("pattern", "").strip()
        if not pattern:
            return ToolResult(False, "", error="Required parameter 'pattern' is missing or empty")

        search_path = params.get("path", ".")

        # Resolve relative to instance/
        if not os.path.isabs(search_path):
            full_path = os.path.join("instance", search_path)
        else:
            full_path = search_path

        if not os.path.isdir(full_path):
            return ToolResult(False, "", error=f"Directory not found: {search_path}")

        try:
            matches = []
            for root, dirs, files in os.walk(full_path):
                # Skip hidden directories and __pycache__
                dirs[:] = [d for d in dirs if not d.startswith('.') and d != '__pycache__']
                for fname in files:
                    if fnmatch.fnmatch(fname, pattern):
                        rel_path = os.path.relpath(os.path.join(root, fname), full_path)
                        matches.append(f"  {rel_path}")

            output = "\n".join(matches) if matches else f"No files matching '{pattern}' found."
            summary = f"Found {len(matches)} file(s) matching '{pattern}' in {search_path}"

            return ToolResult(True, output, summary=summary)

        except Exception as e:
            return ToolResult(False, "", error=f"Error searching files: {e}")
