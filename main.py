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


def print_welcome_message(agent):
    print(r"""
 ___            ___
\   \          /   \
\___ \        /   __/
 \   \      /    __/
 \___\______/  __/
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
    print()
    status = f"Peer: {'ON' if agent.config.peer_communication_enabled else 'OFF'} | Tools: {'ON' if agent.tools_enabled else 'OFF'} | Log: {'ON' if agent.print_raw else 'OFF'} | Mode: {'autonomous' if not agent.waiting_for_user else 'waiting'}"
    print(status)
    print()


def handle_commands(agent, user_input, input_queue):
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
        print(f"\nTool calls enabled.")
        return True
    elif cmd in ('tools off', 'tools: off'):
        agent.tools_enabled = False
        print(f"\nTool calls disabled.")
        return True
    elif cmd in ('peer on', 'peer: on'):
        if agent.comms is None:
            print(f"\nPeer communication not enabled in config.")
        else:
            agent.comms.start()
            print(f"\nPeer communication enabled.")
        return True
    elif cmd in ('peer off', 'peer: off'):
        if agent.comms is not None:
            agent.comms.stop()
            print(f"\nPeer communication disabled.")
        return True
    elif cmd in ('log on', 'log: on'):
        agent.print_raw = True
        print(f"\nRaw log output enabled. All block executions will be printed.")
        return True
    elif cmd in ('log off', 'log: off'):
        agent.print_raw = False
        print(f"\nRaw log output disabled. Only console responses will be shown.")
        return True
    return False


def run_autonomous_loop(agent, input_queue, interrupt_event):
    """Run the main autonomous loop with user input support.

    User input model: the console prints ">>> ", reads a line from stdin,
    writes it to input.txt, and the loop picks it up from there.
    """
    try:
        # Start the conversation (starts llama-server, initializes DB, tools, etc.)
        agent.start_conversation()

        # Wait for model to be ready
        while not agent.model_ready:
            time.sleep(0.1)

        print_welcome_message(agent)
        print(">>> ", end="", flush=True)

        last_user_input = None

        while True:
            try:
                # --- Read user input from input.txt (written by the console below) ---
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
                    if response:
                        print(response)
                    print(f"\n>>> ", end="", flush=True)
                    continue

                # --- If waiting for user, block until input arrives (queue) ---
                if agent.waiting_for_user:
                    if items is not None:
                        msg_type, msg = items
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
                            if response:
                                print(response)
                            print(f"\n>>> ", end="", flush=True)
                    else:
                        # Non-TTY: block on queue
                        msg_type, msg = input_queue.get()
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
                            if response:
                                print(response)
                            print(f"\n>>> ", end="", flush=True)

                else:
                    # --- Autonomous mode ---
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

                    # Brief pause before next poll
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
        print(f"\nGoodbye!")
        input_queue.put(("exit",))
    except Exception as e:
        logger.error(f"Error in main loop: {e}", exc_info=True)
    finally:
        agent.end_conversation()


def main():
    """Main entry point.

    Console loop: reads lines from stdin. Commands (exit, help, tools,
    peer, log) are intercepted and handled directly. Everything else
    is written to input.txt for the autonomous loop to pick up.
    """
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

    # Start the autonomous loop in a background thread
    agent_thread = threading.Thread(
        target=run_autonomous_loop,
        args=(agent, input_queue, interrupt_event),
        daemon=True,
    )
    agent_thread.start()

    # Wait for the background thread to print the welcome message
    # (it prints >>> after the welcome, so we just wait for it to be ready)
    while not agent.model_ready:
        time.sleep(0.05)

    # Console input loop: read lines from stdin
    # Commands are intercepted before writing to input.txt
    try:
        while True:
            line = sys.stdin.readline()
            if not line:
                break
            line = line.rstrip('\n\r')
            stripped = line.strip()

            if not stripped:
                continue

            # Check for special commands (handled by foreground, not sent to LLM)
            if handle_commands(agent, stripped, input_queue):
                continue

            # Not a command — write to input.txt for Walbert to process
            with open('input.txt', 'w', encoding='utf-8') as f:
                f.write(stripped)

    except KeyboardInterrupt:
        pass
    finally:
        input_queue.put(("exit",))
        agent_thread.join(timeout=10)


if __name__ == "__main__":
    main()
