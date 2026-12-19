"""Context-aware message trimming and token estimation for Walbert.

Provides deterministic context trimming that:
1. Estimates tokens in the current conversation.
2. Trims low-value messages (tool results, directory listings, old files)
   while preserving the last N messages verbatim.
3. Respects a per-run max_context_tokens budget.
"""

import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Token estimation
# ---------------------------------------------------------------------------


def estimate_tokens(text: str) -> int:
    """Rough token estimate: ~4 chars per token for English/code."""
    return max(1, len(text) // 4)


def estimate_message_tokens(msg: Dict[str, Any]) -> int:
    """Estimate token count for a single conversation message."""
    content = msg.get("content", "")
    if isinstance(content, list):
        content = " ".join(
            p.get("text", "") for p in content if p.get("type") == "text"
        )
    return estimate_tokens(content)


def total_context_tokens(messages: List[Dict[str, Any]]) -> int:
    """Sum token estimates across all messages."""
    return sum(estimate_message_tokens(m) for m in messages)


# ---------------------------------------------------------------------------
# Message value scoring (higher = more important)
# ---------------------------------------------------------------------------

LOW_VALUE_TOOLS = {
    "list_directory",
    "grep_code",
    "search_files",
    "read_file",
    "shell_run",
    "shell_script",
}

SMALL_RESULT_THRESHOLD = 5000


def _is_system_message(msg: Dict[str, Any]) -> bool:
    return msg.get("role") == "system"


def _is_user_message(msg: Dict[str, Any]) -> bool:
    return msg.get("role") == "user"


def _is_assistant_message(msg: Dict[str, Any]) -> bool:
    return msg.get("role") == "assistant"


def _is_tool_result(msg: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """Return (is_tool_result, tool_name)."""
    content = msg.get("content", "")
    if isinstance(content, str):
        # Match HISTORY: [tool_name] patterns
        m = re.search(r"HISTORY: \[([a-z_]+)\]", content)
        if m:
            return True, m.group(1)
        # Match tool_result blocks
        if "Tool '" in content and "' succeeded" in content:
            m = re.search(r"Tool '([^']+)'", content)
            if m:
                return True, m.group(1)
        # Match tool_error blocks
        if "tool_error:" in content:
            m = re.search(r"tool_error:([a-z_]+)", content)
            if m:
                return True, m.group(1)
    return False, None


def _extract_tool_name_from_content(content: str) -> Optional[str]:
    """Extract the tool name from a tool result message content."""
    if not isinstance(content, str):
        return None
    m = re.search(r"HISTORY: \[([a-z_]+)\]", content)
    if m:
        return m.group(1)
    m = re.search(r"Tool \'([^\']+\')'", content)
    if m:
        return m.group(1)
    return None


def _is_small_result(msg: Dict[str, Any]) -> bool:
    """Check if a tool result is small enough to be summarised."""
    content = msg.get("content", "")
    if isinstance(content, str):
        return len(content) < SMALL_RESULT_THRESHOLD
    return False


def _is_old_message(msg: Dict[str, Any], index: int, total: int) -> bool:
    """Check if a message is in the older portion of the conversation."""
    return index < (total * 0.5)


def score_message(msg: Dict[str, Any], index: int, total: int) -> float:
    """Score a message for importance (higher = more important).

    Scoring:
    - System messages: 100 (never trim)
    - User messages (instructions, user input, continuation): 90
    - Assistant messages (LLM reasoning): 80
    - task_completed results: 70
    - Tool results (low value): 20-40 depending on size
    - Tool results (high value): 50-55
    - Old messages get a small penalty
    """
    if _is_system_message(msg):
        return 100.0
    if _is_user_message(msg):
        content = msg.get("content", "")
        if any(kw in content for kw in [
            "TASK INSTRUCTIONS", "CONTINUATION", "NEW USER INSTRUCTION",
            "PENDING TOOL APPROVAL", "USER RESPONSE",
            "REMINDER", "COMPLETION", "ERROR: You are repeating",
            "Your response did not include", "tool is disabled",
        ]):
            return 90.0
        return 75.0
    if _is_assistant_message(msg):
        return 80.0

    is_result, tool_name = _is_tool_result(msg)
    if is_result:
        content = msg.get("content", "")
        content_len = len(content) if isinstance(content, str) else 0

        if tool_name == "task_completed":
            return 70.0
        if tool_name in ("respond_to_user", "request_user_input"):
            return 65.0
        if tool_name in ("edit_file", "write_file"):
            return 55.0
        if tool_name in ("check_syntax", "python_execute"):
            return 50.0

        if tool_name in LOW_VALUE_TOOLS:
            base = 20.0 if content_len < SMALL_RESULT_THRESHOLD else 35.0
            if _is_old_message(msg, index, total):
                base -= 10.0
            return base
        return 40.0

    return 50.0  # Fallback


# ---------------------------------------------------------------------------
# Trimming
# ---------------------------------------------------------------------------


def trim_messages_to_context(
    messages: List[Dict[str, Any]],
    max_tokens: int,
    keep_last: int = 6,
) -> List[Dict[str, Any]]:
    """Trim messages to fit within max_tokens budget.

    Strategy:
    1. Always preserve system prompt.
    2. Always keep the last N messages verbatim (keep_last).
    3. Score remaining messages and remove lowest-scoring ones first.
    4. Replace removed tool results with short summary notes.
    """
    if max_tokens <= 0:
        return messages
    if len(messages) <= 2:
        return messages

    current_tokens = total_context_tokens(messages)
    if current_tokens <= max_tokens:
        return messages

    # Always keep system prompt and last N messages
    system_idx = 0 if messages and messages[0].get("role") == "system" else -1
    keep_indices = set()
    if system_idx >= 0:
        keep_indices.add(system_idx)

    keep_count = min(keep_last, len(messages))
    for i in range(len(messages) - keep_count, len(messages)):
        keep_indices.add(i)

    # Score remaining messages
    scored = []
    for i, msg in enumerate(messages):
        if i in keep_indices:
            continue
        s = score_message(msg, i, len(messages))
        scored.append((i, s, msg))

    # Sort by score ascending (lowest first = trim these first)
    scored.sort(key=lambda x: x[1])

    # Remove lowest-scoring messages until under budget
    removed_summaries = []
    for idx, score, msg in scored:
        if total_context_tokens(messages) <= max_tokens:
            break

        content = msg.get("content", "")
        tool_name = _extract_tool_name_from_content(content) or ""

        # For tool results, replace with a summary instead of dropping
        if _is_tool_result(msg)[0] and tool_name:
            summary = f"[TRIMMED: {tool_name} result removed to save context]"
            messages[idx] = {
                "role": "user",
                "content": summary,
            }
            removed_summaries.append((idx, summary))
        else:
            pass  # handled below

    # Build set of indices to remove
    remove_indices = set()
    for idx, score, msg in scored:
        content = msg.get("content", "")
        tool_name = _extract_tool_name_from_content(content) or ""
        if not (_is_tool_result(msg)[0] and tool_name):
            remove_indices.add(idx)

    messages = [m for i, m in enumerate(messages) if i not in remove_indices]

    logger.info(
        f"Context trim: removed {len(removed_summaries)} tool results, "
        f"kept {len(messages)} messages, estimated tokens: "
        f"{total_context_tokens(messages)} / {max_tokens}"
    )

    return messages


def estimate_context_usage(
    messages: List[Dict[str, Any]],
    max_tokens: int,
) -> Dict[str, Any]:
    """Estimate current context usage as a percentage of budget."""
    if max_tokens <= 0:
        return {
            "total_tokens": total_context_tokens(messages),
            "max_tokens": max_tokens,
            "usage_percent": 0,
            "message_count": len(messages),
            "is_over_half": False,
            "recommended_action": "Context budget is unlimited.",
        }

    total = total_context_tokens(messages)
    pct = (total / max_tokens) * 100 if max_tokens > 0 else 0
    over_half = pct >= 50
    over_80 = pct >= 80

    if over_80:
        action = "CRITICAL: Context is near overflow. Consider trimming."
    elif over_half:
        action = "WARNING: Context is growing. Trimming may be needed soon."
    else:
        action = "Context usage is within acceptable range."

    return {
        "total_tokens": total,
        "max_tokens": max_tokens,
        "usage_percent": round(pct, 1),
        "message_count": len(messages),
        "is_over_half": over_half,
        "recommended_action": action,
    }
