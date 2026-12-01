"""respond_to_user tool — communicate findings to the user.

Adopted from AI-Builder engine best practices.
Allows the agent to send messages to the user without ending the conversation.
"""
import logging
from typing import Dict

from walbert.tools.base import BaseTool, ToolResult

logger = logging.getLogger("walbert.tools.builtins.respond_to_user")


class RespondToUserTool(BaseTool):
    name = "respond_to_user"
    description = (
        "Communicate findings, status updates, or questions to the user. "
        "Use this to share information, provide status updates, or explain "
        "what you've done. Unlike task_completed, this does NOT end the run — "
        "you can continue making tool calls after using this."
    )
    parameters = {"message": "string"}

    def execute(self, params: Dict[str, str]) -> ToolResult:
        message = params["message"]
        logger.info(f"respond_to_user: {message[:200]}")
        return ToolResult(
            True, f"Message communicated to user: {message[:200]}...",
            summary=f"Responded to user with: {message[:80]}..."
        )
