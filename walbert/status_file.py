"""Status file helpers for real-time agent monitoring.

Provides crash-safe status file writes.
"""

import json
import os
import time
import logging
from typing import Any, Dict, Optional

logger = logging.getLogger("walbert.status_file")


def _write_status_file(output_dir: str, status_data: Dict[str, Any]) -> None:
    """Atomically write status.json in the output directory."""
    status_file = os.path.join(output_dir, "status.json")
    tmp_file = status_file + ".tmp"
    try:
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(status_data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_file, status_file)
    except Exception as e:
        logger.warning(f"Failed to write status file {status_file}: {e}")


def _read_status_file(output_dir: str) -> Dict[str, Any]:
    """Read status.json from disk. Returns empty dict on failure."""
    status_file = os.path.join(output_dir, "status.json")
    try:
        with open(status_file, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def init_status_file(output_dir: str, job_id: str = "") -> None:
    """Create an initial status.json for a new run."""
    _write_status_file(
        output_dir,
        {
            "status": "running",
            "step": 0,
            "timestamp": time.time(),
            "job_id": job_id,
        },
    )


def update_status(
    output_dir: str,
    status: str = "running",
    step: Optional[int] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """Update the status file with new values."""
    current = _read_status_file(output_dir)
    if status:
        current["status"] = status
    if step is not None:
        current["step"] = step
    current["timestamp"] = time.time()
    if extra:
        current.update(extra)
    _write_status_file(output_dir, current)


def write_step_file(output_dir: str, step_num: int, step_data: Dict[str, Any]) -> None:
    """Atomically write a step record to steps/NNN.json.

    Enhanced with tool call tracking and LLM response metadata.
    """
    steps_dir = os.path.join(output_dir, "steps")
    os.makedirs(steps_dir, exist_ok=True)
    step_file = os.path.join(steps_dir, f"{step_num:04d}.json")
    tmp_file = step_file + ".tmp"
    try:
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(step_data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_file, step_file)
    except Exception as e:
        logger.warning(f"Failed to write step file {step_file}: {e}")


def write_tool_call_file(output_dir: str, step_num: int, tool_name: str,
                          params: Dict[str, str], result: Dict[str, Any]) -> None:
    """Write a detailed tool call record for audit trails."""
    steps_dir = os.path.join(output_dir, "steps")
    os.makedirs(steps_dir, exist_ok=True)
    call_file = os.path.join(steps_dir, f"{step_num:04d}_tool.json")
    tmp_file = call_file + ".tmp"
    try:
        record = {
            "step": step_num,
            "timestamp": time.time(),
            "tool": tool_name,
            "params": params,
            "result": {
                "success": result.get("success", False),
                "content_length": len(result.get("content", "")),
                "error": result.get("error", ""),
                "summary": result.get("summary", ""),
                "display_to_user": result.get("display_to_user", False),
            },
        }
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_file, call_file)
    except Exception as e:
        logger.warning(f"Failed to write tool call file {call_file}: {e}")


def write_status_json(output_dir: str, step: int, phase: str,
                      tool: str = "", messages_in_context: int = 0,
                      estimated_tokens: int = 0, recent_blocks: int = 0) -> None:
    """(Change #50) Write a real-time status.json for monitoring.

    Provides visibility into the agent's current state without reading logs.
    """
    status_data = {
        "step": step,
        "phase": phase,
        "tool": tool,
        "timestamp": time.time(),
        "messages_in_context": messages_in_context,
        "estimated_tokens": estimated_tokens,
        "recent_blocks": recent_blocks,
    }
    _write_status_file(output_dir, status_data)

