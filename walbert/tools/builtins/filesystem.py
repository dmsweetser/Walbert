"""
Filesystem tools - read, write, list, search, delete, copy files.

Adopted from AI-Builder engine best practices:
- Uses ToolResult for consistent return types
- Uses ensure_under_root for path security
- Proper error handling and logging
"""

import os
import shutil
import logging
from typing import List

from walbert.tools.base import BaseTool, ToolResult
from walbert.tools.security import ensure_under_root, truncate_tool_result

logger = logging.getLogger("walbert.tools.builtins.filesystem")


class ReadFileTool(BaseTool):
    name = "filesystem_read"
    description = (
        "Read the contents of a file. Returns the full text content. "
        "Includes a summary with total character count, line count, and byte size. "
        "For large files, content may be truncated but the summary always tells you the full size. "
        "Use read_file_range for reading specific line ranges, or read_full_file to bypass truncation."
    )
    parameters = {"path": "string"}

    def execute(self, params: dict) -> ToolResult:
        path = ensure_under_root(params["path"], self.root_dir)

        if not os.path.exists(path):
            return ToolResult(False, "", error=f"File not found: {params['path']}")

        if not os.path.isfile(path):
            return ToolResult(False, "", error=f"Not a file: {params['path']}")

        try:
            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read()

            total_chars = len(content)
            total_lines = len(content.splitlines())
            total_bytes = os.path.getsize(path)

            # Truncate very large files to prevent context overflow
            max_display = 50000
            truncated = False
            if total_chars > max_display:
                content = (
                    f"# {params['path']}\n"
                    f"# Size: {total_chars} chars, {total_lines} lines, {total_bytes} bytes\n"
                    f"# (truncated, showing first {max_display} of {total_chars} chars)\n"
                    f"{content[:max_display]}\n"
                    f"... [TRUNCATED - output was too long]\n"
                    f"# End of file"
                )
                truncated = True

            return ToolResult(
                True, content,
                summary=f"{total_chars} chars, {total_lines} lines, {total_bytes} bytes"
                + (" (truncated)" if truncated else "")
            )
        except PermissionError:
            return ToolResult(False, "", error=f"Permission denied: {params['path']}")
        except Exception as e:
            return ToolResult(False, "", error=f"Error reading file: {e}")


class ReadFileRangeTool(BaseTool):
    name = "read_file_range"
    description = (
        "Read a specific range of lines from a file. "
        "Useful for large files where you only need a section. "
        "Lines are 1-indexed. The summary includes the total line count."
    )
    parameters = {"path": "string", "line_start": "string?", "line_end": "string?"}

    def execute(self, params: dict) -> ToolResult:
        path = ensure_under_root(params["path"], self.root_dir)

        if not os.path.exists(path):
            return ToolResult(False, "", error=f"File not found: {params['path']}")

        if not os.path.isfile(path):
            return ToolResult(False, "", error=f"Not a file: {params['path']}")

        try:
            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                all_lines = f.readlines()

            total_lines = len(all_lines)
            line_start = int(params.get("line_start", 1))
            line_end = int(params.get("line_end", total_lines))

            # Clamp to valid range
            line_start = max(1, min(line_start, total_lines))
            line_end = max(line_start, min(line_end, total_lines))

            # Read lines (1-indexed -> 0-indexed)
            content = ''.join(all_lines[line_start - 1:line_end])

            return ToolResult(
                True, content,
                summary=f"Lines {line_start}-{line_end} of {total_lines} total lines"
            )
        except Exception as e:
            return ToolResult(False, "", error=f"Error reading file range: {e}")


class ReadFullFileTool(BaseTool):
    name = "read_full_file"
    description = (
        "Read the ENTIRE contents of a file with no truncation. "
        "WARNING: This can return huge amounts of text and cause context overflow. "
        "Only use this when you have checked read_file's summary and determined "
        "the full content is genuinely required. NEVER default to read_full_file."
    )
    parameters = {"path": "string"}

    def execute(self, params: dict) -> ToolResult:
        path = ensure_under_root(params["path"], self.root_dir)

        if not os.path.exists(path):
            return ToolResult(False, "", error=f"File not found: {params['path']}")

        if not os.path.isfile(path):
            return ToolResult(False, "", error=f"Not a file: {params['path']}")

        try:
            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read()

            total_chars = len(content)
            total_lines = len(content.splitlines())
            total_bytes = os.path.getsize(path)

            return ToolResult(
                True, content,
                summary=f"{total_chars} chars, {total_lines} lines, {total_bytes} bytes (full, untruncated)"
            )
        except Exception as e:
            return ToolResult(False, "", error=f"Error reading file: {e}")


class WriteFileTool(BaseTool):
    name = "filesystem_write"
    description = "Write content to a file. Creates parent directories if needed."
    parameters = {"path": "string", "content": "string"}

    def execute(self, params: dict) -> ToolResult:
        path = ensure_under_root(params["path"], self.root_dir)

        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)

            # Atomic write: tmp + fsync + replace
            tmp_path = path + '.tmp_write'
            with open(tmp_path, 'w', encoding='utf-8') as f:
                f.write(params["content"])
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)

            # Verify the write
            with open(path, 'r', encoding='utf-8') as f:
                written = f.read()
            if written != params["content"]:
                return ToolResult(False, "", error="File verification failed: written content does not match")

            return ToolResult(
                True, f"Successfully wrote {len(params['content'])} characters to {params['path']}",
                summary=f"Created/overwrote: {params['path']}",
                file_paths=[path]
            )
        except Exception as e:
            return ToolResult(False, "", error=f"Error writing file: {e}")


class ListDirectoryTool(BaseTool):
    name = "filesystem_list"
    description = "List files and directories in a directory."
    parameters = {"path": "string", "recursive": "string?"}

    def execute(self, params: dict) -> ToolResult:
        path = ensure_under_root(params["path"], self.root_dir)

        if not os.path.exists(path):
            return ToolResult(False, "", error=f"Directory not found: {params['path']}")

        if not os.path.isdir(path):
            return ToolResult(False, "", error=f"Not a directory: {params['path']}")

        recursive = params.get("recursive", "false").lower() in ("true", "1", "yes")
        entries = []

        try:
            if recursive:
                for root, dirs, files in os.walk(path):
                    rel = os.path.relpath(root, path)
                    indent = "  " * (root.count(os.sep) - path.count(os.sep))
                    if rel != '.':
                        entries.append(f"{indent}[DIR] {rel}/")
                    for f in sorted(files):
                        fp = os.path.join(root, f)
                        size = os.path.getsize(fp)
                        entries.append(f"{indent}  {f} ({size} bytes)")
            else:
                items = sorted(os.listdir(path))
                for item in items:
                    full = os.path.join(path, item)
                    if os.path.isdir(full):
                        entries.append(f"[DIR] {item}/")
                    else:
                        size = os.path.getsize(full)
                        entries.append(f"      {item} ({size} bytes)")
        except PermissionError:
            return ToolResult(False, "", error=f"Permission denied: {params['path']}")

        return ToolResult(
            True, f"# Contents of {params['path']} ({len(entries)} items)\n" + "\n".join(entries),
            summary=f"{len(entries)} items in {params['path']}"
        )


class SearchFilesTool(BaseTool):
    name = "filesystem_search"
    description = "Search for files matching a glob pattern in a directory tree."
    parameters = {"path": "string", "pattern": "string"}

    def execute(self, params: dict) -> ToolResult:
        import fnmatch
        path = ensure_under_root(params["path"], self.root_dir)

        if not os.path.exists(path):
            return ToolResult(False, "", error=f"Path not found: {params['path']}")

        matches = []
        try:
            for root, dirs, files in os.walk(path):
                for f in files:
                    if fnmatch.fnmatch(f, params["pattern"]):
                        full = os.path.join(root, f)
                        size = os.path.getsize(full)
                        rel = os.path.relpath(full, path)
                        matches.append(f"  {rel} ({size} bytes)")
        except PermissionError:
            return ToolResult(False, "", error="Permission denied in some directories")

        if matches:
            return ToolResult(
                True, f"# Found {len(matches)} matches for '{params['pattern']}' in {params['path']}\n" + "\n".join(matches),
                summary=f"{len(matches)} matches for '{params['pattern']}'"
            )
        else:
            return ToolResult(True, f"No files matching '{params['pattern']}' found in {params['path']}")


class DeletePathTool(BaseTool):
    name = "filesystem_delete"
    description = "Delete a file or empty directory. Use with caution."
    parameters = {"path": "string"}

    def execute(self, params: dict) -> ToolResult:
        path = ensure_under_root(params["path"], self.root_dir)

        if not os.path.exists(path):
            return ToolResult(False, "", error=f"Path not found: {params['path']}")

        try:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
                return ToolResult(True, f"Deleted directory: {params['path']}", file_paths=[path])
            else:
                os.remove(path)
                return ToolResult(True, f"Deleted file: {params['path']}", file_paths=[path])
        except Exception as e:
            return ToolResult(False, "", error=f"Error deleting path: {e}")


class CopyFileTool(BaseTool):
    name = "filesystem_copy"
    description = "Copy a file from source to destination."
    parameters = {"src": "string", "dst": "string"}

    def execute(self, params: dict) -> ToolResult:
        src = ensure_under_root(params["src"], self.root_dir)
        dst = ensure_under_root(params["dst"], self.root_dir)

        if not os.path.exists(src):
            return ToolResult(False, "", error=f"Source not found: {params['src']}")

        try:
            parent = os.path.dirname(dst)
            if parent:
                os.makedirs(parent, exist_ok=True)
            shutil.copy2(src, dst)
            size = os.path.getsize(dst)
            return ToolResult(
                True, f"Copied {params['src']} -> {params['dst']} ({size} bytes)",
                summary=f"Copied {params['src']} to {params['dst']}",
                file_paths=[dst]
            )
        except Exception as e:
            return ToolResult(False, "", error=f"Error copying file: {e}")


# ===================================================================
# Backward-compatible function wrappers (for handler-path references)
# ===================================================================

def read_file(path: str, **kwargs) -> str:
    """Legacy wrapper for ReadFileTool."""
    tool = ReadFileTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path})
    return result.content if result.success else f"Error: {result.error}"


def write_file(path: str, content: str, **kwargs) -> str:
    """Legacy wrapper for WriteFileTool."""
    tool = WriteFileTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path, "content": content})
    return result.content if result.success else f"Error: {result.error}"


def list_directory(path: str, recursive: str = "false", **kwargs) -> str:
    """Legacy wrapper for ListDirectoryTool."""
    tool = ListDirectoryTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path, "recursive": recursive})
    return result.content if result.success else f"Error: {result.error}"


def search_files(path: str, pattern: str, **kwargs) -> str:
    """Legacy wrapper for SearchFilesTool."""
    tool = SearchFilesTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path, "pattern": pattern})
    return result.content if result.success else f"Error: {result.error}"


def delete_path(path: str, **kwargs) -> str:
    """Legacy wrapper for DeletePathTool."""
    tool = DeletePathTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path})
    return result.content if result.success else f"Error: {result.error}"


def copy_file(src: str, dst: str, **kwargs) -> str:
    """Legacy wrapper for CopyFileTool."""
    tool = CopyFileTool(kwargs.get("root_dir", ""))
    result = tool.execute({"src": src, "dst": dst})
    return result.content if result.success else f"Error: {result.error}"


# ===================================================================
# New tools from AI-Builder: list_directory_deep, grep_code, grep_code_dir, search_files_dir
# ===================================================================
import json
import re as _re


class ListDirectoryDeepTool(BaseTool):
    name = "list_directory_deep"
    description = (
        "Recursively list files and directories up to a given depth. "
        "Returns JSON with name, type, path, and size for each entry."
    )
    parameters = {"path": "string", "depth": "string?"}

    def execute(self, params: dict) -> ToolResult:
        path = ensure_under_root(params["path"], self.root_dir)
        depth = int(params.get("depth", "2"))
        entries = []
        self._walk_dir(path, "", depth, entries)
        return ToolResult(True, json.dumps(entries, indent=2), summary=f"{len(entries)} entries")

    def _walk_dir(self, full_path: str, rel_prefix: str, depth: int, entries: list):
        if depth < 0:
            return
        try:
            for item in sorted(os.listdir(full_path)):
                full_item = os.path.join(full_path, item)
                rel_item = os.path.join(rel_prefix, item) if rel_prefix else item
                is_dir = os.path.isdir(full_item)
                try:
                    size = os.path.getsize(full_item) if not is_dir else None
                except OSError:
                    size = None
                entries.append({
                    "name": item,
                    "type": "directory" if is_dir else "file",
                    "path": rel_item,
                    "size": size,
                })
                if is_dir and depth > 0:
                    self._walk_dir(full_item, rel_item, depth - 1, entries)
        except PermissionError:
            entries.append({"name": rel_prefix, "type": "permission_denied", "path": rel_prefix})
        except OSError as e:
            entries.append({"name": rel_prefix, "type": "error", "path": rel_prefix, "error": str(e)})


class GrepCodeTool(BaseTool):
    name = "grep_code"
    description = (
        "Search file contents for a text pattern across the entire project. "
        "Returns matching lines with file paths and line numbers."
    )
    parameters = {"pattern": "string", "file_pattern": "string?"}

    def execute(self, params: dict) -> ToolResult:
        import fnmatch
        path = ensure_under_root(".", self.root_dir)
        pattern = params["pattern"]
        file_pattern = params.get("file_pattern", "*")
        matches = []
        count = 0
        for root, dirs, files in os.walk(path):
            # Skip hidden directories and common non-source dirs
            dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ('node_modules', '__pycache__', '.git', 'venv', 'env')]
            for f in files:
                if not fnmatch.fnmatch(f, file_pattern):
                    continue
                try:
                    with open(os.path.join(root, f), 'r', encoding='utf-8', errors='replace') as fh:
                        for i, line in enumerate(fh, 1):
                            if pattern in line:
                                rel = os.path.relpath(os.path.join(root, f), self.root_dir)
                                matches.append(f"  {rel}:{i}: {line.rstrip()}")
                                count += 1
                                if count >= 500:
                                    return ToolResult(True, "\n".join(matches),
                                                      summary=f"{count} matches (truncated at 500)")
                except (OSError, PermissionError):
                    pass
        if matches:
            return ToolResult(True, "\n".join(matches),
                              summary=f"{count} matches for '{pattern}'")
        return ToolResult(True, f"No matches for '{pattern}'")


class GrepCodeDirTool(BaseTool):
    name = "grep_code_dir"
    description = (
        "Search file contents for a pattern within a specific directory. "
        "Narrower scope than grep_code."
    )
    parameters = {"pattern": "string", "directory": "string", "file_pattern": "string?"}

    def execute(self, params: dict) -> ToolResult:
        import fnmatch
        path = ensure_under_root(params["directory"], self.root_dir)
        pattern = params["pattern"]
        file_pattern = params.get("file_pattern", "*")
        matches = []
        count = 0
        for root, dirs, files in os.walk(path):
            dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ('node_modules', '__pycache__', '.git', 'venv', 'env')]
            for f in files:
                if not fnmatch.fnmatch(f, file_pattern):
                    continue
                try:
                    with open(os.path.join(root, f), 'r', encoding='utf-8', errors='replace') as fh:
                        for i, line in enumerate(fh, 1):
                            if pattern in line:
                                rel = os.path.relpath(os.path.join(root, f), self.root_dir)
                                matches.append(f"  {rel}:{i}: {line.rstrip()}")
                                count += 1
                                if count >= 500:
                                    return ToolResult(True, "\n".join(matches),
                                                      summary=f"{count} matches (truncated at 500)")
                except (OSError, PermissionError):
                    pass
        if matches:
            return ToolResult(True, "\n".join(matches),
                              summary=f"{count} matches for '{pattern}'")
        return ToolResult(True, f"No matches for '{pattern}'")


class SearchFilesDirTool(BaseTool):
    name = "search_files_dir"
    description = (
        "Search for files matching a glob pattern within a specific directory."
    )
    parameters = {"directory": "string", "pattern": "string"}

    def execute(self, params: dict) -> ToolResult:
        import fnmatch
        path = ensure_under_root(params["directory"], self.root_dir)
        pattern = params["pattern"]
        matches = []
        try:
            for root, dirs, files in os.walk(path):
                for f in files:
                    if fnmatch.fnmatch(f, pattern):
                        full = os.path.join(root, f)
                        size = os.path.getsize(full)
                        rel = os.path.relpath(full, self.root_dir)
                        matches.append(f"  {rel} ({size} bytes)")
        except PermissionError:
            return ToolResult(False, "", error="Permission denied in some directories")
        if matches:
            return ToolResult(
                True, f"# Found {len(matches)} matches for '{pattern}' in {params['directory']}\n" + "\n".join(matches),
                summary=f"{len(matches)} matches for '{pattern}'"
            )
        return ToolResult(True, f"No files matching '{pattern}' found in {params['directory']}")


# Backward-compatible wrappers for new tools
def read_file_range(path: str, line_start: str = "1", line_end: str = "0", **kwargs) -> str:
    tool = ReadFileRangeTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path, "line_start": line_start, "line_end": line_end})
    return result.content if result.success else f"Error: {result.error}"


def read_full_file(path: str, **kwargs) -> str:
    tool = ReadFullFileTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path})
    return result.content if result.success else f"Error: {result.error}"


def list_directory_deep(path: str, depth: str = "2", **kwargs) -> str:
    tool = ListDirectoryDeepTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path, "depth": depth})
    return result.content if result.success else f"Error: {result.error}"


def grep_code(pattern: str, file_pattern: str = "*", **kwargs) -> str:
    tool = GrepCodeTool(kwargs.get("root_dir", ""))
    result = tool.execute({"pattern": pattern, "file_pattern": file_pattern})
    return result.content if result.success else f"Error: {result.error}"


def grep_code_dir(pattern: str, directory: str, file_pattern: str = "*", **kwargs) -> str:
    tool = GrepCodeDirTool(kwargs.get("root_dir", ""))
    result = tool.execute({"pattern": pattern, "directory": directory, "file_pattern": file_pattern})
    return result.content if result.success else f"Error: {result.error}"


def search_files_dir(directory: str, pattern: str, **kwargs) -> str:
    tool = SearchFilesDirTool(kwargs.get("root_dir", ""))
    result = tool.execute({"directory": directory, "pattern": pattern})
    return result.content if result.success else f"Error: {result.error}"


def check_syntax(path: str, **kwargs) -> str:
    from walbert.tools.builtins.check_syntax import CheckSyntaxTool
    tool = CheckSyntaxTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path})
    return result.content if result.success else f"Error: {result.error}"


def edit_file(path: str, original_text: str, new_text: str, **kwargs) -> str:
    from walbert.tools.builtins.edit_file import EditFileTool
    tool = EditFileTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path, "original_text": original_text, "new_text": new_text})
    return result.content if result.success else f"Error: {result.error}"
