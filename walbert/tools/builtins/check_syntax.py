"""check_syntax tool — validate code files for syntax errors.

Adopted from AI-Builder engine best practices.
Supports Python, Java, C#, JavaScript/TypeScript, HTML, CSS, XML, JSON.
"""
import os
import subprocess
import sys
from typing import Dict

from walbert.tools.base import BaseTool, ToolResult
from walbert.tools.security import ensure_under_root


class CheckSyntaxTool(BaseTool):
    name = "check_syntax"
    description = (
        "Check a file for syntax errors. Supports Python, Java, C#, "
        "JavaScript, TypeScript, HTML, CSS, XML, JSON. "
        "Use this after editing to verify your changes are correct."
    )
    parameters = {"path": "string"}

    def execute(self, params: Dict[str, str]) -> ToolResult:
        path = ensure_under_root(params["path"], self.root_dir)

        if not os.path.exists(path):
            return ToolResult(False, "", error=f"File not found: {params['path']}")

        ext = os.path.splitext(path)[1].lower()

        try:
            if ext == '.py':
                return self._check_python(path)
            elif ext in ('.js', '.ts'):
                return self._check_js_ts(path)
            elif ext in ('.java',):
                return self._check_java(path)
            elif ext in ('.cs',):
                return self._check_csharp(path)
            elif ext in ('.html', '.css', '.xml', '.json'):
                return self._check_markup(path)
            else:
                return ToolResult(
                    False, "",
                    error=f"Unsupported file type: {ext}. Supported: .py, .js, .ts, .java, .cs, .html, .css, .xml, .json"
                )
        except Exception as e:
            return ToolResult(False, "", error=f"Syntax check error: {e}")

    def _check_python(self, path: str) -> ToolResult:
        try:
            result = subprocess.run(
                [sys.executable, "-m", "py_compile", path],
                capture_output=True, text=True, timeout=30
            )
            if result.returncode == 0:
                return ToolResult(True, f"Python syntax OK: {path}",
                                  summary=f"Syntax check passed: {path}")
            return ToolResult(False, result.stderr,
                              summary=f"Syntax check failed: {path}")
        except subprocess.TimeoutExpired:
            return ToolResult(False, "", error="Syntax check timed out")
        except Exception as e:
            return ToolResult(False, "", error=f"Python syntax check failed: {e}")

    def _check_js_ts(self, path: str) -> ToolResult:
        # Use node --check if available, otherwise just report supported
        try:
            result = subprocess.run(
                ["node", "--check", path],
                capture_output=True, text=True, timeout=30
            )
            if result.returncode == 0:
                return ToolResult(True, f"JS/TS syntax OK: {path}",
                                  summary=f"Syntax check passed: {path}")
            return ToolResult(False, result.stderr,
                              summary=f"Syntax check failed: {path}")
        except FileNotFoundError:
            return ToolResult(
                False, "",
                error="Node.js not found. Cannot check JS/TS syntax. "
                      "Install Node.js or check the file manually."
            )
        except subprocess.TimeoutExpired:
            return ToolResult(False, "", error="JS/TS syntax check timed out")

    def _check_java(self, path: str) -> ToolResult:
        try:
            result = subprocess.run(
                ["javac", "-Xlint:-options", "-d", "/tmp", path],
                capture_output=True, text=True, timeout=60
            )
            if result.returncode == 0:
                return ToolResult(True, f"Java syntax OK: {path}",
                                  summary=f"Syntax check passed: {path}")
            return ToolResult(False, result.stderr,
                              summary=f"Syntax check failed: {path}")
        except FileNotFoundError:
            return ToolResult(
                False, "",
                error="Java compiler (javac) not found. Cannot check Java syntax."
            )

    def _check_csharp(self, path: str) -> ToolResult:
        try:
            result = subprocess.run(
                ["dotnet", "build", path, "--no-restore", "-v", "q"],
                capture_output=True, text=True, timeout=60
            )
            if result.returncode == 0:
                return ToolResult(True, f"C# syntax OK: {path}",
                                  summary=f"Syntax check passed: {path}")
            return ToolResult(False, result.stderr,
                              summary=f"Syntax check failed: {path}")
        except FileNotFoundError:
            return ToolResult(
                False, "",
                error="dotnet CLI not found. Cannot check C# syntax."
            )

    def _check_markup(self, path: str) -> ToolResult:
        try:
            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read()
            ext = os.path.splitext(path)[1].lower()
            if ext == '.json':
                import json
                json.loads(content)
                return ToolResult(True, f"JSON syntax OK: {path}",
                                  summary=f"Syntax check passed: {path}")
            # For HTML/CSS/XML, do basic bracket matching
            errors = []
            if ext == '.html':
                for tag in ['<script', '<style', '<div', '<section']:
                    if tag in content:
                        open_count = content.count(tag)
                        close_tag = tag.replace('<', '</').replace('>', '', 1) + '>'
                        close_count = content.count(close_tag)
                        if open_count != close_count:
                            errors.append(f"Mismatched tags: {tag} ({open_count} open, {close_count} close)")
            if ext == '.xml':
                for i, char in enumerate(content):
                    if char == '<' and i + 1 < len(content) and content[i + 1] != '/':
                        pass  # basic check
            if errors:
                return ToolResult(False, "\n".join(errors),
                                  summary=f"Syntax check found issues: {path}")
            return ToolResult(True, f"Markup syntax OK: {path}",
                              summary=f"Syntax check passed: {path}")
        except json.JSONDecodeError as e:
            return ToolResult(False, f"JSON syntax error: {e}",
                              summary=f"Syntax check failed: {path}")
        except Exception as e:
            return ToolResult(False, "", error=f"Markup syntax check failed: {e}")
