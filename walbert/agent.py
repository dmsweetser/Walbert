#!/usr/bin/env python3
"""
Walbert - Local AI Agent (Bare Seed)

Single-shot execution model:
  Receive system prompt → execute ONE LLM call → parse ALL tool calls →
  execute ALL tool calls → persist state → return.

No inner loops. No round detection. No loop-breaking heuristics.
The agent persists what it needs across shots via state files and
recent_blocks (which survive across calls).

Each invocation is a fresh pass: the system prompt + persisted state
provide full continuity.
"""

import os
import sys
import json
import threading
import time
import logging
import re
from typing import Dict, Any, Optional, List, Set, Tuple

from walbert.config import Config
from walbert.model_config import ModelConfig
from walbert.state import AgentState
from walbert.comms import NetworkManager
from walbert.tools.registry import ToolRegistry
from walbert.tools.parser import parse as parse_tool_calls, is_done
from walbert.tools.executor import ToolExecutor
from walbert.models.manager import ModelManager
from walbert.llm_client import LLMClient

logger = logging.getLogger("walbert")


class WalbertAgent:
    """Walbert bare-seed agent — single-shot execution.

    Each call to _generate_response or _generate_autonomous:
      1. Build system prompt from persisted state
      2. Make ONE LLM call
      3. Parse ALL tool calls from the response
      4. Execute ALL tool calls sequentially
      5. Return (no inner loop)

    The agent persists its state via file-based state blocks so the
    next single-shot invocation has full context to continue.
    """

    DEFAULT_USER_CONTROL_TIMEOUT = 300
    MODEL_RESTART_DELAY = 5
    AUTONOMOUS_LOOP_DELAY = 10

    @property
    def enabled_tool_names(self):
        """Return names of tools that are currently enabled."""
        names = [name for name, on in self.tool_states.items() if on]
        return names

    def sync_tool_states(self):
        """Sync tool_states with the registry — add any new custom tools."""
        if not hasattr(self, 'tools') or not self.tools:
            return
        for name in self.tools._tools:
            if name not in self.tool_states:
                self.tool_states[name] = True

    def __init__(self, config, model_manager=None, input_queue=None):
        self.config = config
        self.model_manager = model_manager

        # Tool system
        self.tools = ToolRegistry()
        self.tool_executor = None

        # Tool format example for LLM feedback
        self._tool_format_example = (
            '{"tool": "your tool name",\n'
            '    "first parameter name": "first parameter value",\n'
            '    "second parameter name": "second parameter value"\n'
            '}'
        )

        self.state = AgentState(config, self.tools)
        self._lock = threading.Lock()
        self.input_timeout = self.config.autonomous_operation_timeout
        self.model_ready = False
        self.processing_cycle = 0
        self.db = None
        self.print_raw = False
        self.waiting_for_user = False
        self.input_queue = input_queue

        # Per-tool enable/disable state
        self.tool_states = {
            # System — always ON (core agent coordination)
            "task_completed": True,
            "respond_to_user": True,
            "request_user_input": True,
            # DB — write-capable but sandboxed to Walbert's own DB
            "db_query": True,
            # File operations — destructive, OFF by default
            "read_file": False,
            "read_full_file": False,
            "write_file": False,
            "edit_file": False,
            "delete_file": False,
            "list_directory": False,
            "grep_code": False,
            "search_files": False,
            # Execution — destructive, OFF by default
            "shell_run": False,
            "shell_script": False,
            "python_execute": False,
            # Peer — OFF by default (network access)
            "peer_send": False,
            # Tool creation — OFF by default (arbitrary code execution)
            "create_tool": False,
            # Utility — OFF by default
            "list_tools": False,
            "get_tool": False,
            # State updates — ON by default (self-knowledge, non-destructive)
            "update_self_awareness": True,
            "update_user_awareness": True,
            "update_user_directive": True,
            "update_immediate_task": True,
            "update_ultimate_task": True,
            "update_impediment": True,
            "update_peer_awareness": True,
        }

        # Peer communication
        self.comms = (
            NetworkManager(config) if config.peer_communication_enabled else None
        )
        self._pending_peer_responses = set()
        self._comms_started = False

        # AI-Builder patterns
        self.session_dir: Optional[str] = None
        self.audit_dir: Optional[str] = None
        self.status_dir: Optional[str] = None
        self.step_counter: int = 0
        self.llm_client: Optional[LLMClient] = None

        # Global step counter and wall-clock timeout
        self._global_step_counter: int = 0
        self._run_start_time: float = 0.0

        os.makedirs(self.config.conversation_log_dir, exist_ok=True)

        # Consolidated logs directory
        self.logs_dir = os.path.join("instance", "logs")
        os.makedirs(self.logs_dir, exist_ok=True)

        self.logger = logging.getLogger("walbert.agent")
        self.logger.setLevel(
            getattr(logging, config.log_level.upper(), logging.INFO)
        )

    def _init_components(self):
        """Initialize components that depend on DB connection."""
        from walbert.database.manager import DatabaseManager

        if self.model_manager is None:
            self.model_manager = ModelManager(self.config)
        self.db = DatabaseManager(self.config.database_path)
        self.state.db = self.db

        max_result_len = getattr(self.config, "max_tool_result_length", 10000)
        output_dir = getattr(self, 'logs_dir', '') or ''
        self.tool_executor = ToolExecutor(self.tools, max_result_length=max_result_len,
                                           output_dir=output_dir)

        # Wire up the comms manager for peer_send tool
        if self.comms is not None:
            from walbert.tools.builtins.shell import set_comms
            set_comms(self.comms)

        # Wire up agent reference for state update tools
        state_tool_names = [
            "update_self_awareness",
            "update_user_awareness",
            "update_user_directive",
            "update_immediate_task",
            "update_ultimate_task",
            "update_impediment",
            "update_peer_awareness",
        ]
        for name in state_tool_names:
            tool = self.tools.get_tool(name)
            if tool:
                tool._agent = self

        # Ensure DB has tables
        self.db.connect()
        self.db.init_schema()

        self.logger.info(f"Initialized {len(self.tools.list_tools())} tools")
        self.sync_tool_states()

    def _init_ai_builder_patterns(self):
        """Initialize audit trail, LLM client."""
        if not hasattr(self, "session_dir") or not self.session_dir:
            return

        self.status_dir = self.session_dir

        # LLM audit directory for per-step request/response JSON files
        self.audit_dir = os.path.join(self.logs_dir, "llm_audit")
        os.makedirs(self.audit_dir, exist_ok=True)

        # LLM client with retry, jitter, context trimming
        max_context = self.config.model_configs["model"].context_size
        max_output = self.config.model_configs["model"].output_tokens
        if hasattr(self.config, 'custom_endpoint_url') and self.config.custom_endpoint_url:
            endpoint = self.config.custom_endpoint_url
        else:
            endpoint = f"http://127.0.0.1:{self.config.server_port}/v1/chat/completions"
        self.llm_client = LLMClient(
            max_context_tokens=self.config.max_context_tokens,
            max_output_tokens=max_output,
            max_tool_result_length=getattr(self.config, "max_tool_result_length", 10000),
            audit_dir=self.audit_dir,
            endpoint=endpoint,
        )

    def start_conversation(self):
        """Start a new conversation session."""
        try:
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            session_dir = os.path.join(
                self.config.conversation_log_dir, f"session_{timestamp}"
            )
            os.makedirs(session_dir, exist_ok=True)

            with self._lock:
                self.session_dir = session_dir
                self.status_dir = session_dir
                self._global_step_counter = 0
                self._run_start_time = time.time()
                self._init_components()
                self._init_ai_builder_patterns()
                self.state.refresh_system_prompt()
                self.state.refresh_db_schema()
                self.model_ready = True
                if (
                    self.config.peer_communication_enabled
                    and self.comms is not None
                ):
                    self.comms.start()
                    self._comms_started = True

            self.logger.info(f"Conversation session started in {session_dir}")
        except Exception as e:
            self.logger.error(f"Error starting conversation: {e}")
            raise

    def end_conversation(self):
        """End current conversation."""
        with self._lock:
            self.session_dir = None
            if self.db and hasattr(self.db, "close"):
                self.db.close()
            if self.model_manager:
                self.model_manager.shutdown()
            if self._comms_started and self.comms:
                self.comms.stop()
                self._comms_started = False

    def _check_global_limits(self) -> bool:
        """Check if global step count or wall-clock timeout exceeded.
        Returns True if we should stop."""
        if not hasattr(self, '_global_step_counter'):
            return False
        if self._global_step_counter >= getattr(self.config, 'max_steps', 200) * 3:
            self.logger.warning(
                f"Global step limit reached: {self._global_step_counter} steps."
            )
            return True
        # Wall-clock timeout
        if hasattr(self.config, 'autonomous') and self.config.autonomous:
            max_minutes = self.config.autonomous.max_wall_clock_minutes
            elapsed = time.time() - self._run_start_time
            if elapsed > max_minutes * 60:
                self.logger.warning(
                    f"Wall-clock timeout: {elapsed:.0f}s > {max_minutes*60}s limit."
                )
                return True
        return False

    def _build_messages(self, user_input: str = None, autonomous_hint: str = None) -> List[Dict[str, str]]:
        """Build OpenAI-format message list from state and user input.

        Single-shot model: the system prompt contains ALL context.
        User input is appended as a user message.
        No autonomous hint — the system prompt handles that.
        """
        peers = self.comms.get_peer_list() if self.comms is not None else []
        prompt = self.state.get_prompt(
            max_tokens=self.config.model_configs["model"].context_size,
            user_input=None,
            peers=peers,
            tools_enabled=True,
            tool_definitions=self.tools.to_prompt_format(
                set(self.enabled_tool_names)
            )
            if self.enabled_tool_names
            else self.tools.to_prompt_format(set(self.tool_states.keys())),
            tool_states=self.tool_states,
        )
        messages = [{"role": "system", "content": prompt}]

        if user_input:
            messages.append({"role": "user", "content": user_input})
        if autonomous_hint:
            if messages[-1]["role"] == "user":
                messages[-1]["content"] += "\n\n" + autonomous_hint
            else:
                messages.append({"role": "user", "content": autonomous_hint})

        return messages

    def _format_tool_example(self) -> str:
        """Return the canonical tool format example for the system prompt."""
        return (
            '{"tool": "shell_run",\n'
            '    "command": "ls -la",\n'
            '    "timeout": "60"\n'
            '}\n\n'
            '{"tool": "python_execute",\n'
            '    "code": "print(\\"hello\\")",\n'
            '    "timeout": "60"\n'
            '}\n\n'
            '{"tool": "task_completed",\n'
            '    "summary": "One-line summary of what was accomplished."\n'
            '}'
        )

    def _execute_tool_blocks(self, tool_blocks, messages, is_autonomous=False, interrupt_event=None):
        """Execute ALL tool calls from a single LLM response.

        Single-shot: no inner loop, no loop detection.
        Executes each tool sequentially, appends results to state.

        Returns (total_tool_calls, final_summary, waiting_for_user).
        """
        final_summary = ""
        waiting_for_user = False
        total_tool_calls = 0
        user_input_for_retry = None

        for tc in tool_blocks:
            # Check for user interrupt between tool executions
            if interrupt_event and interrupt_event.is_set():
                interrupt_event.clear()
                self.logger.info("Interrupted by user input during tool execution")
                return total_tool_calls, "", True

            if len(tc) == 3:
                tool_name, params, rationale = tc
            else:
                tool_name, params = tc[0], tc[1]
                rationale = None

            if not self.tool_states.get(tool_name, False):
                self.logger.info(f"Skipping disabled tool: {tool_name}")
                self.state.append_block(
                    "tool_disabled",
                    f"Tool '{tool_name}' is disabled."
                )
                continue

            # Track global step counter
            with self._lock:
                self.step_counter += 1
                self._global_step_counter += 1
                step = self.step_counter

            total_tool_calls += 1
            log_prefix = "Autonomous" if is_autonomous else "Executing"
            self.logger.info(
                f"{log_prefix} tool: {tool_name} with params: {list(params.keys())}"
            )
            if self.print_raw:
                print(f"[TOOL CALL] {tool_name}({json.dumps(params, default=str)})")
            self._log_block_emitted(
                f"tool:{tool_name}",
                json.dumps({"params": params}, indent=2),
            )

            # Per-tool timeout
            if tool_name == "shell_run" and "timeout" not in params:
                params = dict(params)
                params["timeout"] = str(getattr(self.config, 'bash_execution_timeout', 60))
            elif tool_name == "python_execute" and "timeout" not in params:
                params = dict(params)
                params["timeout"] = str(getattr(self.config, 'python_execution_timeout', 60))

            result = self.tool_executor.execute(tool_name, params)
            result_text = result.get("content", "")
            self._log_block_emitted(
                f"tool_result:{tool_name}", json.dumps(result, indent=2)
            )
            if result.get("success"):
                self.state.append_block(
                    f"tool:{tool_name}",
                    f"Tool '{tool_name}' succeeded:\n{result_text[:2000]}",
                )
                # Print external tool output to user
                if tool_name in ("shell_run", "shell_script", "python_execute"):
                    lines = result_text.split("\n")[:20]
                    output = "\n".join(lines)
                    if len(result_text.split("\n")) > 20:
                        output += "\n... (truncated, see log for full output)"
                    print(output)
                elif tool_name == "respond_to_user":
                    display = result.get("display_to_user", False)
                    if display:
                        print(f"\n{result.get('content', '')}")
                    else:
                        print(f"\n[Responded to user: {result.get('content', '')[:200]}]")
            else:
                error_msg = result.get("error", "Unknown error")
                self.state.append_block(
                    f"tool_error:{tool_name}",
                    f"Tool '{tool_name}' failed: {error_msg}",
                )
                user_input_for_retry = (
                    f"Tool '{tool_name}' failed: {error_msg}. "
                    f"Fix your approach and try again."
                )

            # Handle task_completed — return immediately
            if tool_name == "task_completed":
                summary = result.get("content", "")
                final_summary = summary
                messages.append({
                    "role": "user",
                    "content": f"[COMPLETION]\n{final_summary}",
                })
                self._auto_revise_state()
                return total_tool_calls, final_summary, False

            # Handle request_user_input — return immediately, wait for user
            if tool_name == "request_user_input" and result.get("success"):
                summary = result.get("summary", "")
                if summary.startswith("[WAITING_FOR_INPUT] "):
                    question = summary[len("[WAITING_FOR_INPUT] "):]
                    print(f"\n{question}")
                    waiting_for_user = True
                    return total_tool_calls, "", True

        return total_tool_calls, final_summary, waiting_for_user

    def _auto_revise_state(self):
        """Automatically revise state blocks after task completion.

        The agent summarizes what happened and updates relevant state.
        This persists across single-shot invocations.
        """
        try:
            recent = self.state._recent_blocks[-5:] if self.state._recent_blocks else []
            if not recent:
                return

            activity_summary = []
            for b in recent:
                activity_summary.append(f"- {b['type']}: {b['content'][:200]}")
            summary_text = "\n".join(activity_summary)

            if summary_text:
                self.state.update_immediate_task(
                    f"Recently completed: {summary_text[:300]}"
                )

            has_errors = any("tool_error" in b['type'] for b in recent)
            if has_errors:
                error_msgs = [b['content'] for b in recent if "tool_error" in b['type']]
                current_impediment = self.state._impediment
                if "Error" not in current_impediment and current_impediment != "No impediments.":
                    self.state.update_impediment(
                        f"{current_impediment}\nRecent errors: {error_msgs[0][:200]}"
                    )
                else:
                    self.state.update_impediment(
                        f"Recent tool errors: {error_msgs[0][:200]}"
                    )

            self.logger.info("Auto-revised state after task completion")
        except Exception as e:
            self.logger.error(f"Auto-revise state failed: {e}")

    def _generate_response(
        self, user_input: str, interrupt_event
    ) -> str:
        """Single-shot response: ONE LLM call, parse tools, execute tools, done.

        No inner loop. No multi-step agentic reasoning within one call.
        The agent persists state via files so the next shot has continuity.
        """
        self.state.set_pending_peer_responses(self._pending_peer_responses)

        if interrupt_event and interrupt_event.is_set():
            interrupt_event.clear()
            return ""

        # Check global limits
        if self._check_global_limits():
            self.logger.warning("Global limits reached, stopping response generation.")
            return ""

        with self._lock:
            self.step_counter += 1
            step = self.step_counter

        # Build messages for this single shot
        messages = self._build_messages(user_input)
        system_prompt = self.state.system_prompt

        if self.status_dir:
            from walbert.status_file import update_status
            update_status(
                self.status_dir,
                step=step,
                extra={"phase": "llm_call", "step": step},
            )

        try:
            if self.llm_client is None:
                raise RuntimeError("LLM client not initialized")
            llm_result = self.llm_client.call(
                messages,
                system_prompt=system_prompt,
                step=step,
            )
            model_response = llm_result["content"]
        except Exception as e:
            self.logger.error(f"LLM call failed at step {step}: {e}")
            model_response = f"[LLM ERROR: {e}]"
            if self.status_dir:
                from walbert.status_file import update_status
                update_status(
                    self.status_dir,
                    step=step,
                    extra={"phase": "error", "error": str(e)},
                )

        self._log_full_prompt_and_response(model_response, step)

        step_data = {
            "step": step,
            "timestamp": time.time(),
            "phase": "response_generated",
            "model_response_length": len(model_response),
            "user_input": user_input[:500] if user_input else None,
        }
        if self.status_dir:
            from walbert.status_file import write_step_file
            write_step_file(self.status_dir, step, step_data)

        # Check for task_completed in the response
        is_complete, summary = is_done(model_response)
        if is_complete:
            messages.append({
                "role": "user",
                "content": f"[COMPLETION]\n{summary}",
            })
            self._auto_revise_state()
            self.waiting_for_user = True
            return model_response

        # Parse and execute tool calls (single-shot, no inner loop)
        tool_blocks = parse_tool_calls(model_response)
        if tool_blocks:
            tc_count, final_summary, waiting_for_user = self._execute_tool_blocks(
                tool_blocks, messages, is_autonomous=False, interrupt_event=interrupt_event
            )
            if waiting_for_user:
                return model_response
        else:
            # No tool calls — the system prompt should prevent this,
            # but if it happens, the agent will get feedback via the
            # next single-shot invocation (the state blocks will show
            # the empty response was not useful).
            self.logger.warning(
                f"No tool calls in response (step {step}). "
                f"Response preview: {model_response[:200]}"
            )

        self.waiting_for_user = True
        return model_response if model_response else ""

    def _generate_autonomous(
        self, last_user_input: str, interrupt_event
    ) -> str:
        """Single-shot autonomous execution.

        ONE LLM call → parse tools → execute tools → return.
        No inner loop. The agent persists state for the next shot.
        """
        self.state.set_pending_peer_responses(self._pending_peer_responses)

        if interrupt_event and interrupt_event.is_set():
            interrupt_event.clear()
            return "Continue monitoring and processing."

        # Check global limits
        if self._check_global_limits():
            self.logger.warning("Global limits reached, stopping autonomous loop.")
            return "Continue monitoring and processing."

        with self._lock:
            self.step_counter += 1
            step = self.step_counter

        # Build messages — autonomous hint tells the agent to act
        autonomous_hint = (
            "You are operating autonomously. Review your current context and take action. "
            "If no objectives have been provided, explore the world around you as safely as you can. "
            "Use your tools to learn about your environment, your database, and your capabilities. "
            "Do NOT keep saying the same thing to the user. If you have nothing new to report, "
            "take concrete action: explore, query your database, update your state, or end with task_completed."
        )
        messages = self._build_messages(last_user_input, autonomous_hint)
        system_prompt = self.state.system_prompt

        if self.status_dir:
            from walbert.status_file import update_status
            update_status(
                self.status_dir,
                step=step,
                extra={"phase": "autonomous_llm_call", "step": step},
            )

        try:
            if self.llm_client is None:
                raise RuntimeError("LLM client not initialized")
            llm_result = self.llm_client.call(
                messages,
                system_prompt=system_prompt,
                step=step,
            )
            model_response = llm_result["content"]
        except Exception as e:
            self.logger.error(f"LLM call failed at step {step}: {e}")
            model_response = f"[LLM ERROR: {e}]"
            if self.status_dir:
                from walbert.status_file import update_status
                update_status(
                    self.status_dir,
                    step=step,
                    extra={"phase": "error", "error": str(e)},
                )

        self._log_full_prompt_and_response(model_response, step)
        step_data = {
            "step": step,
            "timestamp": time.time(),
            "phase": "autonomous_response",
            "model_response_length": len(model_response),
        }
        from walbert.status_file import write_step_file
        write_step_file(self.status_dir, step, step_data)

        # Check for task_completed
        is_complete, summary = is_done(model_response)
        if is_complete:
            messages.append({
                "role": "user",
                "content": f"[COMPLETION]\n{summary}",
            })
            self._auto_revise_state()
            self.waiting_for_user = False
            return "Continue monitoring and processing."

        # Parse and execute tool calls (single-shot)
        tool_blocks = parse_tool_calls(model_response)
        if tool_blocks:
            tc_count, final_summary, waiting_for_user = self._execute_tool_blocks(
                tool_blocks, messages, is_autonomous=True, interrupt_event=interrupt_event
            )
            if waiting_for_user:
                return "Continue monitoring and processing."
        else:
            self.logger.warning(
                f"No tool calls in autonomous response (step {step}). "
                f"Response preview: {model_response[:200]}"
            )

        self.waiting_for_user = False
        return "Continue monitoring and processing."

    def _log_block_emitted(self, block_type: str, content: str):
        """Log an emitted block to the consolidated logs directory."""
        try:
            log_dir = os.path.join("instance", "logs", "blocks", "emitted")
            os.makedirs(log_dir, exist_ok=True)
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            safe_type = block_type.replace("/", "_").replace(" ", "_")
            file_path = os.path.join(log_dir, f"{timestamp}_{safe_type}.txt")
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(f"Type: {block_type}\nContent:\n{content}")
        except Exception as e:
            self.logger.error(f"Failed to log emitted block: {e}")

    def _log_full_prompt_and_response(self, response: str, step: int):
        """Log full prompt and response to the consolidated logs directory."""
        try:
            log_dir = os.path.join("instance", "logs", "responses")
            os.makedirs(log_dir, exist_ok=True)
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            response_path = os.path.join(log_dir, f"{timestamp}_step{step}_response.txt")
            tmp_path = response_path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(f"Step: {step}\nResponse:\n{response}")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, response_path)
        except Exception as e:
            self.logger.error(f"Error logging response: {e}")

    def write_output(self, text: str, block_type: str = None) -> None:
        """Write output to console."""
        if block_type in (
            "console_response_blocking",
            "console_response_nonblocking",
            "console_response",
        ):
            try:
                with open("output.txt", "w", encoding="utf-8") as f:
                    f.write(text)
            except Exception:
                pass
        if block_type in (
            "console_response_blocking",
            "console_response_nonblocking",
            "console_response",
        ) or self.print_raw:
            if block_type in ("awareness", "context_blocks"):
                formatted_text = "\n".join(
                    f"**** {line}" for line in text.split("\n")
                )
                print(formatted_text, end="", flush=True)
            else:
                print(text, end="", flush=True)

    def _log_block_received(self, block_type: str, content: str):
        """Log a received block to the consolidated logs directory."""
        try:
            log_dir = os.path.join("instance", "logs", "blocks", "received")
            os.makedirs(log_dir, exist_ok=True)
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            safe_type = block_type.replace("/", "_").replace(" ", "_")
            file_path = os.path.join(log_dir, f"{timestamp}_{safe_type}.txt")
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(f"Type: {block_type}\nContent:\n{content}")
        except Exception as e:
            self.logger.error(f"Failed to log received block: {e}")
