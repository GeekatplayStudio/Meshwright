"""
Runs Meshwright in the background and asks it to do the work.

ComfyUI has its own Python, where Meshwright's repair and colour engines cannot load. So
the nodes do not import them: they start the Meshwright that is installed on this computer
with no window (the same background mode AI assistants use, `--mcp`) and talk to it over
its input and output. Every node then has everything the program has, in any ComfyUI.

One Meshwright stays ready between nodes, and ends after ten quiet minutes or with ComfyUI.
Nothing leaves this computer. Standard library only.

Geekatplay Studio - Vladimir Chopine - geekatplay.com
"""
import atexit
import base64
import contextlib
import json
import os
import queue
import subprocess
import sys
import threading

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(_THIS_DIR, "meshwright_config.json")
DOWNLOAD = "https://github.com/GeekatplayStudio/Meshwright/releases/latest"
IDLE_SECONDS = 600
START_SECONDS = 120          # the first start after Windows does can be slow: the disk, the antivirus
CLOSED = object()


# Meshwright's explanations name its own buttons; what to do about them in a workflow.
HERE = (("Repair first", "In ComfyUI: put a Fix Mesh or Make Printable node before this one."),
        ("(Pieces)", "In ComfyUI: put a Fix Mesh node before this one, with pieces set to 'largest piece only'."),
        ("no colours to work from", "In ComfyUI: connect a model that has a texture, or put Apply PBR Textures before "
                                    "this node."))


class MeshwrightError(Exception):
    """Something the person can act on. The message is what the node shows."""


def config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as handle:
            found = json.load(handle)
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def launch_command():
    """What starts Meshwright: as recorded when the nodes were installed, else where Setup puts it,
    else the project these nodes are run from. None when there is no Meshwright."""
    command = config().get("meshwright_launch")
    if (isinstance(command, list) and command and all(isinstance(c, str) for c in command)
            and all(os.path.isfile(c) for c in command)):
        return command
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("PROGRAMFILES", "")):
        for parts in (("Programs", "Meshwright", "Meshwright.exe"), ("Meshwright", "Meshwright.exe")):
            installed = os.path.join(base, *parts)
            if base and os.path.isfile(installed):
                return [installed]
    root = os.path.dirname(os.path.dirname(_THIS_DIR))
    launcher = os.path.join(root, "packaging", "launcher.py")
    if os.path.isfile(launcher):
        for python in (os.path.join(root, ".venv", "Scripts", "pythonw.exe"),
                       os.path.join(root, ".venv", "bin", "python"), sys.executable):
            if os.path.isfile(python):
                return [python, launcher]
    return None


def _check_interrupt():
    """Raises ComfyUI's own exception when the person pressed Cancel."""
    with contextlib.suppress(ImportError):
        from comfy.model_management import throw_exception_if_processing_interrupted
        throw_exception_if_processing_interrupted()


def show_progress(text, node_id):
    """Writes `text` under the node while it works, in ComfyUI versions that can."""
    if node_id is None:
        return
    with contextlib.suppress(Exception):
        from server import PromptServer
        PromptServer.instance.send_progress_text(text, str(node_id))


class _Process:
    """One running Meshwright."""

    def __init__(self):
        command = launch_command()
        if command is None:
            raise MeshwrightError(
                "These nodes use the Meshwright program, and it was not found on this computer. Install it from "
                f"{DOWNLOAD}, open it, click ComfyUI Nodes, and install the nodes again. Then restart ComfyUI.")
        # ComfyUI's own Python settings would break a Meshwright that runs from source.
        env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
        try:
            self.process = subprocess.Popen(
                command + ["--mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                cwd=os.path.dirname(command[0]), env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            raise MeshwrightError(f"Meshwright could not be started ({exc.strerror or exc}). Open it once yourself; "
                                  f"if it does not open either, install it again from {DOWNLOAD}.") from None
        self.answers = queue.Queue()
        self.last_id = 0
        threading.Thread(target=self._read, name="meshwright-reader", daemon=True).start()
        try:
            self.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "comfyui", "version": "1"}}, timeout=START_SECONDS)
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except BaseException:
            self.stop()
            raise

    def _read(self):
        for line in self.process.stdout:
            with contextlib.suppress(ValueError):
                self.answers.put(json.loads(line.decode("utf-8")))
        self.answers.put(CLOSED)

    def _send(self, message):
        try:
            self.process.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
            self.process.stdin.flush()
        except (OSError, ValueError):
            raise self._gone() from None

    @staticmethod
    def _gone():
        return MeshwrightError("Meshwright stopped while working on this model. Run the workflow again. If it keeps "
                               "happening, open the model in the Meshwright window: it may need more memory than "
                               "this computer has free, and Reduce makes it lighter.")

    def ask(self, method, params, on_progress=None, timeout=None):
        """One request. Waits as long as Meshwright keeps working, but stops when ComfyUI's run is cancelled."""
        self.last_id += 1
        mine, waited = self.last_id, 0.0
        self._send({"jsonrpc": "2.0", "id": mine, "method": method, "params": params})
        while True:
            _check_interrupt()
            try:
                answer = self.answers.get(timeout=0.25)
            except queue.Empty:
                waited += 0.25
                if timeout and waited > timeout:
                    raise MeshwrightError("Meshwright did not start in time. Open it once yourself to see what it "
                                          "says, close it, and run the workflow again.") from None
                continue
            if answer is CLOSED:
                raise self._gone()
            if answer.get("method") == "notifications/progress" and on_progress:
                on_progress(answer.get("params", {}).get("message") or "Working")
            if answer.get("id") == mine and "method" not in answer:
                if "error" in answer:
                    raise MeshwrightError(str(answer["error"].get("message") or "Meshwright refused the request."))
                return answer.get("result") or {}

    def alive(self):
        return self.process.poll() is None

    def stop(self, wait=0.0):
        """Closing its input asks it to finish; it is ended if it does not."""
        with contextlib.suppress(OSError, ValueError):
            self.process.stdin.close()
        try:
            self.process.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            self.process.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.process.wait(timeout=5)


_lock = threading.RLock()
_running = {"process": None, "timer": None}


def shut_down():
    """End the background Meshwright, if one runs."""
    with _lock:
        process, _running["process"] = _running["process"], None
        timer, _running["timer"] = _running["timer"], None
        if timer:
            timer.cancel()
        if process:
            process.stop(wait=5.0)


atexit.register(shut_down)


class Session:
    """What a node uses: call Meshwright's tools on one model."""

    def __init__(self, process, node_id):
        self._process, self._node_id = process, node_id

    def say(self, text):
        show_progress(text, self._node_id)

    def raw(self, tool, **arguments):
        result = self._process.ask("tools/call", {
            "name": tool, "arguments": arguments, "_meta": {"progressToken": self._process.last_id + 1}},
            on_progress=self.say)
        blocks = result.get("content") or []
        text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        if result.get("isError") or text.startswith("Unknown tool"):
            if "nknown tool" in text or "validation error" in text:
                raise MeshwrightError("The Meshwright on this computer is older than these nodes. Update it (in "
                                      f"Meshwright, or from {DOWNLOAD}), then restart ComfyUI.")
            raise MeshwrightError(text or "Meshwright could not do this.")
        return blocks, text

    def call(self, tool, allow_rejected=False, **arguments):
        """Run one tool. Its answer, or MeshwrightError with Meshwright's own explanation."""
        _, text = self.raw(tool, **arguments)
        try:
            answer = json.loads(text)
        except ValueError:
            return {"success": True, "text": text}
        if not answer.get("success", True) and not (allow_rejected and answer.get("rejected")):
            said = answer.get("error") or answer.get("reason") or "Meshwright could not do this."
            raise MeshwrightError("\n".join([said] + [hint for words, hint in HERE if words in said]))
        return answer

    def picture(self, view="iso", size=768):
        """A PNG of the model, as bytes."""
        for block in self.raw("snapshot", view=view, size=size)[0]:
            if block.get("type") == "image":
                return base64.b64decode(block["data"])
        raise MeshwrightError("Meshwright could not draw this model.")


@contextlib.contextmanager
def session(node_id=None):
    """`with session(unique_id) as mw:` a Meshwright to work with; its model is closed afterwards."""
    with _lock:
        if _running["timer"]:
            _running["timer"].cancel()
            _running["timer"] = None
        if _running["process"] is None or not _running["process"].alive():
            show_progress("Starting Meshwright", node_id)
            _running["process"] = _Process()
        process = _running["process"]
        try:
            yield Session(process, node_id)
            process.ask("tools/call", {"name": "close_model", "arguments": {}})
        except MeshwrightError:
            # It answered, so it is well: only the model goes. If it did not, so does the process.
            try:
                process.ask("tools/call", {"name": "close_model", "arguments": {}})
            except BaseException:
                shut_down()
            raise
        except BaseException:
            # Cancelled, or a mistake of ours: it may still be working on the model, so end it.
            _running["process"] = None
            process.stop()
            raise
        finally:
            if _running["process"]:
                timer = threading.Timer(IDLE_SECONDS, _idle)
                timer.daemon = True
                _running["timer"] = timer
                timer.start()


def _idle():
    if _lock.acquire(blocking=False):            # a node that just started keeps it
        try:
            if _running["timer"] is not None:
                shut_down()
        finally:
            _lock.release()
