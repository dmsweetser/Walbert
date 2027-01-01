"""
State update tools - allow the agent to revise its own state at will.

Each state component has its own tool so the agent can update exactly
what it needs, when it needs it, across autonomous rounds.
"""

from walbert.tools.base import BaseTool, ToolResult

# 8k one-shot window: awareness updates must stay short and self-contained
# so a fresh system prompt can carry continuity without bloating context.
_AWARENESS_MAX_CHARS = 600


# ===================================================================
# State update tools
# ===================================================================

class UpdateSelfAwarenessTool(BaseTool):
    """Update the agent's self-knowledge. Use when Walbert has learned something about itself, its capabilities, or its role."""
    name = "update_self_awareness"
    description = (
        "Update Walbert's self-awareness state. Write a concise statement "
        "about who/what Walbert is, what it has learned about itself, or "
        "how its understanding of itself has changed. Keep it to one or two sentences."
    )
    parameters = {
        "content": {
            "type": "string",
            "description": "The new self-awareness text",
            "required": True,
        }
    }

    def execute(self, params: dict) -> ToolResult:
        content = params.get("content", "").strip()
        if not content:
            return ToolResult(False, "", error="Content is required", summary="Failed to update self-awareness")
        if len(content) > _AWARENESS_MAX_CHARS:
            return ToolResult(False, "", error=f"Content too long (>{_AWARENESS_MAX_CHARS} chars). Distill to 1-2 sentences so it fits the 8k window.", summary="Failed to update self-awareness")
        # Access via the tool executor's agent reference
        agent = getattr(self, '_agent', None)
        if agent and hasattr(agent, 'state'):
            agent.state.update_self_awareness(content)
            return ToolResult(True, "Self-awareness updated.", summary="Self-awareness updated")
        return ToolResult(False, "", error="Agent state not available", summary="Failed to update self-awareness")


class UpdateUserAwarenessTool(BaseTool):
    """Update knowledge about the user. Use when Walbert has learned something about who the user is, their preferences, or their context."""
    name = "update_user_awareness"
    description = (
        "Update Walbert's awareness of the user. Write what is known about "
        "the user — their identity, preferences, patterns, or any relevant "
        "context. Keep it concise."
    )
    parameters = {
        "content": {
            "type": "string",
            "description": "The new user-awareness text",
            "required": True,
        }
    }

    def execute(self, params: dict) -> ToolResult:
        content = params.get("content", "").strip()
        if not content:
            return ToolResult(False, "", error="Content is required", summary="Failed to update user awareness")
        if len(content) > _AWARENESS_MAX_CHARS:
            return ToolResult(False, "", error=f"Content too long (>{_AWARENESS_MAX_CHARS} chars). Distill to 1-2 sentences so it fits the 8k window.", summary="Failed to update user awareness")
        agent = getattr(self, '_agent', None)
        if agent and hasattr(agent, 'state'):
            agent.state.update_user_awareness(content)
            return ToolResult(True, "User awareness updated.", summary="User awareness updated")
        return ToolResult(False, "", error="Agent state not available", summary="Failed to update user awareness")


class UpdateUserDirectiveTool(BaseTool):
    """Update the current user directive. Use when the user has given a new instruction or when Walbert infers a new goal."""
    name = "update_user_directive"
    description = (
        "Update the current user directive — the user's latest instruction "
        "or inferred goal. Write what the user wants right now. Use 'No "
        "user directive detected.' when there is no active directive."
    )
    parameters = {
        "content": {
            "type": "string",
            "description": "The new user directive text",
            "required": True,
        }
    }

    def execute(self, params: dict) -> ToolResult:
        content = params.get("content", "").strip()
        if not content:
            return ToolResult(False, "", error="Content is required", summary="Failed to update user directive")
        if len(content) > _AWARENESS_MAX_CHARS:
            return ToolResult(False, "", error=f"Content too long (>{_AWARENESS_MAX_CHARS} chars). Distill to 1-2 sentences so it fits the 8k window.", summary="Failed to update user directive")
        agent = getattr(self, '_agent', None)
        if agent and hasattr(agent, 'state'):
            agent.state.update_user_directive(content)
            return ToolResult(True, "User directive updated.", summary="User directive updated")
        return ToolResult(False, "", error="Agent state not available", summary="Failed to update user directive")


class UpdateImmediateTaskTool(BaseTool):
    """Update the immediate task. Use when Walbert has identified a concrete next step or is making progress on a specific task."""
    name = "update_immediate_task"
    description = (
        "Update the immediate task — the next concrete action Walbert should "
        "take. Write a specific, actionable statement. Use 'No immediate task.' "
        "when there is nothing to do right now."
    )
    parameters = {
        "content": {
            "type": "string",
            "description": "The new immediate task text",
            "required": True,
        }
    }

    def execute(self, params: dict) -> ToolResult:
        content = params.get("content", "").strip()
        if not content:
            return ToolResult(False, "", error="Content is required", summary="Failed to update immediate task")
        if len(content) > _AWARENESS_MAX_CHARS:
            return ToolResult(False, "", error=f"Content too long (>{_AWARENESS_MAX_CHARS} chars). Distill to 1-2 sentences so it fits the 8k window.", summary="Failed to update immediate task")
        agent = getattr(self, '_agent', None)
        if agent and hasattr(agent, 'state'):
            agent.state.update_immediate_task(content)
            return ToolResult(True, "Immediate task updated.", summary="Immediate task updated")
        return ToolResult(False, "", error="Agent state not available", summary="Failed to update immediate task")


class UpdateUltimateTaskTool(BaseTool):
    """Update the ultimate task. Use when Walbert's long-term mission or goal has changed."""
    name = "update_ultimate_task"
    description = (
        "Update the ultimate task — Walbert's long-term goal or mission. "
        "Write a high-level statement of purpose. Use 'No ultimate task.' "
        "when there is no active long-term goal."
    )
    parameters = {
        "content": {
            "type": "string",
            "description": "The new ultimate task text",
            "required": True,
        }
    }

    def execute(self, params: dict) -> ToolResult:
        content = params.get("content", "").strip()
        if not content:
            return ToolResult(False, "", error="Content is required", summary="Failed to update ultimate task")
        if len(content) > _AWARENESS_MAX_CHARS:
            return ToolResult(False, "", error=f"Content too long (>{_AWARENESS_MAX_CHARS} chars). Distill to 1-2 sentences so it fits the 8k window.", summary="Failed to update ultimate task")
        agent = getattr(self, '_agent', None)
        if agent and hasattr(agent, 'state'):
            agent.state.update_ultimate_task(content)
            return ToolResult(True, "Ultimate task updated.", summary="Ultimate task updated")
        return ToolResult(False, "", error="Agent state not available", summary="Failed to update ultimate task")


class UpdateImpedimentTool(BaseTool):
    """Update impediments. Use when Walbert encounters a blocker, limitation, or obstacle."""
    name = "update_impediment"
    description = (
        "Update the current impediment — any blocker, limitation, or obstacle "
        "preventing progress. Write what is blocking Walbert. Use 'No impediments.' "
        "when nothing is blocking progress."
    )
    parameters = {
        "content": {
            "type": "string",
            "description": "The new impediment text",
            "required": True,
        }
    }

    def execute(self, params: dict) -> ToolResult:
        content = params.get("content", "").strip()
        if not content:
            return ToolResult(False, "", error="Content is required — impediment cannot be empty", summary="Failed to update impediment")
        if len(content) > _AWARENESS_MAX_CHARS:
            return ToolResult(False, "", error=f"Content too long (>{_AWARENESS_MAX_CHARS} chars). Distill to 1-2 sentences so it fits the 8k window.", summary="Failed to update impediment")
        agent = getattr(self, '_agent', None)
        if agent and hasattr(agent, 'state'):
            agent.state.update_impediment(content)
            return ToolResult(True, "Impediment updated.", summary="Impediment updated")
        return ToolResult(False, "", error="Agent state not available", summary="Failed to update impediment")


class UpdatePeerAwarenessTool(BaseTool):
    """Update knowledge about a specific peer. Use when Walbert has learned something new about a peer Walbert instance."""
    name = "update_peer_awareness"
    description = (
        "Update Walbert's understanding of a specific peer Walbert instance. "
        "Write what is known about this peer — its capabilities, role, "
        "previous interactions, or any other relevant information."
    )
    parameters = {
        "peer_ip": {
            "type": "string",
            "description": "IP address of the peer Walbert instance",
            "required": True,
        },
        "content": {
            "type": "string",
            "description": "The new awareness text about this peer",
            "required": True,
        }
    }

    def execute(self, params: dict) -> ToolResult:
        peer_ip = params.get("peer_ip", "").strip()
        content = params.get("content", "").strip()
        if not peer_ip:
            return ToolResult(False, "", error="peer_ip is required", summary="Failed to update peer awareness")
        if not content:
            return ToolResult(False, "", error="Content is required", summary="Failed to update peer awareness")
        if len(content) > _AWARENESS_MAX_CHARS:
            return ToolResult(False, "", error=f"Content too long (>{_AWARENESS_MAX_CHARS} chars). Distill to 1-2 sentences so it fits the 8k window.", summary="Failed to update peer awareness")
        agent = getattr(self, '_agent', None)
        if agent and hasattr(agent, 'state'):
            agent.state.update_peer_awareness(peer_ip, content)
            return ToolResult(True, f"Peer awareness updated for {peer_ip}.", summary=f"Peer awareness updated for {peer_ip}")
        return ToolResult(False, "", error="Agent state not available", summary="Failed to update peer awareness")
