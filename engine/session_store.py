"""
Crash recovery, and tabs that come back after Meshwright is closed and started again
(docs/design/MODEL_TABS.md §4.3, §5f).

**The folder of one run of the window** (version 2, Phase 5)::

    %LOCALAPPDATA%\\Meshwright\\sessions\\<run>\\workspace.json   the tabs, their order, the one on screen,
                                                                 which process owns the folder, and how it ended
                                               \\tab-1\\tab.json  one tab's model: engine/park.py's bundle,
                                               \\tab-1\\*.npy     written last, so it is the commit marker

Every tab's model is written there as it changes (`ParkMixin._checkpoint`, run on
one background thread, `AUTOSAVER`): the arrays a change made, raw, then `tab.json`.
Nothing is written twice: arrays already on disk (the undo files, the previous
checkpoint's) are named again, not copied. Colours, UVs, paint and texture maps are
part of it, so are undo and redo.

**How a run ends** is in `workspace.json`'s `state`:

- `open`: the window is running, or it stopped without closing (a crash, the power,
  Task Manager). An `open` run whose owner is no longer running is a crash.
- `restore`: the window was closed, normally (`reason` "quit") or to install an
  update ("update"). Its tabs come back at the next start, put away on disk.
- `closed`: nothing in it is wanted any more (tests, a run with no models).

The next start takes over the newest run to restore (`Workspace.restore_previous`),
so its tabs, files and folder are simply this run's from then on: nothing is moved
or copied.

**Version 1** (2.2.0 and the phases before 5): `sessions/<id>/journal.json` and
`state_NNNN.npz`, the shape only, one folder per model. Nothing writes it any more,
but a 2.2.0 that crashed or closed to update leaves one, so it is still found
(`find_recoverable`), offered and restored (`restore_session`) exactly as before.

**Deleting.** Only ever a folder directly inside the sessions folder, with a name
Meshwright gives (`_session_path`), and never: the run of this process, a run
whose owner is still running, a run waiting to be restored, or a damaged tab's files
younger than 30 days (`tidy`).
"""
import json
import os
import re
import shutil
import threading
import time
import weakref

import numpy as np
import trimesh

KEEP_STATES = 30

RUN_FILE = "workspace.json"
CLAIM_FILE = "owner.lock"                 # locked by the window that owns the run (RunClaim)
RUN_KIND = "meshwright-workspace"
RUN_SCHEMA = 1
TAB_PREFIX = "tab-"
BUNDLE = "tab.json"                       # engine/park.py BUNDLE, repeated so this module imports nothing heavy
DAMAGED_KEEP_S = 30 * 24 * 3600           # a tab that could not be read back: its files stay this long
STALE_S = 24 * 3600                       # an empty or finished folder whose owner is gone, after this long

# Names Meshwright gives session folders: <date>-<time>-<pid>, then -<n> (a second run
# in the same second) or -t<n> (a tab's own folder before Phase 5).
_SESSION_NAME = re.compile(r"^\d{8}-\d{6}-\d+(?:-t?\d+)?$")
_TAB_NAME = re.compile(r"^tab-(\d+)$")


def sessions_root() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    root = os.path.join(base, "Meshwright", "sessions")
    os.makedirs(root, exist_ok=True)
    return root


def _session_path(name) -> str | None:
    """
    The folder of the session called `name`, or None if that is not a session folder's
    name. Only ever a folder directly inside the sessions folder: an empty, dotted or
    path-like name must never turn into the sessions folder itself or something above it.
    """
    name = os.path.basename(str(name or "").strip().rstrip("/\\"))
    if not name or name in (".", "..") or not _SESSION_NAME.match(name):
        return None
    root = os.path.realpath(sessions_root())
    path = os.path.realpath(os.path.join(root, name))
    if os.path.dirname(path) != root:
        return None
    return path


def _remove_folder(path: str) -> None:
    """A session folder and everything in it."""
    shutil.rmtree(path, ignore_errors=True)


# ====================================================================== who owns a run
_me = None


def _myself() -> tuple:
    """(pid, start time) of this process: a pid alone can be reused by another program."""
    global _me
    if _me is None:
        started = None
        try:
            import psutil
            started = float(psutil.Process().create_time())
        except Exception:                                  # noqa: BLE001 - then the pid alone
            pass
        _me = (os.getpid(), started)
    return _me


def owner_alive(pid, created) -> bool:
    """
    Whether the process that wrote a run is still running. A pid Windows has since
    given to another program does not count: the start time must match too. If the
    answer cannot be had, the owner is taken to be alive, so nothing is deleted or
    taken from under it (the run is looked at again at the next start).
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if pid == os.getpid():
        mine = _myself()[1]
        return created is None or mine is None or abs(float(created) - mine) < 2.0
    try:
        import psutil
        proc = psutil.Process(pid)
        if created is None:
            return proc.is_running()
        return abs(float(proc.create_time()) - float(created)) < 2.0
    except (OverflowError, ValueError):
        return False                                       # a number no process can have
    except Exception as why:                               # noqa: BLE001
        name = type(why).__name__
        if name in ("NoSuchProcess", "ZombieProcess"):
            return False
        return True                                        # AccessDenied and the like: assume running


def _pid_from_name(name: str):
    m = re.match(r"^\d{8}-\d{6}-(\d+)", name)
    return int(m.group(1)) if m else None


# ====================================================================== who may take a run
class RunClaim:
    """
    A lock on a run folder's `owner.lock`, held by the one window that owns the run.

    The system keeps it, not a file's contents: it goes when its holder lets go or its
    process ends in any way (a crash included), so a stale claim can never block a
    start. Two windows started at the same moment can both see a run to bring back;
    only the one that gets the lock takes it. The lock covers one byte past the end of
    an empty file, so nothing is ever read or written through it. Locks are per
    handle: a second claim from the same process is refused too.
    """

    def __init__(self, folder: str):
        self.path = os.path.join(folder, CLAIM_FILE)
        self._fh = None

    @property
    def held(self) -> bool:
        return self._fh is not None

    def acquire(self) -> bool | None:
        """True: ours now. False: another window holds it. None: no lock could be made here."""
        if self._fh is not None:
            return True
        try:
            fh = open(self.path, "a+b")
        except OSError:
            return None
        try:
            _lock_byte(fh)
        except OSError:
            fh.close()
            return False
        self._fh = fh
        return True

    def release(self) -> None:
        fh, self._fh = self._fh, None
        if fh is None:
            return
        try:
            _unlock_byte(fh)
        except OSError:
            pass
        finally:
            fh.close()


try:
    import msvcrt

    def _lock_byte(fh) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock_byte(fh) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
except ImportError:                                        # not Windows: an advisory lock does the same
    import fcntl

    def _lock_byte(fh) -> None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock_byte(fh) -> None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def claimed_elsewhere(folder: str) -> bool:
    """Whether another window holds this run's claim right now."""
    probe = RunClaim(folder)
    if not os.path.exists(probe.path):
        return False                                       # never claimed (or by a version before 2.3.2)
    got = probe.acquire()
    probe.release()
    return got is False


# ====================================================================== one run: workspace.json
def _write_json(path: str, doc, sync: bool = False) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
        if sync:
            fh.flush()
            os.fsync(fh.fileno())
    os.replace(tmp, path)


def read_run(folder: str) -> dict | None:
    """A run's workspace.json, or None if there is none or it cannot be read."""
    try:
        with open(os.path.join(folder, RUN_FILE), encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("kind") != RUN_KIND:
        return None
    return doc


def tab_folders(folder: str) -> list:
    """The `tab-N` folders of a run, in the order they were made."""
    found = []
    try:
        for entry in os.scandir(folder):
            m = _TAB_NAME.match(entry.name)
            if m and entry.is_dir():
                found.append((int(m.group(1)), entry.name))
    except OSError:
        return []
    return [name for _, name in sorted(found)]


def _has_bundle(folder: str) -> bool:
    return os.path.isfile(os.path.join(folder, BUNDLE))


class SessionRun:
    """
    One window's session folder: `workspace.json` and one folder per tab.

    The workspace writes `workspace.json` (`write`) whenever its tabs change: one is
    opened, closed, switched to or moved. It is tiny and replaced in one step, so a
    crash leaves either the old list or the new one. A tab folder the list does not
    name yet (a model whose first save landed just before a crash, before the list
    did) is still found (`tabs_to_restore`).
    """

    def __init__(self, folder: str, doc: dict | None = None):
        self.dir = folder
        self.name = os.path.basename(folder)
        self._lock = threading.RLock()
        doc = doc or {}
        # Folders of tabs that were closed but could not be deleted at once (a virus
        # scanner holding a file): listed, so they are never brought back.
        self.closed = set(doc.get("closed") or [])
        # Tabs whose files could not be read back: kept a while, never brought back.
        self.damaged = list(doc.get("damaged") or [])
        self.last = doc
        self.claim = RunClaim(folder)

    @classmethod
    def create(cls, name: str | None = None) -> "SessionRun":
        root = sessions_root()
        base = name or time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"
        candidate, n = base, 1
        while True:
            try:
                os.makedirs(os.path.join(root, candidate))
                break
            except FileExistsError:
                n += 1
                candidate = f"{base}-{n}"
        run = cls(os.path.join(root, candidate))
        run.claim.acquire()                                # a new folder: nobody else can hold it
        run.write([], None, "open")
        return run

    def new_tab_folder(self) -> str:
        with self._lock:
            used = [int(_TAB_NAME.match(n).group(1)) for n in tab_folders(self.dir)]
            used += [int(m.group(1)) for m in (_TAB_NAME.match(c) for c in self.closed) if m]
            n = max(used, default=0) + 1
            while True:
                path = os.path.join(self.dir, f"{TAB_PREFIX}{n}")
                try:
                    os.makedirs(path)
                    return path
                except FileExistsError:
                    n += 1

    def write(self, tabs: list, active, state: str = "open", reason=None) -> dict:
        """Replace workspace.json. `tabs`: [{id, folder, name, file_path, keep}], in order."""
        pid, created = _myself()
        with self._lock:
            self._tidy_closed()
            doc = {"schema": RUN_SCHEMA, "kind": RUN_KIND, "pid": pid, "created": created,
                   "state": state, "reason": reason, "saved": time.time(),
                   "saved_text": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "active": active, "tabs": list(tabs), "closed": sorted(self.closed),
                   "damaged": list(self.damaged)}
            try:
                from engine.version import __version__
                doc["version"] = __version__
            except Exception:                              # noqa: BLE001
                pass
            # Flushed to the disk when the run ends: that is the one write the next
            # start depends on, and it happens once.
            _write_json(os.path.join(self.dir, RUN_FILE), doc, sync=state != "open")
            self.last = doc
            if state != "open":
                # The run is finished with: the next window may take it at once, even
                # while this one is still on its way out (an update starts the new
                # version before the old has quite gone).
                self.claim.release()
            return doc

    def _tidy_closed(self) -> None:
        for folder in list(self.closed):
            path = os.path.join(self.dir, folder)
            if not os.path.exists(path):
                self.closed.discard(folder)
                continue
            _remove_folder(path)
            if not os.path.exists(path):
                self.closed.discard(folder)

    def remove_tab_folder(self, path: str) -> None:
        """
        A closed tab's folder goes. It is listed as closed first, so that if it cannot be
        deleted completely right now, what is left is never taken for a tab to bring back.
        """
        folder = os.path.basename(os.path.normpath(path))
        if os.path.normcase(os.path.dirname(os.path.normpath(path))) != os.path.normcase(os.path.normpath(self.dir)) \
                or not _TAB_NAME.match(folder):
            return
        with self._lock:
            if not os.path.exists(path):
                return
            # The commit marker first: a folder without it is never brought back.
            try:
                os.remove(os.path.join(path, BUNDLE))
            except FileNotFoundError:
                pass
            except OSError:
                self.closed.add(folder)
                self._rewrite()
            _remove_folder(path)
            if os.path.exists(path):
                self.closed.add(folder)
                self._rewrite()

    def _rewrite(self) -> None:
        last = self.last or {}
        try:
            self.write(last.get("tabs") or [], last.get("active"), last.get("state") or "open", last.get("reason"))
        except OSError:
            pass

    def mark_damaged(self, folder: str, name: str, why: str) -> None:
        with self._lock:
            if not any(d.get("folder") == folder for d in self.damaged):
                self.damaged.append({"folder": folder, "name": name, "why": why, "at": time.time()})

    def forget_old_damaged(self, now=None) -> None:
        """Damaged tabs' files older than DAMAGED_KEEP_S go."""
        now = time.time() if now is None else now
        with self._lock:
            keep = []
            for d in self.damaged:
                if now - float(d.get("at") or 0) < DAMAGED_KEEP_S:
                    keep.append(d)
                    continue
                folder = str(d.get("folder") or "")
                if _TAB_NAME.match(folder):
                    _remove_folder(os.path.join(self.dir, folder))
            self.damaged = keep

    def delete(self) -> None:
        """The whole run goes (nothing in it is wanted)."""
        self.claim.release()                               # an open file would keep the folder
        path = _session_path(self.name)
        if path is not None and os.path.normcase(path) == os.path.normcase(os.path.realpath(self.dir)):
            _remove_folder(path)


# ====================================================================== finding runs
def describe_run(folder: str) -> dict | None:
    """
    What a version 2 run folder is: None if it is not one. `status` is one of:
    "ours" (this process), "live" (another Meshwright that is running), "restore"
    (closed normally or to update), "crash" (stopped without closing), "closed".
    """
    doc = read_run(folder)
    tabs = tab_folders(folder)
    if doc is None and not tabs:
        return None
    name = os.path.basename(folder)
    if doc is None:
        # workspace.json lost or damaged, but tab folders are there: who owned it is
        # read from the folder's name, and if that process is running, it is left be.
        pid = _pid_from_name(name)
        alive = pid is not None and pid != os.getpid() and owner_alive(pid, None)
        status = "live" if alive else ("ours" if pid == os.getpid() else "crash")
        return {"session": name, "dir": folder, "doc": None, "status": status, "reason": None,
                "saved": 0.0, "tabs": tabs}
    pid, created = doc.get("pid"), doc.get("created")
    mine = _myself()
    state = doc.get("state")
    ours = pid == mine[0] and (created is None or mine[1] is None or abs(float(created) - mine[1]) < 2.0)
    if state == "restore":
        # Written as the very last thing before its window ended: safe to take over
        # even if that process is still on its way out.
        status = "restore"
    elif ours:
        status = "closed" if state == "closed" else "ours"
    elif owner_alive(pid, created):
        status = "live"
    elif state == "closed":
        status = "closed"
    else:
        status = "crash"
    return {"session": name, "dir": folder, "doc": doc, "status": status,
            "reason": doc.get("reason") if status == "restore" else ("crash" if status == "crash" else None),
            "saved": float(doc.get("saved") or 0.0), "tabs": tabs}


def find_runs() -> list:
    """Every version 2 run folder, newest first (by when its workspace.json was last written)."""
    root = sessions_root()
    out = []
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if not _SESSION_NAME.match(name) or not os.path.isdir(path):
            continue
        info = describe_run(path)
        if info is not None:
            out.append(info)
    out.sort(key=lambda r: (r["saved"], r["session"]), reverse=True)
    return out


def tabs_to_restore(info: dict) -> list:
    """
    The tabs of a run to bring back, in order: those workspace.json lists, then any
    tab folder with a complete model that it does not list yet and that is newer than
    the list (a model whose first save landed just before the stop, before the list
    did). Each: {id, folder (full path), name, file_path, keep, listed}.
    """
    doc = info.get("doc") or {}
    run_dir = info["dir"]
    closed = set(doc.get("closed") or [])
    damaged = {d.get("folder") for d in (doc.get("damaged") or []) if isinstance(d, dict)}
    saved = float(doc.get("saved") or 0.0) if doc else 0.0
    out, seen = [], set()
    for entry in doc.get("tabs") or []:
        if not isinstance(entry, dict):
            continue
        folder = str(entry.get("folder") or "")
        if not _TAB_NAME.match(folder) or folder in seen or folder in closed:
            continue
        seen.add(folder)
        out.append({"id": entry.get("id"), "folder": os.path.join(run_dir, folder),
                    "name": entry.get("name"), "file_path": entry.get("file_path"),
                    "keep": entry.get("keep"), "stamp": entry.get("stamp"), "listed": True})
    for folder in info.get("tabs") or tab_folders(run_dir):
        if folder in seen or folder in closed or folder in damaged:
            continue
        path = os.path.join(run_dir, folder)
        bundle = os.path.join(path, BUNDLE)
        try:
            newer = os.path.getmtime(bundle) > saved if doc else True
        except OSError:
            continue                                       # no complete model in it
        if not newer:
            continue                                       # closed earlier, and its deletion did not finish
        out.append({"id": None, "folder": path, "name": None, "file_path": None, "keep": None,
                    "listed": False})
    return out


def restorable_runs(exclude=()) -> list:
    """Runs whose tabs should come back at this start, newest first."""
    exclude = set(exclude or ())
    return [r for r in find_runs() if r["status"] in ("restore", "crash") and r["session"] not in exclude]


def take_over(info: dict) -> SessionRun | None:
    """
    Make a run to restore this process's own: its workspace.json now names this
    process as the owner. Of two windows started at the same moment only one takes
    it: the one that gets its claim (RunClaim). None if another got there first.
    """
    doc = dict(info.get("doc") or {})
    run = SessionRun(info["dir"], doc)
    if run.claim.acquire() is False:
        return None
    # Read again under the claim: the window that had it may have taken it and let go
    # (it wrote "open" for itself, then ended), or still be closing it.
    now = describe_run(info["dir"])
    if now is None or now["status"] not in ("restore", "crash"):
        run.claim.release()
        return None
    try:
        run.write(doc.get("tabs") or [], doc.get("active"), "open", None)
    except OSError:
        run.claim.release()
        raise
    back = read_run(info["dir"]) or {}
    if back.get("pid") != os.getpid():
        run.claim.release()
        return None
    return run


def tidy(exclude=(), now=None) -> list:
    """
    Remove session folders nothing needs any more, and return their names.

    Never: a name in `exclude` (this process's run), a run whose owner is running, a
    run waiting to be restored, one that stopped without closing (a crash: it is
    restored, not tidied), a run with a damaged tab younger than DAMAGED_KEEP_S, or a
    version 1 session that still holds a snapshot (the recovery offer lists those).
    Removed: version 2 runs marked closed, or with no tab left to restore and nothing
    damaged; version 1 folders closed cleanly or holding no snapshot, whose process
    is gone and that are over a day old.
    """
    now = time.time() if now is None else now
    exclude = set(exclude or ())
    root = sessions_root()
    removed = []
    for name in sorted(os.listdir(root)):
        if name in exclude or not _SESSION_NAME.match(name):
            continue
        path = _session_path(name)
        if path is None or not os.path.isdir(path):
            continue
        try:
            info = describe_run(path)
            if info is not None:
                if info["status"] in ("ours", "live") or claimed_elsewhere(path):
                    continue
                doc = info["doc"] or {}
                if any(now - float(d.get("at") or 0) < DAMAGED_KEEP_S
                       for d in (doc.get("damaged") or []) if isinstance(d, dict)):
                    continue
                if info["status"] == "closed":
                    _remove_folder(path)
                    removed.append(name)
                    continue
                # restore / crash: only if there is truly nothing in it to bring back.
                if not tabs_to_restore(info) and not any(_has_bundle(os.path.join(path, t)) for t in info["tabs"]):
                    if info["status"] == "crash" and now - info["saved"] < STALE_S and info["tabs"]:
                        continue                           # a crash during a first save: give it a day
                    _remove_folder(path)
                    removed.append(name)
                continue
            # Version 1, or a folder with neither format.
            pid = _pid_from_name(name)
            if pid is not None and pid != os.getpid() and owner_alive(pid, None):
                continue
            if pid == os.getpid():
                continue
            if now - os.path.getmtime(path) < STALE_S:
                continue
            journal = os.path.join(path, "journal.json")
            if os.path.exists(journal):
                try:
                    with open(journal, encoding="utf-8") as fh:
                        j = json.load(fh)
                except (OSError, ValueError):
                    continue                               # unreadable: leave it, it may be someone's work
                if not j.get("closed") and j.get("states"):
                    continue                               # a snapshot the recovery offer lists
            _remove_folder(path)
            removed.append(name)
        except OSError:
            continue
    return removed


# ====================================================================== the autosave thread
class _Autosaver:
    """
    The one background thread that writes every model's recovery copy
    (`ParkMixin._checkpoint`), for every tab in the process.

    A change to a model's shape is written at once; a change of paint alone (a brush
    stroke, a filament colour) waits until the model has been left alone for its
    `autosave_idle_s` (2 s), so a run of strokes is written once. A model whose lock
    is held (an operation running on it) is tried again a moment later; the
    operation asks for a write of its own when it ends anyway.
    """

    RETRY_S = 0.5

    def __init__(self):
        self._due = {}                 # store -> (when, urgent)
        self._guard = threading.Lock()
        self._wake = threading.Event()
        self._halt = threading.Event()
        self._thread = None

    def request(self, store, delay: float) -> None:
        if self._halt.is_set():
            return
        now = time.monotonic()
        urgent = delay <= 0
        with self._guard:
            prev = self._due.get(store)
            if prev is not None and prev[1]:
                entry = (min(prev[0], now + max(delay, 0.0)), True)
            elif urgent:
                entry = (now, True)
            else:
                entry = (now + delay, False)          # paint: wait until it is left alone
            self._due[store] = entry
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="meshwright-autosave", daemon=True)
                self._thread.start()
        self._wake.set()

    def cancel(self, store) -> None:
        with self._guard:
            self._due.pop(store, None)

    def pending(self, store) -> bool:
        with self._guard:
            return store in self._due

    def stop(self) -> None:
        self._halt.set()
        self._wake.set()

    def _run(self) -> None:
        while not self._halt.is_set():
            self._wake.clear()
            now = time.monotonic()
            with self._guard:
                due = [s for s, (when, _) in self._due.items() if when <= now]
                for s in due:
                    self._due.pop(s, None)
                wait = min((when for when, _ in self._due.values()), default=None)
            for store in due:
                if self._halt.is_set():
                    return
                try:
                    done = store.write_now(timeout=1.0)
                except Exception:                      # noqa: BLE001 - one model must not stop the others
                    done = True
                if done is None:                       # its lock was held: again shortly
                    self.request(store, self.RETRY_S)
            if due:
                continue
            self._wake.wait(None if wait is None else max(0.0, wait - time.monotonic()))


AUTOSAVER = _Autosaver()


# ====================================================================== one tab's folder
class SessionStore:
    """
    One model's recovery folder (`<run>/tab-N`), where its park bundle is kept up to date.

    The service (`MeshService.store`) asks for a write after every change
    (`request`); the write itself is the service's (`ParkMixin._checkpoint`), since it
    needs the model. `flush` writes now and waits. A service made on its own
    (`MeshService(autosave=True)`: scripts and tests) makes a run of its own too.
    """

    def __init__(self, session_id: str | None = None, run: SessionRun | None = None, folder: str | None = None):
        self._owns_run = run is None
        self.run = run if run is not None else SessionRun.create(session_id)
        self.session_id = self.run.name
        self.dir = folder or self.run.new_tab_folder()
        os.makedirs(self.dir, exist_ok=True)
        self._svc = None
        self.closed = False
        self.reason = None
        self.last_write = None             # what the last checkpoint cost (seconds, CPU, bytes)

    # ------------------------------------------------------------ the service
    def bind(self, svc) -> None:
        self._svc = weakref.ref(svc)

    def service(self):
        return self._svc() if self._svc is not None else None

    def request(self, delay: float = 0.0) -> None:
        if not self.closed:
            AUTOSAVER.request(self, delay)

    def request_cancel(self) -> None:
        AUTOSAVER.cancel(self)

    def write_now(self, timeout: float | None = None):
        """Write the model's checkpoint if it changed. None: its lock was held."""
        svc = self.service()
        if svc is None or self.closed:
            return True
        return svc._autosave_write(timeout=timeout)

    def flush(self, timeout: float | None = None) -> bool:
        """Write any change not yet on disk, now, and wait for it. False if it could not be."""
        AUTOSAVER.cancel(self)
        done = self.write_now(timeout=timeout)
        return bool(done)

    # ------------------------------------------------------------ the folder
    def set_source(self, path: str) -> None:
        """Kept for callers of version 1. The file's path is part of tab.json now."""

    def reset(self) -> None:
        """The model was closed but the tab stays (the empty workspace): nothing of it is kept."""
        AUTOSAVER.cancel(self)
        try:
            for entry in os.scandir(self.dir):
                if entry.is_file():
                    try:
                        os.remove(entry.path)
                    except OSError:
                        pass
        except OSError:
            pass

    def close(self, delete: bool = True) -> None:
        AUTOSAVER.cancel(self)
        self.closed = True
        if delete:
            self.delete()
            if self._owns_run:
                self.run.delete()

    def leave_for_recovery(self, reason: str) -> None:
        """
        Stop writing, with the model's last change on disk, and leave the folder for the
        next start, which brings the model back. `reason`: "update" or "quit". A
        service with a run of its own says so in the run; a workspace's tabs are listed
        by the workspace (Workspace.close).
        """
        if not self.closed:
            self.flush(timeout=10.0)
        self.closed = True
        self.reason = reason
        if self._owns_run:
            svc = self.service()
            entry = {"id": "t1", "folder": os.path.basename(self.dir),
                     "name": os.path.basename(str(svc.file_path)) if svc is not None and svc.file_path else None,
                     "file_path": svc.file_path if svc is not None else None, "keep": None}
            try:
                self.run.write([entry], "t1", "restore", reason)
            except OSError:
                pass

    def delete(self) -> None:
        self.run.remove_tab_folder(self.dir)

    # ------------------------------------------------------------ version 1 (2.2.0)
    @staticmethod
    def find_recoverable() -> list:
        """Version 1 sessions that were not closed cleanly and still hold a snapshot."""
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
        """A version 1 session's last shape: (mesh, info), or (None, None)."""
        sessions = {s["session"]: s for s in cls.find_recoverable()}
        if session_id not in sessions:
            return None, None
        info = sessions[session_id]
        path = os.path.join(sessions_root(), session_id, info["last"]["file"])
        try:
            # Closed at once: an .npz read lazily keeps its file open, and Windows then
            # refuses to delete the session folder once it has been recovered.
            with np.load(path, allow_pickle=False) as data:
                mesh = trimesh.Trimesh(vertices=np.asarray(data["vertices"]), faces=np.asarray(data["faces"]),
                                       process=False)
        except (OSError, ValueError, KeyError):
            return None, None
        return mesh, info

    @staticmethod
    def discard(session: str):
        """One session's folder, version 1 or 2 (an explicit choice). Never anything else."""
        path = _session_path(session)
        if path is None:
            return
        info = describe_run(path)                          # None for a version 1 folder
        if info is not None and (info.get("status") in ("live", "ours") or claimed_elsewhere(path)):
            return                                         # a running window's tabs: never
        _remove_folder(path)
