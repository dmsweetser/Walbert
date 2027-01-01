"""
Network communication module for Walbert-to-Walbert interaction.

Redesigned peer protocol (idempotent, asynchronous, resilient):

Transport
  - Line-delimited JSON over TCP. One request per connection; the server
    replies with exactly one JSON line and closes. No state is kept on the
    connection itself, so retries are always safe.
  - The listener is a single accept loop spawning a daemon thread per
    connection. It never blocks on discovery or delivery.

Discovery
  - A background thread probes the /24 subnet in bounded batches using a
    thread pool, never the main thread. `start()` returns immediately.
  - Probes are idempotent: re-probing a known peer only refreshes
    `peer_last_seen`. A stale-peer reaper runs on the same thread.

Delivery (outbound)
  - `send_to_peer()` is fire-and-forget: it enqueues a message and returns
    a message id immediately. A per-peer sender worker delivers messages
    strictly in FIFO order, one at a time, so sequence numbers are never
    skipped or raced by concurrent callers.
  - Each message carries a client-generated `msg_id` (UUID) and a
    per-peer monotonic `seq`. The sender retries with exponential backoff
    and jitter, reusing the SAME `msg_id`/`seq` on every attempt. If the
    connection drops after the peer processed the message, the retry is a
    duplicate the receiver drops (see below) -- delivery is effectively
    once, without requiring the sender to know.
  - Delivery state is tracked in `outbox` (pending) and `delivered`
    (acked). `get_delivery_status(msg_id)` reports pending/delivered/failed.

Receipt (inbound)
  - The receiver dedupes on `msg_id` (a bounded LRU set) and enforces
    per-sender ordering on `seq`. Duplicates are acked `ok` without
    re-delivering. Out-of-order messages are buffered in a per-sender
    reorder buffer and released in sequence order; a bounded gap timeout
    flushes the buffer so a lost message cannot wedge the stream forever.
  - Inbound messages land in a thread-safe `queue.Queue`. Consumers use
    `get_pending_messages()` (drain) or `wait_for_messages(timeout)`.
    Nothing in the receive path blocks on the agent loop.

Legacy compatibility
  - Bare `WALBERT_HANDSHAKE` / `WALBERT_CONFIRM` handshakes still work.
  - Plain-text and legacy `{_walbert_seq, ...}` envelopes are accepted and
    normalised into the new envelope shape.
"""
import json
import logging
import queue
import socket
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

logger = logging.getLogger("walbert.comms")

_HANDSHAKE = "WALBERT_HANDSHAKE"
_HANDSHAKE_RESP = "WALBERT_CONFIRM"

# Protocol envelope type markers
_MSG_TYPE = "walbert_message"

# Delivery / ordering tuning
_MAX_RETRIES = 6
_BACKOFF_BASE = 0.5
_BACKOFF_CAP = 30.0
_CONNECT_TIMEOUT = 5.0
_IO_TIMEOUT = 10.0
_MAX_BUFFERED_PER_SENDER = 64
_GAP_FLUSH_TIMEOUT = 10.0  # seconds before releasing a buffered gap
_DEDUP_CAPACITY = 4096
_SCAN_BATCH = 32
_SCAN_TIMEOUT = 0.4
_SCAN_INTERVAL = 60.0
_STALE_PEER_TIMEOUT = 180.0


def _new_msg_id() -> str:
    return uuid.uuid4().hex


def _read_line(sock: socket.socket, limit: int = 1 << 20) -> Optional[str]:
    """Read one newline-delimited line, tolerating partial reads."""
    buf = bytearray()
    while len(buf) < limit:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf.extend(chunk)
        if b"\n" in buf:
            break
    if not buf:
        return None
    return buf.split(b"\n", 1)[0].decode("utf-8", errors="replace").strip()


def _send_line(sock: socket.socket, payload: str) -> None:
    sock.sendall(payload.encode("utf-8") + b"\n")


class _BoundedSeenSet:
    """Thread-safe, insertion-ordered set with a size cap (FIFO eviction)."""

    def __init__(self, capacity: int = _DEDUP_CAPACITY):
        self._capacity = capacity
        self._items: Dict[str, None] = {}
        self._lock = threading.Lock()

    def add_if_new(self, key: str) -> bool:
        """Return True if `key` was not already present (and record it)."""
        with self._lock:
            if key in self._items:
                return False
            self._items[key] = None
            while len(self._items) > self._capacity:
                self._items.pop(next(iter(self._items)))
            return True

    def __contains__(self, key: str) -> bool:
        with self._lock:
            return key in self._items


class NetworkManager:
    """Async, idempotent peer communication manager.

    Public API (unchanged names where possible):
      start(), stop(), send_to_peer(), get_pending_messages(),
      get_peer_list(), cleanup_peers(), local_ip, known_peers

    New API:
      send_to_peer_async()  -- enqueue and return msg_id immediately
      get_delivery_status(msg_id)
      wait_for_messages(timeout)
      outbox / delivered introspection via get_outbox_snapshot()
    """

    def __init__(self, config):
        self.config = config
        self.host = "0.0.0.0"
        self.port = int(getattr(config, "walbert_port", 8091) or 8091)
        self.local_ip = self._get_local_ip()
        self.network_prefix = self._get_network_prefix()
        self.scan_interval = float(getattr(config, "peer_scan_interval", _SCAN_INTERVAL))

        # Peer registry (guarded by _lock)
        self.known_peers: Dict[str, int] = {}
        self.peer_last_seen: Dict[str, float] = {}
        self._lock = threading.Lock()

        # Inbound queue -- the single hand-off point to the agent loop.
        self._inbox: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        # Back-compat alias: some callers poke received_messages directly.
        self.received_messages: List[Dict[str, Any]] = []

        # Inbound dedup + ordering state
        self._seen_msg_ids = _BoundedSeenSet()
        self._peer_next_seq: Dict[str, int] = {}
        self._reorder_buffers: Dict[str, Dict[int, Dict[str, Any]]] = {}
        self._gap_since: Dict[str, float] = {}

        # Outbound state
        self._peer_send_seq: Dict[str, int] = {}
        self._outbox: Dict[str, Dict[str, Any]] = {}  # msg_id -> record
        self._delivered: Dict[str, Dict[str, Any]] = {}  # msg_id -> record
        self._outbox_lock = threading.Lock()
        self._send_queues: Dict[str, "queue.Queue[Dict[str, Any]]"] = {}
        self._sender_threads: Dict[str, threading.Thread] = {}

        # Lifecycle
        self._running = False
        self._stop_event = threading.Event()
        self._server_sock: Optional[socket.socket] = None
        self._accept_thread: Optional[threading.Thread] = None
        self._discovery_thread: Optional[threading.Thread] = None
        self._scan_cursor = 0  # round-robin cursor over the /24

    # ------------------------------------------------------------------
    # Local address helpers
    # ------------------------------------------------------------------
    def _get_local_ip(self) -> Optional[str]:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect(("8.8.8.8", 80))
                return s.getsockname()[0]
            finally:
                s.close()
        except Exception:
            pass
        try:
            for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
                if not ip.startswith("127."):
                    return ip
        except Exception:
            pass
        logger.warning("Could not determine local IP address, using 0.0.0.0")
        return "0.0.0.0"

    def _get_network_prefix(self) -> str:
        if not self.local_ip or self.local_ip == "0.0.0.0":
            return ""
        parts = self.local_ip.split(".")
        return ".".join(parts[:3]) if len(parts) == 4 else ""

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self):
        """Start listener + discovery. Returns immediately (fully async)."""
        with self._lock:
            if self._running:
                logger.warning("NetworkManager is already running")
                return
            self._running = True
            self._stop_event.clear()

        self._server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self._server_sock.bind((self.host, self.port))
        except OSError as e:
            logger.error(f"TCP bind failed on {self.host}:{self.port}: {e}")
            self._server_sock.close()
            self._server_sock = None
            with self._lock:
                self._running = False
            return
        self._server_sock.listen(64)
        self._server_sock.settimeout(0.5)

        self._accept_thread = threading.Thread(
            target=self._accept_loop, name="walbert-accept", daemon=True
        )
        self._accept_thread.start()
        self._discovery_thread = threading.Thread(
            target=self._discovery_loop, name="walbert-discovery", daemon=True
        )
        self._discovery_thread.start()
        logger.info(f"NetworkManager started on {self.host}:{self.port} (async)")

    def stop(self):
        """Stop listener, discovery, and per-peer sender workers."""
        with self._lock:
            if not self._running:
                return
            self._running = False
        self._stop_event.set()
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except Exception:
                pass
            self._server_sock = None
        for t in (self._accept_thread, self._discovery_thread):
            if t and t.is_alive():
                t.join(timeout=2)
        # Drain sender queues so workers exit promptly.
        with self._outbox_lock:
            queues = list(self._send_queues.values())
        for q in queues:
            q.put(None)  # sentinel
        for t in list(self._sender_threads.values()):
            if t.is_alive():
                t.join(timeout=2)
        logger.info("NetworkManager stopped")

    # ------------------------------------------------------------------
    # Discovery (background, bounded, round-robin)
    # ------------------------------------------------------------------
    def _discovery_loop(self):
        while not self._stop_event.wait(0):
            try:
                self._scan_batch()
            except Exception as e:
                logger.debug(f"Discovery scan error: {e}")
            self._reap_stale_peers()
            self._stop_event.wait(self.scan_interval)

    def _scan_batch(self):
        if not self.network_prefix:
            return
        # Round-robin over 1..254 so every host is probed once per cycle
        # without ever scanning the whole subnet in one burst.
        batch = []
        for _ in range(_SCAN_BATCH):
            self._scan_cursor = (self._scan_cursor % 254) + 1
            ip = f"{self.network_prefix}.{self._scan_cursor}"
            if ip != self.local_ip:
                batch.append(ip)
        if not batch:
            return
        with ThreadPoolExecutor(max_workers=16) as pool:
            list(pool.map(self._probe_ip, batch))

    def _probe_ip(self, ip: str):
        try:
            with socket.create_connection((ip, self.port), timeout=_SCAN_TIMEOUT) as sock:
                sock.settimeout(_SCAN_TIMEOUT)
                _send_line(sock, _HANDSHAKE)
                if _read_line(sock) == _HANDSHAKE_RESP:
                    self._register_peer(ip)
        except Exception:
            pass

    def _register_peer(self, ip: str):
        with self._lock:
            is_new = ip not in self.known_peers
            self.known_peers[ip] = self.port
            self.peer_last_seen[ip] = time.time()
        if is_new:
            logger.info(f"Discovered Walbert peer at {ip}:{self.port}")

    def _reap_stale_peers(self):
        self.cleanup_peers(timeout=_STALE_PEER_TIMEOUT)

    def cleanup_peers(self, timeout: int = _STALE_PEER_TIMEOUT):
        now = time.time()
        with self._lock:
            stale = [ip for ip, ts in self.peer_last_seen.items() if now - ts > timeout]
            for ip in stale:
                self.known_peers.pop(ip, None)
                self.peer_last_seen.pop(ip, None)
        for ip in stale:
            logger.info(f"Removed stale peer: {ip}")

    # ------------------------------------------------------------------
    # Inbound listener
    # ------------------------------------------------------------------
    def _accept_loop(self):
        while not self._stop_event.is_set():
            try:
                client, addr = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            except Exception as e:
                if self._running:
                    logger.error(f"TCP accept error: {e}")
                continue
            threading.Thread(
                target=self._handle_client, args=(client, addr),
                name=f"walbert-client-{addr[0]}", daemon=True,
            ).start()

    def _handle_client(self, client: socket.socket, addr: tuple):
        try:
            client.settimeout(_IO_TIMEOUT)
            raw = _read_line(client)
            if not raw:
                return
            if raw == _HANDSHAKE:
                _send_line(client, _HANDSHAKE_RESP)
                self._register_peer(addr[0])
                return
            try:
                envelope = json.loads(raw)
            except (json.JSONDecodeError, ValueError):
                envelope = None
            if isinstance(envelope, dict) and envelope.get("type") == _MSG_TYPE:
                self._handle_envelope(envelope, addr[0], client)
            elif isinstance(envelope, dict) and "_walbert_seq" in envelope:
                # Legacy sequenced envelope -- normalise and handle.
                self._handle_envelope(self._normalise_legacy(envelope), addr[0], client)
            elif isinstance(envelope, dict):
                self._deliver_inbound({
                    "peer_ip": addr[0], "data": raw, "message": raw,
                    "timestamp": time.time(), "seq": None, "msg_id": _new_msg_id(),
                })
                _send_line(client, json.dumps(self._response("ok")))
            else:
                # Plain-text legacy message.
                self._deliver_inbound({
                    "peer_ip": addr[0], "data": raw, "message": raw,
                    "timestamp": time.time(), "seq": None, "msg_id": _new_msg_id(),
                })
                _send_line(client, json.dumps(self._response("ok")))
        except Exception as e:
            logger.debug(f"Client handling error from {addr}: {e}")
        finally:
            try:
                client.close()
            except Exception:
                pass

    @staticmethod
    def _response(status: str, **extra) -> Dict[str, Any]:
        resp = {"status": status, "timestamp": time.time()}
        resp.update(extra)
        return resp

    @staticmethod
    def _normalise_legacy(envelope: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "type": _MSG_TYPE,
            "msg_id": envelope.get("msg_id") or _new_msg_id(),
            "seq": envelope.get("_walbert_seq", 0),
            "from_ip": envelope.get("peer_ip", ""),
            "message": envelope.get("message", ""),
            "timestamp": envelope.get("timestamp", time.time()),
        }

    def _handle_envelope(self, envelope: Dict[str, Any], sender_ip: str, client: socket.socket):
        msg_id = str(envelope.get("msg_id") or _new_msg_id())
        try:
            seq = int(envelope.get("seq", 0))
        except (TypeError, ValueError):
            seq = 0
        message = envelope.get("message", "")

        # Idempotency: a msg_id we have already seen is acked, never re-delivered.
        if not self._seen_msg_ids.add_if_new(msg_id):
            logger.debug(f"Duplicate msg_id {msg_id} from {sender_ip} -- acking without redelivery")
            _send_line(client, json.dumps(self._response("ok", msg_id=msg_id, seq=seq, duplicate=True)))
            return

        record = {
            "peer_ip": sender_ip,
            "data": message,
            "message": message,
            "timestamp": envelope.get("timestamp", time.time()),
            "seq": seq,
            "msg_id": msg_id,
        }
        with self._lock:
            next_seq = self._peer_next_seq.get(sender_ip, 0)
            if seq < next_seq:
                # Already processed (seq-based duplicate, e.g. retry after ack loss).
                _send_line(client, json.dumps(self._response("ok", msg_id=msg_id, seq=seq, duplicate=True)))
                return
            if seq > next_seq:
                # Out of order: buffer and ack "pending" so the sender retries
                # later; the buffer releases in order once the gap fills.
                buf = self._reorder_buffers.setdefault(sender_ip, {})
                if len(buf) < _MAX_BUFFERED_PER_SENDER:
                    buf[seq] = record
                    self._gap_since.setdefault(sender_ip, time.time())
                _send_line(client, json.dumps(self._response(
                    "pending", msg_id=msg_id, received_seq=seq,
                    waiting_for=next_seq, processed_up_to=next_seq - 1)))
                return
            # In order: deliver, then drain any buffered successors.
            self._peer_next_seq[sender_ip] = next_seq + 1
            self._deliver_inbound(record)
            self._drain_reorder_buffer(sender_ip)
        _send_line(client, json.dumps(self._response("ok", msg_id=msg_id, seq=seq)))

    def _drain_reorder_buffer(self, sender_ip: str):
        """Release buffered messages while the next expected seq is present.

        Caller must hold self._lock. Also flushes a stale gap (bounded wait)
        so one lost message cannot wedge the stream indefinitely.
        """
        buf = self._reorder_buffers.get(sender_ip)
        if not buf:
            return
        next_seq = self._peer_next_seq.get(sender_ip, 0)
        while next_seq in buf:
            self._deliver_inbound(buf.pop(next_seq))
            next_seq += 1
            self._peer_next_seq[sender_ip] = next_seq
        if buf and time.time() - self._gap_since.get(sender_ip, time.time()) > _GAP_FLUSH_TIMEOUT:
            # Gap is stuck (likely lost message): release in seq order and
            # resync so the stream keeps flowing.
            logger.warning(f"Flushing reorder buffer for {sender_ip} after gap timeout")
            flushed_max = max(buf.keys())
            for seq in sorted(buf):
                self._deliver_inbound(buf.pop(seq))
            self._peer_next_seq[sender_ip] = flushed_max + 1
            self._gap_since.pop(sender_ip, None)
        if not buf:
            self._reorder_buffers.pop(sender_ip, None)
            self._gap_since.pop(sender_ip, None)

    def _deliver_inbound(self, record: Dict[str, Any]):
        self._inbox.put(record)
        self.received_messages.append(record)  # back-compat view
        logger.info(f"Inbound from {record.get('peer_ip')} seq={record.get('seq')}: {str(record.get('message', ''))[:100]}")

    # ------------------------------------------------------------------
    # Inbound consumption
    # ------------------------------------------------------------------
    def get_pending_messages(self) -> List[Dict[str, Any]]:
        """Drain all currently-queued inbound messages (non-blocking)."""
        drained = []
        while True:
            try:
                drained.append(self._inbox.get_nowait())
            except queue.Empty:
                break
        if drained:
            with self._lock:
                self.received_messages = [
                    m for m in self.received_messages
                    if m not in drained
                ]
        return drained

    def wait_for_messages(self, timeout: float = 1.0) -> List[Dict[str, Any]]:
        """Block up to `timeout` for at least one message, then drain."""
        try:
            first = self._inbox.get(timeout=timeout)
        except queue.Empty:
            return []
        batch = [first]
        while True:
            try:
                batch.append(self._inbox.get_nowait())
            except queue.Empty:
                break
        return batch

    # ------------------------------------------------------------------
    # Outbound delivery
    # ------------------------------------------------------------------
    def send_to_peer(self, peer_ip: str, message: str, port: Optional[int] = None,
                     retries: int = _MAX_RETRIES) -> Optional[str]:
        """Enqueue a message for async delivery; return its msg_id immediately.

        Delivery happens on a per-peer worker with retries. Use
        get_delivery_status(msg_id) to observe the outcome. This never
        blocks the caller on network I/O.
        """
        return self.send_to_peer_async(peer_ip, message, port=port, retries=retries)

    def send_to_peer_async(self, peer_ip: str, message: str, port: Optional[int] = None,
                           retries: int = _MAX_RETRIES) -> str:
        target_port = port or self.known_peers.get(peer_ip) or self.port
        with self._lock:
            seq = self._peer_send_seq.get(peer_ip, 0) + 1
            self._peer_send_seq[peer_ip] = seq
        record = {
            "msg_id": _new_msg_id(),
            "seq": seq,
            "peer_ip": peer_ip,
            "port": target_port,
            "message": message,
            "retries": max(1, retries),
            "status": "pending",
            "attempts": 0,
            "enqueued_at": time.time(),
        }
        with self._outbox_lock:
            self._outbox[record["msg_id"]] = record
            q = self._send_queues.get(peer_ip)
            if q is None:
                q = queue.Queue()
                self._send_queues[peer_ip] = q
                t = threading.Thread(
                    target=self._sender_worker, args=(peer_ip, q),
                    name=f"walbert-sender-{peer_ip}", daemon=True,
                )
                self._sender_threads[peer_ip] = t
                t.start()
        q.put(record)
        logger.info(f"Queued msg {record['msg_id']} seq={seq} -> {peer_ip}:{target_port}")
        return record["msg_id"]

    def _sender_worker(self, peer_ip: str, q: "queue.Queue"):
        """Deliver queued messages to one peer, strictly FIFO."""
        while True:
            record = q.get()
            try:
                if record is None:  # shutdown sentinel
                    return
                self._deliver_with_retries(record)
            except Exception as e:
                logger.error(f"Sender worker for {peer_ip} error: {e}")
            finally:
                q.task_done()

    def _deliver_with_retries(self, record: Dict[str, Any]):
        # Same msg_id/seq on every attempt: retries are idempotent.
        for attempt in range(1, record["retries"] + 1):
            record["attempts"] = attempt
            try:
                if self._attempt_delivery(record):
                    with self._outbox_lock:
                        record["status"] = "delivered"
                        record["delivered_at"] = time.time()
                        self._outbox.pop(record["msg_id"], None)
                        self._delivered[record["msg_id"]] = record
                    self.peer_last_seen[record["peer_ip"]] = time.time()
                    logger.info(f"Delivered {record['msg_id']} to {record['peer_ip']} (attempt {attempt})")
                    return
            except Exception as e:
                logger.debug(f"Delivery attempt {attempt} for {record['msg_id']} failed: {e}")
            if attempt < record["retries"]:
                delay = min(_BACKOFF_CAP, _BACKOFF_BASE * (2 ** (attempt - 1)))
                time.sleep(delay * (0.5 + 0.5 * (attempt % 2)))  # jitter
        with self._outbox_lock:
            record["status"] = "failed"
            record["failed_at"] = time.time()
            self._outbox.pop(record["msg_id"], None)
            self._delivered[record["msg_id"]] = record
        logger.error(f"Failed to deliver {record['msg_id']} to {record['peer_ip']} after {record['retries']} attempts")

    def _attempt_delivery(self, record: Dict[str, Any]) -> bool:
        envelope = {
            "type": _MSG_TYPE,
            "msg_id": record["msg_id"],
            "seq": record["seq"],
            "from_ip": self.local_ip,
            "message": record["message"],
            "timestamp": record["enqueued_at"],
        }
        with socket.create_connection((record["peer_ip"], record["port"]), timeout=_CONNECT_TIMEOUT) as sock:
            sock.settimeout(_IO_TIMEOUT)
            _send_line(sock, json.dumps(envelope))
            raw = _read_line(sock)
        if not raw:
            return False
        try:
            resp = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return False
        status = resp.get("status")
        if status == "ok":
            return True
        if status == "pending":
            # Receiver is behind; retrying with the same msg_id/seq is safe.
            logger.info(f"Peer {record['peer_ip']} pending (waiting_for={resp.get('waiting_for')}); will retry")
            return False
        return False

    # ------------------------------------------------------------------
    # Delivery introspection
    # ------------------------------------------------------------------
    def get_delivery_status(self, msg_id: str) -> Optional[str]:
        """Return 'pending' | 'delivered' | 'failed' | None (unknown)."""
        with self._outbox_lock:
            if msg_id in self._outbox:
                return self._outbox[msg_id]["status"]
            if msg_id in self._delivered:
                return self._delivered[msg_id]["status"]
        return None

    def get_outbox_snapshot(self) -> List[Dict[str, Any]]:
        with self._outbox_lock:
            return [dict(r) for r in self._outbox.values()]

    def get_peer_list(self) -> List[str]:
        with self._lock:
            return list(self.known_peers.keys())
