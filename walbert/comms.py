"""
Network communication module for Walbert-to-Walbert interaction.
Uses TCP-based IP scanning and handshake negotiation for peer discovery.

Sequenced message protocol:
  Messages carry an incrementing seq number per sender.
  The receiver only processes messages in order — if a gap is detected,
  it responds with a "pending" status so the sender knows the receiver
  is still working through earlier messages.
"""
import socket
import threading
import json
import logging
import time
from typing import List, Optional, Dict, Any

logger = logging.getLogger('walbert.comms')

# Protocol version marker — distinguishes handshake from sequenced messages
_HANDSHAKE = "WALBERT_HANDSHAKE"
_HANDSHAKE_RESP = "WALBERT_CONFIRM"


class NetworkManager:
    def __init__(self, config):
        self.config = config
        self.host = "0.0.0.0"
        self.port = config.walbert_port
        self.known_peers: Dict[str, int] = {}  # ip:port
        self.peer_last_seen: Dict[str, float] = {}  # ip:timestamp
        self.received_messages: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        self._running = False
        self._tcp_thread = None
        self._scan_thread = None
        self.local_ip = self._get_local_ip()
        self.network_prefix = self._get_network_prefix()
        self.scan_interval = 60  # seconds
        self._discovery_lock = threading.Lock()
        self._last_scan_time = 0
        self._scan_threads: list = []

        # --- Sequencing state ---
        # Per-peer: next expected seq number from that peer
        self._peer_next_seq: Dict[str, int] = {}
        # Per-peer: monotonic counter the sender uses
        self._peer_send_seq: Dict[str, int] = {}

    def _get_local_ip(self) -> Optional[str]:
        """Get the first non-loopback IPv4 address of the machine."""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            local_ip = s.getsockname()[0]
            s.close()
            return local_ip
        except Exception:
            pass
        try:
            hostname = socket.gethostname()
            ip_list = socket.gethostbyname_ex(hostname)[2]
            for ip in ip_list:
                if not ip.startswith('127.'):
                    return ip
        except Exception:
            pass
        logger.warning("Could not determine local IP address, using 0.0.0.0")
        return "0.0.0.0"

    def _get_network_prefix(self) -> str:
        """Extract network prefix (first 3 octets) from local IP."""
        if not self.local_ip or self.local_ip == "0.0.0.0":
            return ""
        parts = self.local_ip.split('.')
        return '.'.join(parts[:3])

    def start(self):
        """Start TCP listener and network scanning threads (non-blocking).

        Performs an initial synchronous scan to immediately discover peers
        on the local network, then continues scanning periodically in the background.
        """
        if self._running:
            logger.warning("NetworkManager is already running")
            return

        self._running = True
        self._tcp_thread = threading.Thread(target=self._listen_tcp, daemon=True)
        self._tcp_thread.start()

        # Run an initial synchronous scan to discover peers immediately
        self._scan_network(max_ips=254, timeout=0.5)

        # Start the periodic scan thread for ongoing discovery
        self._scan_thread = threading.Thread(target=self._periodic_scan, daemon=True)
        self._scan_thread.start()

        logger.info(f"NetworkManager started on port {self.port}")

    def stop(self):
        """Stop network listeners."""
        self._running = False
        if self._tcp_thread:
            self._tcp_thread.join(timeout=2)
        if self._scan_thread:
            self._scan_thread.join(timeout=2)
        logger.info("NetworkManager stopped")

    def _periodic_scan(self):
        """Run network scan periodically.

        Strategy: scan only a subset of IPs per pass (round-robin) to avoid
        blocking the main loop. Each IP gets scanned at least once per cycle.
        """
        scan_count = 0
        while self._running:
            batch_size = min(30, 254)
            self._scan_network(batch_size, timeout=0.3)

            scan_count += 1
            for _ in range(self.scan_interval):
                if not self._running:
                    return
                time.sleep(1)

    def _scan_network(self, max_ips: int = 30, timeout: float = 0.3):
        """Scan a batch of IPs in the local network for Walbert peers."""
        if not self.network_prefix:
            logger.warning("Cannot scan network: no valid local IP")
            return

        with self._discovery_lock:
            unknown_ips = []
            for i in range(1, 255):
                ip = f"{self.network_prefix}.{i}"
                if ip == self.local_ip:
                    continue
                if ip not in self.known_peers:
                    unknown_ips.append(ip)

            batch = unknown_ips[:max_ips]

        if not batch:
            return

        scan_threads = []

        def scan_ip(ip: str):
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(timeout)
                sock.connect((ip, self.port))

                sock.sendall(_HANDSHAKE.encode() + b"\n")
                response = sock.recv(1024).decode().strip()

                if response == _HANDSHAKE_RESP:
                    with self._lock:
                        if ip not in self.known_peers:
                            self.known_peers[ip] = self.port
                            self.peer_last_seen[ip] = time.time()
                            logger.info(f"Discovered Walbert peer at {ip}:{self.port}")
                sock.close()
            except Exception:
                pass

        for ip in batch:
            t = threading.Thread(target=scan_ip, args=(ip,), daemon=True)
            t.start()
            scan_threads.append(t)

        deadline = time.time() + (len(batch) * timeout + 2)
        while time.time() < deadline:
            with self._discovery_lock:
                self._scan_threads = [t for t in self._scan_threads if t.is_alive()]
                self._scan_threads.extend(scan_threads)
            alive = [t for t in scan_threads if t.is_alive()]
            if not alive:
                break
            time.sleep(0.1)
        for t in scan_threads:
            t.join(timeout=1)

    def _listen_tcp(self):
        """Listen for TCP request/response messages."""
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            server.bind((self.host, self.port))
        except OSError as e:
            logger.error(f"TCP bind failed: {e}")
            return

        server.listen(5)
        server.settimeout(1.0)

        while self._running:
            try:
                client, addr = server.accept()
                threading.Thread(
                    target=self._handle_client,
                    args=(client, addr),
                    daemon=True
                ).start()
            except socket.timeout:
                continue
            except Exception as e:
                if self._running:
                    logger.error(f"TCP accept error: {e}")
        server.close()

    def _make_json_response(self, status: str, extra: Optional[Dict[str, Any]] = None) -> str:
        """Build a JSON response string."""
        resp = {"status": status, "timestamp": time.time()}
        if extra:
            resp.update(extra)
        return json.dumps(resp)

    def _handle_client(self, client: socket.socket, addr: tuple):
        """Handle incoming TCP request/response.

        Line-based protocol:
          Handshake:   WALBERT_HANDSHAKE\n  →  WALBERT_CONFIRM\n
          Message:     <JSON envelope>\n  →  <JSON response>\n

        Sequenced protocol:
          Sender envelope: {"_walbert_seq": N, "peer_ip": "X", "message": "..."}
          Receiver tracks _peer_next_seq per sender.
          - seq == next_expected: process, respond "ok"
          - seq < next_expected:  already processed, respond "ok" (idempotent)
          - seq > next_expected:  gap detected, respond "pending"
        """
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

            raw_message = data.decode().strip()

            # Handle handshake
            if raw_message == _HANDSHAKE:
                client.sendall(_HANDSHAKE_RESP.encode() + b"\n")
                with self._lock:
                    if addr[0] not in self.known_peers:
                        self.known_peers[addr[0]] = self.port
                        self.peer_last_seen[addr[0]] = time.time()
                        logger.info(f"Added peer from handshake: {addr[0]}:{self.port}")
                return

            # Try to parse as a sequenced message envelope
            try:
                envelope = json.loads(raw_message)
                if isinstance(envelope, dict) and "_walbert_seq" in envelope:
                    self._handle_sequenced_message(envelope, addr, client)
                    return
            except (json.JSONDecodeError, ValueError):
                pass

            # Legacy: unstructured message (no sequencing) — treat as seq 0
            with self._lock:
                self.received_messages.append({
                    "peer_ip": addr[0],
                    "data": raw_message,
                    "timestamp": time.time()
                })

            client.sendall(self._make_json_response("ok").encode() + b"\n")

        except Exception as e:
            logger.debug(f"Client handling error from {addr}: {e}")
        finally:
            try:
                client.close()
            except Exception:
                pass

    def _handle_sequenced_message(self, envelope: Dict[str, Any], addr: tuple, client: socket.socket):
        """Handle a sequenced message envelope with backpressure.

        The sender includes _walbert_seq (int), peer_ip (str), and message (str).
        We enforce in-order processing: if a gap is detected, we respond
        with a "pending" status so the sender knows the receiver is still
        working through earlier messages.
        """
        sender_ip = addr[0]
        sender_seq = envelope.get("_walbert_seq", 0)
        raw_message = envelope.get("message", "")
        msg_peer_ip = envelope.get("peer_ip", sender_ip)

        with self._lock:
            next_seq = self._peer_next_seq.get(sender_ip, 0)

            if sender_seq < next_seq:
                # Already processed — idempotent
                logger.debug(f"Duplicate seq {sender_seq} from {sender_ip} (expected {next_seq})")
                client.sendall(self._make_json_response("ok").encode() + b"\n")
                return

            if sender_seq > next_seq:
                # Gap detected — sender is ahead, we're still processing earlier messages
                logger.info(
                    f"Gap from {sender_ip}: got seq={sender_seq}, "
                    f"next_expected={next_seq}. Still processing {next_seq - sender_seq} message(s)."
                )
                resp = self._make_json_response(
                    "pending",
                    {
                        "processed_up_to": next_seq - 1,
                        "waiting_for": next_seq,
                        "received_seq": sender_seq,
                    }
                )
                client.sendall(resp.encode() + b"\n")
                return

            # sender_seq == next_seq — in order, process it
            self._peer_next_seq[sender_ip] = next_seq + 1
            self.received_messages.append({
                "peer_ip": msg_peer_ip,
                "data": raw_message,
                "timestamp": time.time(),
                "seq": sender_seq,
            })

        logger.info(f"Processed seq={sender_seq} from {sender_ip}: {raw_message[:100]}")
        client.sendall(self._make_json_response("ok", {
            "seq": sender_seq,
            "next_expected": next_seq + 1,
        }).encode() + b"\n")

    def send_to_peer(self, peer_ip: str, message: str, port: Optional[int] = None, retries: int = 3) -> Optional[str]:
        """Send a raw message string to a specific peer and wait for response.

        Wraps the message in a sequenced envelope with an incrementing
        _walbert_seq counter. If the peer responds "pending", the caller
        gets that response and can decide to retry later.
        """
        target_port = port or self.known_peers.get(peer_ip)
        if not target_port:
            logger.warning(f"No known port for peer {peer_ip}, using default {self.port}")
            target_port = self.port

        for attempt in range(retries):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(10.0)
            try:
                sock.connect((peer_ip, target_port))

                # Build sequenced envelope
                with self._lock:
                    seq = self._peer_send_seq.get(peer_ip, 0) + 1
                    self._peer_send_seq[peer_ip] = seq

                envelope = {
                    "_walbert_seq": seq,
                    "peer_ip": peer_ip,
                    "message": message,
                }
                sock.sendall(json.dumps(envelope).encode() + b"\n")

                response_data = b""
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    response_data += chunk
                    if b"\n" in response_data:
                        break

                response = response_data.decode().strip()
                logger.info(f"Received response from {peer_ip}:{target_port}: {response[:200]}")
                
                # Handle "pending" response automatically
                if response.startswith('{"status": "pending"'):
                    logger.info(f"Peer {peer_ip} returned pending. Retrying in {2**attempt}s...")
                    time.sleep(2**attempt)
                    continue

                return response

            except Exception as e:
                if attempt == retries - 1:
                    logger.error(f"Failed to send to {peer_ip}:{target_port} after {retries} attempts: {e}")
                    return None
                time.sleep(1)
            finally:
                sock.close()
        return None

    def get_pending_messages(self) -> List[Dict[str, Any]]:
        """Get and clear all pending received messages."""
        with self._lock:
            pending = self.received_messages.copy()
            self.received_messages.clear()
        return pending

    def get_peer_list(self) -> List[str]:
        """Get list of all known peer IP addresses."""
        with self._lock:
            return list(self.known_peers.keys())

    def cleanup_peers(self, timeout: int = 30):
        """Remove peers that haven't been seen for `timeout` seconds."""
        current_time = time.time()
        with self._lock:
            stale_peers = [
                ip for ip, last_seen in self.peer_last_seen.items()
                if current_time - last_seen > timeout
            ]
            for ip in stale_peers:
                self.known_peers.pop(ip, None)
                self.peer_last_seen.pop(ip, None)
                logger.info(f"Removed stale peer: {ip}")
