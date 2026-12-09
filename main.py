"""
Walbert - Local AI Agent
Main entry point for the Walbert AI agent system (headless-aware)
"""

import select
import sys
import os
import logging
import json
import threading
import queue
import time

from walbert.agent import WalbertAgent
from walbert.config import Config
from walbert.model_config import ModelConfig

# Module-level logger so load_config() can use it before main() runs
logger = logging.getLogger('walbert')


def load_config() -> Config:
    """Load system configuration"""
    try:
        with open('instance/config.json', 'r') as f:
            config_data = json.load(f)
            model_configs = {
                'model': ModelConfig(
                    model_path=config_data['model_configs']['model']['model_path'],
                    context_size=config_data['model_configs']['model']['context_size'],
                    output_tokens=config_data['model_configs']['model']['output_tokens'],
                    temperature=config_data['model_configs']['model']['temperature'],
                    top_p=config_data['model_configs']['model']['top_p'],
                    top_k=config_data['model_configs']['model']['top_k'],
                    min_p=config_data['model_configs']['model']['min_p']
                )
            }
            return Config(
                model_configs=model_configs,
                llama_binary_path=config_data['llama_binary_path'],
                mmproj_path=config_data.get('mmproj_path', ""),
                log_level=config_data.get('log_level', "INFO"),
                server_port=config_data.get('server_port', 8090),
                server_startup_timeout=config_data.get('server_startup_timeout', 60),
                python_execution_timeout=config_data.get('python_execution_timeout', 60),
                bash_execution_timeout=config_data.get('bash_execution_timeout', 60),
                autonomous_operation_timeout=config_data.get('autonomous_operation_timeout', 600),
                walbert_port=config_data.get('walbert_port', 8091),
                udp_port=config_data.get('udp_port', 9999),
                be_presbyterian=bool(config_data.get('be_presbyterian', True)),
                peer_communication_enabled=bool(config_data.get('peer_communication_enabled', False)),
                user_input_timeout=int(config_data.get('user_input_timeout', 60)),
                database_path=config_data.get('database_path', 'instance/walbert.db'),
                # AI-Builder patterns
                max_context_tokens=int(config_data.get('max_context_tokens', 0)),
                max_output_tokens=int(config_data.get('max_output_tokens', 0)),
                max_tool_result_length=int(config_data.get('max_tool_result_length', 10000)),
                max_steps=int(config_data.get('max_steps', 50)),
                custom_endpoint_url=config_data.get('custom_endpoint_url', ''),
                custom_api_key=config_data.get('custom_api_key', ''),
                custom_model_name=config_data.get('custom_model_name', ''),
                custom_verify_ssl=config_data.get('custom_verify_ssl', True),
                timeout=int(config_data.get('timeout', 7200)),
                )
    except FileNotFoundError:
        logger.error("instance/config.json not found")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Error loading config: {e}")
        sys.exit(1)


def get_nonblocking_input(prompt: str = ">>> ") -> str:
    """
    Read input from stdin in a non-blocking way, echoing characters as they are typed.
    Supports backspace. Returns the input string when Enter is pressed.
    Falls back to line-based read when no TTY is available (headless/SSH mode).
    """
    print(prompt, end='', flush=True)

    # Check if we have a TTY; if not, use simple line read
    if not sys.stdin.isatty():
        try:
            line = sys.stdin.readline()
            if not line:
                return ''
            return line.rstrip('\n\r')
        except KeyboardInterrupt:
            print(f"{chr(10)}Interrupting...")
            raise

    # TTY mode: interactive character-by-character read using select
    user_input = []

    while True:
        ready, _, _ = select.select([sys.stdin], [], [], 0.01)
        if not ready:
            continue

        try:
            char = sys.stdin.read(1)
        except Exception:
            break

        if not char:
            continue

        if char == '\n':
            break
        elif char == '\x03':  # Ctrl+C
            raise KeyboardInterrupt
        elif char in ('\x7f', '\x08'):  # Backspace
            if user_input:
                user_input.pop()
                print('\b \b', end='', flush=True)
            continue
        else:
            user_input.append(char)
            print(char, end='', flush=True)

    return ''.join(user_input)


def print_welcome_message(agent):
    print(r"""
 ___            ___
\   \          /   \
\___ \        /   __/
 \   \      /    __/
 \___\______/   __/
     \_       _/
       | @ @  \_
       |
     _/     /\
    /o)  (o/\ \_
    \_____/ /
      \____/
""")
    print("Welcome to Walbert — the local-first AI agent.")
    print("Type a request and press Enter. Walbert will use tools to act on it.")
    print()
    print("Commands:")
    print("  exit / quit          — Leave Walbert")
    print("  help                 — Show this message")
    print("  tools on / off       — Enable or disable tool calls")
    print("  peer on / off        — Enable or disable peer networking")
    print("  log on / off         — Show raw tool execution output")
    print("  list tools           — Show all available tools")
    print("  show schema          — Show the database schema")
    print("  show user_awareness  — Show user awareness")
    print("  show user_directive  — Show user directive")
    print("  show immediate_task  — Show immediate task")
    print("  show ultimate_task   — Show ultimate task")
    print("  show impediment      — Show impediments")
    print("  show self_awareness  — Show self-awareness")
    print()
    status = f"Peer: {'ON' if agent.config.peer_communication_enabled else 'OFF'} | Tools: {'ON' if agent.tools_enabled else 'OFF'} | Mode: {'autonomous' if not agent.waiting_for_user else 'waiting'}"
    print(status)
    print()


def _paged_output(text):
    lines = text.split('\n')
    idx = 0
    print(f"{chr(10)}--- PAGED OUTPUT (n=next, p=prev, q=exit) ---")
    while idx < len(lines):
        chunk = lines[idx:idx+10]
        for line in chunk:
            print("*** " + line)
        idx += 10
        if idx >= len(lines):
            print("--- END OF OUTPUT ---")
            break
        print(f"{chr(10)}[Press n for next, p for prev, q to exit] ", end='', flush=True)
        # Skip interactive paging in headless mode; just continue
        if not sys.stdin.isatty():
            continue
        try:
            import readchar
            cmd = readchar.readchar()
            if cmd == 'n':
                continue
            elif cmd == 'p':
                idx -= 10
                if idx < 0:
                    idx = 0
                continue
            elif cmd == 'q':
                break
        except KeyboardInterrupt:
            break
    print(f"{chr(10)}")


def handle_commands(agent, user_input, input_queue, interrupt_event):
    """Handle special commands. Returns True if command was handled, False otherwise."""
    cmd = user_input.strip().lower().replace('  ', ' ')
    if cmd in ('exit', 'quit', 'exit ', 'quit '):
        input_queue.put(("exit",))
        return True
    elif cmd == 'help':
        print_welcome_message(agent)
        return True
    elif cmd in ('tools on', 'tools: on'):
        agent.tools_enabled = True
        print(f"{chr(10)}Tool calls enabled.")
        return True
    elif cmd in ('tools off', 'tools: off'):
        agent.tools_enabled = False
        print(f"{chr(10)}Tool calls disabled.")
        return True
    elif cmd in ('peer on', 'peer: on'):
        agent.enable_peer_communication()
        return True
    elif cmd in ('peer off', 'peer: off'):
        agent.disable_peer_communication()
        return True
    elif cmd in ('log on', 'log: on'):
        agent.print_raw = True
        print(f"{chr(10)}Raw log output enabled. All block executions will be printed.")
        return True
    elif cmd in ('log off', 'log: off'):
        agent.print_raw = False
        print(f"{chr(10)}Raw log output disabled. Only console responses will be shown.")
        return True
    elif cmd in ('list tools', 'list: tools'):
        if hasattr(agent, 'tools') and agent.tools:
            tools_text = agent.tools.to_prompt_format()
            _paged_output(tools_text)
        else:
            print(f"{chr(10)}Tools not initialized.")
        return True
    elif cmd in ('show schema', 'show: schema'):
        if hasattr(agent, 'state') and agent.state:
            _paged_output(f"--- DB SCHEMA ---\n{agent.state.db_schema}\n--- END ---")
        else:
            print(f"{chr(10)}No schema data available yet.")
        return True
    elif cmd in ('show user_awareness', 'show: user_awareness'):
        if hasattr(agent, 'state') and agent.state:
            _paged_output(f"--- AWARENESS ---\n{agent.state._user_awareness}\n--- END ---")
        else:
            print(f"{chr(10)}No awareness data available yet.")
        return True
    elif cmd in ('show immediate_task', 'show: immediate_task'):
        if hasattr(agent, 'state') and agent.state:
            _paged_output(f"--- IMMEDIATE_TASK ---\n{agent.state._immediate_task}\n--- END ---")
        else:
            print(f"{chr(10)}No immediate task data available yet.")
        return True
    elif cmd in ('show impediment', 'show: impediment'):
        if hasattr(agent, 'state') and agent.state:
            _paged_output(f"--- IMPEDIMENT ---\n{agent.state._impediment}\n--- END ---")
        else:
            print(f"{chr(10)}No impediment data available yet.")
        return True
    elif cmd in ('show user_directive', 'show: user_directive'):
        if hasattr(agent, 'state') and agent.state:
            _paged_output(f"--- USER DIRECTIVE ---\n{agent.state._user_directive}\n--- END ---")
        else:
            print(f"{chr(10)}No user directive data available yet.")
        return True
    elif cmd in ('show ultimate_task', 'show: ultimate_task'):
        if hasattr(agent, 'state') and agent.state:
            _paged_output(f"--- ULTIMATE_TASK ---\n{agent.state._ultimate_task}\n--- END ---")
        else:
            print(f"{chr(10)}No ultimate task data available yet.")
        return True
    elif cmd in ('show self_awareness', 'show: self_awareness'):
        if hasattr(agent, 'state') and agent.state:
            _paged_output(f"--- SELF_AWARENESS ---\n{agent.state._self_awareness}\n--- END ---")
        else:
            print(f"{chr(10)}No self-awareness data available yet.")
        return True
    return False


def run_main_loop(agent, input_queue, interrupt_event):
    """Shared main loop logic for both headless and non-headless modes."""
    try:
        while True:
            user_input = None
            # First, check for file-based input (headless/audio mode)
            if os.path.exists('input.txt'):
                try:
                    with open('input.txt', 'r', encoding='utf-8') as f:
                        user_input = f.read().strip()
                    os.remove('input.txt')
                except Exception:
                    pass
            # Only check stdin if we don't have file input yet
            if user_input is None and not sys.stdin.isatty():
                # Non-TTY: use blocking readline (handles EOF cleanly)
                try:
                    line = sys.stdin.readline()
                    if line:
                        user_input = line.rstrip('\n\r')
                except KeyboardInterrupt:
                    print(f"{chr(10)}Interrupting...")
                    raise
            elif user_input is None:
                # TTY mode: use select + readchar
                if select.select([sys.stdin], [], [], 0.1)[0]:
                    user_input = get_nonblocking_input()

            if user_input is None:
                # No input from any source, continue waiting
                continue

            if handle_commands(agent, user_input, input_queue, interrupt_event):
                continue

            # Process user input through the agent
            print(f"{chr(10)}Walbert has received your request.")
            print("Press ENTER to interrupt Walbert at any time.")
            try:
                response = agent._generate_response(user_input, interrupt_event)
                if response:
                    print(f"{chr(10)}{response}")
            except Exception as e:
                logger.error(f"Error processing user input: {e}", exc_info=True)
                print(f"{chr(10)}[Error: {e}]")
    except KeyboardInterrupt:
        print(f"{chr(10)}Goodbye!")
        input_queue.put(("exit",))
    except Exception as e:
        logger.error(f"Error in main loop: {e}", exc_info=True)
    finally:
        agent.end_conversation()


def run_autonomous_loop(agent, input_queue, interrupt_event):
    """Run the main autonomous loop with user input support.

    This is the primary entry point for autonomous operation:
    1. Starts llama-server in background
    2. Enters a loop that alternates between:
       - Processing user input (commands, messages, live instructions)
       - Running autonomous cycles (_generate_autonomous)
    3. Handles KeyboardInterrupt for clean shutdown
    """
    try:
        # Start the conversation (starts llama-server, initializes DB, tools, etc.)
        agent.start_conversation()

        # Wait for model to be ready
        while not agent.model_ready:
            time.sleep(0.1)

        print_welcome_message(agent)

        # Show initial prompt immediately
        if sys.stdin.isatty():
            print(">>> ", end="", flush=True)

        last_user_input = None

        while True:
            try:
                # Non-blocking check for user input
                user_input = None

                # 1. Check for file-based input (headless mode)
                if os.path.exists('input.txt'):
                    try:
                        with open('input.txt', 'r', encoding='utf-8') as f:
                            user_input = f.read().strip()
                        os.remove('input.txt')
                    except Exception:
                        pass

                # 2. Check for messages from the input queue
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
                        print(f"\n\n\n>>> ", end="", flush=True)
                        continue
                    last_user_input = msg  # type: ignore[assignment]
                    agent._log_block_received("user_input", msg)
                    agent.state.append_block("user_input", msg)
                    response = agent._generate_response(msg, interrupt_event)
                    if response:
                        print(f"\n{response}")
                    print(f"\n\n\n>>> ", end="", flush=True)
                    continue

                # 3. If waiting for user, block until input arrives (queue or stdin)
                if agent.waiting_for_user:
                    # If we got a queue message, process it
                    if items is not None:
                        msg_type, msg = items
                        agent.waiting_for_user = False
                        if msg_type == "exit":
                            agent.end_conversation()
                            return
                        if msg_type == "user_input":
                            if msg == last_user_input:
                                print(f"\n\n\n>>> ", end="", flush=True)
                                agent.waiting_for_user = False
                                continue
                            last_user_input = msg
                            agent.state.append_block("user_input", msg)
                            response = agent._generate_response(msg, interrupt_event)
                            if response:
                                print(f"\n{response}")
                            print(f"\n\n\n>>> ", end="", flush=True)
                    elif sys.stdin.isatty():
                        # TTY mode: read interactively from stdin
                        try:
                            raw = get_nonblocking_input("")
                        except KeyboardInterrupt:
                            print("\nGoodbye!")
                            agent.end_conversation()
                            return
                        if raw.strip():
                            agent.waiting_for_user = False
                            last_user_input = raw.strip()
                            agent.state.append_block("user_input", raw.strip())
                            response = agent._generate_response(raw.strip(), interrupt_event)
                            if response:
                                print(f"\n{response}")
                            print(f"\n\n\n>>> ", end="", flush=True)
                    else:
                        # Non-TTY: block on queue
                        msg_type, msg = input_queue.get()
                        agent.waiting_for_user = False
                        if msg_type == "exit":
                            agent.end_conversation()
                            return
                        if msg_type == "user_input":
                            if msg == last_user_input:
                                print(f"\n\n\n>>> ", end="", flush=True)
                                agent.waiting_for_user = False
                                continue
                            last_user_input = msg
                            agent.state.append_block("user_input", msg)
                            response = agent._generate_response(msg, interrupt_event)
                            if response:
                                print(f"\n{response}")
                            print(f"\n\n\n>>> ", end="", flush=True)

                else:
                    # Autonomous mode — non-blocking poll
                    if agent.comms is not None:
                        pending_msgs = agent.comms.get_pending_messages()
                        for msg in pending_msgs:
                            agent.state.append_block(
                                "peer_message_received", json.dumps(msg)
                            )
                            agent.logger.info(
                                f"Processed peer message from {msg['peer_ip']}"
                            )
                            if msg["peer_ip"] in agent._pending_peer_responses:
                                agent._pending_peer_responses.remove(
                                    msg["peer_ip"]
                                )

                    if last_user_input is not None:
                        agent._generate_autonomous(
                            last_user_input, interrupt_event
                        )
                        time.sleep(agent.AUTONOMOUS_LOOP_DELAY)
                        # Show prompt after autonomous cycle returns
                        if sys.stdin.isatty():
                            print(">>> ", end="", flush=True)
                    else:
                        # Idle — no user input yet, poll stdin
                        if sys.stdin.isatty():
                            if select.select([sys.stdin], [], [], 0.5)[0]:
                                try:
                                    raw = get_nonblocking_input("")
                                except KeyboardInterrupt:
                                    print("\nGoodbye!")
                                    agent.end_conversation()
                                    return
                                if raw.strip():
                                    last_user_input = raw.strip()
                                    agent._log_block_received("user_input", raw.strip())
                                    agent.state.append_block("user_input", raw.strip())
                                    response = agent._generate_response(raw.strip(), interrupt_event)
                                    if response:
                                        print(f"\n{response}")
                                    print(f"\n\n\n>>> ", end="", flush=True)
                        else:
                            # Non-TTY: block on queue
                            try:
                                items = input_queue.get(timeout=1)
                                msg_type = items[0]
                                msg = items[1] if len(items) > 1 else None
                                if msg_type == "exit":
                                    agent.end_conversation()
                                    return
                                if msg_type == "user_input" and msg:
                                    last_user_input = msg
                                    agent._log_block_received("user_input", msg)
                                    agent.state.append_block("user_input", msg)
                                    response = agent._generate_response(msg, interrupt_event)
                                    if response:
                                        print(f"\n{response}")
                                    print(f"\n\n\n>>> ", end="", flush=True)
                            except queue.Empty:
                                pass
                        time.sleep(0.1)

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

    except KeyboardInterrupt:
        print(f"{chr(10)}Goodbye!")
        input_queue.put(("exit",))
    except Exception as e:
        logger.error(f"Error in main loop: {e}", exc_info=True)
    finally:
        agent.end_conversation()


def main():
    """Main entry point"""
    # Initialize logging
    os.makedirs('instance', exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler('instance/walbert.log')
        ]
    )

    config = load_config()
    log_level = getattr(logging, config.log_level.upper(), logging.INFO)
    logger.setLevel(log_level)

    # Create input/output queue and interrupt event
    input_queue = queue.Queue()
    interrupt_event = threading.Event()

    # Create agent
    agent = WalbertAgent(config, input_queue=input_queue)

    # Run the autonomous loop (starts llama-server, handles user input + autonomous operation)
    run_autonomous_loop(agent, input_queue, interrupt_event)


if __name__ == "__main__":
    main()
