"""
Tool Registry - Manages the collection of available tools.

Keeps only the essential tool set:
- shell_run, shell_script: Execute shell commands
- python_execute: Execute Python code
- peer_send: Send messages to peer Walbert instances
- create_tool, list_tools, get_tool: Dynamic tool creation
- task_completed: Signal task completion
- respond_to_user: Communicate with user without ending run
- request_user_input: Request interactive user input
- db_query: Execute SQL queries against the Walbert database
"""

import json
import os
import logging
import uuid
from typing import Dict, Any, Optional, List

from walbert.tools.base import BaseTool, ToolResult
from walbert.tools.security import ToolError, EngineError

logger = logging.getLogger("walbert.tools.registry")


# ---------------------------------------------------------------------------
# Default tool instances (class-based — no handler strings)
# ---------------------------------------------------------------------------

def _make_shell_run():
    from walbert.tools.builtins.shell import ShellRunTool
    return ShellRunTool("")


def _make_shell_script():
    from walbert.tools.builtins.shell import ShellScriptTool
    return ShellScriptTool("")


def _make_python_execute():
    from walbert.tools.builtins.python import ExecutePythonTool
    return ExecutePythonTool("")


def _make_peer_send():
    from walbert.tools.builtins.shell import PeerSendTool
    return PeerSendTool("")


def _make_task_completed():
    from walbert.tools.builtins.system import TaskCompletedTool
    return TaskCompletedTool("")


def _make_respond_to_user():
    from walbert.tools.builtins.system import RespondToUserTool
    return RespondToUserTool()


def _make_request_user_input():
    from walbert.tools.builtins.system import RequestUserInputTool
    return RequestUserInputTool("")


def _make_db_query():
    from walbert.tools.builtins.shell import DbQueryTool
    return DbQueryTool("")


def _make_create_tool():
    from walbert.tools.builtins.shell import CreateTool
    return CreateTool("")


def _make_list_tools():
    from walbert.tools.builtins.shell import ListToolsTool
    return ListToolsTool("")


def _make_get_tool():
    from walbert.tools.builtins.shell import GetTool
    return GetTool("")


def _make_update_self_awareness():
    from walbert.tools.builtins.state import UpdateSelfAwarenessTool
    return UpdateSelfAwarenessTool("")


def _make_update_user_awareness():
    from walbert.tools.builtins.state import UpdateUserAwarenessTool
    return UpdateUserAwarenessTool("")


def _make_update_user_directive():
    from walbert.tools.builtins.state import UpdateUserDirectiveTool
    return UpdateUserDirectiveTool("")


def _make_update_immediate_task():
    from walbert.tools.builtins.state import UpdateImmediateTaskTool
    return UpdateImmediateTaskTool("")


def _make_update_ultimate_task():
    from walbert.tools.builtins.state import UpdateUltimateTaskTool
    return UpdateUltimateTaskTool("")


def _make_update_impediment():
    from walbert.tools.builtins.state import UpdateImpedimentTool
    return UpdateImpedimentTool("")


def _make_update_peer_awareness():
    from walbert.tools.builtins.state import UpdatePeerAwarenessTool
    return UpdatePeerAwarenessTool("")




def _make_read_file():
    from walbert.tools.builtins.read_file import ReadFileTool
    return ReadFileTool("")


def _make_read_full_file():
    from walbert.tools.builtins.read_full_file import ReadFullFileTool
    return ReadFullFileTool("")


def _make_list_directory():
    from walbert.tools.builtins.list_directory import ListDirectoryTool
    return ListDirectoryTool("")


def _make_grep_code():
    from walbert.tools.builtins.grep_code import GrepCodeTool
    return GrepCodeTool("")


def _make_search_files():
    from walbert.tools.builtins.search_files import SearchFilesTool
    return SearchFilesTool("")


def _make_write_file():
    from walbert.tools.builtins.write_file import WriteFileTool
    return WriteFileTool("")


def _make_edit_file():
    from walbert.tools.builtins.edit_file import EditFileTool
    return EditFileTool("")


def _make_delete_file():
    from walbert.tools.builtins.delete_file import DeleteFileTool
    return DeleteFileTool("")

DEFAULT_TOOLS: Dict[str, Any] = {
    "shell_run": _make_shell_run(),
    "shell_script": _make_shell_script(),
    "python_execute": _make_python_execute(),
    "peer_send": _make_peer_send(),
    "task_completed": _make_task_completed(),
    "respond_to_user": _make_respond_to_user(),
    "request_user_input": _make_request_user_input(),
    "db_query": _make_db_query(),
    "create_tool": _make_create_tool(),
    "list_tools": _make_list_tools(),
    "get_tool": _make_get_tool(),
    "update_self_awareness": _make_update_self_awareness(),
    "update_user_awareness": _make_update_user_awareness(),
    "update_user_directive": _make_update_user_directive(),
    "update_immediate_task": _make_update_immediate_task(),
    "update_ultimate_task": _make_update_ultimate_task(),
    "update_impediment": _make_update_impediment(),
    "update_peer_awareness": _make_update_peer_awareness(),
    # File operation tools
    "read_file": _make_read_file(),
    "read_full_file": _make_read_full_file(),
    "list_directory": _make_list_directory(),
    "grep_code": _make_grep_code(),
    "search_files": _make_search_files(),
    "write_file": _make_write_file(),
    "edit_file": _make_edit_file(),
    "delete_file": _make_delete_file(),
}


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

class ToolRegistry:
    """Manages the collection of available tools, persisted to disk.

    Supports:
    - Class-based tools (BaseTool subclasses)
    - Dynamic tool loading from approved pending tools
    - Thread-safe persistence
    """

    def __init__(self, registry_path: str = "instance/tools/registry.json"):
        self.registry_path = registry_path
        self._tools: Dict[str, Any] = {}
        self._load()

    def _load(self):
        """Load tools from the persisted registry file."""
        dir_path = os.path.dirname(self.registry_path)
        if dir_path:
            os.makedirs(dir_path, exist_ok=True)

        if os.path.exists(self.registry_path):
            try:
                with open(self.registry_path, 'r') as f:
                    data = json.load(f)
                self._tools = {name: type(t)(t.root_dir if hasattr(t, 'root_dir') else "") for name, t in DEFAULT_TOOLS.items()}
                user_tools = data.get("custom_tools", {})
                for name, tool in user_tools.items():
                    self._tools[name] = tool
                logger.info(f"Loaded {len(self._tools)} tools from registry")
            except Exception as e:
                logger.error(f"Failed to load tool registry: {e}")
                self._tools = {name: type(t)(t.root_dir if hasattr(t, 'root_dir') else "") for name, t in DEFAULT_TOOLS.items()}
        else:
            self._tools = {name: type(t)(t.root_dir if hasattr(t, 'root_dir') else "") for name, t in DEFAULT_TOOLS.items()}
            self._save()
            logger.info(f"Created new tool registry with {len(self._tools)} default tools")

    def _save(self):
        """Persist user-created tools to disk (not default tools)."""
        dir_path = os.path.dirname(self.registry_path)
        if dir_path:
            os.makedirs(dir_path, exist_ok=True)
        custom = {}
        for name, tool in self._tools.items():
            if name in DEFAULT_TOOLS:
                continue
            # Only save dict-based tools (user-created via create_tool)
            if isinstance(tool, dict):
                custom[name] = tool
            elif isinstance(tool, BaseTool):
                custom[name] = {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                }
        data = {"custom_tools": custom}
        with open(self.registry_path, 'w') as f:
            json.dump(data, f, indent=2)

    def register_class_tool(self, tool_instance: BaseTool):
        """Register a class-based tool (BaseTool subclass instance)."""
        self._tools[tool_instance.name] = tool_instance
        logger.info(f"Registered class tool: {tool_instance.name}")

    def get_tool(self, name: str) -> Optional[Any]:
        """Get a tool by name."""
        return self._tools.get(name)

    def list_tools(self) -> List[Dict[str, Any]]:
        """Get all available tool definitions for the LLM prompt."""
        result = []
        for name, tool in sorted(self._tools.items()):
            if isinstance(tool, BaseTool):
                result.append(tool.get_definition())
            elif isinstance(tool, dict):
                params = tool.get("parameters", {})
                param_list = {}
                for pname, pdef in params.items():
                    if isinstance(pdef, dict):
                        param_list[pname] = pdef.get("type", "string")
                    else:
                        param_list[pname] = str(pdef)
                result.append({
                    "name": tool.get("name", name),
                    "description": tool.get("description", ""),
                    "parameters": param_list,
                })
        return result

    def list_tools_raw(self) -> Dict[str, Dict[str, Any]]:
        """Get all tools as raw dicts (for internal use)."""
        return dict(self._tools)

    def register_tool(self, tool_def: Dict[str, Any]) -> bool:
        """Register a new tool definition."""
        name = tool_def.get("name")
        if not name:
            logger.error("Tool definition missing 'name'")
            return False

        if "instance" in tool_def:
            self._tools[name] = tool_def["instance"]
        else:
            self._tools[name] = tool_def

        self._save()
        logger.info(f"Registered tool: {name}")
        return True

    def unregister_tool(self, name: str) -> bool:
        """Remove a tool from the registry."""
        if name in DEFAULT_TOOLS:
            logger.warning(f"Cannot unregister built-in tool: {name}")
            return False
        if name in self._tools:
            del self._tools[name]
            self._save()
            logger.info(f"Unregistered tool: {name}")
            return True
        return False

    def to_prompt_format(self, enabled_tools: set = None) -> str:
        """Format tools for inclusion in the system prompt.

        If enabled_tools is provided, only include those tools.
        Uses compact format to save context tokens.
        """
        lines = ["\n---\n## Available Tools"]
        for name, tool in sorted(self._tools.items()):
            # Skip if filtering and this tool is not in the enabled set
            if enabled_tools is not None and name not in enabled_tools:
                continue
            if isinstance(tool, BaseTool):
                desc = tool.description
                params = tool.parameters
            elif isinstance(tool, dict):
                desc = tool.get("description", "")
                params = tool.get("parameters", {})
            else:
                continue

            # Compact parameter format: "name (type): description"
            param_str = ""
            if params:
                param_parts = []
                for pname, pdef in params.items():
                    if isinstance(pdef, dict):
                        ptype = pdef.get("type", "string")
                        pdesc = pdef.get("description", "")
                    else:
                        ptype = str(pdef)
                        pdesc = ""
                    param_parts.append(f"    {pname} ({ptype}): {pdesc}")
                param_str = "\n" + "\n".join(param_parts)
            lines.append(f"\n### {name}")
            lines.append(f"Description: {desc}")
            if param_str:
                lines.append(f"Parameters:{param_str}")
        lines.append("\n---\n")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Dynamic tool loading (approved from pending)
    # ------------------------------------------------------------------

    def _pending_tools_file(self) -> str:
        """Return the global pending tools file path."""
        instance_dir = os.path.dirname(self.registry_path)
        if not instance_dir:
            instance_dir = "instance"
        return os.path.join(instance_dir, "pending_tools.json")

    def load_approved_tools(self):
        """Load any previously-approved dynamic tools from disk."""
        pending_file = self._pending_tools_file()
        if not os.path.exists(pending_file):
            return

        try:
            with open(pending_file, 'r') as f:
                pending_tools = json.load(f)
        except Exception:
            return

        for entry in pending_tools:
            if entry.get("status") == "approved":
                self._register_dynamic_tool(entry)

    def get_pending_tools(self) -> List[Dict[str, Any]]:
        """Return all pending (awaiting approval) tools."""
        pending_file = self._pending_tools_file()
        if not os.path.exists(pending_file):
            return []
        try:
            with open(pending_file, 'r') as f:
                pending_tools = json.load(f)
            return [t for t in pending_tools if t.get("status") == "pending"]
        except Exception:
            return []

    def approve_tool(self, tool_id: str) -> Dict[str, Any]:
        """Approve a pending tool: mark it approved and register it."""
        pending_file = self._pending_tools_file()
        pending_tools = []
        if os.path.exists(pending_file):
            try:
                with open(pending_file, 'r') as f:
                    pending_tools = json.load(f)
            except Exception:
                pending_tools = []

        for entry in pending_tools:
            if entry.get("id") == tool_id and entry.get("status") == "pending":
                entry["status"] = "approved"
                entry["approved_at"] = __import__("datetime").datetime.now().isoformat()
                with open(pending_file, 'w') as f:
                    json.dump(pending_tools, f, indent=2)
                self._register_dynamic_tool(entry)
                return {"status": "approved", "tool_id": tool_id, "tool_name": entry["name"]}

        return {"status": "not_found", "tool_id": tool_id}

    def reject_tool(self, tool_id: str) -> Dict[str, Any]:
        """Reject a pending tool: mark it rejected and unregister if loaded."""
        pending_file = self._pending_tools_file()
        pending_tools = []
        if os.path.exists(pending_file):
            try:
                with open(pending_file, 'r') as f:
                    pending_tools = json.load(f)
            except Exception:
                pending_tools = []

        for entry in pending_tools:
            if entry.get("id") == tool_id and entry.get("status") == "pending":
                entry["status"] = "rejected"
                entry["rejected_at"] = __import__("datetime").datetime.now().isoformat()
                with open(pending_file, 'w') as f:
                    json.dump(pending_tools, f, indent=2)
                self._tools.pop(entry["name"], None)
                return {"status": "rejected", "tool_id": tool_id, "tool_name": entry["name"]}

        return {"status": "not_found", "tool_id": tool_id}

    def _register_dynamic_tool(self, entry: Dict[str, Any]):
        """Register a dynamically-created tool from a pending entry."""
        tool_name = entry["name"]

        if tool_name in self._tools:
            return

        tool_code = entry.get("code", "")
        if not tool_code:
            return

        ns = {
            '__name__': f'_dynamic_tool_{uuid.uuid4().hex[:8]}',
            '__builtins__': __builtins__,
            'BaseTool': BaseTool,
            'ToolResult': ToolResult,
            'ToolError': ToolError,
            'os': __import__('os'),
            'json': __import__('json'),
            're': __import__('re'),
            'subprocess': __import__('subprocess'),
            'tempfile': __import__('tempfile'),
            'shutil': __import__('shutil'),
            'threading': __import__('threading'),
            'datetime': __import__('datetime'),
        }

        try:
            exec(tool_code, ns)
        except Exception as e:
            logging.warning(f"Failed to execute dynamic tool code: {e}")
            return

        # Try class-based approach first
        tool_cls = ns.get('Tool')
        if tool_cls and isinstance(tool_cls, type) and issubclass(tool_cls, BaseTool):
            try:
                tool_instance = tool_cls("")
                self._tools[tool_name] = tool_instance
                logger.info(f"Registered dynamic class tool: {tool_name}")
                return
            except Exception as e:
                logging.warning(f"Failed to instantiate dynamic tool class: {e}")

        # Fallback: function-based execute(**kwargs) wrapper
        execute_fn = ns.get('execute')
        if callable(execute_fn):
            class _DynamicFunctionTool(BaseTool):
                """Wrapper for function-based dynamic tools."""
                name = tool_name
                description = entry.get("description", "")
                parameters = entry.get("parameters", {})

                def __init__(self, root_dir: str = ""):
                    super().__init__(root_dir)
                    self._execute_fn = execute_fn

                def execute(self, params: Dict[str, Any]) -> ToolResult:
                    try:
                        result = self._execute_fn(params=params)
                        if isinstance(result, ToolResult):
                            return result
                        return ToolResult(
                            success=True,
                            content=str(result),
                            summary=f"Executed {self.name}",
                        )
                    except Exception as e:
                        return ToolResult(
                            success=False,
                            content="",
                            error=str(e),
                            summary=f"Failed to execute {self.name}",
                        )

            try:
                tool_instance = _DynamicFunctionTool("")
                self._tools[tool_name] = tool_instance
                logger.info(f"Registered dynamic function tool: {tool_name}")
                return
            except Exception as e:
                logging.warning(f"Failed to instantiate function-based dynamic tool: {e}")
