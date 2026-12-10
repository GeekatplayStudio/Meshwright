"""
Send a model to the Meshwright window that is open: the "Send to Meshwright" node in
ComfyUI, an AI assistant's `show_in_window`, and `Meshwright.exe model.glb` while a
window is already open (Windows' "Open with") all come through here.

The window listens on the loopback only and answers two requests:

    GET  /ping   {"ok": true, "app": "Meshwright", "version": "..."}
    POST /open   {"path": "D:/ComfyUI/output/model.glb", "source": "comfyui"}

What it will and will not do:
- 127.0.0.1 only, on a port Windows chooses. The port and a token (new every run,
  `secrets.token_urlsafe(32)`) are written to %LOCALAPPDATA%\\Meshwright\\inbox.json,
  which only this Windows user can read. Every request carries the token in the
  `X-Meshwright-Token` header, compared with `hmac.compare_digest`; without it: 403.
- A web page cannot use it. Anything a browser sends says where it comes from
  (`Origin`, `Sec-Fetch-Site`): refused. The `Host` header must be this very
  address (a page that rebinds its own domain name to 127.0.0.1 cannot use it).
  `/open` takes `application/json` only, which a page cannot send to another
  address without asking first, and the asking (OPTIONS) is never answered.
- It opens a model file, nothing else. The path must be a model or a ZIP on this
  computer's own drives (a `\\\\server\\share` path would make Windows sign in to that
  server), at most 2 GB. The window then opens it as if it had been dropped in;
  nothing is run.
- At most OPEN_LIMIT opens a minute, so a loop in a workflow cannot fill the window
  with tabs. Nothing is logged, so the token never reaches a log.

If more than one Meshwright window is open, the one opened last answers. When it
closes, the file is taken away; another window still open writes its own again
within a second or so, and also replaces a file left by a window that crashed.
"""
from __future__ import annotations

import contextlib
import hmac
import http.client
import json
import os
import re
import secrets
import socket
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from engine.validation import LOAD_EXTENSIONS, MAX_FILE_MB, ValidationError

HANDOFF_NAME = "inbox.json"
OPEN_EXTENSIONS = frozenset(LOAD_EXTENSIONS) | {".zip"}
OPEN_LIMIT = 20                 # opens a minute
MAX_BODY = 16 * 1024
SOURCES = ("comfyui", "assistant", "open-with", "other")
REWRITE_EVERY = 1.0             # seconds between checks that the hand-off file is still this window's
STALE_WAIT = 2.5                # a sender finding a dead window's file waits this long for a live one's


class InboxError(ValidationError):
    """Sending did not work. The message says what to do, in words for the person."""

    def __init__(self, message: str, not_open: bool = False):
        super().__init__(message)
        self.not_open = not_open


def app_folder() -> str:
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = os.path.join(root, "Meshwright")
    os.makedirs(folder, exist_ok=True)
    return folder


def handoff_file() -> str:
    return os.path.join(app_folder(), HANDOFF_NAME)


OFF_MESSAGE = ("Meshwright is open, but it is not taking models from ComfyUI or AI assistants. In Meshwright, click Open model, then Watch a folder…, and tick 'Let ComfyUI and AI assistants send models to this window'.")


def mark_off(folder: str | None = None) -> None:
    """
    A window that has Send to Meshwright turned off says so in the hand-off file, so a
    sender can tell the person to turn it on, not to start a Meshwright that is open.
    A listening window replaces it (_keep_handoff); `unmark_off` takes it away on close.
    """
    path = os.path.join(folder, HANDOFF_NAME) if folder else handoff_file()
    _write_json(path, {"app": "Meshwright", "off": True, "pid": os.getpid()})


def unmark_off(folder: str | None = None) -> None:
    path = os.path.join(folder, HANDOFF_NAME) if folder else handoff_file()
    with contextlib.suppress(OSError, ValueError):
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)
        if isinstance(found, dict) and found.get("off") and found.get("pid") == os.getpid():
            os.remove(path)


def _write_json(path: str, data: dict) -> None:
    temp = f"{path}.{os.getpid()}.part"
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        for attempt in range(10):
            try:
                os.replace(temp, path)
                return
            except PermissionError:             # someone is reading it this instant
                time.sleep(0.01 * (attempt + 1))
    except OSError:
        pass
    with contextlib.suppress(OSError):
        os.remove(temp)


def check_model(path) -> str:
    """The model file to open, as a full path, or ValidationError saying why not."""
    if not isinstance(path, str) or not path.strip():
        raise ValidationError("No file was named. Send the path of a model file.")
    text = path.strip().strip('"').strip("'").strip()
    full = os.path.abspath(os.path.expanduser(text))
    # Judged after the path is made whole: "/\\server\\share" and "\\/server/share" become
    # "\\\\server\\share" too. Opening one would make Windows sign in to that server.
    if os.name == "nt" and (full.startswith("\\\\") or not re.fullmatch(r"[A-Za-z]:", os.path.splitdrive(full)[0])):
        raise ValidationError(
            "That file is on another computer on the network. Meshwright only opens files on "
            "this computer's own drives: copy it to a folder here first, then send it again.")
    name = os.path.basename(full)
    ext = os.path.splitext(name)[1].lower()
    if ext not in OPEN_EXTENSIONS:
        kinds = ", ".join(sorted(e.lstrip(".").upper() for e in OPEN_EXTENSIONS))
        raise ValidationError(f"{name} is not a model Meshwright opens. It opens {kinds}.")
    if not os.path.isfile(full):
        raise ValidationError(f"There is no file at {full}. Check that it was saved there.")
    size = os.path.getsize(full)
    if size <= 0:
        raise ValidationError(f"{name} is empty (0 bytes). It may still be being saved: send it again in a moment.")
    if size > MAX_FILE_MB * 1024 * 1024:
        raise ValidationError(f"{name} is larger than {MAX_FILE_MB // 1024} GB, more than Meshwright opens.")
    return full


# --------------------------------------------------------------------- the server
class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False         # on Windows it would let another program share the port
    owner: "InboxServer"

    def server_bind(self):
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        socketserver.TCPServer.server_bind(self)        # no name lookup (HTTPServer's would)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]

    def service_actions(self):
        self.owner._keep_handoff()


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    timeout = 10
    server_version = "Meshwright"
    sys_version = ""
    protocol_version = "HTTP/1.0"

    def log_message(self, format, *args):
        return                          # never: a header carries the token

    def _answer(self, code: int, body: dict):
        data = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _admitted(self) -> bool:
        owner = self.server.owner
        if self.headers.get("Origin") is not None or self.headers.get("Sec-Fetch-Site") is not None:
            self._answer(403, {"ok": False, "error": "Web pages cannot send models to Meshwright."})
            return False
        if self.headers.get("Host", "") != f"127.0.0.1:{self.server.server_port}":
            self._answer(403, {"ok": False, "error": "Wrong address."})
            return False
        given = self.headers.get("X-Meshwright-Token", "")
        if not given or not hmac.compare_digest(given.encode("utf-8", "replace"), owner.token.encode("ascii")):
            self._answer(403, {"ok": False, "error": "Wrong or missing token. Read it again from inbox.json."})
            return False
        return True

    def do_GET(self):
        if self.path != "/ping":
            self._answer(404, {"ok": False, "error": "Nothing here."})
            return
        if self._admitted():
            self._answer(200, self.server.owner.hello())

    def do_POST(self):
        if self.path != "/open":
            self._answer(404, {"ok": False, "error": "Nothing here."})
            return
        if not self._admitted():
            return
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            self._answer(415, {"ok": False, "error": "Send JSON."})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._answer(411, {"ok": False, "error": "Say how long the request is."})
            return
        if length < 0 or length > MAX_BODY:
            self._answer(413, {"ok": False, "error": "The request is too long."})
            return
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError
        except OSError:                          # it said it would send more than it did
            self._answer(400, {"ok": False, "error": "The request ended early."})
            return
        except (ValueError, UnicodeDecodeError):
            self._answer(400, {"ok": False, "error": "The request is not readable JSON."})
            return
        code, answer = self.server.owner.receive(body.get("path"), body.get("source"))
        self._answer(code, answer)

    def do_OPTIONS(self):
        self._answer(403, {"ok": False, "error": "Web pages cannot send models to Meshwright."})

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS


class InboxServer:
    """
    `on_open(path, source)` is called on the server's thread with a checked path; it
    should hand the path to the window and return quickly. An exception it raises is
    answered as an error (a ValidationError's message is passed on as it is).
    """

    def __init__(self, on_open, version: str = "", clock=time.monotonic, folder: str | None = None):
        self.on_open = on_open
        self.version = version
        self.clock = clock
        self.token = secrets.token_urlsafe(32)
        self._folder = folder
        self._server: _Server | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._opens: list[float] = []
        self._checked = 0.0
        self._port: int | None = None
        self.received = 0

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def port(self) -> int | None:
        return self._port if self._server is not None else None

    def _handoff_path(self) -> str:
        return os.path.join(self._folder, HANDOFF_NAME) if self._folder else handoff_file()

    def start(self) -> None:
        if self._server is not None:
            return
        server = _Server(("127.0.0.1", 0), _Handler)
        server.owner = self
        self._port = server.server_port
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.5},
                                        name="meshwright-inbox", daemon=True)
        self._thread.start()
        self._write_handoff()

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is None:
            return
        with contextlib.suppress(Exception):
            server.shutdown()
        with contextlib.suppress(Exception):
            server.server_close()
        self._remove_handoff(server.server_port)

    def hello(self) -> dict:
        return {"ok": True, "app": "Meshwright", "version": self.version}

    def receive(self, path, source) -> tuple[int, dict]:
        source = source if source in SOURCES else "other"
        try:
            full = check_model(path)
        except ValidationError as exc:
            return 400, {"ok": False, "error": str(exc)}
        with self._lock:
            now = self.clock()
            self._opens = [t for t in self._opens if now - t < 60.0]
            if len(self._opens) >= OPEN_LIMIT:
                return 429, {"ok": False, "error": f"More than {OPEN_LIMIT} models were sent in a minute. "
                                                   "Wait a minute, then send again."}
            self._opens.append(now)
            self.received += 1
        try:
            self.on_open(full, source)
        except ValidationError as exc:
            return 400, {"ok": False, "error": str(exc)}
        except Exception:                           # noqa: BLE001 - the sender gets a plain answer
            return 500, {"ok": False, "error": "Meshwright could not take the model just now. Try again."}
        return 200, {"ok": True, "path": full, "message": f"Sent to Meshwright: {os.path.basename(full)}"}

    # ----------------------------------------------------------- the hand-off file
    def _handoff(self) -> dict:
        return {"app": "Meshwright", "port": self._port, "token": self.token, "pid": os.getpid(),
                "version": self.version}

    def _write_handoff(self) -> None:
        _write_json(self._handoff_path(), self._handoff())

    def _remove_handoff(self, port) -> None:
        """Take the file away, if it is still this window's."""
        path = self._handoff_path()
        with contextlib.suppress(OSError, ValueError):
            with open(path, encoding="utf-8") as handle:
                found = json.load(handle)
            if isinstance(found, dict) and found.get("pid") == os.getpid() and found.get("port") == port:
                os.remove(path)

    def _keep_handoff(self) -> None:
        """
        Another window that closed took the file away, or one that crashed left its own
        behind (naming a port nobody answers on): put this one's in its place. A file of
        another window that is still running is left alone: the last opened answers.
        """
        now = self.clock()
        if now - self._checked < REWRITE_EVERY or self._server is None:
            return
        self._checked = now
        try:
            with open(self._handoff_path(), encoding="utf-8") as handle:
                found = json.load(handle)
        except FileNotFoundError:
            found = None
        except (OSError, ValueError):
            return                               # being swapped this instant, or someone else's problem
        if isinstance(found, dict) and found.get("pid") == os.getpid() and found.get("port") == self._port:
            return
        # A window that is running and listening keeps its file; one that says it is not
        # taking models gives way to this one, which is.
        if (isinstance(found, dict) and not found.get("off") and isinstance(found.get("pid"), int)
                and _pid_alive(found["pid"])):
            return
        self._write_handoff()


def _pid_alive(pid: int) -> bool:
    """Whether a process with this id is running. True when it cannot be told."""
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True
        return True
    import ctypes
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.GetLastError() == 5                     # access denied: it exists
    try:
        code = ctypes.c_ulong()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == 259                              # STILL_ACTIVE
    finally:
        kernel.CloseHandle(handle)


# --------------------------------------------------------------------- sending
def _read_handoff(folder: str | None = None) -> dict:
    path = os.path.join(folder, HANDOFF_NAME) if folder else handoff_file()
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)
    except FileNotFoundError:
        raise InboxError("Meshwright is not open. Start it, then send the model again.", not_open=True) from None
    except (OSError, ValueError):
        raise InboxError("Meshwright's inbox.json could not be read. Restart Meshwright, then try again.",
                         not_open=True) from None
    if isinstance(found, dict) and found.get("off"):
        if isinstance(found.get("pid"), int) and _pid_alive(found["pid"]):
            raise InboxError(OFF_MESSAGE)
        raise InboxError("Meshwright is not open. Start it, then send the model again.", not_open=True)
    if not isinstance(found, dict) or not isinstance(found.get("port"), int) or not found.get("token"):
        raise InboxError("Meshwright's inbox.json is damaged. Restart Meshwright, then try again.", not_open=True)
    return found


def _request(method: str, route: str, body: dict | None, timeout: float, folder: str | None) -> dict:
    """One request; when the file names a window that has gone, waits briefly for a live
    window to put its own in place (see InboxServer._keep_handoff) and asks that one."""
    deadline = time.monotonic() + STALE_WAIT
    tried = None
    while True:
        found = _read_handoff(folder)
        if (found.get("port"), found.get("token")) == tried:
            if time.monotonic() >= deadline:
                raise InboxError("Meshwright is not answering. It may have closed: start it, then send the "
                                 "model again.", not_open=True)
            time.sleep(0.25)
            continue
        tried = (found.get("port"), found.get("token"))
        try:
            return _ask(found, method, route, body, timeout)
        except InboxError as exc:
            if not exc.not_open or not getattr(exc, "refused", False) or time.monotonic() >= deadline:
                raise


def _ask(found: dict, method: str, route: str, body: dict | None, timeout: float) -> dict:
    port = found["port"]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"X-Meshwright-Token": str(found["token"])}
    if data is not None:
        headers["Content-Type"] = "application/json"
    try:
        conn.request(method, route, body=data, headers=headers)
        reply = conn.getresponse()
        raw = reply.read(MAX_BODY)
    except ConnectionRefusedError:
        exc = InboxError("Meshwright is not answering. It may have closed: start it, then send the model again.",
                         not_open=True)
        exc.refused = True
        raise exc from None
    except (ConnectionError, socket.timeout, OSError):
        raise InboxError("Meshwright is not answering. It may have closed: start it, then send the model again.",
                         not_open=True) from None
    finally:
        conn.close()
    try:
        answer = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise InboxError("Something else answered in Meshwright's place. Restart Meshwright, then try again.",
                         not_open=True) from None
    if not isinstance(answer, dict) or not answer.get("ok"):
        error = answer.get("error") if isinstance(answer, dict) else None
        raise InboxError(error or "Meshwright refused the model.")
    return answer


def ping(timeout: float = 2.0, folder: str | None = None) -> dict:
    """{"ok", "app", "version"} from the window that is open, or InboxError."""
    return _request("GET", "/ping", None, timeout, folder)


def send(path: str, source: str = "other", timeout: float = 5.0, folder: str | None = None) -> dict:
    """Hand a model to the open window. The path is checked here first, so a mistake
    is explained even when no window is open. Returns the window's answer."""
    full = check_model(path)
    return _request("POST", "/open", {"path": full, "source": source}, timeout, folder)
