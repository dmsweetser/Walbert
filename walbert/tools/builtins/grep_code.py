"""
grep_code tool - Search file contents for a pattern.

Adopted from AI-Builder: uses subprocess grep with Python fallback,
plus line abbreviation for minified files.
"""

import os
import subprocess
import logging
import re
from typing import Dict, Any
from walbert.tools.base import BaseTool, ToolResult

logger = logging.getLogger("walbert.tools.builtins.grep_code")

_MAX_VISIBLE_LINE = 300


def _abbreviate_line(line: str, max_len: int = _MAX_VISIBLE_LINE) -> str:
    """Truncate long lines with '...' in the middle."""
    if len(line) <= max_len:
        return line
    half = max_len // 2
    return line[:half] + " ... " + line[-(max_len - half - 4):]


class GrepCodeTool(BaseTool):
    name = "grep_code"
    description = (
        "Search file contents for a regex pattern. "
        "Returns matching lines with file paths and line numbers. "
        "Use this to find specific code, configurations, or data across the project. "
        "Use file_pattern to restrict to specific file types (e.g., '*.py', '*.js')."
    )
    parameters: Dict[str, Any] = {
        "pattern": {"type": "string", "description": "Regular expression pattern to search for", "required": True},
        "path": {"type": "string?", "description": "Path to search in (relative to instance/, default: .)", "required": False},
        "file_pattern": {"type": "string?", "description": "Glob pattern to filter files (e.g., '*.py', '*.js')", "required": False},
    }

    def execute(self, params: dict) -> ToolResult:
        pattern = params.get("pattern", "").strip()
        if not pattern:
            return ToolResult(False, "", error="Required parameter 'pattern' is missing or empty")

        search_path = params.get("path", ".")
        file_pattern = params.get("file_pattern", "")

        # Resolve relative to instance/
        if not os.path.isabs(search_path):
            full_path = os.path.join("instance", search_path)
        else:
            full_path = search_path

        if not os.path.isdir(full_path):
            return ToolResult(False, "", error=f"Directory not found: {search_path}")

        try:
            # Use subprocess grep for speed
            cmd = ["grep", "-rn", "-E", pattern, full_path]

            # If file_pattern specified, add --include filter
            if file_pattern:
                cmd.insert(2, "--include=" + file_pattern)

            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)

            output_lines = []
            for line in result.stdout.strip().split("\n"):
                if line:
                    output_lines.append(_abbreviate_line(line))

            output = "\n".join(output_lines) if output_lines else "No matches found."

            summary = f"grep '{pattern}' in {search_path}: {len(output_lines)} match(es)"
            if result.stderr:
                summary += f" (warnings: {len(result.stderr.strip().split(chr(10)))})"

            return ToolResult(True, output, summary=summary)

        except subprocess.TimeoutExpired:
            return ToolResult(False, "", error="grep timed out after 30 seconds")
        except FileNotFoundError:
            # Fallback: Python implementation
            return self._python_grep(pattern, full_path, file_pattern)
        except Exception as e:
            return ToolResult(False, "", error=f"grep error: {e}")

    def _python_grep(self, pattern: str, full_path: str, file_pattern: str) -> ToolResult:
        """Python fallback for grep when subprocess grep is unavailable."""
        try:
            regex = re.compile(pattern)
            matches = []
            for root, dirs, files in os.walk(full_path):
                for fname in sorted(files):
                    if file_pattern:
                        import fnmatch
                        if not fnmatch.fnmatch(fname, file_pattern):
                            continue
                    if not fname.startswith('.'):
                        continue  # Skip hidden files
                    fpath = os.path.join(root, fname)
                    try:
                        with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                            for i, line in enumerate(f, 1):
                                if regex.search(line):
                                    matches.append(_abbreviate_line(f"{fpath}:{i}:{line.rstrip()}"))
                    except (PermissionError, OSError):
                        continue

            output = "\n".join(matches) if matches else "No matches found."
            summary = f"grep '{pattern}' in {full_path}: {len(matches)} match(es)"
            return ToolResult(True, output, summary=summary)

        except Exception as e:
            return ToolResult(False, "", error=f"Python grep error: {e}")
