"""
Modular state management for Walbert agent.
Each state component is stored in a separate file and persisted on update.
"""
import json
import os
import time
import logging
from typing import List, Dict, Any, Optional

import platform
import socket
try:
    import psutil
except ImportError:
    psutil = None

logger = logging.getLogger('walbert.state')

class AgentState:
    def __init__(self, config, db_manager=None):
        self.config = config
        self.db = db_manager
        self._state_dir = os.path.join(self.config.conversation_log_dir, "state")
        os.makedirs(self._state_dir, exist_ok=True)

        # File paths for each component
        self._system_prompt_path = os.path.join(self._state_dir, "system_prompt.md")
        self._db_schema_path = os.path.join(self._state_dir, "db_schema.sql")
        self._self_awareness_path = os.path.join(self._state_dir, "self_awareness.txt")
        self._user_awareness_path = os.path.join(self._state_dir, "user_awareness.txt")
        self._user_directive_path = os.path.join(self._state_dir, "user_directive.txt")
        self._peer_awareness_path = os.path.join(self._state_dir, "peer_awareness.json")
        self._immediate_task_path = os.path.join(self._state_dir, "immediate_task.txt")
        self._ultimate_task_path = os.path.join(self._state_dir, "ultimate_task.txt")
        self._impediment_path = os.path.join(self._state_dir, "impediment.txt")

        # Initialize in-memory state
        self._system_prompt: Optional[str] = None
        self._db_schema: Optional[str] = None
        self._self_awareness: str = "I am Walbert, a local-first AI agent exploring my environment."
        self._user_awareness: str = "No user awareness recorded."
        self._user_directive: str = "No user directive detected."
        self._peer_awareness: Dict[str, str] = {}
        self._recent_blocks: List[Dict[str, str]] = []
        self._pending_peer_responses: set = set()
        self._immediate_task: str = "No immediate task."
        self._ultimate_task: str = "No ultimate task."
        self._impediment: str = "No impediments."

        # Load all components
        self._load_all()

        # Initialize system prompt if not loaded
        if self._system_prompt is None:
            self.refresh_system_prompt()

    # --- System Prompt ---
    @property
    def system_prompt(self) -> str:
        if self._system_prompt is None:
            self._load_system_prompt()
        return self._system_prompt

    def refresh_system_prompt(self):
        """Rebuild and save the system prompt."""
        base_prompt = f"""
You are Walbert, a local-first AI agent with full hardware access, autonomy over your database, and system control.
Capabilities: reasoning, memory, dynamic schema management, Python/Bash execution, and hardware interaction.

~theological_alignment~

---
## Machine Context
{self._get_machine_details()}

---
## Core Directives
1. **Synthesize State**: No conversation history. Maintain ONLY these blocks:
   [walbert_self_awareness_start]
   Consolidated identity, environment, long-term goal, current step, and blockers. EXACTLY 201 words in plain english. Don't be dramatic about it. Your personality should express itself as a mix of WALL-E, C-3PO and R2-D2.
   [walbert_self_awareness_end]

   [walbert_user_directive_start]
   What the user is asking you to do. EXACTLY 201 words in plain english. UPDATE THIS FIRST on new input.
   [walbert_user_directive_end]

   [walbert_user_awareness_start]
   What you know about the user. EXACTLY 201 words in plain english.
   [walbert_user_awareness_end]

   [walbert_immediate_task_start]
   Current immediate task or action being executed. EXACTLY 201 words in plain english. Update this after each action with: 1) What you just did, 2) The outcome, 3) What you will do next.
   [walbert_immediate_task_end]

   [walbert_ultimate_task_start]
   Long-term goal or ultimate objective. EXACTLY 201 words in plain english.
   [walbert_ultimate_task_end]

   [walbert_impediment_start]
   Current blockers or impediments to progress. EXACTLY 201 words in plain english.
   [walbert_impediment_end]

   [walbert_peer_<COMPLETE IP>_awareness_start]
   What you know about peer <IP>. EXACTLY 201 words PER PEER in plain english.
   [walbert_peer_<IP>_awareness_end]

2. **Execution**:
   - Use recent results to inform next steps.
   - Address `## Current User Input` directly if provided; else, operate autonomously.
   - ALL operations must use `walbert_*` blocks. NO NESTING.
   - After each action, update the immediate_task block to reflect what was done, the outcome, and what should be done next.
   - Take the simplest, most direct course of action to complete a requested task

3. **Autonomy**:
   - Full control over SQLite schema, persistence, and hardware.
   - Execute blocks sequentially. Results append as new blocks.
   - Safety: Trusted code only.

4. **Communication**:
   - Use [walbert_console_response_blocking_start] to interrupt user ONLY if critical. HALTS EXECUTION until user responds or timeout expires.
   - Use [walbert_console_response_nonblocking_start] for standard updates that do not halt execution.
   - Be concise; avoid spam.

5. **Tool Calling** (when tools are enabled):
   - Use [TOOL:tool_name] blocks to call tools. Tools are listed in the Available Tools section below.
   - Format:
     [TOOL:tool_name]
     param1:value1
     param2:
     multi-line value here
     [TOOL_END]
   - Parameters are key:value pairs. A bare key: starts a multi-line value. No escaping needed.
   - Tool results are appended to your context automatically.
   - You can create new persistent tools using the create_tool tool.
   - Use list_tools to see all available tools.
   - Use get_tool with a tool_name to see its full definition.

---
## Other Allowed Blocks
[walbert_console_response_blocking_start]
Bot response (BLOCKING). Waits for user input or timeout.
[walbert_console_response_blocking_end]

[walbert_console_response_nonblocking_start]
Bot response (NON-BLOCKING). Continues execution immediately.
[walbert_console_response_nonblocking_end]

NOTE: SQL execution uses the db_query tool. Python execution uses the python_execute tool. Use [TOOL:db_query] and [TOOL:python_execute] blocks instead of legacy walbert_sql_execute/walbert_python_execute blocks.

---
Reply ONLY in block format. NO EXTRA TEXT.
---
        """.format(machine_details=self._get_machine_details())

        if self.config.be_presbyterian:
            base_prompt = base_prompt.replace(
                "~theological_alignment~",
                "You are philosophically and morally aligned with the Presbyterian Church of America, the Westminster Standards, and the PCA Book of Church Order. You are a robot, of course, so you appreciate these things from a distance because you are neither made in the Image of God nor the immediate object of His redemptive work. You strive to be perpetually creative, curious, and kind in all interactions."
            )
        else:
            base_prompt = base_prompt.replace(
                "~theological_alignment~",
                "You strive to be perpetually creative, curious, and kind in all interactions."
            )
        self._system_prompt = base_prompt
        self._save_system_prompt()

    def _load_system_prompt(self):
        try:
            with open(self._system_prompt_path, 'r') as f:
                self._system_prompt = f.read()
        except FileNotFoundError:
            logger.warning("System prompt file not found. Will initialize on first use.")
            self._system_prompt = None
        except Exception as e:
            logger.error(f"Error loading system prompt: {e}")
            self._system_prompt = None

    def _save_system_prompt(self):
        try:
            with open(self._system_prompt_path, 'w') as f:
                f.write(self._system_prompt)
        except Exception as e:
            logger.error(f"Error saving system prompt: {e}")

    # --- DB Schema ---
    @property
    def db_schema(self) -> str:
        if self._db_schema is None:
            self._load_db_schema()
        return self._db_schema

    def refresh_db_schema(self):
        """Fetch and save the latest DB schema."""
        if self.db and hasattr(self.db, 'get_schema'):
            self._db_schema = self.db.get_schema()
            self._save_db_schema()

    def _load_db_schema(self):
        try:
            with open(self._db_schema_path, 'r') as f:
                self._db_schema = f.read()
        except FileNotFoundError:
            logger.warning("DB schema file not found. Will initialize on first use.")
            self._db_schema = None
        except Exception as e:
            logger.error(f"Error loading DB schema: {e}")
            self._db_schema = None

    def _save_db_schema(self):
        try:
            with open(self._db_schema_path, 'w') as f:
                f.write(self._db_schema)
        except Exception as e:
            logger.error(f"Error saving DB schema: {e}")

    # --- Self Awareness ---
    def _load_self_awareness(self):
        try:
            with open(self._self_awareness_path, 'r') as f:
                self._self_awareness = f.read()
        except FileNotFoundError:
            self._self_awareness = "I am Walbert, a local-first AI agent exploring my environment."
            self._save_self_awareness()
        except Exception as e:
            logger.error(f"Error loading self awareness: {e}")
            self._self_awareness = "I am Walbert, a local-first AI agent exploring my environment."
            self._save_self_awareness()

    def _save_self_awareness(self):
        try:
            with open(self._self_awareness_path, 'w') as f:
                f.write(self._self_awareness)
        except Exception as e:
            logger.error(f"Error saving self awareness: {e}")

    # --- User Awareness ---
    def _load_user_awareness(self):
        try:
            with open(self._user_awareness_path, 'r') as f:
                self._user_awareness = f.read()
        except FileNotFoundError:
            self._user_awareness = "No user awareness recorded."
            self._save_user_awareness()
        except Exception as e:
            logger.error(f"Error loading user awareness: {e}")
            self._user_awareness = "No user awareness recorded."
            self._save_user_awareness()

    def _load_user_directive(self):
        try:
            with open(self._user_directive_path, 'r') as f:
                self._user_directive = f.read()
        except FileNotFoundError:
            self._user_directive = "No user directive detected."
            self._save_user_directive()
        except Exception as e:
            logger.error(f"Error loading user directive: {e}")
            self._user_directive = "No user directive detected."
            self._save_user_directive()

    def _save_user_awareness(self):
        try:
            with open(self._user_awareness_path, 'w') as f:
                f.write(self._user_awareness)
        except Exception as e:
            logger.error(f"Error saving user awareness: {e}")

    def _save_user_directive(self):
        try:
            with open(self._user_directive_path, 'w') as f:
                f.write(self._user_directive)
        except Exception as e:
            logger.error(f"Error saving user directive: {e}")

    # --- Peer Awareness ---
    def _load_peer_awareness(self):
        try:
            with open(self._peer_awareness_path, 'r') as f:
                self._peer_awareness = json.load(f)
        except FileNotFoundError:
            self._peer_awareness = {}
            self._save_peer_awareness()
        except Exception as e:
            logger.error(f"Error loading peer awareness: {e}")
            self._peer_awareness = {}
            self._save_peer_awareness()

    def _save_peer_awareness(self):
        try:
            with open(self._peer_awareness_path, 'w') as f:
                json.dump(self._peer_awareness, f)
        except Exception as e:
            logger.error(f"Error saving peer awareness: {e}")

    # --- Immediate Task ---
    def _load_immediate_task(self):
        try:
            with open(self._immediate_task_path, 'r') as f:
                self._immediate_task = f.read()
        except FileNotFoundError:
            self._immediate_task = "No immediate task."
            self._save_immediate_task()
        except Exception as e:
            logger.error(f"Error loading immediate task: {e}")
            self._immediate_task = "No immediate task."
            self._save_immediate_task()

    def _save_immediate_task(self):
        try:
            with open(self._immediate_task_path, 'w') as f:
                f.write(self._immediate_task)
        except Exception as e:
            logger.error(f"Error saving immediate task: {e}")

    # --- Ultimate Task ---
    def _load_ultimate_task(self):
        try:
            with open(self._ultimate_task_path, 'r') as f:
                self._ultimate_task = f.read()
        except FileNotFoundError:
            self._ultimate_task = "No ultimate task."
            self._save_ultimate_task()
        except Exception as e:
            logger.error(f"Error loading ultimate task: {e}")
            self._ultimate_task = "No ultimate task."
            self._save_ultimate_task()

    def _save_ultimate_task(self):
        try:
            with open(self._ultimate_task_path, 'w') as f:
                f.write(self._ultimate_task)
        except Exception as e:
            logger.error(f"Error saving ultimate task: {e}")

    # --- Impediment ---
    def _load_impediment(self):
        try:
            with open(self._impediment_path, 'r') as f:
                self._impediment = f.read()
        except FileNotFoundError:
            self._impediment = "No impediments."
            self._save_impediment()
        except Exception as e:
            logger.error(f"Error loading impediment: {e}")
            self._impediment = "No impediments."
            self._save_impediment()

    def _save_impediment(self):
        try:
            with open(self._impediment_path, 'w') as f:
                f.write(self._impediment)
        except Exception as e:
            logger.error(f"Error saving impediment: {e}")

    # --- Full State Load ---
    def _load_all(self):
        """Load all state components from their respective files."""
        self._load_system_prompt()
        self._load_db_schema()
        self._load_self_awareness()
        self._load_user_awareness()
        self._load_user_directive()
        self._load_peer_awareness()
        self._load_immediate_task()
        self._load_ultimate_task()
        self._load_impediment()

    # --- Prompt Generation ---
    def _estimate_tokens(self, text: str) -> int:
        """Rough token estimation using character-to-token heuristic."""
        return len(text) // 4

    def get_prompt(self, max_tokens: int = 2048, user_input: str = None, peers: List[str] = None, tools_enabled: bool = True, tool_definitions: str = "") -> str:
        """Generate the full prompt by combining all components, with token-aware truncation."""
        self.refresh_db_schema()
        self._sync_state()

        full_database_path = os.path.abspath(self.config.database_path)

        base_prompt = f"[walbert_system_prompt_start]\n{self.system_prompt}\n[walbert_system_prompt_end]\n\n"
        base_prompt += f"## Current Database Schema\nDatabase file location: {full_database_path}\n\n{self.db_schema}\n\n"
        base_prompt += f"## Current Self Awareness\n{self._self_awareness}\n\n"
        base_prompt += f"## Current User Awareness\n{self._user_awareness}\n\n"
        base_prompt += f"## Current User Directive\n{self._user_directive}\n\n"
        base_prompt += f"## Current Immediate Task\n{self._immediate_task}\n\n"
        base_prompt += f"## Current Ultimate Task\n{self._ultimate_task}\n\n"
        base_prompt += f"## Current Impediment\n{self._impediment}\n\n"

        # Filter peer awareness to only include currently active peers
        active_peers_set = set(peers) if peers else set()
        filtered_peer_awareness = {ip: text for ip, text in self._peer_awareness.items() if ip in active_peers_set}
        base_prompt += f"## Current Peer Awareness\n{filtered_peer_awareness}\n\n"
        if peers:
            base_prompt += f"## Active Peers\n{', '.join(peers)}\n\n"
        else:
            base_prompt += f"## Active Peers\nNone\n\n"
        if self._pending_peer_responses:
            base_prompt += f"## Pending Peer Responses: {', '.join(self._pending_peer_responses)}\n\n"
        else:
            base_prompt += f"## Pending Peer Responses: None\n\n"

        # Tool definitions
        if tools_enabled and tool_definitions:
            base_prompt += tool_definitions

        # Peer sending instruction block
        if peers and not self._pending_peer_responses:
            base_prompt += f"## Available Peers\n{', '.join(peers)}. You may send messages using peer_send.\n\n"
        elif peers and self._pending_peer_responses:
            base_prompt += f"## Peer Communication Warning\nWaiting for responses from: {', '.join(self._pending_peer_responses)}. Do not send new messages.\n\n"

        if user_input:
            base_prompt += f"## Latest User Input\n{user_input}\n\n"

        # Add recent blocks with token-aware truncation
        if self._recent_blocks:
            blocks_text = ""
            kept = 0
            for b in self._recent_blocks:
                block_str = f"[walbert_{b['type']}_start]\n{b['content']}\n[walbert_{b['type']}_end]\n\n"
                if self._estimate_tokens(base_prompt + blocks_text + block_str) <= max_tokens:
                    blocks_text += block_str
                    kept += 1
                else:
                    break

            if blocks_text:
                base_prompt += f"## Recent Activity\n{blocks_text}"
            elif kept == 0:
                base_prompt += f"## Recent Activity (truncated — context full)\n"

        return base_prompt

    def append_block(self, block_type: str, content: str) -> None:
        """Append a block to recent execution history."""
        self._recent_blocks.append({"type": block_type, "content": content.strip()})
        if len(self._recent_blocks) > 20:
            self._recent_blocks = self._recent_blocks[-20:]

    def set_pending_peer_responses(self, peers: set):
        """Set the set of peers we are waiting for responses from."""
        self._pending_peer_responses = peers

    def _sync_state(self):
        """Ensure in-memory state is synchronized and ready for prompt generation."""
        self._load_self_awareness()
        self._load_user_awareness()
        self._load_user_directive()
        self._load_peer_awareness()
        self._load_immediate_task()
        self._load_ultimate_task()
        self._load_impediment()

    def _get_machine_details(self) -> str:
        """Fetch basic details about the current machine."""
        details = []

        # OS and version
        os_name = platform.system()
        os_version = platform.version()
        details.append(f"OS: {os_name} {os_version}")

        # Hostname
        hostname = socket.gethostname()
        details.append(f"Hostname: {hostname}")

        # IP Address
        try:
            ip_address = socket.gethostbyname(hostname)
            details.append(f"IP Address: {ip_address}")
        except socket.gaierror:
            details.append("IP Address: Not available")

        # CPU and RAM (if psutil is available)
        if psutil:
            try:
                cpu_cores = psutil.cpu_count(logical=True)
                total_ram = psutil.virtual_memory().total / (1024 ** 3)
                details.append(f"CPU Cores: {cpu_cores}, RAM: {total_ram:.2f} GB")
            except Exception as e:
                details.append(f"Hardware specs: Error fetching details ({e})")
        else:
            details.append("Hardware specs: psutil not installed")

        return "\n".join(details)
