"""
System tools - tool management and user interaction.

Imported from walbert.tools.builtins.shell for backwards compat.
"""
from walbert.tools.builtins.shell import create_tool, list_tools, get_tool

# New: request_user_input tool (AI-Builder pattern)
class RequestUserInputTool:
    """Tool to request interactive user input during agent execution.
    
    Uses the status file system (status.json) for communication.
    The UI should write the answer to status.json as:
        {"pending_user_input": {"question": "...", "answer": "..."}}
    """
    name = "request_user_input"
    description = (
        "Request interactive input from the user. The agent will pause "
        "and wait for the user to respond. Use this when you need human "
        "clarification or approval before proceeding."
    )
    parameters = {
        "question": "string",
        "timeout": "string?",
    }

    def __init__(self, root_dir: str = "", status_dir: str = ""):
        self.root_dir = root_dir
        self.status_dir = status_dir

    def execute(self, params: dict) -> dict:
        """Execute the request_user_input tool."""
        try:
            from walbert.status_file import set_pending_user_input

            question = params.get("question", "Please respond:")
            timeout = int(params.get("timeout", "300"))

            if self.status_dir:
                set_pending_user_input(self.status_dir, question, timeout)

            return {
                "success": True,
                "content": f"Question sent to user: {question}",
                "error": "",
                "file_paths": [],
                "summary": f"User input requested: {question[:100]}",
            }
        except Exception as e:
            return {
                "success": False,
                "content": "",
                "error": str(e),
                "file_paths": [],
                "summary": "Failed to request user input",
            }


# Legacy function wrapper
def request_user_input(question: str, timeout: str = "300", **kwargs) -> str:
    """Legacy wrapper for RequestUserInputTool."""
    tool = RequestUserInputTool(
        root_dir=kwargs.get("root_dir", ""),
        status_dir=kwargs.get("status_dir", ""),
    )
    result = tool.execute({"question": question, "timeout": timeout})
    return result.get("content", "") if result.get("success") else f"Error: {result.get('error', '')}"


# task_completed tool (AI-Builder pattern)
class TaskCompletedTool:
    """Tool to signal task completion.
    
    This is the FINAL tool call. Once executed, the run ends immediately.
    """
    name = "task_completed"
    description = "Signal that the task is complete. The run will IMMEDIATELY stop."
    parameters = {"summary": "string"}

    def __init__(self, root_dir: str = "", status_dir: str = ""):
        self.root_dir = root_dir
        self.status_dir = status_dir

    def execute(self, params: dict) -> dict:
        try:
            summary = params.get("summary", "Task completed.")
            return {
                "success": True,
                "content": f"Task completed: {summary}",
                "error": "",
                "file_paths": [],
                "summary": summary,
            }
        except Exception as e:
            return {
                "success": False,
                "content": "",
                "error": str(e),
                "file_paths": [],
                "summary": "Failed to complete task",
            }


def task_completed(summary: str, **kwargs) -> str:
    """Legacy wrapper for TaskCompletedTool."""
    tool = TaskCompletedTool(
        root_dir=kwargs.get("root_dir", ""),
        status_dir=kwargs.get("status_dir", ""),
    )
    result = tool.execute({"summary": summary})
    return result.get("content", "") if result.get("success") else f"Error: {result.get('error', '')}"


# respond_to_user handler (for handler-path registry)
def respond_to_user(message: str, **kwargs) -> str:
    """Handler for respond_to_user tool."""
    return f"Message communicated to user: {message[:200]}..."


# system_info handler
def system_info(**kwargs) -> str:
    """Handler for system_info tool."""
    import platform, sys, os
    lines = [
        f"OS: {platform.system()} {platform.release()}",
        f"OS Version: {platform.version()}",
        f"Machine: {platform.machine()}",
        f"Python: {platform.python_version()}",
        f"Python Executable: {sys.executable}",
        f"Working Directory: {os.getcwd()}",
        f"PID: {os.getpid()}",
    ]
    try:
        import psutil
        mem = psutil.virtual_memory()
        lines.append(f"RAM: {mem.percent}% used ({mem.available / (1024**3):.1f} GB available)")
        disk = psutil.disk_usage('/')
        lines.append(f"Disk: {disk.free / (1024**3):.1f} GB free of {disk.total / (1024**3):.1f} GB")
    except ImportError:
        lines.append("psutil not installed")
    except Exception:
        pass
    return "\n".join(lines)


# edit_file handler (for handler-path registry)
def edit_file(path: str, original_text: str, new_text: str, **kwargs) -> str:
    """Handler for edit_file tool."""
    from walbert.tools.builtins.edit_file import EditFileTool
    tool = EditFileTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path, "original_text": original_text, "new_text": new_text})
    return result.content if result.success else f"Error: {result.error}"


# check_syntax handler
def check_syntax(path: str, **kwargs) -> str:
    """Handler for check_syntax tool."""
    from walbert.tools.builtins.check_syntax import CheckSyntaxTool
    tool = CheckSyntaxTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path})
    return result.content if result.success else f"Error: {result.error}"


# read_file_range handler
def read_file_range(path: str, line_start: str = "1", line_end: str = "0", **kwargs) -> str:
    """Handler for read_file_range tool."""
    from walbert.tools.builtins.filesystem import ReadFileRangeTool
    tool = ReadFileRangeTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path, "line_start": line_start, "line_end": line_end})
    return result.content if result.success else f"Error: {result.error}"


# read_full_file handler
def read_full_file(path: str, **kwargs) -> str:
    """Handler for read_full_file tool."""
    from walbert.tools.builtins.filesystem import ReadFullFileTool
    tool = ReadFullFileTool(kwargs.get("root_dir", ""))
    result = tool.execute({"path": path})
    return result.content if result.success else f"Error: {result.error}"


__all__ = ["create_tool", "list_tools", "get_tool", "request_user_input", "task_completed", "respond_to_user", "system_info"]
