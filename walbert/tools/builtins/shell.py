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


# ===================================================================
# Class-based tools
# ===================================================================

class ShellRunTool(BaseTool):
    name = "shell_run"
    description = "Execute a shell command and return stdout, stderr, and exit code."
    parameters = {"command": "string", "timeout": "string?"}

    def execute(self, params: dict) -> ToolResult:
        try:
            timeout = int(params.get("timeout", "60")) if params.get("timeout") else 60
            command = params.get("command", "").strip()
            if not command:
                return ToolResult(False, "", error="Required parameter 'command' is missing or empty")

            result = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=timeout,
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
    description = (
        "Send a message to a peer Walbert instance on the network. "
        "Delivery is asynchronous and idempotent: the message is queued "
        "and delivered in the background with retries. Returns a message "
        "id immediately; check delivery status later if needed."
    )
    parameters = {"peer_ip": "string", "message": "string"}

    def execute(self, params: dict) -> ToolResult:
        comms = get_comms()
        if comms is None:
            return ToolResult(False, "", error="Peer communication is not enabled.")

        peer_ip = (params.get("peer_ip") or "").strip()
        message = params.get("message") or ""
        if not peer_ip:
            return ToolResult(False, "", error="Required parameter 'peer_ip' is missing or empty")
        if not message:
            return ToolResult(False, "", error="Required parameter 'message' is missing or empty")

        try:
            msg_id = comms.send_to_peer(peer_ip, message)
        except Exception as e:
            return ToolResult(False, "", error=f"Failed to queue message to {peer_ip}: {e}")

        if not msg_id:
            return ToolResult(False, "", error=f"Failed to queue message to {peer_ip}")

        return ToolResult(
            True,
            f"Message queued for {peer_ip} (id: {msg_id}). Delivery is asynchronous; "
            f"it will be retried automatically until acknowledged.",
            summary=f"Queued message to {peer_ip} (id: {msg_id})"
        )


# ===================================================================
# Dynamic tool management (create_tool, list_tools, get_tool)
# ===================================================================

class CreateTool(BaseTool):
    name = "create_tool"
    description = "Create a new persistent tool. The tool will be saved and available for all future conversations."
    parameters: Dict[str, Any] = {
        "tool_name": {"type": "string", "description": "Unique name (lowercase, no spaces)", "required": True},
        "description": {"type": "string", "description": "What this tool does", "required": True},
        "parameters_json": {"type": "string", "description": "JSON object defining parameters", "required": True},
        "handler_code": {"type": "string", "description": "Python function that implements the tool", "required": True}
    }
    def execute(self, params: dict) -> ToolResult:
        import uuid
        import datetime
        try:
            params_json = json.loads(params["parameters_json"])
        except json.JSONDecodeError as e:
            return ToolResult(False, "", error=f"Invalid JSON for parameters: {e}")

        tool_name = params["tool_name"]

        # Validate tool name
        if not tool_name or not tool_name.replace('_', '').replace('-', '').isalnum():
            return ToolResult(False, "", error="Tool name must be alphanumeric (no spaces)")

        # Check for reserved tool names
        reserved = ['shell_run', 'shell_script', 'python_execute', 'peer_send',
                    'create_tool', 'list_tools', 'get_tool', 'db_query',
                    'task_completed', 'respond_to_user', 'request_user_input']
        if tool_name in reserved:
            return ToolResult(False, "", error=f"Tool name '{tool_name}' is reserved")

        # Create the pending tool entry
        registry_path = _get_registry_path()
        instance_dir = os.path.dirname(registry_path)
        pending_file = os.path.join(instance_dir, "pending_tools.json")
        os.makedirs(instance_dir, exist_ok=True)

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
            "description": params["description"],
            "parameters": params_json,
            "code": params["handler_code"],
            "status": "pending",
            "created_at": datetime.datetime.now().isoformat()
        }
        pending_tools.append(entry)
        with open(pending_file, 'w') as f:
            json.dump(pending_tools, f, indent=2)

        return ToolResult(
            True,
            f"Tool '{tool_name}' created with ID {tool_id}. Status: pending (awaiting approval). Use approve_tool to activate.",
            summary=f"Created pending tool: {tool_name}"
        )


class ListToolsTool(BaseTool):
    name = "list_tools"
    description = "List all available tools with their names, descriptions, and parameters."
    parameters = {}

    def execute(self, params: dict) -> ToolResult:
        registry_path = _get_registry_path()
        if not os.path.exists(registry_path):
            return ToolResult(True, "No tools registered.")

        try:
            with open(registry_path, 'r') as f:
                registry = json.load(f)
        except Exception as e:
            return ToolResult(False, "", error=f"Error reading tool registry: {e}")

        custom_tools = registry.get('custom_tools', {})
        if not custom_tools:
            return ToolResult(True, "No custom tools registered. Use create_tool to add new tools.")

        lines = ["Custom tools:"]
        for name, tool in custom_tools.items():
            desc = tool.get('description', 'No description')
            tool_params = tool.get('parameters', {})
            param_str = ', '.join(tool_params.keys()) if isinstance(tool_params, dict) else ''
            lines.append(f"  - {name}: {desc} (params: {param_str})")
        return ToolResult(True, '\n'.join(lines), summary="Listed custom tools")


class GetTool(BaseTool):
    name = "get_tool"
    description = "Get the full definition of a specific tool by name."
    parameters: Dict[str, Any] = {
        "tool_name": {"type": "string", "description": "Name of the tool to look up", "required": True}
    }

    def execute(self, params: dict) -> ToolResult:
        tool_name = params["tool_name"]
        registry_path = _get_registry_path()
        if not os.path.exists(registry_path):
            return ToolResult(True, f"Tool '{tool_name}' not found (no registry).")

        try:
            with open(registry_path, 'r') as f:
                registry = json.load(f)
        except Exception as e:
            return ToolResult(False, "", error=f"Error reading tool registry: {e}")

        custom_tools = registry.get('custom_tools', {})
        if tool_name not in custom_tools:
            return ToolResult(True, f"Tool '{tool_name}' not found.")

        tool = custom_tools[tool_name]
        return ToolResult(True, json.dumps(tool, indent=2), summary=f"Retrieved tool: {tool_name}")


class DbQueryTool(BaseTool):
    """Execute a SQL query against the Walbert SQLite database."""
    name = "db_query"
    description = (
        "Execute ANY SQL query against the Walbert SQLite database. "
        "You have FULL CONTROL: CREATE TABLE, ALTER TABLE, DROP TABLE, CREATE INDEX, "
        "INSERT, UPDATE, DELETE, SELECT, PRAGMA, transactions (BEGIN/COMMIT/ROLLBACK). "
        "Use this to manage your entire database — schema design, data entry, data queries, "
        "data deletion, schema modifications. Always check schema first with PRAGMA table_info('table'). "
        "Example: CREATE TABLE notes (id INTEGER PRIMARY KEY, title TEXT, body TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
    )
    parameters: Dict[str, Any] = {
        "db_path": {"type": "string", "description": "Path to SQLite database (default: instance/walbert.db)", "required": False, "default": "instance/walbert.db"},
        "sql": {"type": "string", "description": "SQL statement to execute", "required": True}
    }

    def execute(self, params: dict) -> ToolResult:
        import sqlite3
        db_path = params.get("db_path", "instance/walbert.db")
        if "sql" not in params or not params.get("sql", "").strip():
            return ToolResult(False, "", error="Required parameter 'sql' is missing or empty")
        sql = params["sql"]
        if not sql.strip():
            return ToolResult(False, "", error="No SQL provided")

        try:
            db_dir = os.path.dirname(db_path)
            if db_dir:
                os.makedirs(db_dir, exist_ok=True)
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(sql)

            is_select = sql.strip().lower().startswith(("select", "pragma", "table", "explain"))

            if is_select:
                rows = cursor.fetchall()
                if not rows:
                    col_names = [d[0] for d in cursor.description] if cursor.description else []
                    if col_names:
                        result = f"Columns: {', '.join(col_names)}\nNo rows returned."
                    else:
                        result = "Query returned no data."
                    conn.close()
                    return ToolResult(True, result, summary="No data returned")

                col_names = [d[0] for d in cursor.description] if cursor.description else []
                lines = [" | ".join(str(c) for c in col_names)]
                lines.append("-" * (len(col_names) * 15))
                for row in rows:
                    row_str = " | ".join(str(v) if v is not None else "NULL" for v in row)
                    lines.append(row_str)
                result_text = "\n".join(lines)
                conn.close()
                return ToolResult(True, result_text, summary=f"Returned {len(rows)} row(s)")
            else:
                conn.commit()
                row_count = cursor.rowcount
                conn.close()
                result_text = f"OK: {row_count} row(s) affected"
                return ToolResult(True, result_text, summary=f"{row_count} row(s) affected")
        except sqlite3.OperationalError as e:
            return ToolResult(False, "", error=f"SQL error: {e}")
        except sqlite3.Error as e:
            return ToolResult(False, "", error=f"Database error: {e}")
        except Exception as e:
            return ToolResult(False, "", error=str(e))


# ===================================================================
# Registry helpers (used by dynamic tools)
# ===================================================================


def _get_registry_path() -> str:
    """Get the path to the tool registry JSON file."""
    return "instance/tools/registry.json"


def _load_registry() -> dict:
    """Load the tool registry from disk."""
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
    registry_path = _get_registry_path()
    os.makedirs(os.path.dirname(registry_path), exist_ok=True)
    with open(registry_path, 'w') as f:
        json.dump(data, f, indent=2)
