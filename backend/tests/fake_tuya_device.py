"""Minimal fake Tuya v3.3 device (TCP, 55AA framing, AES-ECB) for testing the real provider.

Supports DP_QUERY (10), CONTROL (7) and HEART_BEAT (9); pushes STATUS (8) updates.
Only one client at a time — like a real device. ``drop_clients()`` simulates a network blip.
"""
from __future__ import annotations

import contextlib
import json
import socket
import struct
import threading
import time

from tinytuya.core.crypto_helper import AESCipher
from tinytuya.core.message_helper import TuyaMessage, pack_message, parse_header, unpack_message

PREFIX = 0x55AA
V33_HEADER = b"3.3" + b"\0" * 12


class FakeTuyaDevice:
    def __init__(self, dev_id: str, key: str, dps: dict, push_interval: float | None = 0.3):
        self.dev_id = dev_id
        self.cipher = AESCipher(key.encode())
        self.dps = {str(k): v for k, v in dps.items()}
        self.received: list[dict] = []
        self.commands: list[int] = []
        self.push_interval = push_interval
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.connections = 0
        self._client: socket.socket | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._seq = 0
        threading.Thread(target=self._accept_loop, daemon=True).start()
        if push_interval is not None:
            threading.Thread(target=self._push_loop, daemon=True).start()

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._client is not None

    # ------------------------------------------------------------------ helpers
    def _frame(self, cmd: int, body: bytes) -> bytes:
        self._seq += 1
        payload = struct.pack(">I", 0) + body  # retcode
        return pack_message(TuyaMessage(self._seq, cmd, 0, payload, 0, True, PREFIX, None))

    def _send(self, cmd: int, obj: dict | None, header: bool = False) -> None:
        body = b""
        if obj is not None:
            body = self.cipher.encrypt(json.dumps(obj).encode(), use_base64=False)
            if header:
                body = V33_HEADER + body
        with self._lock:
            if self._client is not None:
                try:
                    self._client.sendall(self._frame(cmd, body))
                except OSError:
                    pass

    def push(self, dps: dict) -> None:
        self.dps.update({str(k): v for k, v in dps.items()})
        self._send(8, {"devId": self.dev_id, "dps": dps, "t": int(time.time())}, header=True)

    def drop_clients(self) -> None:
        with self._lock:
            if self._client is not None:
                self._client.close()
                self._client = None

    def close(self) -> None:
        self._stop.set()
        self.drop_clients()
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)  # unblock accept() in the server thread
        self.sock.close()

    # ------------------------------------------------------------------ loops
    def _push_loop(self) -> None:
        v = 2380
        while not self._stop.is_set():
            time.sleep(self.push_interval)
            v = 2380 + (v + 3) % 20
            self.push({"102": v})

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with self._lock:
                if self._client is not None:  # single session only
                    conn.close()
                    continue
                self._client = conn
            self.connections += 1
            threading.Thread(target=self._client_loop, args=(conn,), daemon=True).start()

    def _client_loop(self, conn: socket.socket) -> None:
        buf = b""
        while not self._stop.is_set():
            try:
                chunk = conn.recv(4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while len(buf) >= 16:
                hdr = parse_header(buf)
                total = 16 + hdr.length
                if len(buf) < total:
                    break
                msg = unpack_message(buf[:total], no_retcode=True)
                buf = buf[total:]
                self._handle(msg.cmd, msg.payload)
        with self._lock:
            if self._client is conn:
                self._client = None

    def _handle(self, cmd: int, payload: bytes) -> None:
        self.commands.append(cmd)
        if cmd == 9:  # heartbeat
            self._send(9, None)
            return
        if payload.startswith(b"3.3"):
            payload = payload[len(V33_HEADER):]
        req = json.loads(self.cipher.decrypt(payload, use_base64=False))
        if cmd == 10:  # DP_QUERY
            self._send(10, {"devId": self.dev_id, "dps": self.dps})
        elif cmd == 7:  # CONTROL
            self.received.append(req.get("dps", {}))
            self._send(7, None)
            self.push(req.get("dps", {}))
