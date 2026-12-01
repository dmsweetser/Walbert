"""system_info tool — get OS, Python, and environment info.

Adopted from AI-Builder engine best practices.
Provides system details useful for debugging and context.
"""
import os
import platform
import sys
import logging
from typing import Dict

from walbert.tools.base import BaseTool, ToolResult

logger = logging.getLogger("walbert.tools.builtins.system_info")


class SystemInfoTool(BaseTool):
    name = "system_info"
    description = (
        "Get system information: OS, Python version, architecture, "
        "CPU cores, memory, and available disk space. "
        "Useful for debugging and understanding the execution environment."
    )
    parameters = {}

    def execute(self, params: Dict[str, str]) -> ToolResult:
        try:
            info_lines = []
            info_lines.append(f"OS: {platform.system()} {platform.release()}")
            info_lines.append(f"OS Version: {platform.version()}")
            info_lines.append(f"Machine: {platform.machine()}")
            info_lines.append(f"Processor: {platform.processor()}")
            info_lines.append(f"Python: {platform.python_version()}")
            info_lines.append(f"Python Executable: {sys.executable}")
            info_lines.append(f"Platform: {platform.platform()}")

            try:
                import psutil
                cpu_count = psutil.cpu_count(logical=True)
                mem = psutil.virtual_memory()
                info_lines.append(f"CPU Cores: {cpu_count}")
                info_lines.append(f"RAM Total: {mem.total / (1024**3):.1f} GB")
                info_lines.append(f"RAM Available: {mem.available / (1024**3):.1f} GB")
                info_lines.append(f"RAM Used: {mem.percent}%")

                try:
                    disk = psutil.disk_usage('/')
                    info_lines.append(f"Disk Total: {disk.total / (1024**3):.1f} GB")
                    info_lines.append(f"Disk Free: {disk.free / (1024**3):.1f} GB")
                    info_lines.append(f"Disk Used: {disk.percent}%")
                except Exception:
                    pass
            except ImportError:
                info_lines.append("psutil not installed — limited system info")

            info_lines.append(f"Working Directory: {os.getcwd()}")
            info_lines.append(f"PID: {os.getpid()}")

            content = "\n".join(info_lines)
            return ToolResult(
                True, content,
                summary="System information retrieved"
            )
        except Exception as e:
            return ToolResult(False, "", error=f"Failed to get system info: {e}")
