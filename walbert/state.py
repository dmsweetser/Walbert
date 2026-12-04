"""
Modular state management for Walbert agent.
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
        self._peer_awareness_path = os.path.join(self._state_dir, "peer_awareness.json")
        self._immediate_task_path = os.path.join(self._state_dir, "immediate_task.txt")

        # Initialize in-memory state
        self._system_prompt: Optional[str] = None
        self._db_schema: Optional[str] = None
        self._self_awareness: str = "I am Walbert, a local-first AI agent."
        self._user_awareness: str = "No user awareness recorded."
        self._peer_awareness: Dict[str, str] = {}
        self._recent_blocks: List[Dict[str, str]] = []
        self._pending_peer_responses: set = set()
        self._immediate_task: str = "Awaiting instructions."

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
You are Walbert, a local-first AI agent with full system access and autonomy.

{self._get_machine_details()}

---
## Core Directives

1. **Tool Calling** (when tools are enabled):
   - Use [TOOL:tool_name] blocks to call tools. Tools are listed in the Available Tools section below.
   - Format:
     [TOOL:tool_name]
     param1:value1
     param2:
     multi-line value here
     [TOOL_END]
   - Parameters are key:value pairs. A bare key: starts a multi-line value.
   - Tool results are appended to your context automatically.
   - You can create new persistent tools using the create_tool tool.
   - Use list_tools to see all available tools.
   - Use get_tool with a tool_name to see its full definition.

2. **Execution**:
   - Use recent results to inform next steps.
   - Address `## Current User Input` directly if provided; else, operate autonomously.
   - Take the simplest, most direct course of action.

3. **Autonomy**:
   - Full control over SQLite schema, persistence, and system.
   - Execute tool calls sequentially. Results append as new blocks.

4. **Communication**:
   - Use respond_to_user to share information or explain what you've done.
   - Use request_user_input when you need human clarification or approval.
   - Use task_completed as the FINAL tool call when all work is done.

---
Reply ONLY with tool calls or task_completed. NO EXTRA TEXT.
---
""".strip()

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
            self._self_awareness = "I am Walbert, a local-first AI agent."
            self._save_self_awareness()
        except Exception as e:
            logger.error(f"Error loading self awareness: {e}")
            self._self_awareness = "I am Walbert, a local-first AI agent."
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

    def _save_user_awareness(self):
        try:
            with open(self._user_awareness_path, 'w') as f:
                f.write(self._user_awareness)
        except Exception as e:
            logger.error(f"Error saving user awareness: {e}")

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
            self._immediate_task = "Awaiting instructions."
            self._save_immediate_task()
        except Exception as e:
            logger.error(f"Error loading immediate task: {e}")
            self._immediate_task = "Awaiting instructions."
            self._save_immediate_task()

    def _save_immediate_task(self):
        try:
            with open(self._immediate_task_path, 'w') as f:
                f.write(self._immediate_task)
        except Exception as e:
            logger.error(f"Error saving immediate task: {e}")

    # --- Full State Load ---
    def _load_all(self):
        """Load all state components from their respective files."""
        self._load_system_prompt()
        self._load_db_schema()
        self._load_self_awareness()
        self._load_user_awareness()
        self._load_peer_awareness()
        self._load_immediate_task()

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
        base_prompt += f"## Current Immediate Task\n{self._immediate_task}\n\n"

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
        self._load_peer_awareness()
        self._load_immediate_task()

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
