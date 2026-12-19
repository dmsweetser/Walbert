"""Tool Executor - Dispatches tool calls to their handlers.

Adopted from AI-Builder engine best practices:
- Uses ToolResult for consistent return types
- Supports class-based tools (BaseTool subclasses)
- Proper error handling, logging, and result length limits
- Max result length truncation to prevent context bloat
"""

import logging
from typing import Any, Dict, Tuple

from walbert.tools.base import BaseTool, ToolResult
from walbert.tools.security import ToolError, SecurityError

logger = logging.getLogger("walbert.tools.executor")


def truncate_result(content: str, max_length: int) -> Tuple[str, bool]:
    """Truncate a tool result if it exceeds max_length characters.

    Returns (truncated_content, was_truncated) tuple.
    """
    if max_length <= 0 or len(content) <= max_length:
        return content, False

    tail = content[-200:] if len(content) > max_length + 200 else ""
    truncated = (
        content[:max_length]
        + f'\n\n... [TRUNCATED - output was too long, '
        f"showing first {max_length} of {len(content)} characters]"
    )
    return truncated, True


class ToolExecutor:
    """Executes tools by name with given parameters.

    Supports:
    - Class-based tools (BaseTool subclasses with execute(params) -> ToolResult)

    Features (from AI-Builder):
    - Max result length truncation to prevent context bloat
    - Consistent error handling across all tool types
    - Optional audit trail via output_dir
    """

    DEFAULT_MAX_RESULT_LENGTH = 10000

    def __init__(self, registry, max_result_length: int = DEFAULT_MAX_RESULT_LENGTH,
                 output_dir: str = ""):
        self.registry = registry
        self.max_result_length = max_result_length
        self.output_dir = output_dir

    def execute(self, tool_name: str, params: Dict[str, str]) -> Dict[str, Any]:
        """Execute a tool by name with parameters.

        Returns:
            Dict with 'success', 'content', 'error', 'file_paths', 'summary' keys.
        """
        # (Change #12) Validate required params before access
        tool = self.registry.get_tool(tool_name)
        if not tool:
            available = list(self.registry.list_tools_raw().keys())
            logger.warning(f"Unknown tool: {tool_name}. Available: {available}")
            return {
                "success": False,
                "content": "",
                "error": f"Unknown tool: {tool_name}. Available: {', '.join(available[:10])}",
                "file_paths": [],
                "summary": "",
            }

        # Check if tool has required params
        if hasattr(tool, 'parameters') and isinstance(tool.parameters, dict):
            for pname, pdef in tool.parameters.items():
                is_required = False
                if isinstance(pdef, dict):
                    is_required = pdef.get("required", False)
                elif isinstance(pdef, str) and not pdef.endswith("?"):
                    is_required = True
                if is_required:
                    if pname not in params or not params[pname].strip():
                        return {
                            "success": False,
                            "content": "",
                            "error": f"Required parameter '{pname}' is missing or empty",
                            "file_paths": [],
                            "summary": f"Parameter validation failed for {tool_name}",
                        }

        try:
            result = self._invoke_tool(tool, tool_name, params)

            if not isinstance(result, ToolResult):
                return {
                    "success": False,
                    "content": "",
                    "error": f"Tool returned non-ToolResult: {type(result)}",
                    "file_paths": [],
                    "summary": "",
                }

            # Truncate result content if needed
            truncated, was_truncated = truncate_result(
                result.content, self.max_result_length
            )
            if was_truncated:
                result.content = truncated
                result.summary += " (result truncated)"

            result_dict = result.to_dict()

            # (Change #50) Write tool call audit file
            if self.output_dir:
                try:
                    from walbert.status_file import write_tool_call_file
                    write_tool_call_file(self.output_dir, 0, tool_name, params, result_dict)
                except Exception:
                    pass  # Non-critical

            return result_dict
        except (SecurityError, ToolError) as e:
            logger.warning(f"Tool {tool_name} error: {e}")
            return ToolResult(False, "", error=str(e)).to_dict()
        except Exception as e:
            logger.error(f"Tool execution error ({tool_name}): {e}", exc_info=True)
            return ToolResult(False, "", error=f"Execution error: {str(e)}").to_dict()

    def _invoke_tool(
        self, tool: Any, tool_name: str, params: Dict[str, str]
    ) -> ToolResult:
        """Invoke a tool by name with parameters."""
        # Class-based tool (BaseTool subclass)
        if isinstance(tool, BaseTool):
            return tool.execute(params)

        # Tool registered without being a BaseTool but has an execute method
        if hasattr(tool, "execute") and callable(getattr(tool, "execute")):
            return tool.execute(params)

        return ToolResult(
            False, "", error=f"No handler defined for tool: {tool_name}"
        )
