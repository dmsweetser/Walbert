# Walbert Revival: 50 Changes to Restore Autonomy + JSON Tool Calling

## Context

Walbert_ORIGINAL worked well autonomously because it had:
- **Block-based parsing** (`[walbert_*_start]`/`[walbert_*_end]`) that small models could follow
- **Single-shot execution** — one LLM call → parse all blocks → execute all → loop back
- **State sync after every cycle** — awareness blocks persisted immediately
- **Auto-revise** — the agent automatically summarized and updated its state after each task
- **Bash/Python enabled by default** in config
- **`AUTONOMOUS_LOOP_DELAY` of 10s** with continuous polling

Walbert (current) broke autonomy during the AI-Builder migration because:
- **Fresh-prompt loop** rebuilds messages each iteration but the LLM gets no continuity from conversation history (only from state blocks in the system prompt)
- **`max_steps=200`** with per-call limit means the outer `run()` loop calls `_generate_autonomous()` repeatedly with no global cap — agent can run indefinitely
- **Disabled tools by default** — `shell_run`, `shell_script`, `python_execute` were ON by default in ORIGINAL but the current version has them ON too (good)
- **Context window management** — the current `trim_messages_to_context()` in `llm_client.py` only drops oldest messages, it doesn't score by importance
- **No context-aware trimming** — AI-Builder's `context_manager.py` scores messages and preserves high-value ones while trimming low-value tool results

---

## Category 1: Agent Loop & Execution Architecture (12 changes)

### 1. [CRITICAL] Restore single-shot block execution pattern
**Problem**: The fresh-prompt loop calls the LLM → parses ONE tool call → executes → rebuilds messages → repeats. This is slow and small models lose context fast.
**ORIGINAL approach**: One LLM call → parser extracts ALL blocks → executor runs ALL blocks in sequence → state sync → loop back. Much more efficient.
**Fix**: Implement a hybrid — the LLM can output multiple JSON tool calls in one response, and the executor runs them ALL before the next LLM call. This reduces LLM calls per cycle from N to 1.

### 2. [CRITICAL] Fix the `_generate_autonomous()` prompt injection
**Problem**: Line 564-568 appends autonomous direction text to the LAST message in `messages`, but `_build_messages()` only has a system message and optionally a user message. If `last_user_input` is None, there's no user message to append to.
**Fix**: Always ensure a user message exists before appending autonomous direction. If no user input, inject `"Continue acting autonomously. Explore and take action."` as a synthetic user message.

### 3. [CRITICAL] Fix `_generate_response()` user_input handling
**Problem**: Line 341 passes `user_input` to `_build_messages()`, but the autonomous loop in `main.py` line 368-375 passes `f"Continue acting on: {last_user_input}"` — this means every autonomous step re-sends the original user input, causing the model to keep doing the same thing.
**Fix**: In autonomous mode, do NOT re-send the user input. Instead, pass a continuation message that references the state blocks (which already contain the task).

### 4. [CRITICAL] Add global step counter / wall-clock timeout in `run()`
**Problem**: `max_steps=200` is per-call, not global. The outer `run_autonomous_loop()` calls `_generate_autonomous()` every 10s with no global cap. A run can produce 1000+ steps across many calls.
**Fix**: Add a global `step_counter` that persists across `_generate_autonomous()` calls. When it exceeds a global limit (e.g., 500 steps or 30 minutes), shut down the loop.

### 5. [CRITICAL] Fix the `_build_messages()` user_input parameter
**Problem**: Line 267 passes `user_input=None` to `get_prompt()`, but the autonomous loop passes `last_user_input` to `_build_messages()`. The `get_prompt()` method expects `user_input` to be the latest user message, not the autonomous continuation text.
**Fix**: Separate the "latest user input" from "autonomous continuation" — pass them as different parameters.

### 6. Add multi-tool batch execution
**Problem**: The current loop parses tool calls, executes them one at a time, and rebuilds messages after each. This is wasteful.
**Fix**: Parse ALL tool calls from the response, execute them all in sequence, then rebuild messages once. This matches the ORIGINAL's single-shot execution pattern.

### 7. Add autonomous "idle check" with self-initiated exploration
**Problem**: When the agent has nothing to do, it just waits. ORIGINAL had the agent proactively exploring its environment.
**Fix**: After completing a task and before the next LLM call, add a "self-check" step where the agent evaluates: "Do I have any pending tasks? If not, explore the filesystem/DB for new opportunities."

### 8. Fix the `is_done()` break condition
**Problem**: Line 418-425 in `_generate_response()` calls `is_done()` and breaks immediately, but doesn't actually process the `task_completed` tool's result (summary, state updates).
**Fix**: After `is_done()` returns True, still execute the tool to capture its result, then break.

### 9. Add execution timeout per tool call
**Problem**: No per-tool-call timeout. A hanging tool call (e.g., infinite shell command) blocks the entire loop.
**Fix**: Add `timeout` parameter to tool execution with a configurable default (e.g., 120s for shell, 60s for Python).

### 10. Add tool call result summarization
**Problem**: Raw tool output (e.g., `ls -la` of a large directory) fills the context window with low-value data.
**Fix**: After each tool execution, summarize the result into a 1-2 sentence summary and store both the raw output (in a separate file) and the summary (in the state block).

### 11. Add "self-correction" feedback loop
**Problem**: When a tool fails, the agent gets a generic "fix your approach" message that doesn't help small models.
**Fix**: When a tool fails, append the actual error message to the state block AND provide a specific hint (e.g., "The file path '/path/to/file' does not exist. Try listing the directory first.").

### 12. Add autonomous "reflection" step
**Problem**: The agent never pauses to think about what it's learned.
**Fix**: Every N steps (e.g., every 10), inject a "reflection" prompt: "Review your recent activity. What have you learned? What should you do next? Update your state blocks accordingly."

---

## Category 2: Context Management & Token Budget (8 changes)

### 13. [CRITICAL] Replace simple oldest-first trimming with AI-Builder's scoring system
**Problem**: `llm_client.py` `trim_messages_to_context()` only removes the oldest messages. It doesn't distinguish between a high-value `edit_file` result and a low-value `list_directory` result.
**Fix**: Port AI-Builder's `context_manager.py` scoring system. Score messages: system=100, user=90, assistant=80, task_completed=70, edit/write=55, tool results=20-40. Trim lowest-scoring first.

### 14. Add context budget monitoring with early-warning trigger
**Problem**: Trimming only happens when the LLM call exceeds the budget, which is too late — the model has already produced a degraded response.
**Fix**: Before each LLM call, estimate context usage. If >50% of budget, proactively trim. If >80%, inject a "context is getting full, be concise" system message.

### 15. Add tool result length limits per tool type
**Problem**: Some tools (e.g., `grep_code` on a large project) produce massive output that fills the context window.
**Fix**: Set per-tool max result lengths: `list_directory`=2000, `grep_code`=5000, `read_file`=10000, `shell_run`=8000. Truncate with tail + summary note.

### 16. Add state block token budget
**Problem**: `get_prompt()` includes ALL state blocks (self-awareness, user-awareness, tasks, impediments, peer-awareness, recent activity). This can easily exceed 4000 tokens.
**Fix**: Cap total state block content to a token budget (e.g., 2000 tokens). Prioritize: self-awareness > user-directive > immediate-task > ultimate-task > impediment > recent-activity (keep last 3).

### 17. Add "context reset" on task completion
**Problem**: After a task completes, old tool results and execution history remain in the context, wasting tokens.
**Fix**: When `task_completed` is called, clear `state._recent_blocks` (or keep only the summary), and optionally send a system message acknowledging completion.

### 18. Add context-aware prompt compression for small models
**Problem**: Sub-7B models (3B) are overwhelmed by long prompts and lose format discipline.
**Fix**: When `max_context_tokens` < 16000, use a compressed prompt format: shorter tool descriptions, fewer state blocks, simplified system prompt.

### 19. Add "context budget" logging
**Problem**: No visibility into how much of the context window is being used.
**Fix**: Log context usage (estimated tokens, message count, percentage of budget) at each LLM call.

### 20. Add automatic context pruning on idle
**Problem**: During the 10-second autonomous loop delay, context grows but is never pruned.
**Fix**: Before each autonomous loop iteration, check if context has grown beyond budget and prune if needed.

---

## Category 3: Parser & Tool Call Format (6 changes)

### 21. [CRITICAL] Fix the parser's `parse()` return type mismatch
**Problem**: `parser.py` `parse()` returns `List[Tuple[str, Dict[str, str], Optional[str]]]` (3-tuples with rationale), but `agent.py` line 432-433 unpacks it as `tool_name, params` (2-tuple). The third value (rationale) is silently discarded.
**Fix**: Either update `agent.py` to handle 3-tuples, or change `parse()` to return 2-tuples. Prefer 3-tuples — rationale helps the model explain its reasoning.

### 22. Add rationale-as-tool-name fallback
**Problem**: The parser rejects `rationale` as a reserved key, but small models sometimes put the tool name in `rationale` instead of `tool`.
**Fix**: If `tool` is missing but `rationale` looks like a tool name, use `rationale` as the tool name and discard the rationale.

### 23. Add "no-tool-call" detection with smart retry
**Problem**: When the LLM produces prose instead of JSON, the agent injects a format reminder. But small models often produce prose with tool-like content (e.g., a shell command without JSON wrapper).
**Fix**: Before rejecting a response, check if it contains recognizable tool patterns (e.g., `ls -la`, `SELECT * FROM`). If so, extract the tool call and auto-execute it with a gentle "next time use JSON" reminder.

### 24. Add tool call deduplication
**Problem**: The LLM sometimes outputs the same tool call twice. The current parser extracts both, and the executor runs the tool twice.
**Fix**: After parsing, deduplicate tool calls by (tool_name, parameter_hash). Execute each unique call only once.

### 25. Add "tool call" vs "tool result" message separation
**Problem**: Tool results are appended to `state._recent_blocks` as generic blocks. The context manager can't tell them apart from other content.
**Fix**: Store tool results in a separate `state._tool_results` list with tool name metadata. The context manager uses this for scoring.

### 26. Add parser "confidence" score
**Problem**: The parser returns all valid JSON objects as tool calls, even if the LLM embedded them inside prose.
**Fix**: Score each parsed tool call by proximity to the start of the response. Tool calls at the start get higher confidence. If confidence is low, inject a format reminder.

---

## Category 4: State Management & Self-Revision (7 changes)

### 27. [CRITICAL] Restore auto-revise after task completion
**Problem**: ORIGINAL had the agent automatically update its state blocks after each task. The current version removed `_revise_state()` and replaced it with manual `update_*` tools. But small models rarely call these tools proactively.
**Fix**: Add an automatic state revision step that runs after every task completion (when `task_completed` is detected). The agent summarizes what happened and updates relevant state blocks. This is NOT session isolation — it's state consolidation that benefits all sessions.

### 28. Add state block "staleness" detection
**Problem**: State blocks accumulate old information (e.g., "I explored /home/daniel" from yesterday). The model acts on stale context.
**Fix**: Add a `last_updated` timestamp to each state block. When generating the prompt, flag stale blocks (>1 hour old) with a `[STALE]` marker so the model knows to re-evaluate them.

### 29. Add "context consolidation" — compress old state blocks
**Problem**: State blocks grow unboundedly (e.g., self-awareness becomes a 500-word essay).
**Fix**: Every N tasks, compress state blocks into concise summaries. This is similar to AI-Builder's context trimming but applied to state files rather than conversation history.

### 30. Add peer-awareness auto-cleanup
**Problem**: `peer_awareness` accumulates entries for peers that are no longer active.
**Fix**: On each prompt generation, remove peer_awareness entries for peers not in the active peer list.

### 31. Add "impediment resolution" detection
**Problem**: The agent reports the same impediment (e.g., "no internet access") every cycle.
**Fix**: When `update_impediment` is called with the same content as the previous value, skip the update and log a warning. This prevents the agent from getting stuck in a loop of reporting the same impediment.

### 32. Add state block versioning
**Problem**: No way to see what changed in a state block between cycles.
**Fix**: Store a hash of each state block's content. When updating, compare with the previous hash. Only write to disk if the content actually changed.

### 33. Add "task decomposition" awareness
**Problem**: The agent tries to do everything in one step (e.g., "build a web app" in one tool call).
**Fix**: Add a "task breakdown" step where the agent first lists sub-tasks, then executes them one at a time. This is similar to AI-Builder's multi-step planning.

---

## Category 5: LLM Client & Model Interaction (5 changes)

### 34. [CRITICAL] Add stop parameter to prevent runaway responses
**Problem**: The LLM can produce unlimited output, filling the context window.
**Fix**: Add `"stop": ["\n\n\n\n"]` to the LLM request payload (already done in `llm_client.py` line 197). But also add `"stop": ["\n\n{", "\n\n[TOOL"]` to prevent the LLM from starting a new tool call mid-response.

### 35. Add reasoning content fallback for models with native thinking
**Problem**: Some models (e.g., DeepSeek) emit `reasoning_content` instead of `content`.
**Fix**: Already done in `llm_client.py` line 254-261. But it only falls back if `content` is empty — it should also check if `reasoning_content` is longer than `content`.

### 36. Add streaming with real-time tool call parsing
**Problem**: The current implementation waits for the full LLM response before parsing. This adds latency.
**Fix**: Parse tool calls as they stream in. When a complete JSON object is detected, add it to the pending tool calls list.

### 37. Add model-specific prompt templates
**Problem**: Different models need different prompt styles. Gemma needs short prompts; Llama needs detailed prompts.
**Fix**: Add a `model_prompt_template` config field that selects from pre-built templates: `gemma` (short, no block templates), `llama` (detailed, with examples), `mistral` (concise, direct).

### 38. Add "temperature" scaling for autonomous vs. interactive modes
**Problem**: Autonomous mode needs more creativity (higher temperature), but interactive mode needs precision (lower temperature).
**Fix**: Use `temperature=0.7` for autonomous mode, `temperature=0.3` for interactive mode. Configurable per-mode in `config.json`.

---

## Category 6: Tool System & Capabilities (7 changes)

### 39. [CRITICAL] Restore bash/python execution to ON by default
**Problem**: In Walbert_ORIGINAL, `bash_execution_enabled` and `python_execution_enabled` were config defaults (both False, but the agent could enable them). In the current version, they're removed from config but `tool_states` has them ON by default (good).
**Verify**: Current `tool_states` already has `shell_run`, `shell_script`, `python_execute` = True. This is correct.

### 40. Add "safe mode" for shell commands
**Problem**: The LLM can run destructive commands (`rm -rf /`, `dd if=/dev/zero`).
**Fix**: Add a command whitelist/blacklist for shell commands. Block: `rm -rf`, `dd`, `mkfs`, `fdisk`, `chmod 777`, `> /dev/sd*`. Allow: `ls`, `cat`, `grep`, `find`, `echo`, `mkdir`, `cp`, `mv`, `python`, `pip`.

### 41. Add tool call "rate limiting" to prevent spam
**Problem**: The LLM can call the same tool 50 times in a row (e.g., 50 `read_file` calls).
**Fix**: Track tool call frequency. If the same tool is called >5 times in 10 steps, inject a "you're overusing this tool, try something else" message.

### 42. Add "file change detection" for edit_file
**Problem**: The LLM tries to edit a file using a text pattern that no longer matches (because the file changed).
**Fix**: After `edit_file` fails, read the file and show the LLM the actual content around the expected pattern. This helps the model adjust its edit.

### 43. Add "directory tree" tool
**Problem**: `list_directory` only lists one level. The LLM can't see the project structure.
**Fix**: Add a `list_directory_tree` tool that recursively lists directories up to N levels deep, with file sizes. Similar to `tree -L 3 --dirsfirst`.

### 44. Add "process list" tool
**Problem**: The LLM can't see what processes are running.
**Fix**: Add a `list_processes` tool that runs `ps aux` and returns a formatted table of running processes.

### 45. Add "disk usage" tool
**Problem**: The LLM can't see disk usage without running `df` or `du` manually.
**Fix**: Add a `disk_usage` tool that runs `df -h` and `du -sh /*` and returns formatted output.

---

## Category 7: Configuration & Runtime (5 changes)

### 46. [CRITICAL] Fix config field drift between `Config` dataclass and `main.py` `load_config()`
**Problem**: `Config` has `timeout: int = 7200` but `main.py` loads `timeout=config_data.get('timeout', 7200)`. This is fine. But `Config` has `custom_endpoint_url`, `custom_api_key`, `custom_model_name`, `custom_verify_ssl` and `main.py` loads all of them. OK.
**Issue**: `Config` has `max_context_tokens: int = 32000` but `main.py` loads `config_data.get("max_context_tokens", 32000)`. Fine.
**Verdict**: Config is in sync. No change needed.

### 47. Add "autonomous mode" configuration section
**Problem**: No way to configure autonomous behavior (loop delay, max steps, idle behavior).
**Fix**: Add an `autonomous` section to `config.json`:
```json
{
  "autonomous": {
    "loop_delay": 10,
    "max_steps_per_call": 200,
    "max_global_steps": 500,
    "max_wall_clock_minutes": 30,
    "idle_exploration": true,
    "reflection_interval": 10,
    "temperature": 0.7
  }
}
```

### 48. Add "safe mode" configuration toggle
**Problem**: No way to enable/disable safe mode (command whitelist, rate limiting).
**Fix**: Add `safe_mode: bool = False` to config. When enabled, restrict shell commands to a safe subset.

### 49. Add "log level" per module
**Problem**: `logging.basicConfig()` sets one level for everything. Can't debug just the parser or executor.
**Fix**: Add per-module log levels: `parser`, `executor`, `agent`, `llm_client`, `state`. Configurable in `config.json`.

### 50. Add "status file" for monitoring
**Problem**: No way to monitor the agent's current state without reading logs.
**Fix**: Add a `status.json` file in the session directory that is updated every step:
```json
{
  "step": 42,
  "phase": "autonomous",
  "tool": "shell_run",
  "timestamp": 1703000000,
  "messages_in_context": 15,
  "estimated_tokens": 12000,
  "recent_blocks": 5
}
```

---

## Priority Summary

### Must-do first (blockers):
1. **#1** — Restore single-shot multi-tool execution (massive speedup)
2. **#4** — Add global step counter / wall-clock timeout (prevents infinite runs)
3. **#13** — Replace oldest-first trimming with scoring system (context management)
4. **#21** — Fix parser return type mismatch (current bug)
5. **#27** — Restore auto-revise after task completion (state continuity)

### Should-do next (autonomy boosters):
6. **#2** — Fix `_generate_autonomous()` prompt injection (broken autonomous mode)
7. **#3** — Fix `_generate_response()` user_input handling (redundant input)
8. **#6** — Add multi-tool batch execution (efficiency)
9. **#7** — Add idle self-check with exploration (proactive behavior)
10. **#12** — Add autonomous reflection step (self-improvement)

### Nice-to-have (polish):
11-50. All remaining changes for robustness, monitoring, and tool capabilities.
