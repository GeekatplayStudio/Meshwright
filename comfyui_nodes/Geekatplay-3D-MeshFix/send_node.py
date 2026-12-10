"""
"Send to Meshwright": open the model a workflow made in the Meshwright window, in a
tab of its own, with no saving and opening by hand.

Connect either a mesh (MESH, from the Meshwright nodes or ComfyUI's own 3D nodes) or
the path of a saved model (the file_path / glb_path output of a save node). A mesh is
saved first, as a GLB in ComfyUI's output folder under meshwright/.

How it reaches Meshwright: the open window listens on this computer only
(127.0.0.1) and writes its address and a one-time password (token) to
%LOCALAPPDATA%\\Meshwright\\inbox.json. This node reads that file and asks the window
to open the file. Nothing else is sent, and nothing leaves this computer. When no
window is open, the node starts Meshwright with the model (if the nodes were
installed from Meshwright, which records where it is), or says to start it.

Standard library only (plus trimesh, which ComfyUI's 3D nodes bring, to save a mesh),
so it loads even where the other Meshwright nodes cannot.
"""
import http.client
import json
import os
import socket
import subprocess
import time

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_CONFIG_PATH = os.path.join(_THIS_DIR, "meshwright_config.json")
OPENS = {".blend", ".obj", ".fbx", ".glb", ".gltf", ".stl", ".ply", ".3ds", ".dae", ".3mf", ".off", ".zip"}


class SendError(Exception):
    def __init__(self, message, not_open=False):
        super().__init__(message)
        self.not_open = not_open


def _output_dir():
    try:
        import folder_paths
        return folder_paths.get_output_directory()
    except Exception:
        return os.path.abspath("output")


def resolve_path(file_path):
    """The model file named by a save node's output (absolute, or inside ComfyUI's output folder)."""
    text = str(file_path or "").strip().strip('"').strip("'").strip()
    if not text:
        return ""
    if os.path.isabs(text):
        return text
    for base in (_output_dir(), os.getcwd()):
        candidate = os.path.abspath(os.path.join(base, text))
        if os.path.isfile(candidate):
            return candidate
    return os.path.abspath(os.path.join(_output_dir(), text))


def _safe_name(name):
    keep = "".join(c if (c.isalnum() or c in "-_ ") else "_" for c in str(name or "").strip())
    return keep.strip(" ._")[:60] or "comfyui"


def save_mesh(mesh, name):
    """Save a MESH input as a GLB in output/meshwright/. Returns its path."""
    try:
        import numpy as np
        import trimesh
    except ImportError:
        raise SendError("Saving a mesh needs trimesh, which is not installed in this ComfyUI. Connect the "
                        "file path from a save node instead.") from None
    m = mesh
    if isinstance(m, dict) and "mesh" in m:
        m = m["mesh"]
    if not isinstance(m, (trimesh.Trimesh, trimesh.Scene)):
        verts = getattr(m, "vertices", None) if not isinstance(m, dict) else m.get("vertices")
        faces = getattr(m, "faces", None) if not isinstance(m, dict) else m.get("faces")
        if verts is None or faces is None:
            raise SendError("This input is not a mesh Meshwright can read. Connect the file path from a save "
                            "node instead.")
        verts, faces = [x.detach().cpu().numpy() if hasattr(x, "detach") else np.asarray(x) for x in (verts, faces)]
        if verts.ndim == 3:                     # ComfyUI's own MESH holds a batch: the first one
            verts, faces = verts[0], faces[0]
        m = trimesh.Trimesh(vertices=verts, faces=faces.astype(np.int64), process=False)
    folder = os.path.join(_output_dir(), "meshwright")
    os.makedirs(folder, exist_ok=True)
    base = _safe_name(name)
    for n in range(1, 100000):
        path = os.path.join(folder, f"{base}_{n:05d}.glb")
        if not os.path.exists(path):
            break
    m.export(path)
    return path


def _handoff():
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    path = os.path.join(root, "Meshwright", "inbox.json")
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)
    except FileNotFoundError:
        raise SendError("Meshwright is not open.", not_open=True) from None
    except (OSError, ValueError):
        raise SendError("Meshwright's inbox.json could not be read. Restart Meshwright.", not_open=True) from None
    if isinstance(found, dict) and found.get("off"):
        if _pid_alive(found.get("pid")):
            raise SendError("Meshwright is open, but it is not taking models from ComfyUI or AI assistants. In Meshwright, click Open model, then Watch a folder…, and tick 'Let ComfyUI and AI assistants send models to this window'.")
        raise SendError("Meshwright is not open.", not_open=True)
    if not isinstance(found, dict) or not isinstance(found.get("port"), int) or not found.get("token"):
        raise SendError("Meshwright's inbox.json is damaged. Restart Meshwright.", not_open=True)
    return found


def _pid_alive(pid):
    """Whether the Meshwright that wrote the file is still running. True when it cannot be told."""
    if not isinstance(pid, int) or pid <= 0:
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
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return ctypes.GetLastError() == 5
    try:
        code = ctypes.c_ulong()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == 259
    finally:
        kernel.CloseHandle(handle)


_started = {"at": 0.0}          # when this node last started Meshwright
START_WAIT = 30.0


def _handoff_soon():
    """The hand-off file; if this node started Meshwright moments ago, wait for it to be ready
    rather than starting a second one."""
    while True:
        try:
            return _handoff()
        except SendError:
            if time.monotonic() - _started["at"] > START_WAIT:
                raise
            time.sleep(0.5)


def send_to_window(path, timeout=5.0):
    """
    Ask the open Meshwright window to open `path`. Returns its answer. While a Meshwright
    this node started is still starting, or a window that crashed left its file behind
    (another window replaces it within a second or so), it waits rather than giving up.
    """
    stale_until = time.monotonic() + 2.5
    while True:
        found = _handoff_soon()
        try:
            return _ask(found, path, timeout)
        except SendError as exc:
            starting = time.monotonic() - _started["at"] <= START_WAIT
            if not exc.not_open or not (starting or time.monotonic() < stale_until):
                raise
            time.sleep(0.5)


def _ask(found, path, timeout):
    conn = http.client.HTTPConnection("127.0.0.1", found["port"], timeout=timeout)
    try:
        conn.request("POST", "/open", body=json.dumps({"path": path, "source": "comfyui"}).encode("utf-8"),
                     headers={"X-Meshwright-Token": str(found["token"]), "Content-Type": "application/json"})
        raw = conn.getresponse().read(16384)
    except (ConnectionError, socket.timeout, OSError):
        raise SendError("Meshwright is not answering; it may have closed.", not_open=True) from None
    finally:
        conn.close()
    try:
        answer = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise SendError("Something else answered in Meshwright's place. Restart Meshwright.", not_open=True) from None
    if not isinstance(answer, dict) or not answer.get("ok"):
        error = answer.get("error") if isinstance(answer, dict) else None
        raise SendError(error or "Meshwright refused the model.")
    return answer


def _launch_command():
    try:
        with open(_CONFIG_PATH, encoding="utf-8") as handle:
            cfg = json.load(handle)
    except (OSError, ValueError):
        return None
    command = cfg.get("meshwright_launch")
    if isinstance(command, list) and command and all(isinstance(c, str) for c in command) and os.path.isfile(command[0]):
        return command
    return None


def start_meshwright(path):
    """Start Meshwright with the model. False when it is not known where Meshwright is."""
    command = _launch_command()
    if command is None:
        return False
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    where = os.path.dirname(command[-1])
    if os.path.basename(where).lower() == "packaging":   # run from source: the project's own folder
        where = os.path.dirname(where)
    subprocess.Popen(command + [path], cwd=where or None, close_fds=True,
                     creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    _started["at"] = time.monotonic()
    return True


class MeshwrightSendToApp:
    """Open the model in the Meshwright window, in a tab of its own."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {},
            "optional": {
                "mesh": ("MESH",),
                "file_path": ("STRING", {"default": "", "tooltip": "A saved model: the file_path or glb_path "
                                         "output of a save node, or a path typed here. Used instead of mesh."}),
                "name": ("STRING", {"default": "comfyui", "tooltip": "File name for a mesh saved to send."}),
                "start_meshwright": ("BOOLEAN", {"default": True, "label_on": "start it if closed",
                                                 "label_off": "only if open"}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("status",)
    FUNCTION = "send"
    CATEGORY = "Meshwright 3D"
    OUTPUT_NODE = True

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("nan")                       # send every time the workflow runs

    def send(self, mesh=None, file_path="", name="comfyui", start_meshwright=True):
        path = resolve_path(file_path)
        if not path:
            if mesh is None:
                raise SendError("Connect a mesh, or the file path from a save node, to send to Meshwright.")
            path = save_mesh(mesh, name)
        if os.path.splitext(path)[1].lower() not in OPENS:
            raise SendError(f"{os.path.basename(path)} is not a model Meshwright opens (GLB, OBJ, STL, 3MF, "
                            "FBX, PLY, and others).")
        if not os.path.isfile(path):
            raise SendError(f"There is no file at {path}. Check the save node's output.")
        try:
            answer = send_to_window(path)
            status = answer.get("message") or f"Sent to Meshwright: {os.path.basename(path)}"
        except SendError as exc:
            if not exc.not_open:
                raise
            if start_meshwright and start_meshwright_safe(path):
                status = f"Meshwright was not open, so it is starting with {os.path.basename(path)}."
            else:
                raise SendError(f"{exc} Start Meshwright, then run the workflow again. (To let this node start "
                                "it, install the ComfyUI nodes again from Meshwright's ComfyUI Nodes button.)"
                                ) from None
        print(f"[Meshwright] {status}")
        return {"ui": {"text": [status]}, "result": (status,)}


def start_meshwright_safe(path):
    try:
        return start_meshwright(path)
    except OSError:
        return False


SEND_NODE_CLASS_MAPPINGS = {"MeshwrightSendToApp": MeshwrightSendToApp}
SEND_NODE_DISPLAY_NAME_MAPPINGS = {"MeshwrightSendToApp": "Send to Meshwright 📤"}
