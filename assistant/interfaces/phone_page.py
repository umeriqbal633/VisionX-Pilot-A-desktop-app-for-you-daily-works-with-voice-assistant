"""VisionX on the user's phone: a small page served on the home Wi-Fi, opened by scanning a QR code.

It can control the PC, so: it is off until switched on; the QR code holds a random secret that never crosses the
network (it is in the part of the address after "#"); every request is signed with it; a signature works once.
The page is plain HTTP, because a phone wouldn't trust a home-made certificate: others on the same Wi-Fi could
read the conversation, but not take part in it. What may be done is decided where it always is: by skills and yes/no."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
import socket
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from assistant.core.config import CONFIG_DIR

log = logging.getLogger("visionx")
SECRET_FILE = CONFIG_DIR / "phone.key"                 # git-ignored
PAGE = Path(__file__).resolve().parents[1] / "assets" / "phone.html"
PORT = 8765
MAX_BODY, MAX_TEXT = 8_000, 2_000


def home_address() -> str | None:
    """This PC's address on the home network. (Asks Windows for a route; nothing is sent.)"""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            address = s.getsockname()[0]
        except OSError:
            return None
    ip = ipaddress.ip_address(address)
    return address if ip.is_private and not ip.is_loopback else None


def load_secret(path: Path = SECRET_FILE, new: bool = False) -> str:
    """The same QR code goes on working after a restart, until "Disconnect all phones"."""
    if not new:
        try:
            saved = path.read_text(encoding="ascii").strip()
            if len(saved) == 32 and set(saved) <= set("0123456789abcdef"):
                return saved
        except (OSError, UnicodeError):
            pass
    secret = secrets.token_hex(16)
    path.write_text(secret, encoding="ascii")
    return secret


class PhonePage:
    def __init__(self, on_text: Callable[[str], None], on_stop: Callable[[], None], secret: str) -> None:
        self.on_text, self.on_stop, self.secret = on_text, on_stop, secret
        self.session = secrets.token_hex(8)            # new at every start, so old signatures are worthless
        self._last: dict[str, int] = {}                # phone -> number of its last request
        self._seen = 0.0
        self._lock = threading.Lock()
        self._messages: deque[dict[str, Any]] = deque(maxlen=100)
        self._count = 0
        self.state, self.asking = "waiting", False
        self._server: ThreadingHTTPServer | None = None
        self.address = ""

    # --- what the PC tells the phone ---
    def add(self, who: str, text: str) -> None:
        with self._lock:
            if who == "more" and self._messages and self._messages[-1]["who"] == "visionx":
                last = self._messages.pop()
                text, who = last["text"] + text, "visionx"
                self._count += 1
                self._messages.append({"id": self._count, "who": who, "text": text, "part": last["part"]})
                return
            self._count += 1
            self._messages.append({"id": self._count, "who": "visionx" if who == "more" else who, "text": text, "part": self._count})

    def news(self, after: int) -> dict[str, Any]:
        """Messages newer than `after`; "part" stays the same while a message grows."""
        with self._lock:
            return {"state": self.state, "asking": self.asking, "messages": [m for m in self._messages if m["id"] > after]}

    @property
    def connected(self) -> bool:
        return time.monotonic() - self._seen < 10

    # --- who may talk to it ---
    def allowed(self, phone: str, number: str, signature: str, body: bytes) -> bool:
        """Only the holder of the secret can sign, and each number is used once."""
        if not (phone.isalnum() and len(phone) <= 32 and number.isascii() and number.isdigit() and len(number) <= 15):
            return False
        signed = f"{self.session}\n{phone}\n{number}\n".encode() + body
        if not hmac.compare_digest(hmac.new(self.secret.encode(), signed, hashlib.sha256).hexdigest(), signature.lower()):
            return False
        with self._lock:
            if int(number) <= self._last.get(phone, 0):
                return False
            self._last[phone] = int(number)
            self._seen = time.monotonic()
        return True

    def take(self, request: dict[str, Any]) -> dict[str, Any]:
        text = request.get("text")
        if request.get("stop") is True:
            self.on_stop()
        elif isinstance(text, str) and text.strip():
            self.on_text(text.strip()[:MAX_TEXT])
        after = request.get("after")
        return self.news(after if isinstance(after, int) else 0)

    # --- the server ---
    def start(self, address: str | None = None, port: int = PORT) -> bool:
        address = address or home_address()
        if address is None:
            return False
        handler = type("Handler", (_Handler,), {"page": self})
        for try_port in (port, 0):                     # taken by another program: any free one
            try:
                self._server = _Server((address, try_port), handler)
                break
            except OSError:
                self._server = None
        if self._server is None:
            return False
        self.address = f"http://{address}:{self._server.server_address[1]}/"
        threading.Thread(target=self._server.serve_forever, daemon=True, name="phone-page").start()
        return True

    @property
    def link(self) -> str:
        return f"{self.address}#{self.secret}"

    def stop(self) -> None:
        server, self._server, self.address = self._server, None, ""
        if server:
            server.shutdown()
            server.server_close()


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False                        # on Windows, True would let another program share the port

    def handle_error(self, request: Any, client_address: Any) -> None:
        pass                                           # a phone that went away


class _Handler(BaseHTTPRequestHandler):
    page: PhonePage
    timeout = 10
    server_version, sys_version = "VisionX", ""

    def log_message(self, *args: Any) -> None:
        pass

    def _send(self, code: int, kind: str, body: bytes) -> None:
        self.send_response(code)
        for name, value in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                            ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), ("X-Frame-Options", "DENY"),
                            ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                                        "img-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/":
            self._send(200, "text/html; charset=utf-8", PAGE.read_bytes())
        elif self.path == "/hello":                    # not secret: it only makes old signatures useless
            self._send(200, "application/json", json.dumps({"session": self.page.session}).encode())
        else:
            self._send(404, "text/plain", b"")

    def do_POST(self) -> None:
        try:
            size = int(self.headers.get("Content-Length", ""))
        except ValueError:
            size = -1
        if self.path != "/talk" or not 0 < size <= MAX_BODY:
            if 0 < size <= 20 * MAX_BODY:            # unread, Windows drops the connection before the refusal arrives
                self.rfile.read(size)
            return self._send(400, "text/plain", b"")
        body = self.rfile.read(size)
        get = self.headers.get
        if not self.page.allowed(get("X-Phone", ""), get("X-Number", ""), get("X-Signature", ""), body):
            return self._send(403, "text/plain", b"")
        try:
            request = json.loads(body)
            answer = self.page.take(request if isinstance(request, dict) else {})
        except ValueError:
            return self._send(400, "text/plain", b"")
        self._send(200, "application/json", json.dumps(answer, ensure_ascii=False).encode())
