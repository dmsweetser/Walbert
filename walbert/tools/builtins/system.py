"""
System tools - task completion and user interaction.
"""

from walbert.tools.base import BaseTool, ToolResult


# ===================================================================
# Class-based tools
# ===================================================================

class RespondToUserTool(BaseTool):
    """Tool to communicate findings to the user without ending the run."""
    name = "respond_to_user"
    description = (
        "Communicate findings, status updates, or questions to the user. "
        "Use this to share information or explain what you've done. "
        "Unlike task_completed, this does NOT end the run."
    )
    parameters = {"message": "string"}

    def execute(self, params: dict) -> ToolResult:
        try:
            message = params.get("message", "")
            return ToolResult(
                True,
                message,
                summary=f"Responded to user: {message[:100]}",
                display_to_user=True,
            )
        except Exception as e:
            return ToolResult(False, "", error=str(e), summary="Failed to respond to user", display_to_user=False)


class RequestUserInputTool(BaseTool):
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

    def execute(self, params: dict) -> ToolResult:
        try:
            question = params.get("question", "Please respond:")
            timeout = int(params.get("timeout", "300"))

            return ToolResult(
                True,
                f"Question sent to user: {question}",
                summary=f"[WAITING_FOR_INPUT] {question}",
                display_to_user=False,
            )
        except Exception as e:
            return ToolResult(False, "", error=str(e), summary="Failed to request user input", display_to_user=False)


class TaskCompletedTool(BaseTool):
    """Tool to signal task completion."""
    name = "task_completed"
    description = "Signal that the task is complete. The run will IMMEDIATELY stop."
    parameters = {"summary": "string"}

    def __init__(self, root_dir: str = "", status_dir: str = ""):
        self.root_dir = root_dir
        self.status_dir = status_dir

    def execute(self, params: dict) -> ToolResult:
        try:
            summary = params.get("summary", "Task completed.")
            return ToolResult(
                True,
                f"Task completed: {summary}",
                summary=summary,
            )
        except Exception as e:
            return ToolResult(False, "", error=str(e), summary="Failed to complete task")
