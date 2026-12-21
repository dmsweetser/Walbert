#!/usr/bin/env python3
"""
Walbert - Local AI Agent (Bare Seed)

Minimal autonomous agent: LLM → parse tools → execute → loop.
Retains only the core building blocks:
- Shell execution (bash)
- Python execution
- Dynamic tool creation
- Peer communication (networking)
- User I/O (request_user_input, respond_to_user)
- Database queries (SQL)
"""

import os
import sys
import json
import threading
import time
import queue
import logging
import re
import hashlib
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
    """Walbert bare-seed agent.

    Core loop: LLM call → parse ALL tool calls → execute ALL → append results → repeat
    until task_completed, max_steps, or no tool calls.

    Runs indefinitely as discrete autonomous rounds: each round starts fresh
    from the system prompt + persisted state, executes up to max_steps tool
    calls, then loops back for a new round.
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
                # Only add tools not yet registered (newly created tools)
                # Do NOT change defaults for known tools — they are set in __init__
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
        # Destructive/privileged tools are OFF by default.
        # Safe tools (communication, state, info) are ON by default.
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

        # (Change #4) Global step counter and wall-clock timeout
        self._global_step_counter: int = 0
        self._run_start_time: float = 0.0

        os.makedirs(self.config.conversation_log_dir, exist_ok=True)

        # Consolidated logs directory — created early so _init_components can use it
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
        # Pass consolidated logs dir as output_dir for tool call audit files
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
        # Build endpoint URL from config or use default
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
        """(Change #4) Check if global step count or wall-clock timeout exceeded.
        Returns True if we should stop."""
        if not hasattr(self, '_global_step_counter'):
            return False
        if self._global_step_counter >= getattr(self.config, 'max_steps', 200) * 3:
            self.logger.warning(
                f"Global step limit reached: {self._global_step_counter} steps."
            )
            return True
        # Wall-clock timeout (Change #47)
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

        (Change #5) Separates user_input from autonomous_hint.
        (Change #50) If the latest user input has already been addressed via
        respond_to_user, we don't re-pass it — the LLM would just repeat.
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

        # (Change #50) Check if the latest user input was already addressed
        effective_input = user_input
        if user_input and self.state._recent_blocks:
            # Look for a recent respond_to_user block
            recent = self.state._recent_blocks[-5:]
            has_respond = any(b['type'] == 'tool:respond_to_user' for b in recent)
            if has_respond:
                # User input has already been answered — don't re-send it.
                effective_input = None

        if effective_input:
            messages.append({"role": "user", "content": effective_input})
        if autonomous_hint:
            # (Change #2) Always append autonomous hint to last message
            if messages[-1]["role"] == "user":
                messages[-1]["content"] += "\n\n" + autonomous_hint
            else:
                messages.append({"role": "user", "content": autonomous_hint})
        elif effective_input is None and user_input is not None:
            # User input was stripped (already answered) — add a hint so the
            # LLM knows to continue with a different action instead of getting
            # an empty prompt with only the system message.
            messages.append({
                "role": "user",
                "content": (
                    "You just answered the user's question above. "
                    "Do something else: explore, query your database, update your state, "
                    "or end this round with task_completed.\n\n"
                    f"Correct format:\n{self._format_tool_example()}"
                ),
            })
        return messages

    def _format_tool_block(self, tool_name: str, params: Dict[str, str]) -> str:
        """Format a JSON tool call for LLM feedback examples."""
        param_strs = []
        for pname, pval in params.items():
            escaped = pval.replace("\\", "\\\\").replace('"', '\\"')
            param_strs.append(f'    "{pname}": "{escaped}"')
        params_block = ",\n".join(param_strs)
        return f'{{"tool": "{tool_name}",\n{params_block}\n}}'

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
        """(Change #1, #6) Execute ALL tool calls from a single LLM response.

        Returns (total_tool_calls, final_summary, waiting_for_user, loop_detected).
        """
        final_summary = ""
        waiting_for_user = False
        loop_detected = False
        total_tool_calls = 0
        recent_tool_calls = []
        loop_threshold = 5
        user_input_for_retry = None

        for tc in tool_blocks:
            # Check for user interrupt between tool executions
            if interrupt_event and interrupt_event.is_set():
                interrupt_event.clear()
                self.logger.info("Interrupted by user input during tool execution")
                return total_tool_calls, "", True, False

            if len(tc) == 3:
                tool_name, params, rationale = tc
            else:
                tool_name, params = tc[0], tc[1]
                rationale = None

            if not self.tool_states.get(tool_name, False):
                self.logger.info(f"Skipping disabled tool: {tool_name}")
                # Feed back to LLM so it knows to use a different approach
                self.state.append_block(
                    "tool_disabled",
                    f"Tool '{tool_name}' is disabled."
                )
                continue

            # (Change #4) Track global step counter
            with self._lock:
                self.step_counter += 1
                self._global_step_counter += 1
                step = self.step_counter

            total_tool_calls += 1
            log_prefix = "Autonomous" if is_autonomous else "Executing"
            self.logger.info(
                f"{log_prefix} tool: {tool_name} with params: {list(params.keys())}"
            )
            # Print tool call to console when print_raw is enabled
            if self.print_raw:
                print(f"[TOOL CALL] {tool_name}({json.dumps(params, default=str)})")
            self._log_block_emitted(
                f"tool:{tool_name}",
                json.dumps({"params": params}, indent=2),
            )

            # (Change #9) Per-tool timeout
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
                # Consolidated: single append_block instead of two
                self.state.append_block(
                    f"tool:{tool_name}",
                    f"Tool '{tool_name}' succeeded:\n{result_text[:2000]}",
                )
                # Print external tool output to user (Change #13)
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
                # Consolidated: single append_block instead of two
                error_msg = result.get("error", "Unknown error")
                self.state.append_block(
                    f"tool_error:{tool_name}",
                    f"Tool '{tool_name}' failed: {error_msg}",
                )
                user_input_for_retry = (
                    f"Tool '{tool_name}' failed: {error_msg}. "
                    f"Fix your approach and try again."
                )

            # Handle task_completed
            if tool_name == "task_completed":
                summary = result.get("content", "")
                final_summary = summary
                messages.append({
                    "role": "user",
                    "content": f"[COMPLETION]\n{final_summary}",
                })
                # (Change #27) Auto-revise state after task completion
                self._auto_revise_state()
                return total_tool_calls, final_summary, False, False

            # Handle request_user_input
            if tool_name == "request_user_input" and result.get("success"):
                summary = result.get("summary", "")
                if summary.startswith("[WAITING_FOR_INPUT] "):
                    question = summary[len("[WAITING_FOR_INPUT] "):]
                    print(f"\n{question}")
                    waiting_for_user = True
                    return total_tool_calls, "", True, False

            # (Change #24) Deduplicate tool calls
            # (Already handled at parse level — unique tool+params combinations)

        # Loop detection using recent tool calls
        if total_tool_calls > 0:
            # Use the last few tool calls for detection
            recent_tool_calls_str = []
            for tc in tool_blocks:
                if len(tc) >= 2:
                    recent_tool_calls_str.append(f"{tc[0]}:{json.dumps(tc[1], sort_keys=True)}")
                elif len(tc) == 3:
                    recent_tool_calls_str.append(f"{tc[0]}:{json.dumps(tc[1], sort_keys=True)}")

            if len(recent_tool_calls_str) >= loop_threshold:
                window = recent_tool_calls_str[-loop_threshold:]
                if all(r == window[0] for r in window[1:]):
                    loop_detected = True
                    self.logger.warning(
                        f"Loop detected: LLM producing identical tool calls {loop_threshold} times."
                    )
                    # (Change #12) Inject reflection prompt
                    messages.append({
                        "role": "user",
                        "content": (
                            f"ERROR: You are repeating the exact same tool call {loop_threshold} times. "
                            f"Your last call was: {window[0]}\n\n"
                            f"DO NOT repeat that call. Do something DIFFERENT.\n\n"
                            f"Correct format:\n{self._format_tool_example()}"
                        ),
                    })

        # Detect repetitive respond_to_user loops (agent stuck chattering)
        if not loop_detected and not waiting_for_user:
            # Count recent respond_to_user calls in state blocks
            recent_blocks = self.state._recent_blocks[-10:]
            respond_blocks = [b for b in recent_blocks if b['type'] == 'tool:respond_to_user']
            if len(respond_blocks) >= 2:
                # Check if the messages are the same
                respond_msgs = [b['content'] for b in respond_blocks]
                if len(set(respond_msgs)) == 1:
                    loop_detected = True
                    self.logger.warning(
                        f"Repetitive respond_to_user detected ({len(respond_blocks)} identical messages). "
                        f"Message: {respond_msgs[0][:80]}"
                    )
                    messages.append({
                        "role": "user",
                        "content": (
                            "You just said the exact same thing to the user again. "
                            "This is not productive. Do something different:\n"
                            "- Explore your environment using available tools\n"
                            "- Update your state with what you've learned\n"
                            "- Query your database to find information\n"
                            "- If you have nothing new to say, use task_completed to end this round\n\n"
                            f"Correct format:\n{self._format_tool_example()}"
                        ),
                    })

        # Detect repetitive db_query loops (agent stuck querying same thing)
        if not loop_detected and not waiting_for_user:
            recent_blocks = self.state._recent_blocks[-15:]
            db_blocks = [b for b in recent_blocks if b['type'].startswith('tool:db_query')]
            if len(db_blocks) >= 5:
                # Check if the queries are the same
                db_sqls = []
                for b in db_blocks:
                    content = b['content']
                    # Extract the SQL from the content
                    import re
                    m = re.search(r"sql.*?['\"]([^'\"]+)['\"]", content.replace('\n', ' '))
                    if m:
                        db_sqls.append(m.group(1).strip())
                    else:
                        # Try simpler extraction
                        m2 = re.search(r"sql['\"]?:\s*['\"]([^'\"]+)['\"]", content.replace('\n', ' '))
                        if m2:
                            db_sqls.append(m2.group(1).strip())
                        else:
                            db_sqls.append(content[:100])

                # Check if all SQL queries are the same (ignoring trailing semicolons)
                normalized = [s.rstrip(';').strip().lower() for s in db_sqls]
                if len(set(normalized)) == 1 and len(normalized) >= 5:
                    loop_detected = True
                    self.logger.warning(
                        f"Repetitive db_query detected ({len(db_blocks)} identical queries). "
                        f"Query: {db_sqls[0][:80]}"
                    )
                    messages.append({
                        "role": "user",
                        "content": (
                            f"ERROR: You have executed the same database query '{db_sqls[0][:60]}...' {len(db_blocks)} times in a row. "
                            f"The result has not changed — there is nothing new to learn from this query.\n\n"
                            f"STOP querying the same thing. Instead:\n"
                            f"- Try a DIFFERENT query (e.g., list tables, check schema, insert data)\n"
                            f"- Use other tools to explore your environment\n"
                            f"- Update your state with what you've already learned\n"
                            f"- If you have no new actions, end this round with task_completed\n\n"
                            f"Correct format:\n{self._format_tool_example()}"
                        ),
                    })

        # If no tool calls produced anything useful, inject format reminder
        if total_tool_calls == 0 and user_input_for_retry is None:
            pass  # Will be handled by the caller (no tool calls found)

        return total_tool_calls, final_summary, waiting_for_user, loop_detected

    def _auto_revise_state(self):
        """(Change #27) Automatically revise state blocks after task completion.

        The agent summarizes what happened and updates relevant state.
        This is NOT session isolation — it's state consolidation.
        """
        try:
            # Get recent blocks to summarize
            recent = self.state._recent_blocks[-5:] if self.state._recent_blocks else []
            if not recent:
                return

            # Build a concise summary of recent activity
            activity_summary = []
            for b in recent:
                activity_summary.append(f"- {b['type']}: {b['content'][:200]}")
            summary_text = "\n".join(activity_summary)

            # Update immediate task with what was just accomplished
            if summary_text:
                self.state.update_immediate_task(
                    f"Recently completed: {summary_text[:300]}"
                )

            # Update impediment if there were errors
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
        """Generate a response using the model, parse and execute tool calls.

        Multi-step agentic loop: LLM → parse ALL → execute ALL → repeat
        until task_completed, max_steps, or no tool calls.
        Uses fresh-prompt pattern: rebuilds messages each iteration.
        """
        self.state.set_pending_peer_responses(self._pending_peer_responses)

        max_steps = int(getattr(self.config, 'max_steps', 200))
        runaway_threshold = 5000
        loop_threshold = 5

        final_summary = ""
        loop_detected = False
        model_response = ""
        total_tool_calls = 0

        steps_in_round = 0
        while steps_in_round < max_steps and total_tool_calls < max_steps:
            steps_in_round += 1
            if interrupt_event and interrupt_event.is_set():
                interrupt_event.clear()
                return ""

            # (Change #4) Check global limits
            if self._check_global_limits():
                self.logger.warning("Global limits reached, stopping response generation.")
                return ""

            with self._lock:
                self.step_counter += 1
                step = self.step_counter

            # Fresh-prompt pattern: rebuild messages each iteration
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

            # Runaway response guard
            has_json_brace = '{' in model_response
            if not has_json_brace and len(model_response) > runaway_threshold:
                self.logger.warning(
                    f"Runaway response truncated at {runaway_threshold} chars "
                    f"with no tool call (step {step})."
                )
                model_response = model_response[:runaway_threshold]

            # Check for task_completed using JSON format
            is_complete, summary = is_done(model_response)
            if is_complete:
                final_summary = summary
                messages.append({
                    "role": "user",
                    "content": f"[COMPLETION]\n{final_summary}",
                })
                # (Change #27) Auto-revise state
                self._auto_revise_state()
                break

            # Parse and execute tool calls
            tool_blocks = parse_tool_calls(model_response)
            if tool_blocks:
                tc_count, final_summary, waiting_for_user, loop_detected = self._execute_tool_blocks(
                    tool_blocks, messages, is_autonomous=False, interrupt_event=interrupt_event
                )
                total_tool_calls += tc_count
                if waiting_for_user:
                    break
                if loop_detected:
                    break
            else:
                # No tool calls found — inject format reminder
                stripped = model_response.strip()
                if stripped and not stripped.startswith('{'):
                    self.logger.warning(
                        f"No tool calls in response (step {step}). "
                        f"Response preview: {model_response[:200]}"
                    )
                    messages.append({
                        "role": "user",
                        "content": (
                            "Your response did not include a tool call. You MUST use a tool call to take action.\n\n"
                            f"Format:\n{self._format_tool_example()}"
                            "Do NOT output prose, markdown, or code blocks."
                        ),
                    })

        if loop_detected:
            return "Loop detected. Please provide new instructions."

        self.waiting_for_user = True
        return model_response if 'model_response' in dir() and model_response else ""

    def _generate_autonomous(
        self, last_user_input: str, interrupt_event
    ) -> str:
        """Generate an autonomous instruction.

        Runs as a discrete round: starts fresh from system prompt + state,
        executes up to max_steps tool calls, then returns for the next round.
        Uses fresh-prompt pattern: rebuilds messages each iteration.
        """
        self.state.set_pending_peer_responses(self._pending_peer_responses)

        max_steps = int(getattr(self.config, 'max_steps', 200))
        runaway_threshold = 5000
        loop_threshold = 5

        final_summary = ""
        loop_detected = False
        model_response = ""
        total_tool_calls = 0
        steps_in_round = 0

        while steps_in_round < max_steps and total_tool_calls < max_steps:
            steps_in_round += 1
            if interrupt_event and interrupt_event.is_set():
                interrupt_event.clear()
                return "Continue monitoring and processing."

            # (Change #4) Check global limits
            if self._check_global_limits():
                self.logger.warning("Global limits reached, stopping autonomous loop.")
                return "Continue monitoring and processing."

            with self._lock:
                self.step_counter += 1
                step = self.step_counter

            # (Change #2, #5) Proper autonomous prompt handling
            # Don't re-send user input on every iteration — only on first
            if steps_in_round == 1 and last_user_input:
                user_input = last_user_input
            else:
                user_input = None  # Let state blocks carry continuity

            autonomous_hint = (
                "\n\nYou are operating autonomously. Review your current context and take action. "
                "If no objectives have been provided, explore the world around you as safely as you can. "
                "Use your tools to learn about your environment, your database, and your capabilities. "
                "Do NOT keep saying the same thing to the user. If you have nothing new to report, "
                "take concrete action: explore, query your database, update your state, or end this round with task_completed."
            )
            messages = self._build_messages(user_input, autonomous_hint)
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

            # Runaway response guard
            has_json_brace = '{' in model_response
            if not has_json_brace and len(model_response) > runaway_threshold:
                model_response = model_response[:runaway_threshold]

            # Check for task_completed using JSON format
            is_complete, summary = is_done(model_response)
            if is_complete:
                final_summary = summary
                messages.append({
                    "role": "user",
                    "content": f"[COMPLETION]\n{summary}",
                })
                # (Change #27) Auto-revise state
                self._auto_revise_state()
                break

            # Parse and execute tool calls
            tool_blocks = parse_tool_calls(model_response)
            if tool_blocks:
                tc_count, final_summary, waiting_for_user, loop_detected = self._execute_tool_blocks(
                    tool_blocks, messages, is_autonomous=True, interrupt_event=interrupt_event
                )
                total_tool_calls += tc_count
                if waiting_for_user:
                    break
                if loop_detected:
                    break
            else:
                # No tool calls found
                stripped = model_response.strip()
                if stripped and not stripped.startswith('{'):
                    messages.append({
                        "role": "user",
                        "content": (
                            "Your response did not include a tool call. You MUST use a tool call.\n\n"
                            f"Format:\n{self._format_tool_example()}"
                            "Do NOT output prose, markdown, or code blocks."
                        ),
                    })

        if loop_detected:
            return "Continue monitoring and processing."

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
