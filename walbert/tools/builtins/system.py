"""
System tools - tool management and user interaction.
"""

from walbert.tools.builtins.shell import create_tool, list_tools, get_tool


# respond_to_user handler
class RespondToUserTool:
    """Tool to communicate findings to the user without ending the run."""
    name = "respond_to_user"
    description = (
        "Communicate findings, status updates, or questions to the user. "
        "Use this to share information or explain what you've done. "
        "Unlike task_completed, this does NOT end the run."
    )
    parameters = {"message": "string"}

    def execute(self, params: dict) -> dict:
        try:
            message = params.get("message", "")
            return {
                "success": True,
                "content": f"Message communicated to user: {message[:200]}...",
                "error": "",
                "file_paths": [],
                "summary": f"Responded to user: {message[:100]}",
            }
        except Exception as e:
            return {
                "success": False,
                "content": "",
                "error": str(e),
                "file_paths": [],
                "summary": "Failed to respond to user",
            }


# request_user_input tool
class RequestUserInputTool:
    """Tool to request interactive user input during agent execution."""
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

    def __init__(self, root_dir: str = ""):
        self.root_dir = root_dir

    def execute(self, params: dict) -> dict:
        try:
            question = params.get("question", "Please respond:")
            timeout = int(params.get("timeout", "300"))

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


# task_completed tool
class TaskCompletedTool:
    """Tool to signal task completion."""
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


def respond_to_user(message: str, **kwargs) -> str:
    """Legacy wrapper for RespondToUserTool."""
    tool = RespondToUserTool()
    result = tool.execute({"message": message})
    return result.get("content", "") if result.get("success") else f"Error: {result.get('error', '')}"


def request_user_input(question: str, timeout: str = "300", **kwargs) -> str:
    """Legacy wrapper for RequestUserInputTool."""
    tool = RequestUserInputTool(
        root_dir=kwargs.get("root_dir", ""),
    )
    result = tool.execute({"question": question, "timeout": timeout})
    return result.get("content", "") if result.get("success") else f"Error: {result.get('error', '')}"


__all__ = ["create_tool", "list_tools", "get_tool", "task_completed", "respond_to_user", "request_user_input"]
