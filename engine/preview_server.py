"""
The binary preview transport (docs/design/MODEL_TABS.md §4.6 "e4", §5g).

The window's normal way back from Python is pywebview's bridge: the answer is turned
into JSON, escaped twice and evaluated as a string inside a string. For the arrays of a
viewport preview that costs 0.1-0.8 s per geometry update (§2.4), most of it in the
page. This module serves the same arrays as one binary body over a loopback connection
instead; the answer itself carries only a URL and the layout of that body.

What it will and will not do:
- It listens on 127.0.0.1 only, on a port Windows chooses, in one daemon thread.
- It serves nothing but `GET /preview/<tab>/<id>?t=<token>`: the one preview waiting for
  that tab, as `application/octet-stream`. No files, no folders, no other paths.
- The token is `secrets.token_urlsafe(32)`, new every run, compared with
  `hmac.compare_digest`. A wrong or missing token is 403. Nothing is logged, so the
  token never reaches a log.
- The Host header must be this very address (a page that has rebound its own domain
  name to 127.0.0.1 cannot use it), and a request that says where it comes from
  (`Origin`) must come from the window's own page. That origin, and only it, is named in
  `Access-Control-Allow-Origin`: the page is served by pywebview from another port, so
  its fetch is cross-origin.
- One preview waits per tab. It goes once it has been sent, when the tab's next one
  replaces it, when its tab closes, or after `ttl` seconds, so large previews never
  pile up (§5a's memory work is not undone here). The arrays are held as they are, not
  copied: most of them are the display copy the model keeps anyway.

If anything about it fails on a person's computer (a firewall, an antivirus that
inspects local connections), the page asks for the base64 form instead (AppApi
`preview_base64`), and after repeated failures stops using this for the session.
"""
from __future__ import annotations

import hmac
import itertools
import re
import secrets
import socket
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import numpy as np

from engine import i18n
from engine.preview import binary_layout, to_base64

# How long a preview nobody has fetched waits before it is dropped. The page fetches
# as soon as the answer arrives; this only bounds what a lost answer can hold.
PENDING_TTL = 60.0

_TAB = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_PATH = re.compile(r"^/preview/([A-Za-z0-9_-]{1,40})/([0-9]{1,15})$")
# What a page served by pywebview on this computer looks like as an origin.
LOOPBACK_ORIGIN = re.compile(r"^https?://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}$")


def tab_key(tab_id) -> str:
    """The tab's name in a URL. Workspace ids ("t3") pass as they are."""
    text = "none" if tab_id is None else str(tab_id)
    return text if _TAB.match(text) else "none"


class _Payload:
    __slots__ = ("arrays", "layout", "made", "pid", "sending", "tab")

    def __init__(self, pid, tab, arrays, layout, made):
        self.pid, self.tab, self.arrays, self.layout, self.made = pid, tab, arrays, layout, made
        self.sending = 0

    @property
    def nbytes(self) -> int:
        return int(self.layout["bytes"])


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # No SO_REUSEADDR: on Windows it would let another program bind the same port.
    allow_reuse_address = False
    owner: PreviewServer

    def server_bind(self):
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        # Not HTTPServer.server_bind: it asks for the host's fully qualified name, a
        # name lookup that can take seconds on some networks, for nothing used here.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]

    def service_actions(self):
        # Runs between requests (every half second while idle): drops old previews.
        self.owner.sweep()


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    timeout = 20                      # a connection that sends nothing is closed
    server_version = "Meshwright"
    sys_version = ""

    def log_message(self, format, *args):
        # Never: a request line carries the token.
        return

    def _refuse(self, code: int):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()

    def do_GET(self):
        owner = self.server.owner
        code, payload = owner._admit(self)
        if payload is None:
            self._refuse(code)
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(payload.nbytes))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if owner.origin:
                self.send_header("Access-Control-Allow-Origin", owner.origin)
                self.send_header("Vary", "Origin")
            self.send_header("Connection", "close")
            self.end_headers()
            at = 0
            for offset, arr in payload.arrays:
                if offset > at:
                    self.wfile.write(b"\0" * (offset - at))
                if arr.size:
                    # The array's own memory, written as it is: no joined copy of the body.
                    self.wfile.write(arr.reshape(-1).view(np.uint8).data)
                at = offset + arr.nbytes
            self.wfile.flush()
        except Exception:             # noqa: BLE001 - the page lost the connection; it asks for base64
            owner._release(payload, sent=False)
            return
        owner._release(payload, sent=True)


class PreviewServer:
    """
    One per window, started by AppApi when the page says it can use it.

    `origin` is the page's own origin, the only one a browser is told may read the
    answer. `offer(tab, preview)` keeps a raw preview (engine/preview.py `raw_arrays`)
    for that tab and returns what the answer carries instead of its arrays.
    """

    def __init__(self, origin: str | None, ttl: float = PENDING_TTL, clock=time.monotonic):
        self.origin = origin
        self.token = secrets.token_urlsafe(32)
        self.ttl = float(ttl)
        self._clock = clock
        self._lock = threading.Lock()
        self._pending: dict[str, _Payload] = {}
        self._ids = itertools.count(1)
        self._httpd: _Server | None = None
        self._thread: threading.Thread | None = None
        self.sent = 0                 # previews sent whole, for the checks

    # ------------------------------------------------------------ running
    @property
    def running(self) -> bool:
        return self._httpd is not None

    @property
    def port(self) -> int | None:
        return self._httpd.server_address[1] if self._httpd is not None else None

    def start(self) -> None:
        """Listen on 127.0.0.1 on a port Windows picks. Raises OSError if it cannot."""
        if self._httpd is not None:
            return
        httpd = _Server(("127.0.0.1", 0), _Handler)
        httpd.owner = self
        self._httpd = httpd
        self._thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.5},
                                        name="meshwright-preview", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        httpd, self._httpd = self._httpd, None
        if httpd is not None:
            try:
                httpd.shutdown()
            finally:
                httpd.server_close()
        if self._thread is not None:
            self._thread.join(5)
            self._thread = None
        with self._lock:
            self._pending.clear()

    # ------------------------------------------------------------ previews waiting
    def offer(self, tab_id, preview: dict) -> dict:
        """
        Keep `preview` (raw arrays) as `tab_id`'s one waiting preview, replacing any
        before it, and return `{preview_url, preview_layout}` for the answer.
        """
        if self._httpd is None:
            raise RuntimeError(i18n.t("engine.preview_server.not_running"))
        arrays, layout = binary_layout(preview)
        tab = tab_key(tab_id)
        pid = next(self._ids)
        layout = {"id": pid, "tab": tab, **layout}
        with self._lock:
            self._pending[tab] = _Payload(pid, tab, arrays, layout, self._clock())
        url = f"http://127.0.0.1:{self.port}/preview/{tab}/{pid}?t={self.token}"
        return {"preview_url": url, "preview_layout": layout}

    def take(self, tab_id, pid) -> _Payload | None:
        """The waiting preview `pid` of `tab_id`, removed; None if it has gone."""
        tab = tab_key(tab_id)
        with self._lock:
            p = self._pending.get(tab)
            if p is None or str(p.pid) != str(pid):
                return None
            del self._pending[tab]
            return p

    def base64_of(self, tab_id, pid) -> dict | None:
        """The waiting preview in today's base64 form (the page's fallback), removed."""
        p = self.take(tab_id, pid)
        if p is None:
            return None
        preview = dict(p.layout["fields"])
        for entry, (_, arr) in zip(p.layout["arrays"], p.arrays):
            preview[entry["name"]] = arr
        return to_base64(preview)

    def drop(self, tab_id) -> None:
        with self._lock:
            self._pending.pop(tab_key(tab_id), None)

    def keep_only(self, tab_ids) -> None:
        """Drop what waits for tabs that are no longer open."""
        keep = {tab_key(t) for t in tab_ids}
        with self._lock:
            for tab in [t for t in self._pending if t not in keep and t != "none"]:
                del self._pending[tab]

    def sweep(self) -> None:
        """Drop previews nobody fetched within `ttl` seconds."""
        now = self._clock()
        with self._lock:
            for tab in [t for t, p in self._pending.items() if not p.sending and now - p.made > self.ttl]:
                del self._pending[tab]

    def pending(self) -> dict:
        with self._lock:
            return {"count": len(self._pending), "bytes": sum(p.nbytes for p in self._pending.values()),
                    "tabs": sorted(self._pending)}

    # ------------------------------------------------------------ one request
    def _admit(self, handler: BaseHTTPRequestHandler):
        """(status, payload): the payload to send, or None and the status to refuse with."""
        if handler.client_address[0] != "127.0.0.1":
            return 403, None
        if handler.headers.get("Host", "") != f"127.0.0.1:{self.port}":
            return 403, None
        origin = handler.headers.get("Origin")
        if origin is not None and (not self.origin or origin != self.origin):
            return 403, None
        parts = urlsplit(handler.path)
        given = parse_qs(parts.query).get("t", [""])[0]
        if not hmac.compare_digest(given.encode("utf-8", "replace"), self.token.encode("ascii")):
            return 403, None
        found = _PATH.match(parts.path)
        if not found:
            return 404, None
        tab, pid = found.group(1), found.group(2)
        with self._lock:
            p = self._pending.get(tab)
            if p is None or str(p.pid) != pid:
                return 404, None
            p.sending += 1
        return 200, p

    def _release(self, payload: _Payload, sent: bool) -> None:
        with self._lock:
            payload.sending = max(0, payload.sending - 1)
            # Sent whole: it has done its job. Not sent: it stays for the fallback.
            if sent and self._pending.get(payload.tab) is payload:
                del self._pending[payload.tab]
        if sent:
            self.sent += 1
