# Walbert — Local-First Autonomous AI Agent

Walbert is a **local-first AI agent** that explores, reasons, and acts autonomously on your machine. It runs entirely offline using local LLMs via [llama.cpp](https://github.com/ggml-org/llama.cpp), with a minimal, composable architecture built for long-running, self-directed work.

## Architecture at a Glance

```
┌─────────────────────────────────────────────────────────────┐
│                        main.py (CLI)                        │
│  >>> prompt  →  input.txt  →  input_queue  →  autonomous   │
│  console commands (tools, peer, log, exit)                 │
└──────────────────────┬──────────────────────────────────────┘
                       │
┌──────────────────────▼──────────────────────────────────────┐
│                    agent.py (Core Loop)                     │
│                                                             │
│  _generate_response(user_input)   ← user-directed mode      │
│  _generate_autonomous(hint)       ← autonomous exploration  │
│                                                             │
│  ┌───────────────────────────────────────────────────────┐  │
│  │  while step < max_steps_per_call:                     │  │
│  │    messages = self._build_messages(user_input)  ← FRESH│  │
│  │    llm_result = llm_client.call(messages)             │  │
│  │    tool_calls = parser.parse(llm_result)              │  │
│  │    results = executor.execute_all(tool_calls)         │  │
│  │    state.append_blocks(results)                       │  │
│  │    if is_done(result): auto_revise_state(); break     │  │
│  └───────────────────────────────────────────────────────┘  │
└──┬──────────────────────────────┬────────────────────────────┘
   │                              │
┌──▼──────────┐          ┌───────▼──────────┐
│ state.py    │          │ llm_client.py    │
│ system_prompt│         │ scoring trimmer  │
│ awareness    │         │ stop params      │
│ recent_blocks│         │ audit files      │
│ (max 6)      │         │ reasoning fallback│
└─────────────┘         └──────────────────┘
         │
┌────────▼──────────────────────────────────┐
│       tools/ (26 built-in tools)          │
│  shell_run  |  python_execute  |  read_file│
│  write_file |  edit_file     |  grep_code  │
│  search_files| list_directory| db_query   │
│  respond_to_user| task_completed | peer_send│
│  update_self_awareness| update_user_awareness│
│  update_user_directive| update_immediate_task│
│  update_ultimate_task| update_impediment  │
│  update_peer_awareness| create_tool      │
│  list_tools | get_tool | request_user_input│
│  read_full_file | delete_file | shell_script│
└───────────────────────────────────────────┘
```

## Core Design Principles

### Fresh-Prompt Loop — No Context Bloat

Walbert **rebuilds the entire message list from scratch on every iteration**. It never appends the LLM's previous response back into the prompt. Continuity comes from **state blocks** (self-awareness, task, impediment, recent activity) persisted to disk and loaded into the system prompt each cycle.

```python
# Each iteration: fresh prompt, no accumulation
messages = self._build_messages(user_input)
```

Recent activity blocks are capped at **6 entries**, keeping the prompt bounded regardless of how long the agent runs.

### Flat JSON Tool Calling

All tool calls use a single, reliable format:

```json
{"tool": "shell_run", "command": "ls -la", "timeout": "60"}
```

- **No `params` wrapper** — all parameters are top-level keys
- **All values are strings** — integers and booleans are coerced
- **Optional `rationale`** — the model can explain its reasoning
- **Legacy formats rejected** — nested `{"tool": "x", "params": {...}}` format is explicitly rejected

The parser handles real newlines inside JSON strings by sanitizing them to `\n` before parsing, preventing common LLM output errors.

### Scoring-Based Context Trimming

When the conversation exceeds `max_context_tokens` (default 32,000), messages are deterministically trimmed by importance:

| Message Type | Score |
|---|---|
| System prompt | 100 (never trimmed) |
| User messages | 90 |
| Assistant messages | 80 |
| Task completed | 70 |
| File operations (edit/write) | 55 |
| Tool results (read, grep, list) | 20–40 (decays with age) |

Trimming activates at **50% of budget** and removes lowest-scoring messages first.

### Single-Shot Multi-Tool Batch Execution

The agent parses **all** tool calls from a single LLM response and executes them in one batch before the next LLM call. This is the single largest speedup — the model can plan a full chain of actions (read file → edit → run → verify) in one turn instead of one tool at a time.

### Autonomous Exploration

When no user input is given, Walbert enters **idle exploration mode**, calling itself "No specific directive. Explore and act autonomously." It continuously loops, acting on the accumulated state context, until a user provides input or the global step limit is reached.

### Global Safety Limits

| Limit | Default | Purpose |
|---|---|---|
| `max_steps_per_call` | 200 | Max tool calls per LLM cycle |
| `max_global_steps` | 500 | Total steps across all cycles |
| `max_wall_clock_minutes` | 30 | Absolute time limit |
| `max_context_tokens` | 32,000 | Context window budget |
| `max_tool_result_length` | 10,000 | Per-result truncation |
| Runaway threshold | 2,000 chars | Truncates prose responses |

### Loop Detection & Self-Correction

The agent tracks tool call hashes `(tool_name, params)` across iterations. When the same tool call repeats, a **reflection prompt** is injected, telling the model exactly what it's repeating and asking it to do something different.

## Quick Start

### Prerequisites

- **macOS**: Apple Silicon (arm64) or Intel (x86_64)
- **Linux**: x86_64 or aarch64
- **Android**: Termux (aarch64)
- **Windows**: x86_64 with Python 3.9+

### One-Line Install

```bash
# macOS (Apple Silicon)
./_install_macos.sh

# Linux
./_install_linux.sh

# Android (Termux)
./_install_android.sh

# Windows
_install_windows.bat
```

The installer downloads llama.cpp, the Gemma-4-E2B-it model (~2 GB), creates a Python virtual environment, and writes a default `config.json`.

### Run

```bash
source venv/bin/activate
python main.py
```

### Model Configuration

The default model is **Gemma-4-E2B-it** (Q4_K_M quant, ~2 GB). Edit `instance/config.json` to change:

```json
{
  "model_configs": {
    "model": {
      "model_path": "instance/models/Gemma-4-E2B-it/gemma-4-E2B-it-Q4_K_M.gguf",
      "context_size": 131072,
      "output_tokens": -1,
      "temperature": 1.0,
      "top_p": 0.95,
      "top_k": 64,
      "batch_size": 256,
      "ubatch_size": 256,
      "cache_type_k": "q4_0",
      "cache_type_v": "q4_0"
    }
  },
  "mmproj_path": "instance/models/Gemma-4-E2B-it/mmproj-F16.gguf"
}
```

To use a different model, point `model_path` and `mmproj_path` to your `.gguf` files and adjust `context_size` and sampling params as needed.

## Console Commands

| Command | Description |
|---|---|
| `tools` | List all 26 tools with ON/OFF state |
| `tool <name> on/off` | Enable or disable a specific tool |
| `peer on/off` | Enable/disable peer networking |
| `log on/off` | Show raw tool execution output |
| `help` | Show this message |
| `exit` / `quit` | Stop the agent |

## Tool Categories

### File Operations (8 tools)

| Tool | Description |
|---|---|
| `read_file` | Read file with size/line metadata (truncated at 10,000 chars) |
| `read_full_file` | Read file without truncation (use for small critical files) |
| `write_file` | Write file with atomic tmp→flush→replace pattern |
| `edit_file` | Targeted text replacement with exact matching |
| `delete_file` | Delete a file |
| `list_directory` | List directory contents with sizes |
| `grep_code` | Search file contents for regex pattern |
| `search_files` | Find files by name pattern |

### Execution (3 tools)

| Tool | Description |
|---|---|
| `shell_run` | Execute shell command (ON by default) |
| `shell_script` | Write and execute a script file |
| `python_execute` | Execute Python code in subprocess |

### State & Awareness (7 tools)

| Tool | Description |
|---|---|
| `update_self_awareness` | Update self-knowledge |
| `update_user_awareness` | Update knowledge about the user |
| `update_user_directive` | Update the user's current goal |
| `update_immediate_task` | Update next concrete action |
| `update_ultimate_task` | Update long-term mission |
| `update_impediment` | Update blocker/limitation |
| `update_peer_awareness` | Update knowledge about a peer |

### System & Communication (5 tools)

| Tool | Description |
|---|---|
| `task_completed` | Signal task completion (ends run) |
| `respond_to_user` | Communicate findings to the user |
| `request_user_input` | Request interactive user input |
| `peer_send` | Send message to peer Walbert instance |
| `create_tool` | Create new persistent tool |

### Utility (3 tools)

| Tool | Description |
|---|---|
| `db_query` | Execute SQL against Walbert's SQLite database |
| `list_tools` | List all available tools |
| `get_tool` | Get full definition of a tool |

## Project Structure

```
Walbert/
├── main.py                          # Entry point, CLI, autonomous loop
├── walbert/
│   ├── agent.py                     # Core agent loop (875 lines)
│   ├── config.py                    # Config + AutonomousConfig dataclasses
│   ├── state.py                     # State management, awareness blocks
│   ├── llm_client.py                # LLM calls, scoring context trimmer
│   ├── context_manager.py           # Token estimation, message scoring
│   ├── status_file.py               # Audit trail, status monitoring
│   ├── comms.py                     # Peer-to-peer TCP communication
│   ├── model_config.py              # Model configuration dataclass
│   ├── models/
│   │   ├── llama_server.py          # llama-server process manager
│   │   └── manager.py               # Model manager
│   ├── tools/
│   │   ├── base.py                  # BaseTool abstract class
│   │   ├── executor.py              # Tool execution dispatcher
│   │   ├── parser.py                # Flat JSON parser
│   │   ├── registry.py              # Tool registry (26 tools)
│   │   ├── security.py              # Path traversal protection
│   │   └── builtins/                # 18 builtin tool implementations
│   └── database/
│       └── manager.py               # SQLite wrapper
├── instance/
│   ├── config.json                  # Runtime configuration
│   ├── conversations/               # Session data
│   ├── walbert.log                  # Execution log
│   └── models/                      # Model files
├── _install_macos.sh
├── _install_linux.sh
├── _install_android.sh
├── _install_windows.bat
├── requirements.txt
└── venv/                            # Python virtual environment
```

## Configuration

All configuration lives in `instance/config.json`. Key settings:

| Setting | Default | Description |
|---|---|---|
| `max_context_tokens` | 32000 | Context window budget (0 = unlimited) |
| `max_steps` | 200 | Max tool calls per LLM cycle |
| `max_output_tokens` | 8192 | Max tokens per LLM response |
| `max_tool_result_length` | 10000 | Per-result truncation limit |
| `server_port` | 8090 | llama-server HTTP port |
| `log_level` | INFO | Logging verbosity |
| `be_presbyterian` | true | Presbyterian alignment text in system prompt |
| `max_global_steps` | 500 | Total steps across all cycles |
| `max_wall_clock_minutes` | 30 | Absolute time limit |
| `idle_exploration` | true | Autonomous self-start when no input given |

The `autonomous` section controls self-directed behavior:

```json
"autonomous": {
  "loop_delay": 10,
  "max_steps_per_call": 200,
  "max_global_steps": 500,
  "max_wall_clock_minutes": 30,
  "idle_exploration": true,
  "reflection_interval": 10,
  "temperature": 0.7,
  "safe_mode": false,
  "shell_command_whitelist": [],
  "shell_command_blacklist": []
}
```

## Audit Trail

Every LLM call produces a JSON file in `instance/conversations/<session>/steps/NNNN.json`:

```json
{
  "step": 42,
  "timestamp": 1734624000.0,
  "phase": "response_generated",
  "model_response_length": 1234,
  "tool_calls": [
    {"tool": "shell_run", "command": "ls -la", "success": true, "content_length": 512}
  ]
}
```

A real-time `status.json` provides live monitoring:

```json
{
  "step": 42,
  "phase": "llm_call",
  "tool": "shell_run",
  "messages_in_context": 8,
  "estimated_tokens": 15000,
  "recent_blocks": 3
}
```

## Peer Communication

Walbert instances can discover and communicate with each other over TCP. Enable with `peer on` in the console. Messages are stored as `peer_message_received` blocks in the agent's state.

## Safety

- **Path traversal protection** — `security.py` validates all file paths against the project root
- **Runaway response guard** — Responses exceeding 2,000 characters without a tool call are truncated
- **Loop detection** — Repeated tool calls trigger self-correction prompts
- **Global step/time limits** — Prevents infinite runs
- **Tool result truncation** — Each tool result is capped at `max_tool_result_length` (10,000 chars)
- **Safe mode** — Optional shell command whitelist/blacklist (configurable, not yet enforced at tool level)

## Model Recommendations

| RAM | Model | Quant | Notes |
|---|---|---|---|
| 8–16 GB | Gemma-4-E2B-it | Q4_K_M | Default, good balance |
| 16–24 GB | Gemma-4-E4B-it | Q4_K_M | Smaller, faster |
| 24–32 GB | Gemma-4-26B-A4B | Q4_K_M | Larger, more capable |
| 32+ GB | Ministral-3-14B | Q4_K_M | Strong reasoning |

For machines with less than 8 GB RAM, the agent will be too slow to be useful — the model needs headroom beyond its own footprint for the OS, Python, and llama-server.

## License

MIT
