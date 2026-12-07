"""
Crash-safe session store.

Every accepted mesh state is written (in a background thread) as a compressed
.npz next to a journal.json describing the operations. If the app dies, the
next start finds the unfinished session and can restore the last good state.
"""
import json
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import trimesh

KEEP_STATES = 30


def sessions_root() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    root = os.path.join(base, "Meshwright", "sessions")
    os.makedirs(root, exist_ok=True)
    return root


class SessionStore:
    def __init__(self, session_id: str | None = None):
        self.session_id = session_id or time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"
        self.dir = os.path.join(sessions_root(), self.session_id)
        os.makedirs(self.dir, exist_ok=True)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mw-autosave")
        self._lock = threading.Lock()
        self.journal = {"session": self.session_id, "source_file": None, "states": [], "closed": False}
        self._write_journal()

    # ------------------------------------------------------------ writing
    def save_state(self, state_id: int, mesh: trimesh.Trimesh, operation: str, summary: dict):
        """Queue a snapshot; returns immediately."""
        v = np.ascontiguousarray(mesh.vertices, dtype=np.float64)
        f = np.ascontiguousarray(mesh.faces, dtype=np.int64)
        entry = {"id": state_id, "operation": operation, "time": time.strftime("%H:%M:%S"),
                 "faces": len(f), "vertices": len(v), "summary": summary,
                 "file": f"state_{state_id:04d}.npz"}
        self._pool.submit(self._write_state, entry, v, f)

    def _write_state(self, entry, v, f):
        path = os.path.join(self.dir, entry["file"])
        tmp = path + ".tmp"
        try:
            with open(tmp, "wb") as fh:          # explicit handle: numpy would append ".npz" to a bare name
                np.savez_compressed(fh, vertices=v, faces=f)
            os.replace(tmp, path)
            with self._lock:
                self.journal["states"].append(entry)
                self._trim_locked()
                self._write_journal()
        except Exception:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def _trim_locked(self):
        while len(self.journal["states"]) > KEEP_STATES:
            old = self.journal["states"].pop(0)
            try:
                os.remove(os.path.join(self.dir, old["file"]))
            except OSError:
                pass

    def set_source(self, path: str):
        with self._lock:
            self.journal["source_file"] = path
            self._write_journal()

    def _write_journal(self):
        tmp = os.path.join(self.dir, "journal.json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.journal, fh, indent=1)
        os.replace(tmp, os.path.join(self.dir, "journal.json"))

    def load_state(self, state_id: int) -> trimesh.Trimesh | None:
        self.flush()
        with self._lock:
            entry = next((s for s in self.journal["states"] if s["id"] == state_id), None)
        if entry is None:
            return None
        path = os.path.join(self.dir, entry["file"])
        if not os.path.exists(path):
            return None
        # Closed at once: an .npz read lazily keeps its file open, and Windows then
        # refuses to delete the session folder once it has been recovered.
        with np.load(path, allow_pickle=False) as data:
            return trimesh.Trimesh(vertices=np.asarray(data["vertices"]), faces=np.asarray(data["faces"]),
                                   process=False)

    def flush(self):
        """Block until queued snapshots are on disk."""
        self._pool.submit(lambda: None).result()

    def reset(self):
        """Forget the current model and start a clean journal in the same session.

        Used when the workspace is emptied: the snapshots describe a model the
        app no longer holds, so keeping them would offer a stale recovery.
        """
        self.flush()
        with self._lock:
            for entry in self.journal["states"]:
                try:
                    os.remove(os.path.join(self.dir, entry["file"]))
                except OSError:
                    pass
            self.journal["source_file"] = None
            self.journal["states"] = []
            self.journal["closed"] = False
            self._write_journal()

    def close(self, delete: bool = True):
        self.flush()
        with self._lock:
            self.journal["closed"] = True
            self._write_journal()
        self._pool.shutdown(wait=True)
        if delete:
            self.delete()

    def leave_for_recovery(self, reason: str):
        """
        Stop writing, with every queued snapshot on disk, and leave the session unfinished so
        the next start offers it back. `reason` lets that offer say why (e.g. "update"),
        rather than talk about a crash that did not happen.
        """
        self.flush()
        with self._lock:
            self.journal["reason"] = reason
            self._write_journal()
        self._pool.shutdown(wait=True)

    def delete(self):
        _remove_folder(self.dir)

    # ------------------------------------------------------------ recovery
    @staticmethod
    def find_recoverable() -> list:
        """Sessions that were not closed cleanly and still hold a snapshot."""
        root = sessions_root()
        found = []
        for name in sorted(os.listdir(root), reverse=True):
            jpath = os.path.join(root, name, "journal.json")
            if not os.path.exists(jpath):
                continue
            try:
                with open(jpath, encoding="utf-8") as fh:
                    j = json.load(fh)
            except Exception:
                continue
            if j.get("closed") or not j.get("states"):
                continue
            last = j["states"][-1]
            if not os.path.exists(os.path.join(root, name, last["file"])):
                continue
            found.append({"session": name, "source_file": j.get("source_file"), "last": last,
                          "states": len(j["states"]), "reason": j.get("reason")})
        return found

    @classmethod
    def restore_session(cls, session_id: str):
        sessions = {s["session"]: s for s in cls.find_recoverable()}
        if session_id not in sessions:
            return None, None
        info = sessions[session_id]
        store = cls(session_id=session_id)
        store.journal["states"] = [info["last"]]
        mesh = store.load_state(info["last"]["id"])
        store._pool.shutdown(wait=False)
        return mesh, info

    @staticmethod
    def discard(session: str):
        # Only ever one session's own folder: an empty or dotted name must not turn
        # into the sessions folder itself, now that removal takes subfolders too.
        name = os.path.basename(str(session or "").strip().rstrip("/\\"))
        if not name or name in (".", ".."):
            return
        _remove_folder(os.path.join(sessions_root(), name))


def _remove_folder(path: str) -> None:
    """A session folder and everything in it, including the `park` folder of undo
    files a model keeps there (engine/park.py)."""
    shutil.rmtree(path, ignore_errors=True)
