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
                walbert_port=config_data.get('walbert_port', 8081),
                udp_port=config_data.get('udp_port', 9999),
                bluetooth_device=config_data.get('bluetooth_device', None),
                be_presbyterian=bool(config_data.get('be_presbyterian', True)),
                peer_communication_enabled=bool(config_data.get('peer_communication_enabled', False)),
                python_execution_enabled=bool(config_data.get('python_execution_enabled', False)),
                bash_execution_enabled=bool(config_data.get('bash_execution_enabled', False)),
                user_input_timeout=int(config_data.get('user_input_timeout', 60)),
                # AI-Builder patterns
                max_context_tokens=int(config_data.get('max_context_tokens', 0)),
                max_output_tokens=int(config_data.get('max_output_tokens', 0)),
                max_tool_result_length=int(config_data.get('max_tool_result_length', 10000)),
                custom_endpoint_url=config_data.get('custom_endpoint_url', ''),
                custom_api_key=config_data.get('custom_api_key', ''),
                custom_model_name=config_data.get('custom_model_name', ''),
                custom_verify_ssl=config_data.get('custom_verify_ssl', True),
                timeout=int(config_data.get('timeout', 300)),
                max_steps=int(config_data.get('max_steps', 50)),
                )
    except FileNotFoundError:
        logger.error("instance/config.json not found")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Error loading config: {e}")
        sys.exit(1)


def get_nonblocking_input(prompt: str = ">>>>> ") -> str:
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
    print("Type input and press Enter...") # Provide clearer feedback for interactive mode
    
    while True:
        # Wait for data on stdin with a short timeout
        ready, _, _ = select.select([sys.stdin], [], [], 0.01)
        if not ready:
            continue
            
        try:
            char = sys.stdin.read(1)
        except Exception:
            # Handle potential read errors
            break

        if not char:
            continue
            
        if char == '\n':  # Enter key
            break
        elif char == '\x03':  # Ctrl+C
            raise KeyboardInterrupt
        elif char in ('\x7f', '\x08'):  # Backspace
            if user_input:
                user_input.pop()
                # Print backspace sequence and space to erase character
                print('\b \b', end='', flush=True)
            continue
        else:
            user_input.append(char)
            print(char, end='', flush=True)  # Echo the character
            
    return ''.join(user_input)


def print_welcome_message(agent):
    # Print welcome message and ASCII art
    print(r"""
 ___            ___
\   \          /   \
\__   \        /  __/
_\   \      /  __/
 \___\______/   __/
     \_       _/
       | @ @  \_
       |
     _/     /\
    /o)  (o/\ \_
    \_____/ /
      \____/
              """)

    print("Welcome to Walbert! The local-first AI agent.")
    print("Available commands:")
    print("- exit/quit: Exit the program")
    print("- python on/off: Toggle Python execution")
    print("- bash on/off: Toggle Bash execution")
    print("- peer on/off: Toggle peer communication")
    print("- log on/off: Toggle raw block output to console")
    print("- tools on/off: Toggle tool calling")
    print("- live_instruction <text>: Send a live instruction to the agent while it runs")
    print("- show self_awareness: View consolidated identity, goals, and blockers")
    print("- show user_awareness: View user awareness")
    print("- show user_directive: View user directive")
    print("- show peer_awareness: View awareness of active peers")
    print("- show schema: View database schema")
    print("- list tools: List all available tools")
    print("- pip_install <package>: Install a Python package in the main environment")
    print("- help: Show these options again")
    print("- Any other input will be treated as a request to Walbert")
    print(f"{chr(10)}Status: Python={'ON' if agent.config.python_execution_enabled else 'OFF'}, Bash={'ON' if agent.config.bash_execution_enabled else 'OFF'}, Peer={'ON' if agent.config.peer_communication_enabled else 'OFF'}, Tools={'ON' if agent.tools_enabled else 'OFF'}, Waiting_For_User={'YES' if agent.waiting_for_user else 'NO'}")
    print("")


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

            if user_input.lower() in ['exit', 'quit']:
                input_queue.put(("exit",))
                break
            elif user_input.lower() == 'help':
                print_welcome_message(agent)
            elif user_input.lower() == 'python on':
                agent.config.python_execution_enabled = True
                print(f"{chr(10)}Python execution enabled.")
            elif user_input.lower() == 'python off':
                agent.config.python_execution_enabled = False
                print(f"{chr(10)}Python execution disabled.")
            elif user_input.lower() == 'bash on':
                agent.config.bash_execution_enabled = True
                print(f"{chr(10)}Bash execution enabled.")
            elif user_input.lower() == 'bash off':
                agent.config.bash_execution_enabled = False
                print(f"{chr(10)}Bash execution disabled.")
            elif user_input.lower() == 'peer on':
                agent.enable_peer_communication()
            elif user_input.lower() == 'peer off':
                agent.disable_peer_communication()
            elif user_input.lower() == 'log on':
                agent.print_raw = True
                print(f"{chr(10)}Raw log output enabled. All block executions will be printed.")
            elif user_input.lower() == 'log off':
                agent.print_raw = False
                print(f"{chr(10)}Raw log output disabled. Only console responses will be shown.")
            elif user_input.lower() == 'tools on':
                agent.tools_enabled = True
                print(f"{chr(10)}Tool calling enabled.")
            elif user_input.lower() == 'tools off':
                agent.tools_enabled = False
                print(f"{chr(10)}Tool calling disabled.")
            elif user_input.lower().startswith('live_instruction '):
                instruction = user_input[len('live_instruction '):].strip()
                if instruction and agent.status_dir:
                    from walbert.status_file import set_pending_live_instruction
                    set_pending_live_instruction(agent.status_dir, instruction)
                    print(f"{chr(10)}Live instruction sent: {instruction[:100]}...")
                else:
                    print(f"{chr(10)}No live instruction directory available or instruction too long.")
            elif user_input.lower() == 'show user_awareness':
                if hasattr(agent, 'state') and agent.state:
                    _paged_output(f"--- AWARENESS ---\n{agent.state._user_awareness}\n--- END ---")
                else:
                    print(f"{chr(10)}No awareness data available yet.")
            elif user_input.lower() == 'show ultimate_task':
                if hasattr(agent, 'state') and agent.state:
                    _paged_output(f"--- ULTIMATE_TASK ---\n{agent.state._ultimate_task}\n--- END ---")
                else:
                    print(f"{chr(10)}No ultimate task data available yet.")
            elif user_input.lower() == 'show immediate_task':
                if hasattr(agent, 'state') and agent.state:
                    _paged_output(f"--- IMMEDIATE_TASK ---\n{agent.state._immediate_task}\n--- END ---")
                else:
                    print(f"{chr(10)}No immediate task data available yet.")
            elif user_input.lower() == 'show impediment':
                if hasattr(agent, 'state') and agent.state:
                    _paged_output(f"--- IMPEDIMENT ---\n{agent.state._impediment}\n--- END ---")
                else:
                    print(f"{chr(10)}No impediment data available yet.")
            elif user_input.lower() == 'show user_directive':
                if hasattr(agent, 'state') and agent.state:
                    _paged_output(f"--- USER DIRECTIVE ---\n{agent.state._user_directive}\n--- END ---")
                else:
                    print(f"{chr(10)}No user directive data available yet.")
            elif user_input.lower() == 'show schema':
                if hasattr(agent, 'state') and agent.state:
                    _paged_output(f"--- DB SCHEMA ---\n{agent.state.db_schema}\n--- END ---")
                else:
                    print(f"{chr(10)}No schema data available yet.")
            elif user_input.lower() == 'list tools':
                if hasattr(agent, 'tools') and agent.tools:
                    tools_text = agent.tools.to_prompt_format()
                    _paged_output(tools_text)
                else:
                    print(f"{chr(10)}Tools not initialized.")
            elif user_input.lower().startswith('pip_install '):
                package = user_input[12:].strip()
                if package:
                    agent._install_python_package(package)
                    print(f"{chr(10)}Package installation command executed.")
            elif user_input == "":
                # Empty line from user, ignore it
                continue
            else:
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
        agent.shutdown()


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

        last_user_input = None

        while True:
            try:
                # Check for live instructions (AI-Builder pattern)
                live_instruction = agent._check_live_instructions()
                if live_instruction:
                    agent.logger.info(
                        f"Processing live instruction: {live_instruction[:100]}..."
                    )
                    agent.state.append_block("live_instruction", live_instruction)
                    agent._generate_response(live_instruction, interrupt_event)
                    print(f"\n\n\n>>>>> ", end="", flush=True)
                    continue

                # Non-blocking check for user input
                try:
                    items = input_queue.get_nowait()
                    msg_type = items[0]
                    msg = items[1] if len(items) > 1 else None
                except queue.Empty:
                    msg_type = None
                    msg = None

                if msg_type == "exit":
                    agent.end_conversation()
                    return

                if msg_type == "user_input":
                    if msg == last_user_input:
                        print(f"\n\n\n>>>>> ", end="", flush=True)
                        continue
                    last_user_input = msg  # type: ignore[assignment]
                    agent._log_block_received("user_input", msg)
                    agent.state.append_block("user_input", msg)
                    agent._generate_response(msg, interrupt_event)
                    print(f"\n\n\n>>>>> ", end="", flush=True)
                    continue

                if agent.waiting_for_user:
                    # Check for user input response via status.json
                    user_answer = agent._check_user_input_response()
                    if user_answer:
                        agent.logger.info("User responded to pending input")
                        agent.state.append_block("user_response", user_answer)
                        agent._generate_response(user_answer, interrupt_event)
                        print(f"\n\n\n>>>>> ", end="", flush=True)
                        continue

                    # Block until user input arrives
                    msg_type, msg = input_queue.get()
                    agent.waiting_for_user = False
                    if msg_type == "exit":
                        agent.end_conversation()
                        return
                    if msg_type == "user_input":
                        if msg == last_user_input:
                            print(f"\n\n\n>>>>> ", end="", flush=True)
                            agent.waiting_for_user = False
                            continue
                        last_user_input = msg
                        agent.state.append_block("user_input", msg)
                        agent._generate_response(msg, interrupt_event)
                        print(f"\n\n\n>>>>> ", end="", flush=True)
                else:
                    # Autonomous mode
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
                    else:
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
        agent.shutdown()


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
