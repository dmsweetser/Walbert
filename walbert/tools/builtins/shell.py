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
