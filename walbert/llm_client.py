"""LLM Client - thin wrapper around the local llama-server.

Calls the OpenAI-compatible endpoint at http://127.0.0.1:8090/v1/chat/completions
with retry, jitter, context trimming, and per-step audit logging.
"""

import json
import os
import time
import random
import urllib.request
import ssl
import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("walbert.llm_client")

ENDPOINT = "http://127.0.0.1:8090/v1/chat/completions"
DEFAULT_MODEL = "default"



def estimate_tokens(text: str) -> int:
    """Rough token estimate: ~4 chars per token for English/code."""
    return max(1, len(text) // 4)


def trim_messages_to_context(
    messages: List[Dict[str, str]],
    system_prompt: str,
    max_tokens: int,
) -> List[Dict[str, str]]:
    """Trim conversation history so total tokens stay within max_tokens.

    Keeps system prompt + last N messages.  max_tokens==0 means unlimited.
    Only trims when the total actually exceeds the budget.
    """
    if max_tokens <= 0:
        return messages

    system_tokens = estimate_tokens(system_prompt)

    trimmed = list(messages)
    while len(trimmed) > 1:  # keep at least the system prompt
        total = system_tokens + sum(
            estimate_tokens(m.get("content", "")) for m in trimmed[1:]
        )
        if total <= max_tokens:
            break
        # Remove the oldest non-system message (index 1)
        trimmed.pop(1)

    return trimmed


def _audit_filename(audit_dir: str, step: int) -> Tuple[str, str]:
    """Return (request_file, response_file) paths for a given step."""
    tick = f"{time.time():016.6f}".replace(".", "")[:16]
    req = os.path.join(audit_dir, f"{tick}_step{step}_request.json")
    resp = os.path.join(audit_dir, f"{tick}_step{step}_response.json")
    return req, resp


def _write_audit_file(path: str, data: Dict[str, Any]) -> None:
    """Atomically write an audit file (tmp + rename + fsync)."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception as e:
        logger.warning(f"Failed to write audit file {path}: {e}")


class LLMClient:
    """Thin wrapper around the local llama-server.

    Features:
    - Exponential backoff with jitter on failure
    - Token-aware context trimming
    - Per-step audit logging (request + response)
    - Streaming support (SSE)
    """

    MAX_RETRIES = 3
    BASE_DELAY = 2.0  # seconds
    MAX_CALL_TIME = 7200  # seconds — hard timeout per LLM call

    def __init__(
        self,
        max_context_tokens: int = 0,
        max_output_tokens: int = 0,
        max_tool_result_length: int = 10000,
        audit_dir: Optional[str] = None,
        endpoint: str = "",
    ):
        self._max_context_tokens = max_context_tokens
        self._max_output_tokens = max_output_tokens
        self._max_tool_result_length = max_tool_result_length
        self._audit_dir = audit_dir
        self._endpoint = endpoint or ENDPOINT
        if self._audit_dir:
            os.makedirs(self._audit_dir, exist_ok=True)

    def call(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str = "",
        step: int = 0,
    ) -> Dict[str, Any]:
        """Call the LLM with retry logic and context trimming.

        Returns a dict with:
          - 'content': the LLM response text
          - 'raw_request': the full request JSON (truncated to 3000 chars)
          - 'raw_response': the full response text (truncated to 2000 chars)
        """
        last_err = None
        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                return self._call_endpoint(messages, system_prompt, step)
            except Exception as e:
                last_err = e
                if attempt < self.MAX_RETRIES:
                    delay = self.BASE_DELAY * (2 ** (attempt - 1))
                    jitter = delay * (0.5 + 0.5 * random.random())
                    logger.warning(
                        f"LLM call attempt {attempt}/{self.MAX_RETRIES} failed: {e}. "
                        f"Retrying in {jitter:.1f}s..."
                    )
                    time.sleep(jitter)

        raise RuntimeError(
            f"LLM call failed after {self.MAX_RETRIES} attempts: {last_err}"
        )

    def _call_endpoint(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
        step: int,
    ) -> Dict[str, Any]:
        """Call llama-server via its OpenAI-compatible endpoint.

        Enhanced with:
        - Stop parameter to prevent runaway responses (Change #34)
        - Reasoning content fallback for models with native thinking (Change #37)
        - http.client for abort support (Change #38)
        """
        import http.client as _http_client
        from urllib.parse import urlparse as _urlparse

        # Trim messages to context budget
        if self._max_context_tokens > 0 and system_prompt:
            messages = trim_messages_to_context(
                messages, system_prompt, self._max_context_tokens
            )

        # Hard cap: if the system prompt alone exceeds context, truncate it
        if self._max_context_tokens > 0:
            system_tokens = estimate_tokens(system_prompt)
            if system_tokens > self._max_context_tokens - 200:
                system_prompt = system_prompt[:max(0, (self._max_context_tokens - 200) * 4)]
                messages[0]["content"] = system_prompt

        # Build OpenAI-format messages
        openai_messages = [
            {"role": msg["role"], "content": msg.get("content", "")}
            for msg in messages
        ]

        # --- Audit: log the full request ---
        req_file, resp_file = _audit_filename(self._audit_dir or "", step)
        if req_file:
            audit_payload = {
                "step": step,
                "timestamp": time.time(),
                "model": DEFAULT_MODEL,
                "endpoint": self._endpoint,
                "message_count": len(openai_messages),
                "messages": openai_messages,
            }
            _write_audit_file(req_file, audit_payload)

        # Build payload
        payload: Dict[str, Any] = {
            "model": DEFAULT_MODEL,
            "messages": openai_messages,
            "stream": True,
        }
        if self._max_output_tokens > 0:
            payload["max_tokens"] = self._max_output_tokens

        # (Change #34) Stop parameter to prevent runaway responses
        payload["stop"] = ["}\n\n\n\n"]

        # Build headers
        headers = {"Content-Type": "application/json"}

        data = json.dumps(payload).encode("utf-8")

        # Parse endpoint for http.client
        parsed = _urlparse(self._endpoint)
        socket_timeout = 300

        if parsed.scheme == "https":
            import ssl
            ctx = ssl._create_unverified_context()
            conn = _http_client.HTTPSConnection(
                parsed.hostname,
                port=parsed.port or 443,
                context=ctx,
                timeout=socket_timeout,
            )
        else:
            conn = _http_client.HTTPConnection(
                parsed.hostname,
                port=parsed.port or 80,
                timeout=socket_timeout,
            )

        req_headers = {"Content-Type": "application/json"}
        conn.request("POST", parsed.path or "/", body=data, headers=req_headers)

        response_parts = []
        reasoning_parts = []  # (Change #37) Handle reasoning_content
        total_time = 0
        start_time = time.time()

        try:
            with conn.getresponse() as resp:
                buf = ""
                while True:
                    chunk = resp.read(4096)
                    if not chunk:
                        break

                    buf += chunk.decode("utf-8", errors="replace")

                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        line = line.strip()
                        if not line.startswith("data: "):
                            continue
                        data_str = line[6:]
                        if data_str == "[DONE]":
                            buf = ""
                            break
                        try:
                            sdata = json.loads(data_str)
                            delta = sdata.get("choices", [{}])[0].get("delta", {})
                            # (Change #37) Prefer 'content', fallback to 'reasoning_content'
                            c = delta.get("content")
                            if c:
                                response_parts.append(c)
                            # Also capture reasoning for models that only emit reasoning_content
                            rc = delta.get("reasoning_content")
                            if rc:
                                reasoning_parts.append(rc)
                        except (json.JSONDecodeError, KeyError, IndexError):
                            pass
                    total_time = time.time() - start_time
                    if total_time > self.MAX_CALL_TIME:
                        raise TimeoutError(
                            f"LLM call exceeded {self.MAX_CALL_TIME}s"
                        )
        except Exception as e:
            raise RuntimeError(f"LLM HTTP request failed: {e}") from e

        # (Change #37) Combine content + reasoning for models that only use reasoning
        content = "".join(response_parts)
        if not content and reasoning_parts:
            content = "".join(reasoning_parts)

        # --- Audit: log the response ---
        if resp_file:
            _write_audit_file(
                resp_file,
                {
                    "step": step,
                    "timestamp": time.time(),
                    "model": DEFAULT_MODEL,
                    "content_length": len(content),
                    "raw_response": content[:2000],
                    "total_time_s": round(total_time, 2),
                },
            )

        return {
            "content": content,
            "raw_request": json.dumps(payload)[:3000],
            "raw_response": content[:2000],
        }

    def truncate_result(self, content: str, tool_name: str = "") -> Tuple[str, bool]:
        """Truncate a tool result if it exceeds max_tool_result_length.

        Returns (truncated_content, was_truncated) tuple.
        """
        if self._max_tool_result_length <= 0 or len(content) <= self._max_tool_result_length:
            return content, False

        tail = content[-200:] if len(content) > self._max_tool_result_length + 200 else ""
        truncated = (
            content[: self._max_tool_result_length]
            + f'\n\n... [TRUNCATED - output was too long, '
            f"showing first {self._max_tool_result_length} of {len(content)} characters]"
        )
        return truncated, True
