"""Zero-dependency RFC6455 WebSocket client over TLS/TCP (ported from FishWire.java)."""
from __future__ import annotations

import base64
import hashlib
import os
import socket
import ssl
import struct
from urllib.parse import urlparse


_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_MAX_FRAME_BYTES = 16 * 1024 * 1024

OP_CONT = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA


class WebSocketError(OSError):
    """RFC6455 transport or handshake error (never includes secret headers)."""


class WebSocketClient:
    def __init__(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        connect_timeout: float = 15.0,
        read_timeout: float = 45.0,
    ) -> None:
        self.url = url
        self.headers = dict(headers or {})
        self.connect_timeout = connect_timeout
        self.read_timeout = read_timeout
        self._sock: socket.socket | None = None
        self.closed = True
        self._connect()

    def _connect(self) -> None:
        parsed = urlparse(self.url)
        scheme = parsed.scheme.lower()
        if scheme not in ("ws", "wss"):
            raise WebSocketError(f"Unsupported WebSocket scheme: {scheme}")
        host = parsed.hostname or ""
        if not host:
            raise WebSocketError("WebSocket URL missing host")
        port = parsed.port or (443 if scheme == "wss" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        raw_sock = socket.create_connection((host, port), timeout=self.connect_timeout)
        if scheme == "wss":
            ctx = ssl.create_default_context()
            sock: socket.socket = ctx.wrap_socket(raw_sock, server_hostname=host)
        else:
            sock = raw_sock
        sock.settimeout(self.read_timeout)
        self._sock = sock

        sec_key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_hdr = host if port in (80, 443) else f"{host}:{port}"
        req_lines = [
            f"GET {path} HTTP/1.1",
            f"Host: {host_hdr}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {sec_key}",
            "Sec-WebSocket-Version: 13",
        ]
        for k, v in self.headers.items():
            req_lines.append(f"{k}: {v}")
        req_lines.append("\r\n")
        sock.sendall("\r\n".join(req_lines).encode("utf-8"))

        head_buf = bytearray()
        while b"\r\n\r\n" not in head_buf:
            chunk = sock.recv(4096)
            if not chunk:
                self.close()
                raise WebSocketError("WebSocket handshake closed before response headers")
            head_buf.extend(chunk)
            if len(head_buf) > 32768:
                self.close()
                raise WebSocketError("WebSocket handshake headers too large")

        head_end = head_buf.index(b"\r\n\r\n")
        header_text = bytes(head_buf[:head_end]).decode("utf-8", errors="replace")
        leftover = bytes(head_buf[head_end + 4 :])
        lines = header_text.split("\r\n")
        status_line = lines[0] if lines else ""
        parts = status_line.split(" ", 2)
        status_code = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
        if status_code != 101:
            self.close()
            raise WebSocketError(f"WebSocket HTTP {status_code}: {status_line[:160]}")

        resp_hdrs: dict[str, str] = {}
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                resp_hdrs[k.strip().lower()] = v.strip()

        expected = base64.b64encode(hashlib.sha1((sec_key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
        if resp_hdrs.get("sec-websocket-accept", "") != expected:
            self.close()
            raise WebSocketError("Invalid Sec-WebSocket-Accept from server")

        self._rx_buf = bytearray(leftover)
        self.closed = False

    def _recv_exact(self, n: int) -> bytes:
        assert self._sock is not None
        while len(self._rx_buf) < n:
            chunk = self._sock.recv(max(4096, n - len(self._rx_buf)))
            if not chunk:
                raise EOFError("WebSocket EOF")
            self._rx_buf.extend(chunk)
        out = bytes(self._rx_buf[:n])
        del self._rx_buf[:n]
        return out

    def _send_frame(self, opcode: int, payload: bytes, fin: bool = True) -> None:
        if self.closed or self._sock is None:
            raise WebSocketError("WebSocket is closed")
        b0 = (0x80 if fin else 0x00) | (opcode & 0x0F)
        n = len(payload)
        header = bytearray([b0])
        if n < 126:
            header.append(0x80 | n)
        elif n <= 0xFFFF:
            header.append(0x80 | 126)
            header.extend(struct.pack(">H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack(">Q", n))
        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(payload[i] ^ mask[i & 3] for i in range(n))
        self._sock.sendall(bytes(header) + masked)

    def send_binary(self, data: bytes) -> None:
        self._send_frame(OP_BINARY, data, fin=True)

    def send_text(self, text: str) -> None:
        self._send_frame(OP_TEXT, text.encode("utf-8"), fin=True)

    def ping(self, timeout: float = 2.0) -> bool:
        if self.closed or self._sock is None:
            return False
        old_to = self._sock.gettimeout()
        try:
            self._sock.settimeout(timeout)
            token = os.urandom(4)
            self._send_frame(OP_PING, token, fin=True)
            while True:
                op, payload = self._read_frame()
                if op == OP_PONG:
                    return True
                if op == OP_CLOSE:
                    self.close()
                    return False
        except Exception:
            return False
        finally:
            if self._sock is not None:
                try:
                    self._sock.settimeout(old_to)
                except Exception:
                    pass

    def _read_frame(self) -> tuple[int, bytes]:
        b0, b1 = self._recv_exact(2)
        fin = bool(b0 & 0x80)
        opcode = b0 & 0x0F
        masked = bool(b1 & 0x80)
        length = b1 & 0x7F
        if length == 126:
            length = struct.unpack(">H", self._recv_exact(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", self._recv_exact(8))[0]
        if length > _MAX_FRAME_BYTES:
            raise WebSocketError(f"Frame exceeds limit: {length}")
        mask = self._recv_exact(4) if masked else b""
        payload = self._recv_exact(length) if length else b""
        if masked and payload:
            payload = bytes(payload[i] ^ mask[i & 3] for i in range(len(payload)))
        return (opcode | (0x100 if fin else 0)), payload

    def recv(self) -> tuple[int, bytes]:
        msg_op = None
        chunks: list[bytes] = []
        total = 0
        while True:
            hdr_op, payload = self._read_frame()
            fin = bool(hdr_op & 0x100)
            op = hdr_op & 0x0F
            if op == OP_PING:
                try:
                    self._send_frame(OP_PONG, payload, fin=True)
                except Exception:
                    pass
                continue
            if op == OP_PONG:
                continue
            if op == OP_CLOSE:
                self.close()
                raise EOFError("Server sent WebSocket close frame")
            if op != OP_CONT:
                msg_op = op
                chunks = [payload]
                total = len(payload)
            else:
                chunks.append(payload)
                total += len(payload)
            if total > _MAX_FRAME_BYTES:
                raise WebSocketError("Assembled message exceeds limit")
            if fin:
                return (msg_op if msg_op is not None else OP_BINARY), b"".join(chunks)

    def close(self) -> None:
        if not self.closed and self._sock is not None:
            try:
                self._send_frame(OP_CLOSE, struct.pack(">H", 1000), fin=True)
            except Exception:
                pass
        self.closed = True
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None
