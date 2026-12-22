#!/usr/bin/env python3
"""
walbert_peer — Standalone Walbert peer impersonator.

Discovers Walbert instances on the local network and lets you send
messages to them as if you were another Walbert agent.

Protocol: line-based TCP (newline-delimited).
  Handshake:   WALBERT_HANDSHAKE\n  →  WALBERT_CONFIRM\n
  Message:     <any text>\n  →  {"status":"ok","message":"..."}\n

Usage:
  python walbert_peer.py              # interactive mode
  python walbert_peer.py --scan-only  # scan and list peers, then exit
  python walbert_peer.py --host 0.0.0.0 --port 9090  # custom listen address
"""

import socket
import sys
import json
import time
import threading
import argparse
import ipaddress
import os
from typing import Dict

HANDSHAKE = "WALBERT_HANDSHAKE"
HANDSHAKE_RESP = "WALBERT_CONFIRM"
DEFAULT_PORT = 8091
SCAN_TIMEOUT = 0.3

# ── Colors (terminal only) ────────────────────────────────────────────
try:
    _term = sys.stdout.isatty()
    if _term:
        RED, GREEN, YELLOW, CYAN, MAGENTA, BOLD, DIM, RESET = (
            "\033[91m", "\033[92m", "\033[93m", "\033[96m",
            "\033[95m", "\033[1m", "\033[2m", "\033[0m",
        )
    else:
        RED = GREEN = YELLOW = CYAN = MAGENTA = BOLD = DIM = RESET = ""
except Exception:
    RED = GREEN = YELLOW = CYAN = MAGENTA = BOLD = DIM = RESET = ""


# ── Peer Scanner ──────────────────────────────────────────────────────
class PeerScanner:
    """Scans the local /24 subnet for Walbert instances."""

    def __init__(self, port=DEFAULT_PORT, timeout=SCAN_TIMEOUT):
        self.port = port
        self.timeout = timeout
        self.local_ip = self._get_local_ip()
        self.network = self._get_network()

    @staticmethod
    def _get_local_ip():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            try:
                import socket as _socket
                ip_list = _socket.gethostbyname_ex(_socket.gethostname())[2]
                for ip in ip_list:
                    if not ip.startswith("127."):
                        return ip
            except Exception:
                pass
        return "0.0.0.0"

    def _get_network(self):
        if self.local_ip == "0.0.0.0":
            return None
        try:
            net = ipaddress.IPv4Network(f"{self.local_ip}/24", strict=False)
            return net
        except Exception:
            return None

    def scan(self, max_ips=254):
        """Return list of (ip, port) tuples for discovered peers."""
        if not self.network:
            print(f"{YELLOW}Could not determine local network.{RESET}")
            return []

        ips = []
        # Always scan the local IP itself (self-scanning for own instance)
        if self.local_ip != "0.0.0.0":
            ips.append(self.local_ip)
        for i in range(1, 255):
            ip = str(self.network.network_address + i)
            if ip == self.local_ip:
                continue
            ips.append(ip)
            if len(ips) >= max_ips:
                break

        found = []
        threads = []
        lock = threading.Lock()

        def probe(ip):
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(self.timeout)
                s.connect((ip, self.port))
                s.sendall((HANDSHAKE + "\n").encode())
                resp = s.recv(1024).decode().strip()
                s.close()
                if resp == HANDSHAKE_RESP:
                    with lock:
                        found.append(ip)
            except Exception:
                pass

        for ip in ips:
            t = threading.Thread(target=probe, args=(ip,), daemon=True)
            t.start()
            threads.append(t)

        deadline = time.time() + len(ips) * self.timeout + 3
        while time.time() < deadline:
            alive = [t for t in threads if t.is_alive()]
            if not alive:
                break
            time.sleep(0.1)

        for t in threads:
            t.join(timeout=1)

        return found


# ── TCP Listener ──────────────────────────────────────────────────────
class PeerListener:
    """Listens for incoming peer messages (like Walbert's NetworkManager)."""

    def __init__(self, host="0.0.0.0", port=DEFAULT_PORT):
        self.host = host
        self.port = port
        self.running = False
        self.sock = None
        self._next_seq: Dict[str, int] = {}  # per-peer sequencing

    def start(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((self.host, self.port))
        self.sock.listen(5)
        self.sock.settimeout(1.0)
        self.running = True
        threading.Thread(target=self._accept_loop, daemon=True).start()

    def _accept_loop(self):
        while self.running:
            try:
                client, addr = self.sock.accept()
                threading.Thread(
                    target=self._handle_client, args=(client, addr),
                    daemon=True,
                ).start()
            except socket.timeout:
                continue
            except OSError:
                break

    def _handle_client(self, client, addr):
        try:
            client.settimeout(10.0)
            data = b""
            while True:
                chunk = client.recv(4096)
                if not chunk:
                    break
                data += chunk
                if b"\n" in data:
                    break

            if not data:
                return

            raw = data.decode().strip()

            if raw == HANDSHAKE:
                client.sendall((HANDSHAKE_RESP + "\n").encode())
                return

            # Check for sequenced message envelope
            if raw.startswith("{"):
                try:
                    envelope = json.loads(raw)
                    if "_walbert_seq" in envelope:
                        seq = envelope.get("_walbert_seq", 0)
                        message = envelope.get("message", raw)
                        seq_num = self._next_seq.get(addr[0], 0)
                        if seq == seq_num:
                            self._next_seq[addr[0]] = seq_num + 1
                            resp = {"status": "ok", "seq": seq, "next_expected": seq_num + 1}
                            print(f"\n{CYAN}── peer message from {addr[0]} [seq={seq}] ──{RESET}")
                            print(f"  {BOLD}{message[:200]}{RESET}")
                            if len(message) > 200:
                                print(f"  {DIM}... ({len(message)} chars total){RESET}")
                        elif seq < seq_num:
                            resp = {"status": "ok"}  # already processed
                        else:
                            resp = {"status": "pending", "processed_up_to": seq_num - 1, "waiting_for": seq_num, "received_seq": seq}
                            print(f"\n{YELLOW}── seq gap from {addr[0]}: got {seq}, expected {seq_num} ──{RESET}")
                        client.sendall((json.dumps(resp) + "\n").encode())
                        return
                except json.JSONDecodeError:
                    pass

            # Legacy: treat as unsequenced message
            msg = json.loads(raw) if raw.startswith("{") else {"type": "message", "content": raw}
            msg["from"] = addr[0]
            msg["timestamp"] = time.time()
            print(f"\n{CYAN}── peer message from {addr[0]} ──{RESET}")
            print(f"  {BOLD}{msg.get('type', 'message')}{RESET}: {msg.get('content', msg.get('data', raw))}")
            print(f"  {DIM}at {time.strftime('%H:%M:%S')}{RESET}")

            resp = json.dumps({
                "status": "ok",
                "message": "Received by walbert_peer impersonator",
                "timestamp": time.time(),
            })
            client.sendall((resp + "\n").encode())
        except Exception as e:
            pass
        finally:
            try:
                client.close()
            except Exception:
                pass

    def stop(self):
        self.running = False
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass


# ── Message Sender ────────────────────────────────────────────────────
def send_to_peer(peer_ip, message, port=DEFAULT_PORT, timeout=10):
    """Send a message to a peer and return the response."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((peer_ip, port))
        sock.sendall((message + "\n").encode())
        resp = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            resp += chunk
            if b"\n" in resp:
                break
        text = resp.decode().strip()
        try:
            data = json.loads(text)
            return data.get("message", text)
        except json.JSONDecodeError:
            return text
    except Exception as e:
        return f"Failed: {e}"
    finally:
        sock.close()


# ── Interactive Console ───────────────────────────────────────────────
def interactive_mode(peers, listener, port):
    """Drop into an interactive console for sending messages to peers."""
    print(f"\n{GREEN}walbert_peer — interactive mode{RESET}")
    print(f"{DIM}Listening on 0.0.0.0:{port} for incoming messages{RESET}\n")

    if peers:
        print(f"{BOLD}Discovered peers:{RESET}")
        for i, ip in enumerate(peers, 1):
            print(f"  {i}. {CYAN}{ip}:{port}{RESET}")
        print()
    else:
        print(f"{YELLOW}No peers discovered on this network.{RESET}\n")

    commands = {
        "help": "Show this help",
        "scan": "Scan for new peers",
        "send <N> <msg>": "Send message to peer N",
        "send <ip> <msg>": "Send message to IP directly",
        "list": "List known peers",
        "quit": "Exit",
    }

    print(f"{BOLD}Commands:{RESET}")
    for cmd, desc in commands.items():
        print(f"  {cmd:25s} {desc}")
    print()

    while True:
        try:
            line = input(f"{BOLD}walbert_peer >>> {RESET}").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not line:
            continue

        parts = line.split(None, 2)
        cmd = parts[0].lower()

        if cmd in ("quit", "exit", "q"):
            break

        if cmd == "help":
            for c, d in commands.items():
                print(f"  {c:25s} {d}")

        elif cmd == "scan":
            print(f"{DIM}Scanning...{RESET}")
            scanner = PeerScanner(port=port)
            new_peers = scanner.scan()
            for ip in new_peers:
                if ip not in peers:
                    peers.append(ip)
            print(f"{GREEN}Found {len(new_peers)} peer(s){RESET}")
            for ip in new_peers:
                print(f"  {CYAN}{ip}:{port}{RESET}")

        elif cmd == "list":
            if peers:
                print(f"{BOLD}Known peers:{RESET}")
                for i, ip in enumerate(peers, 1):
                    print(f"  {i}. {CYAN}{ip}:{port}{RESET}")
            else:
                print(f"{YELLOW}No peers known. Run 'scan' to discover.{RESET}")

        elif cmd == "send":
            if len(parts) < 3:
                print(f"{YELLOW}Usage: send <peer> <message>{RESET}")
                continue

            target = parts[1]
            message = parts[2]

            # Resolve target to IP
            if target.isdigit():
                idx = int(target) - 1
                if 0 <= idx < len(peers):
                    peer_ip = peers[idx]
                else:
                    print(f"{YELLOW}Peer index out of range (1-{len(peers)}){RESET}")
                    continue
            else:
                peer_ip = target

            print(f"{DIM}Sending to {peer_ip}...{RESET}")
            resp = send_to_peer(peer_ip, message, port=port)
            print(f"{GREEN}Response:{RESET} {resp}")

        else:
            print(f"{YELLOW}Unknown command: {cmd}. Type 'help' for options.{RESET}")


# ── Main ──────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="walbert_peer — Standalone Walbert peer impersonator"
    )
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT,
        help=f"Port to listen on (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--scan-only", action="store_true",
        help="Only scan for peers and exit",
    )
    parser.add_argument(
        "--host", default="0.0.0.0",
        help="Host to bind to (default: 0.0.0.0)",
    )
    args = parser.parse_args()

    port = args.port
    host = args.host

    # Scan first
    print(f"{DIM}Scanning for Walbert peers on local network...{RESET}")
    scanner = PeerScanner(port=port)
    peers = scanner.scan()

    if not peers:
        print(f"{YELLOW}No Walbert peers found on the network.{RESET}")
        print(f"  Make sure a Walbert instance is running with peer_communication_enabled=true")
        print(f"  on the same network, listening on port {port}.")
        sys.exit(0)

    print(f"\n{GREEN}Found {len(peers)} Walbert peer(s):{RESET}")
    for ip in peers:
        print(f"  {CYAN}{ip}:{port}{RESET}")

    if args.scan_only:
        sys.exit(0)

    # Start listener so we can receive messages too
    listener = PeerListener(host=host, port=port)
    listener.start()
    print(f"\n{DIM}Listening for incoming messages on 0.0.0.0:{port}{RESET}")

    # Interactive loop
    interactive_mode(peers, listener, port)

    listener.stop()


if __name__ == "__main__":
    main()
