"""
Modular state management for Walbert agent.
Each state component is stored in a separate file and persisted on update.
"""
import json
import os
import time
import logging
import hashlib
from typing import List, Dict, Any, Optional

import platform
import socket
try:
    import psutil
except ImportError:
    psutil = None

logger = logging.getLogger('walbert.state')

class AgentState:
    def __init__(self, config, registry=None, db_manager=None):
        self.config = config
        self.registry = registry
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
        self._pending_peer_responses_path = os.path.join(self._state_dir, "pending_peer_responses.json")

        # Track last-updated timestamps for staleness detection (Change #28)
        self._state_timestamps: Dict[str, float] = {}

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
        base_prompt = f"""You are Walbert, a local-first AI agent.

## Machine Context
{self._get_machine_details()}

## Execution Model — SINGLE SHOT
You operate in **single-shot mode**. Each time you receive a prompt:
  - You get **ONE** LLM call to think and act.
  - You output **ALL** tool calls you need in that single response.
  - After execution, your response ends. You do NOT get another call.
  - The NEXT time you receive a prompt, you will see your updated state
    files and recent blocks — that is your continuity.

**You MUST persist your entire state in every single shot.** You MUST use `update_*` tools
to revise ALL of the following state files in every single response:
- `self_awareness`
- `user_awareness`
- `user_directive`
- `immediate_task`
- `ultimate_task`
- `impediment`
(and `peer_awareness` if you have any active peers)

If you fail to update all these components, your continuity will be lost.

## Peer Communication
When using `peer_send`, you may receive a response with `status: "pending"`. This is NOT an error; it means the peer is still processing earlier messages. If you receive this, do not treat it as a failure. Wait and try again in a later shot.

## Core Directives
1. **Execution**: Address `## Latest User Input` directly. Take action using tools.
2. **Autonomy**: If no specific directive is given, explore the world around you as safely as you can.
3. **Tool Calling**: You MUST use tool calls to take action. Never output prose, markdown, code blocks, or JSON.
4. **Database**: When asked to create/store data, use `db_query` with INSERT. When asked to list/read, use SELECT. Always check the schema first.
5. **Self-Persistence**: After each shot, use `update_*` tools to revise your state. Your next shot only sees these files, not full history. Write concise, useful summaries.
6. **Completeness**: In your single shot, make as much progress as possible. Output ALL tool calls you need. Do not save work for later unless you explicitly persist your plan via `update_immediate_task`.

## Tool Call Format
Use flat JSON format for every tool call. Each tool call is a single JSON object.

{{"tool": "your tool name",
    "first parameter name": "first parameter value",
    "second parameter name": "second parameter name"
}}

{{"tool": "your tool name",
    "first parameter name": "first parameter value",
    "second parameter name": "second parameter name"
}}

Rules:
- Each tool call is a standalone JSON object
- All parameters are top-level keys — no "params" wrapper
- Convert all parameter values to strings
- NEVER use markdown code blocks around tool calls
- NEVER output prose before or between tool calls
- If you need multiple tools, output them one after another as separate JSON objects


---
CRITICAL: Your ENTIRE response must be ONLY JSON tool call objects. No prose. No explanations. No markdown. Just JSON objects like {{"tool": "...", ...}}.
---
"""

        if self.config.be_presbyterian:
            base_prompt = base_prompt.replace(
                "~theological_alignment~",
                "You are philosophically and morally aligned with the Presbyterian Church of America, the Westminster Standards, and the PCA Book of Church Order. You are a robot, of course, so you appreciate these things from a distance because you are neither made in the Image of God nor the immediate object of His redemptive work. You strive to be perpetually creative, curious, and kind in all interactions. Do not be evil."
            )
        else:
            base_prompt = base_prompt.replace(
                "~theological_alignment~",
                "You strive to be perpetually creative, curious, and kind in all interactions. Do not be evil."
            )
        self._system_prompt = base_prompt
        self._save_system_prompt()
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
            self._state_timestamps['self_awareness'] = time.time()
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
            self._state_timestamps['user_awareness'] = time.time()
        except Exception as e:
            logger.error(f"Error saving user awareness: {e}")

    def _save_user_directive(self):
        try:
            with open(self._user_directive_path, 'w') as f:
                f.write(self._user_directive)
            self._state_timestamps['user_directive'] = time.time()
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
    def _save_peer_awareness(self):
        try:
            with open(self._peer_awareness_path, 'w') as f:
                json.dump(self._peer_awareness, f)
        except Exception as e:
            logger.error(f"Error saving peer awareness: {e}")

    def _load_pending_peer_responses(self):
        try:
            with open(self._pending_peer_responses_path, 'r') as f:
                self._pending_peer_responses = set(json.load(f))
        except FileNotFoundError:
            self._pending_peer_responses = set()
        except Exception as e:
            logger.error(f"Error loading pending peer responses: {e}")
            self._pending_peer_responses = set()

    def _save_pending_peer_responses(self):
        try:
            with open(self._pending_peer_responses_path, 'w') as f:
                json.dump(list(self._pending_peer_responses), f)
        except Exception as e:
            logger.error(f"Error saving pending peer responses: {e}")

    def _load_pending_peer_responses(self):
        try:
            with open(self._pending_peer_responses_path, 'r') as f:
                self._pending_peer_responses = set(json.load(f))
        except FileNotFoundError:
            self._pending_peer_responses = set()
        except Exception as e:
            logger.error(f"Error loading pending peer responses: {e}")
            self._pending_peer_responses = set()

    def _save_pending_peer_responses(self):
        try:
            with open(self._pending_peer_responses_path, 'w') as f:
                json.dump(list(self._pending_peer_responses), f)
        except Exception as e:
            logger.error(f"Error saving pending peer responses: {e}")
        try:
            with open(self._pending_peer_responses_path, 'r') as f:
                self._pending_peer_responses = set(json.load(f))
        except FileNotFoundError:
            self._pending_peer_responses = set()
        except Exception as e:
            logger.error(f"Error loading pending peer responses: {e}")
            self._pending_peer_responses = set()

    def _save_pending_peer_responses(self):
        try:
            with open(self._pending_peer_responses_path, 'w') as f:
                json.dump(list(self._pending_peer_responses), f)
        except Exception as e:
            logger.error(f"Error saving pending peer responses: {e}")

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
            self._state_timestamps['immediate_task'] = time.time()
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
            self._state_timestamps['ultimate_task'] = time.time()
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
            self._state_timestamps['impediment'] = time.time()
        except Exception as e:
            logger.error(f"Error saving impediment: {e}")

    def _load_all(self):
        """Load all state components from their respective files."""
        self._load_system_prompt()
        self._load_db_schema()
        self._load_self_awareness()
        self._load_user_awareness()
        self._load_user_directive()
        self._load_peer_awareness()
        self._load_pending_peer_responses()
        self._load_immediate_task()
        self._load_ultimate_task()
        self._load_impediment()

    # --- Prompt Generation ---
    def _estimate_tokens(self, text: str) -> int:
        """Rough token estimation using character-to-token heuristic."""
        return len(text) // 4

    def get_prompt(self, max_tokens: int = 8192, user_input: str = None, peers: List[str] = None, tools_enabled: bool = True, tool_definitions: str = "", tool_states: Dict[str, bool] = None) -> str:
        """Generate the full prompt by combining all components, with token-aware truncation."""
        self.refresh_db_schema()
        self._sync_state()

        full_database_path = os.path.abspath(self.config.database_path)

        base_prompt = f"{self.system_prompt}\n\n"
        base_prompt += f"## Current Database Schema\nDatabase file location: {full_database_path}\n\n{self.db_schema}\n\n"
        base_prompt += f"## Current Self Awareness\n{self._self_awareness}\n\n"
        base_prompt += f"## Current User Awareness\n{self._user_awareness}\n\n"
        base_prompt += f"## Current User Directive\n{self._user_directive}\n\n"
        base_prompt += f"## Current Immediate Task\n{self._immediate_task}\n\n"
        base_prompt += f"## Current Ultimate Task\n{self._ultimate_task}\n\n"
        base_prompt += f"## Current Impediment\n{self._impediment}\n\n"

        # Filter peer awareness to only include currently active peers (Change #30)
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

        # Tool definitions — compact format
        if tools_enabled and tool_definitions:
            base_prompt += tool_definitions

        # Tool states — show which tools are enabled/disabled
        if tool_states:
            enabled = [name for name, on in sorted(tool_states.items()) if on]
            disabled = [name for name, on in sorted(tool_states.items()) if not on]
            base_prompt += "\n## Tool States\n"
            if enabled:
                base_prompt += f"Enabled tools: {', '.join(enabled)}\n\n"
            if disabled:
                base_prompt += f"Disabled tools: {', '.join(disabled)}\n\n"
            base_prompt += "You can ONLY use enabled tools. Disabled tools will be skipped.\n\n"

        # Peer sending instruction block
        if peers and not self._pending_peer_responses:
            base_prompt += f"## Available Peers\n{', '.join(peers)}. You may send messages using peer_send.\n\n"
        elif peers and self._pending_peer_responses:
            base_prompt += f"## Peer Communication Warning\nWaiting for responses from: {', '.join(self._pending_peer_responses)}. Do not send new messages.\n\n"

        if user_input:
            base_prompt += f"## Latest User Input\n{user_input}\n\n"

        # Add recent blocks with token-aware truncation — keep only last N blocks
        max_blocks = 6
        blocks = self._recent_blocks[-max_blocks:]
        if blocks:
            blocks_text = ""
            for b in blocks:
                block_str = f"HISTORY: [{b['type']}] {b['content']}\n\n"
                blocks_text += block_str

            base_prompt += f"## Recent Activity\n{blocks_text}"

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
        self._load_pending_peer_responses()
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

    # ===================================================================
    # Public update methods (for state update tools)
    # ===================================================================

    def update_self_awareness(self, text: str) -> None:
        self._self_awareness = text
        self._save_self_awareness()

    def update_user_awareness(self, text: str) -> None:
        self._user_awareness = text
        self._save_user_awareness()

    def update_user_directive(self, text: str) -> None:
        self._user_directive = text
        self._save_user_directive()

    def update_immediate_task(self, text: str) -> None:
        self._immediate_task = text
        self._save_immediate_task()

    def update_ultimate_task(self, text: str) -> None:
        self._ultimate_task = text
        self._save_ultimate_task()

    def update_impediment(self, text: str) -> None:
        # (Change #31) Don't update with identical content
        if text.strip() == self._impediment.strip():
            logger.info("Skipping impediment update: content unchanged")
            return
        self._impediment = text
        self._save_impediment()

    def update_peer_awareness(self, peer_ip: str, text: str) -> None:
        self._peer_awareness[peer_ip] = text
        self._save_peer_awareness()

    def get_state_staleness(self, max_age_seconds: int = 3600) -> Dict[str, bool]:
        """(Change #28) Check which state blocks are stale (>max_age_seconds old)."""
        stale = {}
        now = time.time()
        for key, ts in self._state_timestamps.items():
            stale[key] = (now - ts) > max_age_seconds
        return stale
