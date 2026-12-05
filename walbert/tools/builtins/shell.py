"""
Shell execution tools and peer communication.
"""

import os
import json
import logging
import subprocess
import tempfile
import sys
from typing import Dict, Any

from walbert.tools.base import BaseTool, ToolResult

logger = logging.getLogger("walbert.tools.builtins.shell")

# Module-level reference to the NetworkManager instance.
_comms = None


def set_comms(comms_manager):
    """Set the NetworkManager instance for peer communication tools."""
    global _comms
    _comms = comms_manager


def get_comms():
    """Get the current NetworkManager instance."""
    return _comms


class ShellRunTool(BaseTool):
    name = "shell_run"
    description = "Execute a shell command and return stdout, stderr, and exit code."
    parameters = {"command": "string", "timeout": "string?"}

    def execute(self, params: dict) -> ToolResult:
        try:
            timeout = int(params.get("timeout", "60")) if params.get("timeout") else 60
            command = params["command"]
            import shlex
            try:
                cmd_parts = shlex.split(command)
            except ValueError as e:
                return ToolResult(False, "", error=f"Invalid command format: {e}")

            result = subprocess.run(
                cmd_parts,
                capture_output=True,
                text=True,
                timeout=timeout
            )

            output_parts = []
            if result.stdout:
                output_parts.append(f"STDOUT:\n{result.stdout}")
            if result.stderr:
                output_parts.append(f"STDERR:\n{result.stderr}")
            output_parts.append(f"Exit code: {result.returncode}")

            return ToolResult(
                True, "\n".join(output_parts),
                summary=f"Command exited with code {result.returncode}"
            )
        except subprocess.TimeoutExpired:
            return ToolResult(False, "", error=f"Command timed out after {params.get('timeout', 60)} seconds")
        except Exception as e:
            return ToolResult(False, "", error=f"Error executing command: {e}")


class ShellScriptTool(BaseTool):
    name = "shell_script"
    description = "Write a script to a file and execute it."
    parameters = {"script": "string", "language": "string?", "timeout": "string?"}

    def execute(self, params: dict) -> ToolResult:
        script_path = None
        try:
            timeout = int(params.get("timeout", "120")) if params.get("timeout") else 120
            language = params.get("language", "bash")

            with tempfile.NamedTemporaryFile(
                mode='w',
                suffix=f".{'py' if language == 'python' else '.sh'}",
                delete=False
            ) as f:
                f.write(params["script"])
                script_path = f.name

            if language == "python":
                cmd = [sys.executable, script_path]
            else:
                cmd = ["bash", script_path]

            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout
            )

            output_parts = []
            if result.stdout:
                output_parts.append(f"STDOUT:\n{result.stdout}")
            if result.stderr:
                output_parts.append(f"STDERR:\n{result.stderr}")
            output_parts.append(f"Exit code: {result.returncode}")

            return ToolResult(
                True, "\n".join(output_parts),
                summary=f"Script exited with code {result.returncode}"
            )
        except Exception as e:
            return ToolResult(False, "", error=f"Error running script: {e}")
        finally:
            if script_path and os.path.exists(script_path):
                try:
                    os.unlink(script_path)
                except OSError:
                    pass


class PeerSendTool(BaseTool):
    name = "peer_send"
    description = "Send a message to a peer Walbert instance on the network."
    parameters = {"peer_ip": "string", "message": "string"}

    def execute(self, params: dict) -> ToolResult:
        comms = get_comms()
        if comms is None:
            return ToolResult(False, "", error="Peer communication is not enabled.")

        result = comms.send_to_peer(params["peer_ip"], params["message"])
        if result is None:
            return ToolResult(False, "", error=f"Failed to send message to {params['peer_ip']}")

        return ToolResult(
            True, f"Message sent to {params['peer_ip']}.\nResponse: {result}",
            summary=f"Sent message to {params['peer_ip']}"
        )


# ===================================================================
# Backward-compatible function wrappers
# ===================================================================

def run_command(command: str, timeout: str = "60", **kwargs) -> str:
    """Legacy wrapper for ShellRunTool."""
    tool = ShellRunTool(kwargs.get("root_dir", ""))
    result = tool.execute({"command": command, "timeout": timeout})
    return result.content if result.success else f"Error: {result.error}"


def run_script(script: str, language: str = "bash", timeout: str = "120", **kwargs) -> str:
    """Legacy wrapper for ShellScriptTool."""
    tool = ShellScriptTool(kwargs.get("root_dir", ""))
    result = tool.execute({"script": script, "language": language, "timeout": timeout})
    return result.content if result.success else f"Error: {result.error}"


def peer_send(peer_ip: str, message: str, **kwargs) -> str:
    """Legacy wrapper for PeerSendTool."""
    tool = PeerSendTool(kwargs.get("root_dir", ""))
    result = tool.execute({"peer_ip": peer_ip, "message": message})
    return result.content if result.success else f"Error: {result.error}"


# ===================================================================
# Dynamic tool management (create_tool, list_tools, get_tool)
# ===================================================================

def _get_registry_path() -> str:
    """Get the path to the tool registry JSON file."""
    return "instance/tools/registry.json"


def _load_registry() -> dict:
    """Load the tool registry from disk."""
    import json
    import os
    registry_path = _get_registry_path()
    if not os.path.exists(registry_path):
        return {}
    try:
        with open(registry_path, 'r') as f:
            return json.load(f)
    except Exception:
        return {}


def _save_registry(data: dict) -> None:
    """Save the tool registry to disk."""
    import json
    import os
    registry_path = _get_registry_path()
    os.makedirs(os.path.dirname(registry_path), exist_ok=True)
    with open(registry_path, 'w') as f:
        json.dump(data, f, indent=2)


def create_tool(tool_name: str, description: str, parameters_json: str, handler_code: str, timeout: str = "60", **kwargs) -> str:
    """Create a new persistent tool. The tool will be saved and available for all future conversations."""
    import json
    import uuid
    import os
    try:
        params = json.loads(parameters_json)
    except json.JSONDecodeError as e:
        return f"Error: Invalid JSON for parameters: {e}"

    # Validate tool name
    if not tool_name or not tool_name.replace('_', '').replace('-', '').isalnum():
        return f"Error: Tool name must be alphanumeric (no spaces)"

    # Check for reserved tool names
    reserved = ['shell_run', 'shell_script', 'python_execute', 'peer_send',
                'create_tool', 'list_tools', 'get_tool', 'db_query',
                'task_completed', 'respond_to_user', 'request_user_input']
    if tool_name in reserved:
        return f"Error: Tool name '{tool_name}' is reserved"

    # Create the pending tool entry
    pending_file = os.path.join(os.path.dirname(_get_registry_path()), "pending_tools.json")
    pending_tools = []
    if os.path.exists(pending_file):
        try:
            with open(pending_file, 'r') as f:
                pending_tools = json.load(f)
        except Exception:
            pending_tools = []

    tool_id = str(uuid.uuid4())
    entry = {
        "id": tool_id,
        "name": tool_name,
        "description": description,
        "parameters": params,
        "code": handler_code,
        "status": "pending",
        "created_at": __import__('datetime').datetime.now().isoformat()
    }
    pending_tools.append(entry)
    with open(pending_file, 'w') as f:
        json.dump(pending_tools, f, indent=2)

    return f"Tool '{tool_name}' created with ID {tool_id}. Status: pending (awaiting approval). Use approve_tool to activate."


def list_tools(**kwargs) -> str:
    """List all available tools with their names, descriptions, and parameters."""
    import json
    import os
    registry_path = _get_registry_path()
    if not os.path.exists(registry_path):
        return "No tools registered."

    try:
        with open(registry_path, 'r') as f:
            registry = json.load(f)
    except Exception as e:
        return f"Error reading tool registry: {e}"

    custom_tools = registry.get('custom_tools', {})
    if not custom_tools:
        return "No custom tools registered. Use create_tool to add new tools."

    lines = ["Custom tools:"]
    for name, tool in custom_tools.items():
        desc = tool.get('description', 'No description')
        params = tool.get('parameters', {})
        param_str = ', '.join(params.keys()) if isinstance(params, dict) else ''
        lines.append(f"  - {name}: {desc} (params: {param_str})")
    return '\n'.join(lines)


def get_tool(tool_name: str, **kwargs) -> str:
    """Get the full definition of a specific tool by name."""
    import json
    import os
    registry_path = _get_registry_path()
    if not os.path.exists(registry_path):
        return f"Tool '{tool_name}' not found (no registry)."

    try:
        with open(registry_path, 'r') as f:
            registry = json.load(f)
    except Exception as e:
        return f"Error reading tool registry: {e}"

    custom_tools = registry.get('custom_tools', {})
    if tool_name not in custom_tools:
        return f"Tool '{tool_name}' not found."

    tool = custom_tools[tool_name]
    return json.dumps(tool, indent=2)
