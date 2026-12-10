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
from typing import Dict, Any, Optional, List

from walbert.config import Config
from walbert.model_config import ModelConfig
from walbert.state import AgentState
from walbert.comms import NetworkManager
from walbert.tools.registry import ToolRegistry
from walbert.tools.parser import parse as parse_tool_calls
from walbert.tools.executor import ToolExecutor
from walbert.models.manager import ModelManager
from walbert.llm_client import LLMClient

# Initialize logging
os.makedirs("instance", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("instance/walbert.log"),
    ],
)
logger = logging.getLogger("walbert")


def load_config() -> Config:
    """Load system configuration"""
    try:
        with open("instance/config.json", "r") as f:
            config_data = json.load(f)
            model_configs = {
                "model": ModelConfig(
                    model_path=config_data["model_configs"]["model"]["model_path"],
                    context_size=config_data["model_configs"]["model"]["context_size"],
                    output_tokens=config_data["model_configs"]["model"]["output_tokens"],
                    temperature=config_data["model_configs"]["model"]["temperature"],
                    top_p=config_data["model_configs"]["model"]["top_p"],
                    top_k=config_data["model_configs"]["model"]["top_k"],
                    min_p=config_data["model_configs"]["model"]["min_p"],
                )
            }
            return Config(
                model_configs=model_configs,
                llama_binary_path=config_data.get("llama_binary_path", "llama-server"),
                mmproj_path=config_data.get("mmproj_path", ""),
                log_level=config_data.get("log_level", "INFO"),
                server_port=config_data.get("server_port", 8090),
                server_startup_timeout=config_data.get("server_startup_timeout", 60),
                python_execution_timeout=config_data.get("python_execution_timeout", 60),
                bash_execution_timeout=config_data.get("bash_execution_timeout", 60),
                autonomous_operation_timeout=config_data.get("autonomous_operation_timeout", 120),
                conversation_log_dir=config_data.get("conversation_log_dir", "instance/conversations"),
                walbert_port=config_data.get("walbert_port", 8091),
                udp_port=config_data.get("udp_port", 9999),
                be_presbyterian=bool(config_data.get("be_presbyterian", True)),
                peer_communication_enabled=bool(config_data.get("peer_communication_enabled", False)),
                user_input_timeout=int(config_data.get("user_input_timeout", 60)),
                database_path=config_data.get("database_path", "instance/walbert.db"),
                # AI-Builder patterns
                max_context_tokens=int(config_data.get("max_context_tokens", 0)),
                max_output_tokens=int(config_data.get("max_output_tokens", 0)),
                max_tool_result_length=int(config_data.get("max_tool_result_length", 10000)),
                custom_endpoint_url=config_data.get("custom_endpoint_url", ""),
                custom_api_key=config_data.get("custom_api_key", ""),
                custom_model_name=config_data.get("custom_model_name", ""),
                custom_verify_ssl=config_data.get("custom_verify_ssl", True),
                timeout=int(config_data.get("timeout", 300)),
            )
    except FileNotFoundError:
        logger.error("instance/config.json not found")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Error loading config: {e}")
        sys.exit(1)


class WalbertAgent:
    """Walbert bare-seed agent.

    Core loop: LLM call → parse tool calls → execute → append results → repeat
    until task_completed, max_steps, or no tool calls.
    """

    DEFAULT_USER_CONTROL_TIMEOUT = 300
    MODEL_RESTART_DELAY = 5
    AUTONOMOUS_LOOP_DELAY = 10

    @property
    def enabled_tool_names(self):
        """Return names of tools that are currently enabled.

        Includes built-in tools from tool_states plus any custom tools
        from the registry that aren't yet tracked (they default to ON).
        """
        names = [name for name, on in self.tool_states.items() if on]
        # Custom tools not yet in tool_states default to enabled
        if hasattr(self, 'tools') and self.tools:
            for name in self.tools._tools:
                if name not in self.tool_states:
                    names.append(name)
        return names

    def sync_tool_states(self):
        """Sync tool_states with the registry — add any new custom tools."""
        if not hasattr(self, 'tools') or not self.tools:
            return
        for name in self.tools._tools:
            if name not in self.tool_states:
                self.tool_states[name] = True  # custom tools default ON

    def __init__(self, config, model_manager=None, input_queue=None):
        self.config = config
        self.model_manager = model_manager
        self.state = AgentState(config)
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
            "task_completed": True,
            "respond_to_user": True,
            "request_user_input": True,
            "db_query": True,
            "shell_run": False,
            "shell_script": False,
            "python_execute": False,
            "peer_send": False,
            "create_tool": False,
            "list_tools": False,
            "get_tool": False,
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

        os.makedirs(self.config.conversation_log_dir, exist_ok=True)

        self.logger = logging.getLogger("walbert.agent")
        self.logger.setLevel(
            getattr(logging, config.log_level.upper(), logging.INFO)
        )

        # Tool system
        self.tool_parser = None  # using module-level parse()
        self.tools = ToolRegistry()
        self.tool_executor = None

    def _init_components(self):
        """Initialize components that depend on DB connection."""
        from walbert.database.manager import DatabaseManager

        if self.model_manager is None:
            self.model_manager = ModelManager(self.config)
        self.db = DatabaseManager(self.config.database_path)
        self.state.db = self.db

        max_result_len = getattr(self.config, "max_tool_result_length", 10000)
        self.tool_executor = ToolExecutor(self.tools, max_result_length=max_result_len)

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

        # Sync tool_states with registry (adds any custom tools, defaults to ON)
        self.sync_tool_states()

    def _init_ai_builder_patterns(self):
        """Initialize audit trail, LLM client."""
        if not hasattr(self, "session_dir") or not self.session_dir:
            return

        self.status_dir = self.session_dir

        # Audit directory for per-step JSON logs
        self.audit_dir = os.path.join(self.session_dir, "llm_audit")
        os.makedirs(self.audit_dir, exist_ok=True)

        # LLM client with retry, jitter, context trimming
        max_context = self.config.model_configs["model"].context_size
        max_output = self.config.model_configs["model"].output_tokens
        self.llm_client = LLMClient(
            max_context_tokens=max_context,
            max_output_tokens=max_output,
            max_tool_result_length=getattr(self.config, "max_tool_result_length", 10000),
            audit_dir=self.audit_dir,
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
                self._init_components()
                self._init_ai_builder_patterns()
                # DB already connected in _init_components()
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

    def _build_messages(self, user_input: str = None) -> List[Dict[str, str]]:
        """Build OpenAI-format message list from state and user input."""
        peers = self.comms.get_peer_list() if self.comms is not None else []
        prompt = self.state.get_prompt(
            max_tokens=self.config.model_configs["model"].context_size,
            user_input=user_input,
            peers=peers,
            tools_enabled=bool(self.enabled_tool_names),
            tool_definitions=self.tools.to_prompt_format(
                set(self.enabled_tool_names)
            )
            if self.enabled_tool_names
            else "",
        )
        return [
            {"role": "system", "content": prompt},
        ]

    def _generate_response(
        self, user_input: str, interrupt_event
    ) -> str:
        """Generate a response using the model, parse and execute tool calls.

        Multi-step agentic loop: LLM → parse → execute → repeat
        until task_completed, max_steps, or no tool calls.

        Each iteration builds a fresh prompt from state (persisted awareness
        blocks + recent tool results). No accumulated conversation history.
        """
        self.state.set_pending_peer_responses(self._pending_peer_responses)

        # Multi-step agentic loop settings
        try:
            max_steps = int(getattr(self.config, 'max_steps', 50))
        except (ValueError, TypeError):
            max_steps = 50
        runaway_threshold = 2000  # chars without a tool call → truncate
        loop_threshold = 5  # same response pattern → detect loop

        # Track for loop detection
        recent_responses = []
        step = 0
        total_tool_calls = 0
        final_summary = ""
        loop_detected = False

        while total_tool_calls < max_steps:
            # Check for interruption
            if interrupt_event and interrupt_event.is_set():
                interrupt_event.clear()
                return ""

            # Increment step counter
            with self._lock:
                self.step_counter += 1
                step = self.step_counter

            # Build a FRESH prompt each iteration from state.
            # Continuity comes from persisted awareness blocks in the system
            # prompt, not from accumulated conversation history.
            messages = self._build_messages(user_input)
            system_prompt = self.state.system_prompt

            # Call LLM with retry and audit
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

            # Log full prompt and response (audit trail)
            self._log_full_prompt_and_response(model_response, step)

            # Write step audit file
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

            # --- Runaway response guard ---
            has_tool_marker = ('[TOOL_START]' in model_response or
                               '[TOOL:' in model_response)
            if not has_tool_marker and len(model_response) > runaway_threshold:
                self.logger.warning(
                    f"Runaway response truncated at {runaway_threshold} chars "
                    f"with no tool call (step {step})."
                )
                model_response = model_response[:runaway_threshold]

            # --- Loop detection ---
            recent_responses.append(model_response[:200])
            if len(recent_responses) > loop_threshold:
                recent_responses.pop(0)
            if len(recent_responses) >= loop_threshold:
                first = recent_responses[0]
                if all(r == first for r in recent_responses[1:]):
                    loop_detected = True
                    self.logger.warning(
                        f"Loop detected at step {step}: LLM producing identical responses. "
                        f"Injecting format reminder."
                    )
                    messages.append({
                        "role": "user",
                        "content": (
                            f"ERROR: You are repeating the exact same tool call {loop_threshold} times. "
                            f"Your last command was: {first[:200]}\n\n"
                            f"DO NOT repeat that command. Do something DIFFERENT. "
                            f"Format:\n"
                            f"[TOOL:shell_run]\n"
                            f"command:ls -la /tmp/arduino_sketch\n"
                            f"[TOOL_END]\n"
                        ),
                    })
                    continue

            # Check for task_completed
            if 'task_completed' in model_response and '[TOOL:task_completed]' in model_response:
                final_summary = "Task completed"
                import re
                # Extract summary from summary: text format
                summary_match = re.search(r'summary:\s*(.*?)(?:\n|\Z)', model_response, re.DOTALL)
                if summary_match:
                    final_summary = summary_match.group(1).strip()
                messages.append({
                    "role": "user",
                    "content": f"[COMPLETION]\n{final_summary}",
                })
                break

            # Parse and execute tool calls (only if at least one tool is enabled)
            if self.enabled_tool_names:
                tool_blocks = parse_tool_calls(model_response)
                if tool_blocks:
                    for tc in tool_blocks:
                        total_tool_calls += 1
                        tool_name = tc["name"]
                        params = tc["params"]
                        # Skip tools that are explicitly disabled
                        if not self.tool_states.get(tool_name, True):
                            self.logger.info(
                                f"Skipping disabled tool: {tool_name}"
                            )
                            # Feed back to LLM so it learns not to use disabled tools
                            available = ", ".join(sorted(self.enabled_tool_names))
                            messages.append({
                                "role": "user",
                                "content": (
                                    f"Tool '{tool_name}' is DISABLED and was not executed. "
                                    f"Available tools: {available}. "
                                    f"Use only the available tools.\n"
                                    f"Format:\n"
                                    f"[TOOL:db_query]\n"
                                    f"sql:SELECT * FROM items\n"
                                    f"[TOOL_END]"
                                ),
                            })
                            continue
                        self.logger.info(
                            f"Executing tool: {tool_name} with params: {list(params.keys())}"
                        )
                        self._log_block_emitted(
                            f"tool:{tool_name}",
                            json.dumps({"params": params}, indent=2),
                        )
                        result = self.tool_executor.execute(tool_name, params)
                        result_text = result.get("content", "")
                        self._log_block_emitted(
                            f"tool_result:{tool_name}", json.dumps(result, indent=2)
                        )

                        if result.get("success"):
                            self.state.append_block(
                                f"tool:{tool_name}", result_text
                            )
                            self.state.append_block(
                                "tool_result",
                                f"Tool '{tool_name}' succeeded:\n{result_text[:2000]}",
                            )
                        else:
                            self.state.append_block(
                                f"tool_error:{tool_name}",
                                result.get("error", "Unknown error"),
                            )
                            self.state.append_block(
                                "tool_error",
                                f"Tool '{tool_name}' failed: {result.get('error', 'Unknown error')}",
                            )
                            # Inject failure feedback as a user message
                            messages.append({
                                "role": "user",
                                "content": (
                                    f"REMINDER: Tool '{tool_name}' failed: {result.get('error', 'Unknown error')}. "
                                    f"Fix your approach and try again.\n"
                                    f"Remember: use [TOOL:tool_name] with single-line params like `key:value`, then [TOOL_END]."
                                ),
                            })

                        # Print result
                        if self.print_raw or result.get("success"):
                            status = "OK" if result.get("success") else "FAIL"
                            self.write_output(
                                f"[Tool: {tool_name}] {status}: {result_text[:500]}",
                                f"tool_result:{tool_name}",
                            )

                        # If request_user_input signaled waiting (summary starts with [WAITING_FOR_INPUT])
                        if tool_name == "request_user_input" and result.get("success"):
                            summary = result.get("summary", "")
                            if summary.startswith("[WAITING_FOR_INPUT] "):
                                question = summary[len("[WAITING_FOR_INPUT] "):]
                                print(f"\n{question}")
                                self.waiting_for_user = True
                                # Consume this tool's result as the response
                                final_summary = model_response
                                break

                    # On success: next iteration rebuilds fresh from state.
                    # No assistant response appended to messages.
                    if self.waiting_for_user:
                        break
                else:
                    # No tool calls — just text
                    stripped = model_response.strip()
                    if stripped and not stripped.startswith('['):
                        self.logger.warning(
                            f"No tool calls in response (step {step}). "
                            f"Response preview: {model_response[:200]}"
                        )
                        messages.append({
                            "role": "user",
                            "content": (
                                "Your response did not include a tool call. You MUST use a tool call to take action.\n"
                                "Format:\n"
                                "[TOOL:shell_run]\n"
                                "command:arduino-cli compile --fqbn arduino:avr:uno .\n"
                                "[TOOL_END]\n"
                                "Do NOT output prose, markdown, or code blocks. Use ONLY the [TOOL:name] format above."
                            ),
                        })
            else:
                self.waiting_for_user = True
                return model_response

        if loop_detected:
            return "Loop detected. Please provide new instructions."

        self.waiting_for_user = True
        return model_response if 'model_response' in dir() else ""

    def _generate_autonomous(
        self, last_user_input: str, interrupt_event
    ) -> str:
        """Generate an autonomous instruction.

        Appends an autonomy prompt to the system prompt so the LLM knows
        to review its context and take action without further user direction.
        """
        self.state.set_pending_peer_responses(self._pending_peer_responses)

        # Build messages
        messages = self._build_messages(last_user_input)
        system_prompt = self.state.system_prompt

        # Append autonomous instruction
        messages[-1]["content"] += (
            "\n\nYou are operating autonomously. Review your current context and take action.\n"
        )

        # Multi-step settings
        try:
            max_steps = int(getattr(self.config, 'max_steps', 50))
        except (ValueError, TypeError):
            max_steps = 50
        runaway_threshold = 2000
        loop_threshold = 5

        recent_responses = []
        step = 0
        total_tool_calls = 0
        loop_detected = False

        while total_tool_calls < max_steps:
            if interrupt_event and interrupt_event.is_set():
                interrupt_event.clear()
                return "Continue monitoring and processing."

            with self._lock:
                self.step_counter += 1
                step = self.step_counter

            # Build a FRESH prompt each iteration from state.
            # Continuity comes from persisted awareness blocks in the system
            # prompt, not from accumulated conversation history.
            messages = self._build_messages(last_user_input)
            messages[-1]["content"] += (
                "\n\nYou are operating autonomously. Review your current context and take action.\n"
            )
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

            # Runaway guard
            has_tool_marker = ('[TOOL_START]' in model_response or
                               '[TOOL:' in model_response)
            if not has_tool_marker and len(model_response) > runaway_threshold:
                model_response = model_response[:runaway_threshold]

            # Loop detection
            recent_responses.append(model_response[:200])
            if len(recent_responses) > loop_threshold:
                recent_responses.pop(0)
            if len(recent_responses) >= loop_threshold:
                first = recent_responses[0]
                if all(r == first for r in recent_responses[1:]):
                    loop_detected = True
                    messages.append({
                        "role": "user",
                        "content": (
                            f"ERROR: You are repeating the exact same tool call {loop_threshold} times. "
                            f"DO NOT repeat that command. Do something DIFFERENT. "
                            f"Format:\n"
                            f"[TOOL:shell_run]\n"
                            f"command:ls -la /tmp/arduino_sketch\n"
                            f"[TOOL_END]\n"
                        ),
                    })
                    continue

            # Check for task_completed
            if 'task_completed' in model_response and '[TOOL:task_completed]' in model_response:
                final_summary = "Task completed"
                import re
                summary_match = re.search(r'summary:\s*(.*?)(?:\n|\Z)', model_response, re.DOTALL)
                if summary_match:
                    final_summary = summary_match.group(1).strip()
                messages.append({
                    "role": "user",
                    "content": f"[COMPLETION]\n{final_summary}",
                })
                break

            # Parse and execute tool calls (only if at least one tool is enabled)
            if self.enabled_tool_names:
                tool_blocks = parse_tool_calls(model_response)
                if tool_blocks:
                    for tc in tool_blocks:
                        total_tool_calls += 1
                        tool_name = tc["name"]
                        params = tc["params"]
                        # Skip tools that are explicitly disabled
                        if not self.tool_states.get(tool_name, True):
                            self.logger.info(
                                f"Skipping disabled tool: {tool_name}"
                            )
                            # Feed back to LLM so it learns not to use disabled tools
                            available = ", ".join(sorted(self.enabled_tool_names))
                            messages.append({
                                "role": "user",
                                "content": (
                                    f"Tool '{tool_name}' is DISABLED and was not executed. "
                                    f"Available tools: {available}. "
                                    f"Use only the available tools.\n"
                                    f"Format:\n"
                                    f"[TOOL:db_query]\n"
                                    f"sql:SELECT * FROM items\n"
                                    f"[TOOL_END]"
                                ),
                            })
                            continue
                        self.logger.info(
                            f"Autonomous tool: {tool_name} with params: {list(params.keys())}"
                        )
                        result = self.tool_executor.execute(tool_name, params)
                        result_text = result.get("content", "")
                        if result.get("success"):
                            self.state.append_block(
                                f"tool:{tool_name}", result_text
                            )
                            self.state.append_block(
                                "tool_result",
                                f"Tool '{tool_name}' succeeded:\n{result_text[:2000]}",
                            )
                            # Print result
                            if self.print_raw:
                                self.write_output(
                                    f"[Tool: {tool_name}] OK: {result_text[:500]}",
                                    f"tool_result:{tool_name}",
                                )
                        else:
                            self.state.append_block(
                                f"tool_error:{tool_name}",
                                result.get("error", "Unknown error"),
                            )
                            self.state.append_block(
                                "tool_error",
                                f"Tool '{tool_name}' failed: {result.get('error', 'Unknown error')}",
                            )
                            # Inject failure feedback as a user message
                            messages.append({
                                "role": "user",
                                "content": (
                                    f"REMINDER: Tool '{tool_name}' failed: {result.get('error', 'Unknown error')}. "
                                    f"Fix your approach and try again.\n"
                                    f"Remember: use [TOOL:tool_name] with single-line params like `key:value`, then [TOOL_END].\n"
                                    f"Do NOT output prose, markdown, or code blocks."
                                ),
                            })

                        # If request_user_input signaled waiting (summary starts with [WAITING_FOR_INPUT])
                        if tool_name == "request_user_input" and result.get("success"):
                            summary = result.get("summary", "")
                            if summary.startswith("[WAITING_FOR_INPUT] "):
                                question = summary[len("[WAITING_FOR_INPUT] "):]
                                print(f"\n{question}")
                                self.waiting_for_user = True
                                break
                        # Next iteration: fresh prompt from state, no accumulation
                else:
                    stripped = model_response.strip()
                    if stripped and not stripped.startswith('['):
                        messages.append({
                            "role": "user",
                            "content": (
                                "Your response did not include a tool call. You MUST use a tool call.\n"
                                "Format:\n"
                                "[TOOL:shell_run]\n"
                                "command:ls -la\n"
                                "[TOOL_END]\n"
                                "Do NOT output prose, markdown, or code blocks."
                            ),
                        })
            else:
                self.waiting_for_user = False
                return "Continue monitoring and processing."

        if loop_detected:
            return "Continue monitoring and processing."

        self.waiting_for_user = False
        return "Continue monitoring and processing."

    def _execute_tool_blocks(self, tool_calls: List[Dict[str, Any]]):
        """Execute tool calls from the tool parser."""
        if not tool_calls:
            return

        for tc in tool_calls:
            tool_name = tc["name"]
            params = tc["params"]
            self.logger.info(
                f"Executing tool: {tool_name} with params: {list(params.keys())}"
            )

            self._log_block_emitted(
                f"tool:{tool_name}",
                json.dumps({"params": params}, indent=2),
            )

            result = self.tool_executor.execute(tool_name, params)
            result_text = result.get("content", "")
            self._log_block_emitted(
                f"tool_result:{tool_name}", json.dumps(result, indent=2)
            )

            if result.get("success"):
                self.state.append_block(
                    f"tool:{tool_name}", result_text
                )
                self.state.append_block(
                    "tool_result",
                    f"Tool '{tool_name}' succeeded:\n{result_text[:2000]}",
                )
            else:
                self.state.append_block(
                    f"tool_error:{tool_name}",
                    result.get("error", "Unknown error"),
                )
                self.state.append_block(
                    "tool_error",
                    f"Tool '{tool_name}' failed: {result.get('error', 'Unknown error')}",
                )

            if self.print_raw or result.get("success"):
                status = "OK" if result.get("success") else "FAIL"
                self.write_output(
                    f"[Tool: {tool_name}] {status}: {result_text[:500]}",
                    f"tool_result:{tool_name}",
                )

    def _log_block_emitted(self, block_type: str, content: str):
        """Log an emitted block."""
        try:
            log_dir = os.path.join("instance", "block_logs", "emitted")
            os.makedirs(log_dir, exist_ok=True)
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            safe_type = block_type.replace("/", "_").replace(" ", "_")
            file_path = os.path.join(log_dir, f"{timestamp}_{safe_type}.txt")
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(f"Type: {block_type}\nContent:\n{content}")
        except Exception as e:
            self.logger.error(f"Failed to log emitted block: {e}")

    def _log_full_prompt_and_response(self, response: str, step: int):
        """Log full prompt and response to the session directory."""
        if not hasattr(self, "session_dir") or not self.session_dir:
            return
        try:
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            response_path = os.path.join(
                self.session_dir, f"{timestamp}_step{step}_response.txt"
            )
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

    def run(self, input_queue, interrupt_event=None, test_mode=False):
        """Main agent execution loop."""
        self.start_conversation()

        while not self.model_ready:
            time.sleep(0.1)

        last_user_input = None

        while True:
            try:
                # Non-blocking check for user input
                try:
                    items = input_queue.get_nowait()
                    msg_type = items[0]
                    msg = items[1] if len(items) > 1 else None
                except queue.Empty:
                    msg_type = None
                    msg = None

                if msg_type == "exit":
                    self.end_conversation()
                    return

                if msg_type == "user_input":
                    if msg == last_user_input:
                        print(f"\n\n\n>>>>> ", end="", flush=True)
                        continue
                    last_user_input = msg
                    self._log_block_received("user_input", msg)
                    self.state.append_block("user_input", msg)
                    self._generate_response(msg, interrupt_event)
                    print(f"\n\n\n>>>>> ", end="", flush=True)
                    continue

                if self.waiting_for_user:
                    # Block until user input arrives
                    msg_type, msg = input_queue.get()
                    self.waiting_for_user = False
                    if msg_type == "exit":
                        self.end_conversation()
                        return
                    if msg_type == "user_input":
                        if msg == last_user_input:
                            print(f"\n\n\n>>>>> ", end="", flush=True)
                            self.waiting_for_user = False
                            continue
                        last_user_input = msg
                        self.state.append_block("user_input", msg)
                        self._generate_response(msg, interrupt_event)
                        print(f"\n\n\n>>>>> ", end="", flush=True)
                else:
                    # Autonomous mode
                    if self.comms is not None:
                        pending_msgs = self.comms.get_pending_messages()
                        for msg in pending_msgs:
                            self.state.append_block(
                                "peer_message_received", json.dumps(msg)
                            )
                            self.logger.info(
                                f"Processed peer message from {msg['peer_ip']}"
                            )
                            if msg["peer_ip"] in self._pending_peer_responses:
                                self._pending_peer_responses.remove(
                                    msg["peer_ip"]
                                )

                    if not test_mode and last_user_input is not None:
                        self._generate_autonomous(
                            last_user_input, interrupt_event
                        )
                        time.sleep(self.AUTONOMOUS_LOOP_DELAY)
                    else:
                        time.sleep(0.1)

            except KeyboardInterrupt:
                print(f"\nGoodbye!")
                self.end_conversation()
                break
            except Exception as e:
                self.logger.error(
                    f"Error in autonomous loop: {e}", exc_info=True
                )
                error_msg = f"""
Error Type: System Error
Error: {str(e)}
"""
                self.state.append_block("error", error_msg)

                if interrupt_event:
                    interrupt_event.set()
                    time.sleep(self.MODEL_RESTART_DELAY)
                    interrupt_event.clear()

    def _log_block_received(self, block_type: str, content: str):
        """Log a received block."""
        try:
            log_dir = os.path.join("instance", "block_logs", "received")
            os.makedirs(log_dir, exist_ok=True)
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            safe_type = block_type.replace("/", "_").replace(" ", "_")
            file_path = os.path.join(log_dir, f"{timestamp}_{safe_type}.txt")
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(f"Type: {block_type}\nContent:\n{content}")
        except Exception as e:
            self.logger.error(f"Failed to log received block: {e}")
