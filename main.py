"""
Walbert - Local AI Agent
Main entry point for the Walbert AI agent system.

User input model: the console prints ">>> ", reads a line from stdin,
writes it to input.txt, and Walbert's loop picks it up from there.
"""

import sys
import os
import logging
import json
import threading
import queue
import time

from walbert.agent import WalbertAgent
from walbert.config import Config, AutonomousConfig
from walbert.model_config import ModelConfig

logger = logging.getLogger('walbert')


def load_config() -> Config:
    """Load system configuration from instance/config.json"""
    try:
        with open('instance/config.json', 'r') as f:
            config_data = json.load(f)

        # 1. Load ModelConfig from nested structure
        model_data = config_data.get('model_configs', {}).get('model', {})
        model_configs = {
            'model': ModelConfig(
                model_path=model_data.get('model_path', ''),
                context_size=model_data.get('context_size', 4096),
                output_tokens=model_data.get('output_tokens', 8192),
                temperature=model_data.get('temperature', 0.0),
                top_p=model_data.get('top_p', 1.0),
                top_k=model_data.get('top_k', 50),
                min_p=model_data.get('min_p', 0.0)
            )
        }

        # 2. Load main Config object, using defaults from Config class where possible
        return Config(
            model_configs=model_configs,
            mmproj_path=config_data.get('mmproj_path', ""),
            log_level=config_data.get('log_level', "DEBUG"),
            server_port=config_data.get('server_port', 8090),
            server_startup_timeout=config_data.get('server_startup_timeout', 600),
            python_execution_timeout=config_data.get('python_execution_timeout', 60),
            bash_execution_timeout=config_data.get('bash_execution_timeout', 60),
            autonomous_operation_timeout=config_data.get('autonomous_operation_timeout', 600),
            walbert_port=config_data.get('walbert_port', 8091),
            udp_port=config_data.get('udp_port', 9999),
            be_presbyterian=config_data.get('be_presbyterian', True),
            peer_communication_enabled=config_data.get('peer_communication_enabled', False),
            user_input_timeout=config_data.get('user_input_timeout', 60),
            database_path=config_data.get('database_path', 'instance/walbert.db'),
            llama_binary_path=config_data.get('llama_binary_path', 'llama-server'),
            max_context_tokens=config_data.get("max_context_tokens", 32000),
            max_output_tokens=config_data.get("max_output_tokens", 8192),
            max_tool_result_length=config_data.get('max_tool_result_length', 10000),
            custom_endpoint_url=config_data.get('custom_endpoint_url', ''),
            custom_api_key=config_data.get('custom_api_key', ''),
            custom_model_name=config_data.get('custom_model_name', ''),
            custom_verify_ssl=config_data.get('custom_verify_ssl', True),
            timeout=config_data.get('timeout', 7200),
            safe_mode=config_data.get('safe_mode', False),
            # (Change #47) Load autonomous config section
            autonomous=AutonomousConfig(
                loop_delay=config_data.get('autonomous', {}).get('loop_delay', 10),
                max_steps_per_call=config_data.get('autonomous', {}).get('max_steps_per_call', 200),
                idle_exploration=config_data.get('autonomous', {}).get('idle_exploration', True),
                reflection_interval=config_data.get('autonomous', {}).get('reflection_interval', 10),
                temperature=config_data.get('autonomous', {}).get('temperature', 0.7),
                safe_mode=config_data.get('autonomous', {}).get('safe_mode', False),
                shell_command_whitelist=config_data.get('autonomous', {}).get('shell_command_whitelist', []),
                shell_command_blacklist=config_data.get('autonomous', {}).get('shell_command_blacklist', []),
            ) if 'autonomous' in config_data else None,
        )
    except FileNotFoundError:
        logger.error("instance/config.json not found. Using default configuration.")
        # Fallback: If config file is missing, return Config with all defaults
        return Config()
    except Exception as e:
        logger.error(f"Error loading config: {e}")
        sys.exit(1)

def print_welcome_message(agent):
    print(r"""
 ___            ___
\   \          /   \
\___ \        /  __/
 \   \      /    __/
 \___\______/ __/
     \_       _/
       | @ @  \_
       |
     _/     /\
    /o)  (o/\ \_
    \_____/ /
      \____/
""")
    print("Welcome to Walbert — the local-first AI agent.")
    print("Type a request and press Enter. Walbert will act on it autonomously.")
    print()
    print("Commands:")
    print("  tools                  — List all tools and their state")
    print("  tools on / off         — Enable or disable ALL tools at once")
    print("  tool <name> on / off   — Enable or disable a specific tool")
    print("  peer on / off          — Enable or disable peer networking")
    print("  log on / off           — Show raw tool execution output")
    print("  help                   — Show this message")
    print("  exit / quit            — Leave Walbert")
    print()
    tool_state = ', '.join(
        f"{name}={'ON' if agent.tool_states.get(name, True) else 'OFF'}"
        for name in sorted(agent.tool_states.keys())
    )
    status = f"Peer: {'ON' if agent.comms is not None and agent._comms_started else 'OFF'} | Log: {'ON' if agent.print_raw else 'OFF'}"
    print(status)
    print(f"Tools: {tool_state}")
    print()


def handle_commands(agent, user_input, input_queue):
    """Handle special console commands. Returns True if handled."""
    parts = user_input.strip().lower().split()
    cmd = parts[0] if parts else ''

    if cmd in ('exit', 'quit'):
        input_queue.put(("exit",))
        return True

    if cmd == 'help':
        print_welcome_message(agent)
        return True

    if cmd == 'tool':
        # tool <name> on / off
        if len(parts) == 3 and parts[2] in ('on', 'off'):
            tool_name = parts[1]
            enabled = parts[2] == 'on'
            if tool_name in agent.tool_states:
                agent.tool_states[tool_name] = enabled
                action = "enabled" if enabled else "disabled"
                print(f"\nTool '{tool_name}' {action}.")
                return True
            else:
                # Check if it exists in the registry as a custom tool
                if agent.tools.get_tool(tool_name):
                    agent.tool_states[tool_name] = enabled
                    action = "enabled" if enabled else "disabled"
                    print(f"\nTool '{tool_name}' {action}.")
                    return True
                print(f"\nUnknown tool: {tool_name}")
                print(f"Available: {', '.join(sorted(agent.tool_states.keys()))}")
                return True

        print(f"\nUsage: tool <name> on / off")
        print(f"       tools (to list)")
        return True

    if cmd == 'tools':
        # Sync with registry first (pick up any new custom tools)
        agent.sync_tool_states()
        # 'tools on' — enable ALL tools
        if len(parts) == 2 and parts[1] == 'on':
            for name in agent.tool_states:
                agent.tool_states[name] = True
            print(f"\nAll tools enabled ({len(agent.tool_states)} total).")
            return True
        # 'tools off' — disable all except core coordination tools
        if len(parts) == 2 and parts[1] == 'off':
            core = {'task_completed', 'respond_to_user', 'request_user_input', 'db_query'}
            for name in agent.tool_states:
                agent.tool_states[name] = name in core
            print(f"\nAll non-core tools disabled. Core tools (task_completed, respond_to_user, request_user_input, db_query) remain enabled.")
            return True
        # tool list
        if len(parts) == 1:
            print(f"\n{'Tool':25s} {'State':6s}  Description")
            print("-" * 70)
            for name, on in sorted(agent.tool_states.items()):
                tool = agent.tools.get_tool(name)
                desc = tool.description if tool else ""
                if len(desc) > 40:
                    desc = desc[:37] + "..."
                print(f"  {name:23s} {'ON' if on else 'OFF':6s}  {desc}")
            print()
            return True

        if len(parts) == 3 and parts[2] in ('on', 'off'):
            tool_name = parts[1]
            enabled = parts[2] == 'on'
            if tool_name in agent.tool_states:
                agent.tool_states[tool_name] = enabled
                action = "enabled" if enabled else "disabled"
                print(f"\nTool '{tool_name}' {action}.")
                return True
            else:
                # Check if it exists in the registry as a custom tool
                if agent.tools.get_tool(tool_name):
                    agent.tool_states[tool_name] = enabled
                    action = "enabled" if enabled else "disabled"
                    print(f"\nTool '{tool_name}' {action}.")
                    return True
                print(f"\nUnknown tool: {tool_name}")
                print(f"Available: {', '.join(sorted(agent.tool_states.keys()))}")
                return True

        print(f"\nUsage: tool <name> on / off")
        print(f"       tools (to list)")
        return True

    if cmd == 'peer':
        if len(parts) == 2 and parts[1] in ('on', 'off'):
            if parts[1] == 'on':
                agent.config.peer_communication_enabled = True
                agent.tool_states['peer_send'] = True
                if agent.comms is None:
                    # Create NetworkManager on-demand even if config had it disabled
                    from walbert.comms import NetworkManager
                    agent.comms = NetworkManager(agent.config)
                    agent.comms.start()
                    agent._comms_started = True
                    # Wire up comms for the peer_send tool (was skipped at init when config was false)
                    from walbert.tools.builtins.shell import set_comms
                    set_comms(agent.comms)
                else:
                    if not agent._comms_started:
                        agent.comms.start()
                        agent._comms_started = True
                    # Ensure comms is wired for the tool even if it was created at init
                    from walbert.tools.builtins.shell import set_comms
                    set_comms(agent.comms)
                print(f"\nPeer communication enabled.")
            else:
                if agent.comms is not None:
                    agent.comms.stop()
                    agent._comms_started = False
                agent.config.peer_communication_enabled = False
                agent.tool_states['peer_send'] = False
                print(f"\nPeer communication disabled.")
            return True
        print(f"\nUsage: peer on / off")
        return True

    if cmd == 'log':
        if len(parts) == 2 and parts[1] in ('on', 'off'):
            agent.print_raw = parts[1] == 'on'
            print(f"\n{'Raw log output enabled.' if agent.print_raw else 'Raw log output disabled.'}")
            return True
        print(f"\nUsage: log on / off")
        return True

    return False


def run_autonomous_loop(agent, input_queue, interrupt_event):
    """Run the main autonomous loop with user input support.

    Single-shot model:
      - Each autonomous cycle is ONE shot: one LLM call, parse tools, execute tools.
      - Between shots, the loop checks for user input.
      - The agent persists state via files so continuity is maintained.
    """
    try:
        agent.start_conversation()

        while not agent.model_ready:
            time.sleep(0.1)

        print_welcome_message(agent)
        print(">>> ", end="", flush=True)

        last_user_input = None

        while True:
            try:
                # --- Read user input from input.txt ---
                user_input = None
                if os.path.exists('input.txt'):
                    try:
                        with open('input.txt', 'r', encoding='utf-8') as f:
                            user_input = f.read().strip()
                        os.remove('input.txt')
                    except Exception:
                        pass

                # --- Check for messages from the input queue ---
                items = None
                msg_type = None
                msg = None
                if user_input is None:
                    try:
                        items = input_queue.get_nowait()
                        msg_type = items[0]
                        msg = items[1] if len(items) > 1 else None
                    except queue.Empty:
                        pass
                else:
                    msg_type = "user_input"
                    msg = user_input

                if msg_type == "exit":
                    agent.end_conversation()
                    return

                if msg_type == "user_input":
                    if msg == last_user_input:
                        print(f"\n>>> ", end="", flush=True)
                        continue
                    last_user_input = msg
                    agent._log_block_received("user_input", msg)
                    agent.state.append_block("user_input", msg)
                    response = agent._generate_response(msg, interrupt_event)
                    print()
                    if response and not response.strip().startswith('['):
                        print(response)
                    time.sleep(1)
                    print(f"\n>>> ", end="", flush=True)
                    continue

                # --- Waiting for user ---
                if agent.waiting_for_user:
                    if user_input is not None:
                        if user_input == last_user_input:
                            print(f"\n>>> ", end="", flush=True)
                        else:
                            last_user_input = user_input
                            agent.state.append_block("user_input", user_input)
                            response = agent._generate_response(user_input, interrupt_event)
                            print()
                            if response and not response.strip().startswith('['):
                                print(response)
                            print(f"\n>>> ", end="", flush=True)
                    else:
                        if items is not None:
                            item = items
                            if len(item) >= 2:
                                msg_type, msg = item
                            else:
                                msg_type = item[0] if item else None
                                msg = None
                            agent.waiting_for_user = False
                            if msg_type == "exit":
                                agent.end_conversation()
                                return
                            if msg_type == "user_input":
                                if msg == last_user_input:
                                    print(f"\n>>> ", end="", flush=True)
                                    agent.waiting_for_user = False
                                    continue
                                last_user_input = msg
                                agent.state.append_block("user_input", msg)
                                response = agent._generate_response(msg, interrupt_event)
                                print()
                                if response and not response.strip().startswith('['):
                                    print(response)
                                print(f"\n>>> ", end="", flush=True)
                        else:
                            try:
                                item = input_queue.get(timeout=1)
                                agent.waiting_for_user = False
                                if len(item) >= 2:
                                    msg_type, msg = item
                                else:
                                    msg_type = item[0] if item else None
                                    msg = None
                                if msg_type == "exit":
                                    agent.end_conversation()
                                    return
                                if msg_type == "user_input":
                                    if msg == last_user_input:
                                        print(f"\n>>> ", end="", flush=True)
                                        agent.waiting_for_user = False
                                        continue
                                    last_user_input = msg
                                    agent.state.append_block("user_input", msg)
                                    response = agent._generate_response(msg, interrupt_event)
                                    print()
                                    if response and not response.strip().startswith('['):
                                        print(response)
                                    print(f"\n>>> ", end="", flush=True)
                            except queue.Empty:
                                pass

                else:
                    # --- Autonomous mode: single-shot each cycle ---
                    # Check for user input FIRST — it takes priority
                    if user_input is not None and user_input != last_user_input:
                        last_user_input = user_input
                        agent._log_block_received("user_input", user_input)
                        agent.state.append_block("user_input", user_input)
                        response = agent._generate_response(user_input, interrupt_event)
                        print()
                        if response and not response.strip().startswith('['):
                            print(response)
                        print(f"\n>>> ", end="", flush=True)
                        continue

                    # Also check input_queue for user_input during autonomous mode
                    if items is not None:
                        item = items
                        if len(item) >= 2:
                            msg_type, msg = item
                        else:
                            msg_type = item[0] if item else None
                            msg = None
                        if msg_type == "user_input" and msg != last_user_input:
                            last_user_input = msg
                            agent._log_block_received("user_input", msg)
                            agent.state.append_block("user_input", msg)
                            response = agent._generate_response(msg, interrupt_event)
                            print()
                            if response and not response.strip().startswith('['):
                                print(response)
                            print(f"\n>>> ", end="", flush=True)
                            continue

                    # Process peer messages
                    if agent.comms is not None:
                        pending_msgs = agent.comms.get_pending_messages()
                        if pending_msgs:
                            # Interrupt the agent to process peer messages immediately
                            if interrupt_event:
                                interrupt_event.set()

                            for msg in pending_msgs:
                                agent._log_block_received("peer_message_received", json.dumps(msg))
                                agent.state.append_block(
                                    "peer_message_received", json.dumps(msg)
                                )
                                agent.logger.info(
                                    f"Processed peer message from {msg['peer_ip']}"
                                )
                                # Update peer awareness with the message content
                                agent.state.update_peer_awareness(
                                    msg['peer_ip'], 
                                    msg.get('message', json.dumps(msg))
                                )
                                if msg["peer_ip"] in agent._pending_peer_responses:
                                    agent._pending_peer_responses.remove(
                                        msg["peer_ip"]
                                    )
                                
                                # Inject peer message as a user-like input to trigger response
                                peer_input = f"[PEER MESSAGE from {msg['peer_ip']}]: {msg.get('message', 'No content')}"
                                agent._log_block_received("peer_input_injection", peer_input)
                                agent.state.append_block("peer_input", peer_input)
                                
                                response = agent._generate_response(peer_input, interrupt_event)
                                print()
                                if response and not response.strip().startswith('['):
                                    print(response)
                                print(f"\n>>> ", end="", flush=True)
                                
                                # After processing one peer message, we break to allow the loop to re-poll
                                break

                    # Single-shot autonomous cycle
                    if agent.config.autonomous and agent.config.autonomous.idle_exploration:
                        if last_user_input is None:
                            agent._generate_autonomous(
                                "No specific directive. Explore and act autonomously.",
                                interrupt_event
                            )
                        else:
                            agent._generate_autonomous(
                                f"Continue acting on: {last_user_input}",
                                interrupt_event
                            )
                    else:
                        if last_user_input is not None:
                            agent._generate_autonomous(
                                f"Continue acting on: {last_user_input}",
                                interrupt_event
                            )
                        else:
                            agent._generate_autonomous(
                                "No specific directive. Explore and act autonomously.",
                                interrupt_event
                            )
                    # Pause before next poll for user input
                    time.sleep(agent.AUTONOMOUS_LOOP_DELAY)

            except KeyboardInterrupt:
                print(f"\nGoodbye!")
                agent.end_conversation()
                break
            except Exception as e:
                agent.logger.error(
                    f"Error in autonomous loop: {e}", exc_info=True
                )
                error_msg = f"""
Error Type: System Error
Error: {str(e)}
"""
                agent.state.append_block("error", error_msg)

                if interrupt_event:
                    interrupt_event.set()
                    time.sleep(agent.MODEL_RESTART_DELAY)
                    interrupt_event.clear()

                time.sleep(5)
                agent.waiting_for_user = False

    except KeyboardInterrupt:
        print(f"\nGoodbye!")
        input_queue.put(("exit",))
    except Exception as e:
        logger.error(f"Error in main loop: {e}", exc_info=True)
    finally:
        agent.end_conversation()


def main():
    """Main entry point."""
    os.makedirs('instance', exist_ok=True)
    os.makedirs('instance/logs', exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler('instance/logs/walbert.log')
        ]
    )

    config = load_config()
    log_level = getattr(logging, config.log_level.upper(), logging.INFO)
    logger.setLevel(log_level)

    input_queue = queue.Queue()
    interrupt_event = threading.Event()

    agent = WalbertAgent(config, input_queue=input_queue)

    agent_thread = threading.Thread(
        target=run_autonomous_loop,
        args=(agent, input_queue, interrupt_event),
        daemon=True,
    )
    agent_thread.start()

    # Wait for the background thread to be ready
    while not agent.model_ready:
        time.sleep(0.05)

    # Console input loop — only active if stdin is a TTY (interactive)
    # When running non-interactively (e.g., from scripts), the foreground
    # loop is skipped and the agent picks up input.txt directly.
    try:
        if sys.stdin.isatty():
            while True:
                line = sys.stdin.readline()
                if not line:
                    break
                line = line.rstrip('\n\r')
                stripped = line.strip()

                if not stripped:
                    continue

                # Check for special commands
                if handle_commands(agent, stripped, input_queue):
                    print(">>> ", end="", flush=True)
                    continue

                # Not a command — write to input.txt for Walbert to process
                # AND signal the interrupt event so the agent stops what it's doing
                with open('input.txt', 'w', encoding='utf-8') as f:
                    f.write(stripped)
                # Signal interrupt so the agent stops its current autonomous cycle
                # and processes the new user input immediately
                if interrupt_event:
                    interrupt_event.set()
    except KeyboardInterrupt:
        pass
    finally:
        input_queue.put(("exit",))
        agent_thread.join(timeout=10)


if __name__ == "__main__":
    main()
